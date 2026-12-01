# Brute force: exploring both sides of `if`s

A plain `osatool emulate` run follows one path: the one the script takes on
the fake Mac. A script that checks where it runs (a user name, a locale, a
file that must exist, a reply from its server) may stop long before the
part you want to see.

`--brute-force` runs the script many times, inverting `if` decisions, and
reports the run that showed the most. Nothing is executed: every run is an
emulation.

```shell
osatool emulate sample.zip --brute-force
osatool emulate sample.zip --brute-force --assume-files -k   # the most out of a file collector
osatool emulate sample.zip --brute-force --max-runs 100
```

- [An example](#an-example)
- [How a run is steered](#how-a-run-is-steered)
- [The search](#the-search)
- [Which flips are tried](#which-flips-are-tried)
- [Which run is deeper](#which-run-is-deeper)
- [What the report holds](#what-the-report-holds)
- [Cost](#cost)
- [Limits](#limits)
- [Library use](#library-use)

## An example

```applescript
set u to system attribute "USER"
if u is not "builder" then return "not a build machine"
if (do shell script "uptime") contains "days" then
	open location "https://docs.example.invalid/long-running"
else
	open location "https://docs.example.invalid/just-started"
end if
do shell script "mkdir -p /tmp/example_build"
```

A plain run ends at the second line: the fake Mac's user is `user`. With
`--brute-force -vv` (the trace and the IOCs of it):

```
== Trace ==
   1  system_attribute system attribute 'USER' -> 'user'  [run]
   2  forced_branch    forced else branch of if u is not "builder" then (#1)  [run]
   3  shell            do shell script 'uptime'  -> «unanswered»  [run]
   4  assumption       assumed true for unknown condition ««do shell script 'uptime'» contains "days"»  [run]
   5  network          open location https://docs.example.invalid/long-running  [run]
   6  shell            do shell script 'mkdir -p /tmp/example_build'  -> ''  [builtin]  [run]
   7  mkdir            mkdir /tmp/example_build  [run]

== IOCs ==
shell_commands:
  uptime                       forced
  mkdir -p /tmp/example_build  forced
urls:
  hxxps://docs[.]example[.]invalid/long-running  forced
  hxxps://docs[.]example[.]invalid/just-started  forced
domains:
  docs[.]example[.]invalid  forced
```

Below `-vv` the IOCs have no origins, and without `-v` there is no trace.

Three runs were made:

- Run 1 is the plain run.
- Run 2 inverted the user check and reached the rest of the script.
- Run 3 also inverted the `uptime` check. It showed as much as run 2, so
  run 2 (fewer flips) is the one whose trace is shown. The URL only run 3
  reached is in the IOCs all the same.
- The IOCs are tagged `forced`: the script only gets there if the check
  goes the other way than it does on the fake Mac.

## How a run is steered

- **A decision** is one evaluation of an `if`: its condition's text and
  how many times that text was evaluated so far (`#1`, `#2`, …). The count
  keeps the key the same from run to run, so it also names an iteration of
  a loop, or an `if` in a nested `run script` stage.
- **A flip** is a decision the run must take the other way. A run is given
  a set of flips; when it reaches one of them it takes the other branch and
  logs a `forced_branch` event.
- **Every `if` can be flipped**, whether its condition is known (the user
  name above) or unknown (the `uptime` output). That's what gets past
  environment checks, whose conditions are known and false on the fake
  Mac.
- **Each run starts over**: the script from its first line, a fresh
  virtual disk and clock, and a copy of your answers file (rules that count
  their calls start from zero). Runs don't share state. (They do share
  the parsed form of nested `run script` stages, so a stage is parsed once
  and a branch of it that one run ran counts as run for the next.)
- The first 500 decisions of a run are recorded; later ones can't be
  flipped.

## The search

The search is greedy: it improves one run step by step.

1. Run the script normally. This is the *best* run so far.
2. For each decision the best run made, in order, run again with that one
   decision inverted (on top of the best run's flips). Flips that can't
   reach anything new are not tried: see [below](#which-flips-are-tried).
3. If several of those runs went [deeper](#which-run-is-deeper) than the
   best, run once more with all of their flips together: two independent
   checks usually add up.
4. The deepest of these becomes the best run. Repeat from step 2 with the
   decisions it made.
5. Stop when no flip went deeper, or after `--max-runs` runs (default 40).

Two rules keep it from spending runs twice:

- A decision whose flip didn't help is not tried again from a later best
  run.
- In one pass over the decisions, when flipping a condition didn't help,
  its later occurrences (the same `if` in the next iterations of a loop)
  are skipped.

## Which flips are tried

Since every `if` can be forced, getting past an `if` never depends on the
values a flip changes. A flip matters for what it runs instead, and what it
stops. Loops are the exception: they aren't flipped, so a variable is the
only way into one. So a decision is flipped only when one of these holds:

| The run took | Flipping it would | Tried |
| --- | --- | --- |
| a branch that left early (`return`, `error`, `exit repeat`) | show what comes after | yes |
| either side, when a branch sets a variable that a loop's condition, count or list reads, and the loop's body then didn't run (`if … then set keepGoing to false`, then `repeat while keepGoing`) | get into the loop | yes |
| one side of an `if … else`, or skipped an `if` | run a branch no run has run yet | yes |
| one side of an `if … else`, or skipped an `if` | run a branch some run already ran | no |
| the body of an `if` without `else`, to its end | run nothing | no |

On a file collector with hundreds of existence checks, this is most of the
saving: `if exists then copy` either ran its body (a flip would only skip
it) or didn't (the flip is tried once, and the same body isn't tried again
for the next file).

## Which run is deeper

Runs are compared by, in order:

1. **distinct IOCs:** URLs, domains, IPs, files written and executed, shell
   commands and dropped files;
2. **distinct events:** each action counted once however often it repeats
   (so a polling loop's extra iterations don't count), leaving out the
   emulator's own notes (`assumption`, `forced_branch`, skipped errors);
3. **steps:** statements executed.

Steps only break ties during the search: getting past one check to stop at
the next shows nothing new, but it's the way to the second check.

**The run that's reported** is the one with the most IOCs and events, and
among equals the one with the fewest flips. A flip that only added steps is
never reported: when nothing more showed up, the report is the plain run.

## What the report holds

The report has the same sections as a plain run's. There is no section
about the runs themselves:

| Part | From |
| --- | --- |
| trace, decoded strings, dropped files | the reported run. Its `forced_branch` events are each place it was made to take the other branch |
| IOCs (`iocs`) | every explored path: the reported run's own first, then what other runs reached |
| IOC origin `forced` (`-vv`, `ioc_provenance`) | the IOC wasn't in the plain run: the script reaches it only if a check goes differently |
| *Unanswered* (`-vv`, `unanswered`) | the questions of every explored path, which `--update-answers` adds to the answers file |

Reading it:

- An IOC tagged `script` (or `profile`, `answers`) was reached without
  forcing anything. An IOC tagged `forced` is possible, not observed: the
  script contains it, on a path the fake Mac doesn't take.
- An IOC that isn't in the trace was reached by another run than the
  reported one.
- The `forced_branch` events are the conditions that mattered. To make
  that path the plain run, answer them: add `[[conditions]]` entries, or
  the command output or file the condition tests, to your
  [answers file](answers-file.md). The IOCs then lose their `forced` tag.

## Cost

- Each run costs as much as a plain run of the script, from its first
  statement. Brute force costs that, times the number of runs.
- The search stops by itself when nothing improves, usually well before the
  budget. A script with many independent checks uses more runs;
  `--max-runs` raises the budget.
- `--assume-files` makes each run longer (the script finds its files and
  goes through them) and leaves fewer flips worth trying.

## Limits

- **Only `if` statements are flipped.** `repeat while` conditions and
  errors caught by `try` are not branch points. A loop whose body didn't
  run is entered through the `if`s before it that set the variables it
  reads, when they're in the `if`'s own branches (not in a handler the
  branch calls) and are the same variable (a global or property, or the
  same handler call's local: not another handler's variable of that
  name). A check written as
  `try … on error` is passed with `-k` or an answer, not with a flip.
- **The search is greedy.** It finds what single flips, and flips that
  each help on their own, lead to. A path that needs two flips where
  neither alone shows anything new is found only when the first one runs
  more steps (it usually does: it gets past a check).
- **A forced branch runs with the values it has.** Past a flipped check the
  script may use a value that would be different on a machine where the
  check passes (the server's reply it tested is still unknown). Those show
  as unknown values and unanswered questions.
- **The decision key is the condition's text.** Two `if`s with the same
  text in different places share their count. They are still flipped
  separately, but a flip that changes how often the first one runs moves
  the numbering of the second.
- `-i` is ignored: there are many runs, and no one to ask in each.

## Library use

```python
from applescript_tools.emulator import emulate_file

runs = []
report = emulate_file("sample.zip", brute_force=True, max_runs=60, assume_files=True, runs=runs)
report["iocs"]["urls"]     # every URL on any explored path
runs                       # one entry per run made: run, flips, iocs, events, steps, status, reported
```

`runs` is optional: the list is filled with what the search did, which the
report itself doesn't say.

`brute_force="unknown"` flips only the conditions the emulator couldn't
evaluate, and leaves known checks as they are.

The search is `applescript_tools/emulator/analysis/explore.py`: `explore()`
takes a function that runs the script once with a set of flips, so it can
drive any way of running one. `worth_flipping()` and `score()` are the two
rules above.
