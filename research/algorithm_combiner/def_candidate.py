"""Offline two-stage interchange preview. Does not dispatch or qualify a physical design."""
import argparse
from copy import deepcopy
from decimal import Decimal
import hashlib
from itertools import islice, zip_longest
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from macro_agent.common import read_json, write_json
from macro_agent.def_validation import lef_cells, read_def, section
from macro_agent.dsh_host import candidates
from macro_agent.macro_stages import accept_macro_candidate

SAMPLE = Path(__file__).with_name("def_preview")
TOOLS = ("neighbor_v1", "swap_v1")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def dbu(value, units):
    scaled = Decimal(str(value)) * units
    require(scaled.is_finite() and scaled == scaled.to_integral_value(), "nonintegral DBU")
    return int(scaled)


def library(path, units):
    """Accept a single rectangular port per pin. Store doubled DBU, including half-unit centers."""
    cells = lef_cells(path, units)
    text = path.read_text(encoding="utf-8")
    scale = re.findall(r"\bDATABASE\s+MICRONS\s+(\d+)\s*;", text)
    require(len(scale) == 1 and int(scale[0]) == units, "preview requires equal LEF/DEF units")
    names = re.findall(r"^MACRO\s+(\S+)", text, re.M)
    require(len(names) == len(cells) and set(names) == set(cells), "ambiguous LEF masters")
    for name, cell in cells.items():
        body = re.search(r"^MACRO " + re.escape(name) + r"\s+(.+?)^END " + re.escape(name) + r"\s*$",
                         text, re.M | re.S)[1]
        require(re.findall(r"\bCLASS\s+(\w+)\s*;", body) in (["BLOCK"], ["CORE"])
                and not re.search(r"\b(?:FOREIGN|OBS|SITE|SYMMETRY)\b", body), "unsupported master attributes")
        sizes = re.findall(r"\bSIZE\s+([\d.]+)\s+BY\s+([\d.]+)\s*;", body)
        require(len(sizes) == 1 and [dbu(v, units) for v in sizes[0]] == cell["size"]
                and min(cell["size"]) > 0, "invalid LEF size")
        anchors = {}
        for pin in cell["pins"]:
            match = re.search(r"^\s*PIN\s+" + re.escape(pin) + r"\s+(.*?)^\s*END\s+" +
                              re.escape(pin) + r"\s*$", body, re.M | re.S)
            require(match and pin not in anchors, "ambiguous LEF pin")
            shape = re.fullmatch(r"(?:DIRECTION\s+\w+\s*;\s*)?PORT\s+LAYER\s+\S+\s*;\s*"
                                 r"RECT\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s*;\s*END",
                                 match[1].strip())
            require(shape, "expected one rectangular pin " + name + "/" + pin)
            x, y, u, v = (dbu(coord, units) for coord in shape.groups())
            require(0 <= x < u <= cell["size"][0] and 0 <= y < v <= cell["size"][1], "pin outside master")
            anchors[pin] = (x + u, y + v)
        cell["anchors"] = anchors
    return cells


def pin_hpwl(design, cells):
    total = 0
    for name, nodes in design["nets"].items():
        points = []
        for inst, pin in nodes:
            component = design["components"][inst]
            x, y = component["placement"][1:3]
            dx, dy = cells[component["master"]]["anchors"][pin]
            points.append((2 * x + dx, 2 * y + dy))
        require(len(points) >= 2, "incomplete net " + name)
        total += sum(max(axis) - min(axis) for axis in zip(*points))
    return total / 2


def overlap(a, b, gap):
    return all(a[i] < b[i + 2] + gap and b[i] < a[i + 2] + gap for i in (0, 1))


