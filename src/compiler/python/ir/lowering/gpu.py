"""Stage 4 GPU lowering: typed GPU trees to ``IRGpuModule``.

``GpuModuleBuilder`` turns the ``GpuProgram`` Stage 3 typed into one
``IRGpuModule``: flat instruction lists with structured regions, explicit
local slots, and every guard, lazy operator and context member already
lowered (docs/design/gpu-native.md, sections 2.9 and 3). ``GpuLowerer``
attaches that module to the C translation unit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from src.compiler.python.analyzer.gpu import (
    GpuCallTypes,
    GpuEntryInfo,
    GpuFunctionInfo,
    GpuLiterals,
    GpuNode,
    GpuParameter,
    GpuProgram,
    GpuStructInfo,
    GpuStructLayout,
    GpuTypedCallPlan,
    GpuTypedCalls,
)
from src.compiler.python.gpu.catalog import GpuCatalog, GpuType
from src.compiler.python.ir.nodes import (
    CType,
    IRAddressOf,
    IRCall,
    IRCast,
    IRCommaExpr,
    IRCompoundLiteral,
    IRDesignation,
    IRExpr,
    IRFieldAccess,
    IRGpuAccess,
    IRGpuDescriptor,
    IRGpuDispatchShape,
    IRGpuEntry,
    IRGpuField,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuInterfaceField,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuModuleRenderer,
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
    IRGpuVertexBuffer,
    IRInclude,
    IRInitializerList,
    IRLiteral,
    IRStaticAssert,
    IRStructDef,
    IRStructField,
    IRVar,
)
from src.compiler.python.ir.verifier import GpuModuleVerifier
from src.compiler.python.syntax.ast.generated import FieldAccessExpr, Identifier

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalyzedProgram
    from src.compiler.python.frontend.sources import CompilationGroups, SourceMap

    from .ownership import CleanupScopeState
    from .session import LoweringSession
    from .types import CTypeLowerer


@dataclass
class GpuPlace:
    """Storage an access path denotes, before its reference is emitted.

    Index operands are already evaluated; the reference instructions are
    emitted where the storage is read or written, inside the guard's region
    when ``condition`` names one.
    """

    root: IRGpuOp
    root_index: int
    root_type: GpuType
    root_operand: int = 0
    # (opcode, field or component number, index value, type of the step's storage)
    steps: list[tuple[IRGpuOp, int, int, GpuType]] = field(default_factory=list)
    type: GpuType = GpuType.VOID
    # A bool value that is true when every guarded index is in range; 0 when unguarded.
    condition: int = 0


@dataclass
class GpuControl:
    """An open loop or switch that a ``break`` or ``continue`` targets."""

    kind: str
    instruction: IRGpuInstruction
    # A "for" loop's update block or a "dowhile" loop's condition, lowered
    # again before every ``continue``.
    step: GpuNode | None = None
    left: bool = False


class GpuFunctionBuilder:
    """Lower one typed function to an ``IRGpuFunction``."""

    _BINARY: ClassVar[dict[str, IRGpuOp]] = {
        "add": IRGpuOp.ADD,
        "sub": IRGpuOp.SUB,
        "mul": IRGpuOp.MUL,
        "div": IRGpuOp.DIV,
        "rem": IRGpuOp.REM,
        "bitand": IRGpuOp.BIT_AND,
        "bitor": IRGpuOp.BIT_OR,
        "bitxor": IRGpuOp.BIT_XOR,
        "shl": IRGpuOp.SHL,
        "shr": IRGpuOp.SHR,
    }
    _COMPARE: ClassVar[dict[str, IRGpuOp]] = {
        "eq": IRGpuOp.EQ,
        "ne": IRGpuOp.NE,
        "lt": IRGpuOp.LT,
        "le": IRGpuOp.LE,
        "gt": IRGpuOp.GT,
        "ge": IRGpuOp.GE,
    }
    _UNARY: ClassVar[dict[str, IRGpuOp]] = {"neg": IRGpuOp.NEG, "not": IRGpuOp.NOT, "bitnot": IRGpuOp.BIT_NOT}
    _STORAGE_OPS: ClassVar[frozenset[str]] = frozenset({"local", "param", "uniform", "buffer", "shared"})
    _PATH_OPS: ClassVar[frozenset[str]] = frozenset({"field", "index", "component"})
    _EFFECT_OPS: ClassVar[frozenset[str]] = frozenset(
        {"assign", "compound", "incdec", "call", "atomic", "discard", "barrier"}
    )
    _TEXTURE_SIZE_MEMBERS: ClassVar[dict[str, int]] = {"width": 0, "height": 1, "layers": 2, "depth": 2}
    _CONTEXT_INPUTS: ClassVar[dict[str, str]] = {
        "globalIndex": "global_id",
        "localIndex": "local_id",
        "groupIndex": "group_id",
        "vertexIndex": "vertex_index",
        "instanceIndex": "instance_index",
    }

    def __init__(
        self, module: GpuModuleBuilder, info: GpuFunctionInfo, entry: GpuEntryInfo | None, taken: set[str]
    ) -> None:
        self.module = module
        self.info = info
        self.entry = entry
        self.unchecked = module.unchecked
        self.function = IRGpuFunction(name=info.name, return_type=module.ir_type(info.return_type))
        self.taken = set(taken)
        self.value_types: dict[int, GpuType] = {}
        self.local_types: list[GpuType] = []
        self.locals: dict[int, int] = {}
        self.param_locals: dict[int, int] = {}
        self.control: list[GpuControl] = []
        self.current: list[int] = []
        self.temporaries = 0

    # ---- emission ------------------------------------------------------

    def emit(
        self,
        op: IRGpuOp,
        gpu_type: GpuType | None = None,
        operands: tuple[int, ...] | list[int] = (),
        *,
        index: int = -1,
        text: str = "",
        labels: tuple[int, ...] = (),
        line: int = 0,
        result: bool = True,
    ) -> int:
        """Append one instruction; return the value it defines, or 0."""
        instruction = IRGpuInstruction(
            op=op,
            type=None if gpu_type is None else self.module.ir_type(gpu_type),
            operands=list(operands),
            index=index,
            text=text,
            labels=list(labels),
            line=self.module.source_line(line),
        )
        if result:
            self.function.value_count += 1
            instruction.result = self.function.value_count
            self.value_types[instruction.result] = gpu_type
        self.function.instructions.append(instruction)
        return instruction.result

    def mark(self, op: IRGpuOp, *, operands=(), index: int = -1, text: str = "", labels=(), line: int = 0):
        """Append an instruction that defines no value and return it."""
        self.emit(op, None, operands, index=index, text=text, labels=labels, line=line, result=False)
        return self.function.instructions[-1]

    def label(self) -> int:
        self.function.label_count += 1
        return self.function.label_count

    def unique(self, name: str) -> str:
        while name in self.taken:
            name += "_"
        self.taken.add(name)
        return name

    def add_local(self, name: str, gpu_type: GpuType) -> int:
        self.function.locals.append(IRGpuSlot(name=self.unique(name), type=self.module.ir_type(gpu_type)))
        self.local_types.append(gpu_type)
        return len(self.function.locals) - 1

    def temporary(self, gpu_type: GpuType) -> int:
        """A compiler-made local; ``btrc_`` names are closed to source code."""
        self.temporaries += 1
        return self.add_local(f"btrc_t{self.temporaries}", gpu_type)

    def constant(self, gpu_type: GpuType, text: str) -> int:
        return self.emit(IRGpuOp.CONST, gpu_type, text=text)

    def integer(self, gpu_type: GpuType, value: int) -> int:
        """An integer constant of a scalar type, splatted for a vector type."""
        scalar = gpu_type.component if gpu_type.is_vector else gpu_type
        constant = self.constant(scalar, GpuLiterals.integer_text(value, scalar.scalar))
        return self.emit(IRGpuOp.SPLAT, gpu_type, [constant]) if gpu_type.is_vector else constant

    def local_reference(self, local: int) -> int:
        return self.emit(IRGpuOp.REF_LOCAL, self.local_types[local], index=local)

    def store_local(self, local: int, value: int) -> None:
        self.mark(IRGpuOp.STORE, operands=[self.local_reference(local), value])

    def load_local(self, local: int) -> int:
        return self.emit(IRGpuOp.LOAD, self.local_types[local], [self.local_reference(local)])

    def open_if(self, condition: int, *, with_else: bool, line: int = 0) -> IRGpuInstruction:
        """Open an ``if`` region; its ``index`` is set when it closes."""
        then_label = self.label()
        else_label = self.label() if with_else else 0
        merge = self.label()
        labels = (then_label, else_label if with_else else merge, merge)
        return self.mark(IRGpuOp.IF, operands=[condition], index=1, labels=labels, line=line)

    def zero(self, gpu_type: GpuType) -> int:
        """The zero of a type: what a guarded read yields outside its extent."""
        if gpu_type.kind in ("scalar", "atomic"):
            scalar = GpuType.scalar_of(gpu_type.scalar)
            if scalar == GpuType.BOOL:
                return self.constant(scalar, "false")
            if scalar.scalar in ("f32", "f16", "bf16"):
                zero = self.constant(GpuType.FLOAT, GpuLiterals.float_text(0.0))
                return zero if scalar == GpuType.FLOAT else self.emit(IRGpuOp.CONVERT, scalar, [zero])
            return self.constant(scalar, GpuLiterals.integer_text(0, scalar.scalar))
        if gpu_type.is_vector:
            return self.emit(IRGpuOp.SPLAT, gpu_type, [self.zero(gpu_type.component)])
        if gpu_type.is_matrix:
            columns = [self.zero(gpu_type.column) for _ in range(gpu_type.columns)]
            return self.emit(IRGpuOp.CONSTRUCT, gpu_type, columns)
        if gpu_type.kind == "array":
            return self.emit(IRGpuOp.CONSTRUCT, gpu_type, [self.zero(gpu_type.element) for _ in range(gpu_type.length)])
        members = self.module.struct_info(gpu_type.struct_name).fields
        return self.emit(IRGpuOp.CONSTRUCT, gpu_type, [self.zero(member.type) for member in members])

    def guarded_emit(
        self,
        condition: int,
        op: IRGpuOp,
        gpu_type: GpuType,
        operands: tuple[int, ...] | list[int] = (),
        *,
        place: GpuPlace | None = None,
        index: int = -1,
        text: str = "",
        line: int = 0,
    ) -> int:
        """Emit one value-producing instruction only where ``condition`` holds; elsewhere yield zero."""
        if not condition:
            args = [self.reference(place), *operands] if place is not None else operands
            return self.emit(op, gpu_type, args, index=index, text=text, line=line)
        result = self.temporary(gpu_type)
        self.open_if(condition, with_else=True)
        args = [self.reference(place), *operands] if place is not None else operands
        self.store_local(result, self.emit(op, gpu_type, args, index=index, text=text, line=line))
        self.mark(IRGpuOp.ELSE)
        self.store_local(result, self.zero(gpu_type))
        self.mark(IRGpuOp.END_IF)
        return self.load_local(result)

    def guarded_mark(
        self,
        condition: int,
        op: IRGpuOp,
        *,
        operands: tuple[int, ...] | list[int] = (),
        place: GpuPlace | None = None,
        index: int = -1,
        text: str = "",
        line: int = 0,
    ) -> None:
        """Emit one effect-only instruction only where ``condition`` holds."""
        if not condition:
            args = [self.reference(place), *operands] if place is not None else operands
            self.mark(op, operands=args, index=index, text=text, line=line)
            return
        self.open_if(condition, with_else=False)
        args = [self.reference(place), *operands] if place is not None else operands
        self.mark(op, operands=args, index=index, text=text, line=line)
        self.mark(IRGpuOp.END_IF)

    def in_range(self, index: int, extent: int) -> int:
        """Whether an index, read as unsigned, lies below a u32 extent."""
        if self.value_types[index] != GpuType.UINT:
            index = self.emit(IRGpuOp.BITCAST, GpuType.UINT, [index])
        return self.emit(IRGpuOp.LT, GpuType.BOOL, [index, extent])

    def both(self, first: int, second: int) -> int:
        if not first:
            return second
        if not second:
            return first
        return self.emit(IRGpuOp.LOGICAL_AND, GpuType.BOOL, [first, second])

    # ---- function ------------------------------------------------------

    def build(self) -> IRGpuFunction:
        info = self.info
        for name, gpu_type in info.params:
            self.function.params.append(IRGpuSlot(name=self.unique(name), type=self.module.ir_type(gpu_type)))
        for index, (name, gpu_type) in enumerate(info.locals):
            self.locals[index] = self.add_local(name, gpu_type)
        for index in sorted(info.written_params):
            name, gpu_type = info.params[index]
            self.param_locals[index] = self.add_local(name, gpu_type)
            self.store_local(self.param_locals[index], self.emit(IRGpuOp.PARAM, gpu_type, index=index))
        if self.entry is not None and self.entry.stage == "compute":
            self.dispatch_guard()
        self.statement(info.body)
        return self.function

    def dispatch_guard(self) -> None:
        """Return at once from an invocation outside the dispatched extent (section 2.7)."""
        if self.entry.context not in ("ElementIndex", "PixelCoordinate"):
            return
        position = self.emit(IRGpuOp.INPUT, GpuType.vector_of("u32", 3), text="global_id")
        outside = 0
        for axis in range(1 if self.entry.context == "ElementIndex" else 2):
            component = self.emit(IRGpuOp.EXTRACT, GpuType.UINT, [position], index=axis)
            beyond = self.emit(IRGpuOp.GE, GpuType.BOOL, [component, self.dispatch_extent(axis)])
            outside = beyond if not outside else self.emit(IRGpuOp.LOGICAL_OR, GpuType.BOOL, [outside, beyond])
        self.open_if(outside, with_else=False)
        self.mark(IRGpuOp.RETURN)
        self.mark(IRGpuOp.END_IF)

    def dispatch_extent(self, axis: int) -> int:
        """One word of the dispatch header that starts a compute uniform block."""
        header = GpuType.array_of(GpuType.UINT, 4)
        block = self.emit(IRGpuOp.REF_UNIFORM, header, index=0)
        word = self.emit(
            IRGpuOp.REF_INDEX, GpuType.UINT, [block, self.constant(GpuType.INT, GpuLiterals.integer_text(axis, "i32"))]
        )
        return self.emit(IRGpuOp.LOAD, GpuType.UINT, [word])

    # ---- statements ----------------------------------------------------

    def statement(self, node: GpuNode) -> bool:
        """Lower one statement; return whether control runs past it."""
        op = node.op
        if op in ("block", "case"):
            # What follows a statement that cannot complete is unreachable and is not lowered.
            return all(self.statement(child) for child in node.children)
        if op == "var":
            if node.children:
                self.store_local(self.locals[node.index], self.value(node.children[0]))
            return True
        if op == "expr":
            return self.effect(node.children[0])
        if op == "if":
            return self.if_statement(node)
        if op in ("while", "dowhile", "for"):
            return self.loop(node)
        if op == "switch":
            return self.switch(node)
        if op == "break":
            target = next(control for control in reversed(self.control) if (control.kind == "switch") == node.flag)
            target.left = True
            self.mark(IRGpuOp.SWITCH_BREAK if node.flag else IRGpuOp.BREAK, line=node.line)
            return False
        if op == "continue":
            loop = next(control for control in reversed(self.control) if control.kind != "switch")
            if self.loop_step(loop):
                self.mark(IRGpuOp.CONTINUE, line=node.line)
            return False
        if op == "return":
            operands = [self.value(node.children[0])] if node.children else []
            self.mark(IRGpuOp.RETURN, operands=operands, line=node.line)
            return False
        raise ValueError(f"GPU lowering met an unknown statement '{op}'")

    def effect(self, node: GpuNode) -> bool:
        """Lower an expression statement; return whether control runs past it."""
        if node.op == "none":
            return True
        if node.op == "discard":
            self.mark(IRGpuOp.DISCARD, line=node.line)
            return False
        if node.op == "barrier":
            self.mark(IRGpuOp.BARRIER, line=node.line)
            return True
        self.value(node)
        return True

    def if_statement(self, node: GpuNode) -> bool:
        condition = self.value(node.children[0])
        with_else = len(node.children) == 3
        opener = self.open_if(condition, with_else=with_else, line=node.line)
        reaches = self.statement(node.children[1])
        if with_else:
            self.mark(IRGpuOp.ELSE)
            reaches = self.statement(node.children[2]) or reaches
        else:
            reaches = True
        self.mark(IRGpuOp.END_IF)
        opener.index = 1 if reaches else 0
        return reaches

    def leave_unless(self, condition_node: GpuNode, loop: GpuControl) -> bool:
        """``if !condition { break }``; return whether control can stay in the loop."""
        if condition_node.op == "none" or (condition_node.op == "const" and condition_node.text == "true"):
            return True
        condition = self.value(condition_node)
        stop = self.emit(IRGpuOp.NOT, GpuType.BOOL, [condition])
        self.open_if(stop, with_else=False, line=condition_node.line)
        self.mark(IRGpuOp.BREAK)
        self.mark(IRGpuOp.END_IF)
        loop.left = True
        return not (condition_node.op == "const" and condition_node.text == "false")

    def loop_step(self, loop: GpuControl) -> bool:
        """What runs between a loop body and its next iteration; false when it always leaves."""
        if loop.kind == "for":
            return self.statement(loop.step)
        if loop.kind == "dowhile":
            return self.leave_unless(loop.step, loop)
        return True

    def loop(self, node: GpuNode) -> bool:
        if node.op == "for":
            if not self.statement(node.children[0]):
                return False
            condition, step, body = node.children[1], node.children[2], node.children[3]
        elif node.op == "while":
            condition, step, body = node.children[0], None, node.children[1]
        else:
            condition, step, body = None, node.children[1], node.children[0]
        labels = (self.label(), self.label(), self.label(), self.label())
        opener = self.mark(IRGpuOp.LOOP, index=1, labels=labels, line=node.line)
        loop = GpuControl(node.op, opener, step)
        self.control.append(loop)
        stays = True if condition is None else self.leave_unless(condition, loop)
        if stays and self.statement(body):
            self.loop_step(loop)
        self.control.pop()
        self.mark(IRGpuOp.END_LOOP)
        opener.index = 1 if loop.left else 0
        return loop.left

    def switch(self, node: GpuNode) -> bool:
        selector = self.value(node.children[0])
        opener = self.mark(IRGpuOp.SWITCH, operands=[selector], index=1, labels=(self.label(),), line=node.line)
        control = GpuControl("switch", opener)
        self.control.append(control)
        for case in node.children[1:]:
            if case.text == "default":
                self.mark(IRGpuOp.DEFAULT, labels=(self.label(),), line=case.line)
            else:
                self.mark(IRGpuOp.CASE, text=case.text, labels=(self.label(),), line=case.line)
            if self.statement(case):
                # A case that runs off its end leaves the switch.
                control.left = True
                self.mark(IRGpuOp.SWITCH_BREAK)
        self.control.pop()
        self.mark(IRGpuOp.END_SWITCH)
        opener.index = 1 if control.left else 0
        return control.left

    # ---- storage -------------------------------------------------------

    def is_storage(self, node: GpuNode) -> bool:
        """Whether an access path is rooted in storage rather than in a value."""
        while node.op in self._PATH_OPS:
            node = node.children[0]
        if node.op == "param":
            return node.index in self.param_locals
        return node.op in self._STORAGE_OPS

    def place(self, node: GpuNode) -> GpuPlace:
        op = node.op
        if op == "local":
            return GpuPlace(IRGpuOp.REF_LOCAL, self.locals[node.index], node.type, type=node.type)
        if op == "param":
            return GpuPlace(IRGpuOp.REF_LOCAL, self.param_locals[node.index], node.type, type=node.type)
        if op == "uniform":
            parameter = self.entry.params[node.index]
            stored = GpuType.UINT if node.type == GpuType.BOOL else node.type
            return GpuPlace(IRGpuOp.REF_UNIFORM, parameter.uniform_field, stored, type=stored)
        if op in ("buffer", "shared"):
            parameter = self.entry.params[node.index]
            position = self.value(node.children[0])
            condition = 0
            if node.flag and not self.unchecked:
                extent = (
                    self.buffer_length(parameter) if op == "buffer" else self.integer(GpuType.UINT, parameter.length)
                )
                condition = self.in_range(position, extent)
            if op == "buffer":
                return GpuPlace(
                    IRGpuOp.REF_BUFFER, parameter.slot, node.type, position, type=node.type, condition=condition
                )
            return GpuPlace(
                IRGpuOp.REF_SHARED, parameter.shared_index, node.type, position, type=node.type, condition=condition
            )
        base = self.place(node.children[0])
        if op == "field":
            base.steps.append((IRGpuOp.REF_FIELD, node.index, 0, node.type))
        elif op == "component":
            base.steps.append((IRGpuOp.REF_COMPONENT, node.index, 0, node.type))
        else:
            position = self.value(node.children[1])
            if node.flag and not self.unchecked:
                in_range = self.in_range(position, self.integer(GpuType.UINT, node.extra))
                base.condition = self.both(base.condition, in_range)
            base.steps.append((IRGpuOp.REF_INDEX, -1, position, node.type))
        base.type = node.type
        return base

    def buffer_length(self, parameter: GpuParameter) -> int:
        """A buffer's bound element count, read from the uniform block."""
        word = self.emit(IRGpuOp.REF_UNIFORM, GpuType.UINT, index=parameter.length_field)
        return self.emit(IRGpuOp.LOAD, GpuType.UINT, [word])

    def reference(self, place: GpuPlace) -> int:
        """Emit the reference instructions of a place; each is typed as the storage it denotes."""
        operands = [place.root_operand] if place.root in (IRGpuOp.REF_BUFFER, IRGpuOp.REF_SHARED) else []
        reference = self.emit(place.root, place.root_type, operands, index=place.root_index)
        for op, number, position, gpu_type in place.steps:
            if op == IRGpuOp.REF_INDEX:
                reference = self.emit(op, gpu_type, [reference, position])
            else:
                reference = self.emit(op, gpu_type, [reference], index=number)
        return reference

    def read(self, place: GpuPlace) -> int:
        return self.guarded_emit(place.condition, IRGpuOp.LOAD, place.type, place=place)

    def write(self, place: GpuPlace, value: int) -> None:
        self.guarded_mark(place.condition, IRGpuOp.STORE, operands=[value], place=place)

    # ---- expressions ---------------------------------------------------

    def value(self, node: GpuNode) -> int:
        """Lower an expression; return its value, or 0 when it has none."""
        op = node.op
        line = node.line
        if op == "specialization":
            parameter = self.entry.params[node.index]
            return self.emit(IRGpuOp.SPECIALIZATION, node.type, index=parameter.specialization_index, line=line)
        if op == "const":
            return self.emit(IRGpuOp.CONST, node.type, text=node.text, line=line)
        if op == "load":
            return self.current[-1]
        if op in self._STORAGE_OPS or op in self._PATH_OPS:
            return self.access(node)
        if op == "swizzle":
            return self.emit(IRGpuOp.SWIZZLE, node.type, [self.value(node.children[0])], text=node.text, line=line)
        if op == "unary":
            return self.emit(self._UNARY[node.text], node.type, [self.value(node.children[0])], line=line)
        if op == "binary":
            return self.binary(node)
        if op == "compare":
            operands = [self.value(node.children[0]), self.value(node.children[1])]
            return self.emit(self._COMPARE[node.text], GpuType.BOOL, operands, line=line)
        if op == "matmul":
            operands = [self.value(node.children[0]), self.value(node.children[1])]
            return self.emit(IRGpuOp.MAT_MUL, node.type, operands, line=line)
        if op in ("and", "or"):
            return self.lazy(node)
        if op == "ternary":
            return self.ternary(node)
        if op in ("convert", "bitcast"):
            opcode = IRGpuOp.BITCAST if op == "bitcast" else IRGpuOp.CONVERT
            return self.emit(opcode, node.type, [self.value(node.children[0])], line=line)
        if op == "splat":
            return self.emit(IRGpuOp.SPLAT, node.type, [self.value(node.children[0])], line=line)
        if op == "construct":
            return self.emit(IRGpuOp.CONSTRUCT, node.type, [self.value(child) for child in node.children], line=line)
        if op == "concat":
            return self.concat(node)
        if op == "diagonal":
            return self.diagonal(node)
        if op == "resize":
            return self.resize(node)
        if op == "scale":
            return self.scale(node)
        if op == "comma":
            for child in node.children[:-1]:
                self.effect(child)
            return self.value(node.children[-1])
        if op == "assign":
            place = self.place(node.children[0])
            value = self.value(node.children[1])
            self.write(place, value)
            return value
        if op == "compound":
            place = self.place(node.children[0])
            self.current.append(self.read(place))
            value = self.value(node.children[1])
            self.current.pop()
            self.write(place, value)
            return value
        if op == "incdec":
            place = self.place(node.children[0])
            before = self.read(place)
            if node.type == GpuType.FLOAT:
                one = self.constant(node.type, GpuLiterals.float_text(1.0))
            else:
                one = self.integer(node.type, 1)
            after = self.emit(self._BINARY[node.text], node.type, [before, one], line=line)
            self.write(place, after)
            return after if node.flag else before
        if op == "call":
            operands = [self.value(child) for child in node.children]
            callee = self.module.function_index[node.text]
            if node.type.is_void:
                self.mark(IRGpuOp.CALL, operands=operands, index=callee, line=line)
                return 0
            return self.emit(IRGpuOp.CALL, node.type, operands, index=callee, line=line)
        if op == "builtin":
            operands = [self.value(child) for child in node.children]
            return self.emit(IRGpuOp.BUILTIN, node.type, operands, text=node.text, line=line)
        if op == "context":
            return self.context(node)
        if op == "length":
            count = self.buffer_length(self.entry.params[node.index])
            return self.emit(IRGpuOp.CONVERT, GpuType.INT, [count], line=line)
        if op == "texture.size":
            size = self.texture_size(self.entry.params[node.index])
            return self.emit(
                IRGpuOp.EXTRACT, GpuType.INT, [size], index=self._TEXTURE_SIZE_MEMBERS[node.text], line=line
            )
        if op == "texture":
            return self.texture(node)
        if op == "atomic":
            return self.atomic(node)
        raise ValueError(f"GPU lowering met an unknown expression '{op}'")

    def access(self, node: GpuNode) -> int:
        """Read a local, parameter, uniform, element, field or component."""
        op = node.op
        if self.is_storage(node):
            value = self.read(self.place(node))
            if op == "uniform" and node.type == GpuType.BOOL:
                # A bool uniform travels as a uint (section 2.8).
                value = self.emit(IRGpuOp.NE, GpuType.BOOL, [value, self.integer(GpuType.UINT, 0)], line=node.line)
            return value
        if op == "param":
            return self.emit(IRGpuOp.PARAM, node.type, index=node.index, line=node.line)
        whole = self.value(node.children[0])
        if op in ("field", "component"):
            return self.emit(IRGpuOp.EXTRACT, node.type, [whole], index=node.index, line=node.line)
        position_node = node.children[1]
        if position_node.op == "const":
            position = GpuLiterals.integer_value(position_node.text)
            return self.emit(IRGpuOp.EXTRACT, node.type, [whole], index=position, line=node.line)
        # A value indexed by a run-time index is held in a local first.
        holder = self.temporary(node.children[0].type)
        self.store_local(holder, whole)
        place = GpuPlace(IRGpuOp.REF_LOCAL, holder, node.children[0].type, type=node.type)
        position = self.value(position_node)
        if node.flag and not self.unchecked:
            place.condition = self.in_range(position, self.integer(GpuType.UINT, node.extra))
        place.steps.append((IRGpuOp.REF_INDEX, -1, position, node.type))
        return self.read(place)

    def binary(self, node: GpuNode) -> int:
        left = self.value(node.children[0])
        right = self.value(node.children[1])
        op = node.text
        if op in ("div", "rem") and node.type.is_integer:
            return self.integer_divide(op, left, right, node)
        if op in ("shl", "shr"):
            bits = 64 if node.type.scalar in ("i64", "u64") else 32
            count = self.constant_operand(node.children[1])
            if count is None or not 0 <= count < bits:
                # A shift count is taken modulo the operand's width.
                right = self.emit(IRGpuOp.BIT_AND, node.type, [right, self.integer(node.type, bits - 1)])
        return self.emit(self._BINARY[op], node.type, [left, right], line=node.line)

    @staticmethod
    def constant_operand(node: GpuNode) -> int | None:
        """The value of a literal operand, or of a splat of one."""
        if node.op == "splat":
            node = node.children[0]
        if node.op == "const" and node.type.is_integer:
            return GpuLiterals.integer_value(node.text)
        return None

    def integer_divide(self, op: str, left: int, right: int, node: GpuNode) -> int:
        """Integer ``/`` and ``%``: a zero divisor yields 0 and the one overflow wraps."""
        gpu_type = node.type
        signed = gpu_type.scalar in ("i32", "i64")
        divisor = self.constant_operand(node.children[1])
        if divisor is not None and divisor != 0 and not (signed and divisor == -1):
            return self.emit(self._BINARY[op], gpu_type, [left, right], line=node.line)
        if gpu_type.is_vector:
            # Guards are per component and the IR has no vectors of bool.
            scalar = gpu_type.component
            parts = []
            for component in range(gpu_type.rows):
                dividend = self.emit(IRGpuOp.EXTRACT, scalar, [left], index=component)
                by = self.emit(IRGpuOp.EXTRACT, scalar, [right], index=component)
                parts.append(self.guarded_divide(op, dividend, by, scalar, signed, node.line))
            return self.emit(IRGpuOp.CONSTRUCT, gpu_type, parts, line=node.line)
        return self.guarded_divide(op, left, right, gpu_type, signed, node.line)

    def guarded_divide(self, op: str, left: int, right: int, scalar: GpuType, signed: bool, line: int) -> int:
        zero = self.integer(scalar, 0)
        by_zero = self.emit(IRGpuOp.EQ, GpuType.BOOL, [right, zero])
        unsafe = by_zero
        if signed:
            lowest = self.integer(scalar, -(1 << (63 if scalar.scalar == "i64" else 31)))
            is_lowest = self.emit(IRGpuOp.EQ, GpuType.BOOL, [left, lowest])
            by_minus_one = self.emit(IRGpuOp.EQ, GpuType.BOOL, [right, self.integer(scalar, -1)])
            overflows = self.emit(IRGpuOp.LOGICAL_AND, GpuType.BOOL, [is_lowest, by_minus_one])
            unsafe = self.emit(IRGpuOp.LOGICAL_OR, GpuType.BOOL, [by_zero, overflows])
        # Dividing by 1 instead gives the defined result of the overflow
        # case for both operators and of a zero divisor for the remainder.
        safe = self.emit(IRGpuOp.SELECT, scalar, [unsafe, self.integer(scalar, 1), right])
        result = self.emit(self._BINARY[op], scalar, [left, safe], line=line)
        if op == "div":
            result = self.emit(IRGpuOp.SELECT, scalar, [by_zero, zero, result])
        return result

    def has_effects(self, node: GpuNode) -> bool:
        """Whether evaluating a node writes something, calls, or runs a guarded access."""
        if node.op in self._EFFECT_OPS or (node.op == "texture" and node.text == "store"):
            return True
        if not self.unchecked and ((node.op in ("buffer", "shared", "index") and node.flag) or node.op == "texture"):
            return True
        return any(self.has_effects(child) for child in node.children)

    def lazy(self, node: GpuNode) -> int:
        """``&&`` and ``||``: an ``if`` region when the right operand must not always run."""
        left = self.value(node.children[0])
        if not self.has_effects(node.children[1]):
            op = IRGpuOp.LOGICAL_AND if node.op == "and" else IRGpuOp.LOGICAL_OR
            return self.emit(op, GpuType.BOOL, [left, self.value(node.children[1])], line=node.line)
        result = self.temporary(GpuType.BOOL)
        self.store_local(result, left)
        decides = left if node.op == "and" else self.emit(IRGpuOp.NOT, GpuType.BOOL, [left])
        self.open_if(decides, with_else=False, line=node.line)
        self.store_local(result, self.value(node.children[1]))
        self.mark(IRGpuOp.END_IF)
        return self.load_local(result)

    def ternary(self, node: GpuNode) -> int:
        condition = self.value(node.children[0])
        selectable = node.type.kind in ("scalar", "vector")
        if selectable and not self.has_effects(node.children[1]) and not self.has_effects(node.children[2]):
            operands = [condition, self.value(node.children[1]), self.value(node.children[2])]
            return self.emit(IRGpuOp.SELECT, node.type, operands, line=node.line)
        result = self.temporary(node.type)
        self.open_if(condition, with_else=True, line=node.line)
        self.store_local(result, self.value(node.children[1]))
        self.mark(IRGpuOp.ELSE)
        self.store_local(result, self.value(node.children[2]))
        self.mark(IRGpuOp.END_IF)
        return self.load_local(result)

    def concat(self, node: GpuNode) -> int:
        component = node.type.component
        parts = []
        for child in node.children:
            piece = self.value(child)
            if child.type.is_vector:
                parts.extend(
                    self.emit(IRGpuOp.EXTRACT, component, [piece], index=number) for number in range(child.type.rows)
                )
            else:
                parts.append(piece)
        return self.emit(IRGpuOp.CONSTRUCT, node.type, parts, line=node.line)

    def diagonal(self, node: GpuNode) -> int:
        on = self.value(node.children[0])
        off = self.constant(GpuType.FLOAT, GpuLiterals.float_text(0.0))
        columns = []
        for column in range(node.type.columns):
            parts = [on if row == column else off for row in range(node.type.rows)]
            columns.append(self.emit(IRGpuOp.CONSTRUCT, node.type.column, parts))
        return self.emit(IRGpuOp.CONSTRUCT, node.type, columns, line=node.line)

    def resize(self, node: GpuNode) -> int:
        source = self.value(node.children[0])
        wide = node.children[0].type.column
        columns = []
        for column in range(node.type.columns):
            whole = self.emit(IRGpuOp.EXTRACT, wide, [source], index=column)
            columns.append(self.emit(IRGpuOp.SWIZZLE, node.type.column, [whole], text="xyzw"[: node.type.rows]))
        return self.emit(IRGpuOp.CONSTRUCT, node.type, columns, line=node.line)

    def scale(self, node: GpuNode) -> int:
        matrix = self.value(node.children[0])
        factor = self.emit(IRGpuOp.SPLAT, node.type.column, [self.value(node.children[1])])
        columns = []
        for column in range(node.type.columns):
            whole = self.emit(IRGpuOp.EXTRACT, node.type.column, [matrix], index=column)
            columns.append(self.emit(IRGpuOp.MUL, node.type.column, [whole, factor]))
        return self.emit(IRGpuOp.CONSTRUCT, node.type, columns, line=node.line)

    # ---- context and resources -----------------------------------------

    def context(self, node: GpuNode) -> int:
        """A context member, as arithmetic on stage inputs and the dispatch header."""
        name = node.text
        line = node.line
        vector = GpuType.vector_of("u32", 3)
        if name in self._CONTEXT_INPUTS:
            source = vector if node.type.is_vector else GpuType.UINT
            value = self.emit(IRGpuOp.INPUT, source, text=self._CONTEXT_INPUTS[name])
            return self.emit(IRGpuOp.CONVERT, node.type, [value], line=line)
        if name == "groupSize":
            parts = [self.integer(GpuType.INT, extent) for extent in self.entry.workgroup]
            return self.emit(IRGpuOp.CONSTRUCT, node.type, parts, line=line)
        if name == "groupCount":
            parts = [self.emit(IRGpuOp.CONVERT, GpuType.INT, [self.dispatch_extent(axis)]) for axis in range(3)]
            return self.emit(IRGpuOp.CONSTRUCT, node.type, parts, line=line)
        if name in ("count", "width", "height"):
            extent = self.dispatch_extent(1 if name == "height" else 0)
            return self.emit(IRGpuOp.CONVERT, GpuType.INT, [extent], line=line)
        axis = 1 if name in ("row", "normalizedY") else 0
        position = self.emit(IRGpuOp.INPUT, vector, text="global_id")
        along = self.emit(IRGpuOp.EXTRACT, GpuType.UINT, [position], index=axis)
        if name in ("index", "column", "row"):
            return self.emit(IRGpuOp.CONVERT, GpuType.INT, [along], line=line)
        # normalizedX and normalizedY: the pixel centre over the extent.
        centre = self.emit(
            IRGpuOp.ADD,
            GpuType.FLOAT,
            [
                self.emit(IRGpuOp.CONVERT, GpuType.FLOAT, [along]),
                self.constant(GpuType.FLOAT, GpuLiterals.float_text(0.5)),
            ],
        )
        extent = self.emit(IRGpuOp.CONVERT, GpuType.FLOAT, [self.dispatch_extent(axis)])
        return self.emit(IRGpuOp.DIV, GpuType.FLOAT, [centre, extent], line=line)

    def texture_size(self, parameter: GpuParameter) -> int:
        size_type = GpuType.vector_of("i32", 2 if parameter.dimension == 1 else 3)
        return self.emit(IRGpuOp.TEXTURE_SIZE, size_type, index=parameter.slot)

    def texture(self, node: GpuNode) -> int:
        parameter = self.entry.params[node.index]
        operands = [self.value(child) for child in node.children]
        line = node.line
        slot = parameter.slot
        if node.text in ("sample", "sampleLevel"):
            supplier = self.entry.params[node.extra]
            sampler = supplier.slot + 1 if supplier.kind == "sampled" else supplier.slot
            op = IRGpuOp.TEXTURE_SAMPLE if node.text == "sample" else IRGpuOp.TEXTURE_SAMPLE_LEVEL
            return self.emit(op, node.type, operands, index=slot, text=str(sampler), line=line)
        # A load outside the texture yields zero and a store outside it is dropped.
        coordinates = operands[:-1] if node.text == "store" else operands
        condition = 0
        if not self.unchecked:
            size = self.texture_size(parameter)
            for axis, coordinate in enumerate(coordinates):
                extent = self.emit(IRGpuOp.EXTRACT, GpuType.INT, [size], index=axis)
                extent = self.emit(IRGpuOp.BITCAST, GpuType.UINT, [extent])
                condition = self.both(condition, self.in_range(coordinate, extent))
        if node.text == "store":
            self.guarded_mark(condition, IRGpuOp.TEXTURE_STORE, operands=operands, index=slot, line=line)
            return 0
        return self.guarded_emit(condition, IRGpuOp.TEXTURE_LOAD, node.type, operands, index=slot, line=line)

    def atomic(self, node: GpuNode) -> int:
        place = self.place(node.children[0])
        line = node.line
        if node.text == "load":
            return self.guarded_emit(place.condition, IRGpuOp.ATOMIC_LOAD, node.type, place=place, line=line)
        operand = self.value(node.children[1])
        if node.text == "store":
            self.guarded_mark(place.condition, IRGpuOp.ATOMIC_STORE, operands=[operand], place=place, line=line)
            return 0
        return self.guarded_emit(
            place.condition, IRGpuOp.ATOMIC_UPDATE, node.type, [operand], place=place, text=node.text, line=line
        )


