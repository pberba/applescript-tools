"""The emulator against real AppleScript, on pure-computation scripts.

This runs AppleScript (osascript), which the rest of the suite never does,
so it is opt-in:

    RUN_OSASCRIPT=1 uv run --with pytest pytest tests/test_emulator_differential.py

Every case is checked by `differential.check_pure` before it is compiled:
no shell, applications, files, dialogs or nested scripts. Each returns a
value; osascript's result and the emulator's must be equal. A case can
also end in an error, and then the error numbers must match.
"""

import os
import sys

import pytest

from tests.differential import compile_runonly, run_emulated, run_real, same

pytestmark = [
    pytest.mark.skipif(sys.platform != "darwin", reason="needs osascript"),
    pytest.mark.skipif(os.environ.get("RUN_OSASCRIPT") != "1", reason="runs AppleScript; set RUN_OSASCRIPT=1"),
]

CASES = {
    # ---- text -------------------------------------------------------------
    "text_classes_are_one": '''
set v to "abc"
return {class of v is string, class of v is not string, string is text, Unicode text is text, ¬
	class of v is in {string}, class of 1 is string, class of 1 is integer, class of 1 is number}''',
    "tid_split_join": '''
set AppleScript's text item delimiters to ","
set a to text items of "a,b,,c"
set AppleScript's text item delimiters to {"-", "+"}
set b to text items of "1-2+3"
set c to {"x", "y", "z"} as text
set AppleScript's text item delimiters to ""
set d to text items of "abc"
set e to {"x", "y"} as text
return {a, b, c, d, e}''',
    "tid_case": '''
set AppleScript's text item delimiters to "x"
set a to text items of "aXbxc"
considering case
    set b to text items of "aXbxc"
end considering
set AppleScript's text item delimiters to ""
return {a, b}''',
    "tid_empty_text": '''
set AppleScript's text item delimiters to ","
set a to text items of ""
set n to count of (text items of "a,")
set AppleScript's text item delimiters to ""
return {a, n}''',
    "words": '''
return {words of "Hello, world! It's 3.14 and e-mail me@x.org", words of "", count of words of "  a  b  "}''',
    "paragraphs": '''
return {paragraphs of ("a" & linefeed & "b" & return & "c" & return & linefeed & "d"), paragraphs of ("x" & linefeed), paragraphs of ""}''',
    "characters_ranges": '''
set s to "abcdef"
return {characters 2 thru 4 of s, text 2 thru 4 of s, text -3 thru -1 of s, text 4 thru 2 of s, character -1 of s, first character of s, last character of s, characters of ""}''',
    "text_props": '''
return {length of "héllo", count of "abc", quoted form of "it's", id of "A", id of "AB", reverse of {1, 2, 3}, rest of {1, 2, 3}}''',
    "character_ids": '''
return {character id 65, character id {72, 105}, string id 97, ASCII character 65, ASCII character 200, ASCII number "A", ASCII number "é"}''',
    "offset_and_case": '''
return {offset of "c" in "abc", offset of "B" in "abc", offset of "z" in "abc", "abc" contains "B", "ABC" = "abc", "abc" starts with "AB", "abc" ends with "BC"}''',
    "considering_case": '''
considering case
    set a to "ABC" = "abc"
    set b to "abc" contains "B"
    set c to offset of "B" in "abc"
end considering
return {a, b, c}''',
    "text_compare": '''
return {"abc" < "abd", "a" < "B", "10" < "9", "abc" = "abc ", "a" > "A"}''',
    "unicode_length": '''
return {length of "日本語", characters of "añb"}''',
    # ---- numbers -----------------------------------------------------------
    "arith": '''
return {7 mod 3, -7 mod 3, 7 mod -3, 7 div 2, -7 div 2, 7.5 div 2, 10 / 2, 1 / 4, 2 ^ 3, 2 ^ 0.5, 7.5 mod 2}''',
    "int_overflow": '''
return {536870911 + 1, 268435456 * 2, 536870911 * 1, -536870911 - 1, 1000000 * 1000000}''',
    "coerce_numbers": '''
return {"3" as integer, "3.0" as integer, 2.5 as integer, 3.5 as integer, -2.5 as integer, "1e3" as number, "12" as number, " 7 " as integer, 3 as real, "5" + 1, 1 + "2.5"}''',
    "real_to_text": '''
return {0.1 as text, 2.0 as text, 1.0E+20 as text, 1.0E+15 as text, 123456789012 as text, -0.5 as text, 1 / 3 as text, 1.0E-5 as text, 100000.0 as text}''',
    "round": '''
return {round 2.5, round 3.5, round -2.5, round 2.5 rounding as taught in school, round 2.4 rounding up, round 2.6 rounding down, round -2.6 rounding toward zero, round 1.5 rounding to nearest}''',
    "number_compare": '''
return {1 = 1.0, 2 < 3.5, "2" = 2, 2 = "2", 10 < "9", 3 > 2.99}''',
    # ---- lists and records -----------------------------------------------
    "concat": '''
return {1 & 2, {1} & 2, 1 & {2}, "a" & 1, 1 & "a", true & "x", {1, 2} & {3}, "x" & {1, 2}}''',
    "concat_records": '''
return {{a:1} & {b:2}, {a:1} & {a:2, c:3}}''',
    "list_sharing": '''
set a to {1}
set b to a
set end of b to 2
copy a to c
set end of c to 3
set beginning of a to 0
return {a, b, c}''',
    "list_ops": '''
set L to {10, 20, 30, 40, 50}
set item 2 of L to 99
return {items 2 thru -2 of L, item -1 of L, middle item of L, count of L, L contains {99, 30}, L contains 30, {1, 2} = {1, 2}, L starts with 10, {} = {}}''',
    "list_class_filters": '''
set L to {1, "a", 2.5, {3}, {k:1}, true, "b"}
return {integers of L, strings of L, reals of L, lists of L, booleans of L, count of L}''',
    "records": '''
set r to {name:"x", age:4, |weird key|:5}
set age of r to (age of r) + 1
return {r, name of r, count of r, r as list, r contains {age:5}}''',
    "list_as_text": '''
set AppleScript's text item delimiters to ", "
set t to {1, 2.5, "a", true} as text
set AppleScript's text item delimiters to ""
return t''',
    "class_of": '''
return {class of "a", class of 1, class of 1.5, class of {}, class of {a:1}, class of true, class of missing value, class of (2 ^ 2)}''',
    "destructure": '''
set {a, b, c} to {1, 2, 3}
set {x, y} to {y_init(), 5}
return {a, b, c, x, y}
on y_init()
    return "init"
end y_init''',
    # ---- control flow -------------------------------------------------------
    "repeats": '''
set out to {}
repeat with i from 10 to 1 by -3
    set end of out to i
end repeat
repeat with i from 1 to 5 by 2
    set end of out to i
end repeat
repeat with c in "ab"
    set end of out to (c as text)
end repeat
set n to 0
repeat until n ≥ 3
    set n to n + 1
end repeat
repeat 0 times
    set n to 100
end repeat
repeat with i from 3 to 1
    set n to -1
end repeat
return {out, n}''',
    "repeat_in_list_reference": '''
set L to {1, 2, 3}
set total to 0
repeat with x in L
    set total to total + x
    set contents of x to x * 10
end repeat
return {total, L}''',
    "short_circuit": '''
set a to false and (1 / 0 = 1)
set b to true or (1 / 0 = 1)
return {a, b, (not true) or (3 > 2), not (1 = 2)}''',
    "handlers": '''
on fact(n)
    if n ≤ 1 then return 1
    return n * (fact(n - 1))
end fact
on noReturn()
    set x to 5
end noReturn
on implicit(a)
    a * 2
end implicit
on greet given name:n, greeting:g
    return g & ", " & n
end greet
set g to greet given name:"bob", greeting:"hi"
return {fact(10), noReturn(), implicit(4), g, my fact(3)}''',
    "result_variable": '''
3 + 4
set a to result
"x" & "y"
return {a, result}''',
    "script_objects": '''
script Base
    property label : "base"
    on describe()
        return "<" & label & ">"
    end describe
    on bump()
        return "base bump"
    end bump
end script
on makeCounter(startAt)
    script Counter
        property parent : Base
        property label : "counter"
        property current : startAt
        on bump()
            set current to current + 1
            return current
        end bump
        on describe()
            return "[" & continue describe() & "]"
        end describe
    end script
    return Counter
end makeCounter
set c1 to makeCounter(10)
set c2 to makeCounter(100)
c1's bump()
c1's bump()
return {c1's bump(), c2's bump(), c1's describe(), Base's describe(), label of c1}''',
    "closures_shared": '''
on makePair(seed)
    script A
        on getSeed()
            return seed
        end getSeed
    end script
    return A
end makePair
set p to makePair(7)
return p's getSeed()''',
    "globals_properties": '''
property counter : 0
global g
on bump()
    set counter to counter + 1
    set g to "set in handler"
end bump
bump()
bump()
return {counter, g}''',
    # ---- errors ---------------------------------------------------------------
    "try_error_vars": '''
try
    error "boom" number 42
on error m number n
    set a to {m, n}
end try
try
    set x to item 5 of {1}
on error number n
    set b to n
end try
try
    set y to "abc" as integer
on error number n
    set c to n
end try
try
    set z to 1 / 0
on error number n
    set d to n
end try
try
    set w to undefinedVariable
on error number n
    set e to n
end try
try
    error
on error m number n
    set f to n
end try
return {a, b, c, d, e, f}''',
    "real_whole_number_indexes": '''
set n to 52 / 2
set s to "abcdefghijklmnopqrstuvwxyz"
return {n, character (n - 5) of s, item 2.0 of {"x", "y"}, text 2.0 thru 3.0 of "abcd", characters 1.0 thru 2.0 of s, word 1.0 of "hi there"}''',
    "real_fraction_index": '''
return {character 2.5 of "abcd", character 2.7 of "abcd", character 1.5 of "abcd", item 3.5 of {1, 2, 3, 4}, character -1.5 of "abcd"}''',
    "script_object_globals": '''
script mainScript
    global early, late
    set early to "e"
    on h()
        return early & late
    end h
    set late to "l"
    return h()
end script
return run mainScript''',
    "script_object_global_declared_after_handler": '''
script mainScript
    on h()
        return late
    end h
    global late
    set late to "l"
    return h()
end script
return run mainScript''',
    "items_of_text": '''
set s to "abc"
return {items of s, every item of s, item 2 of s, count of items of s, items 2 thru 3 of s, items of ""}''',
    "uncaught_error": '''
set a to 1
error "stop" number 777''',
    "error_in_handler_caught_by_caller": '''
on risky()
    error "inner" number 5
end risky
try
    risky()
on error m number n
    return {m, n}
end try''',
    "considering_nested_errors": '''
set out to {}
repeat with i from 1 to 3
    try
        if i = 2 then error "skip" number 2
        set end of out to i
    on error number n
        set end of out to -n
    end try
end repeat
return out''',
}


