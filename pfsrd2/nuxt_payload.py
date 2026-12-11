"""Read a Nuxt 2 payload, window.__NUXT__=(function(a,b,...){return {...}}(1,"x",...)),
as data. Nothing is executed; anything but data fails."""

import re

_TOKEN = re.compile(
    r"""\s*(?:(?P<str>"(?:[^"\\]|\\.)*")|(?P<num>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"""
    r"""|(?P<name>[A-Za-z_$][\w$]*)|(?P<punct>[{}\[\](),:;=.]))""",
    re.S,
)


_ESCAPE = re.compile(r"\\(x[0-9A-Fa-f]{2}|u\{[0-9A-Fa-f]+\}|u[0-9A-Fa-f]{4}|\r\n|[\s\S])")
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}
_CONTINUATION = ("\n", "\r", "\r\n", "\u2028", "\u2029")


def _js_string(tok):
    """A double-quoted JS string literal as text: JSON escapes plus \\xHH,
    \\u{...}, \\v, \\0, \\' and line continuations, which json.loads rejects."""

    def unescape(m):
        e = m[1]
        if e[0] in "xu" and len(e) > 1:
            return chr(int(e[1:].strip("{}"), 16))
        if e in _CONTINUATION:
            return ""
        return _SIMPLE.get(e, e)

    text = _ESCAPE.sub(unescape, tok[1:-1])
    return text.encode("utf-16", "surrogatepass").decode("utf-16")  # rejoin \\uD83D\\uDE00 pairs


def _function_end(text, pos):
    """Position just past the `}` closing a function body whose `{` ends before pos.
    Counting tokens, not characters, so a brace inside a string can't end it."""
    depth = 1
    while depth:
        m = _TOKEN.match(text, pos)
        assert m, f"unexpected text at {pos}: {text[pos:pos + 40]!r}"
        pos = m.end()
        if m.lastgroup == "punct" and m["punct"] == "{":
            depth += 1
        elif m.lastgroup == "punct" and m["punct"] == "}":
            depth -= 1
    return pos


def _key(name, target, key):
    """key as target holds it: lists take ints; JS object keys are strings,
    so a[0] and a["0"] are one key."""
    if isinstance(target, list):
        assert isinstance(key, int), f"{name}: list given key {key!r}"
        return key
    return str(key)


class _Parser:
    """Reads values and assignments from a payload; names resolve through env."""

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
        """After an item: a comma (more may follow) or the closing bracket."""
        tok = self._peek()[1]
        assert tok in (",", close), f"expected ',' or {close!r} at {self.pos}, got {tok!r}"
        if tok == ",":
            self._take(",")
        return self._peek()[1] != close

    def assignment(self):
        """`name(.key|[index])+ = value;`: how Nuxt fills shared objects."""
        kind, name = self._take()
        assert kind == "name" and name in self.env, f"bad assignment target {name!r}"
        target, key = self.env[name], None
        while self._peek()[1] in (".", "["):
            if key is not None:
                target = target[_key(name, target, key)]
            if self._take()[1] == ".":
                key = self._take()[1]
            else:
                kkind, key = self._take()
                key = _js_string(key) if kkind == "str" else int(key)
                self._take("]")
        assert key is not None, f"assignment to bare name {name!r}"
        self._take("=")
        value = self.value()
        key = _key(name, target, key)
        if isinstance(target, list):
            target.extend([None] * (key + 1 - len(target)))
        target[key] = value
        self._take(";")

    def value(self):
        """One value: a literal, a known name, Date/Array/void data forms, [...] or {...}."""
        kind, tok = self._take()
        if kind == "str":
            return _js_string(tok)
        if kind == "num":
            return float(tok) if re.search(r"[.eE]", tok) else int(tok)
        if kind == "name":
            return self._named(tok)
        if tok == "[":
            return self._array()
        if tok == "{":
            return self._object()
        raise AssertionError(f"unexpected token {tok!r}")

    def _named(self, tok):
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

    def _array(self):
        out = []
        while self._peek()[1] != "]":
            out.append(self.value())
            if not self._comma("]"):
                break
        self._take("]")
        return out

    def _object(self):
        out = {}
        while self._peek()[1] != "}":
            kkind, key = self._take()
            key = _js_string(key) if kkind == "str" else key  # a number key is its text
            if self._peek()[1] == ":":
                self._take(":")
                out[key] = self.value()
            else:  # shorthand {a}
                assert key in self.env, f"unknown name {key!r}"
                out[key] = self.env[key]
            if not self._comma("}"):
                break
        self._take("}")
        return out


def parse(script):
    """The object a window.__NUXT__=(function(...){...}(...)) script returns."""
    m = re.match(r"window\.__NUXT__=\(function\(([\w$,]*)\)\{", script)
    assert m, "not a Nuxt 2 payload"
    params = m[1].split(",") if m[1] else []
    p = _Parser(script)
    p.pos = _function_end(script, m.end())  # the arguments follow the function body
    p._take("(")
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
