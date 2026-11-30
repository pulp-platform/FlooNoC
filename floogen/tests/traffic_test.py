# Copyright 2026 ETH Zurich and University of Bologna.
# Licensed under the Apache License, Version 2.0, see LICENSE for details.
# SPDX-License-Identifier: Apache-2.0

"""Tests for traffic generation."""

from pathlib import Path

import pytest
import ruamel.yaml
from pydantic import ValidationError

from floogen.config_parser import parse_config
from floogen.model.network import Network
from floogen.model.traffic import (
    Qos,
    Traffic,
    TrafficStream,
    _gen_job_str,
    _xy_addr_map,
    gen_traffic_builtin,
    gen_traffic_cfg,
    parse_traffic_cfg,
)

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "examples"

# Number of lines of a job, as written by the generator (one value per line), so that it
# follows the job file format.
JOB_LINES = _gen_job_str(0, 0, 0).count("\n")


def _network(name: str = "nw_mesh_xy") -> Network:
    network = parse_config(Network, EXAMPLES_DIR / f"{name}.yml")
    assert network is not None
    network.create_network()
    network.compile_network()
    network.gen_routing_info()
    return network


def _flow(**kwargs) -> dict:
    """A minimal traffic flow description, as found in a traffic configuration file."""
    flow = {
        "name": "flow",
        "initiator": [0, 0],
        "endpoint": [1, 1],
        "rw": "write",
        "narrow_burst": {"number": 0, "length": 1},
        "wide_burst": {"number": 1, "length": 1},
    }
    flow.update(kwargs)
    return flow


def _write_traffic_cfg(path: Path, flows: list[dict]) -> Path:
    """Write a traffic configuration file with the given flow descriptions."""
    with open(path, "w", encoding="utf-8") as f:
        ruamel.yaml.YAML(typ="safe").dump({"traffic_flows": flows}, f)
    return path


def _jobs(path: Path) -> list[list[str]]:
    """Split a job file without error descriptions into its jobs."""
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) % JOB_LINES == 0
    return [lines[i : i + JOB_LINES] for i in range(0, len(lines), JOB_LINES)]


@pytest.mark.parametrize("route_algo", ["xy", "yx", "id", "src"])
def test_builtin_traffic_uses_mesh_coordinates_for_all_routing_algorithms(tmp_path, route_algo):
    """Built-in traffic uses topology coordinates rather than routing IDs."""
    network = _network(f"nw_mesh_{route_algo}")

    addr_map = _xy_addr_map(network)
    assert addr_map[(0, 0)] == 0
    assert 0x0000_8000_0000 in addr_map.values()

    gen_traffic_builtin(
        "hotspot",
        network,
        "mesh",
        tmp_path,
        num_narrow_bursts=1,
        narrow_burst_length=1,
        num_wide_bursts=1,
        wide_burst_length=1,
        traffic_rw="write",
    )

    assert _jobs(tmp_path / "mesh_0.txt")
    assert _jobs(tmp_path / "mesh_100.txt")


def test_traffic_stream_defaults():
    """Without `start_time` and `qos`, a flow starts at cycle 0 with priority 0 and no targets."""
    flow = TrafficStream.model_validate(_flow())
    assert flow.start_time == 0
    assert flow.qos == Qos(priority=0, target_execution_time=None, target_throughput=None)


@pytest.mark.parametrize(
    "field, value",
    [
        ("qos", 3),
        ("qos", {"priority": -1}),
        ("start_time", -1),
        ("start_time", 2**32),
        ("qos", "high"),
        ("qos", True),
        ("qos", {"priority": 16}),
        ("qos", {"priority": 3, "target_execution_time": -1}),
        ("qos", {"priority": 3, "target_execution_time": 1.5}),
        ("qos", {"priority": 3, "target_throughput": -0.5}),
        ("qos", {"priority": 3, "target_throughput": 100.5}),
        ("qos", {"priority": 3, "deadline": 1000}),
        ("start_time", 1.5),
        # Strict fields: no booleans, quoted numbers or whole floats for an integer.
        ("start_time", True),
        ("start_time", "500"),
        ("qos", {"priority": True}),
        ("qos", {"priority": "5"}),
        ("qos", {"target_execution_time": 40000.0}),
        ("qos", {"target_execution_time": "40000"}),
        ("qos", {"target_throughput": True}),
        ("qos", {"target_throughput": "50"}),
    ],
)
def test_traffic_stream_rejects_invalid_values(field, value):
    """The priority is a 4-bit AXI QoS level, the targets are not negative, a throughput is at
    most 100 % of a link, and `start_time` is a non-negative cycle count."""
    with pytest.raises(ValidationError):
        TrafficStream.model_validate(_flow(**{field: value}))


def test_qos_bare_level_names_the_form_to_write():
    """`qos: <level>`, the form of traffic files without targets, is an error that says what to
    write instead."""
    with pytest.raises(ValidationError, match=r"write `qos: \{priority: 3\}`"):
        TrafficStream.model_validate(_flow(qos=3))


