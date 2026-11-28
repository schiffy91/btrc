"""Hand-built compute modules for the PTX emitter tests.

Slice 3A's lowering is not needed to test an emitter: these builders write the
``IRGpuModule`` records directly, in the shapes Stage 4 produces (the
``ElementIndex`` guard, bounds guards as ``if`` regions, loops as
``loop``/``break``). ``describe`` prints a module in a line format the
self-hosted driver ``tests/unit/btrc/fixtures/PtxEmitterDriver.btrc`` reads, so
both emitters format the same module.
"""

from __future__ import annotations

import math
import struct

from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuDispatchShape,
    IRGpuEntry,
    IRGpuField,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuOp,
    IRGpuResource,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuSharedMemory,
    IRGpuSlot,
    IRGpuStage,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)

S = IRGpuScalar
Op = IRGpuOp
VOID = IRGpuType()


def sc(s):
    return IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=s)


BOOL, U8, I32, U32, I64, U64, F32, F16, BF16 = (
    sc(s)
    for s in (
        S.BOOL,
        S.UINT8,
        S.INT,
        S.UINT,
        S.INT64,
        S.UINT64,
        S.FLOAT,
        S.FLOAT16,
        S.BFLOAT16,
    )
)


def vec(s, n):
    return IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=s, rows=n)


def mat(n):
    return IRGpuType(kind=IRGpuTypeKind.MATRIX, scalar=S.FLOAT, rows=n, columns=n)


def arr(t, n):
    return IRGpuType(kind=IRGpuTypeKind.ARRAY, element=t, length=n)


def st(name):
    return IRGpuType(kind=IRGpuTypeKind.STRUCT, struct_name=name)


def atomic(s):
    return IRGpuType(kind=IRGpuTypeKind.ATOMIC, scalar=s)


def fhex(value: float) -> str:
    """The canonical literal of section 3.2 for a binary32 value."""
    value = struct.unpack("<f", struct.pack("<f", value))[0]
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    text = float(value).hex()
    sign = "-" if text.startswith("-") else ""
    body = text.lstrip("-")[2:]
    mantissa, _, exponent = body.partition("p")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    return sign + "0x" + mantissa + "p" + exponent


class FunctionBuilder:
    def __init__(self, name: str, ret: IRGpuType = VOID, params=()) -> None:
        self.f = IRGpuFunction(
            name=name,
            return_type=ret,
            params=[IRGpuSlot(name=n, type=t) for n, t in params],
        )
        self.types: dict[int, IRGpuType] = {}

    def local(self, name: str, type: IRGpuType) -> int:
        self.f.locals.append(IRGpuSlot(name=name, type=type))
        return len(self.f.locals) - 1

    def label(self) -> int:
        self.f.label_count += 1
        return self.f.label_count

    def i(self, op, type=None, operands=(), index=-1, text="", labels=(), result=True) -> int:
        number = 0
        if result:
            self.f.value_count += 1
            number = self.f.value_count
            self.types[number] = type
        self.f.instructions.append(
            IRGpuInstruction(
                op=op,
                result=number,
                type=type,
                operands=list(operands),
                index=index,
                text=text,
                labels=list(labels),
            )
        )
        return number

    def n(self, op, operands=(), index=-1, text="", labels=()) -> None:
        self.i(op, None, operands, index, text, labels, result=False)

    # conveniences
    def cf(self, value: float) -> int:
        return self.i(Op.CONST, F32, text=fhex(value))

    def ci(self, value: int) -> int:
        return self.i(Op.CONST, I32, text=str(value))

    def cu(self, value: int) -> int:
        return self.i(Op.CONST, U32, text=str(value) + "u")

    def cb(self, value: bool) -> int:
        return self.i(Op.CONST, BOOL, text="true" if value else "false")

    def bin(self, op, a, b, type=None) -> int:
        return self.i(op, type or self.types[a], [a, b])

    def cmp(self, op, a, b) -> int:
        return self.i(op, BOOL, [a, b])

    def load(self, ref, type) -> int:
        return self.i(Op.LOAD, type, [ref])

    def store(self, ref, value) -> None:
        self.n(Op.STORE, [ref, value])

    def ref_local(self, index: int) -> int:
        return self.i(Op.REF_LOCAL, self.f.locals[index].type, index=index)

    def builtin(self, name, type, args) -> int:
        return self.i(Op.BUILTIN, type, args, text=name)

    def if_(self, cond, has_else=False):
        then, merge = self.label(), self.label()
        other = self.label() if has_else else merge
        self.n(Op.IF, [cond], index=1, labels=[then, other, merge])

    def loop(self):
        self.n(
            Op.LOOP,
            index=1,
            labels=[self.label(), self.label(), self.label(), self.label()],
        )


def uniform_struct(name: str, fields) -> IRGpuStruct:
    """fields: (name, type, size, align); sizes from the canonical layout."""
    out = IRGpuStruct(name=name, c_name=name.replace("_GpuUniforms", "__gpu__GpuUniforms"))
    offset, largest = 0, 1
    for fname, ftype, size, align in fields:
        offset = (offset + align - 1) // align * align
        out.fields.append(IRGpuField(name=fname, type=ftype, offset=offset, size=size, align=align))
        offset += size
        largest = max(largest, align)
    out.align = largest
    out.size = (offset + largest - 1) // largest * largest
    return out


def buffer(name, slot, element, write=True, indexed=False) -> IRGpuResource:
    return IRGpuResource(
        name=name,
        slot=slot,
        kind=IRGpuResourceKind.BUFFER,
        access=IRGpuAccess.READ_WRITE if write else IRGpuAccess.READ,
        element=element,
        element_indexed=indexed,
    )


