"""Parse AppleScript source into the decompiler's AST, offline.

The goal is the same AST that `decompile_script(osacompile(src))` gives,
so IOC extraction and hashing work on plain-text and compiled scripts alike.
"""

from applescript_tools.ast import (
    BinaryOp, BinaryOpKind as B, BooleanLiteral, CommandCall, Copied, EventName, ExitRepeat,
    ExprStatement, Handler, HandlerCall, IfStatement, Keyword, ListLiteral,
    LValue, MissingValueLiteral, NumberLiteral, PropertyDecl, RawDataLiteral,
    RecordField, RecordLiteral, RepeatKind, RepeatStatement, ReturnStatement,
    Script, ScriptBlock, SetStatement, StringLiteral, TellBlock, TryStatement, UseStatement,
    ConsideringBlock, TimeoutBlock, CONSIDERATIONS, Comment,
    UnaryOp, UnaryOpKind as U, VariableDeclaration, VariableRef, AppRef,
)

import re

from applescript_tools.compiler.lexer import tokenize
from applescript_tools.compiler import terms

IT = lambda: VariableRef(name="__it__")  # noqa: E731

ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
            "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "last": -1,
            "front": 1, "back": -1}

# English comparison operators, longest first: words -> op
CMP_WORDS = [
    (("is", "greater", "than", "or", "equal", "to"), B.GE),
    (("is", "less", "than", "or", "equal", "to"), B.LE),
    (("is", "not", "greater", "than"), B.LE),
    (("is", "not", "less", "than"), B.GE),
    (("is", "greater", "than"), B.GT),
    (("is", "less", "than"), B.LT),
    (("greater", "than", "or", "equal", "to"), B.GE),
    (("less", "than", "or", "equal", "to"), B.LE),
    (("greater", "than"), B.GT),
    (("less", "than"), B.LT),
    (("comes", "after"), B.GT),
    (("comes", "before"), B.LT),
    (("does", "not", "start", "with"), "NOT_STARTS"),
    (("doesn", "t", "start", "with"), "NOT_STARTS"),
    (("does", "not", "begin", "with"), "NOT_STARTS"),
    (("doesn", "t", "begin", "with"), "NOT_STARTS"),
    (("does", "not", "end", "with"), "NOT_ENDS"),
    (("doesn", "t", "end", "with"), "NOT_ENDS"),
    (("does", "not", "contain"), "NOT_CONTAINS"),
    (("doesn", "t", "contain"), "NOT_CONTAINS"),
    (("is", "not", "in"), "NOT_IN"),
    (("is", "not", "contained", "by"), "NOT_IN"),
    (("is", "contained", "by"), "IN"),
    (("is", "in"), "IN"),
    (("starts", "with"), B.STARTS_WITH),
    (("start", "with"), B.STARTS_WITH),
    (("begins", "with"), B.STARTS_WITH),
    (("begin", "with"), B.STARTS_WITH),
    (("ends", "with"), B.ENDS_WITH),
    (("end", "with"), B.ENDS_WITH),
    (("contains",), B.CONTAINS),
    (("contain",), B.CONTAINS),
]
EQ_WORDS = [
    (("is", "not", "equal", "to"), B.NE),
    (("is", "not", "equal"), B.NE),
    (("isn", "t", "equal", "to"), B.NE),
    (("isn", "t", "equal"), B.NE),
    (("is", "equal", "to"), B.EQ),
    (("is", "equal"), B.EQ),
    (("does", "not", "equal"), B.NE),
    (("doesn", "t", "equal"), B.NE),
    (("is", "not"), B.NE),
    (("isn", "t"), B.NE),
    (("equals",), B.EQ),
    (("equal",), B.EQ),
    (("is",), B.EQ),
]


# handler label words (`on rangeSum from a thru b`), longest first
from applescript_tools.compiler.terms import PREPOSITIONS as _PREP  # noqa: E402
PREPOSITION_WORDS = sorted(((tuple(n.split()), c) for c, n in _PREP.items()), key=lambda x: -len(x[0]))

# core properties the compiler stores as plain constants, not `… of it`
BARE_CONSTANTS = {"rslt", "pi  ", "tab ", "ret ", "spac", "lnfd", "quot", "msng", "ascr"}


class ParseError(Exception):
    pass


