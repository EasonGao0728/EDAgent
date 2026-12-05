import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from macro_agent.placement_maker import SEEDS, context, enqueue, init, record_receipt, update_stop
from macro_agent.placement_policy import Policy


class PlacementMakerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.state = init(self.path, 'test', rounds=5)
        for value in (100000, 100010, 95000, 97000):
            enqueue(self.path, self.state)
            self.finish(value)

    def finish(self, hpwl):
        self.state['trials'][-1].update(status='completed' if hpwl is not None else 'failed',
                                        hpwl_dbu=hpwl, native_hpwl_dbu=hpwl, def_hpwl_dbu=hpwl)
        update_stop(self.state)

    def propose(self, x, score):
        ctx = context(self.state)
        proposal = dict(policy={**ctx['parents'][0]['policy'], 'macro_x': x},
                        context_id=ctx['context_id'], reflection='measured comparison', hypothesis='test direction',
                        author='test')
        enqueue(self.path, self.state, proposal)
        self.finish(score)

    def test_mutation_uses_measured_crossover_then_three_round_plateau(self):
        self.assertEqual(self.state['delta_dbu'], 100)
        self.propose(30, 90000)
        self.assertEqual(context(self.state)['parents'][0]['slot'], 'r1-crossover')
        self.propose(31, 90002)
        for i in range(3):
            self.propose(40+i, 90000)
            self.propose(50+i, 90001)
        self.assertEqual(context(self.state)['reason'], 'stagnation')
        self.assertEqual(context(self.state)['admission'], 'awaiting_holdout')
        self.state['trials'][4]['native_hpwl_dbu'] = 105000
        self.assertEqual(context(self.state)['admission'], 'blocked_metric_disagreement')

    def test_incomplete_round_and_protocol_identity(self):
        self.propose(30, None)
        self.propose(40, 95000)
        self.assertEqual(self.state['stale'], 0)
        self.assertEqual(context(self.state)['previous_long_reflection'], 'measured comparison')
        t = self.state['trials'][-1]
        with self.assertRaisesRegex(ValueError, 'does not belong'):
            record_receipt(self.path, self.state, t, dict(job_id=t['job_id'], request={}))

    def test_stale_context_and_bounds(self):
        with self.assertRaisesRegex(ValueError, 'context_id'):
            enqueue(self.path, self.state, {'context_id': 'old'})
        for changes in ({'macro_x': 101}, {'momentum_curve': True}, {'file': 'src/other.cpp'}):
            with self.assertRaises(ValueError):
                Policy.parse({**asdict(Policy()), **changes})

    def test_fixed_multimetric_budget_uses_score_and_requires_complete_measurement(self):
        from macro_agent.placement_maker import ranked
        from macro_agent.placement_multi import pareto
        state=self.state
        state.update(search_metric='multi_qor',max_rounds=23,first_round=4,stale=100)
        for i,t in enumerate(state['trials']):
            t.update(score=1+i/100, chain_delay_ns=5+i, rudy_hot5=.5+i/100)
        state['trials'][2].update(def_hpwl_dbu=90000,score=.91)
        state['trials'][3].update(def_hpwl_dbu=91000,chain_delay_ns=4.5,score=.89)
        self.assertEqual(ranked(state)[0]['slot'],'seed-standard')
        self.assertIn(state['trials'][2],pareto(state['trials']))
        trial=state['trials'][-1]
        trial.update(round=22,operator='mutation')
        update_stop(state)
        self.assertIsNone(state['stop'])
        trial['round']=23
        update_stop(state)
        self.assertEqual(state['stop'],'round_budget')
        trial['status']='failed'
        update_stop(state)
        self.assertEqual(state['stop'],'incomplete_measurement')


if __name__ == '__main__':
    unittest.main()