@pytest.mark.parametrize("value", [0, 15])
def test_qos_accepts_every_priority(value):
    assert TrafficStream.model_validate(_flow(qos={"priority": value})).qos == Qos(priority=value)


def test_qos_targets():
    """Each target is optional; the priority defaults to 0."""
    qos = TrafficStream.model_validate(
        _flow(qos={"target_execution_time": 40000, "target_throughput": 50})
    ).qos
    assert (qos.priority, qos.target_execution_time, qos.target_throughput) == (0, 40000, 50)
    qos = TrafficStream.model_validate(_flow(qos={"priority": 5, "target_throughput": 12.5})).qos
    assert (qos.priority, qos.target_execution_time, qos.target_throughput) == (5, None, 12.5)


@pytest.mark.parametrize(
    "qos",
    [
        {"target_execution_time": 0},
        {"target_throughput": 0},
        {"target_throughput": 100},
        {"target_throughput": 100.0},
    ],
)
def test_qos_accepts_boundary_targets(qos):
    assert TrafficStream.model_validate(_flow(qos=qos)).qos == Qos(**qos)


def test_traffic_stream_accepts_the_last_release_cycle():
    assert TrafficStream.model_validate(_flow(start_time=2**32 - 1)).start_time == 2**32 - 1


def test_traffic_rejects_two_flows_on_one_initiator():
    """Only one flow per initiator is supported, since each DMA runs a single job file."""
    flows = [_flow(name="first"), _flow(name="second", endpoint=[2, 2])]
    with pytest.raises(ValidationError, match="'first' and 'second' share initiator"):
        Traffic.model_validate({"traffic_flows": flows})


@pytest.mark.parametrize("name", ["nw_mesh_xy", "axi_mesh_xy"])
def test_example_traffic_files_parse(name):
    """The example traffic files have no `start_time`/`qos` and keep their defaults."""
    traffic = parse_traffic_cfg(EXAMPLES_DIR / "traffic" / f"{name}.yml")
    assert all(f.start_time == 0 and f.qos == Qos() for f in traffic.traffic_flows)


@pytest.mark.parametrize("name", ["nw_mesh_xy_qos", "axi_mesh_xy_qos"])
def test_example_qos_traffic_files(tmp_path, name):
    """The QoS example traffic files have release cycles, priorities and targets."""
    network_name = name.removesuffix("_qos")
    cfg = EXAMPLES_DIR / "traffic" / f"{name}.yml"
    gen_traffic_cfg(cfg, _network(network_name), "t", tmp_path)

    num_y = 4
    flows = parse_traffic_cfg(cfg).traffic_flows
    assert len({f.start_time for f in flows}) > 1 and len({f.qos.priority for f in flows}) > 1
    assert any(f.qos.target_execution_time is not None for f in flows)
    assert any(f.qos.target_throughput is not None for f in flows)
    for flow in flows:
        idx = flow.initiator[0] * num_y + flow.initiator[1]
        jobs = _jobs(tmp_path / f"t_{idx}.txt") + _jobs(tmp_path / f"t_{idx + 100}.txt")
        assert jobs
        assert all(job[:2] == [str(flow.start_time), str(flow.qos.priority)] for job in jobs)
    # Some nodes have no flow: their DMAs stay idle.
    assert len(flows) < 16


def test_traffic_cfg_targets_do_not_reach_the_job_files(tmp_path):
    """A flow with targets gets the same jobs as without them: only the priority is written."""
    network = _network()
    jobs = {}
    for case, qos in [
        ("priority", {"priority": 9}),
        ("targets", {"priority": 9, "target_execution_time": 40000}),
    ]:
        cfg = _write_traffic_cfg(tmp_path / f"{case}.yml", [_flow(start_time=500, qos=qos)])
        gen_traffic_cfg(cfg, network, "t", tmp_path / case)
        jobs[case] = _jobs(tmp_path / case / "t_0.txt")
    assert jobs["targets"] == jobs["priority"]
    assert jobs["priority"][0][:2] == ["500", "9"]


def test_traffic_cfg_verbose_prints_priority_and_targets(tmp_path, capsys):
    cfg = _write_traffic_cfg(
        tmp_path / "traffic.yml",
        [
            _flow(name="a", qos={"priority": 5, "target_execution_time": 40000}),
            _flow(name="b", initiator=[0, 1], qos={"target_throughput": 12.5}),
            _flow(name="c", initiator=[0, 2], qos={"priority": 3}),
        ],
    )
    gen_traffic_cfg(cfg, _network(), "t", tmp_path / "jobs", verbose=True)
    out = capsys.readouterr().out
    assert "Priority  : 5\n    Targets   : execution time 40000 cycles\n" in out
    assert "Priority  : 0\n    Targets   : throughput 12.5 %\n" in out
    assert "Priority  : 3\n    Targets   : none\n" in out


