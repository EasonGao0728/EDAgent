import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from macro_agent.def_validation import read_def
from research.algorithm_combiner import def_candidate as adapter


class DefPreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.case = self.root / "input"
        shutil.copytree(adapter.SAMPLE, self.case)
        self.output = self.root / "preview"

    def change(self, name, old, new):
        path = self.case / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_two_strategies_and_shared_parent(self):
        before = {p: p.read_bytes() for p in self.case.iterdir()}
        for label, tools, cost, score in (("move", adapter.TOOLS[:1], 12, 188000),
                                          ("swap", adapter.TOOLS[1:], 1, 76000),
                                          ("both", adapter.TOOLS, 13, 76000)):
            folder = self.root / label
            result = adapter.preview(self.case, folder, tools=tools)
            self.assertTrue(result["readback"])
            self.assertFalse(result["native_execution"])
            self.assertEqual(result["evaluated"], cost)
            self.assertEqual(result["before_dbu"], 204000)
            self.assertEqual(result["after_dbu"], score)
            self.assertEqual(adapter.read_json(folder / "report.json"), result)
            base = read_def(self.case / "baseline.def")
            candidate = read_def(folder / "candidate.def")
            expected = adapter.apply_batch(base, {"moves": result["winner"]["moves"]}, {"mem_left", "mem_right"})
            self.assertEqual(candidate, expected)
        self.assertEqual(result["winner"]["tool"], "swap_v1")
        self.assertEqual([a["reason"] for a in result["attempts"] if not a["legal"]], ["reserved area mem_left"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.case.iterdir()})

    def test_budget_and_unchanged_layout_never_publish_a_fake_win(self):
        for cap in (0, 1, 2, 80):
            out = self.root / str(cap)
            r = adapter.preview(self.case, out, budget=cap)
            self.assertEqual(r["evaluated"], min(cap, 13))
            self.assertEqual((out / "candidate.def").exists(), r["after_dbu"] < r["before_dbu"])
            self.assertEqual(r["readback"], r["winner"] is not None)
        for cap in (-1, True, 81):
            with self.assertRaises(ValueError):
                adapter.preview(self.case, self.output, budget=cap)
        with self.assertRaises(FileExistsError):
            adapter.preview(self.case, self.case)

    def test_bounds_grid_spacing_overlap_and_blockages(self):
        for x, y, reason in ((0, 20000, "macro_outside_core"), (15001, 20000, "off grid"),
                             (70000, 20000, "macro_overlap"), (9000, 20000, "spacing"),
                             (20000, 25000, "reserved area")):
            with self.subTest(x=x, y=y):
                proposal = dict(moves=[dict(macro_id="mem_left", x=x, y=y)])
                with patch.object(adapter, "candidates", return_value=iter([proposal])):
                    folder = self.root / str(x)
                    r = adapter.preview(self.case, folder, tools=("neighbor_v1",))
                self.assertIn(reason, r["attempts"][0]["reason"])
                self.assertEqual(r["evaluated"], 1)
                self.assertFalse((folder / "candidate.def").exists())

    def test_legal_but_worse_swap_retains_baseline(self):
        adapter.preview(self.case, self.output, tools=("swap_v1",))
        path = self.case / "baseline.def"
        best = (self.output / "candidate.def").read_bytes()
        path.write_bytes(best)
        retry = self.root / "retry"
        r = adapter.preview(self.case, retry, tools=("swap_v1",))
        self.assertTrue(r["attempts"][0]["legal"])
        self.assertGreater(r["attempts"][0]["pin_hpwl_dbu"], r["before_dbu"])
        self.assertEqual(r["after_dbu"], r["before_dbu"])
        self.assertIsNone(r["winner"])
        self.assertFalse((retry / "candidate.def").exists())
        self.assertEqual(path.read_bytes(), best)

    def test_no_fixed_duplicate_or_fractional_targets(self):
        baseline = read_def(self.case / "baseline.def")
        move = dict(macro_id="mem_left", x=10000, y=20000)
        for moves in ([dict(move, macro_id="west")], [move, move], [dict(move, y=0.5)], [dict(move, angle=90)], []):
            with self.assertRaises(ValueError):
                adapter.apply_batch(baseline, {"moves": moves}, {"mem_left", "mem_right"})

    def test_changed_fixed_component_and_connectivity_are_rejected(self):
        self.change("baseline.def", "5000 18000", "6000 18000")
        with self.assertRaisesRegex(ValueError, "unexpected_non_macro"):
            adapter.preview(self.case, self.output)
        self.change("baseline.def", "6000 18000", "5000 18000")
        self.change("baseline.def", "mem_left Q", "mem_left D")
        with self.assertRaisesRegex(ValueError, "unexpected_non_macro"):
            adapter.preview(self.case, self.output)
        self.assertFalse(self.output.exists())

    def test_reject_incomplete_pin_data_and_unhandled_constraints(self):
        for index, (file, old, new) in enumerate((
            ("cells.lef", "MICRONS 1000", "MICRONS 2000"),
            ("cells.lef", "RECT 1 2 2 3 ;", "RECT 1 2 2 3 ; RECT 2 3 4 5 ;"),
            ("cells.lef", "SIZE 12 BY", "SIZE 12.0001 BY"),
            ("baseline.def", "mem_right D", "mem_right Z"),
            ("baseline.def", "15000 20000 ) N", "15000 20000 ) S"),
            ("baseline.def", "END DESIGN", "BLOCKAGES 1 ;\n- PLACEMENT RECT ( 0 0 ) ( 1 1 ) ;\nEND BLOCKAGES\nEND DESIGN"),
            ("baseline.def", "( east A ) ;", "( east A ) + WEIGHT 7 ;"),
        )):
            path = self.case / file
            original = path.read_bytes()
            self.change(file, old, new)
            with self.subTest(index=index), self.assertRaises(ValueError):
                adapter.preview(self.case, self.output)
            path.write_bytes(original)

    def test_readback_corruption_does_not_publish(self):
        original = (self.case / "baseline.def").read_bytes()
        render = adapter.render
        with patch.object(adapter, "render", side_effect=lambda *a: render(*a).replace("west A", "east A")):
            with self.assertRaisesRegex(ValueError, "semantic mismatch"):
                adapter.preview(self.case, self.output)
        self.assertFalse((self.output / "candidate.def").exists())
        self.assertEqual((self.case / "baseline.def").read_bytes(), original)

    def test_replay_after_input_change_is_refused(self):
        render = adapter.render

        def tamper(*args):
            self.change("contract.json", "1000", "2000")
            return render(*args)

        with patch.object(adapter, "render", side_effect=tamper), self.assertRaisesRegex(ValueError, "input changed"):
            adapter.preview(self.case, self.output)
        self.assertFalse((self.output / "candidate.def").exists())

    def test_cli_from_outside_repository_and_deterministic_replay(self):
        subprocess.run([sys.executable, adapter.__file__, "--output", str(self.output)], cwd=self.root,
                       check=True, capture_output=True)
        other = self.root / "second"
        self.assertEqual(json.loads((self.output / "report.json").read_text(encoding="utf-8")),
                         adapter.preview(adapter.SAMPLE, other))
        self.assertEqual((self.output / "candidate.def").read_bytes(), (other / "candidate.def").read_bytes())
