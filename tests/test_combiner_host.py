import copy
import json
import tempfile
import unittest
from pathlib import Path

from macro_agent.common import digest
from macro_agent.dsh_host import ROOT, act, initialize


class CombinerHostTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "runs").mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=ROOT / "runs")
        self.addCleanup(temp.cleanup)
        self.state = initialize(Path(temp.name) / "run", ROOT / "cases/toy/connected_groups.json")
        self.action = dict(tool="run_combiner", state_id=digest(self.state["case"]),
                           algorithms=["neighbor_v1", "swap_v1"], total_budget=40)

    def test_shared_budget_and_idempotent_receipt_survive_restart(self):
        state = self.state
        parent = copy.deepcopy(state["case"])
        state["counts"]["evaluations"] = 152
        result = act(state, self.action, "first")
        self.assertEqual(result["requested_budget"], 40)
        self.assertEqual(result["total_budget"], 8)
        self.assertEqual(result["remaining_evaluations"], 0)
        self.assertEqual(result["winner"], "swap_v1")
        self.assertEqual(result["after"]["weighted_hpwl"], 2037)
        self.assertEqual(state["baseline"], parent)
        self.assertEqual(result["state_id"], digest(state["case"]))
        restored = json.loads(json.dumps(state))
        self.assertEqual(act(restored, self.action, "first"), result)
        self.assertEqual(restored, state)
        with self.assertRaisesRegex(ValueError, "reused"):
            act(restored, {**self.action, "seed": 8}, "first")
        self.assertEqual(act(state, self.action, "stale")["error"], "stale_state")
        empty = act(state, {**self.action, "state_id": result["state_id"]}, "empty")
        self.assertEqual(empty["stop_reason"], "evaluation_budget")
        self.assertEqual(empty["evaluated"], 0)
        self.assertFalse(empty["accepted"])
        self.assertEqual(state["counts"]["evaluations"], 160)

    def test_contract_cap_and_finished_session(self):
        self.state["contract"]["max_internal_trials_per_tool"] = 3
        result = act(self.state, self.action, "capped")
        self.assertEqual(result["evaluated"], 3)
        self.assertEqual(self.state["counts"]["evaluations"], 3)
        self.assertEqual(result["remaining_evaluations"], 157)
        act(self.state, dict(tool="finish", state_id=result["state_id"]), "finish")
        with self.assertRaisesRegex(ValueError, "stopped"):
            act(self.state, self.action, "again")

    def test_no_improvement_retains_snapshot_and_spends_only_actual_calls(self):
        action = dict(self.action, total_budget=1, order="host", algorithms=["swap_v1"])
        result = act(self.state, action, "bad-swap")
        self.assertFalse(result["accepted"])
        self.assertEqual(result["state_id"], action["state_id"])
        self.assertEqual(self.state["case"], self.state["baseline"])
        self.assertEqual(self.state["counts"]["evaluations"], 1)

    def test_wrong_contract_and_invalid_requests_cannot_modify_design(self):
        for key, value in [("total_budget", True), ("total_budget", -1), ("algorithms", ["other"]),
                           ("seed", 0.5), ("order", "other")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                act(self.state, {**self.action, key: value}, key)
        self.state["contract"]["evaluation_stage"] = "native"
        with self.assertRaisesRegex(ValueError, "toy"):
            act(self.state, self.action, "native")
        self.assertEqual(self.state["case"], self.state["baseline"])
        self.assertEqual(self.state["counts"]["evaluations"], 0)
