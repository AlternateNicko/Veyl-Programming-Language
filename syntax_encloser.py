# SPECIAL SYSTEM VALUES (SSv)
# SPECIAL SYNTAX ENCLOSER (SSE)
# enclosers - <simple> <<deep_level>> $<<library_level>>
#
# SSE syntax:
#   <name>                                   no arguments
#   <name: 10, value=hello, v2=[1, 2, 3]>    internal arguments
#   <name: arg1> arg2                        arg1 is internal, arg2 is external
#   <a><b: 1><c> external                    stacked (applied right to left)
#   variable = <a> values                    value form
#   <a> if (x) {                             external statement with a body
#   <a> { ... }                              custom body

import ast
import re

class Data:
    """Read-only view of the interpreter. Writing to it does not touch VEY."""
    def __init__(self, veyl):
        self.veyl = veyl

    def __getattr__(self, name):
        veyl = self.__dict__.get("veyl")
        if veyl is None:
            raise AttributeError(name)
        return getattr(veyl, name)

def _split_arguments(text):
    """Split arguments on top-level commas, preserving nested expressions."""
    if not text.strip():
        return []

    arguments = []
    start = 0
    stack = []
    quote = None
    escaped = False
    pairs = {")": "(", "]": "[", "}": "{"}

    for index, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue

        if char in ("'", '"'):
            quote = char
        elif char in "([{":
            stack.append(char)
        elif char in ")]}":
            if not stack or stack[-1] != pairs[char]:
                raise SyntaxError("Mismatched bracket in argument list")
            stack.pop()
        elif char == "," and not stack:
            value = text[start:index].strip()
            if not value:
                raise SyntaxError("Empty argument in argument list")
            arguments.append(value)
            start = index + 1

    if quote:
        raise SyntaxError("Unterminated string in argument list")
    if stack:
        raise SyntaxError("Unclosed bracket in argument list")

    last = text[start:].strip()
    if not last:
        raise SyntaxError("Empty argument in argument list")
    arguments.append(last)
    return arguments


def _parse_call(line, *, sse=False):
    """Return (name, arguments) from a method or SSE call expression."""
    line = line.strip()
    if sse:
        if not line.startswith("<"):
            raise SyntaxError("SSE call must start with '<'")
        closing = line.find(">")
        if closing == -1:
            raise SyntaxError("SSE name is missing closing '>'")
        name = line[1:closing].strip()
        remainder = line[closing + 1:].strip()
        if not name:
            raise SyntaxError("SSE name cannot be empty")
    else:
        opening = line.find("(")
        if opening == -1:
            # A method name without parentheses has no parameters.
            name, remainder = line, ""
        else:
            name = line[:opening].strip()
            remainder = line[opening:].strip()

    if not name:
        raise SyntaxError("Call name cannot be empty")

    if not remainder:
        return name, []

    if not remainder.startswith("(") or not remainder.endswith(")"):
        raise SyntaxError("Expected arguments enclosed in parentheses")

    # Ensure the final ')' closes the first '(' rather than an inner group.
    depth = 0
    quote = None
    escaped = False
    closing_index = None
    for index, char in enumerate(remainder):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                closing_index = index
                break
                
    if closing_index != len(remainder) - 1:
        raise SyntaxError("Unexpected text after argument list")

    return name, _split_arguments(remainder[1:-1])


# ---------------------------------------------------------------- SSE parsing helpers

_SSE_START = re.compile(r"<\s*([A-Za-z_]\w*)\s*(?=[:>])")
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")
_RESERVED = {"any", "const"}  # <any> datatype and <const> constructor
_CONTROL = {"if", "else", "while", "for", "do", "match", "case", "try", "catch"}
_SIMPLE = {"pass", "break", "continue", "return", "fallthrough", "True", "False", "None"}
_FUNCTION = re.compile(r"(?:(?:public|private|protected|static)\s+)*(?:<?[\w<>]+>?\s+)?func\s")
_CLASS = re.compile(r"(?:(?:public|private|protected)\s+)*class\s")


def _top_level(text):
    """Yield (index, char) for characters outside strings and brackets."""
    depth, quote, escaped = 0, None, False
    for index, char in enumerate(text):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"":
            quote = char
            continue
        if char in ")]}":
            depth -= 1
        if depth == 0:
            yield index, char
        if char in "([{":
            depth += 1


def _find_assignment(text):
    """Index of the first top-level '=' that is not a comparison, or -1."""
    for index, char in _top_level(text):
        if (char == "=" and text[index + 1:index + 2] != "="
                and (index == 0 or text[index - 1] not in "=<>!")):
            return index
    return -1


def _brace_delta(line):
    quote, escaped, delta = None, False, 0
    for char in line:
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "{":
            delta += 1
        elif char == "}":
            delta -= 1
    return delta