class GpuModuleBuilder:
    """Build one ``IRGpuModule`` from a typed ``GpuProgram``."""

    _KINDS: ClassVar[dict[str, IRGpuTypeKind]] = {
        "void": IRGpuTypeKind.VOID,
        "scalar": IRGpuTypeKind.SCALAR,
        "vector": IRGpuTypeKind.VECTOR,
        "matrix": IRGpuTypeKind.MATRIX,
        "array": IRGpuTypeKind.ARRAY,
        "struct": IRGpuTypeKind.STRUCT,
        "atomic": IRGpuTypeKind.ATOMIC,
    }
    _RESOURCE_KINDS: ClassVar[dict[str, IRGpuResourceKind]] = {
        "buffer": IRGpuResourceKind.BUFFER,
        "texture": IRGpuResourceKind.TEXTURE,
        "storage": IRGpuResourceKind.STORAGE_TEXTURE,
        "sampled": IRGpuResourceKind.SAMPLED_TEXTURE,
        "sampler": IRGpuResourceKind.SAMPLER,
    }
    _ACCESSES: ClassVar[dict[str, IRGpuAccess]] = {
        "read": IRGpuAccess.READ,
        "write": IRGpuAccess.WRITE,
        "readwrite": IRGpuAccess.READ_WRITE,
    }
    _SHAPES: ClassVar[dict[str, IRGpuDispatchShape]] = {
        "elements": IRGpuDispatchShape.ELEMENTS,
        "pixels": IRGpuDispatchShape.PIXELS,
        "groups": IRGpuDispatchShape.GROUPS,
    }
    # The name every backend gives an entry's uniform block.
    UNIFORMS: ClassVar[str] = "uniforms"

    def __init__(
        self,
        program: GpuProgram,
        *,
        unchecked: bool = False,
        groups: CompilationGroups | None = None,
        owned_group: str | None = None,
        declarations_elsewhere: bool = False,
        shard_index: int = 0,
        source_map: SourceMap | None = None,
    ) -> None:
        self.program = program
        self.unchecked = unchecked
        self._groups = groups
        self._owned_group = owned_group
        self._declarations_elsewhere = declarations_elsewhere
        self._shard_index = shard_index
        self.source_map = source_map
        self.catalog = GpuCatalog.shared()
        self.module = IRGpuModule()
        self.function_index: dict[str, int] = {}
        self._struct_index: dict[str, int] = {}
        self._struct_infos: dict[str, GpuStructInfo] = {info.name: info for info in program.structs.values()}
        self._types: dict[GpuType, IRGpuType] = {}

    def _owns_entry(self, entry: GpuEntryInfo) -> bool:
        if self._groups is None or self._owned_group is None:
            return True
        if self._declarations_elsewhere and self._shard_index > 0:
            return False
        return self._groups.group_of(entry.source_file) == self._owned_group

    def build(self) -> IRGpuModule | None:
        """The module, or None when the program has no entry point."""
        entries = [entry for entry in self.program.entries if entry.valid and self._owns_entry(entry)]
        if not entries:
            return None
        for entry in entries:
            if entry.uniform_struct is not None:
                self._struct_infos[entry.uniform_struct.name] = entry.uniform_struct
        names = {self.UNIFORMS}
        names.update(self._struct_infos)
        names.update(function.name for function in self.program.functions.values())
        for entry in entries:
            for key in entry.helpers:
                if key not in self.function_index:
                    self._add_function(self.program.functions[key], None, names)
            self._add_entry(entry, names)
        GpuModuleVerifier(self.module).validate()
        return self.module

    def source_line(self, line: int) -> int:
        """An instruction's line in its own file; a stdlib line stays in the combined space.

        The self-hosted compiler maps the same user lines, so both dumps agree.
        """
        source_map = self.source_map
        if not line or source_map is None or line <= source_map.stdlib_line_count:
            return line
        mapped = source_map.map_line(line)
        return line if mapped is None else mapped[1]

    # ---- types and structs ---------------------------------------------

    def ir_type(self, gpu_type: GpuType) -> IRGpuType:
        known = self._types.get(gpu_type)
        if known is None:
            known = IRGpuType(
                kind=self._KINDS[gpu_type.kind],
                scalar=IRGpuScalar(gpu_type.scalar) if gpu_type.scalar else None,
                rows=gpu_type.rows,
                columns=gpu_type.columns,
                element=None if gpu_type.element is None else self.ir_type(gpu_type.element),
                length=gpu_type.length,
                struct_name=gpu_type.struct_name,
            )
            self._types[gpu_type] = known
        return known

    def struct_info(self, name: str) -> GpuStructInfo:
        return self._struct_infos[name]

    def use_struct(self, gpu_type: GpuType, used: list[int]) -> None:
        """Add a type's structs to the module and to an entry's list, members first."""
        if gpu_type.kind == "array":
            self.use_struct(gpu_type.element, used)
            return
        if gpu_type.kind != "struct":
            return
        info = self._struct_infos[gpu_type.struct_name]
        for member in info.fields:
            self.use_struct(member.type, used)
        index = self._struct_index.get(info.name)
        if index is None:
            index = len(self.module.structs)
            self._struct_index[info.name] = index
            self.module.structs.append(
                IRGpuStruct(
                    name=info.name,
                    fields=[
                        IRGpuField(
                            name=member.name,
                            type=self.ir_type(member.type),
                            offset=member.offset,
                            size=member.size,
                            align=member.align,
                        )
                        for member in info.fields
                    ],
                    size=info.size,
                    align=info.align,
                    c_name=info.c_name,
                )
            )
        if index not in used:
            used.append(index)

    # ---- functions and entries -----------------------------------------

    def _add_function(self, info: GpuFunctionInfo, entry: GpuEntryInfo | None, taken: set[str]) -> int:
        function = GpuFunctionBuilder(self, info, entry, taken).build()
        self.function_index[info.key] = len(self.module.functions)
        self.module.functions.append(function)
        return self.function_index[info.key]

    def _add_entry(self, entry: GpuEntryInfo, names: set[str]) -> None:
        info = entry.function
        taken = set(names)
        resources: list[IRGpuResource] = []
        shared: list[IRGpuSharedMemory] = []
        used: list[int] = []
        for key in entry.helpers:
            for name in self.program.functions[key].structs:
                self.use_struct(GpuType.struct_of(name), used)
        for name in info.structs:
            self.use_struct(GpuType.struct_of(name), used)
        if entry.uniform_struct is not None:
            block = GpuType.struct_of(entry.uniform_struct.name)
            resources.append(
                IRGpuResource(
                    name=self.UNIFORMS,
                    slot=0,
                    kind=IRGpuResourceKind.UNIFORM_BLOCK,
                    access=IRGpuAccess.READ,
                    element=self.ir_type(block),
                )
            )
        for parameter in entry.params:
            if parameter.role not in ("resource", "shared"):
                continue
            name = parameter.safe_name
            while name in taken:
                name += "_"
            taken.add(name)
            self.use_struct(parameter.type, used)
            if parameter.role == "shared":
                shared.append(
                    IRGpuSharedMemory(name=name, element=self.ir_type(parameter.type), length=parameter.length)
                )
                continue
            resources.append(
                IRGpuResource(
                    name=name,
                    slot=parameter.slot,
                    kind=self._RESOURCE_KINDS[parameter.kind],
                    access=self._ACCESSES[parameter.access],
                    element=self.ir_type(parameter.type) if parameter.kind == "buffer" else None,
                    dimension=parameter.dimension,
                    sample_type=IRGpuScalar(parameter.sample) if parameter.sample else None,
                    format=parameter.format,
                    element_indexed=parameter.element_indexed,
                )
            )
        if entry.uniform_struct is not None:
            self.use_struct(GpuType.struct_of(entry.uniform_struct.name), used)
        index = self._add_function(info, entry, taken)
        ir_stage = (
            (IRGpuStage.POINTWISE if entry.context == "PixelCoordinate" else IRGpuStage.ELEMENT)
            if entry.stage == "stage"
            else IRGpuStage(entry.stage)
        )
        record = IRGpuEntry(
            name=entry.name,
            c_name=entry.c_name,
            symbol=entry.symbol,
            stage=ir_stage,
            function_index=index,
            functions=[self.function_index[key] for key in entry.helpers],
            structs=used,
            uniform_struct=entry.uniform_struct.name if entry.uniform_struct is not None else "",
            resources=resources,
            shared=shared,
            required_features=entry.required_features,
            specializations=[
                IRGpuSlot(p.safe_name, self.ir_type(p.type)) for p in entry.params if p.role == "specialization"
            ],
        )
        if entry.stage in ("compute", "stage"):
            record.dispatch_shape = self._SHAPES[entry.shape]
            record.workgroup_size = entry.workgroup
        else:
            self._interface(entry, record)
        self.module.entries.append(record)

    def _interface(self, entry: GpuEntryInfo, record: IRGpuEntry) -> None:
        """The stage inputs and outputs of a vertex or pixel entry, and its interface hash."""
        interface = self.program.structs[entry.interface_struct]
        stage_fields: list[IRGpuInterfaceField] = []
        location = 0
        for number, member in enumerate(interface.fields):
            role = IRGpuInterfaceRole.POSITION
            where = 0
            if not member.is_position:
                role = IRGpuInterfaceRole.FLAT if member.is_flat else IRGpuInterfaceRole.VARYING
                where = location
                location += 1
            stage_fields.append(
                IRGpuInterfaceField(
                    name=member.name, type=self.ir_type(member.type), role=role, location=where, field_index=number
                )
            )
        if entry.stage == "vertex":
            record.outputs = stage_fields
            attribute = 0
            for parameter in entry.params:
                if parameter.role != "input":
                    continue
                info = self._struct_infos[parameter.type.struct_name]
                buffer = len(record.vertex_buffers)
                record.vertex_buffers.append(
                    IRGpuVertexBuffer(struct_name=info.name, stride=info.size, per_instance=parameter.per_instance)
                )
                for number, member in enumerate(info.fields):
                    record.inputs.append(
                        IRGpuInterfaceField(
                            name=member.name,
                            type=self.ir_type(member.type),
                            role=IRGpuInterfaceRole.ATTRIBUTE,
                            location=attribute,
                            field_index=number,
                            buffer=buffer,
                            offset=member.offset,
                        )
                    )
                    attribute += 1
        else:
            record.inputs = stage_fields
            if entry.output_type.kind == "struct":
                targets = self._struct_infos[entry.output_type.struct_name].fields
                record.outputs = [
                    IRGpuInterfaceField(
                        name=target.name,
                        type=self.ir_type(target.type),
                        role=IRGpuInterfaceRole.COLOR,
                        location=number,
                        field_index=number,
                    )
                    for number, target in enumerate(targets)
                ]
            else:
                record.outputs = [
                    IRGpuInterfaceField(
                        name="color", type=self.ir_type(entry.output_type), role=IRGpuInterfaceRole.COLOR
                    )
                ]
        struct = self.module.structs[self._struct_index[interface.name]]
        record.interface_hash = IRGpuModuleRenderer.interface_hash(struct, stage_fields)


