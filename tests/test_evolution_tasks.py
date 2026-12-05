"""Regression tests for one evaluation per candidate and independent task memory."""
from dataclasses import asdict
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from macro_agent import evolution_catalog as catalog,evolution_tasks as tasks,evolution_memory as memory
from macro_agent.common import digest,read_json,write_json
from macro_agent.placement_policy import Policy


def item(name="example"):
    return dict(id=name,ready=True,pdk="nangate45",family=catalog.BENCH_FAMILY,
                category="iscas",macros=0,cells=700,checkpoint="a"*64)


class EvolutionTests(unittest.TestCase):
    def test_campaign_uses_case_bound_receipts_and_task_scoped_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs=Path(tmp)
            registry=dict(cases=[item(),item("another")],seeds=catalog.seed_menu([]),live=True)
            with patch.object(tasks,"RUNS",runs),patch.object(memory,"RUNS",runs),patch.object(tasks.dispatcher,"RUNS",runs), \
                 patch.object(memory,"archives",return_value=[]),patch.object(catalog,"catalog",return_value=registry), \
                 patch.object(tasks,"launch"):
                def evaluate(identity,signature,resolve):
                    plan=resolve()
                    folder=runs/identity
                    folder.mkdir()
                    curve=plan["policy"]["momentum_curve"]
                    values=dict(native_hpwl_um=100-curve/10,stwl_um=110-curve/10,peak_density=1.,
                                overlap_count=0,boundary_count=0,row_count=0,rail_count=0)
                    report=dict(id=identity,plan_hash=digest(plan),plan=plan,values=values,
                                evidence=dict(protocol_sha256="protocol",binary_sha256="binary"))
                    write_json(folder/"dispatch-report.json",report)
                    state=dict(status="completed")
                    write_json(folder/"dispatch.json",state)
                    return state
                params=dict(id="evolution-"+"a"*32,case="example",rounds=1,macro="macro.0.0",standard="standard.0.100",proposer=tasks.RULE)
                folder=runs/params["id"]
                self.assertEqual(tasks.create(params)["prior"],[])
                self.assertEqual(tasks.create(params)["id"],params["id"])
                with self.assertRaises(ValueError):tasks.create(dict(params,rounds=2))
                self.assertEqual(memory.records(),[])
                with patch.object(tasks.dispatcher,"create_planned",side_effect=evaluate) as shared:
                    tasks.execute(folder)
                    self.assertEqual(shared.call_count,4)
                    tasks.execute(folder)
                    self.assertEqual(shared.call_count,4)
                state=read_json(folder/"evolution.json")
                self.assertEqual(state["status"],"completed",state.get("error"))
                self.assertEqual([t["slot"] for t in state["trials"]],["seed","companion","r1-crossover","r1-mutation"])
                ctx=read_json(folder/"contexts/r1-mutation.json")
                self.assertEqual(ctx["short"][-1]["slot"],"r1-crossover")
                self.assertIn("native_hpwl_um",ctx["short"][-1]["delta"])
                self.assertEqual(ctx["prior"],[])
                self.assertEqual(len(memory.records()),1)
                self.assertEqual(len(memory.records()[0]["observations"]),4)
                self.assertEqual(memory.retrieve(item(),exclude=params["id"]),[])
                self.assertEqual(memory.retrieve({**item(),"pdk":"sky130"}),[])
                self.assertEqual(memory.retrieve({**item(),"id":"other","macros":2}),[])
                next_task=tasks.create(dict(params,id="evolution-"+"b"*32,case="another"))
                self.assertEqual(next_task["prior"][0]["task"],params["id"])
                self.assertTrue(next_task["prior_patterns"])
                self.assertEqual(next_task["short"],[])
                self.assertFalse((runs/next_task["id"]/"experience.json").exists())

    def test_cancel_before_seed_does_not_start_evaluator(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            write_json(folder/"evolution.json",dict(status="queued",trials=[],short=[]))
            (folder/"cancel.request").touch()
            with patch.object(tasks.dispatcher,"create_planned") as submit:tasks.execute(folder)
            submit.assert_not_called()
            self.assertEqual(read_json(folder/"evolution.json")["status"],"cancelled")

    def test_memory_counts_distinct_tasks_and_preserves_counterexamples(self):
        policy=asdict(Policy())
        r=dict(task="one",case="A",family="ipl",features=dict(pdk="nangate45",topology="无硬宏"),policy=policy,
               gain=.02,gate_before=[0],gate_after=[0],rejected=[])
        worse=dict(r,task="two",case="B",gain=.2,gate_after=[1])
        pattern=memory.patterns([r,r,worse])[0]
        self.assertEqual((pattern["wins"],pattern["losses"],len(pattern["cases"]),len(pattern["sources"])),(1,1,2,2))

    def test_macro_free_case_and_unready_case(self):
        data=dict(cases=[item(),dict(item("blocked"),ready=False,reason="无授权")],seeds=catalog.seed_menu([]))
        with self.assertRaisesRegex(ValueError,"无硬宏"):catalog.select(data,"example","macro.20.0","standard.0.100")
        with self.assertRaisesRegex(ValueError,"无授权"):catalog.select(data,"blocked","macro.0.0","standard.0.100")
        p=catalog.candidate_plan(catalog.contract(item()),item(),asdict(Policy()))
        self.assertNotIn("macro",p["tools"])
        self.assertEqual(p["checkpoint"],item()["checkpoint"])

    def test_shared_slot_contention_keeps_the_same_job_during_start_and_poll(self):
        dispatch=tasks.dispatcher
        req={"action":"postroute_start","job_id":"pm-test"}
        replies=[RuntimeError("TASK_BUSY"),{"status":"running"},RuntimeError("SERVER_BUSY"),{"status":"completed"}]
        with tempfile.TemporaryDirectory() as tmp,patch.object(dispatch.remote,"placement_trial",side_effect=replies) as rpc, \
             patch.object(dispatch.time,"sleep"):
            folder=Path(tmp)
            s=dict(jobs={})
            row=dispatch.wait_placement(folder,s,"routing",req,post=True)
            self.assertEqual(row["status"],"completed")
            self.assertEqual([call.args[0]["action"] for call in rpc.call_args_list],
                             ["postroute_start","postroute_start","postroute_status","postroute_status"])
            self.assertEqual(set(call.args[0]["job_id"] for call in rpc.call_args_list),{"pm-test"})
            self.assertIsNone(s["waiting"])


if __name__=="__main__":unittest.main()
