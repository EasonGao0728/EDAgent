# Physical Design & Expert Knowledge Base (`research/physical_design_kb`)

> **Module Owner**: 汤彬武（东南大学 SRTP · 4. 物理设计与知识库）  
> **Design Principles**: `01 Traceable` · `02 Abstainable` · `03 Non-Overstepping` · `04 Evolvable`  
> **Zero-Invasive Integration**: Connects cleanly to `EDAgent` (`dsh/` & `macro_agent/`) with zero modifications to existing core workflows and zero third-party dependencies (Python 3.11+ stdlib + Node.js 24 ESM).

---

## Module Overview

| Directory | Scope | Status | Verification |
| :--- | :--- | :---: | :--- |
| `EDA-PD-01` | Macro-bearing benchmark inventory, input freeze, 2× static profiles, 40-cell stage matrix, 9 blockers (`UNKNOWN=0`), E4 DEF roundtrip L1/L3 | Local complete (E4-L2 pending server `/home >= 20 GB`) | `reports/SHA256SUMS.txt` |
| `EDA-PD-02` | Cross-module contract specification v1 + 3 Draft 2020-12 JSON Schemas (`knowledge_entry`, `retrieval_api`, `model_spec_template`) + reference validator | Ready for cross-module sign-off | `tests/test_pd02_contracts.py` (10/10 PASS) |
| `EDA-PD-03` | 48-entry verified expert knowledge base (`27a3bb7bb03c`), bilingual BM25 + 7-dim metadata + Fail-Closed version gate retriever & 76-query benchmark | 100% Complete | `Recall@3=1.00`, `no_match=1.00`, version interception `100%` (9/9 PASS) |
| `EDA-PD-04` | 19-rule formal `ModelSpec` catalog (`d9ee00273c1e`) + integer-DBU scanline geometry checker & 11-class conflict detector (`relaxed=false`) | 100% Complete | 19/19 rules, 11/11 `ABORT_SPEC_CONFLICT`, 4/4 iEDA parity tracks (6/6 PASS) |
| `EDA-PD-05` | 36-run development-set sweep matrix (`PASS=34 / CONFLICT=2`), safety-gated launcher, & empirical 5-run historical early-stop calibration | Offline scaffold ready (live sweep pending `/home >= 20 GB`) | `FSR=0.0`, `recall=1.0`, saved `11,401.61 s` (`95.61%`) (2/2 PASS) |
| `EDA-PD-06` | Dual-Layer Reflexion engine (1:1 aligned with `dsh/decision-context.mjs`), Failure Rework Protocol & 8-gate `HostPromotionGate` | Core engine & 2-round loop complete | Cross-task short-term leakage `0`, `10/10` adversarial attacks blocked (5/5 PASS) |
| `EDA-PD-07` | Two-tier RTL-family holdout freeze manifest (`9a7534ae93cc`, Tier-A `ariane` / Tier-B `blackparrot`), 3-arm ablation protocol, & paired statistics adapter | Protocol & scaffold complete (live runs pending `/home >= 20 GB`) | `0` holdout leaks, `5/5` Gate 3 probes blocked (9/9 PASS) |
| `EDA-PD-08` | Midterm asset packager (`86/120` verified KB entries incl. +36 M4 static expansion), 4-scene reproducible demo, offline HTML showcase & 12-slide defense deck | Local bundle complete (pre-filing patent draft excluded from public repo) | `119` upstream files verified, 86-entry 76Q/36Q regression `1.00` (7/7 PASS) |
| `EDA-PD-Bridge` | Zero-invasive Python + Node.js ESM integration bridge directly exercising `EDAgent/dsh/{context-manager,decision-context,tool-library}.mjs` & `macro_agent/{knowledge,algorithm_agent,geometry}.py` | 100% Complete | Python 7/7 + Node.js 6/6 dual-runtime PASS |

---

## Quick Verification

```bash
# 1. Verify zero-invasive Python + Node.js bridge against live EDAgent modules
cd research/physical_design_kb/EDA-PD-Bridge
python -B scripts/run_all.py

# 2. Verify EDA-PD-08 cross-module integrity (119 files), 86-entry KB regression, & 4-scene demo
cd ../EDA-PD-08
python -B scripts/run_all.py
```

> **Note on Public Repository Scope**: Pre-filing patent disclosure drafts and internal team coordination credentials are intentionally excluded from this public repository.
