"""Placement-specific rule proposals and the handoff to the existing Algorithm Agent."""
from copy import deepcopy
from pathlib import Path

from . import algorithm_agent as agent
from .common import digest, read_json, write_json
from .placement_rules import RULE_SCHEMA, compile_operator, validate_rule

SYSTEM = """Return one scoring rule for frozen macro candidate actions. Output only the requested JSON.
Use when=always with identical branches for a constant, or different branches for a conditional.
Scores are estimated savings, larger is better. centroid uses weighted peer centers, pair uses
pair distances corrected for shared edges, mean averages both, minimum takes the smaller,
per_macro divides the mean by the number moved. defer places matching actions last.
tight means near obstacles, fixed_risk means a fixed obstacle intersects a spacing envelope,
fanout means a net with at least four pins, swap means two moved macros, opposed means signs
disagree, shared means a shared edge, overshoot means centroid exceeds twice the positive pair gain.
Feedback counts features present on only one side of a ranking inversion. unsafe counts feature
hits on geometry failures. Reduce illegal proposals first, then incorrect orderings.
Do not change coordinates, objective or budget. No claims about final quality."""


class ModelProposer:
    """Optional provider. It never receives design files, coordinates or executable source."""

    def __init__(self, directory, model, *, provider=None):
        self.path = Path(directory) / "generation.json"
        if self.path.exists():
            raise FileExistsError(self.path)
        self.model = model
        self.provider = provider
        self.calls = []

    def __call__(self, previous=None, feedback=None):
        if len(self.calls) >= 2:
            raise ValueError("rule generation limit reached")
        if not self.calls:
            if previous is not None or feedback is not None:
                raise ValueError("expected fusion first")
            context = {"task": "Fuse centroid and pair without measurements."}
        else:
            if self.calls[0]["status"] != "generated" or previous != self.calls[0]["rule"] or not feedback:
                raise ValueError("rewrite requires the first program and measured feedback")
            context = {"task": "Rewrite one conditional from the errors.", "previous": previous, "feedback": feedback}
        agent.quota_guard()
        if self.provider is None:
            from .chatgpt_provider import ChatGPTProvider
            self.provider = ChatGPTProvider(model=self.model)
            self.provider.resolve_model()
        receipt = dict(context=deepcopy(context), model=self.model, effort="high", status="reserved")
        self.calls.append(receipt)
        self._save()
        try:
            result, usage = self.provider.generate(SYSTEM, context, RULE_SCHEMA, 7, reasoning_effort="high")
            receipt["usage"] = usage
            rule = validate_rule(result)
            receipt.update(status="generated", rule=rule, rule_hash=digest(rule))
            return rule
        except Exception as exc:
            receipt.update(status="failed", error_type=type(exc).__name__)
            raise
        finally:
            self._save()

    def _save(self):
        write_json(self.path, dict(system=SYSTEM, schema=RULE_SCHEMA, calls=self.calls))


def stage_rule(run, request_id, program):
    """Compile a data-only program for a fresh ToolRequest. Validation remains host-owned."""
    directory = agent.job_path(run, request_id)
    job = read_json(directory / "job.json")
    request = job["request"]
    if (request != read_json(directory / "request.json") or request["request_id"] != request_id
            or digest(read_json(directory / "snapshot.json")) != request["base_state_id"]):
        raise ValueError("request or snapshot mismatch")
    if job["status"] != "requested" or job["code_attempts"] or job["model_calls"]:
        raise ValueError("fresh request required")
    rule = validate_rule(program["selected"])
    if (program["schema"] != "placement_rule_v1" or program["selected_hash"] != digest(rule)
            or rule != (program["proposed"] if program["validation"]["accepted"] else program["initial"])):
        raise ValueError("invalid rule selection")
    operator, sha = compile_operator(rule)
    if "source_hash" in program and program["source_hash"] != sha:
        raise ValueError("operator source mismatch")
    spec = agent.check_spec(dict(metric=request["metric"], units=request["units"],
                                  hard_constraints=request["hard_constraints"],
                                  variables="Target macro x and y coordinates only.",
                                  method="Score one-step translations and swaps with " + digest(rule),
                                  assumptions="Fixed grid and frozen macro centers.",
                                  limitations="Toy scope. Recheck every candidate on the host."), request)
    write_json(directory / "model-spec.json", spec)
    write_json(directory / "code.json", operator)
    write_json(directory / "rule.json", dict(rule=rule, source_hash=sha, rule_hash=digest(rule)))
    (directory / "operator.py").write_text(operator["source"], encoding="utf-8")
    job.update(status="coded", code_attempts=1, model_spec=spec, source_hash=sha)
    job["history"].append(dict(step_id="compile_rule", source_hash=sha, model_calls=0,
                               **{"from": "requested", "to": "coded"}))
    write_json(directory / "job.json", job)
    return sha