def entry(
    module: IRGpuModule,
    name: str,
    function: int,
    helpers=(),
    structs=(),
    uniform="",
    resources=(),
    shared=(),
    shape=IRGpuDispatchShape.ELEMENTS,
    workgroup=(64, 1, 1),
) -> IRGpuEntry:
    resources = list(resources)
    if uniform:
        ustruct = next(s for s in module.structs if s.name == uniform)
        resources.insert(
            0,
            IRGpuResource(
                name="uniforms",
                slot=0,
                kind=IRGpuResourceKind.UNIFORM_BLOCK,
                access=IRGpuAccess.READ,
                element=st(uniform),
            ),
        )
        ustruct.size = (ustruct.size + 15) // 16 * 16
    e = IRGpuEntry(
        name=name,
        c_name=name + "__gpu",
        symbol="btrc_" + name,
        stage=IRGpuStage.COMPUTE,
        function_index=function,
        functions=[*helpers, function],
        structs=list(structs),
        uniform_struct=uniform,
        resources=resources,
        shared=list(shared),
        dispatch_shape=shape,
        workgroup_size=workgroup,
    )
    module.entries.append(e)
    return e


def guard_elements(b: FunctionBuilder) -> int:
    """ElementIndex guard; returns the i32 element index."""
    gid = b.i(Op.INPUT, vec(S.UINT, 3), text="global_id")
    x = b.i(Op.EXTRACT, U32, [gid], index=0)
    dref = b.i(Op.REF_UNIFORM, arr(U32, 4), index=0)
    eref = b.i(Op.REF_INDEX, U32, [dref, b.ci(0)])
    count = b.load(eref, U32)
    b.if_(b.cmp(Op.GE, x, count))
    b.n(Op.RETURN)
    b.n(Op.END_IF)
    return b.i(Op.BITCAST, I32, [x])


def scale_module() -> IRGpuModule:
    m = IRGpuModule()
    m.structs.append(
        uniform_struct(
            "scale_GpuUniforms",
            [
                ("btrc_dispatch", arr(U32, 4), 16, 4),
                ("btrc_length_data", U32, 4, 4),
                ("factor", F32, 4, 4),
            ],
        )
    )
    b = FunctionBuilder("scale")
    i = guard_elements(b)
    v = b.load(b.i(Op.REF_BUFFER, F32, [i], index=1), F32)
    factor = b.load(b.i(Op.REF_UNIFORM, F32, index=2), F32)
    b.store(b.i(Op.REF_BUFFER, F32, [i], index=1), b.bin(Op.MUL, v, factor))
    b.n(Op.RETURN)
    m.functions.append(b.f)
    entry(
        m,
        "scale",
        0,
        structs=[0],
        uniform="scale_GpuUniforms",
        resources=[buffer("data", 1, F32, indexed=True)],
    )
    return m


REC = [
    ("a", F32, 0, 4, 4),
    ("h", F16, 4, 2, 2),
    ("b", BF16, 6, 2, 2),
    ("c", U8, 8, 1, 1),
    ("flag", BOOL, 9, 1, 1),
    ("big", I64, 16, 8, 8),
    ("v", vec(S.FLOAT, 3), 32, 16, 16),
]


def types_module() -> IRGpuModule:
    m = IRGpuModule()
    rec = IRGpuStruct(name="Rec", size=48, align=16, c_name="Rec")
    for name, type, offset, size, align in REC:
        rec.fields.append(IRGpuField(name=name, type=type, offset=offset, size=size, align=align))
    m.structs.append(rec)
    m.structs.append(uniform_struct("types_GpuUniforms", [("btrc_dispatch", arr(U32, 4), 16, 4)]))
    b = FunctionBuilder("types")
    i = guard_elements(b)

    def field(k):
        return b.i(
            Op.REF_FIELD,
            REC[k][1],
            [b.i(Op.REF_BUFFER, st("Rec"), [i], index=1)],
            index=k,
        )

    a = b.load(field(0), F32)
    h = b.i(Op.CONVERT, F32, [b.load(field(1), F16)])
    bf = b.i(Op.CONVERT, F32, [b.load(field(2), BF16)])
    total = b.bin(Op.ADD, b.bin(Op.ADD, a, h), bf)
    b.store(field(0), total)
    b.store(field(1), b.i(Op.CONVERT, F16, [b.bin(Op.MUL, a, b.cf(0.3))]))
    b.store(field(2), b.i(Op.CONVERT, BF16, [b.bin(Op.MUL, a, b.cf(3.1))]))
    c = b.i(Op.CONVERT, I32, [b.load(field(3), U8)])
    b.store(field(3), b.i(Op.CONVERT, U8, [b.bin(Op.ADD, c, b.ci(250))]))
    b.store(field(4), b.i(Op.NOT, BOOL, [b.load(field(4), BOOL)]))
    big = b.load(field(5), I64)
    wide = b.i(Op.CONVERT, I64, [i])
    b.store(field(5), b.bin(Op.SUB, b.bin(Op.MUL, big, wide), b.i(Op.CONST, I64, text="1")))
    v = b.load(field(6), vec(S.FLOAT, 3))
    b.store(field(6), b.bin(Op.MUL, v, b.i(Op.SPLAT, vec(S.FLOAT, 3), [b.cf(2.0)])))
    b.store(b.i(Op.REF_COMPONENT, F32, [field(6)], index=2), b.cf(9.0))
    b.n(Op.RETURN)
    m.functions.append(b.f)
    entry(
        m,
        "types",
        0,
        structs=[0, 1],
        uniform="types_GpuUniforms",
        resources=[buffer("recs", 1, st("Rec"), indexed=True)],
        workgroup=(4, 1, 1),
    )
    return m


UPDATES = ["add", "sub", "and", "or", "xor", "min", "max", "exchange"]


