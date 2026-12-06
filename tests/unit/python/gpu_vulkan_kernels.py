"""Hand-built modules the Vulkan driver probes run, beside those of
``gpu_spirv_fixtures``.

The SPIR-V fixtures cover the emitter; the entries here exist to give the
driver work whose results a C program can check exactly: a kernel that runs
as long as its uniform says, two sampling kernels (a combined image sampler
and a texture with a separate sampler), and a render pair with vertex
buffers, an instanced placement, a vertex-stage and a pixel-stage uniform
block, one or two color targets and a discard.
"""

from __future__ import annotations

from src.compiler.python.ir.nodes import (
    IRGpuAccess,
    IRGpuDispatchShape,
    IRGpuEntry,
    IRGpuInterfaceField,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuOp,
    IRGpuResourceKind,
    IRGpuStage,
    IRGpuVertexBuffer,
)
from tests.unit.python.gpu_spirv_fixtures import (
    BOOL,
    F32,
    FLOAT2,
    FLOAT4,
    I32,
    MATRIX4,
    U32,
    UINT4,
    GpuFixture,
    GpuFunctionBuilder,
    GpuStructs,
    array,
    buffer_resource,
    compute_entry,
    sampler_resource,
    texture_resource,
    uniform_resource,
)

# The interface hash both stages of the render pair carry.
INTERFACE_HASH = 0x51D3A7E9C4B2F086


def spin_module() -> GpuFixture:
    """``out[i]`` after ``rounds`` steps of ``x = x * 0.5 + 1``: 0 for no
    rounds, 2 once it has converged. Its run time is proportional to
    ``rounds``, which is what a fence timeout needs."""
    structs = GpuStructs()
    block = structs.declare(
        "spin_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("rounds", U32)],
        c_name="spin__gpu__GpuUniforms",
        block=True,
    )
    body = GpuFunctionBuilder("spin")
    index = body.extract(U32, body.input("global_id"), 0)
    body.guard_extent(index, 0)
    value = body.local("value", F32)
    step = body.local("step", U32)
    body.store_local(value, body.f32(0.0))
    body.store_local(step, body.u32(0))
    rounds = body.load(U32, body.ref_uniform(U32, 1))
    body.begin_loop()
    body.begin_if(body.op(IRGpuOp.GE, BOOL, body.load_local(step), rounds))
    body.effect(IRGpuOp.BREAK)
    body.end_if()
    halved = body.op(IRGpuOp.MUL, F32, body.load_local(value), body.f32(0.5))
    body.store_local(value, body.op(IRGpuOp.ADD, F32, halved, body.f32(1.0)))
    body.store_local(step, body.op(IRGpuOp.ADD, U32, body.load_local(step), body.u32(1)))
    body.end_loop()
    body.store(body.ref_buffer(F32, 1, index), body.load_local(value))
    body.ret()
    resources = [
        uniform_resource(block),
        buffer_resource("out", 1, F32, IRGpuAccess.READ_WRITE, indexed=True),
    ]
    entry = compute_entry("spin", 0, structs, block=block.struct_name, resources=resources)
    return GpuFixture(
        "spin",
        IRGpuModule(structs=structs.structs, functions=[body.function], entries=[entry]),
    )