def _read_header(text):
    """Read one `<name: args>` at the start of text -> (SSKNode, rest)."""
    match = _SSE_START.match(text)
    if not match:
        raise SyntaxError("Invalid SSE")
    for index, char in _top_level(text[match.end():]):
        if char == ">":
            close = match.end() + index
            break
    else:
        raise SyntaxError("SSE is missing closing '>'")

    node = SSKNode(match.group(1))
    inner = text[match.end():close].strip()
    if inner:  # starts with ':'
        parts = _split_arguments(inner[1:])
        if not parts:
            raise SyntaxError("Expected arguments after ':'")
        for part in parts:
            equals = _find_assignment(part)
            if equals == -1:
                if node.kwargs:
                    raise SyntaxError("Positional argument follows keyword argument")
                node.args.append(part)
                continue
            key, value = part[:equals].strip(), part[equals + 1:].strip()
            if not _IDENTIFIER.fullmatch(key) or not value:
                raise SyntaxError(f"Invalid keyword argument '{part}'")
            if key in node.kwargs:
                raise SyntaxError(f"Duplicate keyword argument '{key}'")
            node.kwargs[key] = value
    return node, text[close + 1:].strip()


def _classify(external, veyl):
    if not external:
        return "none"
    word = re.match(r"\w*", external).group()
    if word in _CONTROL:
        return "control"
    if _FUNCTION.match(external):
        return "function"
    if _CLASS.match(external):
        return "class"
    if _find_assignment(external) != -1:
        return "declaration"
    if _IDENTIFIER.fullmatch(external) and external not in _SIMPLE:
        return "variable"
    if veyl.is_expression(external):
        return "expression"
    return "statement"


def _collect_block(lines, index, opens_on_header):
    """Return (body_lines, index_of_closing_line)."""
    depth = 1 if opens_on_header else 0
    opened = opens_on_header
    body = []
    for i in range(index + 1, len(lines)):
        line = lines[i].strip()
        if not opened:
            if not line:
                continue
            opened, depth, line = True, 1, line[1:].strip()  # the '{' line
        depth += _brace_delta(line)
        if depth <= 0:
            if line[:-1].strip():
                body.append(line[:-1].strip())
            return body, i
        body.append(line)
    raise SyntaxError("SSE body is missing closing '}'")


def has_sse(line, veyl=None):
    """True if the line is `<sse> ...` or `target = <sse> ...`."""
    text = line.strip()
    if not text.startswith("<"):
        equals = _find_assignment(text)
        if equals == -1:
            return False
        text = text[equals + 1:].strip()
        is_value = True
    else:
        is_value = False
    match = _SSE_START.match(text)
    if not match or match.group(1) in _RESERVED:
        return False
    # <file>, <variable>, CLI values etc. are system values, not keywords
    if veyl is not None:
        key = f"<{match.group(1)}>"
        if key in veyl.variables or key in veyl.sys_variables:
            return False
    try:
        _, rest = _read_header(text)
    except SyntaxError:
        return True  # let parse_sse report it
    # `<name> = value` assigns to a system value, it is not an SSE
    return is_value or _find_assignment(rest) != 0


def parse_sse(line, lines=None, index=0, veyl=None):
    """
    Parse a whole SSE line into an SSEStack.
    lines / index are the program lines and the position of `line`,
    needed to collect a multi-line body.
    """
    text = line.strip()
    lines = [text] if lines is None else lines
    stack = SSEStack()
    stack.start = stack.end = index

    if not text.startswith("<"):  # value form
        equals = _find_assignment(text)
        if equals == -1:
            raise SyntaxError("Expected an SSE or `target = <sse> value`")
        stack.target = text[:equals].strip()
        if not stack.target:
            raise SyntaxError("Missing assignment target")
        text = text[equals + 1:].strip()

    while _SSE_START.match(text):
        node, text = _read_header(text)
        stack.push(node)
    if not stack.nodes:
        raise SyntaxError("Invalid SSE")

    if stack.target is not None:
        stack.kind, stack.external = "value", text
        return stack

    # inline body: <a> { ... }
    if text.startswith("{") and text.endswith("}"):
        inner = text[1:-1].strip()
        stack.body = [inner] if inner else []
        return stack

    opens = text.endswith("{") and _brace_delta(text) > 0
    if opens:
        head = text[:-1].strip()
        opens_body = _classify(head, veyl) != "declaration"  # not a multi-line dict
    else:
        head = text
        following = next((l.strip() for l in lines[index + 1:] if l.strip()), "")
        opens_body = following.startswith("{") and _classify(head, veyl) != "declaration"

    stack.kind = _classify(head if opens_body else text, veyl)
    stack.external = text
    if opens_body:
        stack.body, stack.end = _collect_block(lines, index, opens)
        if stack.kind in ("none", "variable"):
            stack.external = head
    return stack


# ---------------------------------------------------------------- SSE syntax structure

class SSESyntaxError(SyntaxError):
    """A bad structure string, or source that does not fit the structure."""


