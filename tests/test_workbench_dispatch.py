"""Regressions for human dispatch, archived selection and native metric provenance."""
import hashlib
import itertools
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from macro_agent import workbench_dispatch as dispatch
from macro_agent.common import write_json
from macro_agent.dispatch_plans import freeze, full_profiles
from macro_agent import dispatch_tools
from macro_agent.placement_policy import CASE
from macro_agent.placement_history import lineage, round_reflections
from macro_agent.placement_policy import digest
from macro_agent.workbench_metrics import full_metrics
from macro_agent.workbench_native_reports import collect


class WorkbenchTests(unittest.TestCase):
    def test_seven_native_stages_and_every_provider_combination_without_local_archive(self):
        from macro_agent.dispatch_plans import sram_profile
        menu = sram_profile()["stages"]
        self.assertEqual([s["id"] for s in menu], list(dispatch_tools.STAGES))
        with tempfile.TemporaryDirectory() as tmp:
            for choices in itertools.product(*(s["tools"] for s in menu)):
                tools = {stage["id"]:tool["id"] for stage,tool in zip(menu,choices)}
                p = freeze({"case": CASE, "tools": tools}, Path(tmp))
                self.assertEqual(p["engines"], tools)
                self.assertEqual(p["family"], dispatch_tools.FAMILY)
            with self.assertRaisesRegex(ValueError,"不兼容"):
                freeze({"case": CASE, "tools": {**tools,"drc":"innovus.routing"}}, Path(tmp))

    def test_cross_engine_report_requires_every_receipt_and_matching_def(self):
        from macro_agent.placement_policy import digest as job_digest
        tools = {k:("ieda" if i%2 else "innovus")+"."+k for i,k in enumerate(dispatch_tools.STAGES)}
        plan = freeze({"case":CASE,"tools":tools})
        state = dict(id="dispatch-"+"1"*32, plan=plan)
        req = dict(case=CASE, identity=state["id"], family=plan["family"], policy=plan["policy"], tools=tools)
        job = "ds-"+job_digest(req)[:24]
        receipts = [dict(stage=k,tool=v,input_sha256=str(i),output_sha256=str(i+1)) for i,(k,v) in enumerate(tools.items())]
        row = dict(request=dict(**req,job_id=job,action="start"),job_id=job,status="completed",receipts=receipts,
                   values={"drc_count":7},final_def_sha256=receipts[-1]["output_sha256"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(dispatch.remote,"stage_dispatch",return_value=row) as rpc, \
                patch.object(dispatch.time,"sleep"), patch.object(dispatch.remote,"fetch_dispatch_def") as fetch:
            rpc.side_effect = [RuntimeError("Connection closed by worker"), row]
            scope, values, evidence = dispatch.run_stage_dispatch(Path(tmp),state)
            self.assertEqual(rpc.call_args_list[0],rpc.call_args_list[1])
            rpc.side_effect = None
            self.assertEqual(values["drc_count"],7)
            self.assertEqual(evidence["tools"],tools)
            fetch.assert_called_once()
            receipts[2]["input_sha256"] = "unrelated"
            with self.assertRaisesRegex(ValueError,"交接"):
                dispatch.run_stage_dispatch(Path(tmp),state)
            receipts[2]["input_sha256"] = "2"
            receipts.pop()
            with self.assertRaisesRegex(ValueError,"七份"):
                dispatch.run_stage_dispatch(Path(tmp),state)

    def test_only_case_bound_tools_can_be_dispatched(self):
        profile = next(p for p in full_profiles() if p["case"] == "s35932_nangate45_t")
        selected = {s["id"]:s["tools"][0]["id"] for s in profile["stages"]}
        body = {"tools":selected,"case":profile["case"]}
        self.assertEqual([s["id"] for s in freeze(body)["stages"]],list(selected))
        with self.assertRaisesRegex(ValueError,"不兼容"):
            freeze({**body,"tools":{**selected,"placement":selected["routing"]}})
        del selected["routing"]
        with self.assertRaisesRegex(ValueError,"阶段"):
            freeze(body)

    def test_duplicate_submission_binds_one_worker_and_one_plan(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dispatch, "RUNS", Path(tmp)), \
                patch.object(dispatch, "launch") as launch, patch.object(dispatch, "freeze", return_value={"stages":[]}):
            body = dict(id="dispatch-"+"a"*32,case="fixture",tools={"a":"tool"})
            first = dispatch.create(body)
            self.assertEqual(dispatch.create(body),first)
            with self.assertRaisesRegex(ValueError,"另一份配置"):
                dispatch.create({**body,"tools":{"a":"different"}})
            launch.assert_called_once()

    def test_changed_objective_and_original_long_reflection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a,b = root/"original",root/"continued"
            trials = [dict(slot=s, job_id=s, hpwl_dbu=h, status="completed",operator=op,round=r,parents=[])
                      for s,h,op,r in [("seed",100,"seed",0),("r1-mutation",70,"mutation",1)]]
            first = dict(case="fixture",experiment="old",trials=trials,search_metric="native_ipl_hpwl_dbu")
            write_json(a/"campaign.json", first)
            ctx = dict(previous_long_reflection="earlier observation",parents=[],development_archive=[
                dict(slot="r2-crossover",score=.72)])
            own = [dict(slot="r2-crossover",round=2,operator="crossover",parents=["seed"],job_id="x",status="completed",score=.72),
                   dict(slot="r2-mutation",round=2,operator="mutation",parents=["r2-crossover"],job_id="m",status="completed",
                        score=.65,reflection="persisted long",context_id=digest(ctx))]
            extended = dict(case="fixture",experiment="new",trials=[dict(t,score=i+1) for i,t in enumerate(trials)]+own,
                            inherited=2,parent=str(a),search_metric="multi_qor")
            write_json(b/"contexts/r2-mutation.json",{**ctx,"context_id":digest(ctx)})
            h=lineage(b,extended,root)
            self.assertEqual([(r["before"],r["after"]) for r in h["rounds"]],[(None,"seed"),("seed","r1-mutation"),("seed","r2-mutation")])
            m=round_reflections(b,extended,root,2)["mutation"]
            self.assertEqual((m["reflection"],m["previous_long"],m["crossover_feedback"]["score"]),("persisted long","earlier observation",.72))
            write_json(b/"contexts/r2-mutation.json",{**ctx,"previous_long_reflection":"changed","context_id":digest(ctx)})
            with self.assertRaisesRegex(ValueError,"身份不一致"): round_reflections(b,extended,root,2)

    def test_final_route_and_final_drc_survive_missing_power_and_multiclock_tns(self):
        route = {"route":{"total_wire_length":80,"total_via_num":10,"routed_net_num":5,"total_net_num":5},
                 "dr_summary":{"total_violation_num":540}}
        timing = "| a | CK | max | 2 | 3 | 0 | -0.5 | NA |\n| CLK | max | -1.4 |\n| CLK2 | max | -2.3 |"
        reports = {"routing":{"text":json.dumps(route)}, "timing":{"text":timing},
                   "routed_readback":{"text":"| All Instances | 12 | 1 | 172.6 | 1 |"}}
        values, clocks=full_metrics({"hpwl_microns":50},{"drc":{"violation_count":0}},{"reports":reports})
        self.assertEqual((values["wire_um"],values["drc_count"],values["cell_area_um2"],values["setup_wns"]),(80,0,172.6,-.5))
        self.assertNotIn("power_mw",values)
        self.assertNotIn("setup_tns",values)
        self.assertEqual(clocks["max"],dict(CLK=-1.4,CLK2=-2.3))

    def test_native_delivery_uses_last_routing_pass_and_authenticates_its_log(self):
        from macro_agent.stage_dispatch_native import verified_measurements
        from macro_agent.placement_trial import sha
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            routing = work/"routing"
            routing.mkdir()
            routed = routing/"native.def"
            routed.write_text("NETS 1 ;\n- a ( x Y ) + ROUTED m1 ( 0 0 ) ( 1 0 ) ;\nEND NETS\n")
            log = routing/"console.log"
            log.write_text("#Total wire length = 3 um.\n#Total number of vias = 1\n"
                           "#Total wire length = 483977 um.\n#Total number of vias = 1571\n")
            receipt = dict(stage="routing", tool="innovus.routing", log_sha256=sha(log), reports={})
            row = dict(values={}, final_def_sha256=sha(routed), receipts=[receipt])
            self.assertEqual(verified_measurements(work,row),
                             dict(wire_um=483977, vias=1571, route_nets=1, routed_nets=1))
            log.write_text("#Total wire length = 4 um.\n#Total number of vias = 1\n")
            with self.assertRaisesRegex(ValueError,"回执"):
                verified_measurements(work,row)

    def test_failed_stage_retry_preserves_evidence_and_refuses_a_changed_prefix(self):
        from macro_agent import stage_dispatch_worker as server
        from macro_agent.placement_trial import sha
        with tempfile.TemporaryDirectory() as tmp, patch.object(server,"ROOT",Path(tmp)):
            job="ds-"+"1"*24
            parent, state=server.paths(job)
            state.parent.mkdir(parents=True)
            work=Path(tmp)/"retry"
            work.mkdir()
            design=work/"input.def"
            design.write_text("frozen input")
            (parent/"input").mkdir()
            log=parent/"input/console.log"
            log.write_text("native input")
            req=dict(case=CASE, family=dispatch_tools.FAMILY, policy={}, tools={"input":"ieda.input"})
            row=dict(stage="input",tool="ieda.input",input_sha256=sha(design),output_sha256=sha(design),
                     log_sha256=sha(log),reports={})
            write_json(state,dict(job_id=job,status="failed",request=req,receipts=[row],values={}))
            source,_,receipts=server.accepted_prefix(work,{**req,"retry_from":job})
            self.assertEqual(source,design)
            self.assertEqual(receipts[0]["source_job"],job)
            self.assertEqual((work/"input/console.log").read_text(),"native input")
            self.assertEqual(json.loads(state.read_bytes())["status"],"failed")
            log.write_text("changed")
            with self.assertRaisesRegex(ValueError,"回执"):
                server.accepted_prefix(work,{**req,"retry_from":job})
            with self.assertRaisesRegex(ValueError,"同一配置"):
                server.accepted_prefix(work,{**req,"tools":{"input":"innovus.input"},"retry_from":job})

    def test_repeat_retry_click_creates_one_attempt_for_a_frozen_failed_run(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(dispatch,"RUNS",Path(tmp)), patch.object(dispatch,"launch") as launch:
            parent = "dispatch-"+"b"*32
            plan = dict(family=dispatch_tools.FAMILY,case=CASE)
            previous = dict(id=parent,status="failed",plan=plan,plan_hash=dispatch.digest(plan),jobs={"flow":"ds-"+"a"*24})
            write_json(Path(tmp)/parent/"dispatch.json",previous)
            retry = dispatch.retry_failed(parent)
            self.assertEqual(dispatch.retry_failed(parent),retry)
            self.assertNotEqual(retry["id"],parent)
            self.assertEqual(retry["plan"]["retry_from"],previous["jobs"]["flow"])
            launch.assert_called_once()
            write_json(Path(tmp)/parent/"dispatch.json",{**previous,"status":"cancelled"})
            with self.assertRaisesRegex(ValueError,"失败调度"):
                dispatch.retry_failed(parent)

    def test_ieda_drc_and_physical_connectivity_remain_distinct_measurements(self):
        from macro_agent.stage_dispatch_native import collect_metrics
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage/"console.log").touch()
            write_json(stage/"drc_summary.json", dict(checked=["metal_short"], execution_started=True, violation_count=7))
            (stage/"connectivity.rpt").write_text("nets 299\ndisconnected 3\nsingle_pin 0\nclean 0\n")
            measured = {"route_nets":299}
            collect_metrics("drc","ieda",stage,measured)
            self.assertEqual((measured["drc_count"],measured["disconnected_nets"],measured["connectivity_clean"]), (7,3,False))
            with self.assertRaisesRegex(ValueError,"网络数"):
                collect_metrics("drc","ieda",stage,{"route_nets":298})

    def test_ista_uniform_bus_ranges_preserve_lookup_tables_and_all_bit_indices(self):
        from macro_agent.stage_dispatch_native import ista_sram_library
        buses = {"din0":44,"dout0":44,"addr0":6,"wmask0":6,"dout1":44,"addr1":6}
        arc = 'timing() { related_pin : "clk0"; cell_rise(CELL_TABLE) { values("0.3"); } }'
        original = "\n".join(f"bus({name}) {{ pin({name}[{size-1}:0]) {{ {arc} }} }}" for name,size in buses.items())
        explicit = ista_sram_library(original)
        self.assertEqual(explicit.count(arc), len(buses))
        for name,size in buses.items():
            bits = re.findall(r'pin\('+name+r'\[(\d+)\]\)',explicit)
            self.assertEqual([int(i) for i in bits], list(range(size)))
        with self.assertRaisesRegex(ValueError,"时序模型"):
            ista_sram_library(original.replace("din0[43:0]","din0[42:0]"))

    def test_ipower_requires_the_recorded_vectorless_activity_before_publishing(self):
        from macro_agent.stage_dispatch_native import collect_metrics
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)
            (stage/"timing").mkdir()
            (stage/"power").mkdir()
            (stage/"console.log").touch()
            (stage/"timing/gcd.rpt").write_text("| a | CK | max | 2 | 3 | 0 | -0.5 | NA |\n"
                                                "| b | CK | min | 2 | 3 | 0 | 0.02 | NA |")
            (stage/"power/gcd.pwr").write_text("Total Power == 0.005 W\nNet Switch Power == 0.001\n"
                                               "Cell Internal Power == 0.003\nCell Leakage Power == 0.001\n")
            activity=stage/"power/activity_source.json"
            write_json(activity,{"refused":False,"toggle_default":0.10000000149})
            values={}
            collect_metrics("analysis","ieda",stage,values)
            self.assertEqual((values["power_mw"],values["setup_wns"],values["hold_wns"]), (5,-0.5,0.02))
            write_json(activity,{"refused":True,"toggle_default":None})
            with self.assertRaisesRegex(ValueError,"活动来源"):
                collect_metrics("analysis","ieda",stage,{})

    def test_native_report_rejects_stale_source_or_final_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            results={}
            for stage,name,data in (("routing","rt/violation_reporter/route_summary.json",'{"route":{}}'),
                                    ("timing","timing/top.rpt","slack"),("routed_readback","report/routed_readback.rpt","area")):
                folder=root/"attempts"/stage
                f=folder/"result"/name; f.parent.mkdir(parents=True)
                f.write_bytes(data.encode())
                results[stage]={"receipt_ref":str(folder/"receipt.json"),"artifact_refs":[{"path":str(f),"sha256":hashlib.sha256(f.read_bytes()).hexdigest()}]}
            write_json(root/"task.json",dict(status="target_met",contract=dict(goal="full_backend",top="top"),
                                            final_def={"sha256":"original"},results=results))
            self.assertEqual(len(collect(root,"original")["reports"]),3)
            with self.assertRaisesRegex(ValueError,"Final layout"): collect(root,"different")
            f.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"changed"): collect(root,"original")
