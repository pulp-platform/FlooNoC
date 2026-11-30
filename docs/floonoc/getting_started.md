

# Getting Started with FlooNoC

This guide covers how to set up the environment to simulate and verify the *FlooNoC* hardware IPs (SystemVerilog). If you are looking to generate a network configuration, please refer to the [FlooGen](../floogen/overview.md) documentation.

## Prerequisites

### 1. Bender
*FlooNoC* uses [Bender](https://github.com/pulp-platform/bender) for hardware IP management and dependency handling. Bender is available as pre-compiled binaries for Linux, macOS, and Windows (or can be installed via Cargo).

=== "Precompiled"

    ```bash
    curl --proto '=https' --tlsv1.2 https://pulp-platform.github.io/bender/init -sSf | sh
    ```

=== "Cargo"

    ```bash
    cargo install bender
    ```


!!! note
    Minimum required version of bender is `0.31.0`. Ensure the Bender binary is in your `PATH`, or set the `BENDER` environment variable to point to it.

Then you can check whether Bender is installed correctly by fetching the dependencies:

```bash
bender checkout
```

This is not strictly necessary since subsequent Make commands will perform this step automatically, but it is useful to verify that Bender is set up correctly.

### 2. Simulation Tools

The testbenches provided with *FlooNoC* are designed to be run with QuestaSim and VCS.

!!! note
    Other simulators might work, but are not officially supported. Verilator is known to have issues with testbench components that use advanced SystemVerilog features.

## Installation

Clone the repository to get the hardware IPs and verification environment:

```bash
git clone https://github.com/pulp-platform/FlooNoC.git && cd FlooNoC
```

## Running Simulations

We provide a Makefile to simplify compiling and running the testbenches.

### 1\. Compile the Hardware

Compile the RTL and testbenches:

=== "QuestaSim"

    ```bash
    make compile-vsim
    ```

=== "VCS"

    ```bash
    make compile-vcs TB_DUT=<testbench_name>
    ```

### 2\. Run a Testbench

You can run specific testbenches by setting the `TB_DUT` variable:

=== "QuestaSim"

    ```bash
    make run-vsim TB_DUT=<testbench_name>
    ```

    or in batch mode:

    ```bash
    make run-vsim-batch TB_DUT=<testbench_name>
    ```

=== "VCS"

    ```bash
    make run-vcs TB_DUT=<testbench_name>
    ```

### Available Testbenches

You can substitute `<testbench_name>` with other testbenches found in `hw/tb/`:

| Testbench | Description |
| :--- | :--- |
| `tb_floo_router` | Verifies a single router instance. |
| `tb_floo_axi_chimney` | Verifies the AXI-to-NoC network interface. |
| `tb_floo_nw_mesh` | Simulates a small mesh network of routers. |
| `tb_floo_rob` | Simulates out-of-order buffer behavior. |


## Advanced mesh testbenches

There are additional testbenches for entire mesh networks:

| Testbench | Description |
| :--- | :--- |
| `tb_floo_axi_mesh` | Simulates a full mesh network with single-AXI endpoints. |
| `tb_floo_nw_mesh` | Simulates a full mesh network with narrow-wide AXI endpoints. |

Those testbenches require generated networks from FlooGen. Please refer to the [FlooGen documentation](../floogen/installation.md) for instructions on how to install FlooGen.

### Generating Mesh Testbenches

Then, you can generate either of the testbenches with:

=== "uv"

    ```bash
    uv run floogen rtl -c floogen/examples/<mesh>_<route_algo>.yml -o generated
    ```

=== "pip"

    ```bash
    floogen rtl -c floogen/examples/<mesh>_<route_algo>.yml -o generated
    ```

Where `<mesh>` is either `axi_mesh` or `nw_mesh`, and `<route_algo>` is either `xy`, `yx`, `id` or `src`.

The generated RTL must be placed under `generated`, as referenced by `Bender.yml`.

### Compiling Testbenches

Then, you can compile and run the generated testbenches as described above. Setting `TB_DUT` automatically adds the Bender flags needed to include the generated files:

=== "QuestaSim"

    ```bash
    make compile-vsim TB_DUT=tb_floo_<mesh>
    ```

=== "VCS"

    ```bash
    # Currently not supported
    ```

### Generating Traffic

The testbench endpoints are DMA models that accept job files to perform AXI4 transactions over the NoC. This is better documented in the DMA documentation [here](https://github.com/pulp-platform/iDMA/tree/master/jobs). Job files are generated via `floogen` from a traffic configuration file:

=== "uv"

    ```bash
    uv run floogen traffic -c floogen/examples/<floonoc_config>.yml --traffic-cfg floogen/examples/traffic/<traffic_config>.yml -o <outdir>
    ```

=== "pip"

    ```bash
    floogen traffic -c floogen/examples/<floonoc_config>.yml --traffic-cfg floogen/examples/traffic/<traffic_config>.yml -o <outdir>
    ```

#### Traffic Configuration File

A traffic configuration file contains a list of traffic flows, which describes the transfers issued by one initiator node towards one endpoint node, both identified by their XY coordinates in the NoC mesh:

```yaml
traffic_flows:
  - name: "cl_0_0_to_mem_1_0"
    initiator: [0, 0]
    endpoint: [1, 0]
    rw: write
    start_time: 1000
    qos:
      priority: 4
      target_execution_time: 40000
      target_throughput: 50
    narrow_burst:
      number: 4
      length: 8
    wide_burst:
      number: 32
      length: 256
```

Each traffic flow accepts the following fields:

| Field | Type | Description |
| :--- | :--- | :--- |
| `name` | string | Name of the traffic flow, used only in the generation log to identify it. |
| `initiator` | `[x, y]` | Mesh coordinates of the source node that issues the transfers. |
| `endpoint` | `[x, y]` | Mesh coordinates of the endpoint node. |
| `rw` | `read` \| `write` | Direction of the transfer. `write` moves data from the `initiator` to the `endpoint`; `read` moves data from the `endpoint` to the `initiator`. |
| `narrow_burst` | burst | Transfers issued over the *narrow* NoC. |
| `wide_burst` | burst | Transfers issued over the *wide* NoC. |
| `start_time` | int | Optional, defaults to `0`. Clock cycle at which the initiator DMAs release the jobs of this flow, counted from the start of the simulation (cycle 0 is the cycle in which the DMAs are started). All jobs of the flow are released at this cycle and run back to back. |
| `qos` | qos | Optional, defaults to priority `0` and no targets. Priority and performance targets of this flow. |

The *qos* descriptor has three fields, each optional:

| Field | Type | Description |
| :--- | :--- | :--- |
| `priority` | int | Defaults to `0`. AXI4 QoS level (`AxQOS`, 0-15) of the AR and AW requests of this flow. |
| `target_execution_time` | int | Clock cycles within which the flow should complete, from its release (`start_time`) to the end of its last transfer. Not negative. |
| `target_throughput` | number | Bandwidth the flow should get, in percent of a link. From `0` to `100`. |

Both `narrow_burst` and `wide_burst` take a *burst* descriptor with two fields:

| Field | Type | Description |
| :--- | :--- | :--- |
| `number` | int | Number of bursts to generate. Set to `0` to disable that interface for a specific flow. |
| `length` | int | Burst length, expressed in **Beats**. |

!!! note
    The `narrow`/`wide` data widths are resolved from the FlooNoC configuration, so only the `number` and `length` need to be specified per flow. If the network has no *wide* protocol (e.g. a single-AXI mesh), any `wide_burst` entries are skipped with a warning and only the narrow transfers are used.

Each node runs at most one flow: a second flow with the same `initiator` is an error, and so is a flow that cannot run, i.e., whose `initiator` lies outside the mesh, or with no network interface at its `initiator` or `endpoint`. The DMAs of nodes without a flow stay idle.

Reference traffic configuration examples for the mesh testbenches can be found under [`floogen/examples/traffic/`](https://github.com/pulp-platform/FlooNoC/tree/main/floogen/examples/traffic/).

#### Built-in Mesh Traffic Patterns

Alternatively, `floogen traffic` also supports generating a handful of built-in, mesh-wide traffic patterns that only require a FlooNoC configuration file:

```bash
floogen traffic -c <floonoc_config>.yml --traffic-type <traffic_type> --traffic-rw <read_or_write> -o <outdir>
```

Currently supported traffic types are:

| Traffic Type | Description |
| :--- | :--- |
| `hbm` | Traffic goes to boundary nodes (simulating HBM). |
| `uniform` | Traffic is uniformly distributed across all nodes. |
| `onehop` | Each node accesses its upper neighbor. |
| `bit_complement` | Each node accesses its bit-complement address. |
| `bit_reverse` | Each node accesses its bit-reversed address. |
| `bit_rotation` | Each node accesses its bit-rotated address. |
| `neighbor` | Each node accesses one of its neighbors (X-direction). |
| `shuffle` | Each node accesses another node in a shuffled manner. |
| `transpose` | Each node accesses another node in a transposed manner. |
| `tornado` | Each node accesses a node halfway across the network. |
| `hotspot` | Traffic goes to a single hotspot node. |
| `hotspot_boundary` | Traffic goes to a single hotspot node on the boundary. |
| `matmul` | Each node performs a blocked matrix-multiplication-like access pattern to HBM. |

The number and length of the generated bursts can be tuned with the `--num-narrow-bursts`, `--num-wide-bursts`, `--narrow-burst-length` and `--wide-burst-length` options (see `floogen traffic --help`). Built-in patterns release all jobs at cycle 0 with priority 0.

#### Job Files

`floogen traffic` writes one job file per DMA of the mesh (see the [CLI documentation](../floogen/cli.md) for their names), and each DMA test node reads its own. A job file is a list of jobs, one after the other, each with one value per line:

| Line | Value | Example |
| :--- | :--- | :--- |
| 1 | Release cycle (`start_time` of the flow) | `1000` |
| 2 | AXI4 QoS level (`qos.priority` of the flow) | `4` |
| 3 | Length of the transfer, in bytes | `64` |
| 4 | Source address, in hexadecimal | `0x0` |
| 5 | Destination address, in hexadecimal | `0x10000` |
| 6 | Source protocol (`0` is AXI4) | `0` |
| 7 | Destination protocol (`0` is AXI4) | `0` |
| 8 | Maximum source burst length, in beats | `256` |
| 9 | Maximum destination burst length, in beats | `256` |
| 10 | AW decoupling flag (`0` or `1`) | `0` |
| 11 | R-W decoupling flag (`0` or `1`) | `0` |
| 12 | Number of injected errors, then one line per error (`floogen` injects none) | `0` |

Lines 3 to 12 are the job format of the [iDMA](https://github.com/pulp-platform/iDMA/tree/master/jobs), which describes them in more detail. The first two are read by the DMA test node: it holds back a job until its release cycle, counted from the cycle in which the DMAs are started, and sets the QoS level of the job's AR and AW requests. An empty job file leaves its DMA idle.

### Running Mesh Testbenches

You can run the generated testbenches with:

=== "QuestaSim"

    ```bash
    make run-vsim TB_DUT=tb_floo_<mesh>
    ```
=== "VCS"

    ```bash
    # Currently not supported
    ```