def check_geometry(design, cells, contract):
    core = [dbu(v, design["units"]) for v in contract["core_area_microns"]]
    die = design["die"]
    require(die and len(core) == 4 and all(die[i] <= core[i] < core[i + 2] <= die[i + 2]
                                           for i in (0, 1)), "core outside die")
    grid, gap = contract["grid_dbu"], contract["spacing_dbu"]
    require(type(grid) is int and grid > 0 and type(gap) is int and gap >= 0, "invalid grid or spacing")
    boxes = []
    for reserved in contract["reserved_boxes_dbu"]:
        require(len(reserved) == 4 and all(type(v) is int for v in reserved)
                and reserved[0] < reserved[2] and reserved[1] < reserved[3], "invalid reserved rectangle")
    for name, item in design["components"].items():
        p = item["placement"]
        require(p and p[3] == "N", "unplaced or unsupported orientation " + name)
        x, y = p[1:3]
        w, h = cells[item["master"]]["size"]
        box = [x, y, x + w, y + h]
        require(all(core[i] <= box[i] and box[i + 2] <= core[i + 2] for i in (0, 1)), "core bounds " + name)
        if cells[item["master"]]["hard_macro"]:
            require(all((box[i] - core[i]) % grid == 0 for i in (0, 1)), "off grid " + name)
            require(not any(overlap(box, b, gap) for b in contract["reserved_boxes_dbu"]), "reserved area " + name)
        require(not any(overlap(box, b, gap) for b in boxes), "overlap or spacing " + name)
        boxes.append(box)


def check_host(floorplan, design, cells, contract):
    check = accept_macro_candidate(floorplan, design, cells, contract)
    require(check["passed"] and not check["restored_unplaced_stdcell_sentinels"],
            "host rejected: " + ", ".join(check["errors"]))
    check_geometry(design, cells, contract)


def inputs(files):
    contract = read_json(files["contract.json"])
    require(set(contract) == {"design", "units", "core_area_microns", "macro_placement",
                              "grid_dbu", "spacing_dbu", "reserved_boxes_dbu"}
            and set(contract["macro_placement"]) == {"macros"}, "unsupported contract constraints")
    floorplan, design = (read_def(files[name]) for name in ("floorplan.def", "baseline.def"))
    require(design["design"] == contract["design"] and design["units"] == contract["units"] > 0, "design or units")
    require(design["nets"] and not design["pins"] and not any(design["physical"].values()),
            "preview requires simple component nets without additional DEF constraints")
    cells = library(files["cells.lef"], design["units"])
    for name, item in design["components"].items():
        require(item["master"] in cells, "unknown master " + name)
        if not cells[item["master"]]["hard_macro"]:
            require(item["placement"] and item["placement"][0] == "FIXED", "expected fixed anchor")
    for links in design["nets"].values():
        for inst, pin in links:
            require(inst in design["components"] and pin in cells[design["components"][inst]["master"]]["anchors"],
                    "unresolved terminal " + inst + "/" + pin)
    for filename in ("floorplan.def", "baseline.def"):
        text = files[filename].read_text(encoding="utf-8")
        require(re.fullmatch(r"VERSION 5\.8\s*;\s*DESIGN \S+\s*;\s*UNITS DISTANCE MICRONS \d+\s*;\s*"
                             r"DIEAREA\s*\(\s*-?\d+\s+-?\d+\s*\)\s*\(\s*-?\d+\s+-?\d+\s*\)\s*;\s*"
                             r"COMPONENTS \d+\s*;\s*(?:-\s+[^;]+;\s*)*END COMPONENTS\s+"
                             r"NETS \d+\s*;\s*(?:-\s+[^;]+;\s*)*END NETS\s+END DESIGN\s*", text),
                "unsupported DEF structure")
        for row in section(text, "COMPONENTS"):
            require(re.fullmatch(r"\S+\s+\S+\s+\+\s+(?:UNPLACED|(?:PLACED|FIXED)\s+\(\s*-?\d+\s+-?\d+\s*\)\s+N)",
                                 row.strip()), "unsupported component attributes")
        for row in section(text, "NETS"):
            require(re.fullmatch(r"\S+(?:\s+\(\s*\S+\s+\S+\s*\)){2,}", row.strip()), "unsupported net attributes")
    check_host(floorplan, design, cells, contract)
    return floorplan, design, cells, contract