class VariableRef:
    """What [<variable>] gives a handler: the name, and its value if it exists."""
    def __init__(self, name, veyl):
        self.name = name
        self.exists = veyl is not None and name in veyl.variables
        self.value = veyl.variables[name] if self.exists else None

    def __repr__(self):
        return f"VariableRef({self.name!r}, value={self.value!r}, exists={self.exists})"


class SyntaxElement:
    """One [..] or {..} piece of a structure string."""
    def __init__(self, kind, name=None, **options):
        self.kind = kind
        self.name = name
        self.options = options
        self.children = []      # block: the elements between the two tags

    def __repr__(self):
        inner = f", children={self.children}" if self.children else ""
        return f"<{self.kind} {self.name or ''} {self.options}{inner}>"


class SSEMatch:
    """The result of fitting source code to a structure. Handlers receive this."""
    def __init__(self, veyl, start):
        self.veyl = veyl
        self.start = self.end = start   # program lines covered
        self.values = {}                # name -> parsed value
        self.raw = {}                   # name -> source text
        self.blocks = {}                # block index -> list of lines
        self.block_lines = {}           # block index -> line the block opens on
        self.branch = None              # the branch word that was found
        self.branch_run = None
        self.branch_blocks = []
        self.callable = None            # (parameters, isolated)

    def __getitem__(self, name):
        return self.values[name]

    def get(self, name, default=None):
        return self.values.get(name, default)

    def add(self, name, value, raw):
        key, count = name, 1
        while key in self.values:       # expression, expression_2, ...
            count += 1
            key = f"{name}_{count}"
        self.values[key], self.raw[key] = value, raw

    def run(self, index=0):
        """Run block `index`. May be called repeatedly (loops)."""
        body = self.blocks.get(index)
        if body:
            self.veyl.exec_block(self.veyl.prep_exec(body), self.block_lines[index])


