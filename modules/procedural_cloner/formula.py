# SPDX-License-Identifier: GPL-2.0-or-later
"""Formula effector: a typed expression drives the clones.

Each cloner gets its own small Geometry Nodes group, compiled from the
expression, on a second modifier ("Cloner Formula") after the main one.
The main cloner tree is shared by every cloner, so the formula cannot live
there.
"""

import ast
import math

import bpy

MODIFIER_NAME = "Cloner Formula"
DEFAULT = "sin(t * 3 + i * 6.28)"

VARIABLES = (
    ("i", "clone index, 0 to 1"),
    ("n", "clone number, 0, 1, 2..."),
    ("count", "number of clones"),
    ("t", "time in seconds"),
    ("f", "frame"),
    ("w", "falloff weight"),
    ("x", "clone X"), ("y", "clone Y"), ("z", "clone Z"),
    ("r", "random 0 to 1 per clone"),
)
CONSTANTS = {"pi": math.pi, "tau": math.tau, "e": math.e}
FUNCS_1 = {
    "sin": "SINE", "cos": "COSINE", "tan": "TANGENT", "asin": "ARCSINE", "acos": "ARCCOSINE",
    "atan": "ARCTANGENT", "sqrt": "SQRT", "abs": "ABSOLUTE", "floor": "FLOOR", "ceil": "CEIL",
    "round": "ROUND", "exp": "EXPONENT", "fract": "FRACT", "sign": "SIGN",
}
FUNCS_2 = {"min": "MINIMUM", "max": "MAXIMUM", "pow": "POWER", "mod": "FLOORED_MODULO", "atan2": "ARCTAN2"}
BINOPS = {ast.Add: "ADD", ast.Sub: "SUBTRACT", ast.Mult: "MULTIPLY", ast.Div: "DIVIDE",
          ast.Pow: "POWER", ast.Mod: "FLOORED_MODULO"}

INPUTS = (
    ("Formula Enable", "NodeSocketBool", True),
    ("Formula Use Falloff", "NodeSocketBool", False),
    ("Formula Strength", "NodeSocketFloat", 1.0),
    ("Formula Position", "NodeSocketVector", (0.0, 0.0, 1.0)),
    ("Formula Rotation", "NodeSocketVector", (0.0, 0.0, 0.0)),
    ("Formula Scale", "NodeSocketVector", (0.0, 0.0, 0.0)),
    ("Realize Instances", "NodeSocketBool", False),
)
SUBTYPES = {"Formula Position": "TRANSLATION", "Formula Rotation": "EULER"}


class FormulaError(Exception):
    pass


def check(expr):
    """Raise FormulaError when the expression can't be compiled."""
    _Compiler(None, None).walk(_parse(expr))


def _parse(expr):
    try:
        return ast.parse(expr.strip() or "0", mode="eval").body
    except SyntaxError as exc:
        raise FormulaError(f"Typing error at character {exc.offset or 0}") from None


