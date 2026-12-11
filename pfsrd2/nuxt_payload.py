"""Read a Nuxt 2 payload, window.__NUXT__=(function(a,b,...){return {...}}(1,"x",...)),
as data. Nothing is executed: only literals, parameter names, arrays and objects are
accepted; anything else fails."""

import json
import re

_TOKEN = re.compile(
    r"""\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"""
    r"""|(?P<name>[A-Za-z_$][\w$]*)|(?P<punct>[{}\[\](),:;=.]))""",
    re.S,
)


class _Parser:
    def __init__(self, text):
        self.text, self.pos, self.env = text, 0, {}

    def _peek(self):
        m = _TOKEN.match(self.text, self.pos)
        assert m, f"unexpected text at {self.pos}: {self.text[self.pos:self.pos + 40]!r}"
        return m.lastgroup, m.group(m.lastgroup)

    def _take(self, expect=None):
        m = _TOKEN.match(self.text, self.pos)
        assert m, f"unexpected text at {self.pos}: {self.text[self.pos:self.pos + 40]!r}"
        self.pos = m.end()
        tok = m.group(m.lastgroup)
        assert expect is None or tok == expect, f"expected {expect!r}, got {tok!r}"
        return m.lastgroup, tok

    def _comma(self, close):
        if self._peek()[1] == ",":
            self._take(",")
        return self._peek()[1] != close

    def assignment(self):
        """`name(.key|[index])+ = value;`: how Nuxt fills shared objects."""
        kind, name = self._take()
        assert kind == "name" and name in self.env, f"bad assignment target {name!r}"
        target, key = self.env[name], None
        while self._peek()[1] in (".", "["):
            if key is not None:
                target = target[key]
            if self._take()[1] == ".":
                key = self._take()[1]
            else:
                kkind, key = self._take()
                key = json.loads(key) if kkind == "str" else int(key)
                self._take("]")
        assert key is not None, f"assignment to bare name {name!r}"
        self._take("=")
        value = self.value()
        if isinstance(target, list):
            target.extend([None] * (key + 1 - len(target)))
        target[key] = value
        self._take(";")

    def value(self):
        kind, tok = self._take()
        if kind == "str":
            return json.loads(tok)
        if kind == "num":
            return float(tok) if re.search(r"[.eE]", tok) else int(tok)
        if kind == "name":
            if tok in ("true", "false", "null"):
                return {"true": True, "false": False, "null": None}[tok]
            if tok == "new":  # only new Date(<ms>) is data
                self._take("Date")
                self._take("(")
                _, ms = self._take()
                self._take(")")
                return {"$date": int(ms)}
            if tok == "Array":  # Array(n): n empty slots
                self._take("(")
                _, n = self._take()
                self._take(")")
                return [None] * int(n)
            if tok == "void":
                self._take("0")
                return None
            assert tok in self.env, f"unknown name {tok!r}"
            return self.env[tok]
        if tok == "[":
            out = []
            while self._peek()[1] != "]":
                out.append(self.value())
                if not self._comma("]"):
                    break
            self._take("]")
            return out
        if tok == "{":
            out = {}
            while self._peek()[1] != "}":
                kkind, key = self._take()
                key = json.loads(key) if kkind == "str" else key
                if self._peek()[1] == ":":
                    self._take(":")
                    out[key] = self.value()
                else:  # shorthand {a}
                    out[key] = self.env[key]
                if not self._comma("}"):
                    break
            self._take("}")
            return out
        raise AssertionError(f"unexpected token {tok!r}")


def parse(script):
    m = re.match(r"window\.__NUXT__=\(function\(([\w$,]*)\)\{", script)
    assert m, "not a Nuxt 2 payload"
    params = m[1].split(",") if m[1] else []
    p = _Parser(script)
    p.pos = script.rindex("}(") + 2  # the arguments follow the function body
    args = []
    while p._peek()[1] != ")":
        args.append(p.value())
        if not p._comma(")"):
            break
    assert len(args) <= len(params), "more arguments than parameters"
    args += [None] * (len(params) - len(args))  # JS: a missing argument is undefined
    p.env = dict(zip(params, args, strict=True))
    p.pos = m.end()
    while p._peek()[1] != "return":
        p.assignment()
    p._take("return")
    return p.value()