class SSESyntax:
    """
    Parses a structure string once, then fits program source to it.

        SSESyntax('[csk] [condition] [<block>: 0][<any>][<block>: 0]', "when")
    """
    _ALIASES = {"body": "block", "calllable": "callable"}
    _KINDS = {"csk", "rcsk", "kw", "block", "variable", "expression", "assignment",
              "condition", "branch", "object", "callable", "any"}
    _CAPTURES = {"arg", "expression", "condition", "object", "any"}

    def __init__(self, source, name="?"):
        self.source = source
        self.name = name
        flat = [self._element(o, b) for o, b in self._tokens(source)]
        self.elements = self._nest(flat)

        kinds = [e.kind for e in flat]
        if kinds.count("csk") != 1:
            self._fail("needs exactly one [csk]")
        before = kinds[:kinds.index("csk")]
        if before not in ([], ["variable", "assignment"]):
            self._fail("only [<variable>][<assignment>] may come before [csk]")
        self.value_form = bool(before)
        if "callable" in kinds and "block" not in kinds:
            self._fail("[<callable>] needs a [<block>]")
        self.elements = self.elements[len(before):]
        self._check_boundaries(self.elements)

    # ------------------------------------------------ reading the structure string

    def _fail(self, message):
        raise SSESyntaxError(f"<{self.name}> structure: {message}")

    def _tokens(self, text):
        index = 0
        while index < len(text):
            char = text[index]
            if char.isspace():
                index += 1
                continue
            if char not in "[{":
                self._fail(f"unexpected {char!r}; every piece goes in [..] or {{..}}")
            close = self._closing(text, index)
            if close is None:
                self._fail(f"unclosed {char!r}")
            yield char, text[index + 1:close].strip()
            index = close + 1

    @staticmethod
    def _closing(text, opening):
        """Index of the bracket that closes text[opening], or None."""
        for offset, char in _top_level(text[opening:]):
            if offset and char in ")]}":
                return opening + offset
        return None

    @staticmethod
    def _split_pipe(text):
        """'a|b' or '[a, b]' -> ['a', 'b']"""
        text = text.strip()
        if text.startswith("[") and text.endswith("]"):
            return _split_arguments(text[1:-1])
        cuts = [-1] + [i for i, c in _top_level(text) if c == "|"] + [len(text)]
        return [text[a + 1:b].strip() for a, b in zip(cuts, cuts[1:])]

    @staticmethod
    def _bare(text):
        """'<None>' -> 'None', 'this' stays 'this'."""
        text = text.strip()
        return text[1:-1].strip() if text.startswith("<") and text.endswith(">") else text

    def _options(self, parts, allowed):
        options = {}
        for part in parts:
            equals = _find_assignment(part)
            if equals == -1:
                self._fail(f"expected key=value, got {part!r}")
            key = part[:equals].strip()
            if key not in allowed:
                self._fail(f"unknown option {key!r}")
            options[key] = self._bare(part[equals + 1:])
        return options

    def _words(self, text):
        words = []
        for word in self._split_pipe(text):
            if word[:1] in ("'", '"'):
                word = ast.literal_eval(word)
            if not word:
                self._fail("empty keyword")
            words.append(word)
        return words

    def _element(self, opening, body):
        head, _, rest = body.partition(":")
        head, rest = head.strip(), rest.strip()

        if opening == "{":
            if not _IDENTIFIER.fullmatch(head):
                self._fail(f"bad argument name {head!r}")
            options = self._options(_split_arguments(rest), {"default", "datatype"})
            return SyntaxElement("arg", head, **options)

        kind = self._bare(head)
        kind = self._ALIASES.get(kind, kind)
        if kind not in self._KINDS:
            self._fail(f"unknown tag [{head}]")

        if kind == "kw":
            return SyntaxElement(kind, words=self._words(rest))
        parts = _split_arguments(rest)
        if kind == "block":
            text = parts[0] if parts else "0"
            text = text.split("=", 1)[-1].strip()
            if len(parts) > 1 or not text.isdigit():
                self._fail("a block takes one number: [<block>: 0]")
            return SyntaxElement(kind, index=int(text))
        if kind == "rcsk":
            if not parts:
                self._fail("[rcsk] needs a keyword name")
            options = self._options(parts[1:], {"value"})
            return SyntaxElement(kind, names=self._words(parts[0]),
                                 value=options.get("value", "False") == "True")
        if kind == "branch":
            if not parts or not parts[0].startswith("kw:"):
                self._fail("use [<branch>: kw: ..., run=this]")
            options = self._options(parts[1:], {"run"})
            return SyntaxElement(kind, words=self._words(parts[0][3:]),
                                 run=options.get("run", "this"))
        if kind == "object":
            options = self._options(parts, {"required"})
            required = options.get("required", "any")
            return SyntaxElement(kind, required=[self._bare(r) for r in self._split_pipe(required)])
        if kind == "callable":
            options = self._options(parts, {"isolated", "arguments"})
            names = options.get("arguments", "[]")
            names = _split_arguments(names[1:-1])
            if not all(_IDENTIFIER.fullmatch(n) for n in names):
                self._fail("callable arguments must be names")
            return SyntaxElement(kind, arguments=names,
                                 isolated=options.get("isolated", "False") == "True")
        if parts:
            self._fail(f"[{head}] takes no options")
        return SyntaxElement(kind)

    def _nest(self, flat):
        """Pair up block tags by index and move what is between them inside."""
        root, opened, seen = [], [], set()
        for element in flat:
            target = opened[-1].children if opened else root
            if element.kind != "block":
                target.append(element)
                continue
            index = element.options["index"]
            if opened and opened[-1].options["index"] == index:
                opened.pop()
            elif index in seen:
                self._fail(f"block {index} is reused or crosses another block")
            else:
                seen.add(index)
                target.append(element)
                opened.append(element)
        if opened:
            self._fail(f"block {opened[-1].options['index']} is never closed")
        return root

    def _check_boundaries(self, elements):
        """A free-text piece needs something after it that shows where it stops."""
        elements = [e for e in elements if e.kind not in ("csk", "callable", "rcsk")]
        for element, following in zip(elements, elements[1:]):
            if (element.kind in self._CAPTURES - {"arg"}
                    and following.kind not in ("kw", "assignment", "block", "branch")):
                self._fail(f"cannot tell where [{element.kind}] ends before [{following.kind}]")
        for element in elements:
            if element.kind == "block":
                self._check_boundaries(element.children)

    # ------------------------------------------------ fitting program source

    def match(self, node, text, veyl=None, start=0):
        """
        node: the SSKNode that owns this structure (internal arguments, stack).
        text: the program from right after the SSE headers to the end.
        """
        result = SSEMatch(veyl, start)
        state = {"positional": list(node.args), "named": dict(node.kwargs)}
        position = self._match(self.elements, text, 0, node, veyl, result, state)
        if state["positional"] or state["named"]:
            left = state["positional"] + list(state["named"])
            raise SSESyntaxError(f"<{self.name}> got unexpected arguments: {left}")
        if text[position:].split("\n", 1)[0].strip():
            raise SSESyntaxError(f"<{self.name}> has unexpected text after the structure")
        result.end = start + text[:position].count("\n")
        return result

    def _internal(self, state, name):
        """Raw internal argument for `name`, or None."""
        if name in state["named"]:
            return state["named"].pop(name)
        return state["positional"].pop(0) if state["positional"] else None

    @staticmethod
    def _skip_space(text, position):
        while position < len(text) and text[position].isspace():
            position += 1
        return position

    @staticmethod
    def _word_at(text, position, words):
        for word in sorted(words, key=len, reverse=True):
            end = position + len(word)
            if not text.startswith(word, position):
                continue
            if (word[-1].isalnum() or word[-1] == "_") and re.match(r"\w", text[end:end + 1]):
                continue
            return word
        return None

    @staticmethod
    def _is_expression(text, veyl):
        if veyl is not None:
            return bool(veyl.is_expression(text))
        try:
            ast.parse(text, mode="eval")
            return True
        except SyntaxError:
            return False

    def _capture(self, element, following, text, position, veyl):
        """Read free text until the next element can start."""
        rest = text[position:]
        kind = following.kind if following else None
        for offset, char in _top_level(rest):
            here = rest[:offset].strip()
            if kind == "block" and char == "{":
                # skip a '{' that is part of the expression, e.g. `x == {..}`
                if element.kind == "any" or not here or self._is_expression(here, veyl):
                    return here, position + offset
            elif kind == "assignment" and char == "=":
                if _find_assignment(rest[:offset + 2]) == offset:
                    return here, position + offset
            elif kind in ("kw", "branch"):
                previous = rest[offset - 1:offset]
                starts = not (char.isalnum() and (previous.isalnum() or previous == "_"))
                if starts and self._word_at(rest, offset, following.options["words"]):
                    return here, position + offset
            if char == "\n" and here and kind != "block":
                return here, position + offset
        return rest.strip(), len(text)

    def _match(self, elements, text, position, node, veyl, result, state):
        for number, element in enumerate(elements):
            kind, options = element.kind, element.options
            following = next((e for e in elements[number + 1:]
                              if e.kind not in ("csk", "callable", "rcsk")), None)

            if kind == "csk":
                continue
            if kind == "callable":
                result.callable = (options["arguments"], options["isolated"])
                continue
            if kind == "rcsk":
                self._match_rcsk(element, node, result, state)
                continue
            if kind == "arg":
                raw = self._internal(state, element.name)
                if raw is None:
                    here = self._skip_space(text, position)
                    # a default never reaches onto the following lines
                    if "\n" not in text[position:here]:
                        raw, position = self._capture(element, following, text, here, veyl)
                result.add(element.name, self._argument(element, raw, veyl), raw)
                continue

            position = self._skip_space(text, position)

            if kind == "branch":
                word = self._word_at(text, position, options["words"])
                if word is None:
                    return position             # the whole branch is optional
                result.branch, result.branch_run = word, options["run"]
                before = set(result.blocks)
                position = self._match(elements[number + 1:], text, position + len(word),
                                       node, veyl, result, state)
                result.branch_blocks = sorted(set(result.blocks) - before)
                return position
            if kind == "kw":
                word = self._word_at(text, position, options["words"])
                if word is None:
                    raise SSESyntaxError(f"<{self.name}> expected {' or '.join(options['words'])}")
                result.add("kw", word, word)
                position += len(word)
            elif kind == "assignment":
                if text[position:position + 1] != "=" or text[position:position + 2] == "==":
                    raise SSESyntaxError(f"<{self.name}> expected '='")
                position += 1
            elif kind == "variable":
                found = _IDENTIFIER.match(text, position)
                if not found:
                    raise SSESyntaxError(f"<{self.name}> expected a variable name")
                ref = VariableRef(found.group(), veyl)
                assigned = following is not None and following.kind == "assignment"
                if veyl is not None and not ref.exists and not assigned:
                    raise SSESyntaxError(f"<{self.name}> unknown variable '{ref.name}'")
                result.add("variable", ref, ref.name)
                position = found.end()
            elif kind == "block":
                position = self._match_block(element, text, position, node, veyl, result, state)
            else:
                raw, position = self._capture(element, following, text, position, veyl)
                result.add(kind, self._value(element, raw, veyl), raw)
        return position

    def _match_block(self, element, text, position, node, veyl, result, state):
        index = element.options["index"]
        close = self._closing(text, position) if text[position:position + 1] == "{" else None
        if close is None or text[close] != "}":
            raise SSESyntaxError(f"<{self.name}> expected a {{ }} block")
        inner = text[position + 1:close]
        result.blocks[index] = [l.strip() for l in inner.split("\n") if l.strip()]
        result.block_lines[index] = result.start + text[:position].count("\n")

        if any(child.kind != "any" for child in element.children):
            # line numbers of nested blocks stay relative to the whole program
            end = self._match(element.children, text[:close], position + 1,
                              node, veyl, result, state)
            if text[end:close].strip():
                raise SSESyntaxError(f"<{self.name}> unexpected text inside block {index}")
        return close + 1

    def _match_rcsk(self, element, node, result, state):
        names = element.options["names"]
        if element.options["value"]:        # <csk: other>
            raw = self._internal(state, "rcsk")
            found = raw.strip("<>'\" ") if raw else None
        else:                               # <csk><other>
            stack = node.stack or []
            found = next((n.name for n in stack if n is not node and n.name in names), None)
        if found not in names or found not in KEYWORDS:
            how = "passed as an argument" if element.options["value"] else "stacked with it"
            raise SSESyntaxError(f"<{self.name}> needs {' or '.join(names)} {how}")
        result.add("rcsk", found, found)

    def _argument(self, element, raw, veyl):
        options = element.options
        if not raw:
            if "default" not in options:
                raise SSESyntaxError(f"<{self.name}> missing argument '{element.name}'")
            raw = options["default"]
        value = SSKNode.evaluate(raw, veyl)
        datatype = options.get("datatype", "any").strip("[]<>")
        allowed = self._split_pipe(datatype)
        # None is accepted only when it is the declared default
        if not (value is None and options.get("default") == "None") \
                and not self._is_type(value, allowed):
            raise SSESyntaxError(f"<{self.name}> '{element.name}' must be {datatype}")
        return value

    @staticmethod
    def _is_type(value, names):
        """Match by class name, including parent classes (so bool is also an int)."""
        return "any" in names or any(c.__name__ in names for c in type(value).__mro__)

    def _value(self, element, raw, veyl):
        kind = element.kind
        if kind == "any":
            return raw
        if not raw or not self._is_expression(raw, veyl):
            raise SSESyntaxError(f"<{self.name}> expected an expression, got {raw!r}")
        if kind == "expression" or veyl is None:
            return raw                      # [expression] stays a plain string
        value = veyl.eval(raw, {}, veyl.variables)
        if kind == "condition" and not isinstance(value, bool):
            raise SSESyntaxError(f"<{self.name}> condition is not a boolean: {raw}")
        if kind == "object" and not self._is_type(value, element.options["required"]):
            raise SSESyntaxError(
                f"<{self.name}> needs {' or '.join(element.options['required'])} object")
        return value