class _Compiler:
    def __init__(self, b, variables):
        self.b = b
        self.vars = variables
        self.y = 0

    def _loc(self):
        self.y -= 160
        return (600, self.y)

    def math(self, op, *args):
        if self.b is None:
            return 0.0
        nd = self.b.node("ShaderNodeMath", self._loc(), operation=op)
        for i, a in enumerate(args):
            self.b.feed(nd.inputs[i], a)
        return nd.outputs[0]

    def walk(self, node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id in CONSTANTS:
                return CONSTANTS[node.id]
            if node.id in dict(VARIABLES):
                return self.vars[node.id] if self.vars else 0.0
            raise FormulaError(f"Unknown name '{node.id}'")
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            val = self.walk(node.operand)
            return val if isinstance(node.op, ast.UAdd) else self.math("MULTIPLY", val, -1.0)
        if isinstance(node, ast.BinOp) and type(node.op) in BINOPS:
            return self.math(BINOPS[type(node.op)], self.walk(node.left), self.walk(node.right))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            name, args = node.func.id, [self.walk(a) for a in node.args]
            if name in FUNCS_1 and len(args) == 1:
                return self.math(FUNCS_1[name], args[0])
            if name == "log" and len(args) in (1, 2):
                return self.math("LOGARITHM", args[0], args[1] if len(args) == 2 else math.e)
            if name in FUNCS_2 and len(args) == 2:
                return self.math(FUNCS_2[name], *args)
            if name == "clamp" and len(args) == 3:
                return self.math("MAXIMUM", self.math("MINIMUM", args[0], args[2]), args[1])
            if name in ("mix", "lerp") and len(args) == 3:
                a, c, t = args
                return self.math("ADD", a, self.math("MULTIPLY", self.math("SUBTRACT", c, a), t))
            if name in FUNCS_1 or name in FUNCS_2 or name in ("log", "clamp", "mix", "lerp"):
                raise FormulaError(f"Wrong number of values for {name}()")
            raise FormulaError(f"Unknown function '{name}'")
        raise FormulaError("Only numbers, + - * / ** %, names and functions are allowed")


def _sync_interface(nt):
    iface = nt.interface
    names = {it.name: it for it in iface.items_tree if it.item_type == "SOCKET"}
    if "Geometry" not in names:
        iface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
        iface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    for name, stype, default in INPUTS:
        if name in names:
            continue
        sock = iface.new_socket(name=name, in_out="INPUT", socket_type=stype)
        sock.default_value = default
        if name in SUBTYPES:
            try:
                sock.subtype = SUBTYPES[name]
            except (AttributeError, TypeError):
                pass


def build(nt, expr):
    """Rebuild the nodes of a formula tree. Raises FormulaError on a bad formula."""
    from . import _Builder, _active_output, ATTR_INDEX, ATTR_WEIGHT
    tree = _parse(expr)
    check(expr)
    _sync_interface(nt)
    nt.nodes.clear()
    b = _Builder(nt)
    g_in = b.node("NodeGroupInput", (-800, 0))
    g_out = b.node("NodeGroupOutput", (1600, 0))
    I = g_in.outputs.get
    geo = I("Geometry")

    size = b.node("GeometryNodeAttributeDomainSize", (-500, 400), component="INSTANCES")
    b.feed(size.inputs["Geometry"], geo)
    time = b.node("GeometryNodeInputSceneTime", (-500, 200))
    pos = b.separate(b.position((-600, -200)), (-450, -200))
    rnd = b.node("FunctionNodeRandomValue", (-500, -400), data_type="FLOAT")
    variables = {
        "i": b.read(ATTR_INDEX, "FLOAT", (-500, 600)),
        "n": b.index((-500, 700)),
        "count": _active_output(size, "Instance Count"),
        "t": time.outputs["Seconds"],
        "f": time.outputs["Frame"],
        "w": b.read(ATTR_WEIGHT, "FLOAT", (-500, 0)),
        "x": pos["X"], "y": pos["Y"], "z": pos["Z"],
        "r": _active_output(rnd, "Value"),
    }
    value = _Compiler(b, variables).walk(tree)

    mask = b.switch("FLOAT", I("Formula Use Falloff"), 1.0, variables["w"], (900, -300))
    amount = b.math("MULTIPLY", b.math("MULTIPLY", value, I("Formula Strength"), (1000, -200)), mask, (1100, -200))
    amount = b.switch("FLOAT", I("Formula Enable"), 0.0, amount, (1200, -200))

    tr = b.node("GeometryNodeTranslateInstances", (1000, 200))
    tr.inputs["Local Space"].default_value = False
    b.feed(tr.inputs["Instances"], geo)
    b.feed(tr.inputs["Translation"], b.vmath("SCALE", I("Formula Position"), loc=(1000, 0), scale=amount))
    rt = b.node("GeometryNodeRotateInstances", (1150, 200))
    rt.inputs["Local Space"].default_value = True
    b.feed(rt.inputs["Instances"], tr.outputs["Instances"])
    b.feed(rt.inputs["Rotation"], b.vmath("SCALE", I("Formula Rotation"), loc=(1150, 0), scale=amount))
    sc = b.node("GeometryNodeScaleInstances", (1300, 200))
    sc.inputs["Local Space"].default_value = True
    b.feed(sc.inputs["Instances"], rt.outputs["Instances"])
    b.feed(sc.inputs["Scale"], b.vmath("ADD", (1.0, 1.0, 1.0),
                                       b.vmath("SCALE", I("Formula Scale"), loc=(1300, -100), scale=amount),
                                       (1300, 0)))
    real = b.node("GeometryNodeRealizeInstances", (1450, 300))
    b.feed(real.inputs["Geometry"], sc.outputs["Instances"])
    b.feed(g_out.inputs["Geometry"], b.switch("GEOMETRY", I("Realize Instances"), sc.outputs["Instances"],
                                              real.outputs["Geometry"], (1500, 100)))


def get_modifier(obj):
    mod = obj.modifiers.get(MODIFIER_NAME) if obj else None
    return mod if mod is not None and mod.type == "NODES" and mod.node_group is not None else None


def ensure(obj):
    """Add the formula modifier (and its own node group) to a cloner."""
    from . import get_cloner_modifier, set_input, get_input
    mod = get_modifier(obj)
    if mod is not None:
        return mod
    cfg = obj.procedural_cloner
    nt = bpy.data.node_groups.new(f"Cloner Formula ({obj.name})", "GeometryNodeTree")
    nt["mf_formula_owner"] = obj.name
    try:
        build(nt, cfg.formula or DEFAULT)
    except FormulaError:
        build(nt, DEFAULT)
    mod = obj.modifiers.new(MODIFIER_NAME, "NODES")
    mod.node_group = nt
    main = get_cloner_modifier(obj)
    # Realize has to happen after the formula, or the formula sees no clones.
    if main is not None and get_input(main, "Realize Instances"):
        set_input(main, "Realize Instances", False)
        set_input(mod, "Realize Instances", True)
    return mod


def remove(obj):
    from . import get_cloner_modifier, set_input
    mod = get_modifier(obj)
    if mod is None:
        return
    nt = mod.node_group
    realize = bool(_get(mod, "Realize Instances"))
    obj.modifiers.remove(mod)
    if nt is not None and nt.users == 0:
        bpy.data.node_groups.remove(nt)
    main = get_cloner_modifier(obj)
    if main is not None and realize:
        set_input(main, "Realize Instances", True)


def _get(mod, name):
    from . import get_input
    return get_input(mod, name)


def on_formula_update(cfg, _context):
    obj = cfg.id_data
    try:
        check(cfg.formula)
    except FormulaError as exc:
        if cfg.formula_error != str(exc):
            cfg.formula_error = str(exc)
        return
    if cfg.formula_error:
        cfg.formula_error = ""
    mod = get_modifier(obj)
    if mod is not None:
        build(mod.node_group, cfg.formula)
        obj.update_tag()


def realize_modifier(obj):
    """The modifier whose Realize Instances switch is the one that counts."""
    from . import get_cloner_modifier
    return get_modifier(obj) or get_cloner_modifier(obj)