def tiles_module() -> IRGpuModule:
    m = IRGpuModule()
    m.structs.append(uniform_struct("tiles_GpuUniforms", [("btrc_dispatch", arr(U32, 4), 16, 4)]))
    b = FunctionBuilder("tiles")
    lid = b.i(Op.INPUT, vec(S.UINT, 3), text="local_id")
    gid = b.i(Op.INPUT, vec(S.UINT, 3), text="group_id")
    lx = b.i(Op.EXTRACT, U32, [lid], index=0)
    ly = b.i(Op.EXTRACT, U32, [lid], index=1)
    group = b.i(Op.EXTRACT, U32, [gid], index=0)
    flat = b.bin(Op.ADD, b.bin(Op.MUL, ly, b.cu(4)), lx)
    value = b.bin(
        Op.ADD,
        b.i(Op.CONVERT, F32, [flat]),
        b.bin(Op.MUL, b.i(Op.CONVERT, F32, [group]), b.cf(100.0)),
    )
    b.store(b.i(Op.REF_SHARED, F32, [flat], index=0), value)
    b.n(
        Op.ATOMIC_STORE,
        [b.i(Op.REF_SHARED, atomic(S.UINT), [b.cu(0)], index=1), b.cu(0)],
    )
    b.n(Op.BARRIER)
    other = b.bin(Op.REM, b.bin(Op.ADD, flat, b.cu(1)), b.cu(8))
    seen = b.load(b.i(Op.REF_SHARED, F32, [other], index=0), F32)
    slot = b.bin(Op.ADD, b.bin(Op.MUL, group, b.cu(8)), flat)
    b.store(b.i(Op.REF_BUFFER, F32, [slot], index=1), seen)
    operand = b.bin(Op.ADD, flat, b.cu(1))
    for k, name in enumerate(UPDATES):
        b.i(
            Op.ATOMIC_UPDATE,
            U32,
            [b.i(Op.REF_BUFFER, atomic(S.UINT), [b.cu(k)], index=2), operand],
            text=name,
        )
    signed = b.bin(Op.SUB, b.i(Op.BITCAST, I32, [flat]), b.ci(3))
    b.i(
        Op.ATOMIC_UPDATE,
        I32,
        [b.i(Op.REF_BUFFER, atomic(S.INT), [b.ci(0)], index=3), signed],
        text="max",
    )
    b.i(
        Op.ATOMIC_UPDATE,
        I32,
        [b.i(Op.REF_BUFFER, atomic(S.INT), [b.ci(1)], index=3), signed],
        text="min",
    )
    seen_before = b.i(Op.ATOMIC_LOAD, I32, [b.i(Op.REF_BUFFER, atomic(S.INT), [b.ci(2)], index=3)])
    b.n(
        Op.ATOMIC_STORE,
        [
            b.i(Op.REF_BUFFER, atomic(S.INT), [b.ci(3)], index=3),
            b.bin(Op.ADD, seen_before, b.ci(1)),
        ],
    )
    sref = b.i(Op.REF_SHARED, atomic(S.UINT), [b.cu(0)], index=1)
    b.i(Op.ATOMIC_UPDATE, U32, [sref, b.cu(1)], text="add")
    b.n(Op.BARRIER)
    total = b.i(Op.ATOMIC_LOAD, U32, [b.i(Op.REF_SHARED, atomic(S.UINT), [b.cu(0)], index=1)])
    b.i(
        Op.ATOMIC_UPDATE,
        U32,
        [b.i(Op.REF_BUFFER, atomic(S.UINT), [b.cu(8)], index=2), total],
        text="max",
    )
    b.n(Op.RETURN)
    m.functions.append(b.f)
    entry(
        m,
        "tiles",
        0,
        structs=[0],
        uniform="tiles_GpuUniforms",
        resources=[
            buffer("out", 1, F32),
            buffer("counters", 2, atomic(S.UINT)),
            buffer("extremes", 3, atomic(S.INT)),
        ],
        shared=[
            IRGpuSharedMemory(name="tile", element=F32, length=8),
            IRGpuSharedMemory(name="count", element=atomic(S.UINT), length=1),
        ],
        shape=IRGpuDispatchShape.GROUPS,
        workgroup=(4, 2, 1),
    )
    return m


MATH1 = [
    "exp",
    "exp2",
    "log",
    "log2",
    "sin",
    "cos",
    "tan",
    "asin",
    "acos",
    "atan",
    "sinh",
    "cosh",
    "tanh",
]
OUTPUTS = 72


