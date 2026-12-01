"""--brute-force: explore both sides of `if`s across several emulation runs.

Anti-analysis checks (VM detection, geo blocks, sandbox tests) usually
end a script early on one side of an `if`. Each run here is a normal
emulation with a set of `if` decisions inverted ("flips"). Search is
greedy:

1. Run normally.
2. Try flipping the decisions the best run made, one at a time. Only flips
   that can reach something new are tried (see `worth_flipping`).
3. Keep the deepest of those runs if it beats the best. When several flips
   each went deeper, also try them together.
4. Repeat from the new best, with the decisions it newly reached.

It stops when no flip improves the run or `max_runs` is spent. Every run is
pure emulation from the start of the script: fresh answers and virtual
disk, nothing executed. docs/brute-force.md has the details.

"Deeper" compares, in order: distinct IOCs, distinct events, steps.
The report is the deepest run's: its trace (the `forced_branch` events are
its flips) and its dropped files. Its IOCs and unanswered questions are
those of every explored path, the run's own first.
"""

from __future__ import annotations

from typing import Callable, Dict, List

_IOC_KEYS = ("urls", "domains", "ips", "files_written", "files_executed", "shell_commands", "shell_commands_partial")
# reported from every explored path
_UNION_KEYS = ("urls", "domains", "ips", "shell_commands", "shell_commands_partial", "files_written", "files_read",
               "files_executed", "paths_probed", "apps")
_NOISE = {"assumption", "forced_branch", "error_raised", "note", "use", "error_skipped", "stop", "model_error", "caught_error"}


def score(report: dict) -> tuple:
    """(distinct IOCs, distinct events, steps). Events count once however
    often they repeat, so flipping a polling loop's later iterations
    doesn't look deeper."""
    iocs = report["iocs"]
    n_iocs = sum(len(iocs.get(k, [])) for k in _IOC_KEYS) + len(report.get("dropped_files", []))
    distinct = {
        (e["kind"], e.get("source"), e.get("command"), e.get("path"), str(e.get("urls")), str(e.get("data")))
        for e in report["events"] if e["kind"] not in _NOISE
    }
    return (n_iocs, len(distinct), report["steps"])


def worth_flipping(decision: dict, covered) -> bool:
    """Whether inverting this `if` can reach something no run has reached.
    Every `if` can be flipped, so getting past an `if` never depends on
    values: a flip matters for what it runs instead, or what it stops.

    - The branch it took left early (an error, `return`, `exit repeat`):
      the flip shows what comes after. Worth it.
    - Its branches set a variable that a loop reads in its condition, count
      or list, and the loop's body then didn't run (`if … then set keepGoing
      to false`, then `repeat while keepGoing`): loops aren't flipped, so
      the value is the only way in. Worth it.
    - The flip would run nothing (an `if` without `else` that was taken),
      or a branch some run already ran: nothing new. Skipped.

    `covered` has the id of each branch that ran (`Emulator.covered`)."""
    if decision.get("abrupt") or decision.get("feeds_loop"):
        return True
    other = decision.get("other")
    return other is not None and id(other) not in covered


def explore(run: Callable[[frozenset], object], max_runs: int = 40, log: list = None) -> dict:
    """`run(flips)` emulates once and returns the Emulator. Returns the
    deepest run's report, with the IOCs and the unanswered questions of
    every explored path. `log`, a list, gets one entry per run made: its
    flips, IOCs, events, steps, status, and whether it is the reported one."""
    runs: List[dict] = []
    tried = set()
    seen: Dict[str, Dict[str, int]] = {k: {} for k in _UNION_KEYS}  # IOC -> first run that found it
    origins: Dict[str, Dict[str, dict]] = {k: {} for k in _UNION_KEYS}  # IOC -> its provenance in that run, if any
    questions: Dict[tuple, dict] = {}  # unanswered questions of every run
    covered = {}  # the `if` branches that ran in any run so far, by id (kept: see Emulator.covered)
    reported: list = []  # [rank, report, entry] of the run the report is built from

    def attempt(flips: frozenset):
        tried.add(flips)
        emu = run(flips)
        covered.update(emu.covered)
        report = emu.report()
        number = len(runs) + 1
        provenance = report.get("ioc_provenance") or {}
        for key in _UNION_KEYS:
            for value in report["iocs"].get(key, []):
                if value not in seen[key]:
                    seen[key][value] = number
                    origins[key][value] = provenance.get(key, {}).get(value)
        for q in report["unanswered"]:
            questions.setdefault((q["kind"], q["key"]), q)
        runs.append({"run": number, "flips": flips, "score": score(report), "status": report["status"]})
        # the run to report: the most IOCs and events, with the fewest flips. (Steps
        # alone lead the search past a check, but are no reason to report a flip.)
        rank = runs[-1]["score"][:2] + (-len(flips),)
        if not reported or rank > reported[0]:
            reported[:] = [rank, report, runs[-1]]
        return emu, report, runs[-1]

    best_emu, best_report, best = attempt(frozenset())
    failed = set()  # decisions whose flip didn't help: not tried again from a later best run
    while len(runs) < max_runs:
        improving = []  # (emu, report, entry, decision key)
        stale = set()  # conditions whose flip didn't help: skip their later occurrences (loops)
        for decision in best_emu.decisions:
            if len(runs) >= max_runs:
                break
            key = decision["key"]
            flips = best["flips"] ^ {key}
            if flips in tried or key in failed or key[0] in stale or not worth_flipping(decision, covered):
                continue
            emu, report, entry = attempt(flips)
            if entry["score"] > best["score"]:
                improving.append((emu, report, entry, key))
            else:
                failed.add(key)
                stale.add(key[0])
        if not improving:
            break
        top = max(improving, key=lambda x: x[2]["score"])
        together = best["flips"] ^ {key for _, _, _, key in improving}
        if len(improving) > 1 and together not in tried and len(runs) < max_runs:
            # flips that each went deeper usually add up (two independent checks)
            emu, report, entry = attempt(together)
            if entry["score"] > top[2]["score"]:
                top = (emu, report, entry, None)
        best_emu, best_report, best = top[:3]
    _, best_report, best = reported

    iocs = best_report["iocs"]
    provenance = best_report.setdefault("ioc_provenance", {})
    for key, found in seen.items():
        for value, number in found.items():
            if value not in iocs.setdefault(key, []):  # reached on another path: after the run's own
                iocs[key].append(value)
                if origins[key][value] is not None:
                    provenance.setdefault(key, {})[value] = origins[key][value]
            if number > 1:  # not in the plain run: a flip led to it
                info = provenance.setdefault(key, {}).setdefault(value, {"generic": value, "from": []})
                if "forced" not in info["from"]:
                    info["from"] = [t for t in info["from"] if t != "script"] + ["forced"]
    own = {(q["kind"], q["key"]) for q in best_report["unanswered"]}
    best_report["unanswered"] = best_report["unanswered"] + [q for k, q in questions.items() if k not in own]
    if log is not None:
        log.extend({"run": r["run"], "flips": sorted(r["flips"]), "iocs": r["score"][0], "events": r["score"][1],
                    "steps": r["score"][2], "status": r["status"], "reported": r is best} for r in runs)
    return best_report