# scripts run with arguments, as `osascript script.scpt arg…` passes them
ARG_CASES = {
    "run_argv": ('''
on run argv
    return {count of argv, argv}
end run''', ["a", "b"]),
    "run_argv_none": ('''
on run argv
    return argv
end run''', []),
    "run_one_parameter_in_braces": ('''
on run {x}
    return x
end run''', ["first", "second"]),
    "run_two_parameters": ('''
on run {x, y}
    return x & "-" & y
end run''', ["one", "two"]),
}


@pytest.mark.parametrize("name", sorted(ARG_CASES))
def test_run_handler_arguments_match_osascript(name, tmp_path):
    source, argv = ARG_CASES[name]
    scpt = compile_runonly(source, tmp_path / f"{name}.scpt")
    emulated = run_emulated(scpt, argv)
    real = run_real(scpt, argv)
    assert real[0] == emulated[0] and same(real[1], emulated[1]), f"\nosascript: {real}\nemulator:  {emulated}"


@pytest.mark.parametrize("name", sorted(CASES))
def test_matches_osascript(name, tmp_path):
    scpt = compile_runonly(CASES[name], tmp_path / f"{name}.scpt")
    emulated = run_emulated(scpt)  # first: osascript saves changed properties into the file
    real = run_real(scpt)
    assert real[0] == emulated[0] and same(real[1], emulated[1]), f"\nosascript: {real}\nemulator:  {emulated}"