def test_job_string_starts_with_release_cycle_and_qos():
    assert _gen_job_str(64, 0x10, 0x20, release_cycle=100, qos=7) == (
        "100\n7\n64\n0x10\n0x20\n0\n0\n256\n256\n0\n0\n0\n"
    )


def test_traffic_cfg_jobs(tmp_path):
    """Jobs carry the flow's start time and QoS, and their transfers follow `rw`."""
    network = _network()
    addr_map = _xy_addr_map(network)
    cfg = _write_traffic_cfg(
        tmp_path / "traffic.yml",
        [
            _flow(
                name="w",
                initiator=[0, 1],
                endpoint=[2, 3],
                start_time=500,
                qos={"priority": 9},
                narrow_burst={"number": 1, "length": 2},
                wide_burst={"number": 2, "length": 4},
            ),
            _flow(name="r", initiator=[3, 3], endpoint=[-1, 0], rw="read"),
        ],
    )
    gen_traffic_cfg(cfg, network, "t", tmp_path / "jobs")

    local, ext = addr_map[(0, 1)], addr_map[(2, 3)]
    # Wide DMA of node (0, 1): two 4-beat bursts of 512 bits.
    assert (
        _jobs(tmp_path / "jobs" / "t_1.txt")
        == [["500", "9", "256", hex(local), hex(ext), "0", "0", "256", "256", "0", "0", "0"]] * 2
    )
    # Narrow DMA of node (0, 1): one 2-beat burst of 64 bits.
    assert _jobs(tmp_path / "jobs" / "t_101.txt") == [
        ["500", "9", "16", hex(local), hex(ext), "0", "0", "256", "256", "0", "0", "0"]
    ]

    # A read flow copies from the endpoint into the initiator, with the defaults.
    local, ext = addr_map[(3, 3)], addr_map[(-1, 0)]
    assert _jobs(tmp_path / "jobs" / "t_15.txt") == [
        ["0", "0", "64", hex(ext), hex(local), "0", "0", "256", "256", "0", "0", "0"]
    ]
    assert _jobs(tmp_path / "jobs" / "t_115.txt") == []


def test_traffic_cfg_idle_dmas_get_files_without_jobs(tmp_path):
    """Every DMA of a node without a flow gets a job file without jobs, replacing stale ones."""
    network = _network()
    outdir = tmp_path / "jobs"
    outdir.mkdir()
    (outdir / "t_5.txt").write_text("stale jobs from an earlier run\n", encoding="utf-8")
    cfg = _write_traffic_cfg(
        tmp_path / "traffic.yml",
        [_flow(narrow_burst={"number": 1, "length": 1})],
    )
    gen_traffic_cfg(cfg, network, "t", outdir)

    assert len(_jobs(outdir / "t_0.txt")) == 1
    assert len(_jobs(outdir / "t_100.txt")) == 1
    for idx in range(1, 16):
        assert _jobs(outdir / f"t_{idx}.txt") == []
        assert _jobs(outdir / f"t_{idx + 100}.txt") == []
    assert len(list(outdir.glob("t_*.txt"))) == 32


@pytest.mark.parametrize(
    "initiator, endpoint, error",
    [
        ([-1, 0], [1, 1], r"initiator \[-1, 0\] is outside the 4x4 mesh"),
        ([4, 0], [1, 1], r"initiator \[4, 0\] is outside the 4x4 mesh"),
        ([0, 0], [7, 7], r"no network interface at endpoint \[7, 7\]"),
    ],
)
def test_traffic_cfg_rejects_flows_that_cannot_run(tmp_path, initiator, endpoint, error):
    """A flow that cannot run is an error, and no job file is written."""
    network = _network()
    cfg = _write_traffic_cfg(
        tmp_path / "traffic.yml", [_flow(name="bad", initiator=initiator, endpoint=endpoint)]
    )
    with pytest.raises(ValueError, match=error):
        gen_traffic_cfg(cfg, network, "t", tmp_path / "jobs")
    assert not (tmp_path / "jobs").exists()


def test_traffic_cfg_rejects_two_flows_on_one_initiator(tmp_path):
    network = _network()
    cfg = _write_traffic_cfg(tmp_path / "traffic.yml", [_flow(name="a"), _flow(name="b")])
    with pytest.raises(ValueError, match="'a' and 'b' share initiator"):
        gen_traffic_cfg(cfg, network, "t", tmp_path / "jobs")


def test_builtin_traffic_jobs_have_default_release_and_qos(tmp_path):
    """Built-in patterns release all jobs at cycle 0 with QoS 0."""
    gen_traffic_builtin(
        "uniform",
        _network(),
        "mesh",
        tmp_path,
        num_narrow_bursts=2,
        narrow_burst_length=1,
        num_wide_bursts=3,
        wide_burst_length=1,
        traffic_rw="read",
    )
    for idx in [*range(16), *range(100, 116)]:
        jobs = _jobs(tmp_path / f"mesh_{idx}.txt")
        assert len(jobs) == (3 if idx < 100 else 2)
        assert all(job[:2] == ["0", "0"] for job in jobs)