def sampling_module() -> GpuFixture:
    """``out[i]`` is the texel sampled at column ``i``'s centre on the row at
    ``v``, at mip ``level``: once through a combined image sampler
    (``sampleCombined``) and once through a texture and a separate sampler
    (``sampleSeparate``)."""
    structs = GpuStructs()
    functions = []
    entries = []
    for number, (name, separate) in enumerate((("sampleCombined", False), ("sampleSeparate", True))):
        block = structs.declare(
            f"{name}_GpuUniforms",
            [
                ("btrc_dispatch", array(U32, 4)),
                ("width", F32),
                ("v", F32),
                ("level", F32),
            ],
            c_name=f"{name}__gpu__GpuUniforms",
            block=True,
        )
        body = GpuFunctionBuilder(name)
        index = body.extract(U32, body.input("global_id"), 0)
        body.guard_extent(index, 0)
        column = body.op(IRGpuOp.ADD, F32, body.op(IRGpuOp.CONVERT, F32, index), body.f32(0.5))
        u = body.op(IRGpuOp.DIV, F32, column, body.load(F32, body.ref_uniform(F32, 1)))
        uv = body.value(IRGpuOp.CONSTRUCT, FLOAT2, u, body.load(F32, body.ref_uniform(F32, 2)))
        level = body.load(F32, body.ref_uniform(F32, 3))
        texel = body.value(IRGpuOp.TEXTURE_SAMPLE_LEVEL, FLOAT4, uv, level, index=1, text="2")
        body.store(body.ref_buffer(FLOAT4, 3, index), texel)
        body.ret()
        functions.append(body.function)
        if separate:
            images = [
                texture_resource("image", 1, IRGpuResourceKind.TEXTURE),
                sampler_resource("filter", 2),
            ]
        else:
            images = [texture_resource("image", 1, IRGpuResourceKind.SAMPLED_TEXTURE)]
        resources = [
            uniform_resource(block),
            *images,
            buffer_resource("out", 3, FLOAT4, IRGpuAccess.READ_WRITE, indexed=True),
        ]
        entries.append(compute_entry(name, number, structs, block=block.struct_name, resources=resources))
    return GpuFixture(
        "sampling",
        IRGpuModule(structs=structs.structs, functions=functions, entries=entries),
    )