def flow_module() -> tuple[IRGpuModule, int]:
    m = IRGpuModule()
    m.structs.append(
        uniform_struct(
            "flow_GpuUniforms",
            [("btrc_dispatch", arr(U32, 4), 16, 4), ("bias", vec(S.FLOAT, 2), 8, 8)],
        )
    )
    pair = IRGpuStruct(name="Pair", size=8, align=4, c_name="Pair")
    pair.fields.append(IRGpuField(name="left", type=F32, offset=0, size=4, align=4))
    pair.fields.append(IRGpuField(name="right", type=I32, offset=4, size=4, align=4))
    m.structs.append(pair)
    V2 = vec(S.FLOAT, 2)
    V3 = vec(S.FLOAT, 3)
    V4 = vec(S.FLOAT, 4)

    # helper 0: Float2 widen(Float2 v, int n) = (v.x * n, v.y + n)
    h = FunctionBuilder("widen", V2, [("v", V2), ("n", I32)])
    v = h.i(Op.PARAM, V2, index=0)
    n = h.i(Op.CONVERT, F32, [h.i(Op.PARAM, I32, index=1)])
    out = h.i(
        Op.CONSTRUCT,
        V2,
        [
            h.bin(Op.MUL, h.i(Op.EXTRACT, F32, [v], index=0), n),
            h.bin(Op.ADD, h.i(Op.EXTRACT, F32, [v], index=1), n),
        ],
    )
    h.n(Op.RETURN, [out])
    m.functions.append(h.f)

    # helper 1: Pair swap(Pair p, bool negate): struct in, struct out, bool parameter, early return
    g = FunctionBuilder("swapPair", st("Pair"), [("p", st("Pair")), ("negate", BOOL)])
    p = g.i(Op.PARAM, st("Pair"), index=0)
    left = g.i(Op.EXTRACT, F32, [p], index=0)
    right = g.i(Op.EXTRACT, I32, [p], index=1)
    g.if_(g.i(Op.PARAM, BOOL, index=1), has_else=True)
    g.n(
        Op.RETURN,
        [
            g.i(
                Op.CONSTRUCT,
                st("Pair"),
                [
                    g.i(Op.NEG, F32, [g.i(Op.CONVERT, F32, [right])]),
                    g.i(Op.CONVERT, I32, [left]),
                ],
            )
        ],
    )
    g.n(Op.ELSE)
    g.n(
        Op.RETURN,
        [
            g.i(
                Op.CONSTRUCT,
                st("Pair"),
                [g.i(Op.CONVERT, F32, [right]), g.i(Op.CONVERT, I32, [left])],
            )
        ],
    )
    g.n(Op.END_IF)
    m.functions.append(g.f)

    # helper 2: void nothing()
    z = FunctionBuilder("nothing")
    z.n(Op.RETURN)
    m.functions.append(z.f)

    b = FunctionBuilder("flow")
    i = guard_elements(b)
    x = b.load(b.i(Op.REF_BUFFER, F32, [i], index=1), F32)
    base = b.bin(Op.MUL, i, b.ci(OUTPUTS))
    slot = [0]

    def out(value, type=F32):
        if type is not F32:
            value = b.i(Op.CONVERT, F32, [value])
        index = b.bin(Op.ADD, base, b.ci(slot[0]))
        slot[0] += 1
        b.store(b.i(Op.REF_BUFFER, F32, [index], index=2), value)

    # 0: helper call with a vector and the uniform vector
    bias = b.load(b.i(Op.REF_UNIFORM, V2, index=1), V2)
    widened = b.i(
        Op.CALL,
        V2,
        [b.bin(Op.ADD, b.i(Op.CONSTRUCT, V2, [x, b.cf(1.0)]), bias), b.ci(3)],
        index=0,
    )
    out(b.builtin("dot", F32, [widened, widened]))
    # 1: loop with continue and break; acc and j are register locals
    acc = b.local("acc", F32)
    j = b.local("j", I32)
    b.store(b.ref_local(acc), b.cf(0.0))
    b.store(b.ref_local(j), b.ci(0))
    b.loop()
    jv = b.load(b.ref_local(j), I32)
    b.if_(b.cmp(Op.GE, jv, b.ci(10)))
    b.n(Op.BREAK)
    b.n(Op.END_IF)
    b.if_(b.cmp(Op.EQ, jv, b.ci(3)))
    b.store(b.ref_local(j), b.bin(Op.ADD, jv, b.ci(1)))
    b.n(Op.CONTINUE)
    b.n(Op.END_IF)
    b.if_(b.cmp(Op.EQ, jv, b.ci(7)))
    b.n(Op.BREAK)
    b.n(Op.END_IF)
    b.store(
        b.ref_local(acc),
        b.bin(
            Op.ADD,
            b.load(b.ref_local(acc), F32),
            b.bin(Op.MUL, b.i(Op.CONVERT, F32, [jv]), x),
        ),
    )
    b.store(b.ref_local(j), b.bin(Op.ADD, jv, b.ci(1)))
    b.n(Op.END_LOOP)
    out(b.load(b.ref_local(acc), F32))
    # 2: switch on i % 4 through a register local
    chosen = b.local("chosen", F32)
    selector = b.bin(Op.REM, i, b.ci(4))
    merge = b.label()
    cases = [b.label(), b.label(), b.label()]
    b.n(Op.SWITCH, [selector], index=1, labels=[merge])
    b.n(Op.CASE, text="0", labels=[cases[0]])
    b.store(b.ref_local(chosen), b.cf(10.0))
    b.n(Op.SWITCH_BREAK)
    b.n(Op.CASE, text="1,2", labels=[cases[1]])
    b.store(b.ref_local(chosen), b.cf(20.0))
    b.n(Op.SWITCH_BREAK)
    b.n(Op.DEFAULT, labels=[cases[2]])
    b.store(b.ref_local(chosen), b.cf(30.0))
    b.n(Op.END_SWITCH)
    out(b.load(b.ref_local(chosen), F32))
    # 3: a local array indexed dynamically lives in memory
    table = b.local("table", arr(F32, 4))
    for k in range(4):
        b.store(
            b.i(Op.REF_INDEX, F32, [b.ref_local(table), b.ci(k)]),
            b.bin(Op.MUL, x, b.cf(float(k + 1))),
        )
    out(b.load(b.i(Op.REF_INDEX, F32, [b.ref_local(table), selector]), F32))
    # 4..6: matrix times vector; 7..9 vector times matrix
    c0 = b.i(Op.CONSTRUCT, V3, [x, b.cf(2.0), b.cf(3.0)])
    c1 = b.i(Op.CONSTRUCT, V3, [b.cf(4.0), x, b.cf(6.0)])
    c2 = b.i(Op.CONSTRUCT, V3, [b.cf(7.0), b.cf(8.0), x])
    m3 = b.i(Op.CONSTRUCT, mat(3), [c0, c1, c2])
    vv = b.i(Op.CONSTRUCT, V3, [b.cf(1.0), x, b.cf(-2.0)])
    mv = b.i(Op.MAT_MUL, V3, [m3, vv])
    for k in range(3):
        out(b.i(Op.EXTRACT, F32, [mv], index=k))
    vm = b.i(Op.MAT_MUL, V3, [vv, m3])
    for k in range(3):
        out(b.i(Op.EXTRACT, F32, [vm], index=k))
    # 10: (m3 * m3)[1][2]; 11: determinant; 12: transpose[2][0]
    mm = b.i(Op.MAT_MUL, mat(3), [m3, m3])
    out(b.i(Op.EXTRACT, F32, [b.i(Op.EXTRACT, V3, [mm], index=1)], index=2))
    out(b.builtin("determinant", F32, [m3]))
    out(
        b.i(
            Op.EXTRACT,
            F32,
            [b.i(Op.EXTRACT, V3, [b.builtin("transpose", mat(3), [m3])], index=2)],
            index=0,
        )
    )
    # 13: 4x4 determinant
    cols = []
    seed = [
        [1.0, 2.0, 0.5, -1.0],
        [0.0, 1.5, 2.0, 3.0],
        [4.0, -2.0, 1.0, 0.25],
        [2.0, 1.0, -3.0, 1.0],
    ]
    for c in range(4):
        cols.append(b.i(Op.CONSTRUCT, V4, [x if r == c else b.cf(seed[c][r]) for r in range(4)]))
    m4 = b.i(Op.CONSTRUCT, mat(4), cols)
    out(b.builtin("determinant", F32, [m4]))
    # 14: matrix local in memory, indexed dynamically
    grid = b.local("grid", mat(3))
    b.store(b.ref_local(grid), m3)
    column = b.i(
        Op.REF_INDEX,
        V3,
        [b.ref_local(grid), b.bin(Op.REM, i, b.ci(3))],
    )
    out(b.load(b.i(Op.REF_COMPONENT, F32, [column], index=1), F32))
    # 15..: one-argument math
    for name in MATH1:
        argument = x
        if name in ("log", "log2"):
            argument = b.bin(Op.ADD, b.builtin("abs", F32, [x]), b.cf(0.25))
        if name in ("asin", "acos"):
            argument = b.bin(Op.MUL, b.builtin("sin", F32, [x]), b.cf(0.99))
        out(b.builtin(name, F32, [argument]))
    out(
        b.builtin(
            "pow",
            F32,
            [b.bin(Op.ADD, b.builtin("abs", F32, [x]), b.cf(0.5)), b.cf(1.5)],
        )
    )
    out(b.builtin("atan2", F32, [x, b.cf(2.0)]))
    for name in ("sqrt", "inverseSqrt"):
        out(b.builtin(name, F32, [b.bin(Op.ADD, b.builtin("abs", F32, [x]), b.cf(1.0))]))
    for name in ("floor", "ceil", "round", "trunc", "fract", "sign", "saturate", "abs"):
        out(b.builtin(name, F32, [b.bin(Op.MUL, x, b.cf(1.5))]))
    out(b.builtin("min", F32, [x, b.cf(0.25)]))
    out(b.builtin("max", F32, [x, b.cf(0.25)]))
    out(b.builtin("clamp", F32, [x, b.cf(-0.5), b.cf(0.75)]))
    out(b.builtin("mix", F32, [x, b.cf(4.0), b.cf(0.3)]))
    out(b.builtin("step", F32, [b.cf(0.5), x]))
    out(b.builtin("smoothstep", F32, [b.cf(-1.0), b.cf(2.0), x]))
    out(b.builtin("fma", F32, [x, x, b.cf(0.1)]))
    cr = b.builtin("cross", V3, [c0, c1])
    out(b.builtin("length", F32, [cr]))
    out(b.i(Op.EXTRACT, F32, [b.builtin("normalize", V3, [c2])], index=1))
    out(b.builtin("distance", F32, [c0, c2]))
    out(
        b.i(
            Op.EXTRACT,
            F32,
            [b.builtin("reflect", V3, [c0, b.builtin("normalize", V3, [c1])])],
            index=0,
        )
    )
    out(b.i(Op.EXTRACT, F32, [b.builtin("mix", V3, [c0, c1, b.cf(0.25)])], index=2))
    out(
        b.i(
            Op.SELECT,
            F32,
            [
                b.builtin("isNan", BOOL, [b.builtin("log", F32, [b.cf(-1.0)])]),
                b.cf(1.0),
                b.cf(0.0),
            ],
        )
    )
    out(
        b.i(
            Op.SELECT,
            F32,
            [
                b.builtin("isInf", BOOL, [b.bin(Op.DIV, b.cf(1.0), b.cf(0.0))]),
                b.cf(1.0),
                b.cf(0.0),
            ],
        )
    )
    # integers
    bits = b.i(Op.BITCAST, U32, [x])
    out(b.builtin("countOneBits", U32, [bits]), U32)
    out(b.bin(Op.SHR, b.builtin("reverseBits", U32, [bits]), b.cu(8)), U32)
    out(b.bin(Op.SHR, b.bin(Op.SHL, i, b.ci(35)), b.ci(1)), I32)
    out(b.bin(Op.DIV, b.bin(Op.SUB, i, b.ci(7)), b.ci(2)), I32)
    out(b.bin(Op.REM, b.bin(Op.SUB, i, b.ci(7)), b.ci(3)), I32)
    out(b.builtin("clamp", I32, [b.bin(Op.SUB, i, b.ci(3)), b.ci(-1), b.ci(2)]), I32)
    out(b.builtin("sign", I32, [b.bin(Op.SUB, i, b.ci(2))]), I32)
    out(
        b.bin(Op.BIT_XOR, b.bin(Op.BIT_AND, i, b.ci(6)), b.bin(Op.BIT_OR, i, b.ci(9))),
        I32,
    )
    out(b.i(Op.BIT_NOT, I32, [i]), I32)
    wide = b.bin(Op.MUL, b.i(Op.CONVERT, I64, [i]), b.i(Op.CONST, I64, text="5000000000"))
    out(b.bin(Op.SHR, wide, b.i(Op.CONST, I64, text="20")), I64)
    # struct helper, vector equality, swizzle, bool select, void call
    swapped = b.i(
        Op.CALL,
        st("Pair"),
        [b.i(Op.CONSTRUCT, st("Pair"), [x, i]), b.cmp(Op.GT, x, b.cf(0.0))],
        index=1,
    )
    out(b.i(Op.EXTRACT, F32, [swapped], index=0))
    out(b.i(Op.EXTRACT, I32, [swapped], index=1), I32)
    sw = b.i(Op.SWIZZLE, V3, [c0], text="zyx")
    same = b.cmp(Op.EQ, sw, c0)
    differs = b.cmp(Op.NE, sw, c0)
    out(
        b.i(
            Op.SELECT,
            F32,
            [
                b.i(Op.SELECT, BOOL, [b.cmp(Op.LT, x, b.cf(0.0)), same, differs]),
                b.cf(1.0),
                b.cf(0.0),
            ],
        )
    )
    b.n(Op.CALL, [], index=2)
    pair_local = b.local("pair", st("Pair"))
    b.store(b.ref_local(pair_local), swapped)
    b.store(b.i(Op.REF_FIELD, I32, [b.ref_local(pair_local)], index=1), b.ci(77))
    out(b.load(b.i(Op.REF_FIELD, I32, [b.ref_local(pair_local)], index=1), I32), I32)
    assert slot[0] <= OUTPUTS, slot[0]
    b.n(Op.RETURN)
    m.functions.append(b.f)
    entry(
        m,
        "flow",
        3,
        helpers=[0, 1, 2],
        structs=[0, 1],
        uniform="flow_GpuUniforms",
        resources=[
            buffer("input", 1, F32, write=False, indexed=True),
            buffer("output", 2, F32),
        ],
        workgroup=(8, 1, 1),
    )
    return m, slot[0]


