import re # for spliting characters or strings without striping it completly
import ast, _io
import operator
from typing import Any, Dict, Union, List, Tuple, Set
import os
import copy
import sys as system
import time
import threading
from pathlib import Path
#from tqdm import tqdm
from itertools import zip_longest

system.setrecursionlimit(7500)

# this fix circular imports
veylIO = None
if "VeylPL" not in system.path:
    system.path.append("VeylPL")
    libraries = None
    try:
        from built_in_libraries import libraries
    except ImportError as e:
        pass
try:
    from error import handle, VeylInternalSystemError
except ImportError as e:
    pass
try:
    import syntax_encloser
except ImportError as e:
    pass
try:
    import resolve_external
except ImportError as e:
    pass
try:
    import veylIO
except Exception as e:
    pass
try:
    from veylhelper import VeylHelper
except Exception as e:
    pass

from veylhelper import VeylHelper
import veylIO
import veyl_builtins

_ASSIGN_FASTPATH_EXCLUDE = (
    '/<', 'output', 'ignore', 'quit()', 'inherit ', '<debug>',
    'load', 'break', 'continue', 'while', 'return', 'global', 'if', 'else',
    'for', 'call ', 'public', 'private', 'try', 'catch', 'throw', 'import',
    'rename', 'delete', 'sync', 'desync', 'class', 'open',
)

_UNSAFE = (
    # execution
    "eval(",
    "exec(",
    "compile(",
    "__import__(",
    "breakpoint(",

    # filesystem
    "open(",
    "'os'",
    '"os"',
    "pathlib.",
    "shutil.",

    # subprocess / external processes
    "subprocess",
    "system(",
    "popen(",

    # dynamic attribute / reflection
    "getattr(",
    "setattr(",
    "delattr(",
    "vars(",
    "globals(",
    "locals(",
    "dir(",

    # Python internals
    "__builtins__",
    "__globals__",
    "__locals__",
    "__dict__",
    "__class__",
    "__bases__",
    "__subclasses__",
    "print("
)

# Define the safe operators you want to allow
allowed_operators: Dict[type, Any] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.Invert: operator.inv,
    ast.And: all,
    ast.Or: any,
}

class SafeEval(ast.NodeVisitor):
    def __init__(self, globals: Dict[str, Any] = None, locals: Dict[str, Any] = None) -> None:
        self.globals: Dict[str, Any] = globals or {}
        self.locals: Dict[str, Any] = locals or {}

    def visit(self, node: ast.AST, line = None) -> Any:
        if isinstance(node, ast.Expression):
            return self.visit(node.body)
        elif isinstance(node, ast.BinOp):
            left = self.visit(node.left)
            right = self.visit(node.right)
            return allowed_operators[type(node.op)](left, right)
        elif isinstance(node, ast.UnaryOp):
            operand = self.visit(node.operand)
            if isinstance(node.op, ast.UAdd):  # Unary positive
                return +operand
            elif isinstance(node.op, ast.USub):  # Unary negative
                return -operand
            return allowed_operators[type(node.op)](operand)
        elif isinstance(node, ast.Constant):  # For Python 3.8 and above
            return node.value
        elif isinstance(node, ast.Name):
            if node.id in self.locals:
                return self.locals[node.id]
            elif node.id in self.globals:
                return self.globals[node.id]
            raise NameError(f"Name `{node.id}` is not defined")
        elif isinstance(node, ast.BoolOp):
            values = [self.visit(value) for value in node.values]
            return allowed_operators[type(node.op)](values)
        elif isinstance(node, ast.Compare):
            left = self.visit(node.left)
            for operation, right in zip(node.ops, node.comparators):
                right = self.visit(right)
                if isinstance(operation, ast.Eq):
                    if left != right:
                        return False
                elif isinstance(operation, ast.NotEq):
                    if left == right:
                        return False
                elif isinstance(operation, ast.Lt):
                    if not left < right:
                        return False
                elif isinstance(operation, ast.LtE):
                    if not left <= right:
                        return False
                elif isinstance(operation, ast.Gt):
                    if not left > right:
                        return False
                elif isinstance(operation, ast.GtE):
                    if not left >= right:
                        return False
                elif isinstance(operation, ast.In):
                    if left not in right:
                        return False
                elif isinstance(operation, ast.NotIn):
                    if left in right:
                        return False
                left = right
            return True
        elif isinstance(node, ast.List):
            return [self.visit(elt) for elt in node.elts]
        elif isinstance(node, ast.Tuple):
            return tuple(self.visit(elt) for elt in node.elts)
        elif isinstance(node, ast.Set):
            return {self.visit(elt) for elt in node.elts}
        elif isinstance(node, ast.Dict):
            return {self.visit(key): self.visit(value) for key, value in zip(node.keys, node.values)}
        elif isinstance(node, ast.Subscript):  # Handling list/tuple indexing
            container = self.visit(node.value)
            index = self.visit(node.slice)
            if isinstance(container, (list, tuple, Array, Vector)) and isinstance(index, int) or isinstance(container, (dict, HashMap)) and isinstance(index, (int, str)):
                return container[index]
            raise ValueError(f"INDEX `{index}` `{container}` Invalid indexing: {ast.dump(node)} line `{line}`")
        elif isinstance(node, ast.Index):  # For subscript index
            return self.visit(node.value)
        else:
            raise ValueError(f"Unsupported operation: {ast.dump(node)} line {line}")

def _type_name(t):
    """Readable name of a datatype or of an ElementSpec / ContainerSpec."""
    return t.describe() if hasattr(t, "describe") else t.__name__

# `start:end` inside an element range.  start: `.` (index 0), `:` (continue where the
# previous range stopped) or an index.  end: `*` (end of the container) or an index (exclusive)
_RANGE_BODY = re.compile(r"(\.|:|\d+)\s*:\s*(\*|\d+)")

class ElementSpec:
    """
    Positional element-type rules shared by Vector and Array.

    Veyl:
        int * vector a = [...]                    every element is an int
        int * str * vector a = [...]              every element is an int or a str
        int [.:5] str [::10] vector a = [...]     indexes 0-4 are int, 5-9 are str

    A segment is (types, start, end).  `end` is exclusive, None means `*` (end of the container).
    Indexes that no segment covers are rejected.
    """
    __slots__ = ("segments",)

    def __init__(self, segments):
        self.segments = segments

    @classmethod
    def uniform(cls, types):
        return cls([(tuple(types), 0, None)])

    @property
    def is_uniform(self):
        return len(self.segments) == 1 and self.segments[0][1] == 0 and self.segments[0][2] is None

    def types_at(self, index):
        for types, start, end in self.segments:
            if index >= start and (end is None or index < end):
                return types
        return ()

    def accepts(self, index, value):
        return any(t is ANY or isinstance(value, t) for t in self.types_at(index))

    def check(self, label, index, value):
        if self.accepts(index, value):
            return
        types = self.types_at(index)
        where = "" if self.is_uniform else f" at index {index}"
        if not types:
            raise TypeError(f"{label} has no element type assigned{where}")
        raise TypeError(
            f"{label} expects `{' | '.join(t.__name__ for t in types)}`{where}, "
            f"but got `{type(value).__name__}`"
        )

    def describe(self):
        def names(types):
            return " | ".join(t.__name__ for t in types)
        if self.is_uniform:
            return names(self.segments[0][0])
        return " ".join(
            f"{names(t)}[{s}:{'*' if e is None else e}]" for t, s, e in self.segments
        )

class ContainerSpec:
    """
    A typed vector / array used as a hash map value type.

    Veyl:
        map <key: str, value: int * vector> scores = {"a": [1, 2], "b": [3]}
    """
    __slots__ = ("container", "elements")

    def __init__(self, container, elements):
        self.container = container
        self.elements = elements

    def build(self, values):
        return self.container(self.elements, values)

    def describe(self):
        return f"{self.elements.describe()} * {self.container.__name__.lower()}"

class _SpecSeq:
    """Shared element checking for Vector and Array."""
    _label = "Sequence"

    def _init_spec(self, datatype):
        # `datatype` is a plain type (old `vector int * x` form) or an ElementSpec
        self.spec = datatype if isinstance(datatype, ElementSpec) else ElementSpec.uniform((datatype,))
        self.datatype = datatype

    def _check_type(self, value, index=None):
        self.spec.check(self._label, len(self._data) if index is None else index, value)

    def _validate(self, items):
        for i, v in enumerate(items):
            self.spec.check(self._label, i, v)

    def _mutate(self, change):
        # with positional ranges, inserting/removing shifts later elements into other ranges,
        # so the whole result is re-validated before it replaces the data
        candidate = list(self._data)
        result = change(candidate)
        self._validate(candidate)
        self._data = candidate
        return result

    def __setitem__(self, index, value):
        if self.spec.is_uniform:
            self._check_type(value)
            self._data[index] = value
            return
        def change(c):
            c[index] = value
        self._mutate(change)

class Vector(_SpecSeq):
    """
    Dynamic sequence with strictly typed elements.

    Veyl:
        int * vector nums = [1, 2, 3]
        int * str * vector mixed = [1, "a", 2]
        int [.:5] str [::10] vector ranged = [...]

    - Size can change
    - Every element must match the element type(s) assigned to its index
    """
    _label = "Vector"

    def __init__(self, datatype, values=None):
        self._init_spec(datatype)
        self._data = []

        if values is not None:
            items = list(values)
            self._validate(items)
            self._data = items

    def append(self, value):
        self._check_type(value)
        self._data.append(value)

    def extend(self, values):
        items = list(values)
        self._mutate(lambda c: c.extend(items))  # all or nothing

    def insert(self, index, value):
        if self.spec.is_uniform:
            self._check_type(value)
            self._data.insert(index, value)
            return
        self._mutate(lambda c: c.insert(index, value))

    def pop(self, index=-1):
        if self.spec.is_uniform:
            return self._data.pop(index)
        return self._mutate(lambda c: c.pop(index))

    def remove(self, value):
        if self.spec.is_uniform:
            self._data.remove(value)
            return
        self._mutate(lambda c: c.remove(value))

    def clear(self):
        self._data.clear()

    def __getitem__(self, index):
        return self._data[index]

    def __delitem__(self, index):
        if self.spec.is_uniform:
            del self._data[index]
            return
        def change(c):
            del c[index]
        self._mutate(change)

    def __len__(self):
        return len(self._data)

    def __iter__(self):
        return iter(self._data)

    def __contains__(self, value):
        return value in self._data

    def __repr__(self):
        return repr(self._data)

    def __str__(self):
        return str(self._data)

    def __type__(self):
        return 'vector'

class Array(_SpecSeq):
    """
    Fixed-size sequence with strictly typed elements.

    Veyl:
        int * array nums = [1, 2, 3]
        int [.:2] str [::*] array ranged = [1, 2, "a", "b"]

    - Size cannot change
    - Elements can change
    - Every element must match the element type(s) assigned to its index
    """
    _label = "Array"

    def __init__(self, datatype, values):
        self._init_spec(datatype)
        self._data = list(values)
        self._validate(self._data)

    def __getitem__(self, index):
        return self._data[index]

    def __len__(self):
        return len(self._data)

    def __iter__(self):
        return iter(self._data)

    def __contains__(self, value):
        return value in self._data

    def __repr__(self):
        return repr(self._data)

    def __str__(self):
        return str(self._data)

    def __type__(self):
        return 'array'

class HashMap:
    """
    Fixed-size typed hash map.
    keys and values have an assigned datatype

    Veyl:
        map <key: str, value: int> score = {"a": 50, "b": 75, "c": 90}
        map <key: str, value: int * vector> lists = {"a": [1, 2], "b": [3]}

    Keys cannot be added or removed.
    Values can be changed, but must preserve their datatype.
    A value type can be a typed vector / array (ContainerSpec), in which case
    list / tuple values are converted into it and every element is checked.
    """

    def __init__(self, key_type, value_type, vey, values=None):
        self.key_type = key_type
        self.value_type = value_type
        self._data = {}
        self._vey = vey
        self.initializing = False

        if values is not None:
            self.initializing = True
            for key, value in values.items():
                self[key] = value
            self.initializing = False
        self._length = len(self)

    def _check_key(self, key, fromsetitem=False):
        if self.key_type is ANY:
            return True
        if not self.initializing and fromsetitem and key not in self._data:
            self._vey.error(118, self._vey.Instructions[self._vey.cnt])
            return False
        if not isinstance(key, self.key_type):
            raise TypeError(
                f"hash map key must be {_type_name(self.key_type)}, "
                f"got {type(key).__name__}"
            )
        return True

    def _check_value(self, value):
        """Validates `value` and returns what should actually be stored."""
        if self.value_type is ANY:
            return value
        if isinstance(self.value_type, ContainerSpec):
            if isinstance(value, (list, tuple, Vector, Array)):
                return self.value_type.build(value)
            raise TypeError(
                f"hash map value must be {_type_name(self.value_type)}, "
                f"got {type(value).__name__}"
            )
        if not isinstance(value, self.value_type):
            raise TypeError(
                f"hash map value must be {_type_name(self.value_type)}, "
                f"got {type(value).__name__}"
            )
        return value

    def __setitem__(self, key, value):
        if not self._check_key(key, fromsetitem=True):
            return
        value = self._check_value(value)
        self._data[key] = value
        if not self.initializing and len(self) != self._length:
            self._vey.error(118, key)
            del self._data[key]
            return

    def __getitem__(self, key):
        self._check_key(key)
        return self._data[key]

    def __delitem__(self, key):
        self._vey.error(118, key)
        return

    def __iter__(self):
        return iter(self._data)

    def __contains__(self, key):
        return key in self._data

    def __len__(self):
        return len(self._data)

    def keys(self):
        return self._data.keys()

    def values(self):
        return self._data.values()

    def items(self):
        return self._data.items()
    
    def get(self, target, exception=None):
        return self._data.get(target, exception)

    def __repr__(self):
        return repr(self._data)

    def __str__(self):
        return str(self._data)

    def __type__(self):
        return 'hash map'

class KwArg:
    """A keyword argument (`name=value`) found in a function call, resolved when the call binds its parameters."""
    __slots__ = ("name", "value")
    def __init__(self, name, value):
        self.name = name
        self.value = value
    def __repr__(self):
        return f"{self.name}={self.value!r}"

# attributes of the interpreter that belong to "one running function" (its scope, its program counter,
# its loop / if / match flags and the stacks it pushes onto). A generator owns its own copy of them;
# they are swapped in when it is resumed and swapped out again when it yields or finishes.
_GEN_STATE = (
    "variables", "original_var", "global_scope", "return_type",
    "cnt", "og_c", "Instructions",
    "in_func", "func_name", "og_fname", "is_priv", "is_pub",
    "traceback", "cache",
    "in_if", "condition", "if_executed", "if_stack",
    "breaking", "continuing", "loop_stack", "exec_fl",
    "match", "match_value", "match_condition", "og_match", "case_fall_through",
    "is_return", "return_val", "evals", "in_class",
)

_DEF_RE = re.compile(r'^(?:(?:public|private|protected|static)\s+)*(?:<?[\w<>]+>?\s+)?func\s')
_CLASS_RE = re.compile(r'^(?:(?:public|private|protected)\s+)*class\s')

class VeyGenerator:
    """
    Object returned when a function that contains `yield` is called.

    The function body runs on its own (parked) Python thread, so everything - the program counter,
    the local variables and any loops / ifs the `yield` sits inside - is kept exactly where it was
    when it yielded. Only one thread ever runs at a time: `next()` hands control to the generator
    thread and waits until it yields or finishes (see VEY.generator_next).
    """
    def __init__(self, vey, name, args, infunc, state):
        self.vey = vey
        self.name = name
        self.args = args
        self.infunc = infunc
        self.state = state            # saved interpreter state of the generator while it is not running
        self.thread = None
        self.running = False
        self.done = False
        self.value = None             # the value handed out by the latest yield
        self.return_value = None      # value of a `return` inside the generator (if any)
        self.exc = None               # python exception raised inside the generator thread
        self.attempt_delta = 0        # try-depth the generator is currently suspended inside of
        self._to_gen = threading.Semaphore(0)
        self._to_caller = threading.Semaphore(0)

    def __iter__(self):
        return self

    def __next__(self):
        value, ok = self.vey.generator_next(self)
        if not ok:
            raise StopIteration
        return value

    def __deepcopy__(self, memo):
        return self  # a generator is a reference object, copies of scopes share it

    def __copy__(self):
        return self

    def __repr__(self):
        return f"<veyl-generator: {self.name}>"

    __str__ = __repr__

    def __type__(self):
        return 'generator'

    def _main(self):
        try:
            self.vey.run_functions(self.name, self.args, self.infunc, _gen_run=True)
            if self.vey.is_return:
                self.return_value = self.vey.return_val
        except BaseException as e:  # handed back to the caller thread, see generator_next
            self.exc = e
        finally:
            self.done = True
            self._to_caller.release()

    def _spawn(self):
        # the interpreter recurses deeply, so give generator threads a big stack when the OS allows it
        for size in (64 * 1024 * 1024, 16 * 1024 * 1024, 0):
            old = None
            try:
                old = threading.stack_size(size)
            except (ValueError, RuntimeError):
                pass
            try:
                t = threading.Thread(target=self._main, daemon=True, name=f"veyl-gen-{self.name}")
                t.start()
                return t
            except RuntimeError:
                continue
            finally:
                if old is not None:
                    try:
                        threading.stack_size(old)
                    except (ValueError, RuntimeError):
                        pass
        raise RuntimeError("could not start a thread for generator")

    def resume(self):
        """Runs the generator until its next yield / its end. Called with the generator's state installed."""
        if self.thread is None:
            self.thread = self._spawn()
        else:
            self._to_gen.release()
        try:
            self._to_caller.acquire()
        except BaseException:
            self._to_caller.acquire()  # let the generator park before the caller's state goes back
            raise

    def suspend(self, value):
        """Called by the generator thread itself (yield): hands `value` over and parks until resumed."""
        self.value = value
        self._to_caller.release()
        self._to_gen.acquire()

class ANY:
    pass # this just marks the datatype for <any> SSE
class Predefined:
    pass # makes an predefined variable.
class VeyFunction:
    pass
class VeyClass:
    pass