def render(text, baseline, candidate):
    """Change only coordinates in the COMPONENTS section of a fresh copy."""
    block = re.search(r"^COMPONENTS\s+\d+\s*;.*?^END COMPONENTS\s*$", text, re.M | re.S)
    body = block[0]
    for name, item in candidate["components"].items():
        if item == baseline["components"][name]:
            continue
        x, y = item["placement"][1:3]
        pattern = (r"^(\s*-\s+" + re.escape(name) + r"\s+\S+\s+\+\s+PLACED\s+\(\s*)"
                   r"-?\d+(\s+)-?\d+(\s*\)\s+N\s*;)")
        body, count = re.subn(pattern, lambda m: f"{m[1]}{x}{m[2]}{y}{m[3]}", body, flags=re.M)
        require(count == 1, "non-unique placement " + name)
    return text[:block.start()] + body + text[block.end():]


def apply_batch(baseline, batch, movable):
    result = deepcopy(baseline)
    changed = set()
    for move in batch["moves"]:
        name = move["macro_id"]
        require(name in movable and name not in changed and set(move) == {"macro_id", "x", "y"}, "invalid move")
        require(type(move["x"]) is int and type(move["y"]) is int, "integer DBU required")
        result["components"][name]["placement"][1:3] = move["x"], move["y"]
        changed.add(name)
    require(changed, "empty batch")
    return result


def fingerprints(files):
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}


def ranking_view(design, cells, contract, movable):
    """Use unweighted macro centers for ordering only. Pin coordinates determine acceptance."""
    x, y, right, top = [dbu(v, design["units"]) for v in contract["core_area_microns"]]
    macros = []
    for key, component in design["components"].items():
        width, height = cells[component["master"]]["size"]
        px, py = component["placement"][1:3]
        macros.append(dict(id=key, x=px, y=py, width=width, height=height, fixed=key not in movable))
    nets = []
    for nodes in design["nets"].values():
        keys = sorted({name for name, _ in nodes})
        if len(keys) >= 2:
            nets.append(dict(nodes=keys, weight=1))
    view = dict(core=dict(x=x, y=y, width=right-x, height=top-y), ports=[], macros=macros, nets=nets,
                min_spacing=contract["spacing_dbu"], grid=contract["grid_dbu"],
                blockages=[dict(x=a, y=b, width=c-a, height=d-b)
                            for a, b, c, d in contract["reserved_boxes_dbu"]])
    return view


def rank_preview(design, cells, contract, movable, rule, budget):
    from macro_agent.placement_rules import ranked

    actions, count = ranked(ranking_view(design, cells, contract, movable), movable, rule, seed=7, budget=budget)
    return [("swap_v1" if row["swap"] else "neighbor_v1", batch) for row, batch in actions], count