EXTRA_OUTPUTS = 32


def extras_module() -> tuple[IRGpuModule, int]:
    """Computed uniform indices, bounds-guard forms, 64-bit and 8-bit arithmetic, conversions."""
    m = IRGpuModule()
    m.structs.append(
        uniform_struct(
            "extras_GpuUniforms",
            [
                ("btrc_dispatch", arr(U32, 4), 16, 4),
                ("btrc_length_input", U32, 4, 4),
                ("btrc_length_output", U32, 4, 4),
                ("shape", arr(I32, 6), 24, 4),
                ("flag", U32, 4, 4),
                ("offsets", vec(S.INT, 4), 16, 16),
            ],
        )
    )
    b = FunctionBuilder("extras")
    i = guard_elements(b)
    base = b.bin(Op.MUL, i, b.ci(EXTRA_OUTPUTS))
    slot = [0]
    I4 = vec(S.INT, 4)

    def out(value, type=F32):
        if type is not F32:
            value = b.i(Op.CONVERT, F32, [value])
        index = b.bin(Op.ADD, base, b.ci(slot[0]))
        slot[0] += 1
        # the bounds guard as Stage 4 lowers it: a write outside the buffer is discarded
        length = b.load(b.i(Op.REF_UNIFORM, U32, index=2), U32)
        inside = b.cmp(Op.LT, b.i(Op.BITCAST, U32, [index]), length)
        b.if_(inside)
        b.store(b.i(Op.REF_BUFFER, F32, [index], index=2), value)
        b.n(Op.END_IF)

    # 0: product of the uniform shape, indexed by a loop variable (the block is copied to local memory)
    axis = b.local("axis", I32)
    product = b.local("product", I32)
    b.store(b.ref_local(axis), b.ci(0))
    b.store(b.ref_local(product), b.ci(1))
    b.loop()
    av = b.load(b.ref_local(axis), I32)
    b.if_(b.i(Op.NOT, BOOL, [b.cmp(Op.LT, av, b.ci(6))]))
    b.n(Op.BREAK)
    b.n(Op.END_IF)
    extent = b.load(b.i(Op.REF_INDEX, I32, [b.i(Op.REF_UNIFORM, arr(I32, 6), index=3), av]), I32)
    b.store(b.ref_local(product), b.bin(Op.MUL, b.load(b.ref_local(product), I32), extent))
    b.store(b.ref_local(axis), b.bin(Op.ADD, av, b.ci(1)))
    b.n(Op.END_LOOP)
    out(b.load(b.ref_local(product), I32), I32)
    # 1: guarded read: zero outside the buffer
    probe = b.bin(Op.ADD, i, b.ci(3))
    fetched = b.local("fetched", F32)
    b.store(b.ref_local(fetched), b.cf(0.0))
    b.if_(
        b.cmp(
            Op.LT,
            b.i(Op.BITCAST, U32, [probe]),
            b.load(b.i(Op.REF_UNIFORM, U32, index=1), U32),
        )
    )
    b.store(b.ref_local(fetched), b.load(b.i(Op.REF_BUFFER, F32, [probe], index=1), F32))
    b.n(Op.END_IF)
    x = b.load(b.ref_local(fetched), F32)
    out(x)
    # 2: division guard as a select
    divisor = b.bin(Op.SUB, i, b.ci(2))
    safe = b.i(Op.SELECT, I32, [b.cmp(Op.EQ, divisor, b.ci(0)), b.ci(1), divisor])
    out(
        b.i(
            Op.SELECT,
            I32,
            [b.cmp(Op.EQ, divisor, b.ci(0)), b.ci(0), b.bin(Op.DIV, b.ci(100), safe)],
        ),
        I32,
    )
    # 3..4: 64-bit shifts, unsigned 64-bit division and comparison
    wide = b.i(Op.CONVERT, U64, [b.bin(Op.ADD, i, b.ci(1))])
    big = b.bin(Op.SHL, wide, b.i(Op.CONST, U64, text="40u"))
    out(b.bin(Op.SHR, big, b.i(Op.CONST, U64, text="38u")), U64)
    out(
        b.i(
            Op.SELECT,
            F32,
            [
                b.cmp(Op.GT, big, b.i(Op.CONST, U64, text="4398046511104u")),
                b.cf(1.0),
                b.cf(0.0),
            ],
        )
    )
    out(
        b.bin(
            Op.DIV,
            b.i(Op.CONST, U64, text="18446744073709551615u"),
            b.bin(Op.ADD, big, b.i(Op.CONST, U64, text="1u")),
        ),
        U64,
    )
    # 6: 8-bit arithmetic wraps
    byte = b.i(Op.CONVERT, U8, [b.bin(Op.MUL, i, b.ci(60))])
    out(b.bin(Op.ADD, byte, b.i(Op.CONST, U8, text="200u")), U8)
    out(b.i(Op.BIT_NOT, U8, [byte]), U8)
    # 8: unsigned compare and shift
    negative = b.i(Op.BITCAST, U32, [b.bin(Op.SUB, i, b.ci(4))])
    out(b.i(Op.SELECT, F32, [b.cmp(Op.LT, negative, b.cu(1000)), b.cf(1.0), b.cf(0.0)]))
    out(b.bin(Op.SHR, negative, b.cu(28)), U32)
    out(b.bin(Op.DIV, negative, b.cu(1000000)), U32)
    # 11: bool local and bool select
    seen = b.local("seen", BOOL)
    b.store(b.ref_local(seen), b.cmp(Op.GT, x, b.cf(1.0)))
    b.store(
        b.ref_local(seen),
        b.i(
            Op.SELECT,
            BOOL,
            [
                b.cmp(Op.EQ, b.bin(Op.REM, i, b.ci(2)), b.ci(0)),
                b.load(b.ref_local(seen), BOOL),
                b.cb(True),
            ],
        ),
    )
    out(b.load(b.ref_local(seen), BOOL), BOOL)
    out(b.i(Op.CONVERT, BOOL, [x]), BOOL)
    out(
        b.bin(
            Op.LOGICAL_AND,
            b.cmp(Op.NE, b.cb(True), b.load(b.ref_local(seen), BOOL)),
            b.cmp(Op.EQ, b.cb(False), b.cb(False)),
            BOOL,
        ),
        BOOL,
    )
    # 14: half-precision local and conversions
    half = b.local("half", F16)
    b.store(b.ref_local(half), b.i(Op.CONVERT, F16, [b.bin(Op.MUL, x, b.cf(1.1))]))
    out(b.i(Op.CONVERT, F32, [b.load(b.ref_local(half), F16)]))
    out(b.i(Op.CONVERT, F32, [b.i(Op.CONVERT, BF16, [b.bin(Op.MUL, x, b.cf(1.1))])]))
    out(b.i(Op.CONVERT, U32, [b.bin(Op.MUL, x, b.cf(1000.0))]), U32)
    out(b.i(Op.CONVERT, I64, [b.bin(Op.MUL, x, b.cf(-1.0e12))]), I64)
    out(
        b.i(Op.CONVERT, I32, [b.i(Op.CONVERT, U8, [b.bin(Op.MUL, x, b.cf(100.0))])]),
        I32,
    )
    # 19..: integer vectors, a vector local indexed by a computed value, flag uniform
    offs = b.load(b.i(Op.REF_UNIFORM, I4, index=5), I4)
    doubled = b.bin(
        Op.SHL,
        b.bin(Op.ADD, offs, b.i(Op.SPLAT, I4, [i])),
        b.i(Op.SPLAT, I4, [b.ci(1)]),
    )
    lanes = b.local("lanes", I4)
    b.store(b.ref_local(lanes), b.i(Op.NEG, I4, [doubled]))
    out(
        b.load(b.i(Op.REF_INDEX, I32, [b.ref_local(lanes), b.bin(Op.REM, i, b.ci(4))]), I32),
        I32,
    )
    picked = b.i(
        Op.SELECT,
        I4,
        [
            b.cmp(Op.NE, b.load(b.i(Op.REF_UNIFORM, U32, index=4), U32), b.cu(0)),
            doubled,
            offs,
        ],
    )
    out(
        b.i(
            Op.EXTRACT,
            I32,
            [b.i(Op.SWIZZLE, vec(S.INT, 2), [picked], text="wy")],
            index=0,
        ),
        I32,
    )
    out(b.i(Op.EXTRACT, F32, [b.i(Op.CONVERT, vec(S.FLOAT, 4), [picked])], index=2))
    out(
        b.i(
            Op.EXTRACT,
            F32,
            [
                b.i(
                    Op.BITCAST,
                    vec(S.FLOAT, 4),
                    [
                        b.i(
                            Op.BITCAST,
                            vec(S.UINT, 4),
                            [b.i(Op.CONVERT, vec(S.FLOAT, 4), [picked])],
                        )
                    ],
                )
            ],
            index=1,
        )
    )
    # a switch nested in a loop: the flag form of a break
    turn = b.local("turn", I32)
    done = b.local("done", BOOL)
    total = b.local("total", I32)
    b.store(b.ref_local(turn), b.ci(0))
    b.store(b.ref_local(done), b.cb(False))
    b.store(b.ref_local(total), b.ci(0))
    b.loop()
    tv = b.load(b.ref_local(turn), I32)
    merge, c0, c1, cd = b.label(), b.label(), b.label(), b.label()
    b.n(
        Op.SWITCH,
        [b.bin(Op.REM, b.bin(Op.ADD, tv, i), b.ci(5))],
        index=1,
        labels=[merge],
    )
    b.n(Op.CASE, text="4", labels=[c0])
    b.store(b.ref_local(done), b.cb(True))
    b.n(Op.SWITCH_BREAK)
    b.n(Op.CASE, text="1,3", labels=[c1])
    b.store(b.ref_local(total), b.bin(Op.ADD, b.load(b.ref_local(total), I32), b.ci(10)))
    b.n(Op.SWITCH_BREAK)
    b.n(Op.DEFAULT, labels=[cd])
    b.store(b.ref_local(total), b.bin(Op.ADD, b.load(b.ref_local(total), I32), b.ci(1)))
    b.n(Op.END_SWITCH)
    b.if_(b.load(b.ref_local(done), BOOL))
    b.n(Op.BREAK)
    b.n(Op.END_IF)
    b.store(b.ref_local(turn), b.bin(Op.ADD, tv, b.ci(1)))
    b.n(Op.END_LOOP)
    out(b.load(b.ref_local(total), I32), I32)
    # an if/else whose two arms both return a value through a local, then an unsigned switch
    arm = b.local("arm", F32)
    b.if_(b.cmp(Op.LE, x, b.cf(2.0)), has_else=True)
    b.store(b.ref_local(arm), b.cf(-1.0))
    b.n(Op.ELSE)
    b.store(b.ref_local(arm), b.cf(1.0))
    b.n(Op.END_IF)
    out(b.load(b.ref_local(arm), F32))
    merge, c0, cd = b.label(), b.label(), b.label()
    b.n(
        Op.SWITCH,
        [b.i(Op.BITCAST, U32, [b.bin(Op.SUB, i, b.ci(1))])],
        index=1,
        labels=[merge],
    )
    b.n(Op.CASE, text="4294967295u,2u", labels=[c0])
    b.store(b.ref_local(arm), b.cf(5.0))
    b.n(Op.SWITCH_BREAK)
    b.n(Op.DEFAULT, labels=[cd])
    b.store(b.ref_local(arm), b.cf(6.0))
    b.n(Op.END_SWITCH)
    out(b.load(b.ref_local(arm), F32))
    out(b.cf(123.0))  # one write the guard discards for the last elements
    assert slot[0] <= EXTRA_OUTPUTS, slot[0]
    b.n(Op.RETURN)
    m.functions.append(b.f)
    entry(
        m,
        "extras",
        0,
        structs=[0],
        uniform="extras_GpuUniforms",
        resources=[buffer("input", 1, F32, write=False), buffer("output", 2, F32)],
        workgroup=(4, 1, 1),
    )
    return m, slot[0]


