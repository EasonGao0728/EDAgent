# EDAgent

[Chinese guide](docs/README.zh-CN.md) · [Deployment guide](docs/DEPLOYMENT.md) · [Case coverage](docs/CASE_MATRIX.md) · [Roadmap](#development-roadmap)

EDAgent is a chat workbench for digital chip physical design. Give the main agent a technology-mapped netlist, its physical libraries and timing constraints. The agent inspects the design, selects tools and follows the run through placement and routing. iEDA runs on a Linux worker. The workbench brings back the routed DEF, layout preview, abstract GDS and a report of design-rule violations.

## Run a real design in the workbench

The walkthrough uses **SWERV on Nangate45** (`swerv_nangate45`), a registered design with 6,777 standard cells and three SRAM hard macros. It exercises macro placement, standard-cell placement, clock-tree synthesis and routing. You need a Windows workstation for the UI and SSH access to a worker provisioned with the matching iEDA build, case bundle and libraries.

### 1. Install and open the workbench

On your Windows PC, install Python 3.11+ with the Windows Python launcher, Node.js 24+ with npm, and the Windows OpenSSH client. Download and extract the [source ZIP](https://github.com/EasonGao0728/EDAgent/archive/refs/heads/main.zip), then double-click **Open EDAgent.cmd**. First launch installs the project dependencies and opens the workbench in your browser. Later launches reuse the running service. The authorized worker runs iEDA, so users can use Windows without installing Linux, WSL or Docker.

If Windows marks the downloaded scripts as unsigned, clone the official repository with Git and run the launcher from the clone. On a managed PC, follow your organization's script policy.

For a developer checkout, install Git and run the equivalent commands in PowerShell. With this foreground launch, keep the terminal open.

```powershell
git clone https://github.com/EasonGao0728/EDAgent.git
cd EDAgent
py -3 -m venv .venv-agent
.\.venv-agent\Scripts\python.exe -m pip install -e ".[chatgpt]"
npm.cmd ci --ignore-scripts
npm.cmd start
```

Open [the local workbench](http://127.0.0.1:4173/). In the model connection dialog, enter your provider's base URL, API key, model ID and supported protocol. Use a model that supports tool calls. Keep the key in the connection dialog and out of task messages. The current UI is in Chinese; the control names below are English translations.

### 2. Connect the Linux worker

If your lab operates a compatible worker, use the operator-provided SSH alias and profile. Set `EDAGENT_REMOTE_PROFILE` to the absolute path of the private JSON file before starting the workbench. The bundled example uses `eda-worker` and `/srv/edagent/main-agent-remote-v1`. A fresh clone starts with remote execution disabled.

For a new worker, the operator must also provision the pinned native tools, case files and process libraries. The [deployment guide](docs/DEPLOYMENT.md) lists the expected paths, required inputs and connection checks. Once connected, the workbench should show the worker **online** and your chosen case **available**.

### 3. Submit the design and inspect the result

1. Start a new conversation. Open **Select an existing case**, filter by **Full back end**, and select `swerv_nangate45`. Selection binds the server's design package to the conversation.
2. Submit a task such as **“Run the registered SWERV full back end from its mapped netlist. Preserve all three SRAM macros. Deliver the routed DEF, layout preview and DRC report.”**
3. Follow the stage evidence through import, floorplanning, macro and standard-cell placement, clock-tree synthesis, optimization, routing and post-route checks. Use the existing task to inspect progress if a long stage is still running.
4. Open the report and layout preview. Check the hard-macro count, routed DEF readback, abstract GDS verification and remaining DRC violations. A completed flow can still have physical violations. Timing reports without extracted parasitics are diagnostic.

For your own files, **Custom case input** shows the required uploads. Prepare the mapped Verilog, technology LEF, standard-cell and macro LEFs, matching Liberty files, SDC and the design metadata required by the selected profile. Full physical execution currently requires a registered input package. The [case matrix](docs/CASE_MATRIX.md) tracks the 50 development designs individually. Five have full-backend workbench profiles.

## Agent architecture

The workbench supports FIFO admission for shared workers, durable routing progress and compact previews for large layouts. The [bp_multi research implementation](research/bp_multi/README.md) contains the router changes, checkpoint recovery and local short-repair workflow for a qualified 26-macro experiment.

![EDAgent target architecture with a main placement agent, a dispatcher, a reusable tool library, and an algorithm agent that builds and tests tools](docs/images/agent-architecture.png)

[Open the original architecture diagram at full resolution](docs/images/agent-architecture.png)

The main placement agent owns the design state and the next decision. Its dispatcher searches the tool library for a suitable operation; the tool user executes it and returns measurements. Context management and retrieval keep the current constraints, relevant tool descriptions and previous results available across stages. When a placement or routing choice needs review, a checkpoint provides a common starting point for comparing candidates.

The figure also shows the target **Algorithm Agent**. When the library lacks a suitable tool, the proposed interface hands this agent a scoped problem, inputs and acceptance criteria. It builds and tests a candidate tool for later reuse. This handoff and tool evolution belong to the later research milestones.

## Tool evaluation (advisory)

The evaluation sub-agent measures the **quality, efficiency and cost** of generated algorithm tools and unifies tiered physical evidence into one advisory report (`tool-evaluation.json` / `.md`, schema `tool-evaluation-v2`). It never changes delivery or acceptance: the host evaluator keeps that authority, and every LLM judgment is clamped by host rules (including failed generalization retests, baseline underperformance, and unresolved native DRC regressions).

Four evidence layers feed one report:

1. **L0 snapshot proxy & fixed baseline comparison** — candidates run only in the Windows AppContainer sandbox; the trusted host evaluator scores macro-center HPWL, candidate legality rate, and same-snapshot deterministic baselines (`neighbor_v1`, `swap_v1`) under the identical `target_ids` and candidate budget.
2. **Cost accounting** — model calls, prompt/output tokens (broken down by `model_spec` / `code_generation` / `repair` stage) and wall time are read from the recorded responses; sandbox seconds and tokens per 1% improvement are derived, never estimated.
3. **Cross-design generalization (single or multi-seed)** — explicit, read-only retest of a delivered tool on a different design snapshot (`--seeds 7,11,13` computes pass rate and mean±std HPWL gain). Reports deduplicate retests by case and snapshot hash, and incompatible macro scopes are recorded as capability gaps rather than fabricated success.
4. **L1–L3 tiered physical evidence & placement campaigns** — read-only ingestion of L1 integer-DBU pin HPWL audits (`pin_metrics`), L2 pre-route timing/area/net quality gates (`quality_review`), L3 native single-stage replay receipts (`sync` / `import-native`, with DRC deltas, regressed rule types, and candidate DEF SHA-256 re-hashing), L3 full-backend qualification receipts (`import-evidence`, such as `docs/pilot-s35932_nangate45_t.json` and `docs/pilot-tinyram.json`), and dual-SRAM post-route placement evolution campaigns.

```powershell
# Advisory report for a run (no model or native execution)
.\.venv-agent\Scripts\python.exe -m macro_agent evaluate runs\generalization-demo

# Add one advisory LLM judgment (host rules clamp every verdict; --require-generalization enforces strict reuse)
.\.venv-agent\Scripts\python.exe -m macro_agent evaluate runs\generalization-demo --judge --require-generalization

# Retest a delivered tool on a different design snapshot with multi-seed statistics
.\.venv-agent\Scripts\python.exe -m macro_agent generalize runs\generalization-demo <tool_id> --case cases\toy\connected_groups_variant.json --seeds 7,11,13

# Sync hash-verified native single-stage experiment receipts from a remote task (no iEDA execution)
.\.venv-agent\Scripts\python.exe -m macro_agent sync runs\aes-native-sync-demo --task remote-<24hex>

# Register an archived L1/L2/L3 physical evidence JSON receipt into a local run
.\.venv-agent\Scripts\python.exe -m macro_agent import-evidence runs\tiered-benchmark-demo --tier l3 --file docs\pilot-s35932_nangate45_t.json
```

Open **工具测评 → 全流程调度** to select the registered tool for each stage of a design, submit the frozen configuration to the authorized Linux worker, and track the same job through delivery. The report includes measured HPWL, area, timing, power, routing and rule checks with their units and coverage. Missing measurements are labeled. The dual-SRAM placement experiment supports independent macro- and standard-cell tool versions and a fixed post-route evaluator (now parameterized via `case_spec` for multi-case extension, with a token/compute cost-effectiveness ledger and proxy-vs-postroute PPA rank fidelity: Spearman ρ, Kendall τ-b, and Top-1/Top-3 hit rates).

Open **工具测评 → 分层评测与泛化** to inspect `tool-evaluation-v2` reports directly in the modern evaluation workspace: fixed baseline comparison, deduplicated multi-seed cross-design retests, hash-verified native receipt sync, L1–L3 tiered physical evidence, evolution cost ledgers, proxy-vs-PPA fidelity, and host-clamped LLM judgments.

Open **算法演化** to choose a placement checkpoint and macro / standard-cell seeds, run an evolution task, and follow each candidate to its evaluation receipt. Short-term feedback guides the current task. Completed tasks contribute independent observations to a cross-task library grouped by case characteristics and measurement protocol. Historical lineage remains available from this workspace. **历史工具回执** opens the earlier snapshot evaluation and generalization tools. See the [Chinese operating guide](docs/README.zh-CN.md#人工调度与-tool-maker-谱系).

Limitations: snapshot metrics are macro-center HPWL proxies, not routed PPA; native evidence covers one reviewed single-stage neighborhood, not the full chip; a cross-design certificate applies only to the retested snapshot. See the report's own limitations section for the exact scope.

## Development roadmap

| Stage | Planned work | How we will evaluate it |
| --- | --- | --- |
| 1. Reliable end-to-end tool use · active | Make worker setup reproducible, qualify more full-backend profiles, and improve input perception, checkpoint recovery and quality feedback. Package the Windows workbench once a new installation can complete a redistributable case. | On a fresh deployment, submit a mapped netlist from chat and inspect the routed DEF, preview, GDS and quality report. |
| 2. Tool creation from observed gaps | Give the Algorithm Agent a specific operation the dispatcher could not satisfy. Have it build and test a tool against a fixed baseline. | Compare physical metrics and cost on the same inputs and budget, then reuse the accepted tool on another task. |
| 3. Tool evolution and agent self-improvement | Upgrade a tool for new designs and evaluate changes to how the Algorithm Agent proposes and tests tools. | Check held-out designs and previous successes, track regressions and retain rollback to earlier versions. |

The [detailed roadmap](ROADMAP.md) and [qualification records](docs/QUALIFICATION.md) distinguish planned features from measured results.

## Contributing

Release users and contributors use the same workbench. To propose a change, fork the repository, create a branch and open a pull request against `main`. Invited collaborators can create their feature branches directly in this repository. Access to a compute worker is granted separately by its operator.

For a flow or tool issue, include the case ID, process and library revision, failed stage and relevant log excerpt. A new full-flow profile should include input and build hashes, routing evidence, DRC results, DEF readback and GDS verification. Share design files only when you have redistribution rights. EDAgent's original code is covered by the [MIT license](LICENSE); third-party tools and libraries retain their own terms.
