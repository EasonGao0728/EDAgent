"""Unit and integration tests for EDA-PD-07 holdout_remote_worker & live_ablation_driver."""
from __future__ import annotations

import ast
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import holdout_remote_worker as hrw  # noqa: E402
import live_ablation_driver as lad  # noqa: E402


class TestLiveAblationDriver(unittest.TestCase):
    def test_site_snapped_areas_and_refusals(self) -> None:
        die, core = hrw.compute_site_snapped_areas([2.09, 5.6, 611.99, 616.0], core_scale=1.3, aspect_ratio=1.0)
        self.assertEqual(die[0], 0.0)
        self.assertEqual(die[1], 0.0)
        cw = core[2] - core[0]
        ch = core[3] - core[1]
        self.assertAlmostEqual(cw / hrw.NANGATE45_SITE_W_UM, round(cw / hrw.NANGATE45_SITE_W_UM), places=5)
        self.assertAlmostEqual(ch / hrw.NANGATE45_SITE_H_UM, round(ch / hrw.NANGATE45_SITE_H_UM), places=5)
        self.assertAlmostEqual(die[2] - core[2], hrw.NANGATE45_MARGIN_X_UM, places=4)
        self.assertAlmostEqual(die[3] - core[3], hrw.NANGATE45_MARGIN_Y_UM, places=4)

        with self.assertRaises(ValueError):
            hrw.compute_site_snapped_areas([2.09, 5.6, 611.99, 616.0], core_scale=4.0)

        # Non-holdout and unsupported holdout cases are explicitly rejected
        self.assertFalse(hrw.resolve_holdout_case("tinyram")["ok"])
        self.assertFalse(hrw.resolve_holdout_case("bp_fe")["ok"])
        self.assertFalse(hrw.resolve_holdout_case("bp_quad")["ok"])
        self.assertIn("MISSING_NANGATE45_KIT", hrw.resolve_holdout_case("bp_quad")["error"])

    def test_modelspec_preflight_conflict_and_warnings(self) -> None:
        meta = {"base_core_um": [2.09, 5.6, 611.99, 616.0]}
        ok = lad.check_modelspec_preflight_params(meta, core_scale=1.3, aspect_ratio=1.0, target_density=0.6, macro_channel_um=8.0, macro_halo_um=4.0)
        self.assertEqual(ok["status"], "PASS")
        self.assertFalse(ok["relaxed"])
        self.assertTrue(any("halo" in w.lower() for w in ok["warnings"]))

        bad = lad.check_modelspec_preflight_params(meta, core_scale=1.0, aspect_ratio=1.0, target_density=0.6, macro_channel_um=250.0)
        self.assertEqual(bad["status"], "ABORT_SPEC_CONFLICT")
        self.assertFalse(bad["relaxed"])
        self.assertIn("MS-MACRO_CHANNEL_WIDTH", bad["violated_rule_ids"])

        risk = lad.check_modelspec_preflight_params(meta, core_scale=1.3, aspect_ratio=0.80, target_density=0.50)
        self.assertEqual(risk["status"], "PASS")
        self.assertTrue(any("ES-03b" in w for w in risk["warnings"]))

    def test_remote_wrapper_syntax_valid(self) -> None:
        captured: dict[str, str] = {}

        class _FakeProc:
            returncode = 0
            stderr = ""
            stdout = f"{lad.JSON_BEGIN}\n{{\"status\":\"PASS\"}}\n{lad.JSON_END}\n"

        def _fake_run(cmd, input, **kwargs):
            captured["script"] = input
            return _FakeProc()

        with patch.object(lad.subprocess, "run", side_effect=_fake_run):
            res = lad.invoke_remote_worker(run_spec={"case_id": "bp_be", "episode_id": "ep1", "attempt_id": "att_01"})
        self.assertEqual(res["status"], "PASS")
        # Both outer wrapper and inner holdout_remote_worker source must parse cleanly
        ast.parse(captured["script"])
        ast.parse((ROOT / "src/holdout_remote_worker.py").read_text(encoding="utf-8"))

    def test_scripted_mock_campaign_end_to_end_and_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "mock_campaign"
            # Guard: scripted_mock refuses overwriting production live summary
            with self.assertRaises(ValueError):
                lad.run_ablation_campaign(
                    provider="scripted_mock",
                    model_id="scripted-mock-v1",
                    out_dir=out_dir,
                    cases=["ariane133", "bp_be"],
                    repeats=3,
                    summary_out=lad.DEFAULT_LIVE_SUMMARY,
                )

            res = lad.run_ablation_campaign(
                provider="scripted_mock",
                model_id="scripted-mock-v1",
                out_dir=out_dir,
                cases=["ariane133", "bp_be"],
                repeats=3,
            )
            self.assertEqual(res["data_provenance"], "SIMULATED_DRY_RUN_SMOKE_ONLY")
            self.assertEqual(res["episodes_run"], 18)  # 2 cases x 3 repeats x 3 arms
            self.assertEqual(res["records_count"], 18)
            self.assertTrue(res["comparability_passed"])
            self.assertEqual(res["holdout_leakage_count"], 0)

            # Verify G2 episodes exercised ShortTermMemory + Gate 3 holdout block
            g2_audit = json.loads((out_dir / "episodes/ABL-ariane133-G2-r1/episode_audit.json").read_text(encoding="utf-8"))
            self.assertEqual(g2_audit["holdout_gate_blocks"], 1)
            self.assertEqual(g2_audit["holdout_promoted_entries_count"], 0)
            self.assertTrue((out_dir / "episodes/ABL-ariane133-G2-r1/stm/memory.json").is_file())

            # Verify --resume reuses all 18 checkpointed episodes cleanly
            res2 = lad.run_ablation_campaign(
                provider="scripted_mock",
                model_id="scripted-mock-v1",
                out_dir=out_dir,
                cases=["ariane133", "bp_be"],
                repeats=3,
                resume=True,
            )
            self.assertEqual(res2["resumed_episodes"], 18)

    def test_auth_fail_fast_and_forced_placement_stage(self) -> None:
        # 1. Fail-fast BEFORE SSH wait when edagent_chatgpt returns sign_in_required
        class _AuthFailProc:
            returncode = 0
            stderr = ""
            stdout = json.dumps({"ok": False, "code": "sign_in_required", "error": "AUTH_REQUIRED"})

        with tempfile.TemporaryDirectory() as td:
            with patch.object(lad.subprocess, "run", return_value=_AuthFailProc()):
                with self.assertRaisesRegex(RuntimeError, "EDAGENT_AUTH_REQUIRED"):
                    lad.run_ablation_campaign(
                        provider="edagent_chatgpt",
                        model_id="auto",
                        out_dir=Path(td),
                        cases=["bp_be"],
                        repeats=3,
                        wait_for_idle=True,
                    )

        # 2. Forced run_placement_stage=True overrides run_placement=False emitted by the LLM
        seen_specs: list[dict] = []
        ep = {
            "run_id": "ABL-bp_be-G0-r1",
            "case_id": "bp_be",
            "arm_id": "G0_no_kb",
            "repeat_idx": 1,
            "random_seed": 202804,
            "holdout_tier": "tier_b_intra_family_cross_scale",
            "evaluation_stage": "L1_real_macro_legal",
            "model_id": "test",
            "tool_catalog_sha256": "a" * 64,
            "freeze_bundle_sha256": "b" * 64,
            "budget": {"max_backend_runs": 12, "max_llm_calls": 10, "max_wall_seconds": 60.0, "cpu_threads": 4, "memory_gb": 8.0},
            "arm_flags": {"kb_retrieval_enabled": False, "modelspec_checker_enabled": True, "short_term_reflexion_enabled": False, "long_term_overlay_enabled": False, "holdout_promotion_blocked": True},
            "env": {"EDAGENT_ABLATION_ARM": "G0_no_kb"},
        }
        calls = {"i": 0}

        def _llm(msgs, tools):
            calls["i"] += 1
            if calls["i"] == 1:
                return {"blocks": [{"type": "tool-call", "id": "c1", "name": "mp_run_l1_backend", "arguments": json.dumps({"core_scale": 1.0, "aspect_ratio": 1.0, "target_density": 0.6, "run_placement": False})}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
            return {"blocks": [{"type": "tool-call", "id": "c2", "name": "mp_finish", "arguments": json.dumps({"reason": "done"})}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

        def _backend(spec):
            seen_specs.append(spec)
            return {"status": "PASS", "case_id": "bp_be", "dbu_per_micron": 2000, "hpwl_microns": 123.4, "hpwl_definition": "pin_based_hpwl_um", "elapsed_wall_seconds": 1.0, "macro_check": {"passed": True}}

        with tempfile.TemporaryDirectory() as td:
            lad.run_episode(
                ep,
                case_meta={"expected_macros": 10, "expected_instances": 42298, "base_die_um": [0, 0, 614.08, 621.6], "base_core_um": [2.09, 5.6, 611.99, 616.0]},
                out_dir=Path(td),
                llm_call_fn=_llm,
                backend_run_fn=_backend,
                holdout_aliases={"bp_be"},
                data_provenance="SIMULATED_DRY_RUN_SMOKE_ONLY",
                run_placement_stage=True,
            )
        self.assertEqual(len(seen_specs), 1)
        self.assertTrue(seen_specs[0]["run_placement"])
        self.assertEqual(seen_specs[0]["placement_timeout_seconds"], 1200)

    def test_openai_compat_loopback_protocol(self) -> None:
        # Exercise real HTTP request/response formatting & exact token accounting on loopback
        received_auth: list[str] = []

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                received_auth.append(self.headers.get("Authorization", ""))
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                payload = {
                    "model": "loopback-test-model",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "tc_1",
                                        "type": "function",
                                        "function": {"name": "mp_finish", "arguments": "{\"reason\":\"done\"}"},
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 55, "completion_tokens": 11, "total_tokens": 66},
                }
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        srv = HTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()
        try:
            with patch.dict(os.environ, {"TEST_DUMMY_KEY": "sk-loopback-only"}):
                out = lad._call_openai_compat(
                    messages=[{"role": "user", "content": [{"type": "text", "text": "hi"}]}],
                    tools=lad.TOOL_DEFS,
                    model_id="loopback-test-model",
                    base_url=f"http://127.0.0.1:{port}/v1",
                    api_key_env="TEST_DUMMY_KEY",
                    random_seed=42,
                )
            self.assertEqual(received_auth, ["Bearer sk-loopback-only"])
            self.assertEqual(out["blocks"][0]["name"], "mp_finish")
            self.assertEqual(out["usage"]["total_tokens"], 66)
        finally:
            srv.server_close()
            t.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
