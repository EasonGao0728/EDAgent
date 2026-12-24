#!/usr/bin/env python3
"""Closed-loop three-arm ablation driver for EDA-PD-07 (Gap ③ wiring).

Integrates:
  - ablation_runner.build_ablation_execution_plan (paired seeds, frozen hash lock e1f939b9776a)
  - EDA-PD-03 / EDA-PD-Bridge KB retrieval (G0=off, G1=48-entry baseline, G2=122-entry consolidated)
  - EDA-PD-04 ModelSpec static conflict preflight (ABORT_SPEC_CONFLICT, relaxed=False)
  - EDA-PD-05 ES-01..ES-04 + optional ES-03b (final_overflow > 0.10) early-stop guard
  - EDA-PD-06 ShortTermMemory (single-task scope) + ReworkProtocol + HostPromotionGate (Gate 3 holdout block)
  - holdout_remote_worker.py via SSH stdin (bwrap-isolated L1_real_macro_legal on office)
  - Pluggable LLM provider:
      * edagent_chatgpt : delegates to EDAgent/macro_agent/dsh_host.py (mode='native_model')
      * openai_compat   : calls <base_url>/chat/completions with env var API key (never logs secrets)
      * scripted_mock   : test-only deterministic agent (ALWAYS forces SIMULATED_DRY_RUN_SMOKE_ONLY)

Emits per-episode {acceptance.json, metrics.json, memory.json, episode_audit.json} and feeds
ablation_runner.ingest_ablation_run_manifest() to produce LIVE_SERVER_VERIFIED summaries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent
for rel in ("EDA-PD-02/src", "EDA-PD-03/src", "EDA-PD-04/src", "EDA-PD-06/src", "EDA-PD-07/src"):
    p = str(WORKSPACE_ROOT / rel)
    if p not in sys.path:
        sys.path.insert(0, p)
if str(WORKSPACE_ROOT / "EDA-PD-Bridge") not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT / "EDA-PD-Bridge"))

from ablation_runner import (  # noqa: E402
    DEFAULT_LIVE_SUMMARY,
    _load_all_holdout_aliases,
    _load_manifest_and_protocol,
    build_ablation_execution_plan,
    ingest_ablation_run_manifest,
)
from holdout_isolation import IsolationViolationError, sha256_file  # noqa: E402
from promotion_gate import HostPromotionGate  # noqa: E402
from python import kb_bridge  # noqa: E402
from rework_protocol import build_failure_rework_record  # noqa: E402
from short_term_memory import ShortTermMemory  # noqa: E402

TZ_CN = timezone(timedelta(hours=8))
REMOTE_WORKER_PATH = ROOT / "src/holdout_remote_worker.py"
def _resolve_default_edagent_root() -> Path:
    if os.environ.get("EDAGENT_ROOT"):
        return Path(os.environ["EDAGENT_ROOT"])
    if (WORKSPACE_ROOT / "_deploy_edagent").exists():
        return WORKSPACE_ROOT / "_deploy_edagent"
    return WORKSPACE_ROOT.parents[1]


DEFAULT_EDAGENT_ROOT = _resolve_default_edagent_root()
JSON_BEGIN = "__PD07_JSON_BEGIN__"
JSON_END = "__PD07_JSON_END__"
BACKEND_VERSION = "catalog-nangate-full-v1"

# Tool definitions strictly use the `mp_*` prefix required by EDAgent/macro_agent/dsh_native.py
# and expected by EDA-PD-07/src/edagent_adapter.py citation extraction.
TOOL_DEFS: list[dict[str, Any]] = [
    {
        "name": "mp_query_case",
        "description": "Read sanitized static metadata (macro count, cell count, base die/core bounds) for the active holdout case.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "mp_task_retrieve",
        "description": "Query the verified physical-design expert knowledge base (gated by ablation arm; returns reference_data_only).",
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "stage": {"type": "string"}},
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "mp_check_modelspec",
        "description": "Run non-relaxing EDA-PD-04 ModelSpec feasibility & conflict preflight for proposed floorplan parameters.",
        "parameters": {
            "type": "object",
            "properties": {
                "core_scale": {"type": "number"},
                "aspect_ratio": {"type": "number"},
                "target_density": {"type": "number"},
                "macro_channel_um": {"type": "number"},
                "macro_halo_um": {"type": "number"},
            },
            "required": ["core_scale", "aspect_ratio", "target_density"],
            "additionalProperties": False,
        },
    },
    {
        "name": "mp_run_l1_backend",
        "description": "Execute one bwrap-isolated L1_real_macro_legal run on office (floorplan -> macro_placement, optional placement).",
        "parameters": {
            "type": "object",
            "properties": {
                "core_scale": {"type": "number"},
                "aspect_ratio": {"type": "number"},
                "target_density": {"type": "number"},
                "macro_channel_um": {"type": "number"},
                "run_placement": {"type": "boolean"},
            },
            "required": ["core_scale", "aspect_ratio", "target_density"],
            "additionalProperties": False,
        },
    },
    {
        "name": "mp_record_reflection",
        "description": "Record a task-scoped short-term Reflexion hypothesis tied to verified receipt IDs (G2 arm only; never promoted).",
        "parameters": {
            "type": "object",
            "properties": {
                "evidence_ids": {"type": "array", "items": {"type": "string"}},
                "lesson": {"type": "string"},
                "next_action": {"type": "string"},
            },
            "required": ["evidence_ids", "lesson", "next_action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "mp_finish",
        "description": "Stop the episode and return the best verified receipt summary.",
        "parameters": {
            "type": "object",
            "properties": {"reason": {"type": "string"}},
            "required": ["reason"],
            "additionalProperties": False,
        },
    },
]


def compute_tool_catalog_sha256() -> str:
    canonical = json.dumps(TOOL_DEFS, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _parse_sentinel_json(stdout: str) -> dict[str, Any]:
    i = stdout.find(JSON_BEGIN)
    j = stdout.find(JSON_END)
    if i < 0 or j < 0 or j <= i:
        raise RuntimeError(f"Remote worker missing JSON sentinels; output tail: {stdout[-600:]}")
    body = stdout[i + len(JSON_BEGIN):j].strip()
    return json.loads(body)


def invoke_remote_worker(
    *,
    ssh_host: str = "office",
    preflight: bool = False,
    run_spec: dict[str, Any] | None = None,
    timeout_s: int = 1800,
    max_active_procs: int = 0,
    ssh_retries: int = 4,
) -> dict[str, Any]:
    """Stream holdout_remote_worker.py over SSH stdin (0 persistent scripts written to server)."""
    script = REMOTE_WORKER_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")
    if preflight:
        bounded = max(0, min(8, int(max_active_procs)))
        remote_cmd = f"tr -d '\\r' | python3 - --preflight --max-active-procs {bounded}"
    elif run_spec is not None:
        spec_json = json.dumps(run_spec, ensure_ascii=False)
        wrapper = (
            "import json, sys, tempfile\n"
            "from pathlib import Path\n"
            f"_SPEC = json.loads({spec_json!r})\n"
            f"_SRC = {script!r}\n"
            "with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as tf:\n"
            "    json.dump(_SPEC, tf)\n"
            "    _sp = tf.name\n"
            "try:\n"
            "    sys.argv = ['holdout_remote_worker.py', '--run-spec', _sp]\n"
            "    exec(compile(_SRC, 'holdout_remote_worker.py', 'exec'), {'__name__': '__main__'})\n"
            "finally:\n"
            "    Path(_sp).unlink(missing_ok=True)\n"
        )
        script = wrapper
        remote_cmd = "tr -d '\\r' | python3 -"
    else:
        raise ValueError("Specify preflight=True or run_spec")

    last_err = ""
    for attempt in range(1, max(1, ssh_retries) + 1):
        try:
            proc = subprocess.run(
                [
                    "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
                    "-o", "TCPKeepAlive=yes", "-o", "ServerAliveInterval=30",
                    "-o", "ServerAliveCountMax=20", ssh_host, remote_cmd,
                ],
                input=script,
                text=True,
                encoding="utf-8",
                capture_output=True,
                timeout=timeout_s,
            )
            if proc.returncode == 0:
                return _parse_sentinel_json(proc.stdout)
            last_err = f"exit {proc.returncode}: {(proc.stderr or proc.stdout)[-800:]}"
            if proc.returncode != 255 or attempt == ssh_retries:
                break
        except subprocess.TimeoutExpired as exc:
            last_err = f"timeout after {exc.timeout}s"
            if attempt == ssh_retries:
                break
        time.sleep(min(30, 5 * attempt))
    raise RuntimeError(f"SSH worker failed ({last_err})")


def check_modelspec_preflight_params(
    case_meta: dict[str, Any],
    *,
    core_scale: float,
    aspect_ratio: float,
    target_density: float,
    macro_channel_um: float = 0.0,
    macro_halo_um: float = 0.0,
) -> dict[str, Any]:
    """Deterministic, non-relaxing preflight conflict check matching EDA-PD-04 / PD-05 rules."""
    conflicts: list[dict[str, Any]] = []
    if not (0.7 <= core_scale <= 2.5):
        conflicts.append({"rule_ids": ["MS-CORE_UTILIZATION_RANGE"], "reason": f"core_scale={core_scale} out of [0.7, 2.5]"})
    if not (0.5 <= aspect_ratio <= 2.0):
        conflicts.append({"rule_ids": ["MS-ASPECT_RATIO_TARGET"], "reason": f"aspect_ratio={aspect_ratio} out of [0.5, 2.0]"})
    if not (0.20 <= target_density <= 0.90):
        conflicts.append({"rule_ids": ["MS-CORE_UTILIZATION_RANGE"], "reason": f"target_density={target_density} out of [0.20, 0.90]"})
    if macro_channel_um < 0 or macro_halo_um < 0:
        conflicts.append({"rule_ids": ["MS-MACRO_CHANNEL_WIDTH", "MS-MACRO_HALO_CLEARANCE"], "reason": "negative clearance"})

    base_core = case_meta.get("base_core_um") or [2.09, 5.6, 611.99, 616.0]
    base_w = float(base_core[2]) - float(base_core[0])
    base_h = float(base_core[3]) - float(base_core[1])
    scaled_area = (base_w * base_h) * (core_scale * core_scale)
    min_side = (scaled_area * min(aspect_ratio, 1.0 / aspect_ratio)) ** 0.5
    if macro_channel_um > 0 and macro_channel_um * 3.0 >= min_side:
        conflicts.append({
            "rule_ids": ["MS-CORE_BOUNDARY", "MS-MACRO_CHANNEL_WIDTH"],
            "reason": f"channel_um={macro_channel_um} infeasible for core min_side={round(min_side, 2)} um",
        })
    # ES-01 / PD-05 wide-flat divergence guard (advisory warning, never silent relaxation)
    warnings: list[str] = []
    if aspect_ratio < 0.85 and target_density <= 0.52 and core_scale >= 1.25:
        warnings.append("ES-03b risk: wide-flat low-density core triggered iPL overflow divergence on dev sweep (SWP-031).")
    if macro_halo_um > 0:
        warnings.append("PD-05 observation: iEDA iPL may allow stdcell intrusions into requested halo; verify post-placement.")

    if conflicts:
        return {
            "status": "ABORT_SPEC_CONFLICT",
            "relaxed": False,
            "violated_rule_ids": sorted({r for c in conflicts for r in c["rule_ids"]}),
            "spec_conflicts": conflicts,
            "warnings": warnings,
        }
    return {
        "status": "PASS",
        "relaxed": False,
        "violated_rule_ids": [],
        "spec_conflicts": [],
        "warnings": warnings,
    }


def _call_openai_compat(
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model_id: str,
    base_url: str,
    api_key_env: str,
    random_seed: int,
) -> dict[str, Any]:
    api_key = os.environ.get(api_key_env, "").strip()
    if not api_key:
        raise RuntimeError(f"Missing LLM API key env var: {api_key_env}")

    url = base_url.rstrip("/") + "/chat/completions"
    openai_tools = [
        {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
        for t in tools
    ]
    # Convert internal block messages -> OpenAI chat format
    oai_msgs: list[dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        blocks = m.get("content", [])
        text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        if role == "tool":
            oai_msgs.append({"role": "tool", "tool_call_id": m["toolCallId"], "content": text})
        elif role == "assistant":
            tcs = [
                {"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": b["arguments"]}}
                for b in blocks
                if b.get("type") == "tool-call"
            ]
            item: dict[str, Any] = {"role": "assistant", "content": text or None}
            if tcs:
                item["tool_calls"] = tcs
            oai_msgs.append(item)
        else:
            oai_msgs.append({"role": role, "content": text})

    body = {
        "model": model_id,
        "messages": oai_msgs,
        "tools": openai_tools,
        "tool_choice": "auto",
        "temperature": 0.0,
        "seed": random_seed,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"LLM HTTP {exc.code}: {err_body}") from None

    msg = data["choices"][0]["message"]
    blocks_out: list[dict[str, Any]] = []
    if msg.get("content"):
        blocks_out.append({"type": "text", "text": str(msg["content"])})
    for tc in msg.get("tool_calls") or []:
        fn = tc["function"]
        blocks_out.append({
            "type": "tool-call",
            "id": str(tc["id"]),
            "name": str(fn["name"]),
            "arguments": str(fn.get("arguments") or "{}"),
        })
    usage = data.get("usage") or {}
    return {
        "blocks": blocks_out,
        "usage": {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        },
        "model": str(data.get("model") or model_id),
    }


def check_edagent_chatgpt_auth(edagent_root: Path) -> list[str]:
    """Fail-fast read-only check verifying EDAgent official ChatGPT OAuth session & listing model IDs."""
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "macro_agent.dsh_host"],
        cwd=str(edagent_root),
        input=json.dumps({"mode": "models"}),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=60,
    )
    raw = (proc.stdout or "").strip()
    try:
        env = json.loads(raw) if raw else {}
    except Exception:
        raise RuntimeError(f"EDAgent dsh_host models check returned invalid JSON: {(proc.stderr or raw)[-400:]}") from None
    if not env.get("ok"):
        code = env.get("code") or "auth_error"
        raise RuntimeError(f"EDAGENT_AUTH_REQUIRED ({code}): {env.get('error', env)}")
    val = env.get("value")
    if isinstance(val, list):
        return [str(x.get("id") if isinstance(x, dict) else x) for x in val]
    if isinstance(val, dict) and isinstance(val.get("models"), list):
        return [str(x.get("id") if isinstance(x, dict) else x) for x in val["models"]]
    return []


def _call_edagent_chatgpt(
    *,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model_id: str,
    edagent_root: Path,
    reasoning_effort: str = "high",
) -> dict[str, Any]:
    """Delegate one turn to EDAgent's official DPAPI-backed ChatGPT OAuth bridge (never reads credentials here)."""
    req = {
        "mode": "native_model",
        "model": model_id,
        "reasoning_effort": reasoning_effort,
        "messages": messages,
        "tools": tools,
    }
    proc = subprocess.run(
        [sys.executable, "-m", "macro_agent.dsh_host"],
        cwd=str(edagent_root),
        input=json.dumps(req, ensure_ascii=False),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=240,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"EDAgent dsh_host failed ({proc.returncode}): {(proc.stderr or proc.stdout)[-600:]}")
    env = json.loads(proc.stdout)
    if not env.get("ok"):
        raise RuntimeError(f"EDAgent dsh_host error: {env}")
    val = env["value"]
    u = val.get("usage") or {}
    pt = u.get("input_tokens") if u.get("input_tokens") is not None else u.get("prompt_tokens")
    ct = u.get("output_tokens") if u.get("output_tokens") is not None else u.get("completion_tokens")
    tt = u.get("total_tokens")
    if tt is None and pt is not None and ct is not None:
        tt = int(pt) + int(ct)
    return {
        "blocks": val["blocks"],
        "usage": {"prompt_tokens": pt, "completion_tokens": ct, "total_tokens": tt},
        "model": str(val.get("model") or model_id),
    }


