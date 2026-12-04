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