def logic_module() -> IRGpuModule:
    """`or` and `not` on booleans: output[2i] is 1 when input[i] lies outside
    [-1, 1], output[2i + 1] is 1 when it lies inside."""
    m = IRGpuModule()
    m.structs.append(uniform_struct("logic_GpuUniforms", [("btrc_dispatch", arr(U32, 4), 16, 4)]))
    b = FunctionBuilder("logic")
    i = guard_elements(b)
    x = b.load(b.i(Op.REF_BUFFER, F32, [i], index=1), F32)
    outside = b.bin(Op.LOGICAL_OR, b.cmp(Op.LT, x, b.cf(-1.0)), b.cmp(Op.GT, x, b.cf(1.0)), BOOL)
    base = b.bin(Op.MUL, i, b.ci(2))
    b.store(b.i(Op.REF_BUFFER, F32, [base], index=2), b.i(Op.SELECT, F32, [outside, b.cf(1.0), b.cf(0.0)]))
    inside = b.i(Op.NOT, BOOL, [outside])
    second = b.bin(Op.ADD, base, b.ci(1))
    b.store(b.i(Op.REF_BUFFER, F32, [second], index=2), b.i(Op.SELECT, F32, [inside, b.cf(1.0), b.cf(0.0)]))
    b.n(Op.RETURN)
    m.functions.append(b.f)
    entry(
        m,
        "logic",
        0,
        structs=[0],
        uniform="logic_GpuUniforms",
        resources=[buffer("input", 1, F32, write=False), buffer("output", 2, F32)],
        workgroup=(8, 1, 1),
    )
    return m