class GpuLowerer:
    """Build the unit's ``IRGpuModule`` and the C side of its entry points and typed calls.

    The C side (gpu-native.md 4.3) is structured C IR: an entry name used
    as a value is the address of its descriptor, a typed GPU call passes a
    ``BtrcGpuArguments`` compound literal, and each entry the unit defines
    gets its uniform block as an ``IRStructDef``, the layout checks of
    section 2.6 as ``IRStaticAssert`` records and an ``IRGpuDescriptor``.
    """

    # Every unit with GPU declarations includes these, in this order.
    SYSTEM_HEADERS: ClassVar[tuple[str, ...]] = ("math.h", "stddef.h", "stdint.h", "string.h")
    DRIVER_HEADER: ClassVar[str] = "btrc_gpu_driver.h"
    _STAGES: ClassVar[dict[str, str]] = {
        "compute": "BTRC_GPU_STAGE_COMPUTE",
        "vertex": "BTRC_GPU_STAGE_VERTEX",
        "pixel": "BTRC_GPU_STAGE_PIXEL",
        "pointwise": "BTRC_GPU_STAGE_POINTWISE",
        "element": "BTRC_GPU_STAGE_ELEMENT",
    }
    # Raises the typed call's message when an IGPUBuffer's elements differ from the shader's.
    ELEMENT_SIZE_CHECK: ClassVar[str] = "__btrc_gpu_require_element_size"

    def __init__(
        self,
        session: LoweringSession,
        analyzed: AnalyzedProgram,
        types: CTypeLowerer,
        cleanup_scope: CleanupScopeState,
        *,
        unchecked: bool = False,
    ) -> None:
        self._session = session
        self._analyzed = analyzed
        self._types = types
        # Driver conversions are native leaves: no guard follows them (section 2.6).
        self._cleanup_scope = cleanup_scope
        self._unchecked = unchecked
        self._catalog = GpuCatalog.shared()
        # Entries whose uniform block a pack of this unit fills, by C name.
        self._packed: dict[str, GpuEntryInfo] = {}
        # Descriptors this unit's code names, by C name.
        self._referenced: set[str] = set()

    def lower_module(self, *, groups: CompilationGroups | None = None) -> IRGpuModule | None:
        """The module of the entry points this unit defines, or None when it defines none.

        Module-unit lowering gives each entry to the unit of the file that
        declares it according to ``groups`` and ``self._session.owned_group``.
        """
        program = self._analyzed.gpu_program
        if program is None:
            return None
        module = GpuModuleBuilder(
            program,
            unchecked=self._unchecked,
            groups=groups,
            owned_group=self._session.owned_group,
            declarations_elsewhere=self._session.declarations_elsewhere,
            shard_index=self._session.shard_index,
            source_map=self._session.source_map,
        ).build()
        if module is not None:
            by_name = {entry.c_name: entry for entry in program.entries}
            for entry in module.entries:
                for key in by_name[entry.c_name].helpers:
                    self._consult_declaration(program.functions[key].declaration)
            for record in module.structs:
                self._consult_declaration(self._analyzed.struct_table.get(record.c_name))
        return module

    def _consult_declaration(self, declaration) -> None:
        if declaration is None:
            return
        file = getattr(declaration, "source_file", None)
        if file is None and self._session.source_map:
            location = self._session.source_map.combined(declaration.line)
            file = location[0] if location else None
        self._session.consult_source(file)

    # ---- entry names ----------------------------------------------------

    def entry_named(self, node) -> GpuEntryInfo | None:
        """The entry point a name expression denotes, or None (a local hides a function)."""
        program = self._analyzed.gpu_program
        if program is None:
            return None
        key = None
        if isinstance(node, Identifier) and not self._session.local_is_declared(node.name):
            key = node.name
        elif (
            isinstance(node, FieldAccessExpr)
            and isinstance(node.obj, Identifier)
            and not self._session.local_is_declared(node.obj.name)
            and node.obj.name in self._analyzed.class_table
        ):
            key = f"{node.obj.name}.{node.field}"
        return program.entry(key) if key is not None else None

    def descriptor(self, entry: GpuEntryInfo) -> IRExpr:
        """``&E``: the address of an entry's descriptor."""
        self._referenced.add(entry.c_name)
        return IRAddressOf(expr=IRVar(name=entry.c_name))

    def entry_value(self, node) -> IRExpr | None:
        """An entry name used as a value lowers to its descriptor's address."""
        entry = self.entry_named(node)
        return self.descriptor(entry) if entry is not None else None

    # ---- typed calls -----------------------------------------------------

    def pack(self, plan: GpuTypedCallPlan, values: list[IRExpr], handle) -> IRExpr:
        """The ``BtrcGpuArguments`` compound literal of one typed call (section 4.3).

        ``values`` are the evaluated binding arguments, in order;
        ``handle(receiver_type, method, value)`` calls one of the driver*
        methods on a value. A value a field reads twice was evaluated into a
        temporary or is a plain local or field.
        """
        shaders: list[IRExpr] = [self.descriptor(entry) for entry in plan.entries]
        uniforms: list[list[tuple[str, IRExpr]]] = [[] for _ in plan.entries]
        constants: list[list[IRExpr]] = [
            [IRLiteral("0") for p in entry.params if p.role == "specialization"] for entry in plan.entries
        ]
        resources: list[IRExpr] = []
        for binding, value in zip(plan.bindings, values, strict=True):
            for stage, parameter in binding.targets:
                entry = plan.entries[stage]
                if parameter.role == "specialization":
                    stored = value
                    scalar = parameter.type.scalar
                    if scalar == "f32":
                        stored = IRCall("btrc_gpu_specialization_f32", [value])
                        self._cleanup_scope.contain(stored)
                    elif scalar in ("f16", "bf16"):
                        stored = IRFieldAccess(value, "bits")
                    elif scalar != "u64":
                        stored = IRCast(CType(self._catalog.c_type(parameter.type)), value)
                        if scalar == "i32":
                            stored = IRCast(CType("uint32_t"), stored)
                    constants[stage][parameter.specialization_index] = IRCast(CType("uint64_t"), stored)
                    self._session.consult_source(entry.source_file)
                    continue
                if binding.form == "uniform":
                    stored = value
                    if parameter.type == GpuType.BOOL:
                        stored = IRCast(target_type=CType(text="uint32_t"), expr=value)
                    uniforms[stage].append((parameter.name, stored))
                    continue
                resources.append(self._bound_resource(entry, parameter, binding, value, handle))
        literal_shaders = shaders + [IRLiteral(text="NULL")] * (2 - len(shaders))
        literal_uniforms: list[IRExpr] = []
        for entry, fields in zip(plan.entries, uniforms, strict=True):
            if entry.uniform_struct is None:
                literal_uniforms.append(IRLiteral(text="NULL"))
                continue
            self._session.consult_source(entry.source_file)
            self._packed[entry.c_name] = entry
            literal_uniforms.append(
                IRAddressOf(
                    expr=IRCompoundLiteral(
                        c_type=CType(text=self.uniform_c_type(entry)), fields=fields or self._zero_fields(entry)
                    )
                )
            )
        literal_uniforms += [IRLiteral(text="NULL")] * (2 - len(literal_uniforms))
        fields: list[tuple[str, IRExpr]] = [
            ("shaders", IRInitializerList(elements=literal_shaders)),
            ("uniforms", IRInitializerList(elements=literal_uniforms)),
        ]
        if resources:
            fields.append(
                (
                    "resources",
                    IRCompoundLiteral(
                        c_type=CType(text="BtrcGpuBoundResource[]"), fields=[("", resource) for resource in resources]
                    ),
                )
            )
        else:
            fields.append(("resources", IRLiteral(text="NULL")))
        fields.append(("resourceCount", IRLiteral(text=f"{len(resources)}u")))
        if any(constants):
            constants.extend([] for _ in range(2 - len(constants)))
            pointers = [
                IRCompoundLiteral(CType("const uint64_t[]"), [("", value) for value in items])
                if items
                else IRLiteral("NULL")
                for items in constants
            ]
            fields.append(("specializationValues", IRInitializerList(pointers)))
            fields.append(
                ("specializationCount", IRInitializerList([IRLiteral(f"{len(items)}u") for items in constants]))
            )
        return IRCompoundLiteral(c_type=CType(text=GpuCallTypes.ARGUMENTS_RECORD), fields=fields)

    def _bound_resource(self, entry: GpuEntryInfo, parameter: GpuParameter, binding, value, handle) -> IRExpr:
        """One ``BtrcGpuBoundResource``; its handle comes from the argument's driver* method."""
        receiver = binding.parameter_type
        elements: list[IRExpr] = [
            IRDesignation(field="slot", value=IRLiteral(text=f"{parameter.slot}u")),
            IRDesignation(
                field="stage",
                value=IRLiteral(
                    text=self._STAGES[
                        ("pointwise" if entry.context == "PixelCoordinate" else "element")
                        if entry.stage == "stage"
                        else entry.stage
                    ]
                ),
            ),
        ]
        if binding.form in ("buffer", "erased"):
            buffer = handle(receiver, "driverBuffer", value)
            if binding.form == "erased":
                buffer = IRCommaExpr(
                    expressions=[self._element_size_check(entry, parameter, binding, value, handle), buffer]
                )
            elements.append(IRDesignation(field="buffer", value=buffer))
        elif binding.form == "sampler":
            elements.append(IRDesignation(field="sampler", value=handle(receiver, "driverSampler", value)))
        else:
            elements.append(IRDesignation(field="texture", value=handle(receiver, "driverTexture", value)))
            if binding.form == "sampled":
                elements.append(IRDesignation(field="sampler", value=handle(receiver, "driverSampler", value)))
        return IRInitializerList(elements=elements)

    def _element_size_check(self, entry, parameter, binding, value, handle) -> IRExpr:
        """The guarded check that an IGPUBuffer's elements have the shader's size (section 2.10)."""
        self._session.require_helper(self.ELEMENT_SIZE_CHECK)
        message = GpuTypedCalls.ELEMENT_SIZE.format(
            parameter=parameter.name, entry=entry.name, size=binding.element_size
        )
        return IRCall(
            callee=self.ELEMENT_SIZE_CHECK,
            args=[
                handle(binding.parameter_type, "elementSize", value),
                IRLiteral(text=str(binding.element_size)),
                # Identifiers and digits only: the text needs no escape.
                IRLiteral(text=f'"{message}"'),
            ],
            helper_ref=self.ELEMENT_SIZE_CHECK,
        )

    # ---- the C declarations of a unit -----------------------------------

    @staticmethod
    def _zero_fields(entry: GpuEntryInfo) -> list[tuple[str, IRExpr]]:
        """The zero initializer of a uniform block that takes no values.

        A block whose first member is an array or aggregate cannot be ``{0}``: gcc's ``-Wmissing-braces``
        rejects it, and positional braces would trip ``-Wmissing-field-initializers``. Designating the first
        member, ``.btrc_dispatch = {0}``, satisfies both gcc and clang.
        """
        members = entry.uniform_struct.fields
        if not members or members[0].type.kind in ("scalar", "atomic", "vector"):
            return []
        zero: IRExpr = IRInitializerList(elements=[IRLiteral(text="0")])
        member = members[0].type
        while member.kind == "array" and member.element.kind in ("array", "struct", "matrix"):
            zero = IRInitializerList(elements=[zero])
            member = member.element
        return [(members[0].name, zero)]

    @staticmethod
    def uniform_c_type(entry: GpuEntryInfo) -> str:
        return f"struct {entry.uniform_struct.c_name}"

    def _field_c_type(self, gpu_type: GpuType, struct_names: dict[str, str]) -> str:
        if gpu_type.kind == "array":
            return self._field_c_type(gpu_type.element, struct_names)
        if gpu_type.kind == "struct":
            return struct_names[gpu_type.struct_name]
        if gpu_type == GpuType.UINT:
            return "uint32_t"
        if gpu_type.kind in ("vector", "matrix"):
            self._session.require_helper("__btrc_gpu_value_types")
        return self._catalog.c_type(gpu_type)

    def _uniform_block(self, entry: GpuEntryInfo, struct_names: dict[str, str]) -> IRStructDef:
        block = entry.uniform_struct
        fields = []
        for member in block.fields:
            size = IRLiteral(text=str(member.type.length)) if member.type.kind == "array" else None
            fields.append(
                IRStructField(
                    c_type=CType(text=self._field_c_type(member.type, struct_names)),
                    name=member.source_name,
                    array_size=size,
                )
            )
        # The block's size is rounded up to 16 (section 2.8); C rounds only to
        # its alignment, so explicit trailing bytes make up the difference.
        end = max(member.offset + member.size for member in block.fields)
        padding = block.size - GpuStructLayout.round_up(end, block.align)
        if padding:
            fields.append(
                IRStructField(
                    c_type=CType(text="unsigned char"), name="btrc_padding", array_size=IRLiteral(text=str(padding))
                )
            )
        return IRStructDef(name=block.c_name, fields=fields, is_gpu_uniform_block=True)

    @staticmethod
    def layout_checks(record: str, info: GpuStructInfo) -> list[IRStaticAssert]:
        """The ``_Static_assert`` lines of section 2.6 for one struct."""
        name = record.removeprefix("struct ")
        checks = [
            IRStaticAssert(CType(text=record), "size", info.size, f"btrc GPU layout: {name} size"),
            IRStaticAssert(CType(text=record), "align", info.align, f"btrc GPU layout: {name} alignment"),
        ]
        checks.extend(
            IRStaticAssert(
                CType(text=record),
                "offset",
                member.offset,
                f"btrc GPU layout: {name}.{member.source_name} offset",
                member=member.source_name,
            )
            for member in info.fields
        )
        return checks

    def _descriptor_record(self, entry: GpuEntryInfo) -> IRGpuDescriptor:
        program = self._analyzed.gpu_program
        block = entry.uniform_struct
        elem_bytes = 0
        if entry.stage == "stage" and entry.output_type is not None:
            layout_tmp = GpuStructLayout(self._catalog, program.structs)
            elem_bytes = layout_tmp.size_align(entry.output_type)[0]
        record = IRGpuDescriptor(
            entry=entry.c_name,
            uniform_size=block.size if block is not None else 0,
            element_byte_size=elem_bytes,
        )
        lengths = {}
        if block is not None:
            lengths = {member.source_name: member.offset for member in block.fields}
            record.binding_names.append(GpuModuleBuilder.UNIFORMS)
            record.length_offsets.append(-1)
            record.element_sizes.append(block.size)
        layout = GpuStructLayout(self._catalog, program.structs)
        for parameter in entry.params:
            if parameter.role == "resource":
                record.binding_names.append(parameter.name)
                record.length_offsets.append(lengths.get(f"btrc_length_{parameter.name}", -1))
                record.element_sizes.append(layout.size_align(parameter.type)[0] if parameter.kind == "buffer" else 0)
            elif parameter.role == "input" and entry.stage == "vertex":
                info = next(info for info in program.structs.values() if info.name == parameter.type.struct_name)
                record.attribute_names.extend(member.source_name for member in info.fields)
        return record

    def finish_module(self) -> None:
        """Add the unit's uniform blocks, layout checks, descriptors, extern entries and includes."""
        module = self._session.module
        program = self._analyzed.gpu_program
        defined: list[GpuEntryInfo] = []
        if module.gpu_module is not None and program is not None:
            by_name = {entry.c_name: entry for entry in program.entries}
            defined = [by_name[entry.c_name] for entry in module.gpu_module.entries]
        defined_names = {entry.c_name for entry in defined}
        module.external_gpu_entries.update(name for name in self._referenced if name not in defined_names)
        if not defined and not self._referenced and not self._session.uses_gpu_driver:
            return
        struct_names = {info.name: info.c_name for info in program.structs.values()} if program is not None else {}
        emitted = {declaration.name for declaration in module.struct_defs}
        if module.gpu_module is not None:
            source_structs = {info.c_name: info for info in program.structs.values()}
            for struct in module.gpu_module.structs:
                info = source_structs.get(struct.c_name)
                if info is not None and not info.compiler_made and struct.c_name in emitted:
                    module.static_asserts.extend(self.layout_checks(struct.c_name, info))
        blocks = list(defined) + [entry for name, entry in self._packed.items() if name not in defined_names]
        for entry in blocks:
            if entry.uniform_struct is None or entry.uniform_struct.c_name in emitted:
                continue
            emitted.add(entry.uniform_struct.c_name)
            module.struct_defs.append(self._uniform_block(entry, struct_names))
            module.static_asserts.extend(self.layout_checks(self.uniform_c_type(entry), entry.uniform_struct))
        module.gpu_descriptors.extend(self._descriptor_record(entry) for entry in defined)
        for header in (*self.SYSTEM_HEADERS, self.DRIVER_HEADER):
            include = IRInclude(header=header, is_system=header != self.DRIVER_HEADER)
            if include not in module.preprocessor_decls:
                module.preprocessor_decls.append(include)
                module.gpu_includes.append(include)
