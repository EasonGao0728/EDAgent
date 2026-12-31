import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from macro_agent.common import write_json
from macro_agent.placement_evaluation import placement_report
from macro_agent.placement_policy import CASE, PROTOCOL

from macro_agent.placement_postroute import geometry
from macro_agent.placement_ppa import assess, rank, metrics, report
from macro_agent.placement_maker import context, enqueue, init, sync


class PostrouteTests(unittest.TestCase):
    def test_report_rejects_stale_maker_score_without_submitting_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            trial=dict(slot='baseline',round=0,status='completed',ppa={'wire_um':100},score=1)
            state=dict(case=CASE,protocol=PROTOCOL,search_metric='postroute_ppa',trials=[trial])
            write_json(p/'campaign.json',state)
            write_json(p/'postroute/baseline.json',{})
            with patch('macro_agent.placement_evaluation.placement_result',return_value={**trial,'score':2}), \
                 patch('macro_agent.remote_client.placement_trial') as remote:
                with self.assertRaisesRegex(ValueError,'disagree'):
                    placement_report(p)
                remote.assert_not_called()

    def test_terminal_downstream_failure_survives_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            state=init(path,'failed-ppa',1,postroute=True)
            enqueue(path,state)
            trial=state['trials'][0]
            trial['status']='postroute'
            with patch('macro_agent.remote_client.placement_trial',return_value={'status':'failed','error':'native failed'}):
                sync(path,state)
            self.assertEqual(trial['status'],'failed')
            self.assertEqual(state['stop'],'incomplete_measurement')
            self.assertNotIn('score',trial)

    def test_fresh_ppa_campaign_waits_for_full_measurement(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            state=init(path,'fresh-ppa',20,postroute=True)
            report(path,state)
            self.assertEqual(context(state)['action'],'seed')
            enqueue(path,state)
            t=state['trials'][0]
            t['status']='postroute'
            with patch('macro_agent.remote_client.placement_trial',return_value={'status':'running'}) as remote:
                self.assertFalse(assess(path,state,t,wait=False))
                sync(path,state)
                self.assertEqual(remote.call_count,2)
            self.assertEqual(context(state)['action'],'sync')
            self.assertNotIn('score',t)

    def test_net_terminal_and_rotated_io_identity(self):
        template = '''COMPONENTS 1 ;
- buf BUF + PLACED ( 5 5 ) N ;
END COMPONENTS
PINS 1 ;
- a + NET a + DIRECTION INPUT + LAYER met1 ( -10 LOW ) ( 10 HIGH ) + PLACED ( X 100 ) E ;
END PINS
NETS 1 ;
- a ( PIN a ) ( buf PINNAME ) + ROUTED met1 ( 1 1 ) ( 1 5 ) ;
END NETS
'''
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'placed.def'
            def study(lo,hi,x,pin):
                p.write_text(template.replace('LOW',str(lo)).replace('HIGH',str(hi)).replace(' X ',f' {x} ').replace('PINNAME',pin))
                return geometry(p)
            a=study(-10,10,100,'A')
            self.assertEqual(a,study(0,20,90,'A'))
            self.assertNotEqual(a,study(0,20,90,'B'))
            self.assertNotEqual(a,study(0,20,95,'A'))

    def test_drc_precedes_better_weighted_score(self):
        m=dict(engine_errors=0,connectivity_clean=True,route_nets=299,routed_nets=299,
               drc_count=0,grid_off_macros=0,hold_tns=0)
        self.assertLess(rank(dict(ppa=m,score=1)),rank(dict(ppa={**m,'drc_count':1},score=.5)))
        with self.assertRaisesRegex(ValueError,'endpoint'):
            metrics({})

    def test_multicase_spec_and_validation(self):
        from macro_agent.placement_evaluation import (
            metrics as eval_metrics, resolve_case_spec,
        )
        spec = resolve_case_spec({
            'case': 'tinyram',
            'protocol': 'tinyram-postroute-v1',
            'matched_io_shapes': 64,
            'matched_terminals': 3155,
            'summary_setup': 'tinyram.summary.gz',
            'summary_hold': 'tinyram_hold.summary.gz',
        })
        self.assertEqual(spec['case'], 'tinyram')
        self.assertEqual(spec['matched_io_shapes'], 64)
        sample = {
            'matched_io_shapes': 64,
            'matched_terminals': 3155,
            'wire_um': 12000.0, 'vias': 4000, 'area_std_um2': 8000.0, 'area_macro_um2': 4000.0,
            'routed_nets': 3155, 'route_nets': 3155, 'grid_delta_dbu': {'m0': [0, 0]}, 'engine_errors': [],
            'reports': {
                'drc.rpt': 'No DRC violations were found',
                'connectivity.rpt': 'Found no problems or warnings.',
                'design.tsv': 'die_area 20000.0\n',
                'power.rpt': 'Power Units = 1mW\nTotal Power: 1.5\nTotal Internal Power: 0.7\nTotal Switching Power: 0.6\nTotal Leakage Power: 0.2\n',
                'tinyram.summary.gz': 'WNS (ns):| -0.10\nTNS (ns):| -0.50\nViolating Paths:| 3\nAll Paths:| 100\n| max_cap | 0 |\n| max_tran | 1 |\n| max_fanout | 0 |\n',
                'tinyram_hold.summary.gz': 'WNS (ns):| 0.05\nTNS (ns):| 0.00\nViolating Paths:| 0\nAll Paths:| 100\n',
            },
        }
        parsed = eval_metrics(sample, spec=spec)
        self.assertEqual(parsed['drc_count'], 0)
        self.assertEqual(parsed['cell_area_um2'], 12000.0)
        self.assertEqual(parsed['drv_nets_sum'], 1)
        # Reject wrong IO/terminal count under custom spec
        with self.assertRaisesRegex(ValueError, 'endpoint'):
            eval_metrics({**sample, 'matched_io_shapes': 63}, spec=spec)
        # Reject bad QoR weights sum
        with self.assertRaisesRegex(ValueError, 'sum to 1.0'):
            resolve_case_spec({**spec, 'weights': {'wire_um': 0.5, 'power_mw': 0.2}})

    def test_proxy_ppa_fidelity_and_cost_ledger(self):
        from macro_agent.placement_evaluation import (
            kendall_tau_b, placement_cost_summary, proxy_ppa_fidelity, spearman_rho,
        )
        self.assertEqual(spearman_rho([10, 20, 30, 40], [1, 2, 3, 4]), 1.0)
        self.assertEqual(kendall_tau_b([10, 20, 30, 40], [4, 3, 2, 1]), -1.0)
        base_ppa = dict(engine_errors=0, connectivity_clean=True, route_nets=100, routed_nets=100,
                        drc_count=0, grid_off_macros=0, hold_tns=0.0, setup_wns_deficit=0.1,
                        power_mw=1.0, wire_um=1000.0)
        cands = [
            dict(slot='baseline', score=1.0, hpwl={'native_hpwl_um': 500.0, 'def_hpwl_um': 505.0},
                 ppa={**base_ppa, 'wire_um': 1000.0, 'power_mw': 1.0},
                 stage_seconds={'macro': 10.0, 'standard': 20.0}),
            dict(slot='r1', score=0.95, hpwl={'native_hpwl_um': 470.0, 'def_hpwl_um': 472.0},
                 ppa={**base_ppa, 'wire_um': 950.0, 'power_mw': 0.96},
                 stage_seconds={'macro': 10.0, 'standard': 20.0},
                 usage={'prompt_tokens': 800, 'output_tokens': 200, 'total_tokens': 1000}),
            dict(slot='r2', score=0.90, hpwl={'native_hpwl_um': 440.0, 'def_hpwl_um': 441.0},
                 ppa={**base_ppa, 'wire_um': 900.0, 'power_mw': 0.92},
                 stage_seconds={'macro': 10.0, 'standard': 20.0},
                 usage={'prompt_tokens': 900, 'output_tokens': 300, 'total_tokens': 1200}),
        ]
        fid = proxy_ppa_fidelity(cands)
        self.assertEqual(fid['status'], 'computed')
        by_pair = {(r['proxy_metric'], r['target_metric']): r for r in fid['comparisons']}
        self.assertEqual(by_pair[('native_hpwl_um', 'qor_score')]['spearman_rho'], 1.0)
        self.assertEqual(by_pair[('native_hpwl_um', 'qor_score')]['kendall_tau_b'], 1.0)
        self.assertTrue(by_pair[('native_hpwl_um', 'postroute_rank')]['top_1_match'])
        self.assertEqual(by_pair[('native_hpwl_um', 'postroute_rank')]['top_3_hit_rate'], 1.0)

        ledger = placement_cost_summary(cands)
        self.assertEqual(ledger['proposal_calls'], 2)
        self.assertEqual(ledger['total_tokens'], 2200)
        self.assertEqual(ledger['total_native_seconds'], 90.0)
        self.assertEqual(ledger['best_slot'], 'r2')
        self.assertEqual(ledger['best_qor_gain_ratio'], 0.1)
        self.assertEqual(ledger['tokens_per_1pct_qor_gain'], 220.0)
        self.assertEqual(ledger['native_seconds_per_1pct_qor_gain'], 9.0)