def all_modules() -> dict[str, IRGpuModule]:
    """Every fixture module by the name of its one entry."""
    return {
        "scale": scale_module(),
        "types": types_module(),
        "tiles": tiles_module(),
        "flow": flow_module()[0],
        "extras": extras_module()[0],
        "logic": logic_module(),
    }


def _type_text(type: IRGpuType | None) -> str:
    if type is None:
        return "-"
    scalar = 0 if type.scalar is None else list(IRGpuScalar).index(type.scalar) + 1
    if type.kind == IRGpuTypeKind.VOID:
        return "void"
    if type.kind == IRGpuTypeKind.SCALAR:
        return f"s{scalar}"
    if type.kind == IRGpuTypeKind.ATOMIC:
        return f"x{scalar}"
    if type.kind == IRGpuTypeKind.VECTOR:
        return f"v{scalar}x{type.rows}"
    if type.kind == IRGpuTypeKind.MATRIX:
        return f"m{scalar}x{type.columns}x{type.rows}"
    if type.kind == IRGpuTypeKind.ARRAY:
        return f"a{type.length}[{_type_text(type.element)}]"
    return "t." + type.struct_name


def _numbers(values: list[int]) -> str:
    return ",".join(str(value) for value in values) if values else "-"


def describe(module: IRGpuModule) -> str:
    """The module in the line format ``PtxEmitterDriver.btrc`` reads.

    Enums travel as the integers of the self-hosted model: the Python enums
    list their members in the same order.
    """
    lines: list[str] = []
    for record in module.structs:
        lines.append(f"struct {record.name} {record.size} {record.align} {record.c_name or '-'}")
        for field in record.fields:
            lines.append(f"field {field.name} {field.offset} {field.size} {field.align} {_type_text(field.type)}")
    for function in module.functions:
        lines.append(
            f"function {function.name} {function.value_count} {function.label_count} {_type_text(function.return_type)}"
        )
        for slot in function.params:
            lines.append(f"param {slot.name} {_type_text(slot.type)}")
        for slot in function.locals:
            lines.append(f"local {slot.name} {_type_text(slot.type)}")
        for instruction in function.instructions:
            head = (
                f"ins {list(IRGpuOp).index(instruction.op)} {instruction.result} {instruction.index} {instruction.line} "
                f"{_type_text(instruction.type)} {_numbers(instruction.operands)} {_numbers(instruction.labels)}"
            )
            lines.append(head + (" " + instruction.text if instruction.text else ""))
    for entry in module.entries:
        shape = 0 if entry.dispatch_shape is None else entry.dispatch_shape.value
        x, y, z = entry.workgroup_size
        lines.append(
            f"entry {entry.name} {entry.c_name} {entry.symbol} {list(IRGpuStage).index(entry.stage)} "
            f"{entry.function_index} {entry.uniform_struct or '-'} {shape} {x} {y} {z} {entry.required_features}"
        )
        lines.append("functions " + _numbers(entry.functions))
        lines.append("structs " + _numbers(entry.structs))
        for resource in entry.resources:
            sample = 0 if resource.sample_type is None else list(IRGpuScalar).index(resource.sample_type) + 1
            lines.append(
                f"resource {resource.name} {resource.slot} {resource.kind.value} {resource.access.value} "
                f"{resource.dimension} {sample} {resource.format} {int(resource.element_indexed)} {_type_text(resource.element)}"
            )
        for shared in entry.shared:
            lines.append(f"shared {shared.name} {shared.length} {_type_text(shared.element)}")
    return "\n".join(lines) + "\n"