# ---------------------------------------------------------------- callable SSEs

# name -> SSECallable, filled when a structure with [<callable>] is executed
CALLABLES = {}
_GLOBAL_STORES = ("variables", "constants", "functions", "classes", "objects")


class SSECallable:
    def __init__(self, node, match):
        self.node = node
        self.match = match
        self.parameters, self.isolated = match.callable

    def __call__(self, veyl, *args):
        if len(args) != len(self.parameters):
            raise TypeError(f"{self.node.name}() takes {len(self.parameters)} "
                            f"arguments, got {len(args)}")
        # isolated: every global store is emptied; otherwise only variables change
        stores = _GLOBAL_STORES if self.isolated else ("variables",)
        saved = {s: getattr(veyl, s) for s in stores if hasattr(veyl, s)}
        for store, original in saved.items():
            temporary = original.copy()
            if self.isolated:
                temporary.clear()
            setattr(veyl, store, temporary)
        try:
            veyl.variables.update(zip(self.parameters, args))
            self.match.veyl = veyl
            return self.node.stack.apply(veyl, self.match)
        finally:
            local = veyl.variables
            for store, original in saved.items():
                setattr(veyl, store, original)
            if not self.isolated:
                # keep changes to globals, drop the parameters
                for name, value in local.items():
                    if name in saved["variables"] and name not in self.parameters:
                        saved["variables"][name] = value