class Parser:
    def __init__(self, src, lenient=False):
        self.t = tokenize(src, lenient=lenient)
        self.p = 0
        # lenient: keep a statement that doesn't parse as an `unparsed` comment
        # and go on (for triage); strict mode raises (for the oracle tests)
        self.lenient = lenient
        self.lines = src.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.unparsed = []  # (line number, source text, error)
        self.tell = []  # stack of app names (None for a non-app target)
        self.stops = [set()]  # words that end the current expression
        self.in_record = False
        self.hoisted = []  # `global` inside handlers: declared at script level
        self.user_handlers = {self.t[i + 1].val.lower() for i in range(len(self.t) - 1)
                              if self.t[i].is_word("on", "to") and self.t[i + 1].kind in ("word", "bar")
                              and (i == 0 or self.t[i - 1].kind == "nl")}
        self.script_parent = None
        self.in_handler_script = False
        self.sdefs = terms.sdef_key()  # the dictionaries on disk, looked at once per parse

    # ---- token helpers ---------------------------------------------------
    @property
    def cur(self):
        return self.t[self.p]

    def peek(self, k=1):
        return self.t[min(self.p + k, len(self.t) - 1)]

    def next(self):
        tok = self.t[self.p]
        self.p += 1
        return tok

    def words_at(self, p=None, n=8):
        p = self.p if p is None else p
        out = []
        while len(out) < n and self.t[p].kind == "word":
            out.append(self.t[p].val.lower())
            p += 1
        return out

    def at_words(self, words):
        return tuple(self.words_at(n=len(words))) == tuple(words)

    def eat_words(self, words):
        if self.at_words(words):
            self.p += len(words)
            return True
        return False

    def expect_word(self, *ws):
        if self.lenient and self.cur.kind == "eof" and "end" in ws:
            return self.cur  # a missing `end` at the end of the file
        if not (self.cur.kind == "word" and self.cur.val.lower() in ws):
            raise ParseError(f"line {self.cur.line}: expected {ws}, got {self.cur}")
        return self.next()

    def expect_sym(self, s):
        if not self.cur.is_sym(s):
            raise ParseError(f"line {self.cur.line}: expected {s!r}, got {self.cur}")
        return self.next()

    def skip_nl(self):
        while self.cur.kind == "nl":
            self.p += 1

    def end_stmt(self):
        if self.cur.kind not in ("nl", "eof"):
            raise ParseError(f"line {self.cur.line}: unexpected {self.cur}")

    @property
    def target(self):
        for x in reversed(self.tell):
            if x is not None and x != "__whose__":
                return x
        return None

    def at_stop(self):
        c = self.cur
        if c.kind in ("nl", "eof"):
            return True
        if c.kind in ("word", "bar") and self.peek().is_sym(":") and not self.in_record:
            return True  # next interleaved ObjC parameter `name:value`
        if c.kind == "word":
            ws = self.words_at()
            for s in self.stops[-1]:
                if tuple(ws[:len(s)]) == s:
                    return True
        return False

    def with_stops(self, stops, fn, *a):
        self.stops.append(set(stops))
        try:
            return fn(*a)
        finally:
            self.stops.pop()

    # ---- script ----------------------------------------------------------
    def parse_script(self, end=None):
        saved_hoisted, self.hoisted = self.hoisted, []
        script = Script()
        run_body = []
        explicit_run = False
        while True:
            self.skip_nl()
            if self.cur.kind == "eof":
                break
            if end and self.cur.is_word("end"):
                break
            w = self.cur.val.lower() if self.cur.kind == "word" else None
            if w in ("on", "to") and self.peek().kind in ("word", "bar") and not self.peek().is_word("error"):
                h = self.parse_handler()
                explicit_run |= h.name == "run"
                script.handlers.append(h)
            elif w in ("property", "prop"):
                self.next()
                name = self.ident()
                self.expect_sym(":")
                if name.lower() == "parent" and end and not self.in_handler_script:
                    self.script_parent = self.expr()
                else:
                    (script.properties if end else script.handlers).append(
                        PropertyDecl(name=name, initial_value=self.expr()))
            elif w == "script":
                self.next()
                name = self.ident()
                self.end_stmt()
                saved, self.script_parent = self.script_parent, None
                body = self.parse_script(end=True)
                parent, self.script_parent = self.script_parent, saved
                self.expect_word("end")
                self.eat_words(["script"])
                script.handlers.append(ScriptBlock(name=name, script=body, parent=parent.name if isinstance(parent, VariableRef) else parent))
            elif w == "global":
                self.next()
                script.properties.append(VariableDeclaration(names=self.ident_list(), is_global=True))
            elif w == "use":
                self.next()
                if self.cur.kind in ("word", "bar") and self.peek().is_sym(":"):
                    name = self.ident()
                    self.next()
                    start = self.p
                    script.handlers.append(PropertyDecl(name=name, initial_value=self.expr()))
                    self.p = start
                parts = []
                while self.cur.kind not in ("nl", "eof"):
                    t = self.next()
                    parts.append(f'"{t.val}"' if t.kind == "str" else str(t.val))
                script.body.append(UseStatement(text=" ".join(parts)))
            else:
                st = self.recovering_statement()
                run_body.extend(st) if isinstance(st, list) else run_body.append(st)
        if run_body and not explicit_run:
            if end:
                script.body.extend(run_body)  # a script object's own statements
            else:
                script.handlers.append(Handler(name="run", body=run_body))
        script.properties.extend(self.hoisted)
        self.hoisted = saved_hoisted
        return script

    def ident(self):
        tok = self.next()
        if tok.kind not in ("word", "bar"):
            raise ParseError(f"line {tok.line}: expected identifier, got {tok}")
        return tok.val

    def ident_list(self):
        names = [self.ident()]
        while self.cur.is_sym(","):
            self.next()
            names.append(self.ident())
        return names

    def parse_handler(self):
        self.next()  # on / to
        event = None
        if self.cur.kind == "word" and not self.peek().is_sym("("):
            # a multi-word event handler: `on open location theURL`,
            # `on adding folder items to f after receiving items`
            ts = [t for t in terms.lookup(self.words_at(), 0, None, self.sdefs) if t.kind == "cmd" and len(t.words) > 1]
            event = ts[0] if ts else None
        if event is not None:
            self.p += len(event.words)
            params, labeled = [], []
            if self.cur.kind in ("word", "bar") and self.match_param_at(list(event.params), self.p) is None:
                params = [self.ident()]
            while self.cur.kind == "word":
                n = self.match_param(list(event.params))
                if n is None:
                    break
                labeled.append((Keyword(event.params[n]), self.ident()))
            self.end_stmt()
            body = self.block({("end",)})
            self.expect_word("end")
            while self.cur.kind not in ("nl", "eof"):
                self.next()  # `end adding folder items to`
            return Handler(name=EventName(f"event:{event.code}"), parameters=params, body=body, labeled=labeled)
        barred = self.cur.kind == "bar"  # `on |run|()`: a user handler of that name
        name = self.ident()
        params, labeled = [], []
        braces = False
        if self.cur.is_sym(":"):
            # an ASObjC handler: `on addValue:x toValue:y` is addValue_toValue_(x, y)
            parts = [name]
            self.next()
            params = [self.ident()]
            while self.cur.kind in ("word", "bar") and self.peek().is_sym(":"):
                parts.append(self.next().val)
                self.next()
                params.append(self.ident())
            name = "".join(p + "_" for p in parts)
        elif self.cur.is_sym("("):
            self.next()
            if not self.cur.is_sym(")"):
                params = self.ident_list()
            self.expect_sym(")")
        elif self.cur.is_sym("{"):
            self.next()  # `on run {a, b}`: positional parameters in braces
            braces = True
            if not self.cur.is_sym("}"):
                params = self.ident_list()
            self.expect_sym("}")
        elif self.cur.kind == "word" and (self.cur.is_word("of", "in") or self.preposition_at() is not None):
            if self.cur.is_word("of", "in"):  # the direct parameter
                self.next()
                params = [self.ident()]
            while self.cur.kind == "word" and self.preposition_at() is not None:
                words, code = self.preposition_at()
                self.p += len(words)
                labeled.append((Keyword(code), self.ident()))
            if self.cur.is_word("given"):
                self.next()
                while True:
                    label = self.label_key()
                    self.expect_sym(":")
                    labeled.append((label, self.ident()))
                    if not self.cur.is_sym(","):
                        break
                    self.next()
        elif self.cur.is_word("given"):
            self.next()
            while True:
                label = self.label_key()
                self.expect_sym(":")
                labeled.append((label, self.ident()))
                if not self.cur.is_sym(","):
                    break
                self.next()
        elif self.cur.kind in ("word", "bar"):
            params = [self.ident()]  # `on open theFiles`
        self.end_stmt()
        body = self.block({("end",)})
        self.expect_word("end")
        while self.cur.kind not in ("nl", "eof"):
            self.next()  # `end f`, `end addValue:toValue:`
        # an event handler taking a list pattern: `on run {x}` (the first item of
        # what it's given), which `on run (x, y)` also is; `on run x` takes it all
        event_handler = not barred and name.lower() in ("run", "open", "idle", "quit", "reopen")
        list_pattern = event_handler and (braces or len(params) > 1)
        if event_handler:
            name = EventName(name.lower())  # printed as `on run`, not as an identifier
        return Handler(name=name, parameters=params, body=body, labeled=labeled, list_pattern=list_pattern)

    def preposition_at(self, p=None):
        """A handler label word at p: `from`, `thru`, `out of`, … -> (words, code)."""
        ws = self.words_at(self.p if p is None else p)
        for words, code in PREPOSITION_WORDS:
            if tuple(ws[:len(words)]) == words:
                return words, code
        return None

    def label_key(self):
        """A record/given label: a term becomes a Keyword, else an identifier."""
        ts = terms.lookup(self.words_at(), 0, self.target, self.sdefs) if self.cur.kind == "word" else []
        ts = [t for t in ts if t.kind in ("prop", "class", "enum")]
        if ts:
            self.p += len(ts[0].words)
            return Keyword(ts[0].code)
        return VariableRef(name=self.ident())

    # ---- statements ------------------------------------------------------
    def block(self, enders):
        out = []
        while True:
            self.skip_nl()
            if self.cur.kind == "eof":
                if self.lenient:
                    self.unparsed.append((self.cur.line, "", "missing `end` at end of script"))
                    return out
                raise ParseError("unexpected end of script")
            ws = tuple(self.words_at(n=3))
            if any(ws[:len(e)] == e for e in enders):
                return out
            st = self.recovering_statement()
            out.extend(st) if isinstance(st, list) else out.append(st)

    BLOCK_STARTERS = {"tell", "if", "repeat", "try", "considering", "ignoring", "using", "with"}

    def recovering_statement(self):
        if not self.lenient:
            return self.statement()
        start = self.p
        saved = (list(self.tell), list(self.stops), self.in_record)
        try:
            st = self.statement()
            if self.cur.kind not in ("nl", "eof"):
                # stopped mid-line: what's left isn't a new statement, the line didn't parse
                raise ParseError(f"line {self.cur.line}: unexpected {self.cur} after a complete statement")
            return st
        except (ParseError, IndexError, ValueError) as e:
            self.tell, self.stops, self.in_record = saved[0], saved[1], saved[2]
            self.p = start
            first = self.cur.val.lower() if self.cur.kind == "word" else None
            line = self.cur.line
            while self.cur.kind not in ("nl", "eof"):
                self.next()
            end_line = self.cur.line if self.cur.kind == "nl" else line
            text = "\n".join(self.lines[line - 1:end_line]).strip()
            self.unparsed.append((line, text, str(e)))
            out = [Comment(comment=f"unparsed: {text}")]
            header = text.split("--", 1)[0]
            single_line = (first == "if" and not re.search(r"\bthen\s*$", header)) or (
                first == "tell" and re.search(r"\bto\b", header))
            if first in self.BLOCK_STARTERS and not single_line and (first != "with" or "timeout" in header) \
                    and (first != "using" or "terms" in header):
                # the block's body still parses; its `end …` closes it
                body = self.block({("end",)} | ({("else",), ("on", "error")} if first in ("if", "try") else set()))
                while self.cur.kind == "word" and not self.at_words(["end"]):
                    out += body
                    self.next()  # `else` / `on error`: skip the clause header line
                    while self.cur.kind not in ("nl", "eof"):
                        self.next()
                    body = self.block({("end",)} | ({("else",), ("on", "error")} if first in ("if", "try") else set()))
                out += body
                self.expect_word("end")
                while self.cur.kind not in ("nl", "eof"):
                    self.next()
            return out

    def statement(self):
        c = self.cur
        w = c.val.lower() if c.kind == "word" else None
        if w == "set" and any(t.kind == "cmd" and len(t.words) > 1
                              for t in terms.lookup(self.words_at(), 0, self.target, self.sdefs)):
            return ExprStatement(expr=self.expr())
        if w == "set":
            self.next()
            lhs = self.with_stops({("to",)}, self.expr)
            self.expect_word("to")
            return SetStatement(target=LValue(obj=lhs), value=self.expr())
        if w == "copy":
            self.next()
            val = self.with_stops({("to",)}, self.expr)
            self.expect_word("to")
            return SetStatement(target=LValue(obj=self.expr()), value=Copied(value=val))
        if w == "return":
            self.next()
            return ReturnStatement(value=None if self.at_stop() else self.expr())
        if w == "if":
            return self.if_stmt()
        if w == "repeat":
            return self.repeat_stmt()
        if w == "try":
            return self.try_stmt()
        if w == "tell":
            return self.tell_stmt()
        if w in ("considering", "ignoring"):
            return self.considering_stmt()
        if self.at_words(["with", "timeout"]):
            self.p += 2
            self.eat_words(["of"])
            t = self.with_stops({("seconds",), ("second",)}, self.expr)
            self.eat_words(["seconds"]) or self.eat_words(["second"])
            body = self.block({("end",)})
            self.expect_word("end")
            self.eat_words(["timeout"])
            return TimeoutBlock(target=None, body=body, timeout=t)
        if self.at_words(["using", "terms", "from"]):
            self.p += 3
            self.expr()
            body = self.block({("end",)})
            self.expect_word("end")
            self.eat_words(["using", "terms", "from"])
            return body  # flattened by block()
        if w == "script":
            self.next()
            name = self.ident()
            self.end_stmt()
            # a script object built by a statement: its `parent` is one of its
            # properties (the compiler sets it when the statement runs)
            saved, self.script_parent = self.script_parent, None
            was, self.in_handler_script = self.in_handler_script, True
            body = self.parse_script(end=True)
            self.in_handler_script = was
            parent, self.script_parent = self.script_parent, saved
            self.expect_word("end")
            self.eat_words(["script"])
            return ScriptBlock(name=name, script=body, parent=parent.name if isinstance(parent, VariableRef) else parent)
        if w == "exit":
            self.next()
            self.eat_words(["repeat"])
            return ExitRepeat()
        if w == "local":
            self.next()
            return VariableDeclaration(names=self.ident_list())
        if w == "global":
            self.next()
            self.hoisted.append(VariableDeclaration(names=self.ident_list(), is_global=True))
            return []
        if w == "error":
            return self.command(terms.Term(("error",), "cmd", "error",
                                           params=terms.core().match(["error"], 0)[0].params), 1)
        e = self.expr()
        return ExprStatement(expr=e)

    def if_stmt(self):
        self.expect_word("if", "else")  # `else if` arrives here at `if`
        cond = self.with_stops({("then",)}, self.expr)
        self.eat_words(["then"])
        if self.cur.kind not in ("nl", "eof"):
            return IfStatement(condition=cond, else_pos=0, then_block=[self.statement()])
        then = self.block({("else",), ("end",)})
        els = None
        if self.at_words(["else", "if"]):
            self.next()
            els = [self.if_stmt()]
            return IfStatement(condition=cond, else_pos=0, then_block=then, else_block=els)
        if self.eat_words(["else"]):
            els = self.block({("end",)})
        self.expect_word("end")
        self.eat_words(["if"])
        return IfStatement(condition=cond, else_pos=0, then_block=then, else_block=els)

    def repeat_stmt(self):
        self.next()
        st = None
        if self.cur.kind in ("nl", "eof"):
            st = RepeatStatement(kind=RepeatKind.FOREVER, end_repeat_pos=0)
        elif self.eat_words(["while"]):
            st = RepeatStatement(kind=RepeatKind.WHILE, end_repeat_pos=0, condition=self.expr())
        elif self.eat_words(["until"]):
            st = RepeatStatement(kind=RepeatKind.UNTIL, end_repeat_pos=0, condition=self.expr())
        elif self.eat_words(["with"]):
            var = VariableRef(name=self.ident())
            if self.eat_words(["from"]):
                frm = self.with_stops({("to",)}, self.expr)
                self.expect_word("to")
                to = self.with_stops({("by",)}, self.expr)
                by = self.expr() if self.eat_words(["by"]) else NumberLiteral(value=1)
                st = RepeatStatement(kind=RepeatKind.WITH_COUNTER, end_repeat_pos=0, counter_var=var,
                                     from_expr=frm, to_expr=to, by_expr=by)
            else:
                self.expect_word("in")
                st = RepeatStatement(kind=RepeatKind.WITH_IN, end_repeat_pos=0, counter_var=var,
                                     in_expr=self.expr())
        else:
            n = self.with_stops({("times",)}, self.expr)
            self.expect_word("times")
            st = RepeatStatement(kind=RepeatKind.TIMES, end_repeat_pos=0, times=n)
        st.body = self.block({("end",)})
        self.expect_word("end")
        self.eat_words(["repeat"])
        return st

    def try_stmt(self):
        self.next()
        body = self.block({("on", "error"), ("end",)})
        var, err_body = None, None
        if self.eat_words(["on", "error"]):
            parts = []
            while self.cur.kind not in ("nl", "eof"):
                parts.append(str(self.next().val))
            var = " ".join(parts) or None
            err_body = self.block({("end",)})
        self.expect_word("end")
        self.eat_words(["try"])
        return TryStatement(try_block=body, on_error_var=var, on_error_block=err_body)

    def considering_stmt(self):
        names = {v: k for k, v in CONSIDERATIONS.items()}
        cons, ign = [], []
        cur = cons if self.next().val.lower() == "considering" else ign
        first = cur
        while self.cur.kind not in ("nl", "eof"):
            if self.eat_words(["but", "ignoring"]):
                cur = ign; continue
            if self.eat_words(["but", "considering"]):
                cur = cons; continue
            if self.cur.is_sym(",") or self.cur.is_word("and"):
                self.next(); continue
            for n, code in sorted(names.items(), key=lambda x: -len(x[0])):
                if self.eat_words(n.split()):
                    cur.append(Keyword(code)); break
            else:
                raise ParseError(f"line {self.cur.line}: unknown attribute {self.cur}")
        body = self.block({("end",)})
        self.expect_word("end")
        self.eat_words(["considering"]) or self.eat_words(["ignoring"])
        return ConsideringBlock(target=None, body=body, considering=cons, ignoring=ign)

    def tell_stmt(self):
        self.next()
        target = self.with_stops({("to",)}, self.expr)
        app = target.name if isinstance(target, AppRef) else None
        self.tell.append(app)
        try:
            if self.eat_words(["to"]):
                return TellBlock(target=target, body=[self.statement()])
            body = self.block({("end",)})
            self.expect_word("end")
            self.eat_words(["tell"])
            return TellBlock(target=target, body=body)
        finally:
            self.tell.pop()

    # ---- expressions -----------------------------------------------------
    def expr(self):
        return self.or_expr()

    def or_expr(self):
        left = self.and_expr()
        while self.cur.is_word("or") and not self.at_stop():
            self.next()
            left = BinaryOp(op=B.OR, left=left, right=self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.cur.is_word("and") and not self.at_stop():
            self.next()
            left = BinaryOp(op=B.AND, left=left, right=self.not_expr())
        return left

    def not_expr(self):
        if self.cur.is_word("not"):
            self.next()
            return UnaryOp(op=U.NOT, operand=self.not_expr())
        return self.eq_expr()

    def match_words(self, table):
        if self.at_stop() or self.cur.kind != "word":
            return None
        ws = self.words_at()
        for words, op in table:
            if tuple(ws[:len(words)]) == words:
                self.p += len(words)
                return op
        return None

    def eq_expr(self):
        left = self.cmp_expr()
        while True:
            if self.cur.is_sym("=", "≠", "<>"):
                op = B.EQ if self.next().val == "=" else B.NE
            else:
                op = self.match_words(EQ_WORDS)
                if op is None:
                    return left
            right = self.cmp_expr()
            if isinstance(right, BinaryOp) and right.op == B.GET_PROPERTY and right.right == IT() \
                    and isinstance(right.left, Keyword) and isinstance(left, AppRef):
                # `application "X" is running` compiles to `running of application "X" = true`
                left, right = BinaryOp(op=B.GET_PROPERTY, left=right.left, right=left), BooleanLiteral(value=True)
            elif isinstance(right, Keyword) and isinstance(left, AppRef) and right.value == "prun":
                left, right = BinaryOp(op=B.GET_PROPERTY, left=right, right=left), BooleanLiteral(value=True)
            left = BinaryOp(op=op, left=left, right=right)

    def cmp_expr(self):
        left = self.coerce_expr()
        syms = {"<": B.LT, ">": B.GT, "≤": B.LE, "<=": B.LE, "≥": B.GE, ">=": B.GE}
        while True:
            if self.cur.kind == "sym" and self.cur.val in syms:
                op = syms[self.next().val]
            else:
                save = self.p
                op = self.match_words(CMP_WORDS)
                if op is None:
                    self.p = save
                    return left
            right = self.coerce_expr()
            if op == "IN":
                left = BinaryOp(op=B.CONTAINS, left=right, right=left)
            elif op == "NOT_IN":
                left = UnaryOp(op=U.NOT, operand=BinaryOp(op=B.CONTAINS, left=right, right=left))
            elif op in ("NOT_STARTS", "NOT_ENDS"):
                inner = B.STARTS_WITH if op == "NOT_STARTS" else B.ENDS_WITH
                left = UnaryOp(op=U.NOT, operand=BinaryOp(op=inner, left=left, right=right))
            elif op == "NOT_CONTAINS":
                left = UnaryOp(op=U.NOT, operand=BinaryOp(op=B.CONTAINS, left=left, right=right))
            else:
                left = BinaryOp(op=op, left=left, right=right)

    def coerce_expr(self):
        left = self.concat_expr()
        while self.cur.is_word("as") and not self.at_stop():
            self.next()
            left = BinaryOp(op=B.COERCE, left=left, right=self.type_expr())
        return left

    def type_expr(self):
        ts = terms.lookup(self.words_at(), 0, self.target, self.sdefs, "class") if self.cur.kind == "word" else []
        if ts:
            self.p += len(ts[0].words)
            return Keyword(ts[0].code)
        return self.concat_expr()

    def concat_expr(self):
        left = self.add_expr()
        while self.cur.is_sym("&"):
            self.next()
            left = BinaryOp(op=B.CONCAT, left=left, right=self.add_expr())
        return left

    def add_expr(self):
        left = self.mul_expr()
        while self.cur.is_sym("+", "-"):
            op = B.ADD if self.next().val == "+" else B.SUB
            left = BinaryOp(op=op, left=left, right=self.mul_expr())
        return left

    def mul_expr(self):
        left = self.pow_expr()
        while True:
            if self.cur.is_sym("*"):
                op = B.MUL
            elif self.cur.is_sym("/", "÷"):
                op = B.DIV
            elif self.cur.is_word("div") and not self.at_stop():
                op = B.QUOTIENT
            elif self.cur.is_word("mod") and not self.at_stop():
                op = B.MOD
            else:
                return left
            self.next()
            left = BinaryOp(op=op, left=left, right=self.pow_expr())

    def pow_expr(self):
        left = self.unary_expr()
        if self.cur.is_sym("^"):
            self.next()
            return BinaryOp(op=B.POW, left=left, right=self.pow_expr())
        return left

    def unary_expr(self):
        if self.cur.is_sym("-"):
            self.next()
            v = self.unary_expr()
            if isinstance(v, NumberLiteral):
                return NumberLiteral(value=-v.value)
            return UnaryOp(op=U.NEG, operand=v)
        if self.cur.is_sym("+"):
            self.next()
            return self.unary_expr()
        return self.ref_expr()

    # ---- references --------------------------------------------------------
    def ref_expr(self):
        node = self.primary()
        while True:
            if self.cur.is_sym("'s"):
                self.next()
                spec = self.spec(allow_container=False)
                if isinstance(spec, HandlerCall):
                    spec.target = node
                    node = spec
                else:
                    node = self.attach(spec, node)
            elif self.cur.is_word("of") and not self.at_stop() and isinstance(node, (VariableRef, HandlerCall)) \
                    and not isinstance(node, AppRef):
                self.next()
                node = self.attach(node, self.unary_expr())
            elif self.cur.is_word("whose", "where") and not self.at_stop():
                self.next()
                self.tell.append("__whose__")
                try:
                    cond = self.expr()
                finally:
                    self.tell.pop()
                node = BinaryOp(op=B.WHOSE, left=node, right=cond)
            else:
                return node

    def attach(self, spec, container):
        """`spec of container`, as the compiler lays it out."""
        if isinstance(container, BinaryOp) and container.op == B.WHOSE and not getattr(container, "_paren", False):
            return BinaryOp(op=B.WHOSE, left=self.attach(spec, container.left), right=container.right)
        if isinstance(spec, BinaryOp) and spec.op == B.EVERY and isinstance(spec.left, VariableRef) \
                and spec.left.name == "__pending__":
            return BinaryOp(op=B.EVERY, left=container, right=spec.right)
        return BinaryOp(op=B.GET_PROPERTY, left=spec, right=container)

    def container_or_it(self, spec):
        if self.cur.is_word("of", "in") and not self.at_stop():
            self.next()
            return self.attach(spec, self.unary_expr())
        info = getattr(self, "_spec_info", None) or {}
        self._spec_info = None
        if "__whose__" in self.tell or (isinstance(spec, BinaryOp) and spec.op == B.EVERY):
            return self.attach(spec, IT())
        if self.target is not None:
            # an element of a class the tell target doesn't define (`POSIX file`) is mine
            if isinstance(spec, BinaryOp) and info.get("source") not in (None, self.target) \
                    and isinstance(spec.right, (NumberLiteral, StringLiteral)):
                return self.attach(spec, VariableRef(name="my"))
            return self.attach(spec, IT())
        if isinstance(spec, BinaryOp):
            # literal keys build a static reference to me; computed ones use it
            literal = isinstance(spec.right, (NumberLiteral, StringLiteral))
            return self.attach(spec, VariableRef(name="my") if literal else IT())
        if isinstance(spec, Keyword) and info.get("kind") == "prop" and spec.value not in BARE_CONSTANTS:
            return self.attach(spec, IT())  # `progress total steps`: a property of it
        return spec

    def spec(self, allow_container=True):
        """A term-based specifier: property, element(s), every, ordinal."""
        c = self.cur
        if c.kind == "word":
            w = c.val.lower()
            if w in ("every", "each"):
                self.next()
                cls = self.class_term()
                node = BinaryOp(op=B.EVERY, left=VariableRef(name="__pending__"), right=Keyword(cls.code))
                return self.container_or_it(node) if allow_container else node
            if w in ORDINALS or w in ("middle", "some") or (w.endswith(("st", "nd", "rd", "th")) and False):
                self.next()
                cls = self.class_term()
                if w == "middle":
                    node = UnaryOp(op=U.MIDDLE, operand=Keyword(cls.code))
                elif w == "some":
                    node = UnaryOp(op=U.SOME, operand=Keyword(cls.code))
                else:
                    node = BinaryOp(op=B.GET_INDEXED, left=Keyword(cls.code), right=NumberLiteral(value=ORDINALS[w]))
                return self.container_or_it(node) if allow_container else node
            ts = terms.lookup(self.words_at(), 0, self.target, self.sdefs)
            ts = [t for t in ts if t.kind in ("class", "prop", "enum")]
            if ts:
                return self.term_ref(ts, allow_container)
        node = self.primary()
        return node

    def class_term(self):
        ts = terms.lookup(self.words_at(), 0, self.target, self.sdefs)
        ts = [t for t in ts if t.kind == "class"]
        if not ts:
            raise ParseError(f"line {self.cur.line}: expected a class, got {self.cur}")
        self.p += len(ts[0].words)
        return ts[0]

    def starts_key(self):
        c = self.cur
        if c.kind in ("str", "num"):
            return True
        if c.is_sym("-", "("):
            return True
        if c.kind in ("word", "bar") and not self.at_stop():
            w = c.val.lower()
            if w in ("id", "named", "before", "after", "of", "in", "whose", "where", "thru", "through",
                     "and", "or", "as", "is", "to", "then", "contains", "div", "mod", "from", "by",
                     "with", "without", "given", "else", "isn", "does", "equals", "starts", "ends",
                     "begins", "comes", "greater", "less"):
                return False
            if terms.lookup(self.words_at(), 0, self.target, self.sdefs):
                return False
            return True
        return False

    def term_ref(self, ts, allow_container):
        cls = next((t for t in ts if t.kind == "class"), None)
        prop = next((t for t in ts if t.kind == "prop"), None)
        enum = next((t for t in ts if t.kind == "enum"), None)
        self.p += len(ts[0].words)
        node = None
        self._spec_info = {"source": (cls or prop or enum).source,
                           "kind": "prop" if prop is not None and cls is None else None}
        if cls is not None:
            if self.cur.is_word("id") and self.peek().is_word("of"):
                self.next()
                node = BinaryOp(op=B.GET_INDEXED, left=Keyword(cls.code),
                                right=BinaryOp(op=B.GET_PROPERTY, left=Keyword("ID  "), right=IT()))
            elif self.cur.is_word("id") and not self.at_stop():
                self.next()
                node = BinaryOp(op=B.BY_ID, left=Keyword(cls.code), right=self.key_expr())
            elif self.cur.is_word("named") and not self.at_stop():
                self.next()
                node = BinaryOp(op=B.BY_NAME, left=Keyword(cls.code), right=self.key_expr())
            elif self.cur.is_word("before", "after") and not self.at_stop():
                op = B.BEFORE if self.next().val.lower() == "before" else B.AFTER
                return BinaryOp(op=op, left=Keyword(cls.code), right=self.unary_expr())
            elif self.starts_key():
                key = self.key_expr()
                if self.cur.is_word("thru", "through") and not self.at_stop():
                    self.next()
                    key = BinaryOp(op=B.THRU, left=key, right=self.key_expr())
                node = BinaryOp(op=B.GET_INDEXED, left=Keyword(cls.code), right=key)
            elif cls.plural:
                node = BinaryOp(op=B.EVERY, left=VariableRef(name="__pending__"), right=Keyword(cls.code))
        if node is None:
            if prop is not None:
                node = Keyword(prop.code)
            elif cls is not None and not self.cur.is_word("of", "in"):
                return Keyword(cls.code)  # a class constant: `as text`, `class is list`
            elif cls is not None:
                node = Keyword(cls.code)
            else:
                return self.enum_kw(enum)
        if not allow_container:
            return node
        return self.container_or_it(node)

    def enum_kw(self, t):
        if t.enumeration and t.source != "core":
            return Keyword(t.enumeration + t.code)
        return Keyword(t.code)

    def key_expr(self):
        """An element key: a primary-level expression (`item (n + 1)`, `item 2`)."""
        return self.unary_expr_noref()

    def unary_expr_noref(self):
        if self.cur.is_sym("-"):
            self.next()
            v = self.unary_expr_noref()
            return NumberLiteral(value=-v.value) if isinstance(v, NumberLiteral) else UnaryOp(op=U.NEG, operand=v)
        return self.primary(no_spec=True)

    def primary(self, no_spec=False):
        c = self.cur
        if c.kind == "num":
            self.next()
            return NumberLiteral(value=c.val)
        if c.kind == "str":
            self.next()
            return StringLiteral(value=c.val)
        if c.is_sym("("):
            self.next()
            self.stops.append(set())
            try:
                e = self.expr()
            finally:
                self.stops.pop()
            self.expect_sym(")")
            if isinstance(e, BinaryOp) and e.op == B.WHOSE:
                e = BinaryOp(op=B.WHOSE, left=e.left, right=e.right)
                object.__setattr__(e, "_paren", True)
            return e
        if c.is_sym("{"):
            return self.list_or_record()
        if c.kind == "raw":
            return self.raw()
        if c.kind == "bar":
            self.next()
            return self.call_or_var(c.val)
        if c.kind != "word":
            raise ParseError(f"line {c.line}: unexpected {c}")
        w = c.val.lower()
        if w in ("true", "false"):
            self.next()
            return BooleanLiteral(value=w == "true")
        if self.at_words(["missing", "value"]):
            self.p += 2
            return Keyword("msng")
        if w in ("application", "app") and self.peek().kind == "str":
            self.next()
            return AppRef(name=self.next().val)
        if w == "continue" and self.peek().kind in ("word", "bar"):
            self.next()
            name = self.ident()
            call = self.call_or_var(name)
            if isinstance(call, HandlerCall):
                call.handler_name = f"continue {name}"
                return call
            return call
        if w == "get" and not no_spec:
            # `get eof f`, `get volume settings`: a command whose name starts with `get`
            cmd = next((t for t in terms.lookup(self.words_at(), 0, self.target, self.sdefs)
                        if t.kind == "cmd" and len(t.words) > 1), None)
            if cmd is not None:
                n = len(cmd.words)
                return self.command(cmd, n + 1 if self.peek(n).is_word("of") else n)
            self.next()
            return self.expr()
        if self.at_words(["current", "application"]):
            self.p += 2
            return Keyword("misccura")
        if w == "my":
            self.next()
            e = self.primary()
            if isinstance(e, HandlerCall):
                e.target = VariableRef(name="my")
                return e
            return BinaryOp(op=B.GET_PROPERTY, left=e, right=VariableRef(name="my"))
        if w == "it":
            self.next()
            return IT()
        if w == "me":
            self.next()
            return VariableRef(name="my" if self.p >= 2 and self.t[self.p - 2].is_word("tell") else "me")
        if w == "its":
            self.next()
            e = self.primary()
            return BinaryOp(op=B.GET_PROPERTY, left=e, right=IT())
        if self.at_words(["a", "reference", "to"]) or self.at_words(["reference", "to"]):
            self.p += 3 if w == "a" else 2
            operand = self.unary_expr()
            if isinstance(operand, VariableRef) and operand.name.lower() not in ("__it__", "me", "my", "it", "result"):
                # the compiler stores a reference to a variable as one to `my x`
                operand = BinaryOp(op=B.GET_PROPERTY, left=operand, right=VariableRef(name="my"))
            return UnaryOp(op=U.REFERENCE_TO, operand=operand)
        if w in ("beginning", "end") and self.peek().is_word("of"):
            self.next(); self.next()
            op = U.BEGINNING_OF if w == "beginning" else U.END_OF
            return UnaryOp(op=op, operand=self.unary_expr())
        if w in ("beginning", "end") and not self.peek().is_word("if", "tell", "repeat", "try", "script"):
            self.next()
            return UnaryOp(op=U.BEGINNING_OF if w == "beginning" else U.END_OF, operand=IT())
        if not no_spec and (w in ("every", "each", "middle", "some") or w in ORDINALS):
            return self.spec()
        # a user handler call or variable takes precedence over terms when followed by `(`
        ts = terms.lookup(self.words_at(), 0, self.target, self.sdefs)
        if self.peek().is_sym("(") and (not ts or c.val.lower() in self.user_handlers):
            self.next()
            return self.call_or_var(c.val)
        cmd = next((t for t in ts if t.kind == "cmd"), None)
        if cmd is not None and not no_spec:
            return self.command(cmd, len(cmd.words))
        if ts and not no_spec:
            return self.spec()
        if ts and no_spec:
            t = ts[0]
            self.p += len(t.words)
            return self.enum_kw(t) if t.kind == "enum" else Keyword(t.code)
        self.next()
        return self.call_or_var(c.val)

    def call_or_var(self, name):
        if name.lower() in self.user_handlers and self.cur.kind == "word" and not self.at_stop() \
                and (self.preposition_at() is not None or self.cur.is_word("given")
                     or (self.cur.is_word("of", "in") and self.preposition_after_direct())):
            args, labeled = [], []
            stops = {w for w, _ in PREPOSITION_WORDS} | {("given",)}
            if self.cur.is_word("of", "in"):
                self.next()
                args.append(self.with_stops(stops, self.expr))
            while self.cur.kind == "word" and self.preposition_at() is not None:
                words, code = self.preposition_at()
                self.p += len(words)
                labeled.append((Keyword(code), self.with_stops(stops, self.expr)))
            if self.cur.is_word("given"):
                self.next()
                while True:
                    label = self.label_key()
                    self.expect_sym(":")
                    labeled.append((label, self.with_stops(stops | {(",",)}, self.expr)))
                    if not self.cur.is_sym(","):
                        break
                    self.next()
            return HandlerCall(handler_name=name, arguments=args, labeled=labeled)
        if self.cur.is_sym(":") and not self.in_record:
            parts, args = [name], []
            self.next()
            args.append(self.expr())
            while self.cur.kind in ("word", "bar") and self.peek().is_sym(":"):
                parts.append(self.next().val)
                self.next()
                args.append(self.expr())
            return HandlerCall(handler_name="".join(p + "_" for p in parts), arguments=args, labeled=[])
        if self.cur.is_sym("("):
            self.next()
            args = []
            self.stops.append(set())
            try:
                while not self.cur.is_sym(")"):
                    args.append(self.expr())
                    if self.cur.is_sym(","):
                        self.next()
            finally:
                self.stops.pop()
            self.expect_sym(")")
            return HandlerCall(handler_name=name, arguments=args, labeled=[])
        if self.cur.is_word("given") and not self.at_stop():
            self.next()
            labeled = []
            while True:
                label = self.label_key()
                self.expect_sym(":")
                labeled.append((label, self.with_stops({("given",)}, self.expr)))
                if not self.cur.is_sym(","):
                    break
                self.next()
            return HandlerCall(handler_name=name, arguments=[], labeled=labeled)
        return VariableRef(name=name)

    def preposition_after_direct(self):
        """`f of x from …`: is there a label after the direct parameter's word?"""
        p = self.p + 1
        while self.t[p].kind not in ("nl", "eof") and not (self.t[p].kind == "word" and self.preposition_at(p)):
            p += 1
        return self.t[p].kind == "word"

    def list_or_record(self):
        self.expect_sym("{")
        self.stops.append(set())
        try:
            self.skip_nl()
            if self.cur.is_sym("}"):
                self.next()
                return ListLiteral(elements=[])
            # record if a label then ':' follows
            save = self.p
            is_record = False
            if self.cur.kind in ("word", "bar"):
                try:
                    self.in_record = True
                    self.label_key()
                    is_record = self.cur.is_sym(":")
                except ParseError:
                    pass  # not a label: a list
                finally:
                    self.in_record = False
            self.p = save
            items = []
            while True:
                self.skip_nl()
                if is_record:
                    label = self.label_key()
                    self.expect_sym(":")
                    items.append(RecordField(label=label, value=self.expr()))
                else:
                    items.append(self.expr())
                self.skip_nl()
                if self.cur.is_sym(","):
                    self.next()
                    continue
                self.expect_sym("}")
                break
        finally:
            self.stops.pop()
        return RecordLiteral(fields=items) if is_record else ListLiteral(elements=items)

    def raw(self):
        v = self.next().val
        kind, _, rest = v.partition(" ")
        if kind == "class" or kind == "constant" or kind == "property":
            return Keyword(rest[-4:] if kind == "constant" else rest)
        if kind == "data":
            return RawDataLiteral(type=rest[:4], data=bytes.fromhex(rest[4:]))
        if kind == "event":
            return self.command(terms.Term((), "cmd", rest), 0)
        raise ParseError(f"raw code «{v}» not supported")

    # ---- commands ------------------------------------------------------------
    def command(self, cmd, nwords):
        self.p += nwords
        args = []
        names = list(cmd.params)
        stop_set = {tuple(n) for n in names} | {("with",), ("without",), ("given",)}
        # direct parameter
        direct = False
        boolean_next = self.cur.is_word("with", "without") and self.match_param_at(names, self.p + 1) is not None
        closes = self.cur.is_sym(")", "}", ",")
        if not self.at_stop() and not self.at_param(names) and not boolean_next and not closes:
            direct = True
            if self.cur.is_word("of") and cmd.code in ("corecnte",):
                self.next()
            args.append(self.with_stops(stop_set | self.stops[-1], self.expr))
        while (not self.at_stop() or self.at_param(names) or self.cur.is_word("with", "without")) \
                and not self.cur.is_sym(")", "}", ","):
            if self.cur.is_word("with", "without") and not self.at_param(names):
                val = self.next().val.lower() == "with"
                while True:
                    n = self.match_param(names)
                    if n is None:
                        raise ParseError(f"line {self.cur.line}: unknown boolean parameter {self.cur}")
                    args += [Keyword(cmd.params[n]), BooleanLiteral(value=val)]
                    if self.cur.is_sym(",") or (self.cur.is_word("and") and self.match_param_at(names, self.p + 1)):
                        self.next()
                        continue
                    break
                continue
            n = self.match_param(names)
            if n is None:
                break
            if cmd.params[n] == "kocl" and self.cur.kind == "word":  # `new document`: a class
                args += [Keyword("kocl"), Keyword(self.class_term().code)]
                continue
            args += [Keyword(cmd.params[n]), self.with_stops(stop_set | self.stops[-1], self.expr)]
        if not direct and cmd.code not in ("error", "ascrerr "):
            args.insert(0, IT())
        name = "error" if cmd.code in ("error", "ascrerr ") else cmd.code
        return CommandCall(command_name=name, arguments=args)

    def match_param_at(self, names, p):
        ws = self.words_at(p)
        for n in sorted(names, key=len, reverse=True):
            if tuple(ws[:len(n)]) == n:
                return n
        return None

    def at_param(self, names):
        return self.cur.kind == "word" and self.match_param_at(names, self.p) is not None

    def match_param(self, names):
        n = self.match_param_at(names, self.p)
        if n is not None:
            self.p += len(n)
        return n


def parse(src, lenient=False):
    return Parser(src, lenient=lenient).parse_script()


def parse_lenient(src):
    """Parse what can be parsed; returns (script, [(line, text, error)])."""
    p = Parser(src, lenient=True)
    return p.parse_script(), p.unparsed
