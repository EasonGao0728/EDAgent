import copy
import os
import tempfile
import unittest
from pathlib import Path

from macro_agent import algorithm_agent as aa
from macro_agent.common import digest, read_json
from macro_agent.dsh_host import initialize, ROOT
from macro_agent.geometry import apply_moves, metrics
from macro_agent.tool_evaluation import evaluate_run, render_markdown

SOURCE = '''def propose_moves(context, budget, rng):
    candidates=[]
    step=context.summary()['grid']*5
    for m in context.macros(budget['target_macro_ids']):
        for dx,dy in [(step,0),(0,step),(-step,0),(0,-step)]:
            moves=[{'macro_id':m['id'],'x':m['x']+dx,'y':m['y']+dy}]
            if context.is_legal(moves):
                candidates.append((context.hpwl(moves),moves))
    candidates.sort(key=lambda item:item[0])
    return [{'moves':item[1]} for item in candidates[:budget['max_candidates']]]
'''


class ProviderFixture:
    def generate(self, system, context, schema, seed, reasoning_effort=None):
        if 'metric' in schema['properties']:
            result = {'metric': context['tool_request']['metric'], 'units': context['tool_request']['units'],
                      'variables': 'lower-left x/y on the frozen core grid', 'hard_constraints': aa.CONSTRAINTS,
                      'method': 'rank legal axial neighbors by the host HPWL', 'assumptions': 'toy macro-center pins',
                      'limitations': 'local search, no PPA guarantee'}
        else:
            result = {'description': 'OFFLINE TEST FIXTURE, not LLM-generated', 'source': SOURCE}
        return result, {'provider': 'offline_fixture', 'reasoning_effort': reasoning_effort}


class FakeSandbox:
    def __init__(self, ok=True):
        self.ok = ok
        self.calls = []

    def run(self, payload):
        self.calls.append(payload)
        if not self.ok:
            return {'ok': False, 'error': 'offline simulated failure', 'elapsed_seconds': 0.1}
        case = payload['case']
        targets = payload['budget']['target_macro_ids']
        base = metrics(case)['weighted_hpwl']
        rows = []
        for m in case['macros']:
            if m['id'] not in targets:
                continue
            for dx, dy in [(1, 0), (0, 1), (-1, 0), (0, -1)]:
                moves = [{'macro_id': m['id'], 'x': m['x'] + dx, 'y': m['y'] + dy}]
                try:
                    candidate = apply_moves(case, moves)
                except ValueError:
                    continue
                rows.append((metrics(candidate)['weighted_hpwl'], moves))
        rows.sort(key=lambda item: item[0])
        return {'ok': True, 'sandbox': 'offline_fixture', 'elapsed_seconds': 0.05,
                'candidates': [{'moves': moves} for _, moves in rows[:payload['budget']['max_candidates']]]}


class GeneralizationTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'runs').mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'runs')
        self.run = Path(self.temp.name) / 'run'
        self.state = initialize(self.run, ROOT / 'cases/toy/connected_groups.json')
        self.sandbox = FakeSandbox()
        action = {'metric': 'weighted_macro_center_hpwl', 'target_ids': ['a', 'b'],
                  'reason': 'need reusable ranked local search'}
        result = aa.create_request(self.run, self.state, action, 'gen-request')
        self.rid = result['request_id']
        for n in (1, 2, 3):
            delivered = aa.advance(self.run, self.rid, str(n), provider=ProviderFixture(),
                                   sandbox=self.sandbox, guard=lambda: None)
        self.assertEqual(delivered['status'], 'delivered', delivered)
        self.tool_id = delivered['delivery']['tool_id']

    def tearDown(self):
        self.temp.cleanup()

    def variant_state(self):
        return initialize(Path(self.temp.name) / 'variant-run', ROOT / 'cases/toy/connected_groups_variant.json')

    def test_retest_on_different_design_certifies_without_touching_state(self):
        other = self.variant_state()
        before = copy.deepcopy(other['case'])
        record = aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox)
        self.assertEqual(record['status'], 'completed')
        self.assertTrue(record['execution_ok'])
        self.assertTrue(record['legal'])
        self.assertTrue(record['cross_design_reuse_certified'])
        self.assertNotEqual(record['origin_state_id'], record['test_state_id'])
        self.assertEqual(other['case'], before)
        self.assertFalse(record['main_design_changed'])
        stored = read_json(aa.job_path(self.run, self.rid) / 'generalization-1.json')
        self.assertEqual(stored['test_state_id'], digest(before))
        job = read_json(aa.job_path(self.run, self.rid) / 'job.json')
        self.assertFalse(job['tool_package']['cross_design_reuse_certified'])

    def test_same_snapshot_is_not_a_generalization_test(self):
        with self.assertRaisesRegex(ValueError, 'different design'):
            aa.retest_generalization(self.run, self.state, self.tool_id, sandbox=self.sandbox)

    def test_missing_target_scope_is_recorded_not_fabricated(self):
        other = initialize(Path(self.temp.name) / 'blocked-run', ROOT / 'cases/toy/blocked_channel.json')
        calls = len(self.sandbox.calls)
        record = aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox)
        self.assertEqual(record['status'], 'incompatible_scope')
        self.assertFalse(record['cross_design_reuse_certified'])
        self.assertEqual(record['missing_target_ids'], ['a', 'b'])
        self.assertEqual(len(self.sandbox.calls), calls)

    def test_execution_failure_is_not_certified(self):
        other = self.variant_state()
        record = aa.retest_generalization(self.run, other, self.tool_id, sandbox=FakeSandbox(ok=False))
        self.assertEqual(record['status'], 'execution_failed')
        self.assertFalse(record['cross_design_reuse_certified'])

    def test_source_tamper_refused(self):
        other = self.variant_state()
        code_path = aa.job_path(self.run, self.rid) / 'code.json'
        code = read_json(code_path)
        code['source'] += '\n# changed'
        from macro_agent.common import write_json
        write_json(code_path, code)
        with self.assertRaisesRegex(ValueError, 'source hash'):
            aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox)

    def test_evaluation_report_includes_retest(self):
        other = self.variant_state()
        aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox)
        report = evaluate_run(self.run)
        request = report['requests'][0]
        self.assertTrue(request['generalization_tested'])
        self.assertTrue(request['generalization']['tested'])
        self.assertTrue(request['generalization']['cross_design_reuse_certified'])
        self.assertEqual(request['generalization']['retests'][0]['case_id'], 'connected_groups_variant')
        self.assertEqual(len(request['generalization']['summary_by_case']), 1)
        self.assertIsNotNone(request['generalization']['summary_by_case'][0]['best_improvement_ratio'])
        self.assertIsNotNone(request['baseline_comparison'])
        text = render_markdown(report)
        self.assertIn('Cross-design generalization retest', text)
        self.assertIn('connected_groups_variant', text)
        self.assertIn('Same-snapshot fixed baseline comparison', text)

    def test_multi_seed_retest_computes_statistics_and_deduplicates_summary(self):
        other = self.variant_state()
        record = aa.retest_generalization(self.run, other, self.tool_id,
                                          sandbox=self.sandbox, seeds=[7, 11, 13])
        self.assertEqual(record['status'], 'completed')
        self.assertTrue(record['cross_design_reuse_certified'])
        self.assertEqual(record['seeds'], [7, 11, 13])
        self.assertEqual(record['stats']['num_seeds'], 3)
        self.assertEqual(record['stats']['pass_count'], 3)
        self.assertEqual(record['stats']['pass_rate'], 1.0)
        self.assertIsNotNone(record['stats']['improvement_ratio']['mean'])
        self.assertEqual(record['stats']['improvement_ratio']['std'], 0.0)
        self.assertIsNotNone(record['baseline_comparison'])
        # Second retest on same case should be grouped into one summary_by_case row
        aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox, seeds=[17])
        report = evaluate_run(self.run)
        summary = report['requests'][0]['generalization']['summary_by_case']
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]['runs_count'], 2)
        self.assertEqual(summary[0]['seeds_tested'], [7, 11, 13, 17])

    def test_invalid_seeds_rejected(self):
        other = self.variant_state()
        with self.assertRaisesRegex(ValueError, 'distinct'):
            aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox, seeds=[7, 7])
        with self.assertRaisesRegex(ValueError, '1..20'):
            aa.retest_generalization(self.run, other, self.tool_id, sandbox=self.sandbox, seeds=[])


@unittest.skipUnless(os.name == 'nt', 'Windows AppContainer sandbox required')
class RealSandboxGeneralizationTests(unittest.TestCase):
    def test_real_sandbox_retest_on_variant(self):
        from macro_agent.windows_sandbox import WindowsSandbox
        sandbox = WindowsSandbox(ROOT, timeout=10)
        (ROOT / 'runs').mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / 'runs') as temp:
            run = Path(temp) / 'run'
            state = initialize(run, ROOT / 'cases/toy/connected_groups.json')
            action = {'metric': 'weighted_macro_center_hpwl', 'target_ids': ['a', 'b'],
                      'reason': 'need reusable ranked local search'}
            rid = aa.create_request(run, state, action, 'real-gen')['request_id']
            for n in (1, 2, 3):
                delivered = aa.advance(run, rid, str(n), provider=ProviderFixture(),
                                       sandbox=sandbox, guard=lambda: None)
            self.assertEqual(delivered['status'], 'delivered', delivered)
            other = initialize(Path(temp) / 'variant-run', ROOT / 'cases/toy/connected_groups_variant.json')
            before = copy.deepcopy(other['case'])
            record = aa.retest_generalization(run, other, delivered['delivery']['tool_id'], sandbox=sandbox)
            self.assertEqual(record['status'], 'completed', record)
            self.assertTrue(record['execution_ok'])
            self.assertTrue(record['legal'])
            self.assertTrue(all(r['legal'] for r in record['records']))
            self.assertEqual(other['case'], before)


if __name__ == '__main__':
    unittest.main()