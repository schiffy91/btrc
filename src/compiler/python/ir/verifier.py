"""Complete invariant verification for one structured IR translation unit."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from typing import ClassVar

from ..analyzer.gpu import GpuLiterals
from ..gpu.catalog import GpuCatalog, GpuType
from .nodes import (
    CType,
    IRAddressOf,
    IRAssign,
    IRBinOp,
    IRBlock,
    IRCall,
    IRCase,
    IRCast,
    IRCleanupSlot,
    IRCompoundLiteral,
    IRCxxDelete,
    IRCxxExceptionBoundary,
    IRCxxNew,
    IRDeref,
    IRDesignation,
    IRDoWhile,
    IREnumDef,
    IRExpr,
    IRExprStmt,
    IRFieldAccess,
    IRFor,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionPointerTypedef,
    IRFunctionRef,
    IRGlobalDecl,
    IRGoto,
    IRGpuDescriptor,
    IRGpuEntry,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuOp,
    IRGpuResourceKind,
    IRGpuScalar,
    IRGpuStage,
    IRGpuType,
    IRGpuTypeKind,
    IRHelperDecl,
    IRIf,
    IRInclude,
    IRIndex,
    IRInitializerList,
    IRLabel,
    IRLiteral,
    IRMacroDef,
    IRMacroUndef,
    IRModule,
    IRNode,
    IRObjectiveCAutoreleasePool,
    IRObjectiveCBlock,
    IRObjectiveCClass,
    IRObjectiveCExceptionBoundary,
    IRObjectiveCMessage,
    IRObjectiveCMethod,
    IRObjectiveCSelector,
    IRParam,
    IRReturn,
    IRStaticAssert,
    IRStmtExpr,
    IRStructDef,
    IRStructField,
    IRStructForward,
    IRTaggedUnionDef,
    IRTypedefDef,
    IRUnaryOp,
    IRVar,
    IRVarDecl,
    IRWhile,
)


@dataclass(frozen=True)
class JavaFrameState:
    """Rule 2 flow facts at one point of a JNI adapter.

    `pushed` holds while the adapter's local frame is pushed; `registered`
    names cleanup-registered slots; `pending` names owners created inside the
    frame that no cleanup slot protects yet.
    """

    pushed: bool | None = False
    registered: frozenset[str] = frozenset()
    pending: frozenset[str] = frozenset()
    # A handle contains env on paths with a frame and NULL on all other paths.
    frame_handles: frozenset[str] = frozenset()
    null_handles: frozenset[str] = frozenset()

    def stored(self, name, value, *, acquired=False):
        is_null = (
            isinstance(value, IRLiteral)
            and value.text == "NULL"
            or isinstance(value, IRVar)
            and value.name in self.null_handles
        )
        valid = (
            acquired
            or isinstance(value, IRVar)
            and value.name in self.frame_handles
            or self.pushed is False
            and is_null
        )
        return replace(
            self,
            frame_handles=(self.frame_handles - {name}) | ({name} if valid else set()),
            null_handles=(self.null_handles - {name}) | ({name} if is_null else set()),
        )

    def popped(self):
        return replace(self, pushed=False, frame_handles=self.null_handles)


@dataclass
class _GpuRegion:
    opener: IRGpuInstruction | None
    arm: IRGpuOp | None = None
    terminated: bool = False


class GpuModuleVerifier:
    """Validate shader references, structured regions and host layouts before emission."""

    _OPEN: ClassVar[dict[IRGpuOp, IRGpuOp]] = {
        IRGpuOp.IF: IRGpuOp.END_IF,
        IRGpuOp.LOOP: IRGpuOp.END_LOOP,
        IRGpuOp.SWITCH: IRGpuOp.END_SWITCH,
    }
    _ARMS: ClassVar[dict[IRGpuOp, IRGpuOp]] = {
        IRGpuOp.ELSE: IRGpuOp.IF,
        IRGpuOp.CASE: IRGpuOp.SWITCH,
        IRGpuOp.DEFAULT: IRGpuOp.SWITCH,
    }
    _TERMINATE: ClassVar[set[IRGpuOp]] = {
        IRGpuOp.BREAK,
        IRGpuOp.CONTINUE,
        IRGpuOp.SWITCH_BREAK,
        IRGpuOp.RETURN,
        IRGpuOp.DISCARD,
    }
    _REFS: ClassVar[set[IRGpuOp]] = {
        IRGpuOp.REF_LOCAL,
        IRGpuOp.REF_UNIFORM,
        IRGpuOp.REF_BUFFER,
        IRGpuOp.REF_SHARED,
        IRGpuOp.REF_FIELD,
        IRGpuOp.REF_INDEX,
        IRGpuOp.REF_COMPONENT,
    }
    _DEREF: ClassVar[set[IRGpuOp]] = {
        IRGpuOp.REF_FIELD,
        IRGpuOp.REF_INDEX,
        IRGpuOp.REF_COMPONENT,
        IRGpuOp.LOAD,
        IRGpuOp.STORE,
        IRGpuOp.ATOMIC_LOAD,
        IRGpuOp.ATOMIC_STORE,
        IRGpuOp.ATOMIC_UPDATE,
    }
    _NO_RESULT: ClassVar[set[IRGpuOp]] = {
        *_OPEN,
        *_OPEN.values(),
        *_ARMS,
        *_TERMINATE,
        IRGpuOp.STORE,
        IRGpuOp.ATOMIC_STORE,
        IRGpuOp.TEXTURE_STORE,
        IRGpuOp.BARRIER,
    }

    _BINARY: ClassVar[set[IRGpuOp]] = {
        IRGpuOp.ADD,
        IRGpuOp.SUB,
        IRGpuOp.MUL,
        IRGpuOp.DIV,
        IRGpuOp.REM,
        IRGpuOp.BIT_AND,
        IRGpuOp.BIT_OR,
        IRGpuOp.BIT_XOR,
        IRGpuOp.SHL,
        IRGpuOp.SHR,
        IRGpuOp.LOGICAL_AND,
        IRGpuOp.LOGICAL_OR,
    }
    _COMPARE: ClassVar[set[IRGpuOp]] = {IRGpuOp.EQ, IRGpuOp.NE, IRGpuOp.LT, IRGpuOp.LE, IRGpuOp.GT, IRGpuOp.GE}

    def __init__(self, module: IRGpuModule) -> None:
        self.module = module
        self.catalog = GpuCatalog.shared()

    @staticmethod
    def _require(condition: bool, reason: str) -> None:
        if not condition:
            raise ValueError(f"invalid GPU IR: {reason}")

    def validate(self) -> None:
        self._require(isinstance(self.module, IRGpuModule), "expected IRGpuModule")
        for record in self.module.structs:
            end = 0
            self._require(record.align > 0 and record.align & (record.align - 1) == 0, "invalid struct alignment")
            for member in record.fields:
                self._require(
                    member.size > 0
                    and 0 < member.align <= record.align
                    and member.offset >= end
                    and member.offset % member.align == 0,
                    "invalid field layout",
                )
                end = member.offset + member.size
            self._require(record.size >= end and record.size % record.align == 0, "invalid struct size")
        for index, function in enumerate(self.module.functions):
            self._function(index, function)
        for entry in self.module.entries:
            self._entry(entry)

    def _entry(self, entry: IRGpuEntry) -> None:
        self._require(0 <= entry.function_index < len(self.module.functions), "invalid entry function")
        functions = set(entry.functions)
        self._require(
            len(functions) == len(entry.functions) and all(0 <= i < len(self.module.functions) for i in functions),
            "invalid entry function list",
        )
        order = list(entry.functions)
        if entry.function_index not in functions:
            order.append(entry.function_index)
            functions.add(entry.function_index)
        seen: set[int] = set()
        for index in order:
            for instruction in self.module.functions[index].instructions:
                if instruction.op is IRGpuOp.CALL:
                    self._require(instruction.index in functions, "entry omits a called function")
                    self._require(instruction.index in seen, "entry functions are not in call order")
            seen.add(index)
        self._require(
            len(set(entry.structs)) == len(entry.structs)
            and all(0 <= i < len(self.module.structs) for i in entry.structs),
            "invalid entry struct list",
        )
        mask = 0
        structs: set[str] = set()
        for number in entry.structs:
            record = self.module.structs[number]
            self._require(record.name not in structs, "duplicate entry struct")
            for member in record.fields:
                mask |= self._type_features(member.type, structs, stored=True)
            structs.add(record.name)
        for slot in entry.specializations:
            self._require(
                slot.type is not None and slot.type.kind is IRGpuTypeKind.SCALAR, "invalid specialization type"
            )
            mask |= self._type_features(slot.type, structs)
        for number in functions:
            function = self.module.functions[number]
            mask |= self._type_features(function.return_type, structs)
            for slot in (*function.params, *function.locals):
                mask |= self._type_features(slot.type, structs)
            for instruction in function.instructions:
                mask |= self._type_features(instruction.type, structs)
        resources = {resource.slot: resource for resource in entry.resources}
        samplers = {str(r.slot + 1) for r in entry.resources if r.kind is IRGpuResourceKind.SAMPLED_TEXTURE}
        samplers.update(str(r.slot) for r in entry.resources if r.kind is IRGpuResourceKind.SAMPLER)
        uniform = next((record for record in self.module.structs if record.name == entry.uniform_struct), None)
        for number in functions:
            values = {i.result: i.type for i in self.module.functions[number].instructions if i.result}
            for i in self.module.functions[number].instructions:
                op = i.op
                if op is IRGpuOp.SPECIALIZATION:
                    self._require(
                        not i.operands
                        and 0 <= i.index < len(entry.specializations)
                        and i.type == entry.specializations[i.index].type
                        and i.type.kind is IRGpuTypeKind.SCALAR,
                        "invalid specialization constant",
                    )
                elif op is IRGpuOp.REF_UNIFORM:
                    self._require(
                        uniform is not None
                        and 0 <= i.index < len(uniform.fields)
                        and i.type == uniform.fields[i.index].type,
                        "invalid uniform reference",
                    )
                elif op is IRGpuOp.REF_SHARED:
                    self._require(
                        0 <= i.index < len(entry.shared) and i.type == entry.shared[i.index].element,
                        "invalid shared reference",
                    )
                elif op is IRGpuOp.REF_BUFFER:
                    resource = resources.get(i.index)
                    self._require(
                        resource is not None
                        and resource.kind is IRGpuResourceKind.BUFFER
                        and i.type == resource.element,
                        "invalid buffer reference",
                    )
                elif op in (
                    IRGpuOp.TEXTURE_SIZE,
                    IRGpuOp.TEXTURE_LOAD,
                    IRGpuOp.TEXTURE_STORE,
                    IRGpuOp.TEXTURE_SAMPLE,
                    IRGpuOp.TEXTURE_SAMPLE_LEVEL,
                ):
                    resource = resources.get(i.index)
                    self._require(
                        resource is not None
                        and resource.kind
                        in (
                            IRGpuResourceKind.TEXTURE,
                            IRGpuResourceKind.STORAGE_TEXTURE,
                            IRGpuResourceKind.SAMPLED_TEXTURE,
                        ),
                        "invalid texture slot",
                    )
                    axes = 2 if resource.dimension == 1 else 3
                    i32 = IRGpuType(IRGpuTypeKind.SCALAR, IRGpuScalar.INT)
                    color = IRGpuType(IRGpuTypeKind.VECTOR, resource.sample_type or IRGpuScalar.FLOAT, rows=4)
                    operands = [values[n] for n in i.operands]
                    if op is IRGpuOp.TEXTURE_SIZE:
                        self._require(
                            i.type == IRGpuType(IRGpuTypeKind.VECTOR, IRGpuScalar.INT, rows=axes),
                            "invalid texture extent",
                        )
                    elif op is IRGpuOp.TEXTURE_STORE:
                        self._require(
                            resource.kind is IRGpuResourceKind.STORAGE_TEXTURE and operands == [i32] * axes + [color],
                            "invalid texture store",
                        )
                    elif op is IRGpuOp.TEXTURE_LOAD:
                        self._require(
                            resource.kind is not IRGpuResourceKind.STORAGE_TEXTURE
                            and i.type == color
                            and operands == [i32] * axes,
                            "invalid texture load",
                        )
                    else:
                        expected = [
                            IRGpuType(IRGpuTypeKind.VECTOR, IRGpuScalar.FLOAT, rows=3 if resource.dimension == 3 else 2)
                        ]
                        if resource.dimension == 2:
                            expected.append(i32)
                        if op is IRGpuOp.TEXTURE_SAMPLE_LEVEL:
                            expected.append(IRGpuType(IRGpuTypeKind.SCALAR, IRGpuScalar.FLOAT))
                        self._require(
                            i.text in samplers
                            and i.type == IRGpuType(IRGpuTypeKind.VECTOR, IRGpuScalar.FLOAT, rows=4)
                            and expected == operands,
                            "invalid sampled texture",
                        )
                        self._require(
                            op is IRGpuOp.TEXTURE_SAMPLE_LEVEL or entry.stage is IRGpuStage.PIXEL,
                            "texture sample outside pixel stage",
                        )
                elif op is IRGpuOp.BARRIER:
                    self._require(entry.stage is IRGpuStage.COMPUTE, "barrier outside compute stage")
                elif op is IRGpuOp.DISCARD:
                    self._require(entry.stage is IRGpuStage.PIXEL, "discard outside pixel stage")
        slots = []
        for resource in entry.resources:
            slots.append(resource.slot)
            if resource.kind is IRGpuResourceKind.SAMPLED_TEXTURE:
                slots.append(resource.slot + 1)
            if resource.kind is IRGpuResourceKind.STORAGE_TEXTURE and not resource.format:
                mask |= self.catalog.feature_bit("FORMATLESS_STORAGE")
            mask |= self._type_features(resource.element, structs, stored=True)
        for shared in entry.shared:
            mask |= self._type_features(shared.element, structs, stored=True)
        self._require(entry.required_features & mask == mask, "entry omits a required feature")
        self._require(
            len(set(slots)) == len(slots) and all(0 <= slot < self.catalog.limit("binding_slots") for slot in slots),
            "invalid binding slot",
        )
        self._require(
            not entry.uniform_struct or any(self.module.structs[i].name == entry.uniform_struct for i in entry.structs),
            "entry omits its uniform block",
        )

    def _type_features(self, value: IRGpuType | None, structs: set[str], *, stored: bool = False) -> int:
        if value is None or value.kind is IRGpuTypeKind.VOID:
            return 0
        if value.kind is IRGpuTypeKind.ARRAY:
            self._require(value.element is not None and value.length > 0, "invalid array type")
            return self._type_features(value.element, structs, stored=stored)
        if value.kind is IRGpuTypeKind.STRUCT:
            self._require(value.struct_name in structs, "entry omits a reachable struct")
            return 0
        self._require(isinstance(value.scalar, IRGpuScalar), "invalid scalar type")
        row = self.catalog.scalar_row(value.scalar.value)
        return row.storage_features if stored else row.features

    def _function(self, index: int, function: IRGpuFunction) -> None:
        # Values from an enclosing region remain visible. Replacing an arm gives its
        # sibling a fresh identity, including when both arms have the same depth.
        frames = [_GpuRegion(None)]
        values: dict[int, tuple[_GpuRegion, IRGpuInstruction]] = {}
        labels: set[int] = set()
        for instruction in function.instructions:
            self._require(
                isinstance(instruction, IRGpuInstruction) and isinstance(instruction.op, IRGpuOp),
                "invalid GPU instruction",
            )
            op = instruction.op
            self._labels(instruction, function.label_count, labels)
            if op in self._ARMS or op in self._OPEN.values():
                self._require(
                    instruction.result == 0 and instruction.type is None and not instruction.operands,
                    "invalid region marker",
                )
            frame = frames[-1]
            if op in self._OPEN.values():
                self._require(frame.opener is not None and self._OPEN[frame.opener.op] is op, "mismatched region end")
                if frame.opener.op is IRGpuOp.IF:
                    self._require(
                        (frame.arm is IRGpuOp.ELSE) == (frame.opener.labels[1] != frame.opener.labels[2]),
                        "if labels disagree with else arm",
                    )
                if frame.opener.op is IRGpuOp.SWITCH:
                    self._require(frame.arm is IRGpuOp.DEFAULT, "switch has no final default")
                frames.pop()
                frames[-1].terminated = frame.opener.index == 0
                continue
            if op in self._ARMS:
                self._require(
                    frame.opener is not None
                    and frame.opener.op is self._ARMS[op]
                    and frame.arm not in (IRGpuOp.ELSE, IRGpuOp.DEFAULT),
                    "invalid region arm",
                )
                frames[-1] = _GpuRegion(frame.opener, op)
                continue
            self._require(
                frame.opener is None or frame.opener.op is not IRGpuOp.SWITCH or frame.arm is not None,
                "instruction before switch arm",
            )
            self._require(not frame.terminated, "instruction after terminator")
            operands = []
            for position, number in enumerate(instruction.operands):
                item = values.get(number)
                self._require(item is not None and any(f is item[0] for f in frames), "value outside its region")
                owner, definition = item
                is_ref = definition.op in self._REFS
                self._require(
                    is_ref == (position == 0 and op in self._DEREF) and (not is_ref or owner is frame),
                    "invalid reference use",
                )
                operands.append(definition.type)
            self._check_types(index, function, instruction, operands)
            if op in self._OPEN:
                self._require(instruction.index in (0, 1), "invalid merge reachability")
                frames.append(_GpuRegion(instruction))
            elif op in self._TERMINATE:
                if op in (IRGpuOp.BREAK, IRGpuOp.CONTINUE, IRGpuOp.SWITCH_BREAK):
                    controls = [
                        f.opener.op for f in frames if f.opener and f.opener.op in (IRGpuOp.LOOP, IRGpuOp.SWITCH)
                    ]
                    if op is IRGpuOp.CONTINUE:
                        self._require(IRGpuOp.LOOP in controls, "continue outside loop")
                    else:
                        self._require(
                            bool(controls)
                            and controls[-1] is (IRGpuOp.LOOP if op is IRGpuOp.BREAK else IRGpuOp.SWITCH),
                            "break targets another region",
                        )
                frame.terminated = True
            if instruction.result:
                self._require(
                    0 < instruction.result <= function.value_count and instruction.result not in values,
                    "invalid value definition",
                )
                values[instruction.result] = (frame, instruction)
        self._require(len(frames) == 1, "unterminated region")

    def _labels(self, instruction: IRGpuInstruction, limit: int, seen: set[int]) -> None:
        op = instruction.op
        expected = {IRGpuOp.IF: 3, IRGpuOp.LOOP: 4, IRGpuOp.SWITCH: 1, IRGpuOp.CASE: 1, IRGpuOp.DEFAULT: 1}.get(op, 0)
        self._require(len(instruction.labels) == expected, "invalid block labels")
        labels = instruction.labels
        if op is IRGpuOp.IF and labels[1] == labels[2]:
            labels = labels[:2]
        for label in labels:
            self._require(0 < label <= limit and label not in seen, "invalid block label")
            seen.add(label)

    def _elements(self, type: IRGpuType) -> tuple[int, IRGpuType | tuple[IRGpuType, ...]]:
        if type.kind is IRGpuTypeKind.STRUCT:
            record = next((record for record in self.module.structs if record.name == type.struct_name), None)
            self._require(record is not None, "unknown struct")
            return len(record.fields), tuple(member.type for member in record.fields)
        if type.kind is IRGpuTypeKind.ARRAY:
            return type.length, type.element
        if type.kind is IRGpuTypeKind.MATRIX:
            return type.columns, IRGpuType(IRGpuTypeKind.VECTOR, type.scalar, rows=type.rows)
        self._require(type.kind is IRGpuTypeKind.VECTOR, "operand must be an aggregate")
        return type.rows, IRGpuType(IRGpuTypeKind.SCALAR, type.scalar)

    @staticmethod
    def _catalog_type(type: IRGpuType | None) -> GpuType:
        return (
            GpuType.VOID
            if type is None
            else GpuType(type.kind.value, type.scalar.value if type.scalar else "", type.rows, type.columns)
        )

    @staticmethod
    def _index_type(type: IRGpuType) -> bool:
        return type.kind is IRGpuTypeKind.SCALAR and type.scalar in (IRGpuScalar.INT, IRGpuScalar.UINT)

    def _check_types(self, index: int, function: IRGpuFunction, i: IRGpuInstruction, operands: list[IRGpuType]) -> None:
        op = i.op
        self._require((i.type is not None) == bool(i.result), "untyped result")
        if op in self._NO_RESULT:
            self._require(i.result == 0, "statement defines a value")
        elif op not in (IRGpuOp.CALL, IRGpuOp.BUILTIN):
            self._require(i.result > 0, "instruction has no result")
        if op is IRGpuOp.IF:
            self._require(
                len(operands) == 1
                and operands[0].kind is IRGpuTypeKind.SCALAR
                and operands[0].scalar is IRGpuScalar.BOOL,
                "non-boolean condition",
            )
        elif op is IRGpuOp.CONST:
            self._require(not operands and self._canonical_literal(i), "invalid constant")
        elif op in self._BINARY:
            self._require(operands == [i.type, i.type], "invalid binary operands")
        elif op in self._COMPARE:
            self._require(
                len(operands) == 2
                and operands[0] == operands[1]
                and i.type == IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=IRGpuScalar.BOOL),
                "invalid comparison",
            )
        elif op in (IRGpuOp.NEG, IRGpuOp.NOT, IRGpuOp.BIT_NOT):
            self._require(operands == [i.type], "invalid unary operand")
        elif op is IRGpuOp.SPLAT:
            self._require(
                i.type.kind is IRGpuTypeKind.VECTOR
                and operands == [IRGpuType(kind=IRGpuTypeKind.SCALAR, scalar=i.type.scalar)],
                "invalid splat",
            )
        elif op is IRGpuOp.INPUT:
            scalar = i.text in ("vertex_index", "instance_index")
            self._require(scalar or i.text in ("global_id", "local_id", "group_id"), "invalid stage input")
            expected = (
                IRGpuType(IRGpuTypeKind.SCALAR, IRGpuScalar.UINT)
                if scalar
                else IRGpuType(IRGpuTypeKind.VECTOR, IRGpuScalar.UINT, rows=3)
            )
            self._require(not operands and expected == i.type, "invalid stage input")
        elif op is IRGpuOp.CONSTRUCT:
            count, elements = self._elements(i.type)
            self._require(
                len(operands) == count
                and all(
                    t == (elements[n] if isinstance(elements, tuple) else elements) for n, t in enumerate(operands)
                ),
                "invalid constructor",
            )
        elif op in (IRGpuOp.EXTRACT, IRGpuOp.REF_FIELD, IRGpuOp.REF_COMPONENT, IRGpuOp.REF_INDEX):
            dynamic = op is IRGpuOp.REF_INDEX
            self._require(len(operands) == (2 if dynamic else 1), "invalid extraction")
            base = operands[0]
            if op is IRGpuOp.REF_FIELD:
                self._require(base.kind is IRGpuTypeKind.STRUCT, "invalid field reference")
            if op is IRGpuOp.REF_COMPONENT:
                self._require(base.kind is IRGpuTypeKind.VECTOR, "invalid component reference")
            count, elements = self._elements(base)
            if dynamic:
                self._require(
                    not isinstance(elements, tuple) and self._index_type(operands[1]), "invalid index reference"
                )
            else:
                self._require(0 <= i.index < count, "invalid aggregate index")
            self._require(
                i.type == (elements[i.index] if isinstance(elements, tuple) else elements), "invalid element type"
            )
        elif op in (IRGpuOp.REF_SHARED, IRGpuOp.REF_BUFFER):
            self._require(len(operands) == 1 and self._index_type(operands[0]), "invalid resource index")
        elif op is IRGpuOp.BUILTIN:
            types = [self._catalog_type(t) for t in operands]
            match = self.catalog.resolve(i.text, types)
            self._require(
                match is not None
                and tuple(types) == match.params
                and self._catalog_type(i.type) == match.returns
                and match.row.op == "builtin",
                "invalid builtin signature",
            )
        elif op in (IRGpuOp.ATOMIC_LOAD, IRGpuOp.ATOMIC_STORE, IRGpuOp.ATOMIC_UPDATE):
            self._require(
                len(operands) == (1 if op is IRGpuOp.ATOMIC_LOAD else 2) and operands[0].kind is IRGpuTypeKind.ATOMIC,
                "invalid atomic reference",
            )
            scalar = IRGpuType(IRGpuTypeKind.SCALAR, operands[0].scalar)
            self._require(
                (op is IRGpuOp.ATOMIC_STORE or i.type == scalar) and (len(operands) == 1 or operands[1] == scalar),
                "invalid atomic operand",
            )
            if op is IRGpuOp.ATOMIC_UPDATE:
                self._require(
                    i.text in ("add", "sub", "and", "or", "xor", "min", "max", "exchange"), "invalid atomic operation"
                )
        elif op is IRGpuOp.MAT_MUL:
            self._require(len(operands) == 2, "invalid matrix product")
            left, right = operands
            self._require(
                left.scalar is IRGpuScalar.FLOAT
                and right.scalar is IRGpuScalar.FLOAT
                and left.rows == right.rows
                and {left.kind, right.kind} <= {IRGpuTypeKind.MATRIX, IRGpuTypeKind.VECTOR}
                and IRGpuTypeKind.MATRIX in (left.kind, right.kind)
                and i.type == (right if left.kind is IRGpuTypeKind.MATRIX else left),
                "invalid matrix product",
            )
        elif op in (IRGpuOp.CONVERT, IRGpuOp.BITCAST):
            self._require(
                len(operands) == 1
                and operands[0].kind == i.type.kind
                and i.type.kind in (IRGpuTypeKind.SCALAR, IRGpuTypeKind.VECTOR)
                and operands[0].rows == i.type.rows,
                "invalid conversion",
            )
            if op is IRGpuOp.BITCAST:
                self._require(
                    self.catalog.scalar_row(operands[0].scalar.value).size
                    == self.catalog.scalar_row(i.type.scalar.value).size,
                    "invalid bitcast size",
                )
        elif op in (
            IRGpuOp.LOOP,
            IRGpuOp.BREAK,
            IRGpuOp.CONTINUE,
            IRGpuOp.SWITCH_BREAK,
            IRGpuOp.BARRIER,
            IRGpuOp.DISCARD,
            IRGpuOp.REF_UNIFORM,
            IRGpuOp.TEXTURE_SIZE,
        ):
            self._require(not operands, "unexpected operands")
        elif op is IRGpuOp.SWITCH:
            self._require(
                len(operands) == 1
                and operands[0].kind is IRGpuTypeKind.SCALAR
                and operands[0].scalar in (IRGpuScalar.INT, IRGpuScalar.UINT),
                "invalid switch selector",
            )
        elif op is IRGpuOp.SWIZZLE:
            self._require(
                len(operands) == 1
                and operands[0].kind is IRGpuTypeKind.VECTOR
                and 2 <= len(i.text) <= 4
                and all(c in "xyzw"[: operands[0].rows] for c in i.text)
                and i.type == IRGpuType(kind=IRGpuTypeKind.VECTOR, scalar=operands[0].scalar, rows=len(i.text)),
                "invalid swizzle",
            )
        elif op is IRGpuOp.CALL:
            self._require(0 <= i.index < index, "call does not target an earlier function")
            callee = self.module.functions[i.index]
            self._require(
                operands == [p.type for p in callee.params]
                and i.type == (None if callee.return_type.kind is IRGpuTypeKind.VOID else callee.return_type),
                "invalid call signature",
            )
        elif op is IRGpuOp.RETURN:
            self._require(
                operands == ([] if function.return_type.kind is IRGpuTypeKind.VOID else [function.return_type]),
                "invalid return type",
            )
        elif op in (IRGpuOp.PARAM, IRGpuOp.REF_LOCAL):
            slots = function.params if op is IRGpuOp.PARAM else function.locals
            self._require(
                not operands and 0 <= i.index < len(slots) and i.type == slots[i.index].type,
                "invalid local or parameter",
            )
        elif op is IRGpuOp.LOAD:
            self._require(operands == [i.type], "invalid load")
        elif op is IRGpuOp.STORE:
            self._require(len(operands) == 2 and operands[0] == operands[1], "invalid store")
        elif op is IRGpuOp.SELECT:
            self._require(
                len(operands) == 3 and operands[0].scalar is IRGpuScalar.BOOL and operands[1:] == [i.type, i.type],
                "invalid select",
            )

    @staticmethod
    def _canonical_literal(i: IRGpuInstruction) -> bool:
        if i.type.kind is not IRGpuTypeKind.SCALAR:
            return False
        if i.type.scalar is IRGpuScalar.BOOL:
            return i.text in ("true", "false")
        try:
            if i.type.scalar is IRGpuScalar.FLOAT:
                return GpuLiterals.float_text(float.fromhex(i.text)) == i.text
            if i.type.scalar in (
                IRGpuScalar.INT,
                IRGpuScalar.UINT,
                IRGpuScalar.UINT8,
                IRGpuScalar.INT64,
                IRGpuScalar.UINT64,
            ):
                return GpuLiterals.integer_text(GpuLiterals.integer_value(i.text), i.type.scalar.value) == i.text
        except OverflowError, ValueError:
            return False
        return False


class IRVerifier:
    """Validate translation-unit schema and typed cleanup metadata."""

    # JNI calls that never leave an exception pending (native-interop-ownership.md
    # section 2.3, F1), beside every Release* slot.
    _JNI_NON_THROWING: ClassVar[frozenset[str]] = frozenset(
        {
            "ExceptionCheck",
            "ExceptionClear",
            "ExceptionOccurred",
            "ExceptionDescribe",
            "DeleteLocalRef",
            "DeleteGlobalRef",
            "DeleteWeakGlobalRef",
            "PopLocalFrame",
        }
    )
    # Critical regions, which no adapter enters: arrays copy through
    # Get/Set<X>ArrayRegion or borrow through Get<X>ArrayElements (section 2.3, "Arrays").
    _JNI_CRITICAL: ClassVar[frozenset[str]] = frozenset(
        {"GetPrimitiveArrayCritical", "ReleasePrimitiveArrayCritical", "GetStringCritical", "ReleaseStringCritical"}
    )
    # Library.Java helpers that leave a Java exception pending, checked like a JNI call.
    _JNI_HELPERS: ClassVar[frozenset[str]] = frozenset(
        {
            "btrcJavaClass",
            "btrcJavaMethod",
            "btrcJavaField",
            "btrcJavaNewString",
            "btrcJavaCopyString",
            "btrcJavaRegisterNatives",
        }
    )

    _REGISTER_ARITY: ClassVar[dict[str, int]] = {
        "__btrc_register_cleanup": 4,
        "__btrc_register_direct_cleanup": 3,
    }
    # C types strict C11 accepts for a bit-field under -pedantic-errors (C2/r12).
    _BIT_FIELD_TYPES: ClassVar[frozenset[str]] = frozenset(
        {"_Bool", "bool", "int", "signed", "signed int", "unsigned", "unsigned int"}
    )

    def __init__(self, module: IRModule) -> None:
        self.module = module
        self._functions: dict[str, IRFunctionDef] = {}
        self._attached_cleanup_sites: dict[int, str] = {}
        # Module units: a unit proof collects the calls it cannot resolve.
        self._pending: list[tuple[str, str, tuple[str, ...]]] | None = None
        self._pending_start = ""

    @classmethod
    def prove_realtime_within(
        cls, unit: IRModule, names: Sequence[str], paths: Sequence[tuple[str, ...]]
    ) -> list[tuple[str, str, tuple[str, ...]]]:
        """Prove `names` through `unit`'s own definitions, each after its caller path.

        A call the unit neither defines nor knows to be a safe external is
        returned as (start, callee, path) for the program to resolve; every
        other rule is checked exactly as a whole-module proof checks it.
        """
        verifier = cls(unit)
        verifier._functions = {function.name: function for function in unit.function_defs}
        verifier._pending = []
        for name, path in zip(names, paths, strict=True):
            function = verifier._functions.get(name)
            if function is not None:
                verifier._pending_start = name
                verifier._validate_realtime_function(function, tuple(path), frozenset())
        return verifier._pending

    def validate(self) -> None:
        """Reject every malformed translation-unit invariant owned here."""

        self.validate_schema()
        self._functions = {function.name: function for function in self.module.function_defs}
        self._validate_register_storage()
        self._validate_jumps()
        self._validate_error_return()
        self._validate_cleanup_slots()
        self.validate_java_adapters()
        self.validate_type_declarations()
        for unit in self.module.native_units.values():
            IRVerifier(unit).validate()

    def _validate_jumps(self) -> None:
        if not self._jump_nodes:
            return
        visited: set[int] = set()
        for function in self.module.function_defs:
            self._validate_jump_body(function.body, visited)
        for declaration in self.module.objective_c_classes:
            for method in declaration.methods:
                self._validate_jump_body(method.body, visited)
        if visited != self._jump_nodes:
            raise ValueError("IR goto and label require a function body")

    def _validate_error_return(self) -> None:
        """The error-return control fields name what the function defines.

        A call's ``unwind`` and a function's ``error_exit`` are labels of that
        function, and ``error_state`` is one of its locals. A module lowered
        without error returns carries none of them
        (docs/design/error-return-exceptions.md, section 2.3).
        """

        if not self.module.error_return:
            if self._has_unwind:
                raise ValueError("IRCall.unwind requires a module lowered with error returns")
            for function in self.module.function_defs:
                if function.error_exit or function.error_state:
                    raise ValueError(
                        f"IR function '{function.name}' has an error exit in a module lowered without error returns"
                    )
            return
        for function in self.module.function_defs:
            if not (self._has_unwind or function.error_exit or function.error_state):
                continue
            labels: set[str] = set()
            locals_: set[str] = set()
            unwinds: list[str] = []
            for node in function.walk():
                if isinstance(node, IRLabel):
                    labels.add(node.name)
                elif isinstance(node, IRVarDecl):
                    locals_.add(node.name)
                elif isinstance(node, IRCall) and node.unwind:
                    unwinds.append(node.unwind)
            for name in unwinds:
                if name not in labels:
                    raise ValueError(f"IR call unwind '{name}' has no label in function '{function.name}'")
            if function.error_exit and function.error_exit not in labels:
                raise ValueError(f"IR error exit '{function.error_exit}' has no label in function '{function.name}'")
            if function.error_state and function.error_state not in locals_:
                raise ValueError(
                    f"IR error state '{function.error_state}' is not a local of function '{function.name}'"
                )

    def _validate_jump_body(self, body, visited) -> None:
        labels = {}
        jumps = []
        self._collect_jump_sites(body, labels, jumps, visited)
        targeted = set()
        for jump, path, region in jumps:
            if jump.name not in labels:
                raise ValueError(f"IR goto '{jump.name}' has no label in this function")
            target_path, target_region = labels[jump.name]
            if path[: len(target_path)] != target_path:
                raise ValueError(f"IR goto '{jump.name}' enters a nested statement list")
            if region != target_region:
                raise ValueError(f"IR goto '{jump.name}' crosses an exception or autorelease boundary")
            targeted.add(jump.name)
        for name in labels.keys() - targeted:
            raise ValueError(f"IR label '{name}' has no goto in this function")

    def _collect_jump_sites(self, body, labels, jumps, visited) -> None:
        pending = [(body, (), None, False)]
        while pending:
            value, path, region, in_expression = pending.pop()
            if isinstance(value, (list, tuple)):
                pending.extend((item, path, region, in_expression) for item in reversed(value))
                continue
            if not isinstance(value, IRNode):
                continue
            if isinstance(value, IRObjectiveCBlock):
                self._validate_jump_body(value.body, visited)
                continue
            if isinstance(value, (IRBlock, IRCase)):
                path = (*path, id(value))
            in_expression = in_expression or isinstance(value, IRStmtExpr)
            if isinstance(value, (IRGoto, IRLabel)):
                if in_expression or not path:
                    raise ValueError("IR goto and label cannot appear in a statement expression")
                visited.add(id(value))
                if isinstance(value, IRGoto):
                    jumps.append((value, path, region))
                else:
                    if value.name in labels:
                        raise ValueError(f"Duplicate IR label '{value.name}' in this function")
                    labels[value.name] = (path, region)
                continue
            boundary_fields = set()
            if isinstance(value, IRIf) and any(
                isinstance(node, IRCall) and node.callee == "setjmp" for node in IRNode.walk_value(value.condition)
            ):
                boundary_fields = {"then_block", "else_block"}
            elif isinstance(value, (IRObjectiveCAutoreleasePool, IRObjectiveCExceptionBoundary, IRCxxExceptionBoundary)):
                boundary_fields = {"body", "failure", "allocation_failure"}
            for field in reversed(fields(value)):
                if field.metadata.get("ir_traverse", True):
                    child_region = (id(value), field.name) if field.name in boundary_fields else region
                    pending.append((getattr(value, field.name), path, child_region, in_expression))

    def _validate_register_storage(self) -> None:
        if not self._has_register_storage:
            return
        for function in self.module.function_defs:
            if any(parameter.is_register for parameter in function.params) or any(
                isinstance(node, (IRVarDecl, IRParam)) and node.is_register for node in IRNode.walk_value(function.body)
            ):
                bindings = {parameter.name: parameter.is_register for parameter in function.params}
                self._validate_register_value(function.body, bindings)

    def _validate_register_value(self, value, bindings: dict[str, bool]) -> None:
        if isinstance(value, (list, tuple)):
            for child in value:
                self._validate_register_value(child, bindings)
            return
        if not isinstance(value, IRNode):
            return
        if isinstance(value, (IRBlock, IRFor, IRObjectiveCBlock)):
            bindings = bindings.copy()
        if isinstance(value, IRParam):
            bindings[value.name] = value.is_register
        if isinstance(value, IRVarDecl):
            bindings[value.name] = value.is_register
            if value.is_register and (
                value.is_static
                or value.is_extern
                or value.array_size is not None
                or value.is_unsized_array
                or value.cleanup_slot is not None
            ):
                raise ValueError(f"register object '{value.name}' has incompatible storage or cleanup metadata")
        if isinstance(value, IRAddressOf):
            root = value.expr
            while isinstance(root, IRFieldAccess) and not root.arrow:
                root = root.obj
            if isinstance(root, IRVar) and bindings.get(root.name, False):
                raise ValueError(f"Cannot take the address of register object '{root.name}'")
        for node_field in fields(value):
            if node_field.metadata.get("ir_traverse", True):
                self._validate_register_value(getattr(value, node_field.name), bindings)

    def validate_java_adapters(self) -> None:
        """Rule 2: every generated JNI adapter checks, frames and protects as section 2.3 requires.

        A JNI adapter declares the thread's environment from btrcJavaEnvironment
        (in a natives thunk, the one Java called it with, which the thunk
        installed). In one, every throwing env call (and every Library.Java
        helper that can leave an exception pending) is immediately followed by
        its ExceptionCheck branch; every path a successful PushLocalFrame
        dominates passes PopLocalFrame, or the translation that pops; an owner
        created inside the frame is registered in a cleanup slot before the
        next throwing call; and no adapter enters a critical region.
        """
        for function in self.module.function_defs:
            environment = next(
                (
                    node.name
                    for node in IRNode.walk_value(function.body)
                    if isinstance(node, IRVarDecl)
                    and isinstance(node.init, IRCall)
                    and node.init.callee == "btrcJavaEnvironment"
                ),
                None,
            )
            if environment is None:
                continue
            self._java_jumps: dict[str, JavaFrameState] = {}
            self._java_labels: set[str] = set()
            self._java_error_state = function.error_state
            state = self._java_block(function.name, environment, function.body.stmts, JavaFrameState())
            if self._java_jumps:
                raise ValueError(f"Java adapter {function.name}: jump target {next(iter(self._java_jumps))} is missing")
            if state is not None and state.pushed is not False:
                raise ValueError(f"Java adapter {function.name} returns with its local frame pushed")

    @staticmethod
    def _java_slot(node: object, environment: str) -> str | None:
        """The JNI function-table slot `node` calls through the adapter's environment."""
        if (
            isinstance(node, IRCall)
            and isinstance(node.callee, IRFieldAccess)
            and node.callee.arrow
            and isinstance(node.callee.obj, IRDeref)
            and isinstance(node.callee.obj.expr, IRVar)
            and node.callee.obj.expr.name == environment
        ):
            return node.callee.field
        return None

    def _java_throwing(self, node: object, environment: str) -> str | None:
        slot = self._java_slot(node, environment)
        if slot is not None:
            throwing = (
                slot not in self._JNI_NON_THROWING and slot != "PushLocalFrame" and not slot.startswith("Release")
            )
            return slot if throwing else None
        if isinstance(node, IRCall) and isinstance(node.callee, str) and node.callee in self._JNI_HELPERS:
            return node.callee
        return None

    @staticmethod
    def _java_expressions(statement: object) -> list[object]:
        if isinstance(statement, IRVarDecl):
            return [statement.init, statement.array_size]
        if isinstance(statement, IRAssign):
            return [statement.target, statement.value]
        if isinstance(statement, (IRExprStmt, IRReturn)):
            return [statement.expr if isinstance(statement, IRExprStmt) else statement.value]
        if isinstance(statement, IRIf):
            return [statement.condition]
        return []

    def _java_exception_check(self, statement: object, environment: str) -> bool:
        return (
            isinstance(statement, IRIf)
            and self._java_slot(statement.condition, environment) == "ExceptionCheck"
            and statement.else_block is None
        )

    @staticmethod
    def _java_join(left, right):
        if left is None or right is None:
            return left or right
        pushed = left.pushed if left.pushed == right.pushed else None
        return JavaFrameState(
            pushed,
            left.registered & right.registered,
            left.pending | right.pending,
            left.frame_handles & right.frame_handles,
            left.null_handles & right.null_handles,
        )

    def _java_after_call(self, statements, index, throwing):
        """Skip only the bookkeeping paired with this foreign call's unwind label."""
        if not self.module.error_return or not throwing.unwind:
            return index + 1
        after = index + 1
        if after < len(statements) and isinstance(statements[after], IRExprStmt):
            step = statements[after].expr
            if (
                isinstance(step, IRUnaryOp)
                and step.op == "--"
                and isinstance(step.operand, IRFieldAccess)
                and step.operand.field == "foreign_wait"
                and isinstance(step.operand.obj, IRVar)
                and step.operand.obj.name == self._java_error_state
            ):
                after += 1
        if after < len(statements) and isinstance((guard := statements[after]), IRIf):
            flag = guard.condition
            if (
                isinstance(flag, IRFieldAccess)
                and flag.field == "error_pending"
                and flag.arrow
                and isinstance(flag.obj, IRVar)
                and flag.obj.name == self._java_error_state
                and guard.else_block is None
                and len(guard.then_block.stmts) == 1
                and isinstance((jump := guard.then_block.stmts[0]), IRGoto)
                and jump.name == throwing.unwind
            ):
                return after + 1
        return index + 1

    def _java_block(self, name, environment, statements, state):
        """Walk one statement list; the state where it falls through, or None when it never does."""
        for index, statement in enumerate(statements):
            if self.module.error_return and isinstance(statement, IRLabel):
                self._java_labels.add(statement.name)
                state = self._java_join(state, self._java_jumps.pop(statement.name, None))
                continue
            if state is None:
                continue
            if self.module.error_return and isinstance(statement, IRGoto):
                if statement.name in self._java_labels:
                    raise ValueError(f"Java adapter {name}: backward jump to {statement.name}")
                self._java_jumps[statement.name] = self._java_join(self._java_jumps.get(statement.name), state)
                state = None
                continue
            nodes = [node for value in self._java_expressions(statement) for node in IRNode.walk_value(value)]
            throwing = [slot for node in nodes if (slot := self._java_throwing(node, environment))]
            slots = [slot for node in nodes if (slot := self._java_slot(node, environment))]
            critical = next((slot for slot in slots if slot in self._JNI_CRITICAL), None)
            if critical is not None:
                raise ValueError(
                    f"Java adapter {name}: {critical} is rejected; a critical region forbids the adapter's other JNI calls"
                )
            if len(throwing) > 1:
                raise ValueError(f"Java adapter {name}: {throwing[0]} and {throwing[1]} share one statement")
            if throwing:
                if state.pushed is not True:
                    raise ValueError(f"Java adapter {name}: {throwing[0]} runs outside its local frame")
                if state.pending:
                    raise ValueError(
                        f"Java adapter {name}: owner {sorted(state.pending)[0]} is not registered before {throwing[0]}"
                    )
                call = next(node for node in nodes if self._java_throwing(node, environment))
                after = self._java_after_call(statements, index, call)
                following = statements[after] if after < len(statements) else None
                if not self._java_exception_check(following, environment):
                    raise ValueError(f"Java adapter {name}: {throwing[0]} is not followed by its ExceptionCheck branch")
            if "PushLocalFrame" in slots:
                condition = statement.condition if isinstance(statement, IRIf) else None
                if (
                    not isinstance(condition, IRBinOp)
                    or condition.op != "!="
                    or self._java_slot(condition.left, environment) != "PushLocalFrame"
                    or statement.else_block is not None
                ):
                    raise ValueError(f"Java adapter {name}: PushLocalFrame must be checked by its failure branch")
                if state.pushed is not False:
                    raise ValueError(f"Java adapter {name}: PushLocalFrame runs inside a pushed frame")
                if self._java_block(name, environment, statement.then_block.stmts, state) is not None:
                    raise ValueError(f"Java adapter {name}: a failed PushLocalFrame continues")
                state = replace(state, pushed=True, frame_handles=frozenset())
                continue
            for node in nodes:
                if isinstance(node, IRBinOp) and node.op == "=" and isinstance(node.left, IRVar):
                    state = state.stored(node.left.name, node.right)
                if not isinstance(node, IRCall) or not isinstance(node.callee, str):
                    if self._java_slot(node, environment) == "PopLocalFrame":
                        if state.pushed is not True:
                            raise ValueError(f"Java adapter {name}: PopLocalFrame pops a frame it did not push")
                        state = state.popped()
                    continue
                if node.callee in self._REGISTER_ARITY and node.cleanup_slot is not None:
                    slot_name = node.cleanup_slot.name
                    state = replace(
                        state, registered=state.registered | {slot_name}, pending=state.pending - {slot_name}
                    )
                if node.callee == "btrcJavaDiscardLocalFrame":
                    if not (
                        len(node.args) == 1
                        and isinstance(node.args[0], IRVar)
                        and node.args[0].name in state.frame_handles
                    ):
                        raise ValueError(f"Java adapter {name}: local frame cleanup does not own its frame")
                    state = state.popped()
                if node.callee == "btrcJavaTakeException":
                    popping = len(node.args) > 1 and isinstance(node.args[1], IRLiteral) and node.args[1].text != "0"
                    if popping != state.pushed:
                        raise ValueError(
                            f"Java adapter {name}: an exception translation "
                            + ("pops a frame it did not push" if popping else "keeps its frame pushed")
                        )
                    state = state.popped()
            created = (
                statement.name
                if isinstance(statement, IRVarDecl)
                else statement.target.name
                if isinstance(statement, IRAssign) and isinstance(statement.target, IRVar)
                else None
            )
            value = (
                statement.init
                if isinstance(statement, IRVarDecl)
                else statement.value
                if isinstance(statement, IRAssign)
                else None
            )
            if isinstance(statement, IRVarDecl) and statement.native_slot:
                state = replace(state, registered=state.registered | {created}, pending=state.pending - {created})
            if created is not None:
                acquired = (
                    state.pushed is True
                    and isinstance(value, IRVar)
                    and value.name == environment
                    and isinstance(statement, IRVarDecl)
                    and statement.native_slot
                )
                state = state.stored(created, value, acquired=acquired)
            if (
                created is not None
                and state.pushed
                and isinstance(value, IRCall)
                and isinstance(value.callee, str)
                and value.callee.startswith("__btrc_unique_")
                and value.callee.endswith("_new")
                and created not in state.registered
            ):
                state = replace(state, pending=state.pending | {created})
            if isinstance(statement, IRReturn):
                if state.pushed is not False:
                    raise ValueError(f"Java adapter {name} returns with its local frame pushed")
                state = None
                continue
            if (
                isinstance(statement, IRExprStmt)
                and isinstance(statement.expr, IRCall)
                and statement.expr.never_returns
            ):
                if statement.expr.callee == "__btrc_throw" and state.pushed:
                    raise ValueError(f"Java adapter {name} throws with its local frame pushed")
                state = None
                continue
            if isinstance(statement, IRBlock):
                state = self._java_block(name, environment, statement.stmts, state)
            elif isinstance(statement, IRIf):
                then_state = self._java_block(name, environment, statement.then_block.stmts, state)
                else_state = (
                    state
                    if statement.else_block is None
                    else self._java_block(name, environment, statement.else_block.stmts, state)
                )
                if then_state is not None and else_state is not None and then_state.pushed != else_state.pushed:
                    raise ValueError(f"Java adapter {name}: branches leave its local frame in different states")
                state = self._java_join(then_state, else_state)
            elif not isinstance(statement, (IRVarDecl, IRAssign, IRExprStmt)):
                raise ValueError(f"Java adapter {name}: unsupported {type(statement).__name__} in a JNI adapter")
        return state

    def validate_schema(self) -> None:
        """Reject raw strings and values in the wrong declaration category."""
        if self.module.gpu_module is not None:
            GpuModuleVerifier(self.module.gpu_module).validate()

        self._has_register_storage = False
        self._jump_nodes: set[int] = set()
        self._has_unwind = False
        if self.module.language not in ("c", "objective-c", "c++"):
            raise ValueError("unsupported IR translation-unit language")
        if not isinstance(self.module.native_units, dict):
            raise TypeError("IRModule.native_units requires named translation units")
        for name, unit in self.module.native_units.items():
            if (
                not isinstance(name, str)
                or not name.isascii()
                or not name.isidentifier()
                or not isinstance(unit, IRModule)
            ):
                raise TypeError("native adapter requires an identifier and IRModule")
            if unit.language not in ("objective-c", "c++") or unit.native_units:
                raise ValueError("native adapter must be a standalone Objective-C or C++ unit")
            IRVerifier(unit).validate_schema()
        designations: list[IRDesignation] = []
        designation_slots: set[int] = set()
        for node in self.module.walk():
            if isinstance(node, (IRGoto, IRLabel)):
                self._jump_nodes.add(id(node))
                if not isinstance(node.name, str) or not node.name.isascii() or not node.name.isidentifier():
                    raise ValueError("IR goto and label require identifier names")
                if isinstance(node, IRLabel) and not isinstance(node.falls_through, bool):
                    raise TypeError("IRLabel.falls_through requires bool")
            if isinstance(node, (IRVarDecl, IRParam)) and node.is_register:
                self._has_register_storage = True
            if isinstance(node, IRCall) and node.unwind != "":
                if not isinstance(node.unwind, str) or not node.unwind.isascii() or not node.unwind.isidentifier():
                    raise ValueError("IRCall.unwind requires a label name")
                self._has_unwind = True
            if isinstance(node, (IRAddressOf, IRDesignation, IRInitializerList, IRCompoundLiteral)):
                self._validate_initializer_or_address(node, designations, designation_slots)
            if isinstance(node, (IRFunctionDecl, IRFunctionDef)) and node.c_linkage:
                if self.module.language != "c++" or node.is_static:
                    raise ValueError("C language linkage requires a nonstatic C++ adapter function")
            if isinstance(node, (IRCxxNew, IRCxxDelete, IRCxxExceptionBoundary)):
                if self.module.language != "c++":
                    raise ValueError("C++ IR requires a C++ adapter unit")
                if isinstance(node, IRCxxNew) and (
                    not isinstance(node.value_type, CType)
                    or not isinstance(node.args, list)
                    or any(not isinstance(argument, IRExpr) for argument in node.args)
                ):
                    raise TypeError("C++ construction requires structured arguments")
                if isinstance(node, IRCxxDelete) and not isinstance(node.value, IRExpr):
                    raise TypeError("C++ deletion requires a structured value")
                if isinstance(node, IRCxxExceptionBoundary) and (
                    not isinstance(node.body, IRBlock)
                    or not isinstance(node.failure, IRBlock)
                    or (node.allocation_failure is not None and not isinstance(node.allocation_failure, IRBlock))
                ):
                    raise TypeError("C++ exception boundary requires structured body and failure blocks")
            if isinstance(node, IRCast) and node.bridge:
                if self.module.language != "objective-c" or node.bridge not in ("borrow", "retain", "transfer"):
                    raise ValueError("Objective-C bridge requires an Objective-C adapter unit and valid ownership")
            if isinstance(
                node,
                (
                    IRObjectiveCMessage,
                    IRObjectiveCSelector,
                    IRObjectiveCBlock,
                    IRObjectiveCClass,
                    IRObjectiveCMethod,
                    IRObjectiveCAutoreleasePool,
                    IRObjectiveCExceptionBoundary,
                ),
            ):
                if self.module.language != "objective-c":
                    raise ValueError("Objective-C IR requires an Objective-C adapter unit")
                if isinstance(
                    node,
                    (
                        IRObjectiveCMessage,
                        IRObjectiveCSelector,
                        IRObjectiveCBlock,
                        IRObjectiveCClass,
                        IRObjectiveCMethod,
                    ),
                ):
                    node.validate()
                elif not isinstance(node.body, IRBlock):
                    raise TypeError("Objective-C scope requires an IRBlock")
                if isinstance(node, IRObjectiveCExceptionBoundary) and not isinstance(node.failure, IRBlock):
                    raise TypeError("Objective-C exception boundary requires an IRBlock failure path")

        if any(id(designation) not in designation_slots for designation in designations):
            raise ValueError(
                "IRDesignation is legal only as an IRInitializerList element or a positional IRCompoundLiteral value"
            )

        for field_name in ("freestanding", "needs_runtime", "debug"):
            if not isinstance(getattr(self.module, field_name), bool):
                raise TypeError(f"IRModule.{field_name} requires bool")

        if not isinstance(self.module.runtime_roots, set) or any(
            not isinstance(root, str) or not root for root in self.module.runtime_roots
        ):
            raise TypeError("IRModule.runtime_roots requires a set of non-empty strings")
        if not isinstance(self.module.realtime_safe_externals, set) or any(
            not isinstance(name, str) or not name for name in self.module.realtime_safe_externals
        ):
            raise TypeError("IRModule.realtime_safe_externals requires a set of non-empty strings")
        if not isinstance(self.module.realtime_intrinsic_targets, dict) or any(
            not isinstance(callee, str) or not callee or not isinstance(provenance, str) or not provenance
            for callee, provenance in self.module.realtime_intrinsic_targets.items()
        ):
            raise TypeError("IRModule.realtime_intrinsic_targets requires non-empty string mappings")

        declaration_fields = (
            ("struct_forwards", IRStructForward),
            ("function_pointer_typedefs", IRFunctionPointerTypedef),
            ("function_decls", IRFunctionDecl),
            ("helper_decls", IRHelperDecl),
            ("enum_defs", IREnumDef),
            ("typedef_defs", IRTypedefDef),
            ("tagged_union_defs", IRTaggedUnionDef),
            ("struct_defs", IRStructDef),
            ("static_asserts", IRStaticAssert),
            ("gpu_descriptors", IRGpuDescriptor),
            ("global_decls", IRGlobalDecl),
            ("objective_c_classes", IRObjectiveCClass),
            ("function_defs", IRFunctionDef),
        )
        for field_name, expected_type in declaration_fields:
            declarations = getattr(self.module, field_name)
            if not isinstance(declarations, list):
                raise TypeError(f"IRModule.{field_name} requires a list")
            for declaration in declarations:
                if not isinstance(declaration, expected_type):
                    raise TypeError(
                        f"IRModule.{field_name} requires {expected_type.__name__}, got {type(declaration).__name__}"
                    )

        self._validate_record_shapes()

        classes = {declaration.name for declaration in self.module.objective_c_classes}
        if len(classes) != len(self.module.objective_c_classes):
            raise ValueError("Objective-C class declarations require distinct names")
        defined = set()
        for declaration in self.module.objective_c_classes:
            if declaration.superclass in classes and declaration.superclass not in defined:
                raise ValueError("Objective-C superclass must be declared before its subclass")
            defined.add(declaration.name)

        for function in self.module.function_defs:
            if not isinstance(function.is_realtime, bool):
                raise TypeError("IRFunctionDef.is_realtime requires bool")
            if function.role not in IRFunctionDef.ROLES:
                raise ValueError(f"IRFunctionDef.role is not an error-protocol role: {function.role!r}")
            for field_name in ("implements", "error_exit", "error_state"):
                value = getattr(function, field_name)
                if not isinstance(value, str) or (value and not (value.isascii() and value.isidentifier())):
                    raise ValueError(f"IRFunctionDef.{field_name} requires an identifier or an empty string")
            if not isinstance(function.may_throw, bool):
                raise TypeError("IRFunctionDef.may_throw requires bool")
        for declaration in self.module.function_decls:
            if isinstance(declaration, IRFunctionDecl) and not isinstance(declaration.may_throw, bool):
                raise TypeError("IRFunctionDecl.may_throw requires bool")
        if not isinstance(self.module.error_return, bool):
            raise TypeError("IRModule.error_return requires bool")

        if any(function.is_realtime for function in self.module.function_defs):
            self._functions = {function.name: function for function in self.module.function_defs}
            self._validate_realtime_functions()

        if not isinstance(self.module.preprocessor_decls, list):
            raise TypeError("IRModule.preprocessor_decls requires a list")
        for declaration in self.module.preprocessor_decls:
            if not isinstance(declaration, (IRInclude, IRMacroDef, IRMacroUndef)):
                raise TypeError(
                    "IRModule.preprocessor_decls requires IRInclude, IRMacroDef or IRMacroUndef, "
                    f"got {type(declaration).__name__}"
                )
            if isinstance(declaration, (IRMacroDef, IRMacroUndef)):
                declaration.validate()

    def _validate_initializer_or_address(
        self, node: IRExpr, designations: list[IRDesignation], designation_slots: set[int]
    ) -> None:
        """Check designations, their slots, and that no address reaches a bit-field."""

        if isinstance(node, IRInitializerList):
            designation_slots.update(id(element) for element in node.elements if isinstance(element, IRDesignation))
        elif isinstance(node, IRCompoundLiteral):
            designation_slots.update(
                id(value) for name, value in node.fields if name == "" and isinstance(value, IRDesignation)
            )
        elif isinstance(node, IRDesignation):
            if not isinstance(node.field, str) or (node.field == "") == (node.index is None):
                raise ValueError("IRDesignation requires exactly one of a field name and an index")
            if node.index is not None and not isinstance(node.index, IRLiteral):
                raise TypeError("IRDesignation.index requires a folded IRLiteral")
            if not isinstance(node.value, IRExpr):
                raise TypeError("IRDesignation.value requires an IRExpr")
            designations.append(node)
        elif self._bit_field_root(node.expr):
            raise ValueError("the address of a bit-field cannot be taken")

    @staticmethod
    def _bit_field_root(expr: object) -> bool:
        """Whether an lvalue path reaches a bit-field member."""

        while isinstance(expr, (IRFieldAccess, IRIndex)):
            if isinstance(expr, IRFieldAccess) and expr.bit_field:
                return True
            expr = expr.obj
        return False

    def _validate_record_shapes(self) -> None:
        """Enforce the one IRStructField shape invariant (C2 schema)."""

        for declaration in self.module.struct_forwards:
            if not isinstance(declaration.is_union, bool):
                raise TypeError("IRStructForward.is_union requires bool")
        for struct in self.module.struct_defs:
            if not isinstance(struct.is_union, bool):
                raise TypeError("IRStructDef.is_union requires bool")
            if not struct.name:
                raise ValueError("an untagged record is legal only as an anonymous member")
            if not isinstance(struct.is_gpu_uniform_block, bool):
                raise TypeError("IRStructDef.is_gpu_uniform_block requires bool")
            self._validate_record(struct.fields, fam_allowed=not struct.is_union, plain=struct.is_gpu_uniform_block)
        for tagged in self.module.tagged_union_defs:
            for variant in tagged.variants:
                for value in variant.fields:
                    self._validate_plain_field(value, "tagged-union payload")
        for declaration in self.module.objective_c_classes:
            for value in declaration.fields:
                self._validate_plain_field(value, "Objective-C")

    def _validate_record(self, fields: list[IRStructField], *, fam_allowed: bool, plain: bool) -> None:
        """One record's members; a flexible array member only in a named struct."""

        named_before = False
        last = len(fields) - 1
        for index, value in enumerate(fields):
            if not isinstance(value, IRStructField):
                raise TypeError("a record's fields require IRStructField")
            if plain:
                self._validate_plain_field(value, "GPU")
            facets = (
                value.array_size is not None,
                value.is_unsized_array,
                value.bit_width is not None,
                value.record_fields is not None,
            )
            if sum(facets) > 1:
                raise ValueError(f"IRStructField '{value.name}' combines array, bit-field or record shapes")
            if value.name == "" and value.bit_width is None and value.record_fields is None:
                raise ValueError("an unnamed IRStructField must be a bit-field or an anonymous member")
            keyword = value.c_type.text if isinstance(value.c_type, CType) else ""
            if (value.record_fields is not None) != (keyword in ("struct", "union")):
                raise ValueError("an IRStructField record requires the C type 'struct' or 'union', and only it")
            if value.record_fields is not None:
                if not isinstance(value.record_fields, list) or not value.record_fields or value.name:
                    raise ValueError("an anonymous member is an unnamed field holding a non-empty record")
                self._validate_record(value.record_fields, fam_allowed=False, plain=plain)
            if value.is_unsized_array is not True and value.is_unsized_array is not False:
                raise TypeError("IRStructField.is_unsized_array requires bool")
            if value.is_unsized_array and (not fam_allowed or index != last or not named_before):
                raise ValueError(
                    "a flexible array member must be the last field of a named struct, after a named field"
                )
            if value.bit_width is not None:
                width = value.bit_width
                if isinstance(width, bool) or not isinstance(width, int) or width < 0:
                    raise TypeError("IRStructField.bit_width requires a non-negative int")
                if width == 0 and value.name:
                    raise ValueError("only an unnamed bit-field may have width 0")
                if keyword.removeprefix("const ") not in self._BIT_FIELD_TYPES:
                    raise ValueError(f"bit-field '{value.name}' requires an int or bool C type, got '{keyword}'")
            named_before = named_before or bool(value.name) or value.record_fields is not None

    @staticmethod
    def _validate_plain_field(value: IRStructField, owner: str) -> None:
        if value.record_fields is not None or value.is_unsized_array or value.bit_width is not None or not value.name:
            raise ValueError(f"{owner} fields cannot be anonymous members, flexible arrays or bit-fields")

    def validate_type_declarations(self) -> None:
        """Reject a stale optimizer-owned strict-C declaration order."""

        if not self.module.type_declaration_plan_is_current():
            self._raise_stale_type_declarations()

    @staticmethod
    def _raise_stale_type_declarations() -> None:
        raise ValueError(
            "IRModule.ordered_type_declarations is stale; "
            "call IROptimizer.refresh_type_declarations(module) after mutating "
            "type declarations"
        )

    def _validate_cleanup_slots(self) -> None:
        self._attached_cleanup_sites.clear()
        bodies = [(function.name, function.body) for function in self.module.function_defs]
        bodies.extend(
            (f"{declaration.name}::{method.selector}", method.body)
            for declaration in self.module.objective_c_classes
            for method in declaration.methods
        )
        for name, body in bodies:
            declarations: dict[int, IRCleanupSlot] = {}
            registrations: list[IRCall] = []
            for node in IRNode.walk_value(body):
                if isinstance(node, IRVarDecl) and node.cleanup_slot is not None:
                    metadata = node.cleanup_slot
                    self._validate_cleanup_declaration(node, metadata)
                    site = id(metadata)
                    if site in self._attached_cleanup_sites:
                        raise ValueError(f"cleanup metadata for {metadata.name!r} is attached more than once")
                    self._attached_cleanup_sites[site] = name
                    declarations[site] = metadata
                if isinstance(node, IRCall):
                    if isinstance(node.callee, str) and node.callee in self._REGISTER_ARITY:
                        registrations.append(node)
                    elif node.cleanup_slot is not None:
                        raise ValueError("cleanup metadata is attached to a non-registration call")
            self._validate_function_registrations(
                name,
                declarations,
                registrations,
            )

    def _validate_realtime_functions(self) -> None:
        """Backstop semantic realtime proofs against compiler-introduced IR."""

        for function in self.module.function_defs:
            if function.is_realtime:
                self._validate_realtime_function(function, (), frozenset())

    def _validate_realtime_function(self, function, path, visiting) -> None:
        if function.name in visiting:
            cycle = (*path, function.name)
            raise ValueError(f"IR realtime backstop rejected recursive call cycle via {' -> '.join(cycle)}")
        visiting = visiting | {function.name}
        path = (*path, function.name)
        labels = set()
        for node in IRNode.walk_value(function.body):
            if isinstance(node, IRLabel):
                labels.add(node.name)
            elif isinstance(node, IRGoto) and node.name in labels:
                raise ValueError(f"IR realtime backstop rejected backward goto '{node.name}' via {' -> '.join(path)}")
            if isinstance(node, (IRCxxNew, IRCxxDelete, IRCxxExceptionBoundary)):
                raise ValueError(f"IR realtime backstop rejected C++ lifetime operation via {' -> '.join(path)}")
            if isinstance(node, IRCast) and node.bridge:
                raise ValueError(f"IR realtime backstop rejected Objective-C ownership via {' -> '.join(path)}")
            if isinstance(
                node,
                (IRObjectiveCMessage, IRObjectiveCBlock, IRObjectiveCAutoreleasePool, IRObjectiveCExceptionBoundary),
            ):
                raise ValueError(f"IR realtime backstop rejected Objective-C operation via {' -> '.join(path)}")
            if isinstance(node, (IRWhile, IRDoWhile)):
                raise ValueError(f"IR realtime backstop rejected unbounded loop via {' -> '.join(path)}")
            if isinstance(node, IRFor):
                if not isinstance(node.realtime_bounded, bool):
                    raise TypeError("IRFor.realtime_bounded requires bool")
                if not node.realtime_bounded:
                    raise ValueError(f"IR realtime backstop rejected uncertified for loop via {' -> '.join(path)}")
            if isinstance(node, IRLiteral) and node.text.startswith(('"', 'L"', 'u"', 'U"', 'u8"')):
                raise ValueError(f"IR realtime backstop rejected string literal via {' -> '.join(path)}")
            if isinstance(node, IRFunctionRef):
                raise ValueError(f"IR realtime backstop rejected function value {node.name!r} via {' -> '.join(path)}")
            if not isinstance(node, IRCall):
                continue
            if not isinstance(node.realtime_provenance, str):
                raise TypeError("IRCall.realtime_provenance requires str")
            if not isinstance(node.callee, str) or not node.callee:
                if node.realtime_provenance != "typed-realtime-function":
                    raise ValueError(f"IR realtime backstop rejected indirect call via {' -> '.join(path)}")
                continue
            if node.realtime_provenance == "typed-realtime-function":
                raise ValueError(
                    "IR realtime backstop rejected typed-callable provenance on direct call "
                    f"{node.callee!r} via {' -> '.join(path)}"
                )
            if node.realtime_provenance:
                expected = self.module.realtime_intrinsic_targets.get(node.callee)
                if expected != node.realtime_provenance:
                    raise ValueError(
                        "IR realtime backstop rejected invalid intrinsic provenance "
                        f"{node.realtime_provenance!r} for {node.callee!r} via {' -> '.join(path)}"
                    )
            target = self._functions.get(node.callee)
            if target is None:
                if node.callee in self.module.realtime_safe_externals or node.realtime_provenance:
                    continue
                if self._pending is not None:
                    self._pending.append((self._pending_start, node.callee, path))
                    continue
                raise ValueError(
                    f"IR realtime backstop rejected external/runtime call {node.callee!r} via {' -> '.join(path)}"
                )
            self._validate_realtime_function(target, path, visiting)

    @staticmethod
    def _validate_cleanup_declaration(
        declaration: IRVarDecl,
        metadata: IRCleanupSlot,
    ) -> None:
        if metadata.name != declaration.name or metadata.c_type != declaration.c_type:
            raise ValueError(f"cleanup metadata does not describe slot {declaration.name!r}")
        if not declaration.is_volatile:
            raise ValueError(f"cleanup slot {declaration.name!r} is not volatile")

    def _validate_function_registrations(
        self,
        function_name: str,
        declarations: dict[int, IRCleanupSlot],
        registrations: list[IRCall],
    ) -> None:
        used_slots: set[int] = set()
        for call in registrations:
            metadata = self._validate_registration(call)
            if id(metadata) not in declarations:
                raise ValueError(
                    f"cleanup registration for {metadata.name!r} has no typed declaration in function {function_name!r}"
                )
            adapter = self._functions.get(metadata.take_function)
            if adapter is None or not adapter.is_static:
                raise ValueError(f"cleanup take adapter {metadata.take_function!r} is missing or non-static")
            used_slots.add(id(metadata))

        unused = declarations.keys() - used_slots
        if unused:
            names = ", ".join(sorted(declarations[site].name for site in unused))
            raise ValueError(f"cleanup slot metadata has no registration: {names}")

    def _validate_registration(self, call: IRCall) -> IRCleanupSlot:
        expected_arity = self._REGISTER_ARITY[call.callee]
        if call.helper_ref != call.callee or len(call.args) != expected_arity:
            raise ValueError(f"malformed {call.callee} call")
        metadata = call.cleanup_slot
        if metadata is None:
            raise ValueError(f"legacy untyped {call.callee} call")

        address = call.args[0]
        if (
            not isinstance(address, IRCast)
            or address.target_type.text != "void*"
            or not isinstance(address.expr, IRAddressOf)
            or not isinstance(address.expr.expr, IRVar)
            or address.expr.expr.name != metadata.name
        ):
            raise ValueError(f"cleanup slot {metadata.name!r} must use an opaque void* address")
        take = call.args[1]
        if not isinstance(take, IRFunctionRef) or take.name != metadata.take_function:
            raise ValueError(f"cleanup slot {metadata.name!r} has the wrong take adapter")
        return metadata


__all__ = ("IRVerifier",)