def call_sse(call, veyl):
    """Run `name(arg, ...)` for a callable SSE. The interpreter must route calls here."""
    name, raw = _parse_call(call)
    if name not in CALLABLES:
        raise NameError(f"No callable SSE named '{name}'")
    return CALLABLES[name](veyl, *[SSKNode.evaluate(a, veyl) for a in raw])


# ---------------------------------------------------------------- SSE nodes

# name -> function(node, veyl, value)
KEYWORDS = {}
# name -> SSESyntax, for keywords registered with a structure string
SYNTAX = {}

def keyword(name, syntax=None):
    """
    Register the behaviour of an SSE keyword.

        @keyword("double")
        def _double(node, veyl, value):
            return value * 2

    value is the external value (value / variable / declaration forms),
    otherwise None. Return the new value. For statements and bodies,
    return False to skip them.

    syntax is an optional structure string (see SSESyntax). With it, value is
    an SSEMatch, the handler decides which blocks to run, and returning False
    takes the [<branch>] if one was written.
    """
    # parsed here, so a bad structure fails when the keyword is defined
    structure = None if syntax is None else SSESyntax(syntax, name)

    def decorator(function):
        KEYWORDS[name] = function
        if structure is None:
            SYNTAX.pop(name, None)
        else:
            SYNTAX[name] = structure
        return function
    return decorator


