"""Placement-specific rule proposals and the handoff to the existing Algorithm Agent."""
from copy import deepcopy
from math import isfinite
from pathlib import Path

from . import algorithm_agent as agent
from .common import digest, read_json, write_json
from .placement_rules import RULE_SCHEMA, compile_operator, validate_rule, validate_scoring
from .rule_calibration import gate_passes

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


def selected_rule(program):
    """Check the recipe before either direct use or staging. No source is read from it."""
    shared = program["schema"] == "placement_rule_v3"
    initial = validate_scoring(program["initial"]) if shared else validate_rule(program["initial"])
    proposal = validate_scoring(program["proposed"])
    validation = program["validation"]
    accepted = validation["accepted"]
    if shared or program["schema"] == "placement_rule_v2":
        if not shared and "rows" in validation:
            failures = [sum(r["failures"][i] for r in validation["rows"]) for i in (0, 1)]
        else:
            failures = validation["illegal"]
        delta = validation["delta"]
        if (program["cross_design_certified"] is not False
                or type(delta) not in (int, float) or not isfinite(delta)
                or type(failures) is not list or len(failures) != (3 if shared else 2)
                or any(type(n) is not int or n < 0 for n in failures)):
            raise ValueError("invalid validation data")
        if shared:
            extra = validation["interval_delta"]
            if (program["version"] != "0.3" or "move" not in initial or "two_pin" not in proposal
                    or type(extra) not in (int, float) or not isfinite(extra)
                    or accepted != gate_passes(delta, extra, failures)):
                raise ValueError("invalid shared-net rule package")
        elif (program["version"] != "0.2" or "move" not in proposal
              or accepted != (delta > 1e-12 and failures[1] <= failures[0])):
            raise ValueError("invalid local rule package")
    elif (program["schema"] != "placement_rule_v1" or program.get("version", "0.1") != "0.1"
          or "when" not in proposal):
        raise ValueError("unsupported rule version")
    rule = validate_scoring(program["selected"])
    if (type(accepted) is not bool or rule != (proposal if accepted else initial)
            or program["selected_hash"] != digest(rule)):
        raise ValueError("invalid rule selection")
    return rule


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
    rule = selected_rule(program)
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
