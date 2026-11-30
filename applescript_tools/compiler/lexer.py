"""Tokenizer for AppleScript source."""

from dataclasses import dataclass

SYMBOLS = ["≠", "≤", "≥", "÷", "<=", ">=", "<>", "&", "+", "-", "*", "/", "^",
           "=", "<", ">", "(", ")", "{", "}", ",", ":", "¬"]


@dataclass
class Tok:
    kind: str  # word | bar | str | num | sym | raw | nl | eof
    val: object
    line: int

    def is_word(self, *ws):
        return self.kind == "word" and (not ws or self.val in ws)

    def is_sym(self, *ss):
        return self.kind == "sym" and self.val in ss

    def __repr__(self):
        return f"{self.kind}:{self.val!r}"


class LexError(Exception):
    pass


def tokenize(src, lenient=False):
    """lenient: a character or construct we can't read becomes a `junk` token
    (the parser then skips that line) instead of failing the whole file."""
    src = src.replace("\r\n", "\n").replace("\r", "\n")
    toks, i, line, n = [], 0, 1, len(src)
    depth = 0  # () {} nesting: newlines inside are not statement breaks? keep simple
    while i < n:
        c = src[i]
        if c == "\n":
            toks.append(Tok("nl", None, line)); line += 1; i += 1; continue
        if c in " \t ":
            i += 1; continue
        if src.startswith("--", i) or (c == "#" and (i == 0 or src[i - 1] == "\n" or True)):
            if c == "#" and not src.startswith("#", i):
                pass
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if src.startswith("(*", i):
            lvl, j = 0, i
            while j < n:
                if src.startswith("(*", j): lvl += 1; j += 2; continue
                if src.startswith("*)", j):
                    lvl -= 1; j += 2
                    if lvl == 0: break
                    continue
                if src[j] == "\n": line += 1
                j += 1
            i = j; continue
        if c == "¬":  # line continuation: skip to after the newline
            j = src.find("\n", i)
            i = n if j < 0 else j + 1; line += 1; continue
        if c in "\"“”":
            j, buf = i + 1, []
            while j < n and src[j] not in "\"“”":
                if src[j] == "\\" and j + 1 < n:
                    e = src[j + 1]
                    buf.append({"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}.get(e, "\\" + e))
                    j += 2; continue
                if src[j] == "\n": line += 1
                buf.append(src[j]); j += 1
            toks.append(Tok("str", "".join(buf), line)); i = j + 1; continue
        if c == "«":
            j = src.find("»", i)
            if j < 0:
                if not lenient:
                    raise LexError(f"line {line}: unterminated «")
                toks.append(Tok("junk", c, line)); i += 1; continue
            toks.append(Tok("raw", src[i + 1:j], line)); i = j + 1; continue
        if c == "|":
            j = src.find("|", i + 1)
            if j < 0 or "\n" in src[i:j]:
                if not lenient:
                    raise LexError(f"line {line}: unterminated |")
                toks.append(Tok("junk", c, line)); i += 1; continue
            toks.append(Tok("bar", src[i + 1:j], line)); i = j + 1; continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i
            while j < n and (src[j].isdigit() or src[j] == "."):
                j += 1
            if j < n and src[j] in "eE" and j + 1 < n and (src[j + 1].isdigit() or src[j + 1] in "+-"):
                j += 2
                while j < n and src[j].isdigit(): j += 1
            t = src[i:j]
            toks.append(Tok("num", float(t) if any(x in t for x in ".eE") else int(t), line)); i = j; continue
        if c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            w = src[i:j]
            # possessive 's
            toks.append(Tok("word", w, line)); i = j
            if src.startswith(("'t", "’t"), i) and not (i + 2 < n and src[i + 2].isalnum()):
                toks.append(Tok("word", "t", line)); i += 2  # doesn't, isn't: "doesn" + "t"
            elif src.startswith("'s", i) and not (i + 2 < n and (src[i + 2].isalnum())):
                toks.append(Tok("sym", "'s", line)); i += 2
            elif src.startswith("’s", i):
                toks.append(Tok("sym", "'s", line)); i += 2
            continue
        if src.startswith("'s", i) and not (i + 2 < n and src[i + 2].isalnum()):
            toks.append(Tok("sym", "'s", line)); i += 2; continue
        for s in SYMBOLS:
            if src.startswith(s, i):
                toks.append(Tok("sym", s, line)); i += len(s); break
        else:
            if not lenient:
                raise LexError(f"line {line}: unexpected {c!r}")
            toks.append(Tok("junk", c, line)); i += 1
    toks.append(Tok("nl", None, line))
    toks.append(Tok("eof", None, line))
    return toks