class SSKNode:
    """One SSE keyword and its internal arguments (stored as raw source)."""
    def __init__(self, name, args=None, kwargs=None):
        self.name = name
        self.args = args if args is not None else []
        self.kwargs = kwargs if kwargs is not None else {}
        self.stack = None

    @staticmethod
    def evaluate(raw, veyl=None):
        """Literal -> value, variable name -> its value, bare word -> string."""
        try:
            return ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            pass
        if veyl is None:
            return raw
        if _IDENTIFIER.fullmatch(raw):
            return veyl.variables.get(raw, raw)
        return veyl.eval(raw, {}, veyl.variables)

    def arg(self, position, default=None, veyl=None):
        if position >= len(self.args):
            return default
        return self.evaluate(self.args[position], veyl)

    def kwarg(self, name, default=None, veyl=None):
        if name not in self.kwargs:
            return default
        return self.evaluate(self.kwargs[name], veyl)

    def arguments(self, veyl=None):
        return ([self.evaluate(a, veyl) for a in self.args],
                {k: self.evaluate(v, veyl) for k, v in self.kwargs.items()})

    def run_body(self, veyl):
        """Run the custom body once. A handler may call this repeatedly."""
        body = self.stack.body
        if body:
            veyl.exec_block(veyl.prep_exec(body), self.stack.start)

    def apply(self, veyl, value=None):
        handler = KEYWORDS.get(self.name)
        return value if handler is None else handler(self, veyl, value)

    def __repr__(self):
        return f"SSKNode({self.name!r}, args={self.args}, kwargs={self.kwargs})"


class SSEStack:
    """Stacked SSEs sharing one external argument and body."""
    def __init__(self):
        self.nodes = []
        self.target = None     # left side of `target = <sse> value`
        self.external = ""
        self.kind = "none"     # none, value, variable, declaration, control, function, class, statement
        self.body = None
        self.start = self.end = 0

    def push(self, node):
        node.stack = self
        self.nodes.append(node)

    def __iter__(self):
        return iter(self.nodes)

    def __len__(self):
        return len(self.nodes)

    @property
    def handled(self):
        return any(node.name in KEYWORDS for node in self.nodes)

    def apply(self, veyl, value=None):
        """Apply the keywords, nearest to the external argument first."""
        for node in reversed(self.nodes):
            value = node.apply(veyl, value)
        return value

    def _allows(self, veyl):
        """For statements / bodies: False if any keyword vetoes."""
        return all(node.apply(veyl) is not False for node in reversed(self.nodes))

    def execute(self, veyl):
        index = veyl.cnt
        lines = veyl.Instructions

        owner = next((n for n in self.nodes if n.name in SYNTAX), None)
        if owner is not None:
            self._execute_syntax(veyl, owner)
            return

        if self.kind in ("control", "function", "class", "statement"):
            if not self._allows(veyl):
                self._skip(veyl)
                return
            # VEY reads blocks from the current line, so hide the SSE header from it
            original = lines[index]
            lines[index] = self.external
            try:
                veyl.execute_functions(self.external)
            finally:
                lines[index] = original
            return
            
        if self.kind == "value":
            self._execute_value(veyl)
        elif self.kind == "expression":
            value = veyl.eval(self.external, {}, veyl.variables)
            
        elif self.kind == "variable":
            name = self.external
            if name not in veyl.variables:
                veyl.error(18, name)
                return
            if self.handled:
                self._store(veyl, name, self.apply(veyl, veyl.variables[name]))
            if self.body is not None:
                self.nodes[0].run_body(veyl)
        elif self.kind == "declaration":
            veyl.execute_functions(self.external)
            left = self.external[:_find_assignment(self.external)].split()
            if self.handled and left and left[-1] in veyl.variables:
                name = left[-1]
                self._store(veyl, name, self.apply(veyl, veyl.variables[name]))
        elif self._allows(veyl):  # no external argument
            self.nodes[0].run_body(veyl)
        self._skip(veyl)

    def _execute_syntax(self, veyl, owner):
        """The leftmost keyword with a structure decides how the source is read."""
        lines = veyl.Instructions
        text = lines[self.start].strip()
        if self.target is not None:
            text = text[_find_assignment(text) + 1:].strip()
        while _SSE_START.match(text):
            _, text = _read_header(text)
        source = "\n".join([text] + list(lines[self.start + 1:]))
        structure = SYNTAX[owner.name]
        try:
            if structure.value_form != (self.target is not None):
                raise SSESyntaxError(f"<{owner.name}> wrong use of 'target = <{owner.name}>'")
            match = structure.match(owner, source, veyl, self.start)
        except SyntaxError as problem:
            veyl.error(1, f"{lines[self.start].strip()}  ({problem})")
            return

        self.end = match.end
        if match.callable is not None:
            CALLABLES[owner.name] = SSECallable(owner, match)
        else:
            # right to left: each keyword gets what the previous one returned
            value, owner_result = match, None
            for node in reversed(self.nodes):
                result = node.apply(veyl, value)
                if node is owner:
                    owner_result = result
                elif result is False:       # a partner keyword vetoes the stack
                    break
                if result is not None:      # None passes the value on unchanged
                    value = result
            if owner_result is False and match.branch is not None:
                self._take_branch(veyl, owner, match)
            if self.target is not None:
                self._store(veyl, self.target.split()[-1], value)
        self._skip(veyl)

    @staticmethod
    def _take_branch(veyl, owner, match):
        run = match.branch_run
        if run in ("this", owner.name):
            for index in match.branch_blocks:
                match.run(index)
        elif run in KEYWORDS:
            node = SSKNode(run)
            node.stack = owner.stack
            KEYWORDS[run](node, veyl, match)
        else:
            veyl.error(16101, run)

    def _execute_value(self, veyl):
        parts = self.target.split()
        name = parts[-1]
        if self.external:
            veyl.execute_functions(f"{self.target} = {self.external}")
            if any(veyl.Errors.values()) or not self.handled:
                return
            self._store(veyl, name, self.apply(veyl, veyl.variables[name]))
        else:
            self._store(veyl, self.target, self.apply(veyl))

    @staticmethod
    def _store(veyl, target, value):
        # goes through assign_variable so constants stay protected
        veyl.variables["__sse_value__"] = value
        try:
            veyl.assign_variable(f"{target} = __sse_value__", fromsystem=True)
            veyl.process_vars()
        finally:
            veyl.variables.pop("__sse_value__", None)
            veyl.constants.pop("__sse_value__", None)

    def _skip(self, veyl):
        """Move the program counter past the body."""
        veyl.og_c += self.end - self.start
        veyl.cnt = self.end

    def __repr__(self):
        return (f"SSEStack({self.nodes}, kind={self.kind!r}, target={self.target!r}, "
                f"external={self.external!r}, body={self.body})")