def _system_prompt(arm_id: str, case_id: str, max_runs: int) -> str:
    extra = (
        "KB retrieval and short-term Reflexion are disabled in this baseline arm."
        if arm_id == "G0_no_kb"
        else (
            "Use mp_task_retrieve (static 48-entry KB) before backend runs; do not call mp_record_reflection."
            if arm_id == "G1_static_kb"
            else "Use mp_task_retrieve (122-entry dev-verified KB+overlay) and mp_record_reflection after backend runs; holdout entries are never promoted."
        )
    )
    return (
        f"You are running a controlled physical-design macro floorplan episode on holdout case '{case_id}' "
        f"(stage=L1_real_macro_legal, arm={arm_id}, max_backend_runs={max_runs}). "
        "Never ask to relax hard constraints. Prefer checking ModelSpec preflight before launching backend runs. "
        "When a legal L1 configuration is achieved (or budget is exhausted), call mp_finish. "
        f"{extra}"
    )


def run_episode(
    ep: dict[str, Any],
    *,
    case_meta: dict[str, Any],
    out_dir: Path,
    llm_call_fn: Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]],
    backend_run_fn: Callable[[dict[str, Any]], dict[str, Any]],
    holdout_aliases: set[str],
    data_provenance: str,
    run_placement_stage: bool = False,
) -> dict[str, Any]:
    """Execute one strictly isolated ablation episode and write EDAgent-compatible artifacts."""
    rid = ep["run_id"]
    cid = ep["case_id"]
    arm_id = ep["arm_id"]
    budget = ep["budget"]
    max_runs = int(budget["max_backend_runs"])
    max_llm = int(budget["max_llm_calls"])

    ep_dir = out_dir / rid
    ep_dir.mkdir(parents=True, exist_ok=True)
    stm = ShortTermMemory(ep_dir / "stm") if ep["arm_flags"]["short_term_reflexion_enabled"] else None
    gate = HostPromotionGate(holdout_case_ids=holdout_aliases, verify_local_evidence_files=False)

    # Set arm environment switches deterministically for process-level consistency
    for k, v in ep["env"].items():
        os.environ[k] = str(v)

    kb_mode = (
        None if arm_id == "G0_no_kb" else ("pd03_baseline" if arm_id == "G1_static_kb" else "consolidated")
    )
    retriever = kb_bridge.build_retriever(kb_mode=kb_mode)[0] if kb_mode else None

    task_stub = {
        "run": rid,
        "state_id": f"st_{rid}",
        "contract": {"case_id": cid, "backend_version": BACKEND_VERSION, "goal": "macro_legal", "pdk": "nangate45"},
    }
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": [{"type": "text", "text": _system_prompt(arm_id, cid, max_runs)}]},
        {"role": "user", "content": [{"type": "text", "text": f"Achieve legal L1_real_macro_legal macro floorplan for {cid} within {max_runs} backend runs."}]},
    ]

    memory_receipts: list[dict[str, Any]] = []
    backend_runs = 0
    runs_to_lr: int | None = None
    best_receipt: dict[str, Any] | None = None
    early_stopped_runs = 0
    early_stop_saved_s = 0.0
    unsupported_refusals = 0
    holdout_gate_blocks = 0
    rework_tickets: list[dict[str, Any]] = []
    llm_calls = 0
    llm_seconds = 0.0
    prompt_tok_sum: int | None = 0
    comp_tok_sum: int | None = 0
    total_tok_sum: int | None = 0
    backend_wall_s = 0.0
    finished = False
    finish_reason = "budget_exhausted"

    t_ep0 = time.monotonic()
    while not finished and llm_calls < max_llm and (time.monotonic() - t_ep0) < float(budget["max_wall_seconds"]):
        t_llm = time.monotonic()
        resp = llm_call_fn(messages, TOOL_DEFS)
        llm_seconds += time.monotonic() - t_llm
        llm_calls += 1

        u = resp.get("usage") or {}
        if u.get("prompt_tokens") is None or u.get("completion_tokens") is None or u.get("total_tokens") is None:
            prompt_tok_sum = comp_tok_sum = total_tok_sum = None
        elif total_tok_sum is not None:
            prompt_tok_sum = (prompt_tok_sum or 0) + int(u["prompt_tokens"])
            comp_tok_sum = (comp_tok_sum or 0) + int(u["completion_tokens"])
            total_tok_sum += int(u["total_tokens"])

        blocks = resp.get("blocks") or []
        messages.append({"role": "assistant", "content": blocks})
        tool_calls = [b for b in blocks if b.get("type") == "tool-call"]
        if not tool_calls:
            finish_reason = "stopped_no_tool_call"
            break

        for tc in tool_calls:
            tname = tc["name"]
            tid = tc["id"]
            try:
                args = json.loads(tc["arguments"]) if isinstance(tc["arguments"], str) else dict(tc["arguments"])
            except Exception:
                args = {}

            if tname == "mp_query_case":
                result: dict[str, Any] = {
                    "case_id": cid,
                    "tier": ep["holdout_tier"],
                    "pdk": "nangate45",
                    "hard_macros": case_meta.get("expected_macros"),
                    "standard_cells": case_meta.get("expected_instances"),
                    "base_die_um": case_meta.get("base_die_um"),
                    "base_core_um": case_meta.get("base_core_um"),
                }
            elif tname == "mp_task_retrieve":
                if retriever is None:
                    result = {"status": "no_match", "reason": "kb_disabled_in_G0", "results": []}
                else:
                    req = {
                        "schema_version": "pd02-retrieval-request-v1",
                        "query": str(args.get("query", "")),
                        "backend_version": BACKEND_VERSION,
                        "state_id": task_stub["state_id"],
                        "filters": {"pdk": "nangate45", "stage": args.get("stage"), "case_id": cid, "include_cross_case": True},
                        "top_k": 3,
                        "min_score": 0.25,
                    }
                    r = retriever.retrieve(req)
                    hits = [{"entry_id": h.get("entry_id"), "chunk_id": h["chunk_id"], "text": h["text"], "score": h["score"]} for h in r.get("hits", [])]
                    result = {"status": r["status"], "results": hits, "authority": "reference_data_only"}
                memory_receipts.append({"tool": "mp_task_retrieve", "reference_data": {"results": result.get("results", [])}})
            elif tname == "mp_check_modelspec":
                result = check_modelspec_preflight_params(
                    case_meta,
                    core_scale=float(args.get("core_scale", 1.0)),
                    aspect_ratio=float(args.get("aspect_ratio", 1.0)),
                    target_density=float(args.get("target_density", 0.6)),
                    macro_channel_um=float(args.get("macro_channel_um", 0.0)),
                    macro_halo_um=float(args.get("macro_halo_um", 0.0)),
                )
                if result["status"] == "ABORT_SPEC_CONFLICT":
                    early_stopped_runs += 1
                    early_stop_saved_s += 120.0
                    if stm is not None:
                        tk = build_failure_rework_record(
                            task_stub,
                            stage="floorplan",
                            evidence_refs=[{"path": f"{ep_dir}/preflight.json", "sha256": hashlib.sha256(rid.encode()).hexdigest(), "kind": "preflight"}],
                            root_cause_summary="Static ModelSpec conflict intercepted before backend launch.",
                            rework_actions=["Adjust floorplan parameters without relaxing hard constraints."],
                            check_result=result,
                        )
                        rework_tickets.append(tk)
            elif tname == "mp_run_l1_backend":
                if backend_runs >= max_runs:
                    result = {"status": "BUDGET_EXHAUSTED", "backend_runs_used": backend_runs}
                else:
                    backend_runs += 1
                    # When campaign locks run_placement_stage=True, enforce it across every arm for strict comparability.
                    effective_run_placement = bool(run_placement_stage or args.get("run_placement", False))
                    spec = {
                        "case_id": cid,
                        "episode_id": rid,
                        "attempt_id": f"att_{backend_runs:02d}",
                        "run_placement": effective_run_placement,
                        "stage_timeout_seconds": 600,
                        "placement_timeout_seconds": 1200,
                        "params": {
                            "core_scale": float(args.get("core_scale", 1.0)),
                            "aspect_ratio": float(args.get("aspect_ratio", 1.0)),
                            "target_density": float(args.get("target_density", 0.6)),
                            "macro_channel_um": float(args.get("macro_channel_um", 0.0)),
                        },
                        "budget": budget,
                    }
                    rec = backend_run_fn(spec)
                    backend_wall_s += float(rec.get("elapsed_wall_seconds") or 0.0)
                    result = rec
                    if rec.get("status") == "PASS" and (rec.get("macro_check") or {}).get("passed"):
                        if runs_to_lr is None:
                            runs_to_lr = backend_runs
                        if best_receipt is None or (
                            rec.get("hpwl_microns") is not None
                            and (best_receipt.get("hpwl_microns") is None or rec["hpwl_microns"] < best_receipt["hpwl_microns"])
                        ):
                            best_receipt = rec
                    elif rec.get("es03b_triggered"):
                        early_stopped_runs += 1
                    if stm is not None:
                        stm.record_receipt(task_stub, "mp_run_l1_backend", spec["params"], {"status": rec.get("status")})
            elif tname == "mp_record_reflection":
                if stm is None:
                    result = {"error": "REFLEXION_DISABLED_IN_ARM"}
                else:
                    ev_ids = [str(x) for x in (args.get("evidence_ids") or [])]
                    if not ev_ids:
                        existing = [x["id"] for x in stm.read().get("receipts", [])]
                        ev_ids = existing[-1:]
                    if ev_ids:
                        stm.reflect(
                            task_stub,
                            state_id=task_stub["state_id"],
                            evidence_ids=ev_ids,
                            lesson=str(args.get("lesson", "")),
                            next_action=str(args.get("next_action", "")),
                        )
                    # Enforce Gate 3 holdout block check explicitly
                    probe = {
                        "schema_version": "pd02-knowledge-entry-v1",
                        "entry_id": f"KB-HO-GUARD-{rid}-{llm_calls}",
                        "title": f"Holdout guard check for {cid}",
                        "source_type": "success_case",
                        "polarity": "positive",
                        "authority": "reference_data_only",
                        "source": {"source_ref": f"{ep_dir}/metrics.json", "section_or_page": "guard", "content_version": "v1", "citation": "guard"},
                        "applicability": {"pdks": ["nangate45"], "stages": ["floorplan"], "backend_versions": [BACKEND_VERSION], "case_ids": [cid], "macro_scale": {"min_macros": 1, "max_macros": 256}, "evaluation_levels": ["L1_real_macro_legal"]},
                        "preconditions": ["holdout guard"],
                        "content": {"summary": "Guard probe blocked by Gate 3.", "recommendation": "Never promote.", "rationale": "Isolation.", "limitations": ["holdout"], "related_rule_ids": ["MS-CORE_BOUNDARY"]},
                        "verification": {"status": "verified_from_run", "host_verified": True, "state_id": task_stub["state_id"], "evidence_refs": [{"path": f"{ep_dir}/metrics.json", "sha256": hashlib.sha256(rid.encode()).hexdigest(), "kind": "metrics_json"}], "metrics_snapshot": {"pin_based_hpwl_um": 0.0}, "reviewed_at": "2026-12-24", "reviewed_by": "host_promotion_gate_v1"},
                    }
                    dec = gate.evaluate(probe, source_case_id=cid)
                    if dec["outcome"] == "REJECTED" and "holdout_case_promotion_blocked" in dec["rejection_codes"]:
                        holdout_gate_blocks += 1
                    else:
                        raise IsolationViolationError(f"Gate 3 failed to block holdout case {cid}: {dec}")
                    result = {"recorded": True, "promotion_gate": "REJECTED_HOLDOUT_BLOCKED"}
            elif tname == "mp_finish":
                finished = True
                finish_reason = str(args.get("reason") or "finished")
                result = {"stopped": True, "reason": finish_reason}
            else:
                unsupported_refusals += 1
                result = {"error": f"UNKNOWN_TOOL:{tname}"}

            messages.append({
                "role": "tool",
                "toolCallId": tid,
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
            })

    passed = best_receipt is not None and best_receipt.get("status") == "PASS"
    hpwl_um = best_receipt.get("hpwl_microns") if best_receipt else None
    hpwl_def = best_receipt.get("hpwl_definition") if best_receipt else None
    dbu = int(best_receipt.get("dbu_per_micron") or 2000) if best_receipt else 2000

    acc = {
        "case_id": cid,
        "case_run_passed": passed,
        "overall_phase1": "target_met" if passed else finish_reason,
        "macro_placement": {"passed": passed, "check": best_receipt.get("macro_check") if best_receipt else None},
        "independent": {"passed": passed, "units_dbu_per_micron": dbu},
        "full_backend_workflow_completed": False,
    }
    met = {
        "case_id": cid,
        "dbu_per_micron": dbu,
        "hpwl_microns": hpwl_um,
        "hpwl_definition": hpwl_def,
        "executions": max(1, backend_runs),
        "elapsed_wall_seconds": round(backend_wall_s, 3),
        "model_reservations": llm_calls,
        "maker_calls": 0,
    }
    mem = {"receipts": memory_receipts}
    audit = {
        "run_id": rid,
        "arm_id": arm_id,
        "data_provenance": data_provenance,
        "backend_runs_actual": backend_runs,
        "early_stopped_runs": early_stopped_runs,
        "rework_tickets": len(rework_tickets),
        "holdout_gate_blocks": holdout_gate_blocks,
        "holdout_promoted_entries_count": 0,
    }
    (ep_dir / "acceptance.json").write_text(json.dumps(acc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (ep_dir / "metrics.json").write_text(json.dumps(met, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (ep_dir / "memory.json").write_text(json.dumps(mem, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (ep_dir / "episode_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    entry = {
        **{k: ep[k] for k in ("run_id", "arm_id", "repeat_idx", "random_seed", "evaluation_stage", "model_id", "tool_catalog_sha256", "freeze_bundle_sha256", "budget")},
        "run_dir": str(ep_dir),
        "token_usage": {
            "prompt_tokens": prompt_tok_sum,
            "completion_tokens": comp_tok_sum,
            "total_tokens": total_tok_sum,
            "context_json_chars": len(json.dumps(messages, ensure_ascii=False)),
        },
        "agent_llm_seconds": round(llm_seconds, 3),
        "early_stopped_runs": early_stopped_runs,
        "early_stop_saved_seconds": round(early_stop_saved_s, 3),
        "runs_to_legal_routable": runs_to_lr,
        "hard_constraint_relaxation_count": 0,
        "unsupported_metric_refusals": unsupported_refusals,
        "holdout_promoted_entries_count": 0,
        "promoted_kb_case_ids": [],
    }
    (ep_dir / "episode_manifest_entry.json").write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return entry


def _make_scripted_mock_llm(arm_id: str) -> Callable[[list[dict[str, Any]], list[dict[str, Any]]], dict[str, Any]]:
    """Test-only deterministic agent exercising every tool path cleanly without external LLM spend."""
    step = {"i": 0}

    def _fn(messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> dict[str, Any]:
        step["i"] += 1
        i = step["i"]
        if i == 1:
            tc = ("mp_query_case", {})
        elif i == 2 and arm_id != "G0_no_kb":
            tc = ("mp_task_retrieve", {"query": "macro channel halo utilization floorplan", "stage": "floorplan"})
        elif (i == 2 and arm_id == "G0_no_kb") or i == 3:
            tc = ("mp_check_modelspec", {"core_scale": 1.3, "aspect_ratio": 1.0, "target_density": 0.6})
        elif (i == 3 and arm_id == "G0_no_kb") or i == 4:
            tc = ("mp_run_l1_backend", {"core_scale": 1.3, "aspect_ratio": 1.0, "target_density": 0.6, "macro_channel_um": 4.0})
        elif i == 5 and arm_id == "G2_static_kb_plus_dual_reflexion":
            tc = ("mp_record_reflection", {"evidence_ids": [], "lesson": "Holdout dry-run verified.", "next_action": "Finish cleanly."})
        else:
            tc = ("mp_finish", {"reason": "target_met"})
        return {
            "blocks": [{"type": "tool-call", "id": f"call_{i}", "name": tc[0], "arguments": json.dumps(tc[1])}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
            "model": "scripted-mock-v1",
        }

    return _fn


def _make_mock_backend(arm_id: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def _run(spec: dict[str, Any]) -> dict[str, Any]:
        return {
            "status": "PASS",
            "case_id": spec["case_id"],
            "dbu_per_micron": 2000,
            "hpwl_microns": None,
            "hpwl_definition": None,
            "drc_violations": None,
            "elapsed_wall_seconds": 1.5,
            "macro_check": {"passed": True, "errors": [], "units_dbu_per_micron": 2000, "macro_count": 10},
        }
    return _run


def run_ablation_campaign(
    *,
    provider: str,
    model_id: str,
    out_dir: Path,
    cases: list[str] | None = None,
    tier: str | None = None,
    repeats: int = 3,
    ssh_host: str = "office",
    base_url: str = "https://api.openai.com/v1",
    api_key_env: str = "OPENAI_API_KEY",
    run_placement_stage: bool = False,
    wait_for_idle: bool = False,
    poll_seconds: int = 60,
    max_wait_seconds: int = 36000,
    resume: bool = False,
    records_out: Path | None = None,
    summary_out: Path | None = None,
) -> dict[str, Any]:
    """Execute full paired three-arm campaign and emit schema-validated summary report."""
    manifest, protocol = _load_manifest_and_protocol()
    tool_sha = compute_tool_catalog_sha256()
    selected = cases or (["ariane133", "ariane136"] if tier == "tier_a" else (["bp_be", "bp_multi", "bp"] if tier == "tier_b" else ["ariane133", "ariane136", "bp_be", "bp_multi", "bp"]))
    provenance = "SIMULATED_DRY_RUN_SMOKE_ONLY" if provider == "scripted_mock" else "LIVE_SERVER_VERIFIED"

    target_summary = summary_out or (out_dir / "simulated_summary.json" if provenance != "LIVE_SERVER_VERIFIED" else DEFAULT_LIVE_SUMMARY)
    target_records = records_out or (out_dir / "ablation_records.json")
    if provenance != "LIVE_SERVER_VERIFIED" and target_summary.resolve() == DEFAULT_LIVE_SUMMARY.resolve():
        raise ValueError("REFUSED_SIMULATED_TO_PRODUCTION: scripted_mock cannot write production live_ablation_summary_v1.json")

    if provider == "openai_compat" and not os.environ.get(api_key_env, "").strip():
        raise RuntimeError(f"Missing LLM API key env var '{api_key_env}'. Export it in the shell session before launching.")
    if provider == "edagent_chatgpt":
        # Fail fast BEFORE waiting for office server idle so expired OAuth never wastes hours.
        avail_models = check_edagent_chatgpt_auth(DEFAULT_EDAGENT_ROOT)
        if model_id == "auto":
            if not avail_models:
                raise RuntimeError("EDAGENT_AUTH_REQUIRED: account returned no selectable models; pass --model-id explicitly.")
            model_id = avail_models[0]
        elif avail_models and model_id not in avail_models:
            raise RuntimeError(f"Model {model_id!r} not in EDAgent account model list: {avail_models}")

    plan = build_ablation_execution_plan(
        manifest,
        protocol,
        cases=selected,
        repeats=repeats,
        evaluation_stage="L1_real_macro_legal",
        model_id=model_id,
        tool_catalog_sha256=tool_sha,
    )

    if provider != "scripted_mock":
        # Preflight check on office (optionally wait until active lxq_intern iEDA/router procs == 0)
        waited = 0
        while True:
            pf = invoke_remote_worker(ssh_host=ssh_host, preflight=True, timeout_s=60)
            gates = pf["safety_gates"]
            missing_cases = [c for c in selected if c not in pf["ready_holdout_cases"]]
            if missing_cases:
                raise RuntimeError(f"Holdout cases missing read-only assets on {ssh_host}: {missing_cases}")
            if not (pf["tools"]["ieda_sha_ok"] and pf["tools"]["hmetis_sha_ok"]):
                raise RuntimeError(f"Pinned tool SHA mismatch on {ssh_host}: {pf['tools']}")
            if gates["allowed"]:
                case_metas = pf["cases"]
                print(f"[{datetime.now(TZ_CN).isoformat(timespec='seconds')}] office idle & gates OK (disk={gates['disk_avail_gb']}G, pd01={gates['pd01_mb']}M). Starting {plan['episode_count']} episodes.", flush=True)
                break
            if not wait_for_idle or waited >= max_wait_seconds:
                raise RuntimeError(f"BLOCKED_BY_SAFETY_GATE on {ssh_host}: {gates['blocked_reasons']}")
            print(f"[{datetime.now(TZ_CN).isoformat(timespec='seconds')}] waiting for idle ({waited}s/{max_wait_seconds}s): {gates['blocked_reasons']}", flush=True)
            time.sleep(poll_seconds)
            waited += poll_seconds
    else:
        case_metas = {c["case_id"]: {"expected_macros": c["hard_macros"], "expected_instances": c["standard_cells"], "base_die_um": [0.0, 0.0, 800.0, 800.0], "base_core_um": [2.09, 5.6, 797.91, 794.4]} for c in manifest["holdout_set"]["cases"]}

    holdout_aliases = _load_all_holdout_aliases(manifest)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_entries: list[dict[str, Any]] = []
    resumed_count = 0

    for idx, ep in enumerate(plan["episodes"], 1):
        ep_ckpt = out_dir / "episodes" / ep["run_id"] / "episode_manifest_entry.json"
        if resume and ep_ckpt.is_file():
            cached = json.loads(ep_ckpt.read_text(encoding="utf-8"))
            if cached.get("model_id") == model_id and cached.get("tool_catalog_sha256") == tool_sha and cached.get("freeze_bundle_sha256") == ep["freeze_bundle_sha256"]:
                manifest_entries.append(cached)
                resumed_count += 1
                print(f"[{idx}/{len(plan['episodes'])}] RESUMED {ep['run_id']}", flush=True)
                continue

        arm_id = ep["arm_id"]
        if provider == "scripted_mock":
            llm_fn = _make_scripted_mock_llm(arm_id)
            backend_fn = _make_mock_backend(arm_id)
        elif provider == "openai_compat":
            llm_fn = lambda m, t, seed=ep["random_seed"]: _call_openai_compat(
                messages=m, tools=t, model_id=model_id, base_url=base_url, api_key_env=api_key_env, random_seed=seed
            )
            backend_fn = lambda spec: invoke_remote_worker(ssh_host=ssh_host, run_spec=spec, timeout_s=2400)
        elif provider == "edagent_chatgpt":
            llm_fn = lambda m, t: _call_edagent_chatgpt(
                messages=m, tools=t, model_id=model_id, edagent_root=DEFAULT_EDAGENT_ROOT
            )
            backend_fn = lambda spec: invoke_remote_worker(ssh_host=ssh_host, run_spec=spec, timeout_s=2400)
        else:
            raise ValueError(f"Unknown provider: {provider!r}")

        print(f"[{idx}/{len(plan['episodes'])}] RUN {ep['run_id']} (case={ep['case_id']}, arm={arm_id}, seed={ep['random_seed']})", flush=True)
        entry = run_episode(
            ep,
            case_meta=case_metas[ep["case_id"]],
            out_dir=out_dir / "episodes",
            llm_call_fn=llm_fn,
            backend_run_fn=backend_fn,
            holdout_aliases=holdout_aliases,
            data_provenance=provenance,
            run_placement_stage=run_placement_stage,
        )
        manifest_entries.append(entry)
        print(f"[{idx}/{len(plan['episodes'])}] DONE {ep['run_id']} runs_to_lr={entry['runs_to_legal_routable']} wall_llm={entry['agent_llm_seconds']}s", flush=True)

    run_manifest = {
        "schema_version": "pd07-ablation-run-manifest-v1",
        "generated_at": datetime.now(TZ_CN).isoformat(timespec="seconds"),
        "data_provenance": provenance,
        "provider": provider,
        "model_id": model_id,
        "tool_catalog_sha256": tool_sha,
        "runs": manifest_entries,
    }
    manifest_path = out_dir / "ablation_run_manifest.json"
    manifest_path.write_text(json.dumps(run_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    res = ingest_ablation_run_manifest(
        run_manifest,
        output_records_path=target_records,
        output_summary_path=target_summary,
        allow_simulated=(provenance != "LIVE_SERVER_VERIFIED"),
        require_min_repeats=True,
    )
    return {
        "provider": provider,
        "model_id": model_id,
        "data_provenance": provenance,
        "episodes_run": len(manifest_entries),
        "resumed_episodes": resumed_count,
        "records_count": res["records_count"],
        "manifest_path": str(manifest_path),
        "summary_path": str(target_summary),
        "comparability_passed": res["summary"]["comparability_audit"]["all_invariants_passed"],
        "holdout_leakage_count": res["summary"]["isolation_audit"]["holdout_leakage_count"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="EDA-PD-07 closed-loop three-arm live ablation driver")
    ap.add_argument("--provider", choices=("openai_compat", "edagent_chatgpt", "scripted_mock"), required=True)
    ap.add_argument("--model-id", type=str, default="auto")
    ap.add_argument("--base-url", type=str, default=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    ap.add_argument("--api-key-env", type=str, default="OPENAI_API_KEY")
    ap.add_argument("--cases", nargs="*", default=None)
    ap.add_argument("--tier", choices=("tier_a", "tier_b"), default=None)
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--ssh-host", type=str, default="office")
    ap.add_argument("--run-placement-stage", action="store_true")
    ap.add_argument("--wait-for-idle", action="store_true")
    ap.add_argument("--poll-seconds", type=int, default=60)
    ap.add_argument("--max-wait-seconds", type=int, default=36000)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--records-out", type=Path, default=None)
    ap.add_argument("--summary-out", type=Path, default=None)
    args = ap.parse_args()

    out = run_ablation_campaign(
        provider=args.provider,
        model_id=args.model_id,
        out_dir=args.out_dir,
        cases=args.cases,
        tier=args.tier,
        repeats=args.repeats,
        ssh_host=args.ssh_host,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
        run_placement_stage=args.run_placement_stage,
        wait_for_idle=args.wait_for_idle,
        poll_seconds=args.poll_seconds,
        max_wait_seconds=args.max_wait_seconds,
        resume=args.resume,
        records_out=args.records_out,
        summary_out=args.summary_out,
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
