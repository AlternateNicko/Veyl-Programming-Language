"""
Built in functions that replace the old `value.method()` syntax.

    s.cap()      ->  cap(s)
    d.keys()     ->  keys(d)
    nums.pop(0)  ->  pop(nums, 0)

A user defined function with the same name takes precedence over a built in.
"""
import re

_STRING_ONLY = {"cap", "low", "swap_case", "rem", "strip", "split",
                "hasprefix", "hassuffix", "replace", "rstrip", "rsplit"
}

# name: (minimum arguments, maximum arguments)
_ARITY = {
    "cap": (1, 1), "low": (1, 1), "swap_case": (1, 1), "rem": (2, 2),
    "strip": (1, 2), "split": (1, 3), "hasprefix": (2, 2), "hassuffix": (2, 2),
    "replace": (3, 3), "slice": (2, 4), "pop": (1, 2), "push": (2, 2),
    "read": (1, 1), "keys": (1, 1), "values": (1, 1), "items": (1, 1),
    "const": (1, 1), "variable": (1, 1), "immutable": (1, 1), "mutable": (1, 1),
    "rstrip": (1, 2), "rsplit": (1, 3),
}
NAMES = tuple(_ARITY)

_CALL = re.compile(r"(?<![\w.])(" + "|".join(NAMES) + r")\(")
_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'')


class _Failed(Exception):
    """A Veyl error has already been reported."""


def _mask(text):
    """Blanks out string literals so their contents are never matched."""
    return _QUOTED.sub(lambda m: "_" * len(m.group()), text)


def _calls(vey, text):
    """(start, end, name) of every outermost built in call in `text`."""
    masked = _mask(text)
    found, pos = [], 0
    while True:
        m = _CALL.search(masked, pos)
        if not m:
            return found
        depth, i = 1, m.end()
        while i < len(masked) and depth:
            depth += {"(": 1, ")": -1}.get(masked[i], 0)
            i += 1
        if depth:
            return found
        if m.group(1) in vey.functions:  # user function wins
            pos = m.end()
            continue
        found.append((m.start(), i, m.group(1)))
        pos = i


def has_call(vey, text):
    return bool(_calls(vey, text))


def is_single_call(vey, text):
    text = text.strip()
    found = _calls(vey, text)
    return len(found) == 1 and found[0][:2] == (0, len(text))


def evaluate(vey, text):
    """
    Evaluates an expression containing built in calls.
    Returns (True, value), or (False, None) once an error has been reported.
    """
    text = text.strip()
    try:
        if is_single_call(vey, text):
            return True, _run(vey, text)
        # run each call first, then evaluate the rest of the expression normally
        temps, out, last = [], "", 0
        try:
            for start, end, _ in _calls(vey, text):
                value = _run(vey, text[start:end])
                vey._temp_count += 1
                temp = f"__vb{vey._temp_count}__"
                vey.variables[temp] = value
                temps.append(temp)
                out += text[last:start] + temp
                last = end
            out += text[last:]
            return True, vey.eval(out, {}, vey.variables)
        finally:
            for temp in temps:
                vey.variables.pop(temp, None)
                vey.constants.pop(temp, None)
            vey.cache["eval"].pop(out, None)
    except _Failed:
        return False, None
    except Exception:
        vey.error(6, text)
        return False, None


def _fail(vey, code, *args):
    vey.error(code, *args)
    raise _Failed


def _value(vey, source):
    if has_call(vey, source):
        ok, value = evaluate(vey, source)
        if not ok:
            raise _Failed
        return value
    if _QUOTED.fullmatch(source):
        return source[1:-1]
    if source in vey.variables:
        return vey.variables[source]
    value = vey.eval(source, {}, vey.variables)
    if any(vey.Errors.values()):
        raise _Failed
    return value


def _run(vey, text):
    name, inner = text.split("(", 1)
    inner = inner[:-1].strip()
    raw = [a.strip() for a in vey.special_split(
        inner, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))] if inner else []
    low, high = _ARITY[name]
    if not low <= len(raw) <= high:
        expected = str(low) if low == high else f"{low} to {high}"
        _fail(vey, 156, name, expected, len(raw))

    target = _value(vey, raw[0])
    args = [_value(vey, a) for a in raw[1:]]
    variable = raw[0] if raw[0] in vey.variables else None

    if name in _STRING_ONLY and not isinstance(target, str):
        _fail(vey, 55, target)
    if name in ("keys", "values", "items"):
        if not hasattr(target, "keys"):
            _fail(vey, 123, name, type(target).__name__)
        return list(getattr(target, name)())  # views cannot be deep-copied
    if name in ("push", "pop"):
        if not hasattr(target, "pop") or not hasattr(target, "append"):
            _fail(vey, 61, raw[0])
        if variable and vey.variable_info.get(variable, {}).get("constant"):
            _fail(vey, 117)

    if name == "cap":
        return target.upper()
    if name == "low":
        return target.lower()
    if name == "swap_case":
        return target.swapcase()
    if name == "rem":
        return target.replace(args[0], "")
    if name == "strip":
        return target.strip(*args)
    if name == "rstrip":
        return target.rstrip(*args)
    if name == "split":
        return target.split(*args)
    if name == "rsplit":
        return target.rsplit(*args)
    if name == "hasprefix":
        return target.startswith(args[0])
    if name == "hassuffix":
        return target.endswith(args[0])
    if name == "replace":
        return target.replace(args[0], args[1])
    if name == "slice":
        start, end = args[0], args[1] if len(args) > 1 else len(target)
        step = args[2] if len(args) > 2 else 1
        if start == ":" and end != ":":
            return target[::int(end)]
        if start != ":" and end == ":":
            return target[int(start)::int(step)]
        return target[int(start):int(end):int(step)]
    if name == "push":
        target.append(args[0])
        return target
    if name == "pop":
        if not args:
            index = -1
        elif isinstance(args[0], bool):
            index = 0 if args[0] else -1
        else:
            index = args[0]
        if not isinstance(index, int):
            _fail(vey, 59, raw[1])
        if not -len(target) <= index < len(target) or (args and index < 0 and args[0] is not False):
            _fail(vey, 60)
        return target.pop(index)
    if name == "read":
        return target.read()
    if name in ("immutable", "mutable"):
        if not isinstance(target, str):
            _fail(vey, 101, f"{name}()", "str", type(target).__name__)
        if variable:
            mark(vey, variable, name)
    return target  # const, variable, immutable, mutable


def mark(vey, variable, name):
    """Applies the flag set by const() / variable() / immutable() / mutable()."""
    if name in ("const", "variable"):
        vey.constants[variable] = [name == "const", vey.variables[variable]]
    elif name in ("immutable", "mutable"):
        info = vey.variable_info.setdefault(variable, {
            "datatype": "<any>", "constant": False,
            "isprotected": False, "Immutable": False})
        info["Immutable"] = name == "immutable"
