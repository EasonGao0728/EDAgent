# Deploying EDAgent

## Windows workstation

Follow the [PowerShell install commands](../README.md#1-install-and-open-the-workbench) from the repository root. The model adapter looks for Python at `.venv-agent/Scripts/python.exe`. The standalone workbench loads its pinned DeepSeek Harness packages from npm. A separate DSH desktop installation is optional. On subsequent launches, run `npm.cmd start` from the same checkout and open `http://127.0.0.1:4173/`.

Check the UI process and the worker separately from a second PowerShell window:

```powershell
Invoke-RestMethod http://127.0.0.1:4173/api/health
Invoke-RestMethod http://127.0.0.1:4173/api/remote-status
```

The first response should contain `ok: true` and `source: shared-dsh-main-agent`. The second reports `online`, available case IDs and current jobs. Before worker configuration, `online: false` is expected even when the UI opens normally.

## Connecting to an existing worker

1. Ask the operator which Linux host and non-root account already have access to the deployment and your case. In `%USERPROFILE%\.ssh\config`, map the supported alias to that machine, replacing the two sample values below.

   ```sshconfig
   Host eda-worker
       HostName worker.example.org
       User your-linux-account
   ```

2. Verify the host fingerprint with the operator on first connection. Run `ssh eda-worker id -u`, then `ssh -o BatchMode=yes eda-worker id -u`. Both should return the same nonzero UID. The second command checks that the workbench can connect without an interactive password prompt.
3. Use the operator-provided SSH alias, absolute worker directory ending in `/main-agent-remote-v1`, numeric non-root `server_uid`, and `enabled: true` in the desktop profile. Keep `local_fallback: false`. The deployed worker binds its service to its configured UID. To use a private copy of the [example profile](../environments/remote-server.json), set `$env:EDAGENT_REMOTE_PROFILE = "$env:USERPROFILE\.edagent\worker.json"` in PowerShell and start the workbench in that window. Set the optional `benchmark_root` to the authorized absolute Linux directory containing `designs/` when it differs from `/srv/benchmarks/iBench/benchmarks`. SSH keys belong in OpenSSH. A worker serving ordinary tasks needs the FIFO service from this revision. The optional bp_multi tools additionally require the [qualified research deployment](../research/bp_multi/README.md).
4. Recheck `/api/remote-status` after the status cache refreshes (about 20 seconds). Confirm that the desired full-backend case is included in `cases`. Then select it in the workbench and submit the task.

## Provisioning a new Linux worker

The public checkout contains the controller, adapters, validation code and case catalog. A new worker also needs these operator-provided components:

| Component | Expected location or check |
| --- | --- |
| Worker source and jobs | Install this checkout at `/srv/edagent/main-agent-remote-v1`. Give the authorized account space to create its run directories and preserve checkpoints. |
| Execution environment | Provide SSH, Python and the unprivileged Linux `bwrap` runtime used by [the native adapter](../macro_agent/remote_native.py). Long jobs use tmux. The research profile admits one job at a time with four CPU threads and an 8 GiB per-process address-space limit. |
| Native binaries | The worker checks the primary iEDA binary in `/srv/edagent/portable-runtime-v1` against its pinned digest. Full-flow profiles also check their router, CTS and native GDS exporter components under `environments/`. See [the Nangate45 backend](../macro_agent/swerv_backend.py) for the SWERV paths and checks. |
| Registered design | For the walkthrough, provision `cases/ibench/swerv_nangate45/` in the worker checkout with its manifest, netlist, SDC, configuration, matching technology/standard-cell/macro LEFs, Liberty files, macro-placement dependency and source provenance. The preflight checks the registered inputs. |
| Additional benchmark catalog | The input-audit probe uses `/srv/benchmarks/iBench/benchmarks`. The [case matrix](CASE_MATRIX.md) records the qualification level of individual designs. |

The Python and npm install commands install the desktop software. Provisioning a fresh worker still requires the compatible binaries and original design packages. The public source distribution includes neither the lab's registered SWERV bundle nor a ready-made worker image. Operators with their own build or netlist must qualify that combination before offering it as a full-backend profile. Pin source revisions and retain matching input and output digests.

## Placement evolution

Install the same worker modules as the desktop checkout, including `macro_agent/benchmark_placement.py` and `macro_agent/benchmark_pl_config.json`. Point `IEDA_BENCHMARK_ROOT` in the worker environment at the read-only iBench directory containing `designs/` and `common/`. The default is `/srv/benchmarks/iBench/benchmarks`. The inventory checks each design's placement manifest, audited DEF identity and LEFs. Provision the permitted public supplemental LEFs in `qualification-evidence/placement-pdks/<pdk>/lef/` using the existing library receipts. The worker writes each candidate into its own run directory and uses the same compiled iEDA source build as the placement evaluator. Archived dual-SRAM measurements and that protocol's downstream tools are needed for the routed PPA option.

The desktop offers the local Ollama model `qwen3.5:4b` and a measured-feedback policy. One campaign freezes its chosen case, programs, metric family and previously completed task evidence. Each candidate links to a dispatcher report. Reconnecting a campaign queries the same candidate and server job. The workbench reads permanent task and experience records under the run directory.

## Seven-stage iEDA and Innovus dispatch

The Sky130 dual-SRAM dispatcher runs on the configured worker. Install the Python modules and both Tcl files from `macro_agent/`. Provision the registered `cases/sky130_sram_pair` bundle and the frozen floorplan and configuration in `qualification-evidence/placement-fixtures/sky130_sram_pair/{result,config}`. The floorplan must match the digest of `iFP_result.def` in `placement_trial.py`. Install the pinned iEDA runtime, the macro partitioner from the case manifest and the Sky130 router in `environments/ieda-aes-router/`. Innovus requires an authorized installation and license accessible from the worker account, its login-shell environment, and the en_US.UTF-8 locale data. Selecting an archived iEDA placement variant also needs the existing source build.

The iEDA rule-check stage runs iDRC and checks routed net connectivity with iDB's native `isAllNetConnected()`. Install `macro_agent/dispatch_connectivity.cpp` and the official build described above, including its Ninja compilation database and `libidm.a`. The worker compiles the checker using that build and records its executable digest.

The pinned iSTA reader expects explicit bit entries for the six OpenRAM buses. The analysis stage verifies the registered SRAM Liberty digest, keeps the original timing tables at bus scope and enumerates all 150 bits in an analysis-local copy. The receipt identifies both Liberty files. The routed design and the Innovus timing libraries use their original pin names and bit indices.

The full-flow tab probes the worker for each native tool. License checkout is confirmed by execution. Each submission uses a persistent server job and a separate directory. The stage receipts record the engine, Tcl entry, executable, input and output DEF, and native report hashes. The desktop verifies the downloaded routed DEF. iSTA/iPower gives diagnostic timing and power without extracted SPEF. Innovus analysis gives post-route RC extraction, timing and vectorless power. Archived evolution campaigns retain their original scoring protocol.

After a failed seven-stage job, **从失败阶段重试** creates a separate attempt with the same selections. The worker verifies the preceding DEFs and raw report digests before reusing their receipts and running the remaining stages. The first attempt stays accessible. iPower uses an explicit 0.1 vectorless toggle and retains its activity-source report.

## Upstream resources and data rights

- [iEDA](https://github.com/OSCC-Project/iEDA) supplies the native physical-design tools. The tested research deployment uses a specific build.
- [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) supplies the agent runtime. The desktop npm versions are pinned in the lockfile.
- [OpenROAD-flow-scripts](https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts) provides selected public research libraries. [Library receipts](public-library-receipts.json) list exact revisions and hashes.
- Benchmark netlists, macro models, PDKs and executables have their own access and redistribution terms. The MIT license applies to original EDAgent code.