def render_module() -> GpuFixture:
    """``placeQuad`` places a corner (vertex buffer 0) by an instance's
    placement (vertex buffer 1) through the vertex block's ``transform``.
    ``tintQuad`` returns the corner's color times the pixel block's
    ``gain`` plus ``bias[0]``; ``markQuad`` writes the color and the
    instance's ``layer + instance_index`` to two targets and discards a
    fragment whose alpha is below one half."""
    structs = GpuStructs()
    corner_type = structs.declare("Corner", [("position", FLOAT2), ("color", FLOAT4)])
    placement_type = structs.declare("Placement", [("offset", FLOAT2), ("layer", I32)])
    interface = structs.declare("Shaded", [("position", FLOAT4), ("color", FLOAT4), ("layer", I32)])
    targets = structs.declare("Marks", [("color", FLOAT4), ("identifier", UINT4)])
    vertex_block = structs.declare(
        "placeQuad_GpuUniforms",
        [("transform", MATRIX4)],
        c_name="placeQuad__gpu__GpuUniforms",
        block=True,
    )
    pixel_block = structs.declare(
        "tintQuad_GpuUniforms",
        [("btrc_length_bias", U32), ("gain", F32)],
        c_name="tintQuad__gpu__GpuUniforms",
        block=True,
    )

    vertex = GpuFunctionBuilder("placeQuad", interface, (("corner", corner_type), ("placement", placement_type)))
    corner = vertex.param(0)
    placement = vertex.param(1)
    moved = vertex.op(
        IRGpuOp.ADD,
        FLOAT2,
        vertex.extract(FLOAT2, corner, 0),
        vertex.extract(FLOAT2, placement, 0),
    )
    lifted = vertex.value(
        IRGpuOp.CONSTRUCT, FLOAT4, vertex.extract(F32, moved, 0), vertex.extract(F32, moved, 1),
        vertex.f32(0.0), vertex.f32(1.0),
    )  # fmt: skip
    clip = vertex.op(
        IRGpuOp.MAT_MUL,
        FLOAT4,
        vertex.load(MATRIX4, vertex.ref_uniform(MATRIX4, 0)),
        lifted,
    )
    instance = vertex.op(IRGpuOp.CONVERT, I32, vertex.input("instance_index"))
    layer = vertex.op(IRGpuOp.ADD, I32, vertex.extract(I32, placement, 1), instance)
    vertex.ret(vertex.value(IRGpuOp.CONSTRUCT, interface, clip, vertex.extract(FLOAT4, corner, 1), layer))

    tint = GpuFunctionBuilder("tintQuad", FLOAT4, (("shaded", interface),))
    shaded = tint.param(0)
    gain = tint.value(IRGpuOp.SPLAT, FLOAT4, tint.load(F32, tint.ref_uniform(F32, 1)))
    bias = tint.load(FLOAT4, tint.ref_buffer(FLOAT4, 1, tint.i32(0)))
    tint.ret(
        tint.op(
            IRGpuOp.ADD,
            FLOAT4,
            tint.op(IRGpuOp.MUL, FLOAT4, tint.extract(FLOAT4, shaded, 1), gain),
            bias,
        )
    )

    mark = GpuFunctionBuilder("markQuad", targets, (("shaded", interface),))
    shaded = mark.param(0)
    color = mark.extract(FLOAT4, shaded, 1)
    mark.begin_if(mark.op(IRGpuOp.LT, BOOL, mark.extract(F32, color, 3), mark.f32(0.5)))
    mark.effect(IRGpuOp.DISCARD)
    mark.end_if()
    identifier = mark.value(
        IRGpuOp.SPLAT,
        UINT4,
        mark.op(IRGpuOp.CONVERT, U32, mark.extract(I32, shaded, 2)),
    )
    mark.ret(mark.value(IRGpuOp.CONSTRUCT, targets, color, identifier))

    varyings = [
        IRGpuInterfaceField(
            name="position",
            type=FLOAT4,
            role=IRGpuInterfaceRole.POSITION,
            location=0,
            field_index=0,
        ),
        IRGpuInterfaceField(
            name="color",
            type=FLOAT4,
            role=IRGpuInterfaceRole.VARYING,
            location=0,
            field_index=1,
        ),
        IRGpuInterfaceField(
            name="layer",
            type=I32,
            role=IRGpuInterfaceRole.FLAT,
            location=1,
            field_index=2,
        ),
    ]
    attributes = [
        IRGpuInterfaceField(
            name="position",
            type=FLOAT2,
            role=IRGpuInterfaceRole.ATTRIBUTE,
            location=0,
            field_index=0,
            buffer=0,
        ),
        IRGpuInterfaceField(
            name="color",
            type=FLOAT4,
            role=IRGpuInterfaceRole.ATTRIBUTE,
            location=1,
            field_index=1,
            offset=16,
        ),
        IRGpuInterfaceField(
            name="offset",
            type=FLOAT2,
            role=IRGpuInterfaceRole.ATTRIBUTE,
            location=2,
            field_index=0,
            buffer=1,
        ),
        IRGpuInterfaceField(
            name="layer",
            type=I32,
            role=IRGpuInterfaceRole.ATTRIBUTE,
            location=3,
            field_index=1,
            buffer=1,
            offset=8,
        ),
    ]
    every_struct = list(range(len(structs.structs)))
    color_output = IRGpuInterfaceField(name="color", type=FLOAT4, role=IRGpuInterfaceRole.COLOR)
    entries = [
        IRGpuEntry(
            name="placeQuad",
            c_name="placeQuad__gpu",
            symbol="btrc_placeQuad",
            stage=IRGpuStage.VERTEX,
            function_index=0,
            functions=[0],
            structs=every_struct,
            uniform_struct=vertex_block.struct_name,
            resources=[uniform_resource(vertex_block)],
            inputs=attributes,
            outputs=varyings,
            vertex_buffers=[
                IRGpuVertexBuffer(struct_name="Corner", stride=32, per_instance=False),
                IRGpuVertexBuffer(struct_name="Placement", stride=16, per_instance=True),
            ],
            interface_hash=INTERFACE_HASH,
        ),
        IRGpuEntry(
            name="tintQuad",
            c_name="tintQuad__gpu",
            symbol="btrc_tintQuad",
            stage=IRGpuStage.PIXEL,
            function_index=1,
            functions=[1],
            structs=every_struct,
            uniform_struct=pixel_block.struct_name,
            resources=[
                uniform_resource(pixel_block),
                buffer_resource("bias", 1, FLOAT4),
            ],
            inputs=varyings,
            outputs=[color_output],
            interface_hash=INTERFACE_HASH,
        ),
        IRGpuEntry(
            name="markQuad",
            c_name="markQuad__gpu",
            symbol="btrc_markQuad",
            stage=IRGpuStage.PIXEL,
            function_index=2,
            functions=[2],
            structs=every_struct,
            inputs=varyings,
            outputs=[
                color_output,
                IRGpuInterfaceField(
                    name="identifier",
                    type=UINT4,
                    role=IRGpuInterfaceRole.COLOR,
                    location=1,
                    field_index=1,
                ),
            ],
            interface_hash=INTERFACE_HASH,
        ),
    ]
    module = IRGpuModule(
        structs=structs.structs,
        functions=[vertex.function, tint.function, mark.function],
        entries=entries,
    )
    return GpuFixture("render_targets", module)


