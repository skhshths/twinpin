"""Turn a twinpin Python script into an Arduino sketch (C++).

Supported Python: the twinpin components and functions, int/float/bool/str
variables, fixed lists, functions, if/elif/else, while, for over range() or a
list, break/continue/return, print() and f-strings, and the math, time and
random helpers listed in _ext(). Top-level code becomes setup(); a final
top-level `while True:` becomes loop().
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass, field

from .errors import TwinpinError
from .spec import BOOL, COMPONENTS, FLOAT, FUNCTIONS, INT, PI_ONLY_KWARGS, STR, VOID, param_type

__all__ = ["TranspileError", "TranspileResult", "transpile"]

CTYPE = {INT: "long", FLOAT: "float", BOOL: "bool", STR: "String", VOID: "void"}
RANK = {BOOL: 0, INT: 1, FLOAT: 2}
ANNOTATIONS = {"int": INT, "float": FLOAT, "bool": BOOL, "str": STR}
ZERO = {INT: "0", FLOAT: "0", BOOL: "false", STR: '""'}
BUILTINS = {"print", "int", "float", "str", "bool", "abs", "min", "max", "round", "len", "range"}
MODULES = {"twinpin", "time", "random", "math"}
MATH_FLOAT = {"sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "atan2", "exp", "log",
              "log10", "hypot", "pow", "fabs", "radians", "degrees"}
MATH_INT = {"floor", "ceil"}

# C precedence, higher binds tighter
TERN, LOR, LAND, BOR, BXOR, BAND, EQ, REL, SHIFT, ADD, MUL, UNARY, POSTFIX, ATOM = range(3, 17)
BINOPS = {
    ast.Add: ("+", ADD), ast.Sub: ("-", ADD), ast.Mult: ("*", MUL), ast.Div: ("/", MUL),
    ast.LShift: ("<<", SHIFT), ast.RShift: (">>", SHIFT), ast.BitAnd: ("&", BAND),
    ast.BitOr: ("|", BOR), ast.BitXor: ("^", BXOR),
}
CMPOPS = {ast.Eq: ("==", EQ), ast.NotEq: ("!=", EQ), ast.Lt: ("<", REL), ast.LtE: ("<=", REL),
          ast.Gt: (">", REL), ast.GtE: (">=", REL)}
AUG_DIRECT = {ast.Add, ast.Sub, ast.Mult, ast.Div, ast.LShift, ast.RShift, ast.BitAnd, ast.BitOr, ast.BitXor}

RESERVED = set("""
auto break case char const continue default do double else enum extern float for goto if int long
register return short signed sizeof static struct switch typedef union unsigned void volatile while
bool true false class new delete this template namespace using public private protected virtual
friend operator inline try catch throw typename explicit mutable export asm nullptr constexpr
setup loop main delay delayMicroseconds millis micros random randomSeed tone noTone abs min max round
constrain map pow sq sqrt sin cos tan floor ceil radians degrees pinMode digitalWrite digitalRead
analogRead analogWrite HIGH LOW INPUT OUTPUT INPUT_PULLUP PI HALF_PI TWO_PI DEG_TO_RAD RAD_TO_DEG
EULER Serial String byte word boolean bit lowByte highByte LED_BUILTIN twinpin TWINPIN_LEN NULL F
A0 A1 A2 A3 A4 A5 A6 A7 interrupts noInterrupts
""".split())

UNSUPPORTED = {
    "ListComp": "list comprehensions", "DictComp": "dict comprehensions", "SetComp": "set comprehensions",
    "GeneratorExp": "generator expressions", "Dict": "dictionaries", "Set": "sets",
    "Lambda": "lambda functions", "Tuple": "tuples", "Try": "try/except", "With": "with blocks",
    "ClassDef": "classes", "AsyncFunctionDef": "async functions", "Await": "async code",
    "Yield": "generators", "YieldFrom": "generators", "Starred": "* unpacking", "Raise": "raise",
    "Assert": "assert", "Delete": "del", "Match": "match statements", "Slice": "slices",
    "NamedExpr": "the := operator", "Nonlocal": "nonlocal",
}

NANO_PWM = {3, 5, 6, 9, 10, 11}
PWM_PROPS = {"brightness", "red", "green", "blue", "speed", "max_power"}
PWM_METHODS = {("RGBLed", "set_color"), ("Motor", "forward"), ("Motor", "backward")}
ALWAYS_PWM_METHODS = {("Led", "pulse"), ("LedGroup", "pulse")}
LIB_DEFINES = {"servo": "TWINPIN_USE_SERVO", "wire": "TWINPIN_USE_WIRE"}


class TranspileError(TwinpinError):
    def __init__(self, message, node=None, filename="<script>"):
        self.lineno = getattr(node, "lineno", None)
        where = f"{filename}:{self.lineno}" if self.lineno else filename
        super().__init__(f"{where}: {message}")


@dataclass
class TranspileResult:
    code: str
    warnings: list
    uses_servo: bool


@dataclass
class Func:
    name: str
    node: ast.FunctionDef
    params: list
    defaults: dict
    annotated: dict
    locals: set
    globals_: set
    returns_value: bool
    ret_annotation: str | None
    types: dict = field(default_factory=dict)
    arg_types: list = field(default_factory=list)
    ret: str | None = None


@dataclass
class Comp:
    name: str
    cls: str
    call: ast.Call
    stmt: ast.stmt
    pin_code: str = ""
    pin_num: int | None = None
    pins: dict = field(default_factory=dict)


class Ctx:
    def __init__(self, scope, in_loop_fn=False, loop_locals=(), inline=()):
        self.scope = scope
        self.in_loop_fn = in_loop_fn
        self.depth = 0
        self.loop_locals = set(loop_locals)
        self.inline = set(inline)
        self.declared = set()
        self.counters = {}

    def fresh(self, base):
        n = self.counters[base] = self.counters.get(base, 0) + 1
        return base if n == 1 else f"{base}{n}"


def transpile(source, filename="<script>", pinmap=None, board="nano"):
    """Translate twinpin Python source to Arduino C++. Returns a TranspileResult."""
    return _Transpiler(source, filename, pinmap or {}, board).run()


def _names(node):
    return [n for n in ast.walk(node) if isinstance(n, ast.Name)]


def _stores(node):
    return [n.id for n in _names(node) if isinstance(n.ctx, ast.Store)]


def _is_true(node):
    return isinstance(node, ast.Constant) and node.value is True


def _is_const(node):
    if isinstance(node, ast.Constant):
        return node.value is not None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return isinstance(node.operand, ast.Constant) and isinstance(node.operand.value, (int, float))
    if isinstance(node, ast.List):
        return bool(node.elts) and all(_is_const(e) for e in node.elts)
    return False


def _c_string(s):
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{s}"'


def _float_lit(v):
    if v != v:
        return "NAN"
    if v in (float("inf"), float("-inf")):
        return "INFINITY" if v > 0 else "-INFINITY"
    r = repr(float(v))
    return r if any(c in r for c in ".e") else r + ".0"


def _direct_break(body):
    for s in body:
        if isinstance(s, ast.Break):
            return True
        if isinstance(s, ast.If) and (_direct_break(s.body) or _direct_break(s.orelse)):
            return True
    return False


class _Transpiler:
    def __init__(self, source, filename, pinmap, board):
        self.source = source
        self.filename = filename
        self.pinmap = {int(k): str(v) for k, v in pinmap.items()}
        self.board = board
        self.warnings = []
        self.modules = {}      # local name -> module
        self.imported = {}     # local name -> (module, name)
        self.funcs = {}
        self.components = {}
        self.setup_body = []
        self.loop_body = []
        self.loop_stmt = None
        self.module_doc = None
        self.header_comments = []
        self.gtypes = {}
        self.module_names = set()
        self.final = False
        self.uses_serial = False
        self.uses_random = False
        self.pwm_used = set()
        self.uses_tone = False
        self.uses_background = False
        self.lead = {}
        self.full_comments = {}
        self.inline_comments = {}

    # ------------------------------------------------------------ helpers

    def err(self, msg, node=None):
        return TranspileError(msg, node, self.filename)

    @staticmethod
    def _starts_background(n):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr in ("blink", "pulse")):
            return False
        for k in n.keywords:
            if k.arg == "background":
                return not (isinstance(k.value, ast.Constant) and k.value.value is False)
        return len(n.args) >= 3  # passed positionally: assume it might be

    def _deprecated(self, tree):
        """Old names: map them to the new ones while they still work, error once removed."""
        from . import deprecation as dep

        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            for name in dep.by_attr(node.attr):
                if dep.removed_in(name):
                    raise self.err(dep.message(name), node)
                self.warn(dep.message(name), node)
                if dep.DEPRECATED[name][2]:
                    node.attr = dep.DEPRECATED[name][2]

    def warn(self, msg, node=None):
        line = getattr(node, "lineno", None)
        self.warnings.append(f"{self.filename}:{line}: {msg}" if line else f"{self.filename}: {msg}")

    def unsupported(self, node):
        what = UNSUPPORTED.get(type(node).__name__, type(node).__name__)
        return self.err(f"{what} aren't supported on Arduino", node)

    @staticmethod
    def cname(name):
        if name in RESERVED or re.fullmatch(r"_(i|end|t)\d*", name):
            return name + "_"
        return name

    # ------------------------------------------------------------ run

    def run(self):
        try:
            tree = ast.parse(self.source, self.filename)
        except SyntaxError as e:
            raise TranspileError(f"syntax error: {e.msg}", e, self.filename) from None
        self._deprecated(tree)
        self.uses_background = any(self._starts_background(n) for n in ast.walk(tree))
        self._read_comments()
        self._attach(tree.body, 0)
        self._collect(tree.body)
        self._infer()
        code = self._emit()
        self._board_checks()
        return TranspileResult(code, self.warnings, any(c.cls == "Servo" for c in self.components.values()))

    # ------------------------------------------------------------ comments

    def _read_comments(self):
        try:
            for tok in tokenize.generate_tokens(io.StringIO(self.source).readline):
                if tok.type == tokenize.COMMENT:
                    text = tok.string.lstrip("#").strip()
                    if tok.line.strip().startswith("#"):
                        self.full_comments[tok.start[0]] = text
                    else:
                        self.inline_comments[tok.start[0]] = text
        except tokenize.TokenError:
            pass

    def _attach(self, body, start):
        prev = start
        for s in body:
            self.lead[id(s)] = [t for ln, t in sorted(self.full_comments.items()) if prev < ln < s.lineno]
            for name in ("body", "orelse"):
                sub = getattr(s, name, None)
                if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                    begin = s.lineno if name == "body" else s.body[-1].end_lineno
                    self._attach(sub, begin)
            prev = s.end_lineno

    def comments_for(self, stmt, ind):
        return [f"{ind}// {t}" if t else "" for t in self.lead.get(id(stmt), [])]

    # ------------------------------------------------------------ collect

    def _splice_main(self, body):
        out = []
        for s in body:
            if (isinstance(s, ast.If) and isinstance(s.test, ast.Compare)
                    and isinstance(s.test.left, ast.Name) and s.test.left.id == "__name__"):
                if s.orelse:
                    raise self.err("the else branch of `if __name__ == ...` can't run on Arduino", s)
                out.extend(self._splice_main(s.body))
            else:
                out.append(s)
        return out

    def _collect(self, body):
        body = self._splice_main(body)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            self.module_doc = body[0].value.value.strip()
            self.header_comments += self.lead.get(id(body[0]), [])
            body = body[1:]
        for s in body:
            if isinstance(s, (ast.Import, ast.ImportFrom)):
                self._import(s)
                self.header_comments += self.lead.get(id(s), [])
            elif isinstance(s, ast.FunctionDef):
                self._add_func(s)
            elif (isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)
                  and isinstance(s.value, ast.Call) and self._ctor_class(s.value.func)):
                self._add_component(s)
            else:
                self.setup_body.append(s)
        last = self.setup_body[-1] if self.setup_body else None
        if (isinstance(last, ast.While) and _is_true(last.test) and not last.orelse
                and not _direct_break(last.body)):
            self.loop_stmt = self.setup_body.pop()
            self.loop_body = last.body

        names = set()
        for s in self.setup_body + self.loop_body:
            names.update(_stores(s))
        for f in self.funcs.values():
            names |= f.globals_
        clash = names & set(self.components)
        if clash:
            name = sorted(clash)[0]
            raise self.err(f"'{name}' is a component and can't be reassigned", self.components[name].stmt)
        self.module_names = names

    def _import(self, s):
        if isinstance(s, ast.Import):
            for a in s.names:
                if a.name not in MODULES:
                    raise self.err(f"'import {a.name}' isn't available on Arduino "
                                   f"(only twinpin, time, random and math)", s)
                self.modules[a.asname or a.name] = a.name
            return
        if s.module not in MODULES:
            raise self.err(f"'from {s.module} import ...' isn't available on Arduino "
                           f"(only twinpin, time, random and math)", s)
        for a in s.names:
            if a.name == "*":
                if s.module != "twinpin":
                    raise self.err(f"'from {s.module} import *' isn't supported", s)
                for n in list(COMPONENTS) + list(FUNCTIONS):
                    self.imported[n] = ("twinpin", n)
            else:
                self.imported[a.asname or a.name] = (s.module, a.name)

    def _ctor_class(self, func):
        if isinstance(func, ast.Name) and func.id in self.imported:
            mod, name = self.imported[func.id]
            return name if mod == "twinpin" and name in COMPONENTS else None
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            if self.modules.get(func.value.id) == "twinpin" and func.attr in COMPONENTS:
                return func.attr
        return None

    def _add_func(self, node):
        a = node.args
        if node.decorator_list or a.vararg or a.kwarg or a.kwonlyargs or a.posonlyargs:
            raise self.err(f"function '{node.name}' uses decorators or *args/**kwargs, "
                           f"which aren't supported", node)
        for sub in ast.walk(node):
            if sub is not node and isinstance(sub, (ast.FunctionDef, ast.Lambda)):
                raise self.err("functions inside functions aren't supported", sub)
        params = [p.arg for p in a.args]
        defaults = dict(zip(params[len(params) - len(a.defaults):], a.defaults))
        annotated = {}
        for p in a.args:
            if p.annotation is not None:
                annotated[p.arg] = self._annotation(p.annotation)
        globals_ = {n for s in ast.walk(node) if isinstance(s, ast.Global) for n in s.names}
        stored = set(_stores(node)) | set(params)
        returns_value = any(isinstance(s, ast.Return) and s.value is not None for s in ast.walk(node))
        ret_ann = self._annotation(node.returns) if node.returns is not None else None
        if ret_ann == "None":
            ret_ann = VOID
        self.funcs[node.name] = Func(node.name, node, params, defaults, annotated, stored - globals_,
                                     globals_, returns_value, ret_ann, arg_types=[None] * len(params))

    def _annotation(self, node):
        if isinstance(node, ast.Constant) and node.value is None:
            return "None"
        if isinstance(node, ast.Name) and node.id in ANNOTATIONS:
            return ANNOTATIONS[node.id]
        if isinstance(node, ast.Name) and node.id == "None":
            return "None"
        raise self.err("type hints can only be int, float, bool or str", node)

    def _add_component(self, s):
        name = s.targets[0].id
        if name in self.components:
            raise self.err(f"'{name}' is created twice", s)
        cls = self._ctor_class(s.value.func)
        comp = Comp(name, cls, s.value, s)
        self.components[name] = comp

    # ------------------------------------------------------------ types

    def lookup(self, name, scope):
        if scope is not None and name in scope.locals:
            return scope.types.get(name)
        if name in self.components:
            return self.components[name].cls
        return self.gtypes.get(name)

    def is_defined(self, name, scope):
        return ((scope is not None and name in scope.locals) or name in self.components
                or name in self.module_names)

    def unify(self, a, b, node, what="a variable"):
        if a is None:
            return b
        if b is None or a == b:
            return a
        if a in RANK and b in RANK:
            return a if RANK[a] >= RANK[b] else b
        raise self.err(f"{what} can't change type from {self.nice(a)} to {self.nice(b)} on Arduino", node)

    @staticmethod
    def nice(t):
        return {STR: "str", VOID: "nothing"}.get(t, t)

    def set_type(self, name, t, scope, node):
        if t == VOID:
            raise self.err("that function doesn't return a value", node)
        if t in COMPONENTS:
            raise self.err("components can only be created at the top level of the script", node)
        if scope is not None and name in scope.locals:
            scope.types[name] = self.unify(scope.types.get(name), t, node, f"'{name}'")
        else:
            self.gtypes[name] = self.unify(self.gtypes.get(name), t, node, f"'{name}'")

    def _snapshot(self):
        return (tuple(sorted(self.gtypes.items())),
                tuple((f.name, tuple(sorted(f.types.items())), tuple(f.arg_types), f.ret)
                      for f in self.funcs.values()))

    def _infer(self):
        for _ in range(25):
            before = self._snapshot()
            self._infer_pass()
            if self._snapshot() == before:
                break
        for f in self.funcs.values():
            for i, p in enumerate(f.params):
                if self._param_type(f, i) is None:
                    self.warn(f"assuming '{p}' in {f.name}() is an int (add a hint like '{p}: float')", f.node)
                    f.annotated[p] = INT
        self.final = True
        self._infer_pass()
        for f in self.funcs.values():
            if f.returns_value and f.ret is None:
                raise self.err(f"couldn't work out what {f.name}() returns", f.node)

    def _param_type(self, f, i):
        p = f.params[i]
        if p in f.annotated:
            return f.annotated[p]
        t = f.arg_types[i]
        if p in f.defaults:
            d = f.defaults[p]
            if not (isinstance(d, ast.Constant) and d.value is None):
                t = self.unify(t, self.etype(d, None), d, f"parameter '{p}'")
        return t

    def _infer_pass(self):
        self.infer_block(self.setup_body + self.loop_body, None)
        for f in self.funcs.values():
            for i, p in enumerate(f.params):
                t = self._param_type(f, i)
                if t is not None:
                    f.types[p] = self.unify(f.types.get(p), t, f.node, f"parameter '{p}'")
            if f.ret_annotation:
                f.ret = f.ret_annotation
            self.infer_block(f.node.body, f)
            if not f.returns_value:
                f.ret = VOID

    def infer_block(self, stmts, scope):
        for s in stmts:
            self.infer_stmt(s, scope)

    def infer_stmt(self, s, scope):
        if isinstance(s, ast.Assign):
            for tgt in s.targets:
                self.infer_target(tgt, s.value, scope, s)
        elif isinstance(s, ast.AnnAssign):
            if not isinstance(s.target, ast.Name):
                raise self.err("type hints only work on plain variables", s)
            ann = self._annotation(s.annotation)
            self.set_type(s.target.id, ann, scope, s)
            if s.value is not None:
                self.unify(ann, self.etype(s.value, scope), s, f"'{s.target.id}'")
        elif isinstance(s, ast.AugAssign):
            vt = self.etype(s.value, scope)
            if isinstance(s.target, ast.Name):
                cur = self.lookup(s.target.id, scope)
                if cur is not None and vt is not None:
                    self.set_type(s.target.id, self.binop_type(s.op, cur, vt, s), scope, s)
            else:
                self.infer_target(s.target, None, scope, s)
        elif isinstance(s, ast.Expr):
            if not (isinstance(s.value, ast.Constant) and isinstance(s.value.value, str)):
                self.etype(s.value, scope)
        elif isinstance(s, (ast.If, ast.While)):
            if s.orelse and isinstance(s, ast.While):
                raise self.err("while/else isn't supported", s)
            self.etype(s.test, scope)
            self.infer_block(s.body, scope)
            self.infer_block(s.orelse, scope)
        elif isinstance(s, ast.For):
            if s.orelse:
                raise self.err("for/else isn't supported", s)
            if not isinstance(s.target, ast.Name):
                raise self.err("for loops need a single loop variable", s)
            self.set_type(s.target.id, self.iter_type(s.iter, scope), scope, s)
            self.infer_block(s.body, scope)
        elif isinstance(s, ast.Return):
            if scope is None:
                raise self.err("return outside a function", s)
            if s.value is not None:
                t = self.etype(s.value, scope)
                if scope.ret_annotation:
                    self.unify(scope.ret_annotation, t, s, f"{scope.name}()'s return value")
                else:
                    scope.ret = self.unify(scope.ret, t, s, f"{scope.name}()'s return value")
        elif isinstance(s, (ast.Pass, ast.Break, ast.Continue, ast.Global)):
            pass
        elif isinstance(s, ast.FunctionDef):
            raise self.err("define functions at the top level of the script", s)
        elif isinstance(s, (ast.Import, ast.ImportFrom)):
            raise self.err("put imports at the top of the script", s)
        else:
            raise self.unsupported(s)

    def infer_target(self, tgt, value, scope, s):
        if isinstance(tgt, ast.Tuple):
            if not isinstance(value, ast.Tuple) or len(value.elts) != len(tgt.elts):
                raise self.err("unpacking needs the same number of values on both sides", s)
            for t, v in zip(tgt.elts, value.elts):
                self.infer_target(t, v, scope, s)
        elif isinstance(tgt, ast.Name):
            if value is not None and isinstance(value, ast.Call) and self._ctor_class(value.func):
                raise self.err("components can only be created at the top level of the script", s)
            t = self.etype(value, scope)
            if t is not None:
                self.set_type(tgt.id, t, scope, s)
        elif isinstance(tgt, ast.Attribute):
            comp, cls = self.component_of(tgt.value, scope)
            props = COMPONENTS[cls]["props"] if comp else {}
            if tgt.attr not in props:
                raise self.err(f"can't set '{ast.unparse(tgt)}'", s)
            if not props[tgt.attr][1]:
                raise self.err(f"'{tgt.attr}' is read-only", s)
            if value is not None:
                self.etype(value, scope)
        elif isinstance(tgt, ast.Subscript):
            self.etype(tgt, scope)
            if value is not None:
                self.etype(value, scope)
        else:
            raise self.unsupported(tgt)

    def iter_type(self, it, scope):
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range":
            if not 1 <= len(it.args) <= 3 or it.keywords:
                raise self.err("range() takes 1 to 3 arguments", it)
            for a in it.args:
                t = self.etype(a, scope)
                if t is not None and t not in (INT, BOOL):
                    raise self.err("range() needs whole numbers", a)
            return INT
        t = self.etype(it, scope)
        if t is None:
            return None
        if t.endswith("[]") and isinstance(it, ast.Name):
            return t[:-2]
        raise self.err("for loops work over range(...) or a list variable", it)

    def binop_type(self, op, l, r, node):
        if l is None or r is None:
            return None
        if l == VOID or r == VOID:
            raise self.err("that function doesn't return a value", node)
        if l == STR or r == STR:
            if isinstance(op, ast.Add) and l == r:
                return STR
            if isinstance(op, ast.Add):
                raise self.err("can't add text and a number; use str(x)", node)
            raise self.err("that operation doesn't work on text", node)
        if l not in RANK or r not in RANK:
            raise self.err("that operation only works on numbers", node)
        if isinstance(op, ast.Div):
            return FLOAT
        if isinstance(op, (ast.BitAnd, ast.BitOr, ast.BitXor, ast.LShift, ast.RShift)):
            if FLOAT in (l, r):
                raise self.err("bit operations need whole numbers", node)
            return INT
        return FLOAT if FLOAT in (l, r) else INT

    def component_of(self, node, scope):
        if isinstance(node, ast.Name) and node.id in self.components and not (
                scope is not None and node.id in scope.locals):
            return self.components[node.id], self.components[node.id].cls
        return None, None

    def callee(self, call, scope):
        func = call.func
        if isinstance(func, ast.Name):
            n = func.id
            if scope is not None and n in scope.locals:
                raise self.err(f"'{n}' isn't a function", call)
            if n in self.funcs:
                return ("user", self.funcs[n])
            if n in self.imported:
                return self._ext(*self.imported[n], call)
            if n in BUILTINS:
                return ("builtin", n)
            raise self.err(f"unknown function '{n}' (is it imported?)", call)
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            comp, cls = self.component_of(func.value, scope)
            if comp:
                spec = COMPONENTS[cls]
                if func.attr in spec["methods"]:
                    return ("method", comp, func.attr)
                if func.attr in spec["props"]:
                    raise self.err(f"'{func.attr}' isn't a method; use {comp.name}.{func.attr} without ()", call)
                raise self.err(f"{cls} has no method '{func.attr}'", call)
            if func.value.id in self.modules:
                return self._ext(self.modules[func.value.id], func.attr, call)
            t = self.lookup(func.value.id, scope)
            if t and t.endswith("[]"):
                raise self.err(f"lists have a fixed size on Arduino; .{func.attr}() isn't supported", call)
            if t == STR:
                raise self.err(f"text methods like .{func.attr}() aren't supported on Arduino", call)
        raise self.err(f"can't call '{ast.unparse(func)}' on Arduino", call)

    def _ext(self, mod, name, node):
        if mod == "twinpin":
            if name in COMPONENTS:
                return ("ctor", name)
            if name in FUNCTIONS:
                return ("fn", name)
        elif mod == "time":
            if name == "sleep":
                return ("fn", "sleep")
            if name in ("time", "monotonic"):
                return ("fn", "time")
        elif mod == "random":
            if name in ("randint", "random", "uniform"):
                return ("fn", name)
        elif mod == "math" and (name in MATH_FLOAT or name in MATH_INT):
            return ("math", name)
        raise self.err(f"{mod}.{name} isn't available on Arduino", node)

    def bind(self, params, call, what, ctor=False):
        """Match call args to params [(name, default)]; returns list of nodes or None (= use default)."""
        if any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords):
            raise self.err("* and ** arguments aren't supported", call)
        if len(call.args) > len(params):
            raise self.err(f"{what} takes at most {len(params)} arguments", call)
        kw = {k.arg: k.value for k in call.keywords}
        bound = []
        for i, param in enumerate(params):
            pname, default = param[0], param[1]
            if i < len(call.args):
                if pname in kw:
                    raise self.err(f"{what} got '{pname}' twice", call)
                bound.append(call.args[i])
            elif pname in kw:
                bound.append(kw.pop(pname))
            elif default is None:
                raise self.err(f"{what} needs '{pname}'", call)
            else:
                bound.append(None)
        for k in kw:
            if not (ctor and k in PI_ONLY_KWARGS):
                raise self.err(f"{what} has no argument '{k}'", call)
        while bound and bound[-1] is None:
            bound.pop()
        return bound

    def user_params(self, f):
        return [(p, f.defaults.get(p)) for p in f.params]

    # expression types --------------------------------------------------

    def etype(self, node, scope):
        m = getattr(self, "t_" + type(node).__name__, None)
        if m is None:
            raise self.unsupported(node)
        return m(node, scope)

    def t_Constant(self, n, scope):
        v = n.value
        if isinstance(v, bool):
            return BOOL
        if isinstance(v, int):
            return INT
        if isinstance(v, float):
            return FLOAT
        if isinstance(v, str):
            return STR
        if v is None:
            raise self.err("None isn't supported here", n)
        raise self.err(f"{type(v).__name__} values aren't supported", n)

    def t_Name(self, n, scope):
        if not self.is_defined(n.id, scope):
            if n.id in self.funcs:
                raise self.err(f"'{n.id}' is a function; call it with {n.id}()", n)
            raise self.err(f"'{n.id}' is not defined", n)
        t = self.lookup(n.id, scope)
        if t is None and self.final:
            raise self.err(f"couldn't work out the type of '{n.id}' (is it used before it gets a value?)", n)
        return t

    def t_List(self, n, scope):
        if not n.elts:
            raise self.err("empty lists aren't supported; give the list its starting values", n)
        t = None
        for e in n.elts:
            et = self.etype(e, scope)
            if et is not None and (et.endswith("[]") or et in COMPONENTS):
                raise self.err("lists can only hold numbers, bools or text", e)
            t = self.unify(t, et, e, "list items")
        return None if t is None else t + "[]"

    def t_BinOp(self, n, scope):
        return self.binop_type(n.op, self.etype(n.left, scope), self.etype(n.right, scope), n)

    def t_UnaryOp(self, n, scope):
        t = self.etype(n.operand, scope)
        if isinstance(n.op, ast.Not):
            return BOOL
        if t is None:
            return None
        if t not in RANK:
            raise self.err("that operation only works on numbers", n)
        if isinstance(n.op, ast.Invert):
            return INT
        return INT if t == BOOL else t

    def t_BoolOp(self, n, scope):
        for v in n.values:
            self.etype(v, scope)
        return BOOL

    def t_Compare(self, n, scope):
        for op in n.ops:
            if type(op) not in CMPOPS:
                raise self.err("'in', 'not in', 'is' comparisons aren't supported", n)
        types = [self.etype(x, scope) for x in [n.left] + n.comparators]
        known = [t for t in types if t is not None]
        if any(t.endswith("[]") or t in COMPONENTS for t in known):
            raise self.err("can only compare numbers, bools and text", n)
        if STR in known and any(t != STR for t in known):
            raise self.err("can't compare text with a number", n)
        return BOOL

    def t_IfExp(self, n, scope):
        self.etype(n.test, scope)
        return self.unify(self.etype(n.body, scope), self.etype(n.orelse, scope), n, "the two sides of if/else")

    def t_Attribute(self, n, scope):
        comp, cls = self.component_of(n.value, scope)
        if comp:
            props = COMPONENTS[cls]["props"]
            if n.attr in props:
                return props[n.attr][0]
            if n.attr in COMPONENTS[cls]["methods"]:
                raise self.err(f"'{n.attr}' is a method; call it: {comp.name}.{n.attr}()", n)
            raise self.err(f"{cls} has no attribute '{n.attr}'", n)
        if isinstance(n.value, ast.Name) and self.modules.get(n.value.id) == "math" and n.attr in ("pi", "e"):
            return FLOAT
        raise self.err(f"'{ast.unparse(n)}' isn't supported on Arduino", n)

    def t_Subscript(self, n, scope):
        if isinstance(n.slice, ast.Slice):
            raise self.unsupported(n.slice)
        bt = self.etype(n.value, scope)
        it = self.etype(n.slice, scope)
        if it is not None and it not in (INT, BOOL):
            raise self.err("list positions must be whole numbers", n.slice)
        if bt is None:
            return None
        if bt == STR:
            return STR
        if bt.endswith("[]"):
            if not isinstance(n.value, ast.Name):
                raise self.err("only list variables can be indexed", n)
            return bt[:-2]
        raise self.err("only lists and text can be indexed", n)

    def t_JoinedStr(self, n, scope):
        for v in n.values:
            if isinstance(v, ast.FormattedValue):
                t = self.etype(v.value, scope)
                if t is not None and (t.endswith("[]") or t in COMPONENTS or t == VOID):
                    raise self.err("f-strings can only show numbers, bools and text", v)
        return STR

    def t_Call(self, n, scope):
        kind = self.callee(n, scope)
        k = kind[0]
        if k == "ctor":
            raise self.err("components can only be created at the top level, like led = Led(17)", n)
        if k == "method":
            comp, m = kind[1], kind[2]
            params, ret = COMPONENTS[comp.cls]["methods"][m]
            for p, v in zip(params, self.bind(params, n, f"{comp.name}.{m}()")):
                if v is None:
                    continue
                if param_type(p) == STR:
                    t = self.etype(v, scope)
                    if t is not None and t != STR:
                        raise self.err(f"{comp.name}.{m}() needs text for '{p[0]}'; "
                                       f"use str(x) or an f-string", v)
                else:
                    self._num_arg(v, scope)
            return ret
        if k == "fn":
            name = kind[1]
            if name == "random":
                self.bind([], n, "random()")
                self.uses_random = True
                return FLOAT
            if name == "uniform":
                for v in self.bind([("a", None), ("b", None)], n, "uniform()"):
                    self._num_arg(v, scope)
                self.uses_random = True
                return FLOAT
            if name == "time":
                self.bind([], n, "time()")
                return FLOAT
            params, ret = FUNCTIONS[name]
            args = self.bind(params, n, f"{name}()")
            for v in args:
                self._num_arg(v, scope)
            if name == "randint":
                self.uses_random = True
            if name == "clamp":  # keeps the arguments' type, like Python's max(low, min(high, v))
                t = None
                for v in args:
                    t = self.unify(t, self.etype(v, scope), v, "clamp() arguments")
                return None if t is None else (INT if t == BOOL else t)
            return ret
        if k == "math":
            if n.keywords:
                raise self.err("math functions don't take keyword arguments", n)
            for a in n.args:
                self._num_arg(a, scope)
            return INT if kind[1] in MATH_INT else FLOAT
        if k == "user":
            f = kind[1]
            bound = self.bind(self.user_params(f), n, f"{f.name}()")
            for i, v in enumerate(bound):
                if v is not None:
                    t = self.etype(v, scope)
                    if t is not None and (t.endswith("[]") or t in COMPONENTS):
                        raise self.err("lists and components can't be passed to functions; "
                                       "use them directly as globals", v)
                    if f.params[i] in f.annotated:
                        self.unify(f.annotated[f.params[i]], t, v, f"argument '{f.params[i]}'")
                    else:
                        f.arg_types[i] = self.unify(f.arg_types[i], t, v, f"argument '{f.params[i]}'")
            return f.ret if f.returns_value else VOID
        return self.builtin_type(kind[1], n, scope)

    def _num_arg(self, v, scope):
        t = self.etype(v, scope)
        if isinstance(v, ast.Constant) and v.value is None:
            return
        if t is not None and t not in RANK:
            raise self.err("expected a number here", v)

    def builtin_type(self, name, n, scope):
        args = n.args
        if name == "print":
            for k in n.keywords:
                if k.arg not in ("sep", "end") or not (isinstance(k.value, ast.Constant)
                                                       and isinstance(k.value.value, str)):
                    raise self.err("print() only supports sep='...' and end='...'", n)
            for a in args:
                t = self.etype(a, scope)
                if t is not None and (t.endswith("[]") or t in COMPONENTS or t == VOID):
                    raise self.err("print() can show numbers, bools and text", a)
            self.uses_serial = True
            return VOID
        if name == "range":
            raise self.err("range() only works in for loops", n)
        if n.keywords and name != "round":
            raise self.err(f"{name}() doesn't take keyword arguments here", n)
        if name in ("int", "float", "str", "bool", "abs", "len") and len(args) != 1:
            raise self.err(f"{name}() takes one argument", n)
        types = [self.etype(a, scope) for a in args]
        if name == "int":
            return INT
        if name == "float":
            return FLOAT
        if name == "str":
            return STR
        if name == "bool":
            return BOOL
        if name == "len":
            t = types[0]
            if t is not None and not (t == STR or (t.endswith("[]") and isinstance(args[0], ast.Name))):
                raise self.err("len() works on lists and text", n)
            return INT
        if name == "round":
            if not 1 <= len(args) <= 2:
                raise self.err("round() takes 1 or 2 arguments", n)
            return INT if len(args) == 1 else FLOAT
        if name in ("abs", "min", "max"):
            if name != "abs" and len(args) < 2:
                raise self.err(f"{name}() needs at least two numbers on Arduino", n)
            t = None
            for a, at in zip(args, types):
                if at is not None and at not in RANK:
                    raise self.err(f"{name}() works on numbers", a)
                t = self.unify(t, at, a, f"{name}() arguments")
            return None if t is None else (INT if t == BOOL else t)
        raise self.err(f"{name}() isn't supported", n)

    # ------------------------------------------------------------ emit

    def _emit(self):
        self._plan_globals()
        out = [f"// Generated by twinpin from {self.filename}. Edit the Python file, not this one."]
        if self.module_doc:
            out += ["//"] + [f"// {ln}".rstrip() for ln in self.module_doc.splitlines()]
        out += [f"// {t}" if t else "//" for t in self.header_comments]
        out.append("")
        libs = {COMPONENTS[c.cls].get("lib") for c in self.components.values()}
        out += [f"#define {LIB_DEFINES[lib]}" for lib in sorted(libs - {None})]
        out += ['#include "twinpin.h"', ""]

        decls = self._global_decls()
        if decls:
            out += decls + [""]

        funcs = list(self.funcs.values())
        if funcs:
            out += [self._signature(f, prototype=True) + ";" for f in funcs] + [""]

        setup_ctx = Ctx(None, loop_locals=self.loop_locals)
        setup_lines = [ln for s in self.setup_body if id(s) not in self.hoisted
                       for ln in self.stmt(s, setup_ctx, "  ")]
        loop_ctx = Ctx(None, in_loop_fn=True, loop_locals=self.loop_locals)
        loop_lines = [ln for s in self.loop_body for ln in self.stmt(s, loop_ctx, "  ")]

        out.append("void setup() {")
        if self.uses_serial:
            out.append("  Serial.begin(115200);")
        if self.uses_random:
            out.append("  randomSeed(analogRead(A0) ^ micros());")
        out += [f"  {self.cname(c.name)}.begin();" for c in self.components.values()]
        out += setup_lines
        out += ["}", ""]
        if self.loop_stmt is not None:
            out += self.comments_for(self.loop_stmt, "")
        out.append("void loop() {")
        if self.uses_background:
            out.append("  twinpin::run_background();  // keep background effects going")
        out += loop_lines
        out.append("}")

        for f in funcs:
            out.append("")
            out += self._function(f)
        return "\n".join(out) + "\n"

    # globals -------------------------------------------------------------

    def _plan_globals(self):
        self.hoisted = {}
        seen = set()
        for s in self.setup_body:
            target = value = None
            if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name):
                target, value = s.targets[0].id, s.value
            elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.value is not None:
                target, value = s.target.id, s.value
            if target and target not in seen and target not in self.hoisted and _is_const(value):
                self.hoisted[id(s)] = (target, value, s)
            seen.update(n.id for n in _names(s))
        self.hoisted_names = {t: (v, s) for t, v, s in self.hoisted.values()}

        # count stores of each module name everywhere
        counts = {}
        for s in self.setup_body + self.loop_body:
            for n in _stores(s):
                counts[n] = counts.get(n, 0) + 1
        for f in self.funcs.values():
            for n in _stores(f.node):
                if n not in f.locals:
                    counts[n] = counts.get(n, 0) + 1
        self.store_counts = counts
        self.consts = {name for name in self.hoisted_names
                       if re.fullmatch(r"[A-Z][A-Z0-9_]*", name) and counts.get(name, 0) == 1}

        for name in self.module_names:
            t = self.gtypes.get(name)
            if t and t.endswith("[]"):
                if name not in self.hoisted_names:
                    raise self.err(f"list '{name}' must be created once at the top level with fixed values")
                if counts.get(name, 0) != 1:
                    raise self.err(f"list '{name}' can't be reassigned on Arduino",
                                   self.hoisted_names[name][1])

        refs = []
        for s in self.setup_body + self.loop_body:
            refs.append(s)
        extra = {}
        for f in self.funcs.values():
            for n in _names(f.node):
                if n.id not in f.locals:
                    extra[n.id] = extra.get(n.id, 0) + 1
        self.loop_locals = {name for name in self.module_names
                            if name not in self.hoisted_names and extra.get(name, 0) == 0
                            and self._only_loop_var(self.setup_body + self.loop_body, name)}

        for c in self.components.values():
            self._resolve_pin(c)

    @staticmethod
    def _only_loop_var(body, name):
        total = sum(1 for s in body for n in _names(s) if n.id == name)
        if total == 0:
            return False
        inside = 0
        stack = list(body)
        while stack:
            node = stack.pop()
            if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and node.target.id == name:
                inside += sum(1 for n in _names(node) if n.id == name)
                continue
            stack.extend(ast.iter_child_nodes(node))
        return inside == total

    def _global_decls(self):
        items = []  # (line, lines)
        for c in self.components.values():
            items.append((c.stmt.lineno, self.comments_for(c.stmt, "") + [self._component_decl(c)]))
        for name, (value, s) in self.hoisted_names.items():
            t = self.gtypes[name]
            const = "const " if name in self.consts else ""
            if t.endswith("[]"):
                elems = ", ".join(self.e(v, None) for v in value.elts)
                line = f"{const}{CTYPE[t[:-2]]} {self.cname(name)}[] = {{{elems}}};"
            else:
                line = f"{const}{CTYPE[t]} {self.cname(name)} = {self.e(value, None)};"
            if s.lineno in self.inline_comments:
                line += f"  // {self.inline_comments.pop(s.lineno)}"
            items.append((s.lineno, self.comments_for(s, "") + [line]))
        items.sort(key=lambda x: x[0])
        lines = [ln for _, block in items for ln in block]
        rest = sorted(n for n in self.module_names
                      if n not in self.hoisted_names and n not in self.loop_locals)
        for name in rest:
            t = self.gtypes.get(name)
            if t is None:
                raise self.err(f"couldn't work out the type of '{name}'")
            lines.append(f"{CTYPE[t]} {self.cname(name)};")
        return lines

    def _const_value(self, node):
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            return -node.operand.value
        if isinstance(node, ast.Name) and node.id in self.hoisted_names and \
                self.store_counts.get(node.id, 0) == 1:
            return self._const_value(self.hoisted_names[node.id][0])
        raise self.err("pins must be fixed numbers (or a constant set once at the top)", node)

    def _parse_nano_pin(self, value, node):
        s = str(value).strip().upper()
        if re.fullmatch(r"A[0-7]", s):
            return s, 14 + int(s[1])
        m = re.fullmatch(r"D?(\d+)", s)
        if m:
            return m.group(1), int(m.group(1))
        raise self.err(f"'{value}' isn't a Nano pin (use 2-13, 'D2'-'D13' or 'A0'-'A7')", node)

    def _resolve_pin(self, c):
        """Work out the Nano pin for every pin param of component c."""
        spec = COMPONENTS[c.cls]
        names = [p[0] for p in spec["ctor"]]
        bound = self.bind(spec["ctor"], c.call, f"{c.cls}()", ctor=True)
        bound += [None] * (len(names) - len(bound))
        node = c.call
        nano_kw = next((k.value for k in c.call.keywords if k.arg == "nano"), None)
        overrides = [None] * len(spec["pins"])
        if nano_kw is not None:
            if isinstance(nano_kw, (ast.Tuple, ast.List)):
                values = [self._const_value(e) for e in nano_kw.elts]
            else:
                values = [self._const_value(nano_kw)]
            if len(values) > len(spec["pins"]):
                raise self.err(f"{c.name}: nano= has {len(values)} pins but {c.cls} only has "
                               f"{len(spec['pins'])} ({', '.join(spec['pins'])})", nano_kw)
            if len(spec["pins"]) > 1 and len(values) == 1 and not isinstance(nano_kw, (ast.Tuple, ast.List)):
                raise self.err(f"{c.name}: give nano= one pin per {', '.join(spec['pins'])}, "
                               f"like nano=(9, 10)", nano_kw)
            overrides[:len(values)] = values
        c.pins = {}
        for i, pname in enumerate(spec["pins"]):
            arg = bound[names.index(pname)]
            override = overrides[i]
            if arg is None or (isinstance(arg, ast.Constant) and arg.value is None):
                if override is None:
                    continue  # optional pin left out
                pi_pin = None
            else:
                pi_pin = self._const_value(arg)
            c.pins[pname] = self._resolve_one(c, pname, pi_pin, override, spec, arg or node)
        if c.pins:
            c.pin_code, c.pin_num = next(iter(c.pins.values()))
        if "max_power" in names and bound[names.index("max_power")] is not None:
            self.pwm_used.add(c.name)  # a power cap below 1 needs PWM

    def _resolve_one(self, c, pname, pi_pin, override, spec, node):
        label = c.name if len(spec["pins"]) == 1 else f"{c.name} ({pname})"
        analog = spec.get("analog", False)
        is_int = isinstance(pi_pin, int) and not isinstance(pi_pin, bool)
        if override is not None:
            code, num = self._parse_nano_pin(override, node)
        elif is_int and pi_pin in self.pinmap:
            code, num = self._parse_nano_pin(self.pinmap[pi_pin], node)
        elif isinstance(pi_pin, str):
            code, num = self._parse_nano_pin(pi_pin, node)
        elif is_int:
            num = 14 + pi_pin if analog and pi_pin < 8 else pi_pin
            code = f"A{num - 14}" if self.board == "nano" and 14 <= num <= 21 else str(num)
            if self.board == "nano" and not analog:
                if 14 <= num <= 19:
                    self.warn(f"{label}: GPIO{pi_pin} becomes Nano pin {code}; pass nano=... "
                              f"or --pin {pi_pin}=D? to choose another", node)
                elif num > 21:
                    raise self.err(f"{label}: GPIO{pi_pin} has no Nano equivalent; add nano=... "
                                   f"or build with --pin {pi_pin}=<nano pin>", node)
        else:
            raise self.err(f"{label}: pin must be a number", node)

        if self.board == "nano":
            if analog and not 14 <= num <= 21:
                raise self.err(f"{label}: {c.cls} needs an analog pin A0-A7", node)
            if not analog and num in (20, 21):
                raise self.err(f"{label}: A6 and A7 on the Nano are analog-only", node)
            if num in (0, 1):
                self.warn(f"{label}: Nano pins 0 and 1 are the USB serial line; uploads and print() "
                          f"may interfere", node)
            if num > 21:
                raise self.err(f"{label}: the Nano has no pin {num}", node)
        return code, num

    def _component_decl(self, c):
        spec = COMPONENTS[c.cls]
        bound = self.bind(spec["ctor"], c.call, f"{c.cls}()", ctor=True)
        bound += [None] * (len(spec["ctor"]) - len(bound))
        args, given = [], []
        for param, v in zip(spec["ctor"], bound):
            pname, default = param[0], param[1]
            if pname in spec["pins"]:
                args.append(c.pins[pname][0] if pname in c.pins else "-1")
                given.append(pname in c.pins)
            elif param_type(param) in COMPONENTS:  # a component passed in, e.g. LedGroup(red, green)
                want = param_type(param)
                if v is None:
                    args.append(default)
                    given.append(False)
                    continue
                if not (isinstance(v, ast.Name) and v.id in self.components
                        and self.components[v.id].cls == want):
                    raise self.err(f"{c.cls}() takes {want}s, like {c.cls}(red, green)", v)
                args.append("&" + self.cname(v.id))
                given.append(True)
            else:
                args.append(default if v is None else self.e(v, None))
                given.append(v is not None)
        while args and not given[-1]:
            args.pop()
            given.pop()
        line = f"twinpin::{c.cls} {self.cname(c.name)}({', '.join(args)});"
        if c.stmt.lineno in self.inline_comments:
            line += f"  // {self.inline_comments.pop(c.stmt.lineno)}"
        return line

    def _pwm_pins(self, c):
        """Pins of c that need PWM for what the script does with it."""
        if c.cls == "Motor":
            return ["enable"] if "enable" in c.pins else ["forward", "backward"]
        if c.cls == "RGBLed":
            return ["red", "green", "blue"]
        return ["pin"]

    def _board_checks(self):
        if self.board != "nano":
            return
        used = {}
        for c in self.components.values():
            for pname, (code, num) in c.pins.items():
                if num in used:
                    self.warn(f"{c.name} and {used[num]} share Nano pin {code}")
                used[num] = c.name
        comps = self.components.values()
        servo = any(c.cls == "Servo" for c in comps)
        if any(c.cls == "LCD" for c in comps):
            for num in (18, 19):
                if num in used:
                    self.warn(f"{used[num]} uses A{num - 14}, which the LCD needs for I2C (A4 = SDA, A5 = SCL)")
        for name in list(self.pwm_used):  # a group's dimming needs PWM on each of its Leds
            c = self.components[name]
            if c.cls == "LedGroup":
                self.pwm_used.discard(name)
                self.pwm_used.update(a.id for a in c.call.args if isinstance(a, ast.Name))
        for name in sorted(self.pwm_used):
            c = self.components[name]
            for pname in self._pwm_pins(c):
                if pname not in c.pins:
                    continue
                code, num = c.pins[pname]
                what = f"{name}" if len(c.pins) == 1 else f"{name} ({pname})"
                if num not in NANO_PWM:
                    self.warn(f"{what}: pin {code} isn't a PWM pin on the Nano (3, 5, 6, 9, 10, 11), "
                              f"so it can only be fully on or off")
                elif servo and num in (9, 10):
                    self.warn(f"{what}: PWM on pin {num} stops working while a Servo is used")
                elif self.uses_tone and num in (3, 11):
                    self.warn(f"{what}: PWM on pin {num} is disturbed by Buzzer.tone()")

    # functions -------------------------------------------------------------

    def _signature(self, f, prototype):
        params = []
        for p in f.params:
            s = f"{CTYPE[f.types[p]]} {self.cname(p)}"
            if prototype and p in f.defaults:
                d = f.defaults[p]
                s += " = " + ("-1" if isinstance(d, ast.Constant) and d.value is None else self.e(d, None))
            params.append(s)
        return f"{CTYPE[f.ret or VOID]} {self.cname(f.name)}({', '.join(params)})"

    def _function(self, f):
        body = list(f.node.body)
        out = self.comments_for(f.node, "")
        doc = None
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                and isinstance(body[0].value.value, str):
            doc = body.pop(0).value.value.strip()
        out.append(self._signature(f, prototype=False) + " {")
        if doc:
            out += [f"  // {ln}".rstrip() for ln in doc.splitlines()]
        locals_ = [n for n in sorted(f.locals) if n not in f.params]
        loop_locals = {n for n in locals_ if self._only_loop_var(body, n)}
        inline, hoist = set(), []
        for n in locals_:
            if n in loop_locals:
                continue
            t = f.types.get(n)
            if t is None:
                raise self.err(f"couldn't work out the type of '{n}' in {f.name}()", f.node)
            if t.endswith("[]"):
                inline.add(n)
                continue
            first = next((s for s in body if any(x.id == n for x in _names(s))), None)
            if self._simple_assign_to(first, n):
                inline.add(n)
            else:
                hoist.append(n)
        for n in hoist:
            out.append(f"  {CTYPE[f.types[n]]} {self.cname(n)} = {ZERO[f.types[n]]};")
        ctx = Ctx(f, loop_locals=loop_locals, inline=inline)
        for s in body:
            out += self.stmt(s, ctx, "  ")
        if f.ret not in (None, VOID) and not (body and isinstance(body[-1], ast.Return)):
            out.append(f"  return {ZERO[f.ret]};")
        out.append("}")
        return out

    @staticmethod
    def _simple_assign_to(s, name):
        if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name):
            return s.targets[0].id == name and all(x.id != name for x in _names(s.value))
        if isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.value is not None:
            return s.target.id == name and all(x.id != name for x in _names(s.value))
        return False

    # statements -------------------------------------------------------------

    def stmt(self, s, ctx, ind):
        lines = self.comments_for(s, ind) if id(s) in self.lead else []
        body = self._stmt(s, ctx, ind)
        if body and s.lineno in self.inline_comments:
            note = f"  // {self.inline_comments.pop(s.lineno)}"
            compound = isinstance(s, (ast.If, ast.While, ast.For))
            body[0 if compound else -1] += note
        return lines + body

    def block(self, stmts, ctx, ind):
        out = []
        for s in stmts:
            out += self.stmt(s, ctx, ind)
        return out

    def _stmt(self, s, ctx, ind):
        scope = ctx.scope
        if isinstance(s, ast.Expr):
            v = s.value
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                return [f"{ind}// {ln}".rstrip() for ln in v.value.strip().splitlines()]
            if isinstance(v, ast.Call):
                kind = self.callee(v, scope)
                if kind == ("builtin", "print"):
                    return [ind + ln for ln in self.emit_print(v, scope)]
                return [f"{ind}{self.e(v, scope)};"]
            raise self.err("this line doesn't do anything", s)
        if isinstance(s, (ast.Assign, ast.AnnAssign)):
            return self.emit_assign(s, ctx, ind)
        if isinstance(s, ast.AugAssign):
            return self.emit_augassign(s, ctx, ind)
        if isinstance(s, ast.If):
            return self.emit_if(s, ctx, ind)
        if isinstance(s, ast.While):
            test = "true" if _is_true(s.test) else self.cond(s.test, scope)
            ctx.depth += 1
            body = self.block(s.body, ctx, ind + "  ")
            ctx.depth -= 1
            if self.uses_background:
                body = [f"{ind}  twinpin::run_background();"] + body
            return [f"{ind}while ({test}) {{"] + body + [f"{ind}}}"]
        if isinstance(s, ast.For):
            return self.emit_for(s, ctx, ind)
        if isinstance(s, ast.Return):
            if s.value is None:
                ret = scope.ret if scope else VOID
                return [f"{ind}return;" if ret in (None, VOID) else f"{ind}return {ZERO[ret]};"]
            return [f"{ind}return {self.e(s.value, scope)};"]
        if isinstance(s, ast.Break):
            return [f"{ind}break;"]
        if isinstance(s, ast.Continue):
            if ctx.in_loop_fn and ctx.depth == 0:
                return [f"{ind}return;  // continue: start the next loop()"]
            return [f"{ind}continue;"]
        if isinstance(s, (ast.Pass, ast.Global)):
            return []
        raise self.unsupported(s)

    def emit_assign(self, s, ctx, ind):
        scope = ctx.scope
        targets = s.targets if isinstance(s, ast.Assign) else [s.target]
        if s.value is None:
            return []
        out = []
        for tgt in targets:
            if isinstance(tgt, ast.Tuple):
                out += self.emit_unpack(tgt, s.value, ctx, ind)
            elif isinstance(tgt, ast.Name):
                name = tgt.id
                t = self.lookup(name, scope)
                cn = self.cname(name)
                if t.endswith("[]"):
                    if scope is None or not isinstance(s.value, ast.List):
                        raise self.err(f"list '{name}' must be created once with fixed values", s)
                    elems = ", ".join(self.e(v, scope) for v in s.value.elts)
                    out.append(f"{ind}{CTYPE[t[:-2]]} {cn}[] = {{{elems}}};")
                elif name in ctx.inline and name not in ctx.declared and scope is not None:
                    ctx.declared.add(name)
                    out.append(f"{ind}{CTYPE[t]} {cn} = {self.e(s.value, scope)};")
                else:
                    out.append(f"{ind}{cn} = {self.e(s.value, scope)};")
            elif isinstance(tgt, ast.Attribute):
                self.note_prop_set(tgt)
                out.append(f"{ind}{self.e(tgt.value, scope, POSTFIX)}.set_{tgt.attr}({self.e(s.value, scope)});")
            elif isinstance(tgt, ast.Subscript):
                out.append(f"{ind}{self.e(tgt, scope)} = {self.e(s.value, scope)};")
            else:
                raise self.unsupported(tgt)
        return out

    def note_prop_set(self, tgt):
        if tgt.attr in PWM_PROPS and isinstance(tgt.value, ast.Name):
            self.pwm_used.add(tgt.value.id)

    def emit_unpack(self, tgt, value, ctx, ind):
        scope = ctx.scope
        target_names = {n.id for t in tgt.elts for n in _names(t)}
        value_names = {n.id for v in value.elts for n in _names(v)}
        pairs = list(zip(tgt.elts, value.elts))
        if not target_names & value_names:
            out = []
            for t, v in pairs:
                out += self.emit_assign(ast.copy_location(ast.Assign(targets=[t], value=v), value), ctx, ind)
            return out
        out = [f"{ind}{{"]
        for i, (t, v) in enumerate(pairs):
            out.append(f"{ind}  {CTYPE[self.etype(v, scope)]} _t{i} = {self.e(v, scope)};")
        for i, (t, v) in enumerate(pairs):
            tmp = ast.copy_location(ast.Name(id=f"_t{i}", ctx=ast.Load()), v)
            out += self.emit_assign_raw(t, tmp, f"_t{i}", ctx, ind + "  ")
        out.append(f"{ind}}}")
        return out

    def emit_assign_raw(self, t, node, code, ctx, ind):
        scope = ctx.scope
        if isinstance(t, ast.Name):
            return [f"{ind}{self.cname(t.id)} = {code};"]
        if isinstance(t, ast.Attribute):
            self.note_prop_set(t)
            return [f"{ind}{self.e(t.value, scope, POSTFIX)}.set_{t.attr}({code});"]
        if isinstance(t, ast.Subscript):
            return [f"{ind}{self.e(t, scope)} = {code};"]
        raise self.unsupported(t)

    def emit_augassign(self, s, ctx, ind):
        scope = ctx.scope
        tgt = s.target
        if isinstance(tgt, ast.Attribute):
            self.note_prop_set(tgt)
            load = ast.copy_location(ast.Attribute(value=tgt.value, attr=tgt.attr, ctx=ast.Load()), tgt)
            expr = ast.copy_location(ast.BinOp(left=load, op=s.op, right=s.value), s)
            return [f"{ind}{self.e(tgt.value, scope, POSTFIX)}.set_{tgt.attr}({self.e(expr, scope)});"]
        if isinstance(tgt, ast.Name):
            load = ast.copy_location(ast.Name(id=tgt.id, ctx=ast.Load()), tgt)
            lhs = self.cname(tgt.id)
        elif isinstance(tgt, ast.Subscript):
            load = ast.copy_location(ast.Subscript(value=tgt.value, slice=tgt.slice, ctx=ast.Load()), tgt)
            lhs = self.e(load, scope)
        else:
            raise self.unsupported(tgt)
        if type(s.op) in AUG_DIRECT:
            lt = self.etype(load, scope)
            rt = self.etype(s.value, scope)
            if not (isinstance(s.op, ast.Div) and lt != FLOAT and rt != FLOAT):
                op = BINOPS[type(s.op)][0]
                return [f"{ind}{lhs} {op}= {self.e(s.value, scope)};"]
        expr = ast.copy_location(ast.BinOp(left=load, op=s.op, right=s.value), s)
        return [f"{ind}{lhs} = {self.e(expr, scope)};"]

    def emit_if(self, s, ctx, ind):
        scope = ctx.scope
        out = [f"{ind}if ({self.cond(s.test, scope)}) {{"]
        out += self.block(s.body, ctx, ind + "  ")
        orelse = s.orelse
        while len(orelse) == 1 and isinstance(orelse[0], ast.If):
            e = orelse[0]
            head = f"{ind}}} else if ({self.cond(e.test, scope)}) {{"
            if e.lineno in self.inline_comments:
                head += f"  // {self.inline_comments.pop(e.lineno)}"
            out.append(head)
            out += self.block(e.body, ctx, ind + "  ")
            orelse = e.orelse
        if orelse:
            out.append(f"{ind}}} else {{")
            out += self.block(orelse, ctx, ind + "  ")
        out.append(f"{ind}}}")
        return out

    def emit_for(self, s, ctx, ind):
        scope = ctx.scope
        name = s.target.id
        var = self.cname(name)
        t = self.lookup(name, scope)
        local = name in ctx.loop_locals
        decl = f"{CTYPE[t]} " if local else ""
        assigned = set(_stores(ast.Module(body=s.body, type_ignores=[])))
        prefix = []
        it = s.iter
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id == "range":
            args = it.args
            start = self.e(args[0], scope) if len(args) > 1 else "0"
            stop_node = args[1] if len(args) > 1 else args[0]
            step = 1
            if len(args) == 3:
                try:
                    step = self._const_value(args[2])
                except TranspileError:
                    raise self.err("range() step must be a fixed number", args[2]) from None
                if not isinstance(step, int) or step == 0:
                    raise self.err("range() step must be a whole number other than 0", args[2])
            cmp = "<" if step > 0 else ">"
            incr = {1: "++", -1: "--"}.get(step, f" += {step}" if step > 0 else f" -= {-step}")
            stop = self.e(stop_node, scope, REL + 1)
            stable = (_is_const(stop_node)
                      or (isinstance(stop_node, ast.Name) and stop_node.id not in assigned)
                      or (isinstance(stop_node, ast.Call) and isinstance(stop_node.func, ast.Name)
                          and stop_node.func.id == "len" and isinstance(stop_node.args[0], ast.Name)
                          and self.lookup(stop_node.args[0].id, scope).endswith("[]")))
            if stable and name not in assigned:
                head = f"for ({decl}{var} = {start}; {var} {cmp} {stop}; {var}{incr})"
            else:
                k, end = ctx.fresh("_i"), ctx.fresh("_end")
                head = f"for (long {k} = {start}, {end} = {stop}; {k} {cmp} {end}; {k}{incr})"
                prefix.append(f"{ind}  {decl}{var} = {k};")
        else:
            arr = self.cname(it.id)
            k = ctx.fresh("_i")
            head = f"for (long {k} = 0; {k} < TWINPIN_LEN({arr}); {k}++)"
            prefix.append(f"{ind}  {decl}{var} = {arr}[{k}];")
        ctx.depth += 1
        body = self.block(s.body, ctx, ind + "  ")
        ctx.depth -= 1
        return [f"{ind}{head} {{"] + prefix + body + [f"{ind}}}"]

    def emit_print(self, call, scope):
        kw = {k.arg: k.value.value for k in call.keywords}
        sep, end = kw.get("sep", " "), kw.get("end", "\n")
        pieces = []  # ("lit", text) | ("expr", code)
        for i, a in enumerate(call.args):
            if i and sep:
                pieces.append(("lit", sep))
            if isinstance(a, ast.JoinedStr):
                for part in a.values:
                    if isinstance(part, ast.Constant):
                        pieces.append(("lit", part.value))
                    else:
                        pieces.append(("expr", self.print_value(part.value, scope, part.format_spec)))
            elif isinstance(a, ast.Constant) and isinstance(a.value, str):
                pieces.append(("lit", a.value))
            else:
                pieces.append(("expr", self.print_value(a, scope, None)))
        merged = []
        for kind, v in pieces:
            if kind == "lit" and merged and merged[-1][0] == "lit":
                merged[-1] = ("lit", merged[-1][1] + v)
            elif not (kind == "lit" and v == ""):
                merged.append((kind, v))
        newline = end == "\n"
        if not newline and end:
            merged.append(("lit", end))
            if len(merged) > 1 and merged[-2][0] == "lit":
                merged[-2:] = [("lit", merged[-2][1] + end)]
        if newline and merged and merged[-1][0] == "lit" and merged[-1][1].endswith("\n") is False:
            pass
        lines = [f"Serial.print({_c_string(v) if k == 'lit' else v});" for k, v in merged]
        if newline:
            if lines:
                lines[-1] = lines[-1].replace("Serial.print(", "Serial.println(", 1)
            else:
                lines = ["Serial.println();"]
        return lines

    def print_value(self, node, scope, spec):
        t = self.etype(node, scope)
        digits = self._float_digits(spec, node)
        if t == BOOL:
            return f'{self.cond(node, scope, TERN + 1)} ? "True" : "False"'
        if t == FLOAT or digits is not None:
            if digits is not None:
                return f"{self.e(node, scope)}, {digits}"
            return f"twinpin::fstr({self.e(node, scope)})"
        return self.e(node, scope)

    def _float_digits(self, spec, node):
        if spec is None:
            return None
        text = "".join(v.value for v in spec.values if isinstance(v, ast.Constant))
        m = re.fullmatch(r"\.(\d+)f", text)
        if m:
            return int(m.group(1))
        if text and text != "d":
            self.warn(f"format '{text}' is ignored on Arduino", node)
        return None

    # expressions -------------------------------------------------------------

    def e(self, node, scope, min_prec=0):
        m = getattr(self, "x_" + type(node).__name__, None)
        if m is None:
            raise self.unsupported(node)
        code, prec = m(node, scope)
        return f"({code})" if prec < min_prec else code

    def cond(self, node, scope, min_prec=0):
        t = self.etype(node, scope)
        if t == STR:
            return f"{self.str_obj(node, scope)}.length() > 0" if min_prec <= REL else \
                f"({self.str_obj(node, scope)}.length() > 0)"
        if t is not None and (t.endswith("[]") or t in COMPONENTS):
            raise self.err("that can't be used as a condition", node)
        return self.e(node, scope, min_prec)

    def x_Constant(self, n, scope):
        v = n.value
        if isinstance(v, bool):
            return ("true" if v else "false"), ATOM
        if isinstance(v, int):
            written = ast.get_source_segment(self.source, n) if hasattr(n, "end_col_offset") else None
            if written and re.fullmatch(r"0[xX][0-9a-fA-F_]+|0[bB][01_]+", written):
                return written.replace("_", ""), ATOM
            return str(v), ATOM
        if isinstance(v, float):
            return _float_lit(v), ATOM
        if isinstance(v, str):
            return _c_string(v), ATOM
        raise self.err("None isn't supported here", n)

    def x_Name(self, n, scope):
        self.etype(n, scope)
        return self.cname(n.id), ATOM

    def x_List(self, n, scope):
        raise self.err("lists can only be created as variables, like notes = [1, 2, 3]", n)

    def x_UnaryOp(self, n, scope):
        if isinstance(n.op, ast.Not):
            return "!" + self.cond(n.operand, scope, UNARY), UNARY
        if isinstance(n.op, ast.UAdd):
            return self.e(n.operand, scope, UNARY), UNARY
        sym = "-" if isinstance(n.op, ast.USub) else "~"
        inner = self.e(n.operand, scope, UNARY)
        if inner.startswith(sym):
            inner = f"({inner})"
        return sym + inner, UNARY

    def x_BoolOp(self, n, scope):
        op, prec = ("&&", LAND) if isinstance(n.op, ast.And) else ("||", LOR)
        return f" {op} ".join(self.cond(v, scope, prec + 1) for v in n.values), prec

    def x_Compare(self, n, scope):
        parts = []
        left = n.left
        for op, right in zip(n.ops, n.comparators):
            sym, prec = CMPOPS[type(op)]
            lcode = self.e(left, scope, prec + 1)
            if isinstance(left, ast.Constant) and isinstance(left.value, str):
                lcode = f"String({lcode})"
            parts.append((f"{lcode} {sym} {self.e(right, scope, prec + 1)}", prec))
            left = right
        if len(parts) == 1:
            return parts[0]
        return " && ".join(c for c, _ in parts), LAND

    def x_IfExp(self, n, scope):
        t = self.etype(n, scope)

        def side(x):
            code = self.e(x, scope, TERN + 1)
            return f"String({code})" if t == STR and isinstance(x, ast.Constant) else code

        return f"{self.cond(n.test, scope, TERN + 1)} ? {side(n.body)} : {side(n.orelse)}", TERN

    def x_BinOp(self, n, scope):
        lt, rt = self.etype(n.left, scope), self.etype(n.right, scope)
        t = self.binop_type(n.op, lt, rt, n)
        op = type(n.op)
        if t == STR:
            if lt == STR and not isinstance(n.left, ast.Constant):
                left = self.e(n.left, scope, ADD)
            else:
                left = f"String({self.e(n.left, scope)})"
            return f"{left} + {self.e(n.right, scope, ADD + 1)}", ADD
        if op is ast.FloorDiv:
            return self.helper("floordiv", [n.left, n.right], t, scope), POSTFIX
        if op is ast.Mod:
            return self.helper("mod", [n.left, n.right], t, scope), POSTFIX
        if op is ast.Pow:
            if t == INT:
                return self.helper("ipow", [n.left, n.right], INT, scope), POSTFIX
            return f"pow({self.e(n.left, scope)}, {self.e(n.right, scope)})", POSTFIX
        sym, prec = BINOPS[op]
        left = self.e(n.left, scope, prec)
        right = self.e(n.right, scope, prec + 1)
        if op is ast.Div and lt != FLOAT and rt != FLOAT:
            left = f"(float){self.e(n.left, scope, UNARY)}"
        return f"{left} {sym} {right}", prec

    def helper(self, name, args, t, scope):
        """Call an overloaded twinpin:: helper with args cast so the overload is unambiguous."""
        codes = []
        for a in args:
            at = self.etype(a, scope)
            if t == FLOAT:
                if isinstance(a, ast.Constant):
                    codes.append(_float_lit(float(a.value)) + "f")
                elif at == FLOAT and isinstance(a, ast.Name):
                    codes.append(self.e(a, scope))
                else:
                    codes.append(f"(float){self.e(a, scope, UNARY)}")
            else:
                codes.append(f"(long){self.e(a, scope, UNARY)}" if at == BOOL else self.e(a, scope))
        if t == INT and not any(isinstance(x, (ast.Name, ast.Call, ast.Attribute, ast.Subscript))
                                for a in args for x in ast.walk(a)):
            codes[0] = f"(long){self.e(args[0], scope, UNARY)}"
        return f"twinpin::{name}({', '.join(codes)})"

    def x_Attribute(self, n, scope):
        t = self.etype(n, scope)
        comp, _ = self.component_of(n.value, scope)
        if comp:
            return f"{self.cname(comp.name)}.{n.attr}()", POSTFIX
        return ("PI", ATOM) if n.attr == "pi" else ("2.718281828", ATOM)

    def x_Subscript(self, n, scope):
        bt = self.etype(n.value, scope)
        base = self.e(n.value, scope, POSTFIX)
        idx_node = n.slice
        if isinstance(idx_node, ast.UnaryOp) and isinstance(idx_node.op, ast.USub) \
                and isinstance(idx_node.operand, ast.Constant) and bt.endswith("[]"):
            idx = f"TWINPIN_LEN({base}) - {idx_node.operand.value}"
        else:
            idx = self.e(idx_node, scope)
        if bt == STR:
            return f"String({base}[{idx}])", POSTFIX
        return f"{base}[{idx}]", POSTFIX

    def x_JoinedStr(self, n, scope):
        parts = []  # (code, is_String_object)
        for v in n.values:
            if isinstance(v, ast.Constant):
                if v.value:
                    parts.append((_c_string(v.value), False))
            else:
                digits = self._float_digits(v.format_spec, v)
                if digits is not None:
                    parts.append((f"String({self.e(v.value, scope)}, {digits})", True))
                else:
                    parts.append(self.to_text(v.value, scope))
        if not parts:
            return 'String("")', POSTFIX
        first, is_obj = parts[0]
        codes = [first if is_obj else f"String({first})"] + [c for c, _ in parts[1:]]
        return " + ".join(codes), (POSTFIX if len(codes) == 1 else ADD)

    def to_text(self, node, scope):
        """(code, is_String_object) for str(node)."""
        t = self.etype(node, scope)
        if t == STR:
            return self.e(node, scope, ADD + 1), not isinstance(node, ast.Constant)
        if t == BOOL:
            return f'String({self.cond(node, scope, TERN + 1)} ? "True" : "False")', True
        if t == FLOAT:
            return f"twinpin::fstr({self.e(node, scope)})", True
        return f"String({self.e(node, scope)})", True

    def x_Call(self, n, scope):
        t = self.etype(n, scope)
        kind = self.callee(n, scope)
        k = kind[0]
        if k == "method":
            comp, m = kind[1], kind[2]
            params, _ = COMPONENTS[comp.cls]["methods"][m]
            if comp.cls == "Buzzer" and m == "tone":
                self.uses_tone = True
            if ((comp.cls, m) in PWM_METHODS and (n.args or n.keywords)) or (comp.cls, m) in ALWAYS_PWM_METHODS:
                self.pwm_used.add(comp.name)
            args = self._args(params, self.bind(params, n, m), scope, spec_defaults=True)
            return f"{self.cname(comp.name)}.{m}({args})", POSTFIX
        if k == "user":
            f = kind[1]
            params = self.user_params(f)
            args = self._args(params, self.bind(params, n, f.name), scope)
            return f"{self.cname(f.name)}({args})", POSTFIX
        if k == "fn":
            return self.x_fn(kind[1], n, scope)
        if k == "math":
            name = kind[1]
            args = ", ".join(self.e(a, scope) for a in n.args)
            if name in MATH_INT:
                return f"(long){name}({args})", UNARY
            return f"{name}({args})", POSTFIX
        return self.x_builtin(kind[1], n, t, scope)

    def _args(self, params, bound, scope, spec_defaults=False):
        out = []
        for param, v in zip(params, bound):
            default = param[1]
            if v is None:
                if spec_defaults:
                    out.append(default)
                else:
                    out.append("-1" if isinstance(default, ast.Constant) and default.value is None
                               else self.e(default, scope))
            elif isinstance(v, ast.Constant) and v.value is None:
                out.append("-1")
            else:
                out.append(self.e(v, scope))
        return ", ".join(out)

    def x_fn(self, name, n, scope):
        if name == "sleep":
            (arg,) = self.bind(FUNCTIONS["sleep"][0], n, "sleep()")
            if isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)):
                if self.uses_background:  # delay() would freeze background effects
                    return f"twinpin::wait_ms({round(arg.value * 1000)})", POSTFIX
                return f"delay({round(arg.value * 1000)})", POSTFIX
            return f"twinpin::sleep({self.e(arg, scope)})", POSTFIX
        if name == "millis":
            return "millis()", POSTFIX
        if name == "time":
            return "millis() / 1000.0", MUL
        if name == "random":
            return "twinpin::random01()", POSTFIX
        if name == "uniform":
            a, b = self.bind([("a", None), ("b", None)], n, "uniform()")
            return f"twinpin::uniform({self.e(a, scope)}, {self.e(b, scope)})", POSTFIX
        if name == "randint":
            a, b = self.bind(FUNCTIONS["randint"][0], n, "randint()")
            return f"twinpin::randint({self.e(a, scope)}, {self.e(b, scope)})", POSTFIX
        if name == "clamp":
            args = self.bind(FUNCTIONS["clamp"][0], n, "clamp()")
            return self.helper("clamp", args, self.etype(n, scope), scope), POSTFIX
        if name in FUNCTIONS:
            args = self.bind(FUNCTIONS[name][0], n, f"{name}()")
            return f"twinpin::{name}({', '.join(self.e(a, scope) for a in args)})", POSTFIX
        raise self.err(f"{name}() isn't supported", n)

    def str_obj(self, node, scope):
        """node as a String object, ready for a .method() call."""
        if isinstance(node, ast.Constant):
            return f"String({self.e(node, scope)})"
        return self.e(node, scope, POSTFIX)

    def x_builtin(self, name, n, t, scope):
        args = n.args
        if name == "print":
            raise self.err("print() can only be used on its own line", n)
        a = args[0] if args else None
        at = self.etype(a, scope) if a is not None else None
        if name == "int":
            if at == STR:
                return f"{self.str_obj(a, scope)}.toInt()", POSTFIX
            if at == INT:
                return self.e(a, scope), ATOM
            return f"(long){self.e(a, scope, UNARY)}", UNARY
        if name == "float":
            if at == STR:
                return f"{self.str_obj(a, scope)}.toFloat()", POSTFIX
            if at == FLOAT:
                return self.e(a, scope), ATOM
            return f"(float){self.e(a, scope, UNARY)}", UNARY
        if name == "str":
            code, is_obj = self.to_text(a, scope)
            return (code if is_obj else f"String({code})"), POSTFIX
        if name == "bool":
            return f"({self.cond(a, scope)})", ATOM
        if name == "len":
            if at == STR:
                return f"(long){self.str_obj(a, scope)}.length()", UNARY
            return f"TWINPIN_LEN({self.cname(a.id)})", POSTFIX
        if name == "round":
            nd = args[1] if len(args) > 1 else next((k.value for k in n.keywords if k.arg == "ndigits"), None)
            if nd is None:
                return f"twinpin::py_round({self.e(a, scope)})", POSTFIX
            return f"twinpin::round_to({self.e(a, scope)}, {self.e(nd, scope)})", POSTFIX
        if name == "abs":
            return self.helper("py_abs", [a], t, scope), POSTFIX
        if name in ("min", "max"):
            fn = "py_" + name
            code = self.helper(fn, args[:2], t, scope)
            for extra in args[2:]:
                inner = self.helper(fn, [extra], t, scope)
                code = f"twinpin::{fn}({code}, {inner[len('twinpin::' + fn) + 1:-1]})"
            return code, POSTFIX
        raise self.err(f"{name}() isn't supported", n)
