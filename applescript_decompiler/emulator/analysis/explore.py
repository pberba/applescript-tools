"""--brute-force: explore both sides of `if`s across several emulation runs.

Anti-analysis checks (VM detection, geo blocks, sandbox tests) usually
end a script early on one side of an `if`. Each run here is a normal
emulation with a set of `if` decisions inverted ("flips"). Search is
greedy:

1. Run normally.
2. Try flipping each decision the best run made, one at a time.
3. Keep the deepest of those runs if it beats the best, and repeat from it.

It stops when no single flip improves the run or `max_runs` is spent.
Every run is pure emulation: fresh answers and virtual disk, nothing
executed.

"Deeper" compares, in order: distinct IOCs, distinct events, steps.
The report is the deepest run's, plus the flips that led to it, a summary
of every run, and the IOCs seen on any explored path.
"""

from __future__ import annotations

from typing import Callable, Dict, List

_IOC_KEYS = ("urls", "domains", "ips", "files_written", "files_executed", "shell_commands")
_UNION_KEYS = ("urls", "domains", "ips", "files_written", "files_executed")
_NOISE = {"assumption", "forced_branch", "error_raised", "note", "use", "error_skipped", "stop"}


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


def explore(run: Callable[[frozenset], object], max_runs: int = 40) -> dict:
    """`run(flips)` emulates once and returns the Emulator. Returns the
    deepest run's report with a `brute_force` section."""
    runs: List[dict] = []
    tried = set()
    seen: Dict[str, Dict[str, int]] = {k: {} for k in _UNION_KEYS}  # IOC -> first run that found it
    questions: Dict[tuple, dict] = {}  # unanswered questions of every run

    def attempt(flips: frozenset):
        tried.add(flips)
        emu = run(flips)
        report = emu.report()
        number = len(runs) + 1
        for key in _UNION_KEYS:
            for value in report["iocs"].get(key, []):
                seen[key].setdefault(value, number)
        for q in report["unanswered"]:
            questions.setdefault((q["kind"], q["key"]), q)
        runs.append({"run": number, "flips": flips, "score": score(report), "status": report["status"]})
        return emu, report, runs[-1]

    best_emu, best_report, best = attempt(frozenset())
    normal_iocs = {k: set(best_report["iocs"].get(k, [])) for k in _UNION_KEYS + ("files_read", "paths_probed")}
    while len(runs) < max_runs:
        # try every single flip from the best run; keep the deepest
        round_best = None
        stale = set()  # conditions whose flip didn't help: skip their later occurrences (loops)
        for decision in best_emu.decisions:
            if len(runs) >= max_runs:
                break
            condition = decision["key"][0]
            flips = best["flips"] ^ {decision["key"]}
            if flips in tried or condition in stale:
                continue
            emu, report, entry = attempt(flips)
            if entry["score"] > (round_best[2]["score"] if round_best else best["score"]):
                round_best = (emu, report, entry)
            elif entry["score"] <= best["score"]:
                stale.add(condition)
        if round_best is None:
            break
        best_emu, best_report, best = round_best

    for key, values in (best_report.get("ioc_provenance") or {}).items():
        for value, info in values.items():
            if value not in normal_iocs.get(key, ()) and "forced" not in info["from"]:
                info["from"] = [t for t in info["from"] if t != "script"] + ["forced"]
    best_report["brute_force"] = {
        "runs": len(runs),
        "max_runs": max_runs,
        "best_run": best["run"],
        "flips": [{"condition": c, "occurrence": n} for c, n in sorted(best["flips"])],
        "summary": [
            {"run": r["run"], "flips": len(r["flips"]), "iocs": r["score"][0], "events": r["score"][1],
             "steps": r["score"][2], "status": r["status"]}
            for r in runs
        ],
        # IOCs that other explored paths reached but the best run did not
        "other_paths": {
            key: [{"value": v, "run": n} for v, n in found.items() if v not in best_report["iocs"].get(key, [])]
            for key, found in seen.items()
        },
        "all_paths": {key: list(found) for key, found in seen.items()},
        "unanswered_all_paths": list(questions.values()),
    }
    return best_report