def preview(folder, output, budget=13, tools=TOOLS, *, rule=None, iterative=False):
    require(type(budget) is int and 0 <= budget <= 80, "budget must be 0..80")
    require(tools and all(t in TOOLS for t in tools) and len(set(tools)) == len(tools), "invalid strategy")
    files = {name: folder / name for name in ("contract.json", "cells.lef", "floorplan.def", "baseline.def")}
    hashes = fingerprints(files)
    floorplan, baseline, cells, contract = inputs(files)
    source = files["baseline.def"].read_bytes()
    movable = sorted(contract["macro_placement"]["macros"])
    require(movable, "no movable macro")
    before = pin_hpwl(baseline, cells)
    if iterative:
        from macro_agent.rule_refinement import walk

        require(rule is not None and tuple(tools) == TOOLS, "iterative preview requires a rule and both tools")

        def measure(parent, batch):
            candidate = apply_batch(parent, batch, movable)
            try:
                check_host(floorplan, candidate, cells, contract)
            except ValueError as exc:
                return None, None, str(exc)
            return candidate, pin_hpwl(candidate, cells), None

        best, trace = walk(baseline, before, rule, budget, 7, movable, width=1,
                           view=lambda p: ranking_view(p, cells, contract, movable), measure=measure)
        report = dict(stage="offline_def_iterative_preview", design=baseline["design"],
                      dbu_per_micron=baseline["units"], inputs=hashes, before_dbu=before,
                      after_dbu=trace["after"], evaluated=trace["evaluated"], budget=budget,
                      rule_hash=trace["rule_hash"], ranking_proxy="component_centers",
                      acceptance_metric="rectangular_pin_hpwl_dbu", trace=trace,
                      readback=False, native_execution=False)
        return _publish(output, files, source, floorplan, baseline, cells, contract,
                        best if trace["accepted"] else None, report)

    placements = baseline["components"]
    snapshot = dict(grid=contract["grid_dbu"], macros=[
        dict(id=k, x=placements[k]["placement"][1], y=placements[k]["placement"][2], fixed=False) for k in movable])
    streams = [candidates(snapshot, tool, budget) for tool in tools]
    trials = ((name, batch) for group in zip_longest(*streams)
              for name, batch in zip(tools, group) if batch is not None)
    if rule is not None:
        require(tuple(tools) == TOOLS, "rule preview requires both tools")
        trials, generated = rank_preview(baseline, cells, contract, movable, rule, budget)
    best, selected, winner = before, None, None
    attempts = []
    for name, batch in islice(trials, budget):
        trial = dict(tool=name, moves=batch["moves"])
        attempts.append(trial)
        candidate = apply_batch(baseline, batch, movable)
        try:
            check_host(floorplan, candidate, cells, contract)
        except ValueError as exc:
            trial.update(legal=False, reason=str(exc))
            continue
        score = pin_hpwl(candidate, cells)
        trial.update(legal=True, pin_hpwl_dbu=score)
        if score < best:
            best, selected = score, candidate
            winner = trial
    report = dict(stage="offline_def_pin_preview", design=baseline["design"], dbu_per_micron=baseline["units"],
                  inputs=hashes,
                  before_dbu=before, after_dbu=best, attempts=attempts, budget=budget, evaluated=len(attempts),
                  winner=winner, readback=False, native_execution=False)
    if rule is not None:
        from macro_agent.common import digest
        report.update(rule=rule, rule_hash=digest(rule), generated=generated, seed=7,
                      ranking_proxy="component_centers", acceptance_metric="rectangular_pin_hpwl_dbu")
    return _publish(output, files, source, floorplan, baseline, cells, contract, selected, report)


def _publish(output, files, source, floorplan, baseline, cells, contract, selected, report):
    """Read back the complete retained design before publishing even a multi-step path."""
    hashes, best, before = report["inputs"], report["after_dbu"], report["before_dbu"]
    require(fingerprints(files) == hashes, "input changed during evaluation")
    output.mkdir(parents=True, exist_ok=False)
    if selected:
        data = render(source.decode("utf-8"), baseline, selected).encode("utf-8")
        with TemporaryDirectory(dir=output) as tmp:
            path = Path(tmp) / "candidate.def"
            path.write_bytes(data)
            saved = read_def(path)
            require(saved == selected, "DEF semantic mismatch")
            check_host(floorplan, saved, cells, contract)
            require(pin_hpwl(saved, cells) == best and best < before, "score mismatch")
            require(fingerprints(files) == hashes, "input changed during readback")
            path.rename(output / path.name)
        report.update(readback=True, candidate_sha256=hashlib.sha256(data).hexdigest())
    write_json(output / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=SAMPLE)
    parser.add_argument("--output", type=Path, required=True, help="new directory for the report and any improvement")
    parser.add_argument("--budget", type=int, default=13)
    parser.add_argument("--tools", nargs="+", default=TOOLS, choices=TOOLS)
    args = parser.parse_args()
    result = preview(args.input, args.output, args.budget, args.tools)
    print(result["stage"], result["before_dbu"], "->", result["after_dbu"], "DBU, readback", result["readback"])