class VEY:
    """
    Veyl Programming Language
    VEY is the entry class for the entire interpreter, it holds
    the tokenizer, parser, evaluators, helper functions for easier tokenization, and its built ins.
    Veyl is an expiremental language (Under development and should be used only for simple applications)
    You may still experience bug, but expect there to be bugs as handling programs like these are hard to manage.
    INSTANTIATING EXAMPLE:
        from veyl import VEY
        
        instruction = r"output('Hello, World')"
        vey = VEY()
        vey.execute() # Execution starts
        
    MAIN SYNTAX:
        - Code blocks are defined with curly brackets { }
        example:
            [keyword] {
                ...
            }
            [keyword] 
            {
                ...
            }
        - Comments are defined with /< and docstrings/multilined comments are defined
        - Variables can be defined with either no assigned datatype (defaults to any), or with an a datatype
        example:
            variable = "Hello"
                defaults to string
            variable = 10
                defaults to int
            int variable = 100
            str variables = "Hello, world!"
            list variables = [1, 2, 3]
        - White spaces are ignored
    Keywords:
        - pass
        - if ([condition])
            { body }
        - else if ([condition])
            { body }
        - while ([condition])
            { body }
        - for [variables] in [iterable]
            { body }
        - public [optional: datatype] func [name]([parameter])
            { body }
            parameters can have default values: `[optional: datatype] [name]=[value]`
            `[name]=...` is a placeholder default (the parameter becomes None when no value is given)
            parameters with defaults must come after the ones without
            can be used either in a class (affects if it's either a class method)
            or can be used in normal function definitions (affects scope vision to anywhere in the program, including the program as modular imports)
        - private [optional: datatype] func [name]([parameter])
            { body }
            can be used either in a class (affects that it is not a class method but only accessible inside the class)
            or can be used in normal function definitions (affects scope vision limited to the current scope and before it, including the program as modular imports, which it would be unidentified in the program)
        - class [name]([optional: inherit_class])
            { body }
        - try
            { body }
        - catch [Error name]
            { body }
          (a try can be followed by several catch blocks, the first one matching the error runs)
        - inherit [method_name][parameters] from [inherit_class]
        - load [iter_variable][key_or_index] = [value]
        - break
        - continue
        - import [module]
        - import [module] get [name]
        - sync [host] [mode] with [variables]
        - desync [variable] from [host]
        - delete [variable][optional: key_or_index]
        - rename [name] as [new_name]
        - throw [Error name] ([output])
        - yield [value] (makes the function a generator, resume it with next([generator]))
        - const [name] = value
        - new [name] = value
        - open [file] [mode] as [name]
    
    """
    def __init__(self,
        instructions, special_library={},
        force_raise=False, path=None,
        file="module", extension=".vey",
        config=None, isexternal=False,
        io=True, cli_config=None
        ):
        # nplibs holds dictionaries like this
        # "lib_name": module_class,
        # where module_class is the class object of that library
        
        # CONFIGURATIONS
        self.version = "1.1.0" # current version
        self.version_info = {
            "major": 1,
            "minor": 1,
            "micro": 0,
            "level": "final",
            "serial": 0
        }
        self.cli_version = "1.0.0"
        self.required_py_version = ">=3.9.0"
        self.program_version = "1.0.0" # your programs choice
        
        self.path = Path.cwd() if path is None else path # current program directory
        self.file_name = file # name of file
        self.file_extension = extension # file extension of the file
        self.run = True # Runtime flag
        self.cause_raise = force_raise
        self.system_io = io
        
        # LIBRARIES
        self.nplibs = special_library
        self.libraries = ["math", "time", "random", "smart", "sys", "files", "os", "debug", "string", "numtools", "algokit"] # libraries, these are built ins
        new_lib = []
        for l in list(special_library.keys()):
            if not l in self.libraries:
                new_lib.append(l)
        self.libraries.extend(new_lib)
        self.library = [] # library names will be appended here once they are imported
        self.nplibs_acc = {key: False for key in self.nplibs.keys()}
        self.py_modules = {}
        self.has_dependencies = {}
        
        # FOR LIBRARIES
        self.debug = False
        self.adv_debug = False
        self.debug_wait = 0
        self.adv_debug_wait = 0
        
        # IMPORTANTS
        if isinstance(instructions, (list, tuple)):
            new_inst = ""
            for c in instructions:
                new_inst += c + "\n"
            instructions = new_inst
        self.Instructions = self.build_instructions(instructions) # main instruction line gets split line by line
        self.full_instructions = self.Instructions # Original constant instructions of self.Instructions
        self.raw_instructions = instructions # Untouched raw instruction line
        self.variables = {} # all the variables are stored here, both user defined and system variables
        self.user_variables = {} # all user declared variables are loaded here
        self.sys_variables = {} # all SSE Value Variables are loaded here
        self.cnt = 0 # the main pointer to the line of code
        self.gen_stack = [] # generators that are currently running (innermost last)
        self.traceback = {"<module>": self.cnt} # the traceback, tracing back to where errors originate
        self.classes = {} # name: {methods: {method name: same as funcs}, variables: {name: value}, inheritence: [class name]
        self.og_c = 0 # the count, but the count where the pointer is pointingj at, and not changed by any parsing actions
        self.return_val = None # return value
        self.return_type = [] # return type stack (LIFO); depth is kept in sync with self.in_func
        self.output = {
            "<main>": [], # used for cache
        }
        self.match_value = None
        
        # EVALUATIONS / CONSTANTS
        self.bif = ["num", "input", "eval", "exec", "length", "sort", "min", "mean", "max", "median", "mode", "sum", "range", "call", "reverse", "type", "format",
            "zip", "dict", "map", "isinstance", "check", "open", "find", "id", "repr", "next"
        ] # for eval to: know if the expression they are evaluating has the languages codes
        self._temp_count = 0 # names the temporary values used by veyl_builtins
        self.pbi = ["output", "quit", "exec", "help"
        ] # this one is for plain built in functions
        self.forbiden_chars = [" ", "'", '"', "(", ")", "[", "]", "{", "}", "~", "`", "@", "*", "+", "<", ">", "%", "#", "!", "?", ",", ":", ";", "/"] # characters forbiden to non string names
        self.datatypes = ["<any>", "int", "str", "float", "bool", "list", "tuple", "vector", "array", "map", "set", "frozenset", "void"] # use for keywords
        self.instant_ops = ["+=", "-=", "**=", "*=", "//=", "/=", "%="]
        self.dt_conversion = {
            "int": int,
            "str": str,
            "float": float,
            "bool": bool,
            "list": list,
            "tuple": tuple,
            "vector": Vector,
            "array": Array,
            "map": HashMap,
            "set": set,
            "frozenset": frozenset,
            "<any>": ANY
        }
        
        # IDENTIFIERS
        self.current_func = "" # current function
        self.og_fname = "" # contains original function scope name or past name
        self.func_name = "" # name of current function it's inside
        
        # FLAGS
        self.if_stack = [] # one frame per if/else if/else branch that is currently running: {"in_if", "condition", "if_executed"}. Pushed right before a branch body runs and popped right after, so a nested if/else chain inside the body can't overwrite the flags of the chain it lives in
        self.in_if = False # inside an if statement
        self.if_executed = False # if an if statement is executed with the conditions being true, turns True
        self.condition = False # for the if, else if statement, turns true once their condition is also true
        self.attempt = 0 # for try-except, but in this language is try-catch, once attempting to execute a code, all errors wont print out a trace back, instead it gets catch if it matches with the error name of the catch block
        # NOTE: this is a depth COUNTER, not a bool. try increments it, its matching catch
        # decrements it. That way nested try/catch blocks don't stomp on each other's state -
        # an inner catch finishing only brings the count down by one, instead of forcing it
        # straight to False/0 and breaking an outer try that's still "in progress".
        # 0 is falsy and any positive int is truthy, so every existing `if self.attempt` /
        # `if not self.attempt` check elsewhere keeps working exactly as before.
        self.pending_error = None # the first error a try block swallowed, kept so it can still be reported in the standard format if no catch handles it
        self.catch_handled = False # True once one catch block of the current try has run, so the remaining sibling catch blocks in the chain are skipped
        self.in_class = [None, False, None, False, False] # if the program is currently in a code, first index stores the name of the class, the second shows True if they are in a class, third is what class objecf it is (None if it's inside a class) else False, fourth is if it is an static method or not
        self.evals = False # if it's currently evaluating something
        self.is_return = False # for return
        self.eval_deb = False # for debug
        self.is_priv = False # private func
        self.is_pub = False # public func, both will be false if they are not inside one
        self.match = False
        self.match_condition = False
        self.og_match = False
        self.case_fall_through = False
        
        # COUNTERS / STACKS
        self.in_smth = 1 # i forgot what this does
        self.in_block = 0 # while exiting or skipping some if and else if statement, this turns true if it's inside a code block (code blocks startimg with { and ends with })
        self.exec_fl = 0 # if it's currently executing a loop (for loop or while loops)
        self.in_func = 0 # if it's currently inside a function
        self.recursion_limit = 2000 # veyl recursion limit
        self.breaking = 0 # a stack counter that goes up for every loop that has been created, force breaks out of a loop
        self.continuing = 0 # a stack counter that goes up for every loop that has been created, continues the loop, skiping the iteration turn
        self.loop_stack = 0 # goes up for every while/for loops.
        
        # METADATA'S
        self.functions = {} # where all the functions get stored, their entire code blocks, starting line, ending line, local variables, and arguments
        self.class_callers = {} # variable to object access
        self.global_var = {} # Every variables
        self.library_name = {} # where renamed library or current library names are stored
        self.name_library = {} # Vice versa
        self.sync_variables = {} # supports multiple syncronized variables instead of one
        self.func_scope = {} # contains the variables and other user defined values like functions and classes
        self.special = {} # for OOP, protected/static variables or attributes
        self.public = {} # public variables, this is permanentaly stored unless "private" intercepts it
        self.private_classes = {} # For future uses
        self.variable_info = {} # variable datatype, constant, and protected infos
        self.original_var = [] # original variable scope for each active function/method call
        # Names explicitly declared with `global` for each active function/method scope.
        # Only these names are allowed to write changes back to the caller scope.
        self.global_scope = []
        self.protected = {} # name: [state (public, private, class static), value]
        self.predefined_var = {} # name: type
        self.recursion_md = {}
        self.cache = {
            "eval": {}, # for evaluation (v1.0.3)
            "func": {}, # function cache (NONE)
            "class": {}, # class method cache (NONE)
            "cond": {}, # for conditions (v1.0.5)
        } # the cache, mostly use for memoization, func and classes still has no use for now
        self.objects = {} # for defined variables using class objects
        self.constants = {} # assign variable names if they are constant or not, becomes False if they are assigned
        self.return_cache = {} # return cache
        self._token_lookup_cache = {}  # caches ultimate_split's first-char buckets, keyed by the token list used
        self.Errors = { # all of the errors that will show up, if one of this is True, the whole code is stop and prints a trace back where the error originated,
            'SyntaxError': False,
            'IndexError': False,
            'RecursionError': False,
            'NameError': False,
            'ZeroDivisionError': False,
            'TypeError': False,
            'AttributeError': False,
            'KeyError': False,
            'MemoryError': False,
            'ValueError': False,
            'ModuleError': False,
            "AccessError": False,
            "LocalBoundError": False,
            'FileNotFoundError': False,
            "FileExistsError": False,
            "IsADirectoryError": False,
            "NotADirectoryError": False,
            "PermissionError": False,
            "OSError": False,
            "InternalError": False,
            
            'StopIterationError': False, # next() on a generator that has finished
            'GeneratorError': False,
            'QuitError': False # Use for quit(), doesn't throw an error message, but does stop the program without directly ending the main python program
        }
        
        # EXTRNAL CHANGES
        self.hastqdm = False
        self.pbar = None
        self._cli_config = cli_config
        if isinstance(cli_config, dict):
            for c in cli_config.keys():
                self.variables["<"+ c + ">"] = cli_config[c]
        self.external = {} # place holder
        self.external_call = {} # placeholder for holding callable objects
        self.is_external = isexternal
        self.external_config = config
        
        if isexternal:
            resolve = resolve_external.resolve(self, config)
            self.__dict__ = resolve.start().__dict__
        
        # System:
        self.sys_variables = {
            "<file>": self.file_name,
            "<variable>": self.variables,
            "<extension>": self.file_extension,
        }
        
        
    def build_instructions(self, source):
        """
        Builds self.Instructions with a strict 1-entry-per-source-line
        invariant (self.cnt / self.og_c / get_block() / traceback line
        numbers all depend on this). Blank lines, full-line comments, and
        lines fully swallowed by a multi-line docstring still get an entry -
        an empty-string placeholder - so nothing collapses. Inline
        docstrings that open AND close within one physical line are spliced
        out before the line is otherwise processed, so a line like
        `output(x) <"note"> throw Y("")` still yields exactly one
        instruction instead of fragmenting into two.
        """
        instructions = []
        lines = source.split("\n")
        i = 0
        in_docstring = False
        while i < len(lines):
            raw_line = lines[i]
            if not in_docstring:
                line, still_open = self._strip_inline_docstrings(raw_line)
                if still_open:
                    in_docstring = True
                new_inst = self.split_comment(line)
                if new_inst:
                    instructions.extend(new_inst)
                else:
                    instructions.append("")
                i += 1
                continue
            else:
                end = self._find_docstring_marker(raw_line, '">')
                if end == -1:
                    # still inside the docstring, whole line is discarded,
                    # but it still needs a placeholder entry
                    instructions.append("")
                    i += 1
                else:
                    in_docstring = False
                    lines[i] = raw_line[end + 2:]
                    continue
        return instructions

    def _strip_inline_docstrings(self, line):
        """
        Removes every docstring span (<" ... ">) that both opens and closes
        within this single physical line, splicing the surrounding code
        together - so an inline doc annotation never fragments one source
        line into multiple Instructions entries. Supports multiple such
        spans on the same line.
        If a docstring opens on this line without closing, everything from
        that opening marker onward is dropped (matching the existing
        multi-line docstring behavior) and (code_so_far, True) is returned
        so the caller switches into multi-line docstring consumption mode.
        """
        result = ""
        remainder = line
        while True:
            start = self._find_docstring_marker(remainder, '<"', respect_quotes=True)
            if start == -1:
                result += remainder
                return result, False
            before = remainder[:start]
            after = remainder[start + 2:]
            end = self._find_docstring_marker(after, '">')
            if end == -1:
                result += before
                return result, True
            result += before
            remainder = after[end + 2:]

    def _find_docstring_marker(self, line, marker, respect_quotes=False):
        """
        Finds the index of a 2-char marker ('<"' or '">') in line, or -1.
        respect_quotes=True skips matches that fall inside a real ' or "
        string literal - used when scanning ordinary code for the opening
        marker. Once inside a docstring body, matches are found literally
        (respect_quotes=False), since that text is discarded, not parsed.
        """
        in_string = None
        i = 0
        while i < len(line):
            ch = line[i]
            if respect_quotes:
                if in_string:
                    if ch == in_string:
                        in_string = None
                    i += 1
                    continue
                elif ch in ("'", '"'):
                    in_string = ch
                    i += 1
                    continue
            if line[i:i + len(marker)] == marker:
                return i
            i += 1
        return -1
    
    def split_comment(self, line):
        """
        Splits one line into [code] or [code, comment], where the comment
        keeps its leading '/<'. Ignores '/<' found inside string literals
        (same behavior as the rest of the parser).
        """
        parts = self.special_split(line, "/<", ("'", '"'), ("'", '"'), limit=1)
        if len(parts) == 1:
            return [line.strip()] if line.strip() else []
        code = parts[0].strip()
        return [code] if code else None
        
    def single_eval(self, expression, globals=None, locals=None):
        # evaluates one expression
        tree = ast.parse(expression.strip(), mode='eval')
        evaluator = SafeEval(globals, locals)
        self.evals = False
        return evaluator.visit(tree.body)
                        
    
    def eval(self, expression, globals={}, locals=None, arb=True, from_lib=False, from_exp=False, from_isinstance=False):
        self.evals = True # a flag to tell the parser that is just evaluating
        # externally injected built-ins (see resolve_external.py / the
        # `external` config class): a call to one of these names is
        # dispatched straight to the bound python callable/class, the same
        # way a native built in like `length(...)` would resolve, before
        # anything else touches the expression.
        if self.external_call:
            stripped = expression.strip()
            if "(" in stripped and stripped.endswith(")"):
                call_name = stripped.split("(", 1)[0].strip()
                if call_name in self.external_call:
                    raw_args = stripped[len(call_name) + 1:-1].strip()
                    if raw_args == "":
                        arg_values = []
                    else:
                        arg_exprs = self.special_split(raw_args, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                        arg_values = [self.eval(a.strip(), globals, locals) for a in arg_exprs]
                    self.evals = False
                    return self.external_call[call_name](*arg_values)
        if veyl_builtins.has_call(self, expression):
            ok, value = veyl_builtins.evaluate(self, expression)
            self.evals = False
            return value
        # this eval has the ability to not just evaluate 1 expression, but multiple expressions, the language arbitrary codes, and more
        """Process of how eval handles an expression like
        variable = sum(var1) / length(var1) + var2 + mean(var3)
        first -> assign_variable first process the line, splits variable as "left" and the expression as "right"
        which then gets converted to "main" line after a few process
        after finding no simple matching expression, it feeds it to self.eval
        which the expression is now just sum(var1) / length(var1) + var2 + mean(var3)
        
        self.eval checks if it is a singular method (a function with a method without being too complex)
        self.eval splits the expression by "+" "-" "/" and "*", spliting each function as one
        breaking down the expression to "sum(var1)" "/" "length(var1)" "+" "var2" "+" "mean(var3)"
        then for the functions, it gets looped back to self.assigned variable, but this time as one function
        instead of multiple functions
        """
        # gets expression form
        isstring = False
        if expression.strip().startswith("'") and expression.strip().endswith("'") or expression.strip().startswith('"') and expression.strip().endswith('"'):
            isstring = True
        if expression in self.variables.keys():
            return self.variables[expression]
        if not any(a in expression for a in ["+", "-", "**", "*", "%", "/", "<=", ">=", "<", ">", "==", "!=", "not", "in", "as", "and", "or"]) and "[" in expression and expression.strip().endswith("]"):
            tk = expression.strip().split("[", 1)
            iter = tk[0].strip()
            if len(iter) > 0:
                tk = tk[1].strip()[:-1].strip()
                index = self.eval(tk, {}, self.variables)
                return self.variables[iter][index]
        if not from_exp:
            expr = self.expression(expression)
            if expr["iseval"] and isstring:
                return expr["expr"]
            elif expr["iseval"]:
                self.evals = False
                return self._eval_expr_result(expr, globals, locals) # This only evaluates veyl expression despite using python eval(),
                # self.expression() uses veyl approve and only syntax, doesn't include python codes'
            else:
                expression = expr["expr"]
        if from_lib:
            past_vars = copy.deepcopy(self.variables)
            self.variables = locals
        # this part processes dictionary key and values for the self.eval item processing (yes, eval uses itself)
        if len(expression) == 2 and self.expect(expression, (("(", ")"), ("[", "]"), ("{", "}"))):
            self.evals = False
            return self.single_eval(expression, globals, locals)
        is_dict = self.special_find(expression, ":", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
        if is_dict:
            pairs = self.special_split(expression, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
            if len(pairs) > 1:
                result = {}
                for pair in pairs:
                    if pair.strip().startswith("{"):
                        pair = pair.removeprefix("{")
                    if pair.endswith("}") and not "{" in pair:
                        pair = pair.removesuffix("}")
                    kv = self.special_split(pair, ":", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"), limit=1)
                    result[self.eval(kv[0].strip(), {}, self.variables)] = self.eval(kv[1].strip(), {}, self.variables)
                self.evals = False
                return result
            exp = self.special_split(expression, ":", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"), limit=1)
            key = exp[0].strip()
            value = str(self.eval(exp[1].strip(), {}, self.variables))
            self.evals = False
            return (key, value)
        if arb:
            execution = False
            if self.in_class[1] and self.in_class[2] and expression in self.objects[self.in_class[2]]["variables"].keys():
                execution = True
            if "." in expression:
                istrue = self.special_find(expression, ".", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                pattern = r'(?<!\w)[+-]?(?:\d+\.\d+|\d+\.|\.\d+)(?!\w)'
                if bool(re.search(pattern, expression)) and istrue:
                    execution = True
                elif istrue and expression.split(".", 1)[0].strip() in self.name_library:
                    execution = True # library call
            for i in self.bif: #
                if self.special_find(expression, i + "(", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")) and expression.startswith(i + "(") and expression.endswith(")"):
                    if "." + i in expression:
                        continue
                    execution = True
            if execution:
                v = False
                things = ["+", "-", "**", "*", "%", "/", "<=", ">=", "<", ">", "==", "!=", " not ", " in ", " as ", " or ", " and "]
                v = self.special_find(expression, things, ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                # processes item expressions
                if expression.strip().startswith(("(", "[", "{")):
                    expr = expression[:1]
                    expression, cnt, eogc = self.get_items(expr, expression)
                    new = ""
                    for ex in expression:
                        new += ex
                    expression = new
                    if_item = self.special_find(expression, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                    if expression.startswith("(") and expression.endswith(")") and not if_item:
                        expression = expression[1:-1]
                    else:
                        item_types = {
                            "[": "list",
                            "(": "tuple",
                            "{": "dictionary"
                        }
                        ending = {
                            "[": "]",
                            "(": ")",
                            "{": "}" 
                        }
                        line = expression[:1]
                        end_line = ending[line]
                        i_type = item_types[line]
                        expression = self.special_split(expression[1:-1], ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                        vals = []
                        txt = ""
                        for ex in expression:
                            if i_type == "dictionary":
                                dicts = self.eval(ex, {}, self.variables)
                                vals.append(dicts[0] + ": " + dicts[1])
                            else:
                                vals.append(str(self.eval(ex, {}, self.variables)))
                        # reconstruct
                        new = line
                        for v in vals:
                            new += v + ", "
                        new += end_line
                        expression = new
                if v:
                    org = expression
                    expression = self.ultimate_split(expression, things)
                    chars = []
                    cnt = 0
                    while cnt != len(expression):
                        if expression[cnt] in things:
                            v = expression[cnt]
                            del expression[cnt]
                            chars.append(v)
                            cnt -= 1
                        cnt += 1
                    vals = []
                    for ex in expression:
                        # please don't tell me why it is like this
                        self.assign_variable("<<temporary_variable>> = " + ex, fromsystem=True) # this class method includes handling variable assignments and the functions for arbitrary
                        expression = self.variables["<<temporary_variable>>"] # the name of the variable is like this because this may delete a existing variable that may have this name
                        vals.append(str(expression))
                    del self.variables["<<temporary_variable>>"] # it deletes it
                    final = ""
                    for v, c in zip(vals, chars):
                        final += v + " " + c + " " # puts all of the evaluated expressions, arithmetic characters back to one string to be executed one last time
                    final += vals[-1]
                    expression = final
                else:
                    try:
                        if self.in_class[1] and expression in self.special[self.in_class[0]]["variables"].keys() and self.special[self.in_class[0]]["variables"][expression]:
                            name_var = expression
                            
                            if name_var in self.classes[self.in_class[0]]["variables"].keys():
                                
                                v = self.classes[self.in_class[0]]["variables"][name_var]
                                return v
                        return self.eval(expression.strip(), {}, self.variables, arb=False)
                    except Exception as e:
                        if self.in_class[1] and expression in self.special[self.in_class[0]]["variables"].keys() and self.special[self.in_class[0]]["variables"][expression]:
                            name_var = expression
                            return self.classes[self.in_class[0]]["variables"][name_var]
                        
                        self.assign_variable("<<temporary_variable>> = " + expression.strip(), fromsystem=True) # if the expression doesn't contain any arithmetic characters (+ * - /), it runs this
                        expression = self.variables["<<temporary_variable>>"]
                        expression = str(expression)
                        del self.variables["<<temporary_variable>>"]
        expression = str(expression)
        try:
            tree = ast.parse(expression.strip(), mode="eval")
        except Exception as e:
            if "[]" in expression:
                self.error(74, expression)
                return
            return None
        self.evals = False
        evaluator = SafeEval(globals, locals)
        if from_lib: self.variables = past_vars
        return evaluator.visit(tree.body, expression) # final evaluator

    def _eval_expr_result(self, expr_dict, globals=None, locals=None):
        """
        Runs the "expr" field of an expression()/run_condition() result dict.
        If it's already a concrete Python value (produced by single_eval/eval
        during expression() construction), it's returned as-is - no need to
        stringify and re-parse it through eval() at all.
        If it's still source text (e.g. "5 + non_const_var"), it's run through
        a cached compile()'d code object instead of eval()'ing the raw string,
        so repeated hits (very common in loop conditions/bodies) skip Python's
        own parse+compile step and only pay for bytecode execution.
        """
        value = expr_dict["expr"]
        if not isinstance(value, str):
            return value
        elif any(c in value for c in _UNSAFE):
            self.error(37, value)
            return None
            
        code = expr_dict.get("compiled")
        if code is None:
            try:
                code = compile(value, "<veyl_expr>", "eval")
            except Exception:
                # was self.error(36) - error 36 is "forbidden character in a
                # name/value" (the `open` keyword's error), unrelated to a
                # failed expression compile. Falling through afterward also
                # cached a None code object and then crashed on eval(None, ...)
                # with a raw, uncaught Python TypeError. error 51 is the
                # correct fit ("Cannot evaluate expression `{arg1}`"), and
                # returning here stops both the cache-poisoning and the crash.
                self.error(51, value)
                return None
            expr_dict["compiled"] = code
        try:
            return eval(code, globals, locals)
        except NameError:
            raise NameError("Unknown name")
        except ZeroDivisionError:
            raise ZeroDivisionError("can not divide by 0")
        except (IndexError, KeyError):
            raise  # a bad index / key must not turn into the source text
        except Exception:
            return value
        
    def expression(self, exp):
        # self.eval() was written and implemented a year ago, this function was just added now for optimization and speed
        """
        Converts expressions written in veyl into a AST readable form that can be run in self.eval or instantly to evaluation
        Why did i write this?
        - because repitition of if, else if statements, while loops are slow due to recursion calls of self.eval -> self.assign_variable...

        important variables:
            self.cache
            self.constants
            self.variables
        
        can be run with either self.eval() or eval()
        this function returns a dictionary, this contains
        {
            "expr": exp, "iseval": bool, "variables": {"name": True, "name2": False}
        }
        which is then saved in self.cache
        booleans in variables means if its constant or not during it's first evaluation'
        """
        if veyl_builtins.has_call(self, exp):
            return {"expr": exp, "iseval": False, "variables": {}, "const": {}, "compiled": None}
        # cache loading
        if exp in self.cache["eval"].keys():
            change = True
            for v in self.cache["eval"][exp]["const"].keys():
                try:
                    if self.cache["eval"][exp]["const"][v][0] != self.constants[v][0]:
                        change = False
                        break
                    if v in self.variables and self.cache["eval"][exp]["const"][v][1] != self.variables.get(v):
                        change = False
                        break
                except RecursionError:
                    continue
            if change:
                return self.cache["eval"][exp]
        
        # main parser converter
        """
        goal: Finds variables inside the expression and checks if that variable is constant or not
        constant variables: constant variables gets its values fetched immidietly into the expression,
        since it stays constant, values are never changed
        non-constants: non-constant variables never gets its values fetched since the variable is changed after evaluation
        
        if it's a simple expression after converting (like just 60 + 20, or 10 == 20) it immidietly evaluates
        only returns expression forms if only there is
        - unfetched non constant variables
        - arbitrary veyl expressions (like built ins)
        """
        iseval = False
        expression = {"expr": None, "iseval": iseval, "variables": {}, "const": copy.deepcopy(self.constants), "compiled": None}
        variables = {}
        # example: cnt == length(list), should return cnt == 60 (cnt is non constant, list is)
        identifiers = self._extract_identifiers(exp)
        if any(v in identifiers for v in self.variables.keys()):
            # uses the same technique as eval, split the expressions
            operators = ["+", "-", "**", "*", "%", "/", "<=", ">=", "<", ">", "==", "!=", " not ", " in ", " as ", " and ", " or "]
            final_exp = []
            has_built_ins = self.special_find(exp, operators, ("'", '"', "(", "{", "["), ("'", '"', ")", "}", "]"))
            if not has_built_ins:
                expression["expr"] = self.eval(exp, {}, self.variables, from_exp=True)
                expression["iseval"] = True
                var = exp
                if self.special_find(exp, ".", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}")):
                    var = exp.split(".", 1)[0].strip()
                    
                expression["variables"][var] = True if var in self.constants.keys() and self.constants[var][0] else False
                
            else:
                lines = self.ultimate_split(exp, operators)
                # goes through each one to check each variables
                operator = []
                cnt = 0
                # splits expressions away from operators
                while cnt != len(lines):
                    if lines[cnt] in operators:
                        operand = lines[cnt]
                        del lines[cnt]
                        operator.append(operand)
                        cnt -= 1
                    cnt += 1
                for line in lines:
                    if any(i + "(" in line for i in self.bif):
                        # tricky, since it needs to check if variable is actually constant or not while that variable is inside a parenthesis
                        # while that, there is also nested functions like median(sort(list))
                        main_line = line
                        while True:
                            line = line.split("(", 1)[1].removesuffix(")").strip() # removes function
                            if not any(i in line for i in self.bif):
                                break
                        # now checks that line if it's constant or not, if it is then evaluate main line
                        if line.strip() in self.constants.keys() and line in self.variables.keys() and self.constants[line][0]:
                            final_exp.append(str(self.eval(main_line, {}, self.variables)))
                            variables[line] = True
                        # else it loads main line
                        else:
                            final_exp.append(main_line)
                            variables[line] = False
                    elif line in self.constants.keys() and line in self.variables.keys() and self.constants[line][0]:
                        # means constant, constant = load it in
                        value = self.variables[line]
                        if isinstance(value, str) and not value.startswith(("'", '"')) and not value.endswith(("'", '"')):
                            value = "'" + value + "'"
                        final_exp.append(value)
                        variables[line] = True
                    else:
                        final_exp.append(line)
                        if line in self.variables.keys():
                            variables[line] = False
                expr = ""
                for v, c in zip(final_exp, operator):
                    
                    expr += str(v) + " " + c + " "
                expr += str(final_exp[-1])
                expression["expr"] = expr
                expression["iseval"] = has_built_ins
                expression["variables"] = variables
                
        else: # means it's instantly evaluated
            if self.expect(exp, [("'", "'"), ('"', '"')]):
                expression["expr"] = exp
            else:
                expression["expr"] = self.eval(exp, {}, self.variables, from_exp=True)
            expression["iseval"] = True
            expression["variables"] = {}
        # save to cache
        self.cache["eval"][exp] = expression
        return expression
    
    def is_expression(self, string):
        is_forced_raise = False if not self.cause_raise else True
        if not self.cause_raise:
            self.cause_raise = True
        # If an error occured, it is not a valid expression
        try:
            test = self.eval(string, {}, self.variables)
        except VeylInternalSystemError:
            self.cause_raise = False if not is_forced_raise else True
            return False
        self.cause_raise = False if not is_forced_raise else True
        return True
        
    def execute(self, hastqdm=False):
        # main executer of the code, the start up
#        self.hastqdm = hastqdm
#        if hastqdm:
#            with tqdm(total=len(self.full_instructions), desc="Executing...",
#            ncols = 80, ascii=True
#            ) as pbar:
#                self.pbar = pbar
#                while True:
#                    # Check for error
#                    if True in self.Errors.values() and not self.attempt:
#                        return
#                    if self.recursion_limit == len(self.traceback):
#                        self.error(78)
#                        return
#                        
#                    if self.cnt >= len(self.Instructions):
#                        break # ends the program once the cnt reaches over the programs amount of line of code
#                    instruction = self.Instructions[self.cnt].strip()
#                    self.update_traceback()
#                    self.traceback["<module>"] = self.cnt
#                    if self.debug or self.adv_debug:
#                        self.run_injected_method("clear_debug_screen")
#                    if instruction is None or instruction == "ignore":
#                        pass
#                    else:
#                        result = self.execute_functions(instruction)
#                    
#                    if result != None and self.system_io:
#                        #tqdm.write(result)
#                        result = None
#                    if self.debug and self.system_io or self.adv_debug and self.system_io:
#                        #tqdm.write("_" *27)
#                        #tqdm.write("\n" * 5)
#                        self.run_injected_method("render_debug_interface", instruction=instruction)
#                    self.cnt += 1
#                    self.og_c += 1
#                    self.pbar.update(1)
#                return
                
        while True:
            # Check for error
            if True in self.Errors.values() and not self.attempt:
                return
            if self.recursion_limit == len(self.traceback):
                self.error(78)
                return
                
            if self.cnt >= len(self.Instructions):
                break # ends the program once the cnt reaches over the programs amount of line of code
            instruction = self.Instructions[self.cnt].strip()
            self.update_traceback()
            self.traceback["<module>"] = self.cnt
            if self.debug or self.adv_debug:
                self.run_injected_method("clear_debug_screen")
            if instruction is None or instruction == "ignore":
                pass
            else:
                result = self.run_instruction(instruction)
            
            if result != None and self.system_io:
                veylIO.vprint(result)
                result = None
            if self.debug and self.system_io or self.adv_debug and self.system_io:
                veylIO.vprint("_" *27)
                veylIO.vprint("\n" * 5)
                self.run_injected_method("render_debug_interface", instruction=instruction)
            self.cnt += 1
            self.og_c += 1
        return
        
    def exec_block(self, code, count, fromcatch=False, class_exec=False, ismatch=False):
        # executes a code block, separate uses from the execute method
        self.cnt = 0
        ogc = self.og_c
        original = self.Instructions
        was_in = True if self.in_func else False
        ogif = self.in_if
        self.Instructions = code.split("\n")
        og_var = self.variables.copy() if class_exec else False
        ogmatch = self.match
        ogogmatch = self.og_match
        self.og_match = ogmatch
        ogmv = self.match_value
        ogmc = self.match_condition
        self.match = ismatch
        try:
            while self.cnt < len(self.Instructions):
                # Check for errors
            
                instruction = self.Instructions[self.cnt].strip()
                # an active error stops the block, except when the next line is a catch: that lets a
                # try/catch nested inside this block still get the chance to handle its own error
                if any(a for a in list(self.Errors.values())) and not fromcatch and not instruction.startswith("catch "):
                    break
                if self.recursion_limit == len(self.traceback):
                    self.error(78)
                    return
                self.update_traceback()
                if self.debug or self.adv_debug:
                    self.run_injected_method("clear_debug_screen")
                if (instruction is None
                    or instruction == "pass"
                    or instruction == "{"
                    or instruction == "}"
                    or instruction == ""
                ):
                    pass
                elif ismatch and not instruction.startswith("case "):
                    self.error(128, instruction)
                    return
                else:
                    result = self.run_instruction(instruction)
                    if result != None and self.system_io:
                        if not self.hastqdm:
                            veylIO.vprint(result)
                        #else:
                            #tqdm.write(result)
                if self.debug and self.system_io or self.adv_debug and self.system_io:
                    if not self.hastqdm:
                        veylIO.vprint("_" *27)
                        veylIO.vprint("\n" * 5)
    #                else:
    #                    tqdm.write("_", * 27)
    #                    tqdm.write("\n", *5)
                    self.run_injected_method("render_debug_interface", instruction=instruction)
                self.cnt += 1
                self.og_c += 1
                if self.hastqdm:
                    self.pbar.update(1)
                if self.breaking < self.loop_stack or self.continuing < self.loop_stack:
                    break
                if self.in_func == 0 and was_in or self.is_return:
                    break
            if class_exec:
                self.process_class_init()
        finally:
            if class_exec:
                self.variables = og_var
            self.match = ogmatch
            self.og_match = ogogmatch
            self.match_condition = ogmc
            self.match_value = ogmv
            self.cnt = count
            self.in_if = ogif
            self.og_c = ogc
            self.Instructions = original
    
    def next_is_catch(self, start):
        # looks ahead from line index `start` (skipping blank lines) and tells if the next
        # instruction is another `catch`, meaning the current try has a chain of catch blocks
        i = start
        while i < len(self.Instructions):
            line = self.Instructions[i].strip()
            if line:
                return line.startswith("catch ")
            i += 1
        return False
    
    def run_branch(self, block, count):
        """
        Runs the body of one if / else if / else branch.
        Saves the current in_if, condition and if_executed flags on self.if_stack
        before the body runs. Any nested if chain inside the body is free to change
        those flags, and once the body is done the frame is popped and the flags
        are put back, so the outer chain continues with its own state.
        (try/finally keeps the stack balanced even if the body bails out early)
        """
        self.if_stack.append({
            "in_if": self.in_if,
            "condition": self.condition,
            "if_executed": self.if_executed,
        })
        try:
            self.exec_block(self.prep_exec(block), count)
        finally:
            frame = self.if_stack.pop()
            self.in_if = frame["in_if"]
            self.condition = frame["condition"]
            self.if_executed = frame["if_executed"]
    
    def _brace_delta(self, line):
        """net number of `{` minus `}` in a line, ignoring any inside string literals"""
        delta = 0
        quote = None
        for ch in line:
            if quote:
                if ch == quote:
                    quote = None
            elif ch in ("'", '"'):
                quote = ch
            elif ch == "{":
                delta += 1
            elif ch == "}":
                delta -= 1
        return delta
    
    def skip_chain(self, count, eogc, stop_at_else):
        """
        Walks forward from the line right after a finished if / else if block.
        stop_at_else=True  -> stops on the next `else` / `else if` of this chain (so it can be evaluated)
        stop_at_else=False -> skips every remaining branch of this chain
        The chain ends at the first line, outside of any block, that is not an else branch
        (a sibling `if`, a plain statement, ...). Returns (count, eogc, chain_ended).
        """
        depth = 0
        total = len(self.Instructions)
        while count < total:
            line = self.Instructions[count].strip()
            if depth == 0:
                if line == "":
                    count += 1
                    eogc += 1
                    continue
                if line.startswith("else"):
                    if stop_at_else:
                        return count, eogc, False
                elif not line.startswith("{"): # `{` alone = brace of an else written on the next line
                    return count, eogc, True
            depth = max(0, depth + self._brace_delta(line))
            count += 1
            eogc += 1
        return count, eogc, True
    
    def prep_exec(self, code): # prepares to execute a code block
        final = r""
        for i in code:
            final += i + "\n"
        return final
        
    # get code block helper function
    # also supports getting nested blocks, and dont need indent because of the braces (and the rest)
    def get_block(self, intent=False):
        """
        blocks are defined using curly brackets, used in keyword such as
        if, else if, else, public/private func, class, while, for, try-catch,
        
        indentation is only for design/looks purposes, and not semanticly required for code blocks
        you can also call this as body
        """
        cnt = self.cnt
        
        ogc = self.og_c
        if '{' in self.Instructions[cnt].strip() or "{" in self.Instructions[cnt + 1].strip():
            if '{' not in self.Instructions[cnt]:
                cnt += 1
                ogc += 1 # for brackets starting at the same line as the function definition
            if "{" in self.Instructions[cnt]:
                nested = 1
                cnt += 1
                ogc += 1
            else:
                nested = 0
                ogc += 1
            block = [] # to be returned
            while cnt < len(self.Instructions):
                line = self.Instructions[cnt].strip()
                block.append(line)
                cnt += 1
                ogc += 1
                if self.special_find(line, "{", ("'", '"', "(", "["), ('"', "'", ")", "]")):
                    nested += 1
                if self.special_find(line, "}", ("'", '"', "(", "["), ('"', "'", ")", "]")):
                    nested -= 1
                    if nested == 0: # if nested is 1 (meaning is the main code block), it will break out of the loop snd return the block
                        break
                # else, the cnt is in the code block
            # pre process the codes for ending brackets
            line = block[-1]
            if line.strip().endswith("}") and not line.strip().startswith("}"):
                block[-1] = line.strip()[:-1].strip()
            elif line.strip() == "}":
                del block[-1]
            return block, cnt, ogc
        else:    
            self.error(9)
            return [], 0, 0
   
    def process_vars(self):
        """
        runs each loop, this updates a class variable by the current scope variable (self.variables)
        and with the new feature "sync", it is now responsible for syncing the variables with the host or group variables
        based on the sync mode, and values of the synced variables.
        There would be more uses in the near future
        """
        # multiple variable checks
        for v in self.variables.keys():
            if self.in_class[1] and v in self.special[self.in_class[0]]["variables"].keys() and self.special[self.in_class[0]]["variables"][v]:
                if self.in_class[2] is None:
                    # only write through to the shared class definition when running
                    # statically on the class itself; an object instance must only
                    # ever update its own entry in self.objects (see below)
                    self.classes[self.in_class[0]]["variables"][v] = self.variables[v]
                    if v not in self.classes[self.in_class[0]]["variables"]["<attr>"]:
                        self.classes[self.in_class[0]]["variables"]["<attr>"].append(v)
            
            if self.in_class[2] is not None and self.in_class[2] in self.objects.keys() and v in self.objects[self.in_class[2]]["variables"].keys():
                self.objects[self.in_class[2]]['variables'][v] = self.variables[v]
                if v not in self.objects[self.in_class[2]]['variables']['<attr>']:
                    self.objects[self.in_class[2]]['variables']['<attr>'].append(v)
            if v not in self.constants.keys():
                self.constants[v] = [True, self.variables[v]]
            if v != "<dict>" and self.variables[v] != self.constants[v][1]:
                self.constants[v][0] = False
            if v not in self.variable_info.keys():
                self.variable_info[v] = {
                    "datatype": "<any>",
                    "constant": False,
                    "isprotected": False,
                    "Immutable": False
                }
            elif self.variable_info[v]["isprotected"] and v in self.protected and self.variables[v] != self.protected[v][1]:
                self.protected[v][1] = self.variables[1]
            self.constants[v][1] = self.variables[v]
        
        # class variables
        if self.in_class[1] and self.in_class[2] is not None and self.in_class[2] in self.objects.keys():
            self.objects[self.in_class[2]]["variables"]["<dict>"].update(self.objects[self.in_class[2]]["variables"])
            for v in self.variables.keys():
                if v in self.objects[self.in_class[2]]["variables"]["<attr>"] and v not in self.objects[self.in_class[2]]["variables"]:
                    lst = self.objects[self.in_class[2]]["variables"]["<attr>"]
                    del self.objects[self.in_class[2]]["variables"]["<attr>"][lst.index(v)]
        elif self.in_class[1]:
            self.classes[self.in_class[0]]["variables"]["<dict>"].update(self.classes[self.in_class[0]]["variables"])
            for v in self.variables.keys():
                if v in self.classes[self.in_class[0]]["variables"]['<attr>'] and v not in self.classes[self.in_class[0]]["variables"]:
                    lst = self.classes[self.in_class[0]]["variables"]["<attr>"]
                    del self.classes[self.in_class[0]]["variables"]["<attr>"][lst.index(v)]
                
        # public variables
        self.variables.update(self.public)
        self.global_var.update(self.variables)
        
        # for sync variables
        if self.sync_variables == {}:
            return
        sync_groups = list(self.sync_variables.keys())
        for gr in sync_groups:
            group = self.sync_variables[gr].copy()
            for name in group["all"].keys():
                if name in self.variables.keys():
                    variables = {name: self.variables[name]}
                    self.sync_variables[gr]["past group value"] = self.sync_variables[gr]["group value"].copy()
                    self.sync_variables[gr]["group value"].update(variables)
                    self.sync_variables[gr]["all"].update(variables)
            if group["host"] in group["group value"].keys():
                del self.sync_variables[gr]["group value"][group["host"]]
            if group["host"] in group["past group value"].keys():
                del self.sync_variables[gr]["past group value"][group["host"]]
            if group["mode"] == "hva":
                # checks if host variables changed value
                host = group["host"]
                vars = group["group value"]
                self.sync_variables[gr]["past group value"] = vars.copy()
                host_val = self.variables[host]
                if host_val != group["past value"]:
                    new_var = {}
                    for vars in group["group"]:
                        self.variables[vars] = host_val
                        new_var[vars] = host_val
                    self.sync_variables[gr]["group value"] = new_var
                    self.sync_variables[gr]["past value"] = host_val
            elif group["mode"] == "avs":
                def sync_dict_values(d):
                    values = list(d.values())
                    first = values[0]
                
                    # Find a value that's different
                    different = None
                    for value in values[1:]:
                        if value != first:
                            different = value
                            break
                
                    if different is None:
                        return
                
                    # Copy the different value to every key
                    for key in d:
                        d[key] = different
                
                    return d
                vars = group["all"]
                self.sync_variables[gr]["past group value"] = vars.copy()
                new_dict = sync_dict_values(vars)
                self.sync_variables[gr]["group value"] = new_dict
                self.sync_variables[gr]["all"] = new_dict
                if not new_dict is None:
                    self.variables.update(new_dict)
            elif group["mode"] == "gva":
                # host changes values by their group value
                host = group["host"]
                vars = group["group value"]
                past = group["past group value"]
                host_val = self.variables[host]
                all_dict = group["all"]
                # checks if even one value matches
                value = None
                for key in vars.keys():
                    if vars[key] == past[key]:
                        continue
                    value = vars[key]
                    break
                if value is None:
                    pass
                else:
                    host_val = value
                    all_dict.update({host: host_val})
                    self.sync_variables[gr]["all"] = all_dict
                    self.variables.update(all_dict)
                    self.sync_variables[gr]["past group value"] = vars.copy()
            
    
    def get_items(self, types, line=None):
        """
        uses the same codes of self.get_block()
        except it handles lists, tuples, and dictionaries instead of code blocks
        """
        item_types = {
            "[": "list",
            "(": "tuple",
            "{": "dictionary"
        }
        ending = {
            "[": "]",
            "(": ")",
            "{": "}" 
        }
        
        item_type = item_types[types]
        item_end = ending[types]
        if line is not None and line.endswith(item_end):
            return [line], self.cnt
        cnt = self.cnt
        ogc = self.og_c
        if types in self.Instructions[cnt]:
            nested = 1
            block = [] # to be returned as items
            line = self.Instructions[cnt].strip().split("=")[1].strip()
            block.append(line)
            cnt += 1
            ogc += 1
            while cnt < len(self.Instructions) and nested > 0:
                line = self.Instructions[cnt].strip()
                if line.startswith(types):
                    nested += 1
                if line.endswith(item_end):
                    nested -= 1
                    if nested == 0:
                        block.append(line)
                        cnt += 1
                        break
                block.append(line)
                cnt += 1
                ogc += 1
            if nested != 0:
                self.error(67, item_type, item_end)
                return [], 0
            return block, cnt, ogc
        else:
            self.error(68, f"Cannot assign {item_type} type")
            return None
        
    def num(self, value, numsys):
        """
        converts an interger to any type of number system,
        and a number system to any number system (and back to int)
        like
        int 10 -> bin 1010
        int 69 -> hex 45
        int 420 -> oct 644
        """
        if numsys == 'bin':
            return bin(value)[2:]
        elif numsys == 'hex':
            return hex(value)[2:]
        elif numsys == 'oct':
            return oct(value)[2:]
        else:
            self.error(45)
            return
    
    def convert_arg(self, args, external=False):
        """
        converts user defined function and method args
        by their types
        """
        if external and not isinstance(args, str):
            return args
        if args.startswith('"') and args.endswith('"') or args.startswith("'") and args.endswith("'"):
            return args[1:-1]
        if args == "":
            return ""
        kw = re.match(r'^([A-Za-z_]\w*)\s*=(?!=)\s*(.*)$', args, re.DOTALL)
        if kw and not external:
            # keyword argument: f(a, c=val)
            return KwArg(kw.group(1), self.convert_arg(kw.group(2).strip()))
        try:
            return self.eval(args, {}, self.variables)
        except NameError:
            # a genuinely undefined variable should surface loudly, not get
            # silently substituted as if the raw text were valid data
            self.error(18, args)
            return None
        except (IndexError, KeyError):
            raise
        except Exception as e:
            return args
    def _balance_lists_inplace(self, list1, list2):
        max_len = max(len(list1), len(list2))
        
        # Extend shorter lists with None
        list1.extend([None] * (max_len - len(list1)))
        list2.extend([None] * (max_len - len(list2)))
        
        return list1, list2
        
    def global_vars(self):
        """
        Writes explicitly declared `global` variables back to the caller scope.

        A local variable/parameter is allowed to have the same name as a variable
        in the caller.  Matching names alone therefore must NOT be treated as a
        global declaration, otherwise a call such as `bubble_sort(arr)` can
        overwrite the caller's `arr` merely because the function parameter is
        also named `arr`.
        """
        if not self.original_var or not self.global_scope:
            return

        caller_scope = self.original_var[-1]
        for name in self.global_scope[-1]:
            if name in self.variables and name in caller_scope:
                caller_scope[name] = self.variables[name]
    
    def datatype_convert(self, value, types, token=None):
        try:
            if types == "int":
                return int(value)
            elif types == "str":
                return str(value)
            elif types == "float":
                return float(value)
            elif types == "tuple":
                return tuple(value)
            elif types == "list":
                return list(value)
            elif types == "map":
                return dict(value)
            elif types == "set":
                return set(value)
            elif types == "frozenset":
                return frozenset(value)
            elif types == "void":
                return None
            elif types == "<any>":
                return ANY
        except ValueError:
            if types == "int":
                self.error(105, types, value)
                return None
            self.error(106, types, value)
        except TypeError:
            self.error(107, types, value)
        # for types like array, vector, hash map
        if token is None:
            return None
        if types == "array":
            return Array(self.element_type(token), list(value))
        elif types == "vector":
            return Vector(self.element_type(token), list(value))
        elif types == "hashmap":
            tk = token
            key = self.dt_conversion[tk[0].strip()]
            val = self.resolve_value_type(tk[1])
            if val is None:
                return None
            return HashMap(key, val, self, dict(value))

    def element_type(self, token):
        """token is a plain datatype name (`vector int * x`) or an ElementSpec (`int * vector x`)."""
        if isinstance(token, ElementSpec):
            return token
        return self.dt_conversion[token]

    # ----- typed container syntax:  int [.:5] str [::10] vector name = [...] -----
    _TYPE_WORD = re.compile(r"\s*(<any>|[A-Za-z_]\w*)")
    _RANGE_TOKEN = re.compile(r"\s*\[([^\]]*)\]")
    _STAR_TOKEN = re.compile(r"\s*\*")
    _ELEMENT_WORDS = ("int", "str", "float", "bool", "list", "tuple", "set", "frozenset", "<any>")

    def parse_type_prefix(self, text):
        """
        Reads `<types> vector|array` from the start of `text`.
        Returns (container, groups, rest) where groups is [(type_name, range_text|None), ...],
        or None when `text` does not start with that form (so the old syntax keeps working).
        """
        pos = 0
        groups = []
        while True:
            m = self._TYPE_WORD.match(text, pos)
            if not m:
                return None
            word = m.group(1)
            pos = m.end()
            if word in ("vector", "array"):
                if not groups:
                    return None  # `vector int * name` (old form) or a bare keyword
                return word, groups, text[pos:].strip()
            if word not in self._ELEMENT_WORDS:
                return None
            rng = None
            mr = self._RANGE_TOKEN.match(text, pos)
            if mr:
                rng = mr.group(1)
                pos = mr.end()
            groups.append((word, rng))
            ms = self._STAR_TOKEN.match(text, pos)
            if ms:
                pos = ms.end()

    def build_element_spec(self, groups, text):
        """Turns parsed (type, range) groups into an ElementSpec. Raises a Veyl error and returns None if invalid."""
        ranged = [g for g in groups if g[1] is not None]
        if not ranged:
            types = []
            for word, _ in groups:
                t = self.dt_conversion[word]
                if t not in types:
                    types.append(t)
            return ElementSpec.uniform(types)
        if len(ranged) != len(groups):
            self.error(154, text)
            return None
        segments = []
        prev_end = 0
        closed = False
        for word, rng in groups:
            m = _RANGE_BODY.fullmatch(rng.strip())
            if not m:
                self.error(151, rng.strip())
                return None
            start_tok, end_tok = m.group(1), m.group(2)
            start = 0 if start_tok == "." else (prev_end if start_tok == ":" else int(start_tok))
            end = None if end_tok == "*" else int(end_tok)
            if closed or start < prev_end or (end is not None and end <= start):
                self.error(152, text)
                return None
            segments.append(((self.dt_conversion[word],), start, end))
            if end is None:
                closed = True
            else:
                prev_end = end
        return ElementSpec(segments)

    def parse_typed_container(self, instruction):
        """
        Declaration form `<types> vector|array name = ...`.
        Returns (container, ElementSpec, rest), None if this is not that form,
        or False if it is but invalid (the error has already been raised).
        """
        parsed = self.parse_type_prefix(instruction)
        if parsed is None:
            return None
        container, groups, rest = parsed
        if not rest:
            return None
        spec = self.build_element_spec(groups, instruction.split(container, 1)[0].strip())
        if spec is None:
            return False
        return container, spec, rest

    def resolve_value_type(self, text):
        """Map value type: a plain datatype name, or a typed vector / array (`int * vector`)."""
        text = text.strip()
        if text in self.dt_conversion:
            return self.dt_conversion[text]
        parsed = self.parse_type_prefix(text)
        if parsed is None or parsed[2]:
            self.error(114, text)
            return None
        container, groups, _ = parsed
        spec = self.build_element_spec(groups, text)
        if spec is None:
            return None
        return ContainerSpec(Vector if container == "vector" else Array, spec)

    # ----- casts:  a = int b  /  a = int * vector b  /  a = map <key: str, value: int> b -----
    _SCALAR_CAST = re.compile(r"(int|str|float|bool|list|tuple|set|frozenset)\s+(?![=+\-*/%<>!&|^,])(\S.*)", re.S)
    _MAP_CAST = re.compile(r"map\s*<\s*key\s*:", re.S)
    _CAST_STARTS = ("int", "str", "float", "bool", "list", "tuple", "set", "frozenset", "map", "<any>")
    CAST_TMP = "__tmpv__"

    def parse_cast(self, right):
        """
        Recognises a cast on the right-hand side of an assignment.
        Returns ("scalar", type, source), ("container", (container, groups), source),
        ("map", (key_text, value_text), source), False (invalid, error raised) or None (not a cast).
        """
        right = right.strip()
        if right.startswith("map") and self._MAP_CAST.match(right):
            close = right.find(">")
            if close == -1:
                return None
            header = right[right.index("<") + 1:close]
            source = right[close + 1:].strip()
            parts = header.split(",", 1)
            if len(parts) != 2 or not source or ":" not in parts[1] or parts[1].split(":", 1)[0].strip() != "value":
                return None
            return "map", (parts[0].split(":", 1)[1].strip(), parts[1].split(":", 1)[1].strip()), source
        parsed = self.parse_type_prefix(right)
        if parsed is not None and parsed[2]:
            return "container", (parsed[0], parsed[1]), parsed[2]
        m = self._SCALAR_CAST.fullmatch(right)
        if m:
            return "scalar", m.group(1), m.group(2).strip()
        return None

    def cast_scalar(self, value, type_obj):
        """Converts one value to `type_obj`, raising Veyl errors like a normal conversion. Returns (ok, value)."""
        if type_obj is ANY:
            return True, value
        name = type_obj.__name__
        try:
            return True, type_obj(value)
        except ValueError:
            if type_obj is int:
                self.error(105, name, value)
            else:
                self.error(106, value, name)
        except TypeError:
            self.error(107, name, type(value).__name__)
        return False, None

    def cast_elements(self, values, spec, label):
        """Casts each element to the type(s) of its index: kept if it already fits, converted if the index has one type."""
        out = []
        for i, v in enumerate(values):
            types = spec.types_at(i)
            if not types:
                raise TypeError(f"{label} has no element type assigned at index {i}")
            if any(t is ANY or isinstance(v, t) for t in types):
                out.append(v)
            elif len(types) == 1:
                ok, v = self.cast_scalar(v, types[0])
                if not ok:
                    return None
                out.append(v)
            else:
                spec.check(label, i, v)  # several allowed types and none match: strict error
        return out

    def run_cast(self, cast):
        """Evaluates a parsed cast. Returns (ok, value)."""
        kind, info, source = cast
        try:
            value = self.eval(source, {}, self.variables)
        except NameError:
            self.error(18, source)
            return False, None
        except ZeroDivisionError:
            self.error(4)
            return False, None
        except Exception:
            self.error(6, source)
            return False, None
        if kind == "scalar":
            return self.cast_scalar(value, self.dt_conversion[info])
        if kind == "container":
            container, groups = info
            spec = self.build_element_spec(groups, source)
            if spec is None:
                return False, None
            label = "Vector" if container == "vector" else "Array"
            try:
                values = list(value)
            except TypeError:
                self.error(107, container, type(value).__name__)
                return False, None
            try:
                items = self.cast_elements(values, spec, label)
            except TypeError as e:
                self.error(153, str(e))
                return False, None
            if items is None:
                return False, None
            return True, (Vector if container == "vector" else Array)(spec, items)
        # map
        key_text, value_text = info
        key_type = self.dt_conversion.get(key_text)
        if key_type is None:
            self.error(114, key_text)
            return False, None
        value_type = self.resolve_value_type(value_text)
        if value_type is None:
            return False, None
        try:
            pairs = dict(value.items() if hasattr(value, "items") else value)
        except (TypeError, ValueError):
            self.error(107, "map", type(value).__name__)
            return False, None
        converted = {}
        for k, v in pairs.items():
            if key_type is not ANY and not isinstance(k, key_type):
                ok, k = self.cast_scalar(k, key_type)
                if not ok:
                    return False, None
            if isinstance(value_type, ContainerSpec):
                try:
                    v = self.cast_elements(list(v), value_type.elements, _type_name(value_type))
                except TypeError as e:
                    self.error(153, str(e))
                    return False, None
                if v is None:
                    return False, None
            elif value_type is not ANY and not isinstance(v, value_type):
                ok, v = self.cast_scalar(v, value_type)
                if not ok:
                    return False, None
            converted[k] = v
        try:
            return True, HashMap(key_type, value_type, self, converted)
        except TypeError as e:
            self.error(153, str(e))
            return False, None
            
    def types(self, value, mode="p"):
        if mode == "p":
            return type(value)
        if mode == "c" or mode == "clear" or mode == "clean":
            return type(value).__name__
        
    def run_condition(self, cond):
        """
        This function runs condition expressions used in while, if, and else if statements
        there are also logical operators with uses for the conditions, like
        && as "and", || as "or", ^^ as "xor", and "!" before parenthesis as "not"
        """
        # cache load here
        if cond in self.cache["cond"].keys():
            change = True
            for v in self.cache["cond"][cond]["const"].keys():
                if self.cache["cond"][cond]["const"][v][0] != self.constants[v][0]:
                    change = False
                    break
            if change:
                return eval(self.cache["cond"][cond]["result"], {}, self.variables)
        
        arguments = self.ultimate_split(cond, ["&&", "||", "^^"]) # splits the condition by operators
        text = ""
        expr_text = ""
        ops = {
            "&&": "and",
            "||": "or",
            "^^": "^",
        }
        isfalse = False
        variables = {}
        constants = {}
        for args in arguments:
            
            if args.startswith(("(", "!(")):
                isnot = False
                if args.startswith("!"):
                    isnot = True
                    expr_text += "not "
                expr = args[2:-1].strip() if isnot else args[1:-1].strip()
                if expr == "<any>":
                    boolean = True
                else:
                    try:
                        expression = self.expression(expr)
                        variables.update(expression["variables"])
                        constants.update(expression["const"])
                        expr_text += f'({str(expression["expr"])}) '
                        if isfalse:
                            continue
                        if expression["iseval"]: # instant evaluation, use eval() since there is no more arb code
                            boolean = self._eval_expr_result(expression, {}, self.variables)
                        else:
                            boolean = self.eval(expression["expr"], {}, self.variables, from_exp=True)
                    except Exception as e:
                        # If this error handler get commented out, it is a mistake, as it is for debugging purposes
                        if isinstance(e, ZeroDivisionError):
                            self.error(4)
                            return None
                        if isinstance(e, MemoryError):
                            self.error(7)
                            return
                        if isinstance(e, NameError):
                            self.error(18, args)
                            return
                        if isinstance(e, (IndexError, KeyError, TypeError, RecursionError)):
                            self.python_error(e, args)
                        else:
                            self.error(6, args)
                        return None
                    if not isinstance(boolean, bool):
                        self.error(11, boolean)
                        return False
                if isnot:
                    if boolean:
                        boolean = False
                    else:
                        boolean = True
                if not boolean and "&&" in args:
                    isfalse = True
                text += str(boolean) + " "
            elif args in ["&&", "||", "^^"]:
                
                text += args[1:] + " "
                expr_text += ops[args] + " "
        if not veyl_builtins.has_call(self, cond):
            self.cache["cond"][cond] = {"result": expr_text, "const": constants, "variables": variables} # cache the condition for even faster condition parsing
        if isfalse:
            return False
        new_cond = self.eval(text, {}, self.variables)
        return new_cond
    
    def expect(self, line, parts=[]):
        i = 0
        condition = 0
        while i < len(parts):
            if not line.startswith(parts[i][0]) and not line.endswith(parts[i][1]):
                condition += 1
            i += 1
        if condition == 0:
            return True
        return False
    
    def error(self, code, arg1=None, arg2=None, arg3=None):
        errors = handle(self.__dict__)
        self.Errors = errors.stderr(code, arg1, arg2, arg3)
        return
    
    def python_error(self, e, context=""):
        """Reports a python exception as the matching Veyl error, so it never leaks to the user."""
        if isinstance(e, VeylInternalSystemError):
            raise e  # force_raise mode: this already is a Veyl error
        if any(self.Errors.values()):
            return  # a Veyl error was already reported, this is only its fallout
        if isinstance(e, ZeroDivisionError):
            self.error(4)
        elif isinstance(e, RecursionError):
            self.error(78)
        elif isinstance(e, MemoryError):
            self.error(7)
        elif isinstance(e, KeyError):
            name = re.search(r"([A-Za-z_]\w*)\s*\[", context)
            self.error(75, str(e.args[0]) if e.args else "?", name.group(1) if name else context)
        elif isinstance(e, NameError):
            missing = re.search(r"[`']([A-Za-z_]\w*)[`']", str(e))
            self.error(18, missing.group(1) if missing else context)
        elif isinstance(e, IndexError):
            self.error(161, f"{e} in `{context}`")
        elif isinstance(e, TypeError):
            self.error(69, str(e))
        elif isinstance(e, (ValueError, OverflowError)):
            self.error(70, str(e))
#        elif isinstance(e, AttributeError):
#            self.error(162, f"{e} in `{context}`")
        else:
            self.error(1000, type(e).__name__, str(e))

    def run_instruction(self, instruction):
        try:
            return self.execute_functions(instruction)
        except Exception as e:
            self.python_error(e, instruction)
            return None

    def snapshot_throw(self, name, output):
        # freezes a user `throw` made inside a try, so it can be reported later if no catch handles it
        return handle(self.__dict__).throw_snapshot(name, output)
    
    def flush_pending_error(self):
        # prints the error a try swallowed that no catch of its chain handled, in the standard format
        handle(self.__dict__).flush_pending()
    
    def _extract_identifiers(self, exp):
        """
        Returns the set of real identifier tokens in exp, ignoring anything
        inside string literals. Used to correctly detect whether an expression
        actually references a variable, rather than naive substring matching
        (which would wrongly match a variable named "e" against the letter "e"
        sitting inside an unrelated string literal like "hello world").
        """
        without_strings = re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', '', exp)
        return set(re.findall(r'\b[A-Za-z_][A-Za-z0-9_]*\b', without_strings))
        
    def _build_token_lookup(self, split_tokens):
        """
        Buckets split_tokens by their first character, sorted longest-first
        within each bucket so multi-char operators (**, <=, ==) get checked
        before their single-char prefixes (*, <, =). Cached per unique token
        list since eval()/run_condition() call ultimate_split() repeatedly
        with the same fixed operator lists.
        """
        key = tuple(split_tokens)
        if key in self._token_lookup_cache:
            return self._token_lookup_cache[key]
        lookup = {}
        for token in split_tokens:
            lookup.setdefault(token[0], []).append(token)
        for first_char in lookup:
            lookup[first_char].sort(key=len, reverse=True)
        self._token_lookup_cache[key] = lookup
        return lookup
    
    def ultimate_split(self, line, split_tokens, group_pairs=(("'", '"'), ('"', "'")), nest_pairs=(("(", ")"), ("[", "]"), ("{", "}")), join_capture=True):
        """
        Splits 'line' by any of the split_tokens, ignoring tokens inside strings or nested groups.
    
        - split_tokens: list of strings to split by (can be multi-char)
        - group_pairs: string quote pairs
        - nest_pairs: parentheses/brackets/braces pairs
    
        Uses a first-character lookup (see _build_token_lookup) so each
        character only gets checked against tokens that could possibly match
        it, instead of looping through every token at every position.
        """
        token_lookup = self._build_token_lookup(split_tokens)
        result = []
        current = ""
        stack = []
        in_string = None
        i = 0
        while i < len(line):
            char = line[i]
    
            if in_string:
                current += char
                if char == in_string:
                    in_string = None
                i += 1
                continue
            elif any(char == start for start, end in group_pairs):
                in_string = char
                current += char
                i += 1
                continue
            elif any(char == start for start, end in nest_pairs):
                stack.append(next(end for start, end in nest_pairs if start == char))
                current += char
                i += 1
                continue
            elif stack and char == stack[-1]:
                stack.pop()
                current += char
                i += 1
                continue
    
            split_matched = False
            if not stack and not in_string and char in token_lookup:
                for token in token_lookup[char]:
                    if line[i:i+len(token)] == token:
                        if current:
                            result.append(current.strip())
                        if join_capture:
                            result.append(token)
                        current = ""
                        i += len(token)
                        split_matched = True
                        break
            if split_matched:
                continue
    
            current += char
            i += 1
    
        if current:
            result.append(current.strip())
        return result
        
    _ENCLOSER_CLOSERS = {"(": ")", "[": "]", "{": "}", "'": "'", '"': '"'}

    def _step_encloser(self, char, stack, in_char1, in_char2):
        """
        Tracks quotes/brackets for special_split and special_find using a stack
        of expected closing characters.
        - a quote only ever closes the same quote (so a `"` can no longer close an
          open `(` and `'` can no longer close a `"` string)
        - brackets nest, and only their matching bracket closes them
        - inside a string literal everything except its closing quote is literal
        Returns True if `char` opened/closed an encloser (the caller must then just
        copy the char), otherwise False. While `stack` is non empty the caller is
        inside an encloser and must not split/match on it.
        """
        if stack:
            top = stack[-1]
            if top in ("'", '"'):  # inside a string literal
                if char == top:
                    stack.pop()
                    return True
                return False
            if char == top and char in in_char2:
                stack.pop()
                return True
        if char in in_char1:
            closer = self._ENCLOSER_CLOSERS.get(char)
            if closer is None:
                # unknown delimiter, fall back to positional pairing
                idx = in_char1.index(char)
                closer = in_char2[idx] if idx < len(in_char2) else char
            stack.append(closer)
            return True
        return False

    def special_split(self, line, split_str, in_char1, in_char2, ret_capture_group=False, limit=None, ranges=None):
        """
    splits a string into a list by using split()
    and only splits the characters that's outside of a delimeter or an encloser
    e.g.: special_split("hello (hi) hi hello", "hi", ("("), (")")) returns ["hello (hi)", "hello"]
    if ret_capture_group, then it would return ["hello (hi)", "hi", "hello"]
        """
        if ranges is None:
            ranges = [0, -1]
        start, end = ranges
        end = len(line) if end == -1 else end + 1
        line = line[start:end]
        new_line = ""
        stack = []
        i = 0
        splits = 0
    
        while i < len(line):
            # quotes / brackets (nesting aware, a quote only closes the same quote)
            if self._step_encloser(line[i], stack, in_char1, in_char2):
                new_line += line[i]
                i += 1
                continue
    
            # Check for the multi-character split
            if (
                not stack
                and (limit is None or splits < limit)
                and line[i:i + len(split_str)] == split_str
            ):
                new_line += (
                    "𐕣⸮ꙮ𒐫" # a string ritual
                    if not ret_capture_group
                    else f"𐕣⸮ꙮ𒐫{split_str}𐕣⸮ꙮ𒐫"
                )
                splits += 1
                i += len(split_str)
                continue
    
            # Otherwise, just copy character
            new_line += line[i]
            i += 1
    
        if "𐕣⸮ꙮ𒐫" in new_line:
            return new_line.split("𐕣⸮ꙮ𒐫")
        return [new_line]
    
    def special_find(self, line, target, in_char1, in_char2, ranges=None):
        """
        This function works like special_split, but it returns True or False if target_str is in the string
        only if it exist, and is not inside the chosen characters (in_chars1 for the start and in_chars2 for the end)
        it has the same method as special_split, just a different purpose
    
        this function fixes the bug in self.eval() about running a built in method inside as an argument of an built in function (or even user defined)
        """
        if ranges is None:
            ranges = [0, -1]
        start, end = ranges
        if not (start == 0 and end == -1):
            end = len(line) if end == -1 else end + 1
            line = line[start:end]
        stack = []
        i = 0
        if not isinstance(target, list):
            target = [target]
        target_lookup = self._build_token_lookup(target)
    
        while i < len(line):
            char = line[i]
    
            # quotes / brackets (nesting aware, a quote only closes the same quote)
            if self._step_encloser(char, stack, in_char1, in_char2):
                i += 1
                continue
    
            # Only check tokens that could possibly start with this character
            if not stack and char in target_lookup:
                for t in target_lookup[char]:
                    if line[i:i+len(t)] == t:
                        return True
    
            i += 1
    
        return False
        
    @staticmethod
    def _has_kw(argument):
        return any(isinstance(a, KwArg) for a in argument)

    def fill_defaults(self, fname, argument, arg, defaults, err_code):
        """
        Binds a call's arguments to the function's parameters.
        Handles positional arguments, keyword arguments (`f(a, c=val)`) and default values,
        so any parameter that has a default can be skipped. Returns (arguments, placeholder_names)
        - one value per parameter, in parameter order - or (None, None) after raising an error.
        `...` as a default is a placeholder: the parameter is bound to None and no datatype
        conversion is attempted on it. Defaults are evaluated at call time, so every call gets a fresh value.
        """
        names = [a.split(">", 1)[1].strip() if a.startswith("<") else a.strip() for a in arg if a != ""]
        total = len(names)
        required = 0
        for n in names:
            if n in defaults:
                break
            required += 1
        # `f()` reaches us as [''], which is "no arguments" once the first parameter is optional
        given = [] if (list(argument) == [''] and required == 0) else list(argument)
        positional = []
        kwargs = {}
        for a in given:
            if isinstance(a, KwArg):
                if a.name not in names:
                    self.error(143, fname, a.name)
                    return None, None
                if a.name in kwargs:
                    self.error(144, fname, a.name)
                    return None, None
                kwargs[a.name] = a.value
            elif kwargs:
                self.error(142, fname)
                return None, None
            else:
                positional.append(a)
        if len(positional) > total or (not kwargs and len(positional) < required):
            expected = total if required == total else f"{required} to {total}"
            self.error(err_code, fname, expected, len(given))
            return None, None
        for n in names[:len(positional)]:
            if n in kwargs:
                self.error(144, fname, n)
                return None, None
        result = list(positional)
        placeholders = set()
        for n in names[len(positional):]:
            if n in kwargs:
                result.append(kwargs[n])
            elif n in defaults:
                expr = defaults[n]
                if expr == "...":
                    result.append(None)
                    placeholders.add(n)
                else:
                    result.append(self.convert_arg(expr))
            else:
                self.error(145, fname, n)
                return None, None
        return result, placeholders

    # ---------------------------------------------------------------- generators (yield / next)
    def _block_has_yield(self, block):
        """True if a function body contains a `yield` of its own (yields inside nested functions/classes don't count)."""
        depth = 0
        skip_at = None
        opened = False
        for raw in block:
            line = raw.strip()
            delta = self._brace_delta(line)
            if skip_at is None:
                if _DEF_RE.match(line) or _CLASS_RE.match(line):
                    if "{" in line and delta == 0:
                        continue  # a definition that opens and closes on this one line
                    skip_at = depth
                    opened = delta > 0
                    depth += delta
                    continue
                if re.match(r'yield(\s|$)', line) and not re.match(r'yield\s*=(?!=)', line):
                    return True
                depth += delta
            else:
                depth += delta
                if depth > skip_at:
                    opened = True
                if opened and depth <= skip_at:
                    skip_at = None
        return False

    def _function_info(self, name, infunc):
        """Finds the stored definition of a user function the same way run_functions does."""
        if not infunc:
            return self.functions.get(name)
        scope = self.func_scope.get(self.func_name)
        if scope is None:
            scope = self.func_scope.get(self.og_fname)
        if scope is None:
            return None
        return scope["functions"].get(name)

    def _capture_state(self):
        state = {k: getattr(self, k) for k in _GEN_STATE}
        state["in_class"] = list(self.in_class)
        return state

    def _install_state(self, state):
        for k, v in state.items():
            setattr(self, k, v)
        self.in_class = list(state["in_class"])

    def _create_generator(self, name, provided_args, infunc, info):
        """Calling a function that contains `yield` doesn't run it: it checks the arguments and returns a generator."""
        arg = list(info['args'])
        defaults = info.get('defaults', {})
        argument = provided_args
        if defaults or self._has_kw(argument):
            bound, _ = self.fill_defaults(name, argument, arg, defaults, 12)
            if bound is None:
                return None
        elif len(argument) > len(arg) or len(argument) < len(arg):
            if len(argument) > 0 and len(arg) > 0 and not (argument[0] == '' and arg[0] == ''):
                self.error(12, name, len(arg), len(argument))
                return None
        # the generator starts from a fresh copy of "a function about to run" taken right now
        state = self._capture_state()
        state.update(
            original_var=[], global_scope=[], return_type=[], if_stack=[],
            traceback=dict(self.traceback),
            breaking=0, continuing=0, loop_stack=0, exec_fl=0,
            in_if=False, condition=False, if_executed=False,
            match=False, match_value=None, match_condition=False, og_match=False, case_fall_through=False,
            is_return=False, return_val=None, evals=False,
        )
        gen = VeyGenerator(self, name, list(argument), infunc, state)
        self.return_val = [gen]
        self.is_return = True
        return None

    def generator_next(self, gen):
        """
        Advances a generator to its next yield. Returns (value, True), or (None, False) when it is exhausted.
        The caller's interpreter state is parked, the generator's saved state (its program counter, scope,
        loop flags...) is installed, the generator runs, and then the two are swapped back.
        """
        if gen.running:
            self.error(150, gen.name)
            return None, False
        if gen.done:
            return None, False
        caller_state = self._capture_state()
        caller_attempt = self.attempt
        depth = len(self.gen_stack)
        try:
            self._install_state(gen.state)
            self.attempt = caller_attempt + gen.attempt_delta
            gen.running = True
            self.gen_stack.append(gen)
            gen.resume()
            gen.attempt_delta = self.attempt - caller_attempt
            gen.state = None if gen.done else self._capture_state()
        except BaseException:
            gen.done, gen.state = True, None  # cannot be resumed safely
            raise
        finally:
            del self.gen_stack[depth:]
            gen.running = False
            self._install_state(caller_state)
            self.attempt = caller_attempt
        if gen.exc is not None:
            exc, gen.exc = gen.exc, None
            raise exc
        if gen.done:
            return None, False
        return gen.value, True

    def handle_yield(self, instruction):
        """yield [value[, value...]] - hands a value out of the running generator and parks it right here."""
        if not self.gen_stack or self.in_func == 0:
            self.error(146)
            return
        gen = self.gen_stack[-1]
        arg = instruction[5:].strip()
        values = []
        if arg:
            for part in self.special_split(arg, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")):
                values.append(self.eval(part.strip(), {}, self.variables))
        rt = self.return_type[-1] if self.return_type else "<any>"
        if rt not in ("<any>", "void"):
            values = [self.datatype_convert(v, rt) for v in values]
        if any(self.Errors.values()):
            return  # evaluating the value failed, don't suspend
        value = None if not values else (values[0] if len(values) == 1 else tuple(values))
        gen.suspend(value)

    def _call_snapshot(self):
        return {
            "flags": {k: getattr(self, k) for k in ("is_pub", "is_priv", "breaking", "continuing", "loop_stack", "exec_fl", "in_func", "func_name", "og_fname", "Instructions", "cache")},
            "depths": {k: len(getattr(self, k)) for k in ("return_type", "original_var", "global_scope")},
            "in_class": list(self.in_class),
            "access": {k: v.get("access") for k, v in self.special.items() if isinstance(v, dict)},
            # only needed when the call does not finish
            "variables": self.variables, "constants": dict(self.constants),
            "pointer": (self.cnt, self.og_c), "traceback": dict(self.traceback),
            "recursion_md": {k: list(v) for k, v in self.recursion_md.items()},
        }

    def _restore_call(self, snap, completed):
        for k, v in snap["flags"].items():
            setattr(self, k, v)
        for k, depth in snap["depths"].items():
            del getattr(self, k)[depth:]
        self.in_class = snap["in_class"]
        for k, v in snap["access"].items():
            if v is None:
                self.special[k].pop("access", None)
            else:
                self.special[k]["access"] = v
        if not completed:  # rejected arguments or an exception: undo the half-made call
            self.variables, self.constants = snap["variables"], snap["constants"]
            self.cnt, self.og_c = snap["pointer"]
            self.traceback.clear(); self.traceback.update(snap["traceback"])
            self.recursion_md = snap["recursion_md"]

    def run_functions(self, name, provided_args, infunc, _gen_run=False):
        snap, done = self._call_snapshot(), []
        try:
            return self._run_functions(name, provided_args, infunc, _gen_run, done)
        finally:
            self._restore_call(snap, bool(done))

    def run_methods(self, name, m_name, object, object_name, provided_args, infunc, obj_name=None, isstatic=False):
        snap, done = self._call_snapshot(), []
        try:
            return self._run_methods(name, m_name, object, object_name, provided_args, infunc, obj_name, isstatic, done)
        finally:
            self._restore_call(snap, bool(done))

    def _run_functions(self, name, provided_args, infunc, _gen_run, done):
        """
        runs a user defined function and process its arguments as variables,
        it also has a scope system where variables are refreshed but you can still access global variables
        the original variables in the main program are untouched
        """
        if not _gen_run:
            _info = self._function_info(name, infunc)
            if _info is not None and _info.get("is_gen"):
                # a function with `yield`: calling it just builds the generator
                return self._create_generator(name, provided_args, infunc, _info)
        og_cond = self.is_priv
        og_cond1 = self.is_pub
        og_loop_md = (self.breaking, self.continuing, self.loop_stack, self.exec_fl)
        self.breaking, self.continuing, self.loop_stack, self.exec_fl = 0, 0, 0, 0
        
        if not infunc:
            block = self.functions[name]['block']
            count = self.functions[name]['end']
            argument = provided_args
            arg = self.functions[name]['args']
            ogc = self.functions[name]['ogc']
            count_ogc = self.functions[name]['end ogc']
            defaults = self.functions[name].get('defaults', {})
            self.return_type.append(self.functions[name]["datatype"])
            self.is_pub = True
            self.is_priv = False
        else:
            _scope = self.func_scope[self.func_name] if self.func_name in self.func_scope.keys() else self.func_scope[self.og_fname]
            defaults = _scope["functions"][name].get('defaults', {})
            if self.func_name in self.func_scope.keys():
                block = self.func_scope[self.func_name]["functions"][name]['block']
                count = self.func_scope[self.func_name]["functions"][name]['end']
                arg = self.func_scope[self.func_name]["functions"][name]['args']
                ogc = self.func_scope[self.func_name]["functions"][name]['ogc']
                count_ogc = self.func_scope[self.func_name]["functions"][name]['end ogc']
                self.return_type.append(self.func_scope[self.og_fname]["functions"][name]["datatype"])
            else:
                block = self.func_scope[self.og_fname]["functions"][name]['block']
                count = self.func_scope[self.og_fname]["functions"][name]['end']
                arg = self.func_scope[self.og_fname]["functions"][name]['args']
                ogc = self.func_scope[self.og_fname]["functions"][name]['ogc']
                count_ogc = self.func_scope[self.og_fname]["functions"][name]['end ogc']
                self.return_type.append(self.func_scope[self.og_fname]["functions"][name]["datatype"])
            argument = provided_args
            self.is_priv = True
            self.is_pub = False
        placeholders = set()
        if defaults or self._has_kw(argument):
            argument, placeholders = self.fill_defaults(name, argument, arg, defaults, 12)
            if argument is None:
                self.is_pub, self.is_priv = og_cond1, og_cond
                self.breaking, self.continuing, self.loop_stack, self.exec_fl = og_loop_md
                self.return_type.pop()
                return None
        elif len(argument) > len(arg) or len(argument) < len(arg):
            if len(argument) > 0 and len(arg) > 0 and not (argument[0] == '' and arg[0] == ''):
                self.error(12, name, len(arg), len(argument))
                return None
        self.cnt = 0
        self.og_c = ogc + 1
        point = self.cnt
        self.in_func += 1 # for nested function calls
        if '' in arg:
            del arg[0]
        
        isrecursive = False
        if name in self.recursion_md:
            tname = self.recursion_md[name][0]
            tname += "<" + str(self.recursion_md[name][1]) + ">"
            self.traceback[tname] = [self.og_c, self.Instructions[self.cnt]]
            self.recursion_md[name][1] += 1
            isrecursive = True
        else:
            tname = name
            self.traceback[tname] = [self.og_c, self.Instructions[self.cnt]]
            self.recursion_md[tname] = [name, 0]
        self.original_var.append(copy.deepcopy(self.variables))
        self.global_scope.append(set())
        self.variables = {}
        
        og_cache = self.cache
        self.cache = {
            "eval": {},
            "func": {},
            "class": {},
            "cond": {}
        }
        
        past_name = self.og_fname
        og_name = self.func_name
        self.og_fname = self.func_name
        self.func_name = name
        original_inst = self.Instructions
        for value, n in zip(argument, arg):
            if n.startswith("<"):
                types = n.split(">", 1)
                n = types[1]
                if n.strip() not in placeholders:
                    value = self.datatype_convert(value, types[0][1:].strip())
        
            if isinstance(value, (list, dict, Array, Vector, HashMap)):
                value = copy.deepcopy(value)
        
            self.variables[n.strip()] = value
            self.constants[n.strip()] = [True, value]
            
        self.process_vars()
        code = self.prep_exec(block)
        self.exec_block(code, count)
        self.global_vars()
        self.variables = self.original_var.pop()
        self.global_scope.pop()
        self.variables.update(self.public)
        self.in_func -= 1
        if self.return_type:
            self.return_type.pop()
        if infunc:
            if self.func_name in self.func_scope.keys():
                self.func_scope[self.func_name]["variables"] = self.variables.copy()
            else:
                self.func_scope[self.og_fname]["variables"] = self.variables.copy()
        self.func_name = og_name
        self.og_fname = past_name
        self.Instructions = original_inst
        self.cache = og_cache
        self.cnt = count
        self.og_c = count_ogc
        self.is_priv = og_cond
        self.is_pub = og_cond1
        self.breaking, self.continuing, self.loop_stack, self.exec_fl = og_loop_md
        if isrecursive:
            self.recursion_md[name][1] -= 1
        del self.traceback[tname]
        done.append(True)
        return
        
    def _run_methods(self, name, m_name, object, object_name, provided_args, infunc, obj_name, isstatic, done):
        """
        almost the same code as run_function (because it is)
        but with a different responsibility... (which is just running user defined functions but cooler)
        """
        block = self.classes[name]["methods"][m_name]['block']
        count = self.classes[name]["methods"][m_name]['end']
        arg = self.classes[name]["methods"][m_name]['args'].copy()
        defaults = self.classes[name]["methods"][m_name].get('defaults', {})
        ogc = self.classes[name]["methods"][m_name]['ogc']
        count_ogc = self.classes[name]["methods"][m_name]['end ogc']
        self.return_type.append(self.classes[name]["methods"][m_name]["datatype"])
        argument = provided_args
        self.special[name]["access"] = True
        self.cnt = 0
        self.og_c = ogc + 1
        self.func_name = name
        point = self.cnt
        og_loop_md = (self.breaking, self.continuing, self.loop_stack, self.exec_fl)
        self.breaking, self.continuing, self.loop_stack, self.exec_fl = 0, 0, 0, 0
        placeholders = set()
        if defaults or self._has_kw(argument):
            argument, placeholders = self.fill_defaults(m_name, argument, arg, defaults, 13)
            if argument is None:
                self.return_type.pop()
                self.breaking, self.continuing, self.loop_stack, self.exec_fl = og_loop_md
                return None
        elif len(argument) > len(arg) or len(argument) < len(arg):
            if len(argument) > 0 and len(arg) > 0 and not (argument[0] == '' and arg[0] == ''):
                self.error(13, m_name, len(arg), len(argument))
                return None
        self.traceback[m_name] = self.og_c
        isrecursive = False
        if m_name in self.recursion_md:
            tname = self.recursion_md[m_name][0]
            tname += "<" + str(self.recursion_md[m_name][1]) + ">"
            self.traceback[tname] = [self.og_c, self.Instructions[self.cnt]]
            self.recursion_md[m_name][1] += 1
            isrecursive = True
        else:
            tname = m_name
            self.traceback[tname] = [self.og_c, self.Instructions[self.cnt]]
            self.recursion_md[tname] = [name, 0]
            
        self.original_var.append(self.variables.copy())
        self.global_scope.append(set())
        og_var = self.variables.copy()
        og_const = self.constants.copy()
        self.variables = {}
        if object:
            self.variables = self.objects[object_name]["variables"].copy()
        elif not isstatic:
            self.variables = self.classes[name]["variables"].copy()
        past_name = self.og_fname
        og_name = self.func_name
        self.og_fname = self.func_name
        self.func_name = name
        self.in_class[4] = isstatic
        self.in_class[2] = object_name
        self.in_class[1] = True
        self.in_class[0] = name
        
        og_cache = self.cache
        self.cache = {
            "eval": {}, # for evaluation
            "func": {},
            "class": {},
            "cond": {}, # for conditions
        }
        
        self.in_func += 1
        original_inst = self.Instructions
        for value, n in zip(argument, arg):
            if n.startswith("<"):
                types = n.split(">", 1)
                n = types[1]
                if n.strip() not in placeholders:
                    value = self.datatype_convert(value, types[0][1:].strip())
            
            if isinstance(value, (list, dict, Array, Vector, HashMap)):
                value = copy.deepcopy(value)
            
            self.variables[n.strip()] = value
            if object and not isstatic:
                self.objects[object_name]["variables"][n.strip()] = value
            self.constants[n.strip()] = [True, value]
        if not isstatic:
            for k in self.variables.keys():
                if k in self.special[name]["variables"].keys():
                    if object:
                        self.objects[object_name]["variables"][k] = self.variables[k]
                    else:
                        self.classes[name]["variables"][k] = self.variables[k]
            self.process_vars()
        code = self.prep_exec(block)
        self.exec_block(code, count)
        if obj_name:
            self.objects[obj_name]["variables"] = self.variables.copy()
        if self.in_func == 0:
            self.variables = self.original_var.pop()
            self.global_scope.pop()
            self.variables.update(og_var)
            self.Instructions = original_inst
            self.cnt = count
            if self.return_type:
                self.return_type.pop()
            done.append(True)
            return self.return_val
        self.func_name = og_name
        self.constants = og_const
        self.og_fname = past_name
        self.global_vars()
        
        self.variables = self.original_var.pop()
        self.global_scope.pop()
        self.variables.update(og_var)
        self.in_func -= 1
        if self.return_type:
            self.return_type.pop()
        if self.in_func <= 0:
            self.in_class = [None, False, None, False, False]
        self.Instructions = original_inst
        self.cache = og_cache
        self.cnt = count
        self.og_c = count_ogc
        self.breaking, self.continuing, self.loop_stack, self.exec_fl = og_loop_md
        if tname in self.traceback:
            if isrecursive:
                self.recursion_md[m_name][1] -= 1
            del self.traceback[tname]
        done.append(True)
        return
    
    def _split_index_chain(self, text):
        """
        Parses `name[addr1][addr2]...[addrN]` into (name, [addr1, addr2, ...]).
        Bracket/quote aware, so an address expression can itself contain
        nested brackets or quoted strings (e.g. name["a"][b[0]]).
        Used by the `load` keyword to support extended/nested indexing.
        """
        text = text.strip()
        first = None
        inside_char = False
        for i, ch in enumerate(text):
            if inside_char:
                if ch == inside_char:
                    inside_char = False
                continue
            if ch in ('"', "'"):
                inside_char = ch
                continue
            if ch == "[":
                first = i
                break
        if first is None:
            return text, []
        name = text[:first].strip()
        addrs = []
        i = first
        n = len(text)
        while i < n and text[i] == "[":
            depth = 1
            j = i + 1
            inside_char = False
            while j < n and depth > 0:
                ch = text[j]
                if inside_char:
                    if ch == inside_char:
                        inside_char = False
                elif ch in ('"', "'"):
                    inside_char = ch
                elif ch == "[":
                    depth += 1
                elif ch == "]":
                    depth -= 1
                j += 1
            addrs.append(text[i + 1:j - 1].strip())
            i = j
        return name, addrs

    def load(self, name, addr_chain, value):
        """
        handles list assignments in the past, but now it both handles
        list, dictionary, and mutable-string assignments, including
        extended/nested indexing through chains of iterables and/or
        dictionaries (e.g. name[i][j], name["a"]["b"][i], etc.)

        `addr_chain` is a list of one or more raw (unevaluated) index/key
        expressions, evaluated left to right as we walk into the structure.
        """
        if name in self.variable_info and self.variable_info[name]["constant"]:
            self.error(117)
            return
        var = self.variables[name]
        value = self.eval(value, {}, self.variables)
        evaluated_addrs = [self.eval(a, {}, self.variables) for a in addr_chain]

        # walk down to the container that directly holds the final target
        path = [var]
        for depth in range(len(evaluated_addrs) - 1):
            container = path[-1]
            addr = evaluated_addrs[depth]
            if isinstance(container, (dict, HashMap)):
                if addr not in container:
                    self.error(75, addr, name)
                    return
                path.append(container[addr])
            elif isinstance(container, (list, Vector, Array)):
                try:
                    idx = int(addr)
                except (TypeError, ValueError):
                    self.error(14, name, len(container), addr)
                    return
                if idx < 0 or idx >= len(container):
                    self.error(14, name, len(container), idx)
                    return
                path.append(container[idx])
            elif isinstance(container, str):
                # a string can only ever be a leaf value, it can't be
                # indexed into any further down an extended index chain
                self.error(15, name, type(container))
                return
            else:
                if not self.attempt:
                    self.error(15, name, type(container))
                return

        target = path[-1]
        last_addr = evaluated_addrs[-1]

        def write_back(new_value):
            # strings are immutable, so a string leaf reached through a chain
            # can't be mutated in place - the rebuilt string has to be written
            # back into whatever holds it: the variable itself (chain length
            # 1) or the parent container one level up
            if len(path) == 1:
                self.variables[name] = new_value
                return
            parent = path[-2]
            key = evaluated_addrs[-2]
            if isinstance(parent, (dict, HashMap)):
                parent[key] = new_value
            else:
                parent[int(key)] = new_value

        if isinstance(target, (list, dict, HashMap, Vector, Array)):
            if isinstance(target, (dict, HashMap)):
                target[last_addr] = value
            else:
                try:
                    idx = int(last_addr)
                except (TypeError, ValueError):
                    self.error(14, name, len(target), last_addr)
                    return
                if idx < 0 or idx >= len(target):
                    self.error(14, name, len(target), idx)
                    return
                target[idx] = value
            return
        elif isinstance(target, str):
            # strings are Immutable=True by default via .immutable(), or
            # variable_info's default False if never explicitly set/toggled.
            # This is independent of "constant" - a full reassignment
            # (string = "new value") is never blocked by this flag.
            # This immutability check only applies at the top level - once
            # inside a container, the string is just a value being replaced.
            if len(path) == 1 and self.variable_info.get(name, {}).get("Immutable", False):
                self.error(98, name)
                return
            try:
                idx = int(last_addr)
            except (TypeError, ValueError):
                self.error(14, name, len(target), last_addr)
                return
            if idx < 0 or idx >= len(target):
                self.error(14, name, len(target), idx)
                return
            # splices `value` in at idx, replacing exactly one character -
            # value can be a single char or a longer string, in which case
            # the result string grows instead of a 1:1 char swap
            new_str = target[:idx] + str(value) + target[idx + 1:]
            write_back(new_str)
            if len(path) == 1 and name in self.constants and self.constants[name][0]:
                self.constants[name][0] = False
            return
        else:
            if not self.attempt:
                self.error(15, name, type(target))
            return
    
    def datatype_keyword(self, instruction, acc="pub", dt=None, token=None, ismap=False, isclass=False):
        if dt in ["array", "vector", "map"]:
            data_type = dt
        else:
            typed = self.parse_typed_container(instruction)
            if typed is False:
                return
            if typed is not None:
                data_type, token, instruction = typed
            else:
                line = instruction.split(" ", 1)
                data_type = line[0].strip()
                instruction = line[1].strip()
                if data_type in ("array", "vector") and not instruction.startswith("func "):
                    self.error(163, f"{data_type} {instruction}", data_type)
                    return
        if self.special_find(instruction, "=", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")):
            name = instruction.split("=", 1)[0].strip()
            self.assign_variable(instruction, dt=data_type, token=token, ismap=ismap)
            if acc == "pub" and self.in_class[1]:
                if isclass:
                    self.classes[self.in_class[0]]["variables"][name] = self.variables[name]
                else:
                    self.special[self.in_class[0]]["variables"][name] = True
                self.process_vars()
            elif acc == "priv" and self.in_class[1]:
                self.special[self.in_class[0]]["variables"][name] = False
                self.process_vars()
        elif instruction.startswith("func "):
            self.function_creation(instruction, acc, data_type, isclass)
    
    def function_creation(self, instruction, acc_type, dt="<any>", isclass=False, isstatic=False, protected=False):
        types = acc_type
        start = self.cnt
        ogc = self.og_c
        arg = instruction[5:-1] if instruction.endswith('{') else instruction[5:]
        arg = arg.rstrip("{").strip()
        arg = arg[:-1].split('(', 1)
        name = arg[0]
        # split on commas outside strings/brackets so defaults like [1, 2] survive
        raw_args = self.special_split(arg[1], ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
        func_arg = []
        defaults = {}  # parameter name -> raw default expression (`...` = placeholder)
        seen_default = False
        for a in raw_args:
            a = a.strip()
            default_expr = None
            if a and self.special_find(a, "=", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")):
                a, default_expr = a.split("=", 1)
                a = a.strip()
                default_expr = default_expr.strip()
                if default_expr == "":
                    self.error(141, a, name)
                    return
            if " " in a and a.startswith(tuple(self.datatypes)):
                arg_type = a.split(" ", 1)
                dtype = "<" + arg_type[0].strip() + ">"
                pname = arg_type[1].strip()
                func_arg.append(dtype + pname) # argument type
            else:
                if a and any(ch in a for ch in self.forbiden_chars):
                    self.error(72, a, name)  # new error code, see below
                    return
                pname = a
                func_arg.append(a)
            if default_expr is not None:
                defaults[pname] = default_expr
                seen_default = True
            elif seen_default and pname:
                self.error(140, name, pname)
                return
        block, count, eogc = self.get_block()
        is_gen = self._block_has_yield(block)
        if is_gen and isclass:
            self.error(147, name)
            return
        if types == "pub":
            if isclass:
                self.classes[self.in_class[0]]["methods"][name] = {'block': block, 'args': func_arg, 'end': count, 'start': start, "ogc": ogc, "end ogc": eogc, "datatype": dt, "type": acc_type, "isstatic": isstatic, "defaults": defaults}
                if isstatic:
                    self.classes[self.in_class[0]]["static"]["methods"].append([name])
            else:
                self.functions[name] = {'block': block, 'args': func_arg, 'end': count, 'start': start, 'ogc': ogc, 'end ogc': eogc, 'datatype': dt, 'defaults': defaults, 'is_gen': is_gen}
        else:
            if isclass:
                self.classes[self.in_class[0]]["methods"][name] = {'block': block, 'args': func_arg, 'end': count, 'start': start, "ogc": ogc, "end ogc": eogc, "datatype": dt, "type": acc_type, "defaults": defaults}
            else:
                self.functions[name] = {'block': block, 'args': func_arg, 'end': count, 'start': start, 'ogc': ogc, 'end ogc': eogc, 'datatype': dt, 'defaults': defaults, 'is_gen': is_gen}
                if self.func_name not in self.func_scope.keys():
                    self.func_scope[self.func_name] = {"variables": {}, "functions": {}, "classes": {}}
                self.func_scope[self.func_name]["functions"][name] =  {'block': block, 'args': func_arg, 'end': count, 'start': start, 'ogc': ogc, 'end ogc': eogc, 'defaults': defaults, 'is_gen': is_gen}
                self.func_scope[self.func_name]['functions'].update(self.functions)
                self.func_scope[self.func_name]['functions'][name]['datatype'] = dt
        if protected:
            self.protected[name] = ["public" if acc_type in ["pub", "plain"] else "private", VeyFunction]
        self.cnt = count - 1
        self.og_c = eogc
    
    def update_traceback(self):
        name = list(self.traceback.keys())[-1]
        self.traceback[name] = [self.og_c, self.Instructions[self.cnt]]
        
    def execute_functions(self, instruction):
        """where lines are processed through
        but further down the code, the lines breaks up into smaller and smaller peices
        where the code understands it with the help of other functions like
        self.assign_variable() and self.eval()
        
        so that means there is a layer of parsing the program does instead of doing it by once
        this is the first layer, where lines are checked to where they should execute,
        this is where keywords are executed aswell, if keywords weren't checked, it checks if it's a variable assignment
        if not, it checks if it's using a built in method (without variable assignment)
        then checks if it's using a library function
        then only says SyntaxError
        
        Layer 1 of parsing
        """
        if isinstance(instruction, list):
            instruction = instruction[0].strip()
        else:
            instruction = instruction.strip()
        
        # identifies if it's variable assignment, function call, or a keyword
        syntax_type = "keyword"
        if "=" in instruction and self.special_find(instruction, "=", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")):
            syntax_type = "assignment"
        elif instruction.startswith(instruction + "("):
            syntax_type = "function"
        
        if not instruction:
            return
            
        elif instruction.startswith('/<'): pass # programming language's comment syntax

        elif instruction.startswith(('{', '}')): pass # because it may be a peice of a code block
                    
        elif instruction == 'pass' and not syntax_type in ["assignment", "function"]:
            return # passes instructions, usefull for placeholders
        
        elif (instruction + "(").startswith(tuple(self.pbi)):
            return self.plain_builtins(instruction)
        
        elif syntax_encloser.has_sse(instruction, self):
            parsed = self.process_sse(instruction)
            return
        
        elif instruction.startswith('inherit ') and self.in_class[1]:
            """
            used in classes, especially polymorphism/inheritance of other classes, or Parent class
            usage example:
                
                inherit method_name from Parent_class_name()
                
            Parent class must be apart in the Child class inheritance list, if not, do
            class Child_class(Parent_class) {
                ...
            }
            """
            arg = instruction[8:].strip().split(" from ", 1)
            method = arg[0].strip() # like <const>
            classes = arg[1].strip() # like Parent()
            arg = method[:-1].split('(', 1)
            method = arg[0].strip()
            argument = self.special_split(arg[1].strip(), ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
            c_class = copy.deepcopy(self.classes[self.in_class[0]])
            if classes not in c_class["inherits"]:
                self.error(16, classes, self.in_class[0])
                return
            p_class = c_class["inherits"][c_class["inherits"].index(classes)]
            p_info = copy.deepcopy(self.classes[p_class])
            if method in p_info["methods"].keys():
                args = [self.convert_arg(arg.strip()) for arg in argument]
                self.classes[p_class]["methods"][syntax_encloser.MethodSSE.name_for("constructor")]["end"] = self.cnt + 1
                c_name = self.in_class[0]
                self.run_methods(p_class, method, False, p_class, argument, False)
                # gets variables
                inherits = copy.deepcopy(self.classes[p_class])
                self.classes[c_name]["variables"].update(inherits["variables"])
                for name in inherits["methods"].keys():
                    if name not in self.classes[c_name]["methods"].keys():
                        self.classes[c_name]["methods"][name] = inherits["methods"][name]
                self.in_class[0] = c_name
                self.in_class[1] = True
                self.cnt -= 1
                self.og_c -= 1
            else:
                self.error(17, method, classes)
            return
            
        elif instruction.startswith('load '):
            """
            this is a separate keyword used for loading iterables with a value to one of its items/address, or for changing mutable strings
            this can be used on strings, lists, tuples, dynamic maps (dict), hash maps, hash sets, array, vector
            
            usage case
            for vector, array, list, sets, mutable strings:
                load name[index] = value
            
            for maps:
                load name[key_name] = value
            creates a new key if that key does not exist, unlike the other iterables
            although hash maps (a map with a fixed key size) you cannot add or remove keys

            extended (nested) indexing is also supported, chaining as many
            indices/keys as needed, in any mix of indices and keys:
                load name[index][index] = value
                load name["key"]["key"][index] = value
            """
            instruction = instruction[5:]
            part = instruction.split("=", 1)
            value = part[1].strip()
            name, addr_chain = self._split_index_chain(part[0].strip())
            if name not in self.variables:
                self.error(18, name)
                return None
            elif not addr_chain:
                self.error(1, "load " + part[0].strip())
                return None
            else:
                self.load(name, addr_chain, value)
        
        elif instruction.strip() == "break" and not syntax_type in ["assignment", "function"]:
            # breaks out of a loop
            if self.exec_fl <= 0:
                self.error(19)
                return None
            self.breaking -= 1
            return
            
        elif instruction.strip() == 'continue' and not syntax_type in ["assignment", "function"]:
            # continues the loop, in a loop
            if self.exec_fl <= 0:
                self.error(20)
                return None
            self.continuing -= 1
            return
            
        elif instruction.startswith('while '):
            """
            this is the language's while loop, this loops a peice of code if the condition is true
            the condition must be enclosed with parenthesis, boolean operations mustbe outside the parenthesis (but keyword boolean operstions still works only on expressions)
            if the condition is false, the loop ends and moves to the next program below the code block (defined by { })
            
            usage example:
                while (condition)
                {
                    ...
                }
            """
            point = 0
            ogc = self.og_c
            block, count, eogc = self.get_block()
            condition = instruction[6:-1] if instruction.endswith('{') else instruction[6:]
            try:
                error_testing = self.run_condition(condition)
            except Exception:
                self.error(86)
                return
            self.exec_fl += 1
            self.loop_stack += 1
            self.continuing += 1
            self.breaking += 1
            code = self.prep_exec(block)
            while self.run_condition(condition):
                if any(a for a in list(self.Errors.values())):
                    break
                self.og_c = ogc
                self.exec_block(code, count)
                if self.is_return:
                    break
                if self.continuing < self.loop_stack:
                    self.continuing += 1
                    continue
                if self.breaking < self.loop_stack:
                    self.loop_stack -= 1
                    self.continuing -= 1
                    break
                    
            self.exec_fl -= 1
            self.loop_stack -= 1
            self.breaking -= 1
            self.continuing -= 1
            self.cnt = count
            self.og_c = eogc
        
        elif re.match(r'yield(\s|$)', instruction) and not re.match(r'yield\s*=(?!=)', instruction):
            # turns the function into a generator: hands a value out and parks the function at this line
            # until next() is called on its generator again
            self.handle_yield(instruction)
            return

        elif instruction.startswith("next(") and instruction.endswith(")") and syntax_type != "assignment":
            # next(generator) used as a statement, advances it and drops the value
            self.assign_variable("<<next>> = " + instruction, fromsystem=True)
            self.variables.pop("<<next>>", None)
            return

        elif (instruction.startswith('return') and self.in_func > 0 or instruction.startswith('return') and self.in_class[1] and self.in_func > 0) and not syntax_type in ["assignment", "function"]:
            """
            this returns a value only when with in a function, this is used on variable assignments, when calling the function is needed.
            This can also support multiple return values (packaging, unpackaging), or you can use this as a plain exit code for the function
            
            usage examples:
                return
                return variable
                return expression
                return value1, value2, value3
            """
            self.return_val = {}
            arg = instruction[7:].strip()
            arg = self.special_split(arg, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
            v = []
            for var in arg:
                value = self.eval(var, {}, self.variables)
                if not self.return_type:
                    v.append(value)
                    continue
                rt = self.return_type[-1]
                if rt != "<any>":
                    value = self.datatype_convert(value, rt)
                v.append(value)
            self.return_val = v
            self.return_cache = v
            self.is_return = True
            return
        
        elif instruction.startswith('return') and self.in_func == 0 and not syntax_type in ["assignment", "function"]:
            # this is just a check whether return was used outside a function
            self.error(89)
            
        elif instruction.startswith('global ') and self.in_func:
            """
            uses a variable outside the global scope, and can modify the original value of the variable
            """
            arg = instruction[7:].strip()
            if arg not in self.original_var[-1]:
                self.error(21, arg)
                return None
            # Record the explicit declaration so `global_vars()` knows this name
            # is intentionally shared with the caller scope.
            if self.global_scope:
                self.global_scope[-1].add(arg)
            self.variables[arg] = self.original_var[-1][arg]
            
        elif instruction.startswith('if '):
            """
            the if statement of the programming language, this runs a code if its given condition is True
            else if the condition is false, it looks for the next else/else if statement before running the next none-branching code below the code block
            this must follow the main condition format, which is enclosed parenthesis
            
            usage example:
                if (condition) {
                    ...
                }
            """
            self.condition = False
            self.if_executed = False
            self.in_if = True
            condition = instruction[2:-1].strip() if instruction.endswith('{') else instruction[2:].strip()
            block, count, eogc = self.get_block()
            cond = self.run_condition(condition)
            if cond:
                self.condition = True
                self.if_executed = True
                self.run_branch(block, count)
                # chain is done: skip every remaining else if / else, then reset the flags
                count, eogc, _ = self.skip_chain(count, eogc, stop_at_else=False)
                self.in_block, self.condition = 0, False
                self.in_if = False
                self.if_executed = False
                self.cnt = count - 1
                self.og_c = eogc - 1
                return
            else:
                self.condition = False
                # jump to the next else if / else of this chain (or past the chain if there is none)
                count, eogc, ended = self.skip_chain(count, eogc, stop_at_else=True)
                if ended:
                    self.in_block, self.in_if = 0, False
                self.cnt = count - 1
                self.og_c = eogc - 1
                return
        elif instruction.startswith('else'):
            """
            this is two keywords depending on usage, which is
            else if and else statements.
            
            This runs code after the first if statement is False
            for else if. It runs its code only if its condition is True,
            for else, it runs unconditionaly after an if or else it statement code block did not run.
            """
            arg = instruction[4:].strip()
            arg = arg[:-1] if arg.endswith('{') else arg
            # else if statement
            if arg.startswith('if') and not self.condition:
                condition = arg[2:]
                if not self.in_if:
                    self.error(22)
                    return None
                else:
                    block, count, eogc = self.get_block()
                    cond = self.run_condition(condition)
                    self.in_if = True
                    if cond and not self.if_executed:
                        self.condition = True
                        self.if_executed = True
                        self.run_branch(block, count)
                        count, eogc, _ = self.skip_chain(count, eogc, stop_at_else=False)
                        self.in_block, self.condition = 0, False
                        self.in_if = False
                        self.if_executed = False
                        self.cnt = count - 1
                        self.og_c = eogc - 1
                    else:
                        self.condition = False
                        count, eogc, ended = self.skip_chain(count, eogc, stop_at_else=True)
                        if ended:
                            self.in_block, self.in_if = 0, False
                        self.cnt = count - 1
                        self.og_c = eogc - 1
                        return
            else:
                # else statement
                block, count, eogc = self.get_block()
                if not self.in_if:
                    self.error(23)
                    return None
                elif self.condition:
                    self.cnt = count - 1
                    self.og_c = eogc - 1
                else:
                    self.in_if = False
                    self.run_branch(block, count)
                    self.cnt = count - 1
                    self.og_c = eogc - 1
            
        
        # for loops (for each and loops)
        elif instruction.startswith('for '):
            """
            a for loop, this loops through iterables and executes a code using the item it iterates to
            it could also unpack items (tuples only)
            
            usage example
                for variable in iterable {
                    ...
                }
            """
            arg = self.special_split(instruction[4:], " in ", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"), False, 1)
            if len(arg) < 2 or not arg[0].strip() or not arg[1].strip():
                self.error(85)
                return None
            iter, arg = arg[1].strip(), arg[0].strip()
            if iter.endswith('{'):
                iter = iter[:-1].strip()
            if iter.startswith("range(") and iter.endswith(")"):
                iterable = list(self.ran(iter))
            elif iter.startswith("call ") or self._is_bare_call(iter):
                # `for x in some_function(...)`, mostly used with generators
                self.assign_variable("<<for_iter>> = " + iter, fromsystem=True)
                iterable = self.variables.pop("<<for_iter>>", None)
                if any(self.Errors.values()):
                    return None
            else:
                iterable = self.eval(iter, {}, self.variables)
            if isinstance(iterable, str):
                iterable = list(iterable)
            if not isinstance(iterable, (list, tuple, dict, set, range, frozenset, str, VeyGenerator)):
                self.error(87, self.types(iterable, "c"))
                return None
            # variable check
            if "," in arg:
                arg = [a.strip() for a in arg.split(",")]
            islist = isinstance(arg, list)
            ogc = self.og_c
            block, count, eogc = self.get_block()
            self.loop_stack += 1
            self.exec_fl += 1
            self.continuing += 1
            self.breaking += 1
            for cnt, val in enumerate(iterable):
                if any(a for a in list(self.Errors.values())):
                    break
                if not islist:
                    self.variables[arg] = val
                else:
                    for var, v in zip(arg, val):
                        self.variables[var] = v
                self.process_vars()
                self.og_c = ogc
                code = self.prep_exec(block)
                self.exec_block(code, count)
                if self.is_return:
                    break
                if self.continuing < self.loop_stack:
                    self.continuing += 1
                    continue
                if self.breaking < self.loop_stack:
                    self.loop_stack -= 1
                    self.continuing -= 1
                    break
            self.exec_fl -= 1
            self.loop_stack -= 1
            self.breaking -= 1
            self.continuing -= 1
            self.cnt = count - 1
            self.og_c = eogc - 1
        
        elif veyl_builtins.is_single_call(self, instruction):
            veyl_builtins.evaluate(self, instruction)
            self.process_vars()
            return
        
        elif instruction.startswith('call ') or self._is_bare_call(instruction):
            # calls a user defined function (also supports class methods, both inside a class and outside)
            # supports both the explicit `call func_name(args)` form and the
            # bare `func_name(args)` / `obj.method(args)` form
            
            body = instruction[5:-1] if instruction.startswith('call ') else instruction[:-1]
            arg = self.special_split(body, "(", ("'", '"'), ("'", '"'), False, 1)
            name = arg[0]
            polymorph = False
            isclass = False
            object_name = None
            called = False
            if any(name.startswith(aa+".") for aa in list(self.variables.keys())):
                try:
                    polymorph = True
                    name = name.split(".")
                    object_name = name[0].strip()
                    name = self.eval(name[0], {}, self.variables) + "." + name[1]
                except Exception:
                    name = arg[0]
                    
            if any(name == a for a in list(self.class_callers.keys())) or any(name.startswith(a) for a in list(self.classes.keys())):
                name = name.strip().split(".")
                m_name = name[1]
                if any(name[0].startswith(a) for a in list(self.class_callers.values())):
                    if polymorph:
                        for i in list(self.class_callers.keys()):
                            if self.class_callers[i] == name[0]:
                                name = self.class_callers[i]
                    else: name = self.class_callers[name[0]]
                else: name = name[0]
                if m_name not in self.classes[name]["methods"].keys():
                    self.error(64, m_name, name)
                    return
                if self.classes[name]["methods"][m_name].get("type") == "priv":
                    self.error(71, m_name, name)
                    return
                args = self.special_split(arg[1], ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                args = [self.convert_arg(arg.strip()) for arg in args]
                og = self.variables
                self.variables = self.classes[name]["variables"]
                self.classes[name]["methods"][m_name]["end"] = self.cnt
                isclass = object_name is None
                called = True
                self.run_methods(name, m_name, object_name is not None, object_name, args, False, self.classes[name]["methods"][m_name]["isstatic"])
                self.variables = og
                if self.is_return:
                    self.is_return = False
                    self.return_val = None
            
            elif self.in_class[1] and name in self.classes[self.in_class[0]]["methods"].keys():
                # runs class methods within the class itself
                m_name = name.strip()
                class_n = self.in_class[0]
                current_obj = self.in_class[2]  # None if running on the class itself (static), else the instance name
                classes = self.classes[class_n]
                args = self.special_split(arg[1], ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                args = [self.convert_arg(arg.strip()) for arg in args]
                classes["methods"][m_name]["end"] = self.cnt
                called = True
                self.run_methods(
                    class_n, m_name,
                    current_obj is not None,
                    current_obj if current_obj is not None else class_n,
                    args, False,
                    obj_name=current_obj
                )
                if self.is_return:
                    self.is_return = False
                    self.return_val = None
                
            elif name in list(self.functions.keys()):
                a = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                a = [self.convert_arg(ar.strip()) for ar in a]
                self.functions[name]['end'] = self.cnt
                self.functions[name]['end ogc'] = self.og_c
                called = True
                self.run_functions(name, a, False)
                if self.is_return:
                    self.is_return = False
                    self.return_val = None
                
            elif self.in_func:
                if self.is_priv and name in list(self.func_scope.keys()) or self.is_pub and self.func_name in list(self.func_scope.keys()):
                    a = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                    a = [self.convert_arg(ar.strip()) for ar in a]
                    ending = self.cnt
                    end_ogc = self.og_c
                    if self.is_priv:
                        self.func_scope[self.og_fname]["functions"][name]['end'] = self.cnt
                        self.func_scope[self.og_fname]["functions"][name]['end ogc'] = self.og_c
                    elif self.is_pub:
                        self.func_scope[self.func_name]["functions"][name]['end'] = self.cnt
                        self.functions[self.func_name]["functions"][name]['end ogc'] = self.og_c
                    called = True
                    self.run_functions(name, a, True)
                    self.cnt = ending
                    self.og_c = end_ogc
                if self.is_return:
                    self.is_return = False
                    self.return_val = None
                    
            if not called:
                # nothing matched this name as a class, class-method, or function
                name_str = name if isinstance(name, str) else ".".join(name)
                if "." in name_str:
                    cls_part, m_part = name_str.rsplit(".", 1)
                    if cls_part in self.classes or cls_part in self.class_callers:
                        self.error(64, m_part, cls_part)
                    else:
                        self.error(62, cls_part)
                else:
                    self.error(63, name_str)
                return None
            if not self.in_class[1] and isclass:
                self.special[name]["access"] = False
                
        elif instruction.startswith("public ") or instruction.startswith("private "):
            # visibility control for functions, class methods, and variables
            # this is the only way to define functions, methods, and class variables
            types = ""
            if instruction.startswith("public"):
                instruction = instruction[7:].strip()
                types = "pub"
            if instruction.startswith("private"):
                instruction = instruction[8:].strip()
                types = "priv"
                
            # Function or variables
            if instruction.startswith(tuple(self.datatypes)):
                self.datatype_keyword(instruction, types)
                
            if not instruction.startswith("func ") and self.special_find(instruction, "=", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")): # meaning it's a variable assignment (an `=` inside a parameter list is a default value, not an assignment)
                arg = instruction.split("=", 1)
                name = arg[0].strip()
                value = self.eval(arg[1].strip(), {}, self.variables)
                self.variables[name] = value
                if types == "pub" and self.in_class[1]:
                    if not self.in_class[3]:
                        self.special[self.in_class[0]]["variables"][name] = True
                    else:
                        self.classes[self.in_class[0]]["variables"][name] = value
                    self.process_vars()
                    return
                elif types == "priv" and self.in_class[1]:
                    if not self.in_class[3]:
                        self.special[self.in_class[0]]["variables"][name] = False
                    self.process_vars()
                    return
                elif types == "pub":
                    self.public[name] = value # stored into public
                elif types == "priv" and name in self.public.keys():
                    del self.public[name]
                self.process_vars()
            
            elif not instruction.startswith("func ") and instruction in self.variables.keys(): # not assignments
                name = instruction
                if types == "pub" and self.in_class[1]:
                    if not self.in_class[3]:
                        self.special[self.in_class[0]]["variables"][name] = True
                    else:
                        self.classes[self.in_class[0]]["variables"][name] = self.variables[name]
                elif types == "priv" and self.in_class[1]:
                    self.special[self.in_class[0]]["variables"][name] = False
                elif types == "pub":
                    self.public[name] = self.variables[name]
                elif types == "priv" and name in self.public.keys():
                    del self.public[name]
                self.process_vars()
            
            elif instruction.startswith('func '):
                if not self.in_class[1]:
                    # user define function
                    self.function_creation(instruction, types)
                else:
                    self.function_creation(instruction, types, isclass=True)
            elif instruction.startswith(tuple(self.datatypes)):
                self.datatype_keyword(instruction, types, isclass=True)
            elif instruction.startswith("class "):
                name = self.handle_class(instruction, types=types)
                if types == "priv":
                    self.private_classes[name] = self.classes[name]
        # error handling keywords
        elif instruction.startswith("try ") and not syntax_type in ["assignment", "function"]:
            # error handling by catching errors, with throw and catch
            block, count, eogc = self.get_block()
            self.attempt += 1 # entering an attempt region; nested tries just add to the depth
            self.catch_handled = False
            code = self.prep_exec(block)
            self.exec_block(code, count)
            self.cnt = count - 1
            self.og_c = eogc - 1
            return
        
        elif instruction.startswith('catch ') and not syntax_type in ["assignment", "function"]: # Catching Errors
            if self.attempt:
                new_name = []
                error_name = instruction[5:-1].strip() if instruction.endswith('{') else instruction[5:]
                # strips out spaces because strip() doesnt strip out 1 letter space
                for letter in error_name:
                    if letter != " ":
                        new_name.append(letter)
                        
                error_name = "".join(new_name)
                block, count, eogc = self.get_block()
                # multiple catch blocks can follow one try, each with its own code:
                #   try { ... } catch TypeError { ... } catch ValueError { ... }
                # the try's attempt depth is only released by the LAST catch in the chain
                chain_continues = self.next_is_catch(count)
                if error_name in self.Errors.keys() or error_name == "<any>":
                    if error_name == "<any>":
                        matches = any(i for i in self.Errors.values())
                    else:
                        matches = self.Errors[error_name]
                    # only the first matching catch runs; later ones in the chain are skipped
                    if matches and not self.catch_handled:
                        for i in self.Errors:
                            self.Errors[i] = False
                        self.pending_error = None # handled, so nothing is left to report
                        code = self.prep_exec(block)
                        self.exec_block(code, count, fromcatch=True)
                        # set after the block ran, so a try/catch nested inside it can't reset it
                        self.catch_handled = True
                    self.cnt = count - 1
                    self.og_c = eogc - 1
                else:
                    self.attempt -= 1 # this try/catch pair is done (even though it errored on an unknown catch name)
                    self.catch_handled = False
                    self.error(24, error_name)
                    return None
                if not chain_continues:
                    self.attempt -= 1 # last catch of the chain: leaving the attempt region this try opened; so the errors and messages out of try block will work again once we're back to depth 0
                    self.catch_handled = False
                    # no catch of the chain matched (or the catch block raised a new error): the error must
                    # not vanish silently. Once we're out of every try, report it with the standard traceback.
                    # While still inside an outer try it just keeps propagating, so the outer catch can handle it
                    if not self.attempt and any(self.Errors.values()):
                        self.flush_pending_error()
                    elif not any(self.Errors.values()):
                        self.pending_error = None
            else:
                self.error(25)
                return None
                
        elif instruction.startswith("throw ") and not syntax_type in ["assignment", "function"]:
            args = instruction[6:].strip().split("(", 1)
            name = args[0].strip()
            output = "output(" + args[1].strip()
            output = self.handle_output(output)
            if not name.endswith("Error"):
                self.error(26, name)
                return None
            try:
                # This is the only raw output std error message
                if not self.system_io:
                    self.Errors[name] = True
                    return
                if self.attempt:
                    # inside a try: don't print yet, only report it if none of the catch blocks handle it
                    if self.pending_error is None:
                        self.pending_error = self.snapshot_throw(name, output)
                    self.Errors[name] = True
                    return None
                veylIO.vprint("\033[31mTraceback(most_recent_call_back):\033[0m")
                for i in self.traceback:
                    veylIO.vprint(f"    TB - [ File `<{self.path / Path(self.file_name).with_suffix(self.file_extension)}>` line: {self.traceback[i]}, in {i} ],")
                veylIO.vprint(f"    TB - [ File `<{self.path / Path(self.file_name).with_suffix(self.file_extension)}>` TB found > line [{self.og_c}]: {self.Instructions[self.cnt]} in {i} ]")
                veylIO.vprint(f"\n{name}: {output}")
                self.Errors[name] = True
                return None
            except Exception as e:
                self.error(27)
                return None
                
        elif instruction.startswith("import ") and not syntax_type in ["assignment", "function"]:
            args = instruction[6:].strip().split(",")
            for lib in args:
                has_get = True if " get " in lib else False
                get_val = None
                if has_get:
                    lib = lib.split(" get ")
                    get_val = lib[1].strip()
                    lib = lib[0].strip()
                if lib in self.libraries:
                    self.library.append(lib)
                    self.library_name[lib] = lib
                    self.name_library[lib] = lib
                    # import individually if the program says so, so startup doesn't take too long
                    if lib == "time":
                        import time
                        self.py_modules["time"] = time
                    elif lib == "random":
                        import random
                        self.py_modules["random"] = random
                    elif lib == "math":
                        import math
                        self.py_modules["math"] = math
                    elif lib == "files":
                        import json as j
                        self.py_modules["json"] = j
                    elif lib == "sys":
                        import sys as s
                        self.py_modules["sys"] = s
                    elif lib == "string":
                        from autocorrect import Speller
                        self.py_modules["au"] = Speller
                    elif lib in self.nplibs.keys():
                        self.nplibs_acc[lib] = True # access allowed
                    else:
                        pass # some built in libraries have its own functions and methods
                    continue
                    
                if Path(self.path / Path(lib.replace(".", "/")).with_suffix(".vey")).exists():
                    # execute .vey and get variables, functions, and methods
                    # types of imports -
                    # import file_vey <- imports full code
                    # import directory.file_vey <- imports code
                    # import file_vey get func_or_class <- imports a function or class instead of the whole code
                    types = "dir" if "." in lib else "cwd"
                    path = self.path
                    if types == "dir":
                        # get directory
                        pathp = path / Path(lib.replace(".", "/")).with_suffix(".vey")
                        pathx = path / Path(lib.replace(".", "/")).with_suffix(".vyl")
                    else:
                        pathp = path / Path(lib).with_suffix(".vey")
                        pathx = path / Path(lib).with_suffix(".vyl")
                    # get name
                    split_varsp = str(pathp).rsplit("/", 1)
                    split_varsx = str(pathx).rsplit("/", 1)
                    namep = split_varsp[1]
                    namex = split_varsx[1]
                    absolute_pathp = split_varsp[0]
                    absolute_pathx = split_varsx[0]
                    if pathp.exists():
                        with open(pathp, "r") as file:
                            code = str(file.read())
                        path = pathp
                        name = namep
                        absolute_path = absolute_pathp
                    elif pathx.exists():
                        with open(pathx, "r") as file:
                            code = str(file.read())
                        name = namex
                        absolute_path = absolute_pathx
                        path = pathx
                        
                    else:
                        self.error(28, lib)
                        return
                        
                    # execute code
                    vey = VEY(code, {}, absolute_path, name)
                    result = vey.execute()
                    variables = {}
                    functions = {}
                    func_scope = {}
                    classes = {}
                    
                    private_c = {}
                    public = {}
                    class_callers = {}
                    variable_info = {}
                    objects = {}
                    constant = {}
                    name = name.removesuffix(".vey")
                    # get variables, functions, classes, and libraries
                    if has_get and get_val is not None:
                        value = get_val.split(",")
                        for get_val in value:
                            get_val = get_val.strip()
                            if get_val in vey.protected or (
                                get_val not in vey.variables.keys() or
                                get_val not in vey.functions.keys() or
                                get_val not in vey.objects.keys() or
                                get_val not in vey.classes.keys()
                            ):
                                self.error(139, get_val)
                                return
                            if get_val in vey.variables.keys():
                                variables[get_val] = vey.variables[get_val]
                            if get_val in vey.functions.keys():
                                functions[get_val] = vey.functions[get_val]
                            if get_val in vey.classes.keys():
                                classes[get_val] = vey.classes[get_val]
                            if get_val in vey.objects.keys():
                                objects[get_val] = vey.objects[get_val]
                                class_callers[get_val] = vey.class_callers[get_val]
                                variables[get_val] = vey.variables[get_val]
                                variables["<" + get_val + ">"] = vey.variables["<" + get_val + ">"]
                    else:
                        for v in vey.variables.keys():
                            if v in vey.protected:
                                continue
                            variables[name + "." + v] = vey.variables[v]
                        for f in vey.functions.keys():
                            if f in vey.protected:
                                continue
                            functions[name + "." + f] = vey.functions[f]
                        for fs in vey.func_scope.keys():
                            if fs in vey.protected:
                                continue
                            func_scope[name + "." + fs] = vey.func_scope[fs]
                        for c in vey.classes.keys():
                            if c in vey.protected:
                                continue
                            classes[name + "." + c] = vey.classes[c]
                        for pc in vey.private_classes.keys():
                            if pc in vey.protected:
                                continue
                            private_c[name + "." + pc] = vey.private_classes[pc]
                        for p in vey.public.keys():
                            if p in vey.protected:
                                continue
                            public[name + "." + p] = vey.public[p]
                        for cc in vey.class_callers.keys():
                            class_callers[name + "." + cc] = vey.class_callers[cc]
                        for vi in vey.variable_info.keys():
                            if vi in vey.protected:
                                continue
                            variable_info[name + "." + vi] = vey.variable_info[vi]
                        for obj in vey.objects.keys():
                            if obj in vey.protected:
                                continue
                            objects[name + "." + obj] = vey.objects[obj]
                        for con in vey.constants.keys():
                            if con in vey.protected:
                                continue
                            constant[name + "." + con] = vey.constants[con]
                        
                    if vey.libraries:
                        self.library.extend(vey.library)
                        self.library_name.update(vey.library_name)
                        self.name_library.update(vey.name_library)
                    if vey.nplibs != {}:
                        self.nplibs.update(vey.nplibs)
                        self.nplibs_acc.update(vey.nplibs_acc)
                    self.variables.update(variables)
                    self.functions.update(functions)
                    self.classes.update(classes)
                    self.func_scope.update(func_scope)
                    self.library.append(name)
                    self.constants.update(constant)
                    self.objects.update(objects)
                    self.variable_info.update(variable_info)
                    self.class_callers.update(class_callers)
                    self.public.update(public)
                    self.private_classes.update(private_c)
                    self.process_vars()
                else:
                    self.error(29, lib)
                    return
                    
        elif instruction.startswith("rename ") and not syntax_type in ["assignment", "function"]:
            # rename variables and libraries
            if " as " not in instruction:
                self.error(30, instruction.strip())
                return None
                
            args = instruction[7:].strip().split(" as ")
            name = args[0].strip()
            rename = args[1].strip()
            if rename in self.forbiden_chars:
                self.error(31, name, rename)
                return None
            if name in self.library_name.keys():
                self.library_name[name] = rename
                self.name_library[rename] = name
            elif name in self.functions.keys():
                self.functions[rename] = self.functions[name].copy()
                if name != rename:
                    del self.functions[name]
            elif name in self.objects.keys():
                self.objects[rename] = self.objects[name].copy()
                if name in self.special:
                    self.special[rename] = self.special[name].copy()
                if name != rename:
                    del self.objects[name]
                    if name in self.special:
                        del self.special[name]
            elif name in self.classes.keys():
                self.classes[rename] = self.classes[name].copy()
                if name != rename:
                    del self.classes[name]
            elif name in self.variables.keys():
                self.variables[rename] = self.variables[name]
                self.variable_info[rename] = self.variable_info[name]
                self.constants[rename] = self.variable_info[name]
                if name in self.public:
                    self.public[rename] = self.public[name]
                if name != rename:
                    del self.variables[name]
                    del self.variable_info[name]
                    del self.constants[rename]
                    if name in self.public:
                        del self.public[name]
        
        elif instruction.startswith("delete ") and not syntax_type in ["assignment", "function"]:
            arg = instruction[7:].strip()
            targets = self.special_split(arg, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
            for target in targets:
                self.delete_target(target.strip())
                
        elif instruction.startswith("sync ") and not syntax_type in ["assignment", "function"]:
            # syncronizes variables
            # sync mode host_var with *group_varA, group_varB
            args = instruction[4:].strip()
            parts = args.split(" with ", 1)
            args = parts[0].strip().split(" ")
            mode = args[0].strip()
            host = args[1].strip()
            if host not in self.variables.keys():
                # host variables must be a real variable
                self.error(32, host)
                return None
                
            groups = [a.strip() for a in parts[1].strip().split(",")] # stays as a list of variable names
            # group variables can both be existing variables and non existing, if it doesn't exist, it will create a new one
            # immidietly assigning the variable with the hosts, depending what mode async is on, but immidietly as "None"
            variables = {}
            for var in groups: # variable assignments to newly defined vars
                if var not in self.variables.keys():
                    self.variables[var] = None
                variables[var] = self.variables[var]
            all_variables = variables.copy()
            all_variables.update({host: self.variables[host]})
            # sync_var dictionary
            self.sync_variables[host] = {
                "host": host,
                "past value": self.variables[host],
                "mode": mode,
                "group": groups,
                "group value": variables.copy(),
                "all": all_variables.copy(),
                "recent": None,
                "past group value": variables.copy(), # for gva only
            }
            # modes
            if mode in ["hva", "ota", "avs"]:
                # hva assigns every variables to the hosts value (hva means host value assignment)
                # ota assigns every variable to the hosts value, but only once, every variables are independent (ota means one time assignment)
                # avs assigns all variable, any variable changes will affect every group and even host variable (avs mean all variable shared)
                for var in groups:
                    variables[var] = self.variables[host]
                self.variables.update(variables)
                if mode == "ota":
                    del self.sync_variables[host]
                    self.process_vars()
                    return
                self.sync_variables[host]["group value"].update(variables)
                self.sync_variables[host]["past group value"].update(variables)
                self.sync_variables[host]["all"].update(variables)
            # the rest of the modes is processed through self.process_vars()
            self.process_vars()
        
        elif instruction.startswith('desync ') and not syntax_type in ["assignment", "function"]:
            args = instruction[7:].strip()
            values = args.split(" from ")
            host = values[1].strip()
            if host not in self.sync_variables.keys():
                self.error(33, host)
                return None
            args = values[0].strip().split(" and ")
            for vars in args:
                if vars not in self.sync_variables[host]["group"]:
                    self.error(34, vars, host)
                    return None
                lst = self.sync_variables[host]["group"]
                del self.sync_variables[host]["group"][lst.index(vars)]
                del self.sync_variables[host]["group value"][vars]
                del self.sync_variables[host]["all"][vars]
            
        elif instruction.startswith('class ') and not syntax_type in ["assignment", "function"]:
            self.handle_class(instruction)
            
        elif instruction.startswith("open ") and not syntax_type in ["assignment", "function"]:
            # example: open file.type as read name
            insts = instruction[5:].split(" ", 1)
            file = insts[0].strip()
            args = insts[1].strip().split("as", 1)
            types = args[0].strip()
            name = args[1].strip()
            modes = ["read", "write", "append", "binary", "create", "text"]
            convert = {
                "read": "r",
                "write": "w",
                "append": "a",
                "create": "x",
                "binary": "b",
                "text": "t"
            }
            if types not in modes:
                self.error(35, types)
                return None
            if any(ch in name for ch in self.forbiden_chars):
                self.error(36, name)
                return None
            types = convert[types]
            file = self.eval(file, {}, self.variables)
            if not file.startswith("$/"): # starting
                file = self.path / file
            else:
                file = file[1:].strip()
            try:
                handle = open(file, types)
            except FileNotFoundError:
                self.error(73, file)
                return None
            except FileExistsError:
                self.error(100, file)
                return None
            self.variables[name] = handle
            self.constants[name] = [True, handle]
        
        elif instruction.startswith("match "):
            inst = instruction[6:].strip()
            # match (value)
            if inst.endswith("{"):
                inst = inst[:-1].strip()
            
            if (not inst.startswith("(") or "(" not in inst) or (not inst.endswith(")") or ")" not in inst):
                self.error(126, inst)
                return
            self.match_value = self.eval(inst[1:-1], {}, self.variables) # the value that will be used for comparisons with case
            block, count, eogc = self.get_block()
            code = self.prep_exec(block)
            self.exec_block(code, count, ismatch=True)
            self.cnt = count - 1
            self.og_c = eogc - 1
            self.match = False
        
        elif instruction.startswith("fallthrough") and not syntax_type in ["assignment", "function"] and not self.og_match:
            self.error(130)
            return
            
        elif instruction.startswith("fallthrough") and not syntax_type in ["assignment", "function"] and self.og_match:
            self.case_fall_through = True
            
        elif instruction.startswith("case ") and not self.match:
            self.error(125)
            return None
        
        elif instruction.startswith("case ") and self.match:
            if self.match_condition:
                block, cnt, eogc = self.get_block()
                self.cnt = cnt - 1
                self.og_c = eogc
                return
            condition = instruction[5:].strip() if not instruction.endswith("{") else instruction[5:-1].strip()
            conditions = None
            operators = []
            if "||" in condition or "&&" in condition:
                conditions = [a.strip() for a in self.ultimate_split(condition, ["&&", "||"])]
                for o in conditions:
                    if o in ["||", "&&"]:
                        operators.append(o)
                        del conditions[conditions.index(o)]
                operators.append(None)
                
            elif not condition.startswith("(") or not condition.endswith(")"):
                self.error(127, condition)
                return None
            else:
                conditions = [condition]
                operators.append(None)
                
            # possible condition
            # case (value1) && (value2) || (value3)
            # comparison operators
            # case (value1) <- ==
            # case (>value1) <- >
            # case (<value1) <- <
            # case (!value1) <- !=
            # case (<=value1) <- <=
            # case (>=value1) <- >=
            
            final_cond = ""
            for condition, ops in zip(conditions, operators):
                condition = condition[1:-1].strip()
                if condition.startswith("!"):
                    condition = condition[1:].strip()
                    final_cond += f"({self.match_value} != {condition})"
                elif condition.startswith(">"):
                    if condition.startswith(">="):
                        condition = condition[2:].strip()
                        final_cond += f"({self.match_value} >= {condition})"
                    else:
                        condition = condition[1:].strip()
                        final_cond += f"({self.match_value} > {condition})"
                elif condition.startswith("<"):
                    if condition.strip() == "<any>":
                        final_cond += "(True)"
                    elif condition.startswith("<="):
                        condition = condition[2:].strip()
                        final_cond += f"({self.match_value} <= {condition})"
                    else:
                        condition = condition[1:].strip()
                        final_cond += f"({self.match_value} < {condition})"
                    
                else:
                    final_cond += f"({self.match_value} == {condition})" if not condition == "<any>" else "(<any>)"
                if ops:
                    final_cond += f" {ops} "
            condition = self.run_condition(final_cond)
            if condition:
                block, cnt, eogc = self.get_block()
                code = self.prep_exec(block)
                self.exec_block(code, cnt)
                self.cnt = cnt - 1
                self.og_c = eogc - 1
                if not self.case_fall_through:
                    self.match_condition = True
                else:
                    self.case_fall_through = False
                return None
            block, cnt, eogc = self.get_block()
            self.cnt = cnt - 1
            self.og_c = eogc
            return None
            
        elif instruction.startswith("do ") and not syntax_type in ["assignment", "function"]:
            # complete syntax -> do while (...) { }
            if instruction.startswith("do while"):
                instruction = instruction[2:].strip()
                ogc = self.og_c
                block, count, eogc = self.get_block()
                condition = instruction[6:-1] if instruction.endswith('{') else instruction[6:]
                try:
                    error_testing = self.run_condition(condition)
                except Exception:
                    self.error(86)
                    return
                self.exec_fl += 1
                self.loop_stack += 1
                self.continuing += 1
                self.breaking += 1
                code = self.prep_exec(block)
                # first run
                self.exec_block(code, count)
                while self.run_condition(condition) and not self.is_return:
                    if any(a for a in list(self.Errors.values())):
                        break
                    self.og_c = ogc
                    self.exec_block(code, count)
                    if self.is_return:
                        break
                    if self.continuing < self.loop_stack:
                        self.continuing += 1
                        continue
                    if self.breaking < self.loop_stack:
                        self.loop_stack -= 1
                        self.continuing -= 1
                        break
                        
                self.exec_fl -= 1
                self.loop_stack -= 1
                self.breaking -= 1
                self.continuing -= 1
                self.cnt = count
                self.og_c = eogc
            else:
                self.error(131)
                
        elif instruction.startswith("static ") and self.in_class[1]:
            # static class attributes
            code = instruction[7:].strip()
            if "=" in code and not code.startswith("func "):
                self.assign_variable(inst, isstatic=True)
            elif not "=" in code and not code.startswith("func ") and code in self.variables:
                self.classes[self.in_class[0]]["static"]["variables"][code] = self.variables[code]
            elif code.startswith("func "):
                self.function_creation(code, "pub", isclass=True, isstatic=True)
        
        # LAYER 2 OF PARSING
        elif instruction.startswith("const "):
            inst = instruction[6:].strip()
            if "=" not in inst and inst not in self.variables:
                self.predefined_var[inst] = "constant"
                self.variables[inst] = Predefined
                self.process_vars()
                return
            self.assign_variable(inst, constant=True)
            self.process_vars()
        
        elif instruction.startswith("new "):
            inst = instruction[4:].strip()
            self.assign_variable(inst, new=True)
            self.process_vars()
        
        elif instruction.startswith("protected "):
            # 3 different objects that can be protected, 1 - Variables, 2 - Functions, 3 - Classes
            # Can either be initialized immidietly after "protected" or use it on an existing variable, function, or class
            instruction = instruction[10:].strip()
            types = "plain"
            if instruction.startswith("public "):
                instruction = instruction[7:].strip()
            elif instruction.startswith("private "):
                types = "priv"
                instruction = instruction[8:].strip()
            
            
            # 1. Variable declaration
            if not instruction.startswith(("func ", "class ")) and self.special_find(instruction, "=", ('"', "'", "(", "[", "{"), ("'", '"', ")", "]", "}")):
                arg = instruction.split("=", 1)
                name = arg[0].strip()
                value = self.eval(arg[1].strip(), {}, self.variables)
                self.variables[name] = value
                if types == "pub" and self.in_class[1]:
                    if not self.in_class[3]:
                        self.special[self.in_class[0]]["variables"][name] = True
                    else:
                        self.classes[self.in_class[0]]["variables"][name] = value
                elif types == "priv" and self.in_class[1]:
                    if not self.in_class[3]:
                        self.special[self.in_class[0]]["variables"][name] = False
                elif types == "pub":
                    self.public[name] = value # stored into public
                elif types == "priv" and name in self.public.keys():
                    del self.public[name]
                self.process_vars()
                self.variable_info[name]["isprotected"] = True 
                self.protected[name] = ["public" if types in ["pub", "plain"] else "private", value]
            elif instruction.startswith("class "):
                name = self.handle_class(instruction, types=types)
                if types == "priv":
                    self.private_classes[name] = self.classes[name]
                self.protected[name] = ["public" if types in ["pub", "plain"] else "private", VeyClass]
            elif instruction.startswith("func"):
                if not self.in_class[1]:
                    self.function_creation(instruction, types, protected=True)
                else:
                    self.function_creation(instruction, types, isclass=True, protected=True)
            elif not instruction.startswith(("func ", "class ")):
                # pre defined variable, or makes an existing variable protected.
                if instruction in self.variables and instruction in self.variable_info and instruction not in self.protected and not self.variable_info[instruction]["isprotected"]:
                    self.variable_info[instruction]["isprotected"] = True
                    self.protected[instruction] = ["public" if types in ["pub", "plain"] else "private", self.variables[instruction]]
            
                elif "=" not in instruction and instruction not in self.variables:
                    self.predefined_var[instruction] = "protected"
                    self.variables[instruction] = Predefined
                    self.protected[instruction] = ["public" if types in ["pub", "plain"] else "private", Predefined]
                    self.process_vars()
                    return
            
        
        elif instruction.startswith(tuple(self.datatypes)) and (typed := self.parse_typed_container(instruction)) is not None:
            # new form: int * vector name = [...] / int [.:5] str [::10] vector name = [...]
            if typed is not False:
                container, spec, rest = typed
                self.datatype_keyword(rest, dt=container, token=spec, ismap=False)
                self.process_vars()

        elif any(instruction.startswith(dtype + " ") for dtype in self.datatypes):
            args = instruction.split(" ", 1)
            datatype = args[0].strip()
            keyword = args[1].strip()
            token = None
            ismap = False
            if datatype in ["array", "vector", "map"]:
                # array and vector would always have * to mark their element type,
                # map would either have an < > encloser with key and value types,
                # if there isn't any < > encloser, map defaults to dict
                # renames to hashmap
                if datatype == "map":
                    # map <key: type, value: type> name = ...
                    # can be hybrid depending on datatype of value
                    # map <key: type, value: int * vector>  (value can be a typed vector / array)
                    
                    ismap = True
                    if not self.special_find(keyword, ">", ('"', "'", "(", "[", "{"), ("'", '"', ")", "]", "}")):
                        self.datatype_keyword(keyword, dt=datatype, token=token, ismap=False)
                        self.process_vars()
                        return
                    keyword = keyword.split(">", 1)
                    instruction = keyword[1].strip()
                    if keyword[0].startswith("<"):
                        tk = keyword[0][1:].strip().split(",")
                        # should look like a plain key: type, value: type, split by commas
                        key = tk[0].strip().split(":", 1)[1].strip()
                        value = tk[1].strip().split(":", 1)[1].strip()
                        token = [key, value]
                    keyword = instruction
                elif not keyword.startswith("func "):
                    self.error(163, instruction, datatype)
                    return
            
            if "=" not in keyword and keyword not in self.variables and datatype in self.datatypes:
                self.predefined_var[keyword] = datatype
                self.variables[keyword] = Predefined
                self.process_vars()
                return
            elif "=" not in keyword and keyword in self.variables and datatype in self.datatypes:
                # checks whether it's replaceable or not
                try:
                    self.variables = self.datatype_convert(self.variables[keyword], datatype)
                except Exceptions:
                    self.error(107, type(self.variables[instruction]), datatype)
                    return
                self.variable_info[instruction]["datatype"] = datatype
            self.datatype_keyword(instruction, dt=datatype, token=token, ismap=ismap)
            self.process_vars()
        
        elif any(i in instruction for i in self.instant_ops):
            chosen = None
            for i in self.instant_ops:
                if self.special_find(instruction, i, ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")):
                    chosen = i
                    
            arg = self.special_split(instruction, chosen, ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"), limit=1)
            left = arg[0].strip()
            right = arg[1].strip()
            operation = chosen[:-1]
            expression = left + "=" + left + operation + right
            self.assign_variable(expression)
            self.process_vars()
            
        elif '=' in instruction:
            self.assign_variable(instruction)
            self.process_vars()
            
        elif '.' in instruction:
            if self.removed_method(instruction, keep=("push",)):
                return None
            func = self.special_split(instruction, ".", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
            name = func[0]
            cnt = 1
            while cnt < len(func):
                if func[cnt].startswith('push(') and func[cnt].endswith(')'):
                    args = func[cnt][5:-1]
                    if not isinstance(self.variables[name], (list, Vector)):
                        self.error(50)
                        return None
                    if name in self.variable_info and self.variable_info[name]["constant"]:
                        self.error(117)
                        return None
                    else:
                        if args:
                            try:
                                self.variables[name].append(self.eval(args, {}, self.variables))
                            except (IndexError, KeyError, TypeError) as e:
                                self.python_error(e, instruction)
                                return None
                            except Exception as e:
                                self.python_error(e, instruction) if isinstance(e, VeylInternalSystemError) else self.error(51, args)
                                return None
                elif func[cnt].startswith('freeze(') and func[cnt].endswith(')'):
                    if not isinstance(self.variables[name], set):
                        self.error(52)
                        return None
                    if name in self.variable_info and self.variable_info[name]["constant"]:
                        self.error(117)
                        return
                    self.variables[name] = frozenset(self.variables[name])
                elif func[cnt].startswith('set(') and func[cnt].endswith(')'):
                    if not isinstance(self.variables[name], set):
                        self.error(53, name, self.variables[name])
                        return None
                    if name in self.variable_info and self.variable_info[name]["constant"]:
                        self.error(117)
                        return
                    self.variables[name] = set(self.variables[name])
                elif func[cnt].startswith("close(") and func[cnt].endswith(")"):
                    if not isinstance(self.variables[name], _io.TextIOWrapper):
                        self.error(101, "[file].close()", "_io.TextIOWrapper", self.types(self.variables[name], "c"))
                        return None
                    self.variables[name].close()
                    
                elif func[cnt].startswith("write(") and func[cnt].endswith(")"):
                    if not isinstance(self.variables[name], _io.TextIOWrapper):
                        self.error(101, "[file].write()", "_io.TextIOWrapper", self.types(self.variables[name], "c"))
                        return None
                    arg = func[cnt][6:-1].strip()
                    value = self.eval(arg, {}, self.variables)
                    self.variables[name].write(value)
                elif func[cnt].startswith("extend(") and func[cnt].endswith(")"):
                    if not isinstance(self.variables[name], (list, Vector)):
                        self.error(61, self.variables[name])
                        return
                    if name in self.variable_info and self.variable_info[name]["constant"]:
                        self.error(117)
                        return
                    arg = func[cnt][7:-1].strip()
                    value = self.eval(arg, {}, self.variables)
                    self.variables[name].extend(value)
                elif func[cnt].startswith("update(") and func[cnt].endswith(")"):
                    if not isinstance(self.variables[name], dict):
                        self.error(101, "[dict].update()", "dict", self.types(self.variables[name], "c"))
                        return
                    if name in self.variable_info and self.variable_info[name]["constant"]:
                        self.error(117)
                        return
                    arg = func[cnt][7:-1].strip()
                    value = self.eval(arg, {}, self.variables)
                    self.variables[name].update(value)
                
                cnt += 1
            if self.library:
                if any(instruction.strip().startswith(self.library_name[l] + ".") and l in self.library for l in self.nplibs.keys()):
                    struct = instruction.split(".", 1)
                    key = self.name_library[struct[0]]
                    module = self.nplibs[key]
                    lib = module(self)
                    if not hasattr(lib, "process"):
                        self.error(102, key)
                        return
                    try:
                        result = lib.process(instruction, variant="ol")
                    except Exception as e:
                        self.error(103, key, instruction)
                        return
                    if result == [] or result is None:
                        return
                    if len(result) > 0:
                        if not isinstance(result[0], str):
                            self.variables = result[0]
                        elif result[0].startswith("$<<"):
                            self.process_sse(result[0], types="library")
                        if len(result) > 1:
                            self.cnt = result[0]
                        else:
                            pass
                    if len(result) > 1 and result[0] != "$<<DEBUGGED>>" and result[0] != "$<<ADV_DEBUGGED>>":
                        self.cnt = result[1]
                    return
                lib = libraries(self)
                result = lib.process(instruction, self.variables, variant="ol")
                if result == [] or result is None:
                    return
                
                if len(result) > 0:
                    if not isinstance(result[0], str):
                        self.variables = result[0]
                        if len(result) > 1:
                            self.cnt = result[1]          # only jumps for real (non-sentinel) results
                    else:
                        result = list(result)
                        result[0] = result[0].strip()
                        if result[0] == "$<<SELF EVAL>>":
                            self.eval_deb = not self.eval_deb
                        elif result[0] == "$<<DEBUGGED>>":
                            wait_time = result[1] if len(result) > 1 else 0
                            if self.debug:
                                self.debug = False
                            else:
                                self.adv_debug = False
                                self.debug = True
                                self.debug_wait = wait_time
                        elif result[0] == "$<<ADV_DEBUGGED>>":
                            
                            wait_time = result[1] if len(result) > 1 else 0
                            if self.adv_debug:
                                self.adv_debug = False
                            else:
                                self.debug = False
                                self.adv_debug = True
                                self.adv_debug_wait = wait_time
                        elif result[0].startswith("$<<"):
                            self.process_sse(result[0], types="library")
                if "$<<new_path>>" in self.variables.keys():
                    self.path = self.variables["$<<new_path>>"]
                    del self.variables["$<<new_path>>"]
                # libraries already access whatever is inside veyl, result is a dict
                
        else:
            self.error(1, instruction)
            return None
            
    def _bare_call_name(self, text):
        """
        Extracts the target name from a call written WITHOUT the `call`
        keyword, e.g. `foo(a, b)` -> 'foo', or `obj.method(a, b)` -> 'obj.method'.
        Returns None if `text` doesn't end in `)` or its prefix before the
        first unquoted `(` isn't a plain (optionally single-dotted) identifier,
        so it's never mistaken for an arbitrary parenthesized expression.
        """
        text = text.strip()
        if not text or not text.endswith(')'):
            return None
        parts = self.special_split(text, "(", ("'", '"'), ("'", '"'), False, 1)
        if len(parts) < 2:
            return None
        name = parts[0].strip()
        if not re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)?', name):
            return None
        return name

    def _is_known_callable(self, name):
        """
        True if `name` resolves to something the `call` keyword would be
        able to dispatch to: a user defined function, a class method
        (bare, through an object variable, or a class-callers alias), or a
        nested/private function in the current function scope. Mirrors the
        exact resolution checks used by the `call`-prefixed call handling,
        so a bare call is only recognized when `call` would have recognized it.
        """
        if "." in name:
            target, method = name.split(".", 1)
            if target in self.variables and target not in self.library_name and target not in self.name_library:
                return method not in veyl_builtins.NAMES + ("freeze", "set", "write", "extend", "update")
        if any(name == a for a in list(self.class_callers.keys())):
            return True
        if any(name.startswith(a + ".") for a in list(self.classes.keys())):
            return True
        if name in list(self.functions.keys()):
            return True
        if self.in_class[1] and name in self.classes[self.in_class[0]]["methods"].keys():
            return True
        if self.in_func:
            if self.is_priv and name in list(self.func_scope.keys()):
                return True
            if self.is_pub and self.func_name in list(self.func_scope.keys()):
                return True
        return False

    def _is_bare_call(self, text):
        """True if `text` is a call written without the `call` keyword."""
        name = self._bare_call_name(text)
        return bool(name) and self._is_known_callable(name)

    def assign_variable(self,
        instruction,
        dt="<any>", constant=False,
        new=False, token=None,
        ismap=False, isexternal=False,
        fromsystem=False, protected=False,
        isstatic=False
        ):
        """
        Main Level 2 of parsing
        where variable assignments are handled
        but also can be the 4th layer of parsing by self.eval()
        """
        stuff = instruction.split('=', 1)
        left = stuff[0].strip()
        if not left or left == "":
            self.error(92)
            return
        right = stuff[1].strip()
        
        if self.removed_method(right):
            return
        # run built in function calls first, then assign the result like any variable
        temp = flag = None
        if veyl_builtins.has_call(self, right):
            if veyl_builtins.is_single_call(self, right):
                flag = right.split("(", 1)[0]
            ok, result = veyl_builtins.evaluate(self, right)
            if not ok:
                return
            self._temp_count += 1
            temp = right = f"__vr{self._temp_count}__"
            self.variables[temp] = result
        
        # this segment handles datatype convertion, the loop handles multiple in one expression and includes other values.
        ops = [right]
        has_op = self.special_find(right, ["+", "-", "*", "/", "%", "==", "!=", ">", "<", ">=", "<="],  ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
        prefix = self.parse_type_prefix(right)
        if prefix is not None and prefix[2]:
            has_op = False  # the `*` in `int * vector x` belongs to the cast, it is not multiplication
        if has_op:
            ops = self.ultimate_split(right, ["+", "-", "*", "/", "%", "==", "!=", ">", "<", ">=", "<="])
        
        ln = 0
        operator = []
        value = []
        changes = False
        
        while ln < len(ops):
            r = ops[ln]
            if r in ["+", "-", "*", "/", "%", "==", "!=", ">", "<", ">=", "<="]:
                operator.append(r)
                ln += 1
                continue
            
            # casts: a = int b / a = int * vector b / a = map <key: str, value: int> b
            if r.startswith(self._CAST_STARTS):
               cast = self.parse_cast(r)
               if cast:
                   ok, cast_value = self.run_cast(cast)
                   if not ok:
                       return
                   changes = True
                   value.append(cast_value)
            else: value.append(r)
            ln += 1
            if ln >= len(ops):
               break
        operator.append("")
        if changes:
            right = ""
            for v, o in zip(value, operator):
                
                right += str(v) + " " + o + " "
                
        # Handle values of string literals, so method doesnt get involved in strings
        ismethod = self.special_find(right, ".", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
        pattern = r'(?<!\w)[+-]?(?:\d+\.\d+|\d+\.|\.\d+)(?!\w)'
        if not right.startswith("call") and not bool(re.search(pattern, right)) and not self._is_bare_call(right):
            main = self.special_split(right, ".", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
        else: main = right.strip()
        if isinstance(main, list):
            main = main[0].strip()
        else: main = main.strip()
        # for imports
        if main in self.library:
            main = right
        # handles multiple variable names (like val1, val2 = stuff)
        l = self.special_split(left, ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
        # if single name
        if len(l) == 1:
            left = l[0]
        else:
            left = [a.strip() for a in l]# full list instead
            
        # test if it is an illegal SSE or variable name
        name_test = [left] if not isinstance(left, list) else [a for a in left]
        extra_forbids = ["[", "(", "{", "]", ")", "}", " "]
        for n in name_test:
            if n.strip().startswith(("$<<", "<<")) and (">>" in n or n.strip().endswith(">>")) and not isexternal and not fromsystem:
                self.error(115, n)
                return
            elif " " in n or any(fc in n for fc in self.forbiden_chars + extra_forbids) and not fromsystem and n.strip().startswith(("$<<", "<<")) and (">>" in n or n.strip().endswith(">>")) and not isexternal:
                self.error(116)
                return
        if not isinstance(left, list):
            if left not in self.variables.keys() or new:
                self.constants[left] = [True, None]
            if left not in self.variable_info.keys() or new:
                self.variable_info[left] = {
                    "datatype": dt,
                    "constant": constant,
                    "isprotected": protected,
                    "Immutable": False
                }
            else:
                if left in self.predefined_var:
                    if "constant" == self.predefined_var[left]:
                        self.variable_info[left]["constant"] = True
                        constant = True
                    elif "protected" == self.predefined_var[left]:
                        self.variable_info[left]["isprotected"] = True
                        protected = True
                    else:
                        self.variable_info[left]["datatype"] = self.predefined_var[left]
                        dt = self.predefined_var[left]
                    del self.predefined_var[left]
                elif self.variable_info[left]["constant"]:
                    if not self.attempt:
                        self.error(93, left)
                        return
        else:
            for l in left:
                if l not in self.variables.keys() or new:
                    if l in self.constants:
                        self.constants[l] = [True, None]
                if l not in self.variable_info.keys() or new:
                    self.variable_info[l] = {
                        "datatype": dt,
                        "constant": constant,
                        "isprotected": False,
                        "Immutable": False
                    }
                else:
                    if l in self.predefined_var:
                        if "constant" == self.predefined_var[l]:
                            self.variable_info[l]["constant"] = True
                            constant = True
                        elif "protected" == self.predefined_var[l]:
                            self.variable_info[l]["isprotected"] = True
                            protected = True
                        else:
                            self.variable_info[l]["datatype"] = self.predefined_var[l]
                            dt = self.predefined_var[l]
                        del self.predefined_var[l]
                        
                    elif self.variable_info[l]["constant"]:
                        if not self.attempt:
                            self.error(93, l)
                            return
                            
        pre_run = False
        # runs self.eval if it includes arithmetics
        if not self.evals and any(operator in main for operator in ["+", "-", "/", "*", "%", " not ", " in ", " and ", " or ", " as "]):
            if self.special_find(main, ["+", "-", "*", "/", "%", " not ", " in ", " and ", " as ", " or "], ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}")):
                try:
                    self.variables[left] = self.eval(main, {}, self.variables)
                    pre_run = True
                except Exception as e:
                    # If this error handler get commented out, it is a mistake, as it is for debugging purposes
                    if isinstance(e, ZeroDivisionError):
                        self.error(4)
                        return None
                    if isinstance(e, MemoryError):
                        self.error(7)
                        return
                    if isinstance(e, NameError):
                        self.error(18, main)
                        return
                    if isinstance(e, (IndexError, KeyError, TypeError, RecursionError)):
                        self.python_error(e, main)
                    else:
                        self.error(6, right)
                    return None
                
        def built_in_functions(left, main, right, method):
            libs = False
            if True:
                if main in list(self.variables.keys()):
                    if main not in self.class_callers.keys():
                        self.variables[left] = self.variables[main]
                        return
                    if main in self.objects.keys() and right.startswith(main + "."):
                        attribute = right.split(".", 1)[1].strip()
                        if attribute not in self.objects[main]["variables"].keys():
                            self.error(108, attribute, main)
                            return
                        self.variables[left] = self.objects[main]["variables"][attribute]
                    return
                
                elif main == "<any>":
                    self.variables[left] = ANY # the class object
                    return
                
                elif any(main.startswith(e + "(") for e in self.bif) and not main.endswith(")"):
                    self.error(109)
                    return
                    
                elif main.startswith("repr("):
                    arg = self.eval(main[5:-1].strip(), {}, self.variables)
                    self.variables[left] = repr(arg)
                    return
                    
                elif main.startswith('num('):
                    self.handle_num_function(left, main)
                    return
                    
                elif main.startswith('input('):
                    output = main.split('(', 1)
                    content = str(output[1][:-1])
                    if content.startswith('"') and content.endswith('"') or content.endswith("'") and content.startswith("'"):
                        out = content[1:-1]
                    elif content == "":
                        out = ""
                    else:
                        try:
                            out = str(self.eval(content, {}, self.variables))
                        except Exception:
                            out = content
                    value = veylIO.vinput(out)
                    self.variables[left] = str(value)
                    return
                    
                elif main.startswith('length('):
                    arg = main[7:-1]
                    try:
                        value = self.eval(arg.strip(), {}, self.variables)
                    except Exception as e:
                        self.error(124, arg.strip())
                    if value or value in [[], (), {}, "", 0]:
                        self.variables[left] = len(value)
                    return
                elif main.startswith('next('):
                    # next(generator) / next(generator, default)
                    arg = self.special_split(main[5:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=1)
                    gen = self.eval(arg[0].strip(), {}, self.variables)
                    if not isinstance(gen, VeyGenerator):
                        self.error(148, type(gen).__name__)
                        return
                    value, ok = self.generator_next(gen)
                    if any(self.Errors.values()):
                        return
                    if not ok:
                        if len(arg) == 2:
                            value = self.eval(arg[1].strip(), {}, self.variables)
                        else:
                            self.error(149, gen.name)
                            return
                    if isinstance(left, list) and isinstance(value, tuple):
                        for var, val in zip(left, value):
                            self.variables[var] = val
                    else:
                        self.variables[left] = value
                    return
                elif main.startswith('range('):
                    self.variables[left] = self.ran(main)
                    return    
                elif main.startswith('format('):
                    content = main[7:-1].strip()
                    if content.startswith('"') and content.endswith('"') or content.startswith("'") and content.endswith("'"):
                        content = content[1:-1]
                    # Extract expressions inside the curly braces and evaluate
                    new_content = ""
                    parts = re.split(r'({[^}]*})', content)  # Split by expressions in curly braces
                    for part in parts:
                        if part.startswith("{") and part.endswith("}"):
                            expression = part[1:-1]  # Remove curly braces
                            evaluated = self.eval(expression, {}, self.variables)
                            new_content += str(evaluated)  # Append the evaluated result
                        else:
                            new_content += part  # Append the literal text
                    self.variables[left] = new_content
                    return
                elif main.startswith('eval('):
                    arg = self.special_split(main[5:-1], ",", ("'", '"', "(", "{", "["), ('"', "'", ")", "]", "}"))
                    try:
                        arb = False
                        if len(arg) > 1:
                            a1 = arg[1].strip()
                            globald = self.eval(a1, {}, self.variables)
                            if len(arg) > 2:
                                a2 = arg[2].strip()
                                locald= self.eval(a2, {}, self.variables)
                                if len(arg) > 3:
                                    arb = self.eval(arg[3].strip(), {}, self.variables)
                                else: 
                                    arb = False
                            else:
                                locald = {}
                        else:
                            globald = {}
                            locald = {}
                        argument = self.eval(arg[0].strip(), {}, self.variables, arb)
                        locald.update(self.variables)
                        self.variables[left] = self.eval(argument, globald, locald, arb)
                        return
                    except Exception as e:
                        self.error(37, arg[0])
                        return None
                    
                elif main.startswith('call') or self._is_bare_call(main):
                    arg = main[5:-1].split('(', 1) if main.startswith('call') else main[:-1].split('(', 1)
                    name = arg[0]
                    polymorph = False
                    isclass = False
                    object_name = None
                    called = False
                    if any(name.startswith(aa+".") for aa in list(self.variables.keys())):
                        
                        try:
                            polymorph = True
                            name = name.rsplit(".")
                            object_name = name[0]
                            name = self.eval(name[0], {}, self.variables) + "." + name[1]
                        except Exception:
                            name = arg[0]
                    if any(name == a for a in list(self.class_callers.keys())) or any(name.startswith(a + ".") for a in list(self.classes.keys())) or self.in_class[1] and main in self.special[self.in_class[0]]["variables"].keys():
                        name = name.strip().rsplit(".", 1)
                        m_name = name[1]
                        self.traceback[m_name] = self.og_c
                        isclass = False
                        if name[0] in self.classes.keys():
                            # a literal class name; a polymorph-resolved object
                            # variable also resolves to its class's name here
                            # (e.g. `obj.addAll(...)` -> "Adder.addAll"), so this
                            # is only a true static/class-level call when it was
                            # NOT reached by resolving an object variable
                            isclass = not polymorph
                            name = name[0]
                        elif any(name[0].startswith(a) for a in list(self.class_callers.values())):
                            if polymorph:
                                for i in list(self.class_callers.keys()):
                                    if self.class_callers[i] == name[0]:
                                        name = self.class_callers[i]
                            else: name = self.class_callers[name[0]]
                        else: name = self.in_class[0]
                        if m_name not in self.classes[name]["methods"].keys():
                            self.error(64, m_name, name)
                        if self.classes[name]["methods"][m_name].get("type") == "priv":
                            self.error(71, m_name, name)
                            return
                        args = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                        args = [self.convert_arg(arg.strip()) for arg in args]
                        self.classes[name]["methods"][m_name]["end"] = self.cnt 
                        t = False if self.classes[name]["methods"][m_name]["type"] == "pub" else True
                        isstatic = self.classes[name]["methods"][m_name]["isstatic"]
                        called = True
                        if not isclass:
                            self.run_methods(name, m_name, True, object_name, args, t, isstatic=isstatic)
                        else:
                            self.run_methods(name, m_name, False, None, args, t, isstatic=isstatic)
                        if self.is_return:
                            if isinstance(left, str):
                                left = [left]
                            for v, n in zip(self.return_val, left):
                                self.variables[n] = v
                            self.is_return = False
                    elif self.in_class[1] and name in self.classes[self.in_class[0]]["methods"].keys():
                        # runs class methods within the class itself
                        m_name = name.strip()
                        class_n = self.in_class[0]
                        current_obj = self.in_class[2]  # None if running on the class itself (static), else the instance name
                        classes = self.classes[class_n]
                        args = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                        args = [self.convert_arg(arg.strip()) for arg in args]
                        classes["methods"][m_name]["end"] = self.cnt
                        self.traceback[m_name] = self.og_c
                        called = True
                        self.run_methods(
                            class_n, m_name,
                            current_obj is not None,
                            current_obj if current_obj is not None else class_n,
                            args, False,
                            obj_name=current_obj
                        )
                        if self.is_return:
                            if isinstance(left, str):
                                left = [left]
                            for v, n in zip(self.return_val, left):
                                self.variables[n] = v
                            self.is_return = False
                    elif name in list(self.functions.keys()):
                        a = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                        a = [self.convert_arg(ar.strip()) for ar in a]
                        self.functions[name]['end'] = self.cnt
                        self.traceback[name] = self.og_c
                        called = True
                        
                        self.run_functions(name, a, False)
                        if self.is_return:
                            if isinstance(left, str):
                                left = [left]
                            for v, n in zip(self.return_val, left):
                                self.variables[n] = v
                            self.is_return = False
                    elif self.in_func:
                        if self.is_priv and name in list(self.func_scope.keys()) or self.is_pub and self.func_name in list(self.func_scope.keys()):
                            a = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                            a = [self.convert_arg(ar.strip()) for ar in a]
                            ending = self.cnt
                            end_ogc = self.og_c
                            if self.is_priv:
                                self.func_scope[self.og_fname]["functions"][name]['end'] = self.cnt
                            elif self.is_pub:
                                self.func_scope[self.func_name]["functions"][name]['end'] = self.cnt
                            self.traceback[name] = self.og_c
                            called = True
                            self.run_functions(name, a, True)
                            if self.is_return:
                                if isinstance(left, str):
                                    left = [left]
                                for v, n in zip(self.return_val, left):
                                    self.variables[n] = v
                                self.is_return = False
                            self.cnt = ending
                            self.og_c = end_ogc
                    if not called:
                        name_str = name if isinstance(name, str) else ".".join(name)
                        if "." in name_str:
                            cls_part, m_part = name_str.rsplit(".", 1)
                            if cls_part in self.classes or cls_part in self.class_callers:
                                self.error(64, m_part, cls_part)
                            else:
                                self.error(62, cls_part)
                        else:
                            self.error(63, name_str)
                        return None
                    if not self.in_class[1] and isclass:
                        self.special[name]["access"] = False
                    
                    return
                elif main.startswith('sort('):
                    arg = self.special_split(main[5:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=1)
                    reverse = self.eval(arg[1].strip(), {}, self.variables) if len(arg) == 2 else False
                    if not isinstance(reverse, bool):
                        self.error(38)
                        return
                    name = self.eval(arg[0], {}, self.variables)
                    # sort(list, reverse=False) reverse being boolean, and list as variable name that is a list
                    if len(arg) > 2:
                        self.error(39, len(arg))
                        return
                    elif isinstance(name, (list, Vector)):
                        if any(not isinstance(a, (int, float)) for a in name):
                            self.error(122, "sort")
                            return
                        if isinstance(name, list):
                            if not reverse:
                                self.variables[left] = sorted(name)
                            elif reverse:
                                sort_val = sorted(name)
                                self.variables[left] = list(reversed(sort_val))
                            return
                        if not isinstance(name, list):
                            self.error(40)
                            return
                    return
                elif main.startswith("mean("):
                    arg = self.eval(main[5:-1].strip(), {}, self.variables)
                    if not isinstance(arg, (list, Array, tuple, Vector)):
                        self.error(41, arg)
                        return None
                    if any(not isinstance(a, (int, float)) for a in arg):
                        self.error(122, "mean")
                        return
                    val = sum(arg)
                    self.variables[left] = val / len(arg)
                    return
                elif main.startswith("median("):
                    arg = self.eval(main[7:-1].strip(), {}, self.variables)
                    if not isinstance(arg, (list, Array, tuple, Vector)):
                        self.error(41, arg)
                        return None
                    if any(not isinstance(a, (int, float)) for a in arg):
                        self.error(122, "median")
                        return
                    lists = sorted(arg)
                    length = len(lists) / 2
                    if not str(length).endswith(".5"):
                        mid1 = int(length) - 1
                        mid2 = mid1 + 1
                        stuffs = lists[mid1] + lists[mid2]
                        self.variables[left] = stuffs / 2
                    else:
                        mid = int(length)
                        self.variables[left] = float(lists[mid])
                    return
                elif main.startswith("mode("):
                    arg = self.eval(main[5:-1].strip(), {}, self.variables)
                    if not isinstance(arg, (list, Array, tuple, Vector)):
                        self.error(41, arg)
                        return None
                    if any(not isinstance(a, (int, float)) for a in arg):
                        self.error(122, "mode")
                        return
                    counts = {}
                    for i in arg:
                        counts[i] = 0
                    for i in arg:
                        counts[i] += 1
                    highest = 0
                    highester = None
                    for i in counts.keys():
                        if counts[i] == highest and not isinstance(highester, list):
                            highester = [highester, i]
                        elif counts[i] == highest and isinstance(highester, list):
                            highester.append(i)
                        elif counts[i] > highest:
                            highester = i
                            highest = counts[i]
                            
                    self.variables[left] = highester
                    return
                elif main.startswith("sum("):
                    arg = self.eval(main[4:-1].strip(), {}, self.variables)
                    if not isinstance(arg, (list, Array, tuple, Vector)):
                        self.error(41, arg)
                        return None
                    if any(not isinstance(a, (int, float)) for a in arg):
                        self.error(122, "sum")
                        return
                    self.variables[left] = sum(arg)
                    return
                elif main.startswith("max("):
                    arg = main[4:-1].strip().split(",", 1)
                    value = self.eval(arg[0], {}, self.variables)
                    if len(arg) == 2:
                        try:
                            self.variables[left] = max(value, default=self.eval(arg[1].strip(), {}, self.variables))
                        except Exception:
                            self.error(121, "max", arg[1])
                    else:
                        self.variables[left] = max(value)
                    return
                elif main.startswith("min("):
                    arg = main[4:-1].strip().split(",", 1)
                    value = self.eval(arg[0].strip(), {}, self.variables)
                    if len(arg) == 2:
                        try:
                            self.variables[left] = min(value, default=self.eval(arg[1].strip(), {}, self.variables))
                        except Exception:
                            self.error(121, "min", arg[1])
                    else:
                        self.variables[left] = min(value)
                    return
                
                elif main.startswith("reverse("):
                    arg = main[8:-1].strip()
                    value = self.eval(arg, {}, self.variables)
                    try:
                        self.variables[left] = value[::-1]
                    except Exception:
                        self.error(120, value)
                    return
                
                elif main.startswith("type("):
                    arg = main[5:-1].strip().split(",", 1)
                    value = self.eval(arg[0].strip(), {}, self.variables)
                    if len(arg) == 2:
                        mode = arg[1].strip()
                    else:
                        self.variables[left] = type(value)
                        return
                    self.variables[left] = self.types(value, mode)
                    return
                elif main.startswith("zip("):
                    arg = self.special_split(main[4:-1].strip(), ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                    new_list = []
                    for value in arg:
                        val = self.eval(value.strip(), {}, self.variables)
                        if not isinstance(val, (list, Array, Vector, tuple)):
                            self.error(119, type(val).__name__)
                        new_list.append(val)
                    self.variables[left] = list(zip(*new_list))
                    return
                elif main.startswith("hashmap("):
                    arg = self.special_split(main[8:-1].strip(), ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
                    if len(arg) < 2:
                        self.error(42, len(arg))
                        return None
                    arg[0] = self.eval(arg[0].strip(), {}, self.variables)
                    arg[1] = self.eval(arg[1].strip(), {}, self.variables)
                    if len(arg[0]) != len(arg[1]):
                        self.error(43)
                        return None
                    dicts = {}
                    for v in range(len(arg[1])):
                        dicts[arg[0][v]] = arg[1][v]
                    self.variables[left] = dicts
                    return
                
                elif main.startswith("check("):
                    # a function that checks an expression or a line to see if it is valid
                    # or does not leak out any errror
                    line = instruction[6:-1].strip()
                    try:
                        self.eval(line, {}, self.variables)
                        self.variables[left] = True
                    except Exception as e:
                        self.variables[left] = False
                        
                elif main.startswith("isinstance("):
                    arg = self.special_split(main[11:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                    value = self.eval(arg[0].strip(), {}, self.variables)
                    value2 = arg[0].strip() # for classes
                    given_type = arg[1].strip()
                    if given_type in self.classes.keys():
                        datatype = "<class_name> " + given_type
                    else:
                        try:
                            datatype = self.eval(given_type, {}, self.variables)
                        except Exception as e:
                            try:
                                datatype = self.eval(given_type)
                            except Exception as e:
                                self.error(99, given_type)
                                return
                    
                    if not isinstance(datatype, type) and datatype.startswith("<class_name>"):
                        dt = given_type
                        if not value2 in self.objects.keys():
                            self.variables[left] = False
                            return
                        c_obj = self.objects[value2]
                        self.variables[left] = True if c_obj["instance"] == dt == value or dt in c_obj["inherits"] else False # both tracks norma class instance and inherits
                    else:
                        self.variables[left] = isinstance(value, datatype)
                    return
                
                elif main.startswith("open("):
                    arg = self.special_split(main[5:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=3)
                    if len(arg) > 3:
                        self.error(132, len(arg))
                        return
                    elif len(arg) < 2:
                        self.error(133, len(arg))
                        return
                    encoding = None
                    if len(arg) == 3:
                        encoding = arg[2]
                    file = self.eval(arg[0].strip(), {}, self.variables)
                    modes = ["r", "w", "x", "a", "t", "b"]
                    mode = self.eval(arg[1].strip(), {}, self.variables)
                    if mode not in modes:
                        self.error(134, mode)
                        return
                    try:
                        if encoding is not None:
                            value = open(file, mode, encoding=encoding)
                        else:
                            value = open(file, mode)
                    except Exception as e:
                        if isinstance(e, FileExistsError):
                            self.error(100, file)
                        elif isinstance(e, FileNotFoundError):
                            self.error(73, file)
                        elif isinstance(e, IsADirectoryError):
                            self.error(135, file)
                        elif isinstance(e, NotADirectoryError):
                            self.error(136, file)
                        elif isinstance(e, PermissionError):
                            self.error(137, file)
                        elif isinstance(e, OSError):
                            self.error(138, file)
                        return
                    self.variables[left] = value
                    return
                    
                elif main.startswith("id("):
                    arg = self.eval(main[3:-1].strip(), {}, self.variables)
                    self.variables[left] = id(arg)
                    return
                
                elif main.startswith("isenclosed("):
                    arg = self.special_split(main[11:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=4)
                    string = self.eval(arg[0].strip(), {}, self.variables)
                    left = self.eval(arg[1].strip(), {}, self.variables)
                    right = self.eval(arg[2].strip(), {}, self.variables)
                    return_index = self.eval(arg[3].strip(), {}, self.variables) if len(arg) == 4 else False
                    
                    n = len(string)
                    result = False
                    indx = [n + 1, n + 2]
                    
                    for cnt_l in range(n):
                        if not string.startswith(left, cnt_l):
                            continue
                    
                        pos = string.find(right, max(0, cnt_l + 2 - len(right)))
                    
                        if pos != -1:
                            cnt_r = pos + len(right)
                            indx = [cnt_l, cnt_r]
                            result = True
                            break
                    
                    result = indx if return_index else result
                    self.variables[left] = result
                    return
                elif main.startswith("haskey("):
                    arg = self.special_split(main[7:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=2)
                    map_value = self.eval(arg[0].strip(), {}, self.variables)
                    key_name = self.eval(arg[1].strip(), {}, self.variables)
                    if not isinstance(map_value, (dict, HashMap)):
                        self.error(123, "haskey()", type(map_value).__name__)
                    if key_name in map_value.keys():
                        value = True
                    value = False
                    self.variables[left] = value
                    return
                
                elif main.startswith("hasvalue("):
                    arg = self.special_split(main[7:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=2)
                    map_value = self.eval(arg[0].strip(), {}, self.variables)
                    value_name = self.eval(arg[1].strip(), {}, self.variables)
                    if not isinstance(map_value, (dict, HashMap)):
                        self.error(123, "haskey()", type(map_value).__name__)
                    if value_name in map_value.values():
                        value = True
                    value = False
                    self.variables[left] = value
                    return
                
                elif main.startswith("isconstant("):
                    arg = main[11:-1].strip()
                    if arg not in self.variables and arg not in self.constants:
                        self.error(18, arg)
                    self.variables[left] = self.constants[arg][0]
                
                elif main.startswith("remprefix("):
                    arg = self.special_split(main[10:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=2)
                    string = self.eval(arg[0], {}, self.variables)
                    target = self.eval(arg[1], {}, self.variables)
                    if not isinstance(string, str) or not isinstance(target, str):
                        self.error(57, "remprefix(")
                        return
                    self.variables[left] = string.removeprefix(target)
                    return
                
                elif main.startswith("remsuffix("):
                    arg = self.special_split(main[10:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=2)
                    string = self.eval(arg[0], {}, self.variables)
                    target = self.eval(arg[1], {}, self.variables)
                    if not isinstance(string, str) or not isinstance(target, str):
                        self.error(57, "remsuffix(")
                        return
                    self.variables[left] = string.removesuffix(target)
                    return
                
                elif main.startswith("index("):
                    arg = self.special_split(main[6:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=4)
                    if len(arg) < 2:
                        self.error(156, "index()", "2 to 4", len(arg))
                        return
                    elif len(arg) > 4:
                        self.error(156, "index()", "2 to 4", len(arg))
                        return
                    lst = self.eval(arg[0].strip(), {}, self.variables)
                    target = self.eval(arg[1].strip(), {}, self.variables)
                    start, end = None, None
                    if len(arg) >= 3:
                        start = self.eval(arg[2].strip(), {}, self.variables)
                        if len(arg) == 4:
                            end = self.eval(arg[3].strip(), {}, self.variables)
                    if start is not None and end is not None:
                        self.variables[left] = lst.index(target, start=start, end=end)
                    elif start is not None:
                        self.variables[left] = lst.index(target, start=start)
                    elif end is not None:
                        self.variables[left] = lst.index(target, end=end)
                    else:
                        self.variables[left] = lst.index(target)
                    return
                
                elif main.startswith("update("):
                    arg = self.special_split(main[7:-1].strip(), ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"), limit=2)
                    if len(arg) != 2:
                        self.error(156, "update()", "2", len(arg))
                        return
                    dictionary = self.eval(arg[0].strip(), {}, self.variables)
                    listofdict = self.eval(arg[1].strip(), {}, self.variables)
                    if not isinstance(dictionary, dict):
                        self.error(123, type(dictionary).__name__)
                        return
                    if not isinstance(listofdict, list):
                        self.error(41, listofdict)
                        return
                    for c, d in enumerate(listofdict):
                        if not isinstance(d, dict):
                            self.error(157, type(d).__name__, c)
                            return
                    self.variables[left] = dictionary.update(*listofdict)
                    return
                
                elif main.startswith("attr("):
                    arg = main[5:-1].strip()
                    if arg not in self.objects and arg not in self.classes:
                        self.error(160, "attr()", arg)
                        return
                    attributes = self.objects[arg]["variables"]["<attr>"] if arg in self.objects else self.classes[arg]["variables"]["<attr>"]
                   
                    self.variables[left] = attributes
                    return
                
                elif main.startswith("get("):
                    arg = self.special_split(main[4:-1].strip(), ",", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"), limit=2)
                    if len(arg) < 2:
                        self.error(156, "get", "2", len(arg))
                        return
                    elif len(arg) > 3:
                        self.error(156, "get", "3", len(arg))
                        return
                    value = self.eval(arg[0].strip(), {}, self.variables)
                    target = self.eval(arg[1].strip(), {}, self.variables)
                    exception = self.eval(arg[2].strip(), {}, self.variables) if len(arg) == 3 else None
                    if not isinstance(value, (dict, HashMap)):
                        self.error(123, "get()", type(value).__name__)
                        return
                    
                    self.variables[left] = value.get(target, exception)
                    return
                
                elif main in self.functions.keys():
                    arg = self.functions[main.strip()]
                    # just copies it as variable left name
                    self.functions[left] = arg
                    self.variables[left] = f"<veyl-function: {main}>"
                    return
                # handles object instantiation
                elif any(main.startswith(a + "(") for a in tuple(self.classes.keys())):
                    name = None
                    original = main
                    main = main.split("(", 1)[0].strip()
                    for i in self.classes.keys():
                        if i == main:
                            name = i
                    if name is None:
                        self.error(62, main)
                        return
                    main = original
                    self.objects[left] = {
                        "variables": {k: copy.deepcopy(v) for k, v in self.classes[name]["variables"].items()},
                        "instance": name,
                        "inherits": self.classes[name]["inherits"]
                    }
                    const_name = syntax_encloser.MethodSSE.name_for("constructor")
                    if "(" in main and ")" in main and const_name in list(self.classes[name]["methods"].keys()):
                        args = main[:-1].split("(", 1)
                        name = args[0]
                        
                        m_name = const_name
                        args = args[1].split(',')
                        args = [self.convert_arg(arg.strip()) for arg in args]
                        self.classes[name]["methods"][const_name]["end"] = self.cnt
                        self.run_methods(name, m_name, True, left, args, False, obj_name=left),
                    self.class_callers[left] = name
                    self.variables[left] = name
                    ogl = left
                    left = "<" + left + ">"
                    self.variables[left] = ogl
                    return
                # handles list, tuples, dictionaries
                elif main.startswith(("[", "(", "{")):
                    # this code handles item values where not only it supports normally loading items, but also items that stretches with the end further down on the code
                    # normal assignment
                    if main.startswith("[") and main.endswith("]") or main.startswith("(") and main.endswith(")") or main.startswith("{") and main.endswith("}"):
                        value = self.eval(main, {}, self.variables)
                        if isinstance(left, list) and isinstance(value, tuple):
                            for var, val in zip(left, value):
                                self.variables[var] = val
                        else: self.variables[left] = value
                        return
                    else:
                        # handles complex long assignments (like multi lined)
                        args = main.strip()
                        structure, count, c_ogc = self.get_items(args)
                        self.cnt = count - 1
                        self.og_c = c_ogc - 1
                        item_now = ""
                        for i in structure:
                            item_now += str(i)
                        self.variables[left] = self.eval(item_now, {}, self.variables)
                    return
                elif self.library and ismethod:
                    # checks if it's floating point number (ismethod ignores dots inside strings/brackets)
                    flt_check = right.split(".", 1)
                    d1 = flt_check[0]
                    d2 = flt_check[1]
                    if d1.strip().isdigit() and d2.strip().isdigit():
                        self.variables[left] = self.eval(main, {}, self.variables)
                        return
                    
                    if any(right.strip().startswith(self.library_name[l] + ".") and l in self.library for l in self.nplibs.keys()):
                        struct = right.split(".", 1)
                        key = self.name_library[struct[0]]
                        module = self.nplibs[key]
                        lib = module(self)
                        result = lib.process(instruction, variant="av")
                        if result == [] or result is None:
                            pass
                            
                        if len(result) >= 1:
                            self.variables = result[0]
                            return "<<from_library>>"
                    else:
                        lib = libraries(self)
                        
                        result = lib.process((left, right), self.variables, variant="av")
                        if result[0] is None or isinstance(result[0], dict) and result[0] == {}:
                            pass
                        else:
                            self.variables = result[0]
                            libs = True
                            return "<<from_library>>"
                        
                if not libs:
                    """
                    3rd Layer of parsing, which is evaluation, all assignments are
                    """
                    value = self.eval(main, {}, self.variables)
                    if isinstance(left, list) and isinstance(value, tuple):
                        for var, val in zip(left, value):
                            self.variables[var] = val
                    else: self.variables[left] = value
        if not pre_run:
            if True:
                built_in_functions(left, main, right, ismethod)
#            except Exception as e:
#                # If this error handler get commented out, it is a mistake, as it is for debugging purposes
#                if isinstance(e, ZeroDivisionError):
#                    self.error(4)
#                    return None
#                if isinstance(e, MemoryError):
#                    self.error(7)
#                    return
#                if isinstance(e, NameError):
#                    self.error(18, main)
#                    return
#                self.error(6, right)
#                print(e)
#                return None
        if temp:
            self.variables.pop(temp, None)
            self.constants.pop(temp, None)
        # AFTER VARIABLE MANIPULATIONS
        if not isinstance(left, list):
            name = [left]
        else:
            name = left
        for l in name:
            if self.in_class[1]:
                if self.in_class[2] is not None:
                    # running on an object instance - only that instance's
                    # entry in self.objects may be updated, never the shared
                    # class definition in self.classes
                    if self.in_class[2] in self.objects and l in self.objects[self.in_class[2]]["variables"].keys():
                        self.objects[self.in_class[2]]["variables"][l] = self.variables[l]
                
                elif any(l in self.classes[vs]["variables"].keys() for vs in self.classes.keys()):
                    self.classes[self.in_class[0]]["variables"][l] = self.variables[l]
                if isstatic:
                    self.classes[self.in_class[0]]["static"]["variables"][l] = self.variables[l]
            if self.variable_info[l]["isprotected"]:
                self.protected[l] = ["public", self.variables[l]]
            elif l in self.constants and self.constants[l][0] and self.constants[l][1] == None and l in self.variables.keys():
                self.constants[l][1] = self.variables[l]
            elif l in self.constants and self.constants[l][0] and self.constants[l][1] != None and l in self.variables.keys():
                self.constants[l][0] = False
            if dt != "<any>":
                if ismap:
                    dt = "hashmap"
                self.variables[l] = self.datatype_convert(self.variables[l], dt, token=token)
                self.variable_info[l]["datatype"] = "Nonetype" if dt == "void" else dt
        if flag and not isinstance(left, list):
            veyl_builtins.mark(self, left, flag)
        return
        
    def removed_method(self, text, keep=()):
        """Reports the old `value.method()` syntax. Returns True if `text` uses it."""
        parts = self.special_split(text.strip(), ".", ('"', "'", "(", "[", "{"), ('"', "'", ")", "]", "}"))
        if len(parts) < 2:
            return False
        target = parts[0].strip()
        if target not in self.variables and not target.startswith(('"', "'")):
            return False
        for part in parts[1:]:
            name = part.split("(", 1)[0].strip()
            if "(" in part and name in veyl_builtins.NAMES and name not in keep:
                self.error(155, name)
                return True
        return False
    
    def plain_builtins(self, instruction):
        """
        a separate method for separating built in functions in the main parser (execute_functions)
        these are all built ins, in the future, it would grow and have more built ins options
        """
        if not instruction.endswith(")"):
            self.error(109)
        if instruction.startswith('output('):
            # a function that outputs values or multiple values
            stdout = self.handle_output(instruction)
            # MAIN PROGRAM STRING MUST BE A RAW STRING FOR THIS
            if "\\" in str(stdout): # processes backslashes
                stdout = stdout.encode().decode("unicode_escape")
            return stdout
        
        elif instruction.startswith("exec("):
            # a function that executes strings as veyl executables
            code = self.eval(instruction[5:-1], {}, self.variables)
            try:
                vey = VEY(code, self.nplibs)
                vey.execute()
            except Exception as e:
                # python errors shouldn't leak out'
                self.error(1000, type(e).__name__, e)
            return
        
        elif instruction.startswith("help("):
            # helper, opens up the helper repl
            arg = instruction[5:-1].strip()
            if arg == "":
                self.helper("<none>")
            else:
                self.helper(arg)
            
        elif instruction.startswith('quit()'):
            self.Errors["QuitError"] = True # a hidden error just to stop the program without affecting the main python program
            return

    def ran(self, main):
        # for the built in range(start, end, set)
        # the range() function, i just ask myself why did i did this?
        arg = main[6:-1].split(',')
        start = self.eval(arg[0], {}, self.variables)
        end = self.eval(arg[1], {}, self.variables) if len(arg) >= 2 else None
        set = self.eval(arg[2], {}, self.variables) if len(arg) == 3 else 1
        if not isinstance(start, int):
            self.error(47)
            return None
        elif not isinstance(end, int) and end is not None:
            self.error(48, end)
            return None
        elif not isinstance(set, int):
            self.error(49, set)
            return None
        if end is None:
            list_ran = range(0, start, set)
        else:
            list_ran = range(start, end, set)
        return list_ran
        
    def handle_num_function(self, left, right):
        """Prepares and process the arguments of num()"""
        try:
            func_params = right[4:-1].split(',')
            if len(func_params) == 2:
                value = self.eval(func_params[0].strip(), {}, self.variables)
                numsys = func_params[1].strip().strip('"')
                self.variables[left] = self.num(value, numsys)
            else:
                self.error(45)
                return
        except Exception as e:
            self.error(68, e)
            return
    
    def handle_output(self, instruction):
        """handles for the output() function
        this not only handles printing variables and values, but also built in functions, expressions,
        user defined functions, class methods (in and out of the class scope), and even formsted strings
        """
        content = instruction[7:-1].strip() if instruction.startswith("output(") else instruction # Extract content within output(...)
        if not content:
            return ""
        if self.special_find(content, ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}")):
            args = self.special_split(content, ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
            output = ""
            for v in args:
                value = self.handle_output(v.strip())
                if value is None:
                    continue
                output += str(value) + " "
            return output
        # Handle output of string literals, variables, and expressions    
        if content.startswith('call ') or self._is_bare_call(content):
            arg = content[5:-1].split('(', 1) if content.startswith('call ') else content[:-1].split('(', 1)
            name = arg[0]
            polymorph = False
            isclass = False
            v = ""
            object_name = None
            called = False
            if any(name.startswith(aa+".") for aa in list(self.variables.keys())):
                
                try:
                    polymorph = True
                    name = name.rsplit(".")
                    object_name = name[0]
                    name = self.eval(name[0], {}, self.variables) + "." + name[1]
                except Exception:
                    name = arg[0]
            if any(name == a for a in list(self.class_callers.keys())) or any(name.startswith(a) for a in list(self.classes.keys())) or self.in_class[1] and content in self.special[self.in_class[0]]["variables"].keys():
                name = name.strip().rsplit(".", 1)
                m_name = name[1]
                self.traceback[m_name] = self.og_c
                if any(name[0].startswith(a) for a in list(self.class_callers.values())):
                    if polymorph:
                        for i in list(self.class_callers.keys()):
                            if self.class_callers[i] == name[0]:
                                name = self.class_callers[i]
                    else: name = self.class_callers[name[0]]
                else: name = name[0]
                if m_name not in self.classes[name]["methods"].keys():
                    self.error(64, m_name, name)
                    return
                if self.classes[name]["methods"][m_name].get("type") == "priv":
                    self.error(71, m_name, name)
                    return
                args = arg[1].split(',')
                args = [self.convert_arg(arg.strip()) for arg in args]
                self.classes[name]["methods"][m_name]["end"] = self.cnt 
                t = False if self.classes[name]["methods"][m_name]["type"] == "pub" else True
                isclass = object_name is None
                called = True
                self.run_methods(name, m_name, object_name is not None, object_name, args, t)
                if self.is_return:
                    for val in self.return_val:
                        v += str(val) + " "
                    self.is_return = False
            elif self.in_class[1] and name in self.classes[self.in_class[0]]["methods"].keys():
                # runs class methods within the class itself
                m_name = name.strip()
                class_n = self.in_class[0]
                current_obj = self.in_class[2]  # None if running on the class itself (static), else the instance name
                classes = self.classes[class_n]
                args = arg[1].split(',')
                args = [self.convert_arg(arg.strip()) for arg in args]
                classes["methods"][m_name]["end"] = self.cnt
                self.traceback[m_name] = self.og_c
                isclass = True
                called = True
                self.run_methods(
                    class_n, m_name,
                    current_obj is not None,
                    current_obj if current_obj is not None else class_n,
                    args, False,
                    obj_name=current_obj,
                    isstatic=self.classes[name]["methods"][m_name]["isstatic"]
                )
                if self.is_return:
                    for val in self.return_val:
                        v += str(val) + " "
                    self.is_return = False
            elif name in list(self.functions.keys()):
                a = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                a = [self.convert_arg(ar.strip()) for ar in a]
                self.functions[name]['end'] = self.cnt
                self.traceback[name] = self.og_c
                called = True
                self.run_functions(name, a, False)
                if self.is_return:
                    
                    for val in self.return_val:
                        v += str(val) + " "
                    self.is_return = False
            elif self.in_func:
                if self.is_priv and name in list(self.func_scope.keys()) or self.is_pub and self.func_name in list(self.func_scope.keys()):
                    a = self.special_split(arg[1], ",", ("'", '"', "(", "[", "{"), ("'", '"', ")", "]", "}"))
                    a = [self.convert_arg(ar.strip()) for ar in a]
                    ending = self.cnt
                    end_ogc = self.og_c
                    if self.is_priv:
                        self.func_scope[self.og_fname]["functions"][name]['end'] = self.cnt
                    elif self.is_pub:
                        self.func_scope[self.func_name]["functions"][name]['end'] = self.cnt
                    self.traceback[name] = self.og_c
                    called = True
                    self.run_functions(name, a, True)
                    if self.is_return:
                        for val in self.return_val:
                            v += str(val) + " "
                        self.is_return = False
                    self.cnt = ending
                    self.og_c = end_ogc
            if not called:
                # nothing matched this name as a class, class-method, or function
                name_str = name if isinstance(name, str) else ".".join(name)
                if "." in name_str:
                    cls_part, m_part = name_str.rsplit(".", 1)
                    if cls_part in self.classes or cls_part in self.class_callers:
                        self.error(64, m_part, cls_part)
                    else:
                        self.error(62, cls_part)
                else:
                    self.error(63, name_str)
                return None
            if not self.in_class[1] and isclass:
                self.special[name]["access"] = False
            return v
        elif content.startswith('"') and content.endswith('"') or content.endswith("'") and content.startswith("'"):
            return content[1:-1]  # Output string literal
        elif self.in_class[1] and content in self.classes[self.in_class[0]]["variables"].keys() and not self.in_class[4]:
            return self.classes[self.in_class[0]]["variables"][content]
        elif content in self.variables.keys():
            return self.variables[content]  # Output variable value
        elif content.startswith('f(') and content.endswith(')'):  # Format handling
            content = content.strip('f(').strip(')')
            if content.startswith('"') and content.endswith('"') or content.startswith("'") and content.endswith("'"):
                content = content[1:-1]
            # Extract expressions inside the curly braces and evaluate
            new_content = ""
            parts = re.split(r'({[^}]*})', content)  # Split by expressions in curly braces
            for part in parts:
                if part.startswith("{") and part.endswith("}"):
                    expression = part[1:-1]  # Remove curly braces
                    evaluated = self.eval(expression, {}, self.variables)
                    new_content += str(evaluated)  # Append the evaluated result
                else:
                    new_content += part  # Append the literal text
            return new_content
        else:
            try:
                if any(a in content for a in list(self.variables.keys())) and self.in_class[1]:
                    c = content.split(".")
                    if len(c) > 1:
                        content = c[1]
                conts = self.special_split(content, ",", ("(", "'", '"'), (")", "'", '"'))
                if isinstance(conts, list) and len(conts) > 1:
                    outputs = []
                    for i, val in enumerate(conts):
                        if val.startswith('"') and val.endswith('"') or val.endswith("'") and val.startswith("'"):
                            outputs.append(val[1:-1])
                            
                        else: outputs.append(self.handle_output(val))
                    conts = ""
                    for i in outputs:
                        conts += str(i) + " "
                    return conts
                self.assign_variable(f"<<output>> = {content}", fromsystem=True)
                v = self.variables.pop("<<output>>", None)
                if isinstance(content, str) and isinstance(v, tuple):
                    t = ""
                    for i in v:
                        t += str(i) + " "
                    v = t
                    
                return v
            except Exception as e:
                # If this error handler get commented out, it is a mistake, as it is for debugging purposes
                if isinstance(e, ZeroDivisionError):
                    self.error(4)
                    return None
                if isinstance(e, MemoryError):
                    self.error(7)
                    return
                if isinstance(e, (IndexError, KeyError, TypeError, AttributeError, RecursionError)):
                    self.python_error(e, content)
                elif not any(self.Errors.values()):
                    self.error(46, content)
                return None

    def handle_class(self, line):
        insts = line[5:].strip()
        inherits = False
        if insts.endswith("{"): insts = insts[:-1].strip()
        inheritances = []
        if "(" in insts and ")" in insts:
            insts = insts[:-1].split("(", 1)
            inheritances = insts[1].split(',')
            inherits = True
            insts = insts[0]
            
        self.classes[insts] = {"methods": {}, "variables": {"<dict>": {}, "<attr>": []}, "inherits": inheritances, "static": {"variables": {}, "methods": []}}
        if inherits:
            for i in inheritances:
                parent_const = {}
                if i not in self.classes.keys():
                    continue
                parent_const.update(copy.deepcopy(self.classes[i]))
                const_name = syntax_encloser.MethodSSE.name_for("constructor")
                if const_name in self.classes[i]["methods"].keys():
                    parent_const["methods"]["_" + i + "_" + const_name] = self.classes[i]["methods"][const_name].copy() # so both constructors don't get over written
                    del parent_const["methods"][const_name]
                if i:
                    self.classes[insts]["methods"].update(parent_const["methods"])
                    self.classes[insts]["variables"].update(parent_const["variables"])
                    self.classes[insts]["variables"]["<dict>"].update(parent_const["variables"])
                    self.classes[insts]["variables"]["<attr>"].extend(list(parent_const["methods"].keys()))
                    self.classes[insts]["variables"]["<attr>"].extend(list(parent_const["variables"].keys()))   
        self.special[insts] = {"variables": {}, "methods": {}, "access": False} # this stores class variable and method names here
        block, count, eogc = self.get_block()
        code = self.prep_exec(block)
        self.in_class = [insts, True, None, True, False]
        self.exec_block(code, count, class_exec=True)
        self.in_class = [None, False, None, False, False]
        self.cnt = count - 1
        self.og_c = eogc - 1
        return insts
    
    def process_class_init(self):
        self.classes[self.in_class[0]]["variables"].update(self.variables)
        self.process_vars()
        del self.variables
        return
    
    def delete_target(self, arg):
        """
        Deletes a single delete-target. Supports:
        - plain names: variables, functions, classes, object instances, imported libraries
        - bracket access: list/dict elements, e.g. arr[0], mp["key"]
        - dot access: object attributes (obj.attr) and class-level
          attributes/methods (ClassName.attr / ClassName.method)
        Called once per comma-separated target, so
        `delete a, obj.attr, arr[0], math` deletes all four in one line.
        """
        arg = arg.strip()
        if not arg:
            return
    
        base, accessors = self.parse_delete_target(arg)
        if accessors:
            if base not in self.variables:
                self.error(18, base)
                return
            current = self.variables[base]
            try:
                for accessor in accessors[:-1]:
                    key = self.eval(accessor, {}, self.variables)
                    current = current[key]
                final_key = self.eval(accessors[-1], {}, self.variables)
                del current[final_key]
            except (KeyError, IndexError, TypeError) as e:
                if isinstance(type(e), IndexError):
                    self.error(14, base, len(current) if hasattr(current, "__len__") else "?", accessors[-1])
                elif isinstance(type(e), KeyError):
                    self.error(74, final_key, current)
                else:
                    self.error(6, self.Instructions[self.cnt])
                
            return
    
        if self.special_find(arg, ".", ('"', "'"), ('"', "'")):
            obj_name, attr = arg.split(".", 1)
            obj_name = obj_name.strip()
            attr = attr.strip()
            if obj_name in self.class_callers:
                # live object instance - delete an instance attribute
                deleted = False
                if obj_name in self.objects and attr in self.objects[obj_name]["variables"]:
                    del self.objects[obj_name]["variables"][attr]
                    deleted = True
                if self.in_class[1] and self.in_class[2] == obj_name and attr in self.variables:
                    del self.variables[attr]
                    deleted = True
                if not deleted:
                    self.error(18, attr)
                return
    
            if obj_name in self.classes:
                # class itself - delete a class-level attribute or method
                if attr in self.classes[obj_name]["variables"]:
                    del self.classes[obj_name]["variables"][attr]
                    if attr in self.classes[obj_name]["variables"].get("<attr>", []):
                        self.classes[obj_name]["variables"]["<attr>"].remove(attr)
                elif attr in self.classes[obj_name]["methods"]:
                    del self.classes[obj_name]["methods"][attr]
                    if obj_name in self.special and attr in self.special[obj_name]["methods"]:
                        del self.special[obj_name]["methods"][attr]
                else:
                    self.error(18, attr)
                return
    
            self.error(18, obj_name)
            return
    
        # plain name - object instance, variable, function, class, or library
        base = arg
        if base in self.class_callers:
            self.class_callers.pop(base)
            if base in self.objects:
                del self.objects[base]
            if base in self.variables:
                del self.variables[base]
            internal = "<" + base + ">"
            if internal in self.variables:
                del self.variables[internal]
            if base in self.constants:
                del self.constants[base]
        elif base in self.variables:
            del self.variables[base]
            if base in self.variable_info:
                del self.variable_info[base]
            if base in self.constants:
                del self.constants[base]
            if base in self.public:
                del self.public[base]
        elif base in self.functions:
            del self.functions[base]
        elif base in self.classes:
            del self.classes[base]
            if base in self.special:
                del self.special[base]
        elif base in self.library or base in self.name_library:
            lib_key = self.name_library.get(base, base)
            if lib_key in self.library:
                self.library.remove(lib_key)
            rename = self.library_name.pop(lib_key, None)
            if rename is not None:
                self.name_library.pop(rename, None)
            if lib_key in self.nplibs:
                del self.nplibs[lib_key]
            if lib_key in self.nplibs_acc:
                del self.nplibs_acc[lib_key]
        else:
            self.error(18, base)
            
    def run_injected_method(self, name, **dynamic_args):
        """
        Runs a method a library has registered for injection into veyl's own
        execution lifecycle (e.g. debug's screen clear / interface renderer),
        rather than the normal instruction-triggered dispatch path.
        Builds a fresh library instance so it reflects current live state (same
        pattern as ordinary library calls), looks up the registered method and
        its declared extra argument names, and calls it.
        """
        lib = libraries(self)
        injections = lib.get_injections()
        if name not in injections:
            return None
        entry = injections[name]
        method = entry["method"]
        call_args = {a: dynamic_args[a] for a in entry["args"] if a in dynamic_args}
        return method(**call_args)
    
    def parse_delete_target(self, arg):
        """
        Parses a delete target like arrays[0][1]["key"] into a base variable
        name and an ordered list of raw (unevaluated) accessor expressions,
        e.g. ("arrays", ["0", "1", '"key"']). Returns (base, []) if there are
        no brackets at all (a plain name).
        """
        arg = arg.strip()
        if "[" not in arg:
            return arg, []
        base, rest = arg.split("[", 1)
        rest = "[" + rest
        accessors = []
        depth = 0
        current = ""
        in_string = None
        i = 0
        while i < len(rest):
            ch = rest[i]
            if in_string:
                current += ch
                if ch == in_string:
                    in_string = None
                i += 1
                continue
            if ch in ("'", '"'):
                in_string = ch
                current += ch
                i += 1
                continue
            if ch == "[":
                depth += 1
                if depth == 1:
                    current = ""  # start fresh, don't include the opening bracket
                    i += 1
                    continue
            if ch == "]":
                depth -= 1
                if depth == 0:
                    accessors.append(current)
                    current = ""
                    i += 1
                    continue
            current += ch
            i += 1
        return base.strip(), accessors
    
    def helper(self, topic):
        veylhelper = VeylHelper(self)
        veylhelper.start(topic)
            
    def process_sse(self, code, types="syntax"):
        data = syntax_encloser.Data(self)
        # this is a beta feature, only library has functionality for Custom Module Injections

        if types == "syntax":
            sse = syntax_encloser.SyntaxSSE(data, code)
            
        elif types == "class":
            sse = syntax_encloser.MethodSSE(data, code)
            
        elif types == "value":
            sse = syntax_encloser.ValueSSE(data, code)
            
        elif types == "library":
            sse = syntax_encloser.LibrarySSE(data, code) # for now, only this one has functionality
        
        elif types == "deep":
            sse = syntax_encloser.DeepSA(data, code)
        value = sse.parse()
        value = sse.execute(value)
        return value