class _Accessor:
    def __init__(self, data, line):
        self.veyl = data.veyl
        self.line = line.strip()

    def __getattr__(self, name):
        veyl = self.__dict__.get("veyl")
        if veyl is None:
            raise AttributeError(name)
        return getattr(veyl, name)


# 1. class method names

class MethodSSE(_Accessor):
    # Maps a logical role to its literal reserved method name.
    SPECIAL_METHODS = {
        "constructor": "<const>",
    }

    @classmethod
    def name_for(cls, role):
        return cls.SPECIAL_METHODS.get(role)

    @classmethod
    def role_for(cls, name):
        for role, method_name in cls.SPECIAL_METHODS.items():
            if method_name == name:
                return role
        return None

    def parse(self):
        # Example: add(a, [b, c]) -> ("add", ["a", "[b, c]"])
        return _parse_call(self.line)
    
    def execute(self, value):
        pass


# 2. special system values

class ValueSSE(_Accessor):
    def parse(self):
        # These are variables and special values that is then returned here. They are constants, can't change value by program, but you can assign it to variables.'
        return _parse_call(self.line, sse=True)
    
    def execute(self, value):
        pass

# 3. special system syntax

class SyntaxSSE(_Accessor):
    def parse(self):
        veyl = self.veyl
        lines, index = veyl.Instructions, veyl.cnt
        if index >= len(lines) or lines[index].strip() != self.line:
            lines, index = None, 0
        try:
            stack = parse_sse(self.line, lines, index, veyl)
        except SyntaxError:
            veyl.error(1, self.line)
            return None
        if lines is not None:
            stack.execute(veyl)
        return stack
        
    def execute(self, stack):
        #SSEStack([SSKNode('log2', args=['debug'], kwargs={})], kind='control', target=None, external='if (x > 5) {', body=['output("big")'])
        """
        atributes:
            Stack: nodes, target, kind, external, body, start
            Node: name, args, kwargs, stack
        
        Rules for SSE keywords: They must return an object that other SSE can use as a reference or pointer for other SSEs
        these allows for hybrid stacking or adding effects of one SSE to another.
        """
        # Gets node, and values
        nodes = stack.nodes
        values = stack.external
        
        # executes per sse
        for sse in nodes:
            sse = sse.name
            if sse not in KEYWORDS:
                self.error(16101, sse)
                return None
            value = KEYWORDS[sse](sse, self.veyl, values)
        


# 4. Deep system accessor

class DeepSA(_Accessor):
    def parse(self):
        line = self.line
        pass
    
    def execute(self, value):
        pass

# 5. Library to Interpreter system accessor

class LibrarySSE(_Accessor):
    def __init__(self, data, line):
        super().__init__(data, line)
        self.commands = {}

    def parse(self):
        line = self.line[3:]
        if line.startswith("count"):
            return self.cnt
        elif line.startswith("variables"):
            return self.variables
        elif line.startswith("objects"):
            return self.objects
        elif line.startswith("datatypes"):
            return self.datatypes, self.dt_conversion
        elif line.startswith("function"):
            return self.functions
        elif line.startswith("classes"):
            return self.classes
        pass

    def execute(self, value):
        pass
        
#_______________________________________________________________________________________
# FOR SyntaxSSE

@keyword("test")
def _test(node, veyl, value):
    veyl.variables["NEW"] = value
    veyl.process_vars()
    return