def indirect_alias_module() -> GpuFixture:
    """WorkgroupPosition kernels for testing aliased indirect-dispatch barriers:
    - ``indirectStamp``: ``data[4 + global_id.x] = data[3] + global_id.x`` (ReadWriteBuffer).
    - ``indirectRead``: ``out[global_id.x] = args[3] + global_id.x * 2`` (ReadBuffer + ReadWriteBuffer).
    - ``indirectSeed``: thread 0 writes ``(groups, 1, 1, tag)`` into ``args[0..3]``.
    """
    structs = GpuStructs()
    stamp_block = structs.declare(
        "indirectStamp_GpuUniforms",
        [("btrc_dispatch", array(U32, 4))],
        c_name="indirectStamp__gpu__GpuUniforms",
        block=True,
    )
    read_block = structs.declare(
        "indirectRead_GpuUniforms",
        [("btrc_dispatch", array(U32, 4))],
        c_name="indirectRead__gpu__GpuUniforms",
        block=True,
    )
    seed_block = structs.declare(
        "indirectSeed_GpuUniforms",
        [("btrc_dispatch", array(U32, 4)), ("groups", U32), ("tag", U32)],
        c_name="indirectSeed__gpu__GpuUniforms",
        block=True,
    )

    stamp = GpuFunctionBuilder("indirectStamp")
    gid = stamp.extract(U32, stamp.input("global_id"), 0)
    tag = stamp.load(U32, stamp.ref_buffer(U32, 1, stamp.u32(3)))
    dst = stamp.op(IRGpuOp.ADD, U32, gid, stamp.u32(4))
    stamp.store(stamp.ref_buffer(U32, 1, dst), stamp.op(IRGpuOp.ADD, U32, tag, gid))
    stamp.ret()

    read = GpuFunctionBuilder("indirectRead")
    rgid = read.extract(U32, read.input("global_id"), 0)
    rtag = read.load(U32, read.ref_buffer(U32, 1, read.u32(3)))
    scaled = read.op(IRGpuOp.MUL, U32, rgid, read.u32(2))
    read.store(read.ref_buffer(U32, 2, rgid), read.op(IRGpuOp.ADD, U32, rtag, scaled))
    read.ret()

    seed = GpuFunctionBuilder("indirectSeed")
    sgid = seed.extract(U32, seed.input("global_id"), 0)
    seed.begin_if(seed.op(IRGpuOp.EQ, BOOL, sgid, seed.u32(0)))
    seed.store(seed.ref_buffer(U32, 1, seed.u32(0)), seed.load(U32, seed.ref_uniform(U32, 1)))
    seed.store(seed.ref_buffer(U32, 1, seed.u32(1)), seed.u32(1))
    seed.store(seed.ref_buffer(U32, 1, seed.u32(2)), seed.u32(1))
    seed.store(seed.ref_buffer(U32, 1, seed.u32(3)), seed.load(U32, seed.ref_uniform(U32, 2)))
    seed.end_if()
    seed.ret()

    entries = [
        compute_entry(
            "indirectStamp",
            0,
            structs,
            block=stamp_block.struct_name,
            resources=[
                uniform_resource(stamp_block),
                buffer_resource("data", 1, U32, IRGpuAccess.READ_WRITE),
            ],
            shape=IRGpuDispatchShape.GROUPS,
            workgroup=(4, 1, 1),
        ),
        compute_entry(
            "indirectRead",
            1,
            structs,
            block=read_block.struct_name,
            resources=[
                uniform_resource(read_block),
                buffer_resource("args", 1, U32, IRGpuAccess.READ),
                buffer_resource("out", 2, U32, IRGpuAccess.READ_WRITE),
            ],
            shape=IRGpuDispatchShape.GROUPS,
            workgroup=(4, 1, 1),
        ),
        compute_entry(
            "indirectSeed",
            2,
            structs,
            block=seed_block.struct_name,
            resources=[
                uniform_resource(seed_block),
                buffer_resource("args", 1, U32, IRGpuAccess.READ_WRITE),
            ],
            shape=IRGpuDispatchShape.GROUPS,
            workgroup=(1, 1, 1),
        ),
    ]
    return GpuFixture(
        "indirect_alias",
        IRGpuModule(structs=structs.structs, functions=[stamp.function, read.function, seed.function], entries=entries),
    )


def kernels() -> list[GpuFixture]:
    return [spin_module(), sampling_module(), render_module(), indirect_alias_module()]
