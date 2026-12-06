"""Strict C11 CPU evaluator emitter for '@gpu(stage)' entries (stage-fusion.md)."""

from __future__ import annotations

from typing import ClassVar

from src.compiler.python.ir.nodes import (
    IRGpuEntry,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuOp,
    IRGpuScalar,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)


class GpuCpuStageCEmitter:
    """Emit a strict-C11 BtrcGpuCpuStageFn evaluator for one '@gpu(stage)' entry."""

    _SCALAR_C: ClassVar[dict[IRGpuScalar, str]] = {
        IRGpuScalar.BOOL: "bool",
        IRGpuScalar.UINT8: "uint8_t",
        IRGpuScalar.INT: "int32_t",
        IRGpuScalar.UINT: "uint32_t",
        IRGpuScalar.INT64: "int64_t",
        IRGpuScalar.UINT64: "uint64_t",
        IRGpuScalar.FLOAT: "float",
        IRGpuScalar.FLOAT16: "float",
        IRGpuScalar.BFLOAT16: "float",
    }

    _BIN_OPS: ClassVar[dict[IRGpuOp, str]] = {
        IRGpuOp.ADD: "+",
        IRGpuOp.SUB: "-",
        IRGpuOp.MUL: "*",
        IRGpuOp.DIV: "/",
        IRGpuOp.REM: "%",
        IRGpuOp.BIT_AND: "&",
        IRGpuOp.BIT_OR: "|",
        IRGpuOp.BIT_XOR: "^",
        IRGpuOp.SHL: "<<",
        IRGpuOp.SHR: ">>",
        IRGpuOp.LOGICAL_AND: "&&",
        IRGpuOp.LOGICAL_OR: "||",
        IRGpuOp.EQ: "==",
        IRGpuOp.NE: "!=",
        IRGpuOp.LT: "<",
        IRGpuOp.LE: "<=",
        IRGpuOp.GT: ">",
        IRGpuOp.GE: ">=",
    }

    def __init__(self, module: IRGpuModule, entry: IRGpuEntry) -> None:
        self._module = module
        self._entry = entry
        self._structs: dict[str, IRGpuStruct] = {module.structs[idx].name: module.structs[idx] for idx in entry.structs}
        self._lines: list[str] = []
        self._emitted_typedefs: set[str] = set()
        self._typedef_lines: list[str] = []
        self._indent = 0
        self._prefix = f"{entry.c_name}__cpu"
        self._values: dict[int, str] = {}
        self._types: dict[int, IRGpuType] = {}
        self._ref_kinds: dict[int, tuple[str, str, int, IRGpuType]] = {}
        self._local_names: list[str] = []
        self._function: IRGpuFunction | None = None
        self._is_entry = False
        self._case_open: list[bool] = []

    @classmethod
    def emit(cls, module: IRGpuModule, entry: IRGpuEntry) -> list[str]:
        return cls(module, entry)._emit()

    def _line(self, text: str) -> None:
        self._lines.append("    " * self._indent + text)

    def _ctype(self, ty: IRGpuType | None) -> str:
        if ty is None or ty.kind is IRGpuTypeKind.VOID:
            return "void"
        if ty.kind is IRGpuTypeKind.SCALAR:
            return self._SCALAR_C[ty.scalar]
        if ty.kind is IRGpuTypeKind.VECTOR:
            tag = f"{self._prefix}_v_{ty.scalar.value}_{ty.rows}"
            if tag not in self._emitted_typedefs:
                self._emitted_typedefs.add(tag)
                elem = self._SCALAR_C[ty.scalar]
                self._typedef_lines.append(f"typedef struct {tag} {{ {elem} v[{ty.rows}]; }} {tag};")
            return tag
        if ty.kind is IRGpuTypeKind.MATRIX:
            tag = f"{self._prefix}_m_{ty.scalar.value}_{ty.columns}x{ty.rows}"
            if tag not in self._emitted_typedefs:
                self._emitted_typedefs.add(tag)
                elem = self._SCALAR_C[ty.scalar]
                self._typedef_lines.append(f"typedef struct {tag} {{ {elem} c[{ty.columns}][{ty.rows}]; }} {tag};")
            return tag
        if ty.kind is IRGpuTypeKind.ARRAY:
            elem_c = self._ctype(ty.element)
            safe_elem = elem_c.replace(" ", "_")
            tag = f"{self._prefix}_a_{safe_elem}_{ty.length}"
            if tag not in self._emitted_typedefs:
                self._emitted_typedefs.add(tag)
                self._typedef_lines.append(f"typedef struct {tag} {{ {elem_c} e[{ty.length}]; }} {tag};")
            return tag
        if ty.kind is IRGpuTypeKind.STRUCT:
            st = self._structs[ty.struct_name]
            tag = f"{self._prefix}_s_{st.name}"
            if tag not in self._emitted_typedefs:
                self._emitted_typedefs.add(tag)
                field_decls = []
                for field in st.fields:
                    fc = self._ctype(field.type)
                    field_decls.append(f"{fc} {field.name};")
                body = " ".join(field_decls) if field_decls else "uint8_t _empty;"
                self._typedef_lines.append(f"typedef struct {tag} {{ {body} }} {tag};")
            return tag
        return "uint32_t"

    def _emit(self) -> list[str]:
        for idx in self._entry.structs:
            st = self._module.structs[idx]
            self._ctype(IRGpuType(IRGpuTypeKind.STRUCT, struct_name=st.name))
        self._ctype(IRGpuType(IRGpuTypeKind.VECTOR, IRGpuScalar.UINT, rows=3))

        for idx in self._entry.functions:
            if idx != self._entry.function_index:
                self._emit_function(self._module.functions[idx], is_entry=False)
        self._emit_function(self._module.functions[self._entry.function_index], is_entry=True)
        return [*self._typedef_lines, *self._lines]

    def _helper_name(self, index: int) -> str:
        return f"{self._prefix}_fn_{index}"

    def _emit_function(self, fn: IRGpuFunction, *, is_entry: bool) -> None:
        self._function = fn
        self._is_entry = is_entry
        self._values = {}
        self._types = {}
        self._ref_kinds = {}
        self._local_names = []
        self._case_open = []

        if is_entry:
            self._line(
                f"static void {self._prefix}("
                "uint32_t __x, uint32_t __y, void* __valueInOut, "
                "const void* __uniforms, const BtrcGpuBoundResource* __resources, uint32_t __resourceCount) {"
            )
            self._indent += 1
            self._line("(void)__x; (void)__y; (void)__uniforms; (void)__resources; (void)__resourceCount;")
            if fn.params:
                pt = self._ctype(fn.params[0].type)
                self._line(f"{pt} __p0;")
                self._line("memcpy(&__p0, __valueInOut, sizeof __p0);")
        else:
            ret_c = self._ctype(fn.return_type)
            params_c = [f"{self._ctype(s.type)} __p{i}" for i, s in enumerate(fn.params)]
            params_str = ", ".join(params_c) if params_c else "void"
            idx = self._module.functions.index(fn)
            self._line(f"static {ret_c} {self._helper_name(idx)}({params_str}) {{")
            self._indent += 1

        for i, slot in enumerate(fn.locals):
            lname = f"__loc_{i}"
            self._local_names.append(lname)
            self._line(f"{self._ctype(slot.type)} {lname}; memset(&{lname}, 0, sizeof {lname});")

        for inst in fn.instructions:
            self._emit_inst(inst)

        self._indent -= 1
        self._line("}")

    def _val(self, n: int) -> str:
        return self._values[n]

    def _def(self, inst: IRGpuInstruction, expr: str) -> None:
        name = f"__v{inst.result}"
        ct = self._ctype(inst.type)
        self._line(f"{ct} {name} = {expr};")
        self._values[inst.result] = name
        self._types[inst.result] = inst.type

    def _literal(self, inst: IRGpuInstruction) -> str:
        ty = inst.type
        text = inst.text
        if ty.scalar is IRGpuScalar.BOOL:
            return "true" if text == "true" else "false"
        if ty.scalar is IRGpuScalar.UINT:
            return f"((uint32_t){text.rstrip('uU')}u)"
        if ty.scalar is IRGpuScalar.UINT64:
            return f"((uint64_t){text.rstrip('uUlL')}ULL)"
        if ty.scalar is IRGpuScalar.INT64:
            return f"((int64_t){text.rstrip('lL')}LL)"
        if ty.scalar is IRGpuScalar.INT:
            return f"((int32_t)({text}))"
        if ty.scalar is IRGpuScalar.UINT8:
            return f"((uint8_t)({text.rstrip('uU')}u))"
        if ty.scalar in (IRGpuScalar.FLOAT, IRGpuScalar.FLOAT16, IRGpuScalar.BFLOAT16):
            t = text.rstrip("fF")
            if "." not in t and "e" not in t and "E" not in t:
                t += ".0"
            return f"{t}f"
        return text

    def _emit_inst(self, inst: IRGpuInstruction) -> None:
        op = inst.op
        if op is IRGpuOp.CONST:
            self._def(inst, self._literal(inst))
        elif op is IRGpuOp.PARAM:
            self._values[inst.result] = f"__p{inst.index}"
            self._types[inst.result] = inst.type
        elif op is IRGpuOp.INPUT:
            if inst.text == "global_id":
                ct = self._ctype(inst.type)
                self._def(inst, f"({ct}){{{{ __x, __y, 0u }}}}")
            else:
                ct = self._ctype(inst.type)
                self._def(inst, f"({ct}){{0}}")
        elif op is IRGpuOp.SPECIALIZATION:
            ct = self._ctype(inst.type)
            self._def(inst, f"({ct})0")
        elif op is IRGpuOp.REF_LOCAL:
            self._ref_kinds[inst.result] = ("lvalue", self._local_names[inst.index], 0, inst.type)
        elif op is IRGpuOp.REF_UNIFORM:
            st = self._structs[self._entry.uniform_struct]
            field = st.fields[inst.index]
            self._ref_kinds[inst.result] = ("uniform", "", field.offset, field.type)
        elif op is IRGpuOp.REF_BUFFER:
            self._ref_kinds[inst.result] = ("buffer", "", inst.index, inst.type)
        elif op is IRGpuOp.REF_FIELD:
            kind, expr, off, base_ty = self._ref_kinds[inst.operands[0]]
            st = self._structs[base_ty.struct_name]
            fld = st.fields[inst.index]
            if kind == "uniform":
                self._ref_kinds[inst.result] = ("uniform", "", off + fld.offset, fld.type)
            else:
                self._ref_kinds[inst.result] = ("lvalue", f"({expr}).{fld.name}", 0, fld.type)
        elif op is IRGpuOp.REF_INDEX:
            kind, expr, off, base_ty = self._ref_kinds[inst.operands[0]]
            idx_v = self._val(inst.operands[1])
            if kind == "uniform":
                elem_sz = self._elem_byte_size(inst.type)
                tmp = f"__uoff_{inst.result}"
                self._line(f"size_t {tmp} = (size_t){off}u + (size_t)({idx_v}) * (size_t){elem_sz}u;")
                self._ref_kinds[inst.result] = ("uniform_dyn", tmp, 0, inst.type)
            elif kind == "buffer":
                self._ref_kinds[inst.result] = ("zero", "", 0, inst.type)
            elif base_ty.kind is IRGpuTypeKind.ARRAY:
                self._ref_kinds[inst.result] = ("lvalue", f"({expr}).e[{idx_v}]", 0, inst.type)
            elif base_ty.kind is IRGpuTypeKind.VECTOR:
                self._ref_kinds[inst.result] = ("lvalue", f"({expr}).v[{idx_v}]", 0, inst.type)
            else:
                self._ref_kinds[inst.result] = ("lvalue", f"({expr}).c[{idx_v}]", 0, inst.type)
        elif op is IRGpuOp.REF_COMPONENT:
            kind, expr, off, _base_ty = self._ref_kinds[inst.operands[0]]
            if kind == "uniform":
                elem_sz = self._elem_byte_size(inst.type)
                self._ref_kinds[inst.result] = ("uniform", "", off + inst.index * elem_sz, inst.type)
            else:
                self._ref_kinds[inst.result] = ("lvalue", f"({expr}).v[{inst.index}]", 0, inst.type)
        elif op is IRGpuOp.LOAD:
            kind, expr, off, _ty = self._ref_kinds[inst.operands[0]]
            name = f"__v{inst.result}"
            ct = self._ctype(inst.type)
            if kind == "uniform":
                self._line(f"{ct} {name}; memset(&{name}, 0, sizeof {name});")
                self._line(
                    f"if (__uniforms != NULL) {{ memcpy(&{name}, ((const uint8_t*)__uniforms) + {off}u, sizeof {name}); }}"
                )
            elif kind == "uniform_dyn":
                self._line(f"{ct} {name}; memset(&{name}, 0, sizeof {name});")
                self._line(
                    f"if (__uniforms != NULL) {{ memcpy(&{name}, ((const uint8_t*)__uniforms) + {expr}, sizeof {name}); }}"
                )
            elif kind == "zero":
                self._line(f"{ct} {name}; memset(&{name}, 0, sizeof {name});")
            else:
                self._line(f"{ct} {name} = {expr};")
            self._values[inst.result] = name
            self._types[inst.result] = inst.type
        elif op is IRGpuOp.STORE:
            _kind, expr, _off, _ty = self._ref_kinds[inst.operands[0]]
            self._line(f"{expr} = {self._val(inst.operands[1])};")
        elif op in (IRGpuOp.NEG, IRGpuOp.NOT, IRGpuOp.BIT_NOT):
            sym = {IRGpuOp.NEG: "-", IRGpuOp.NOT: "!", IRGpuOp.BIT_NOT: "~"}[op]
            self._emit_unary(inst, sym)
        elif op in self._BIN_OPS:
            self._emit_binary(inst, self._BIN_OPS[op])
        elif op is IRGpuOp.SELECT:
            cond = self._val(inst.operands[0])
            a = self._val(inst.operands[1])
            b = self._val(inst.operands[2])
            cty = self._types[inst.operands[0]]
            if inst.type.kind is IRGpuTypeKind.VECTOR:
                ct = self._ctype(inst.type)
                parts = []
                for k in range(inst.type.rows):
                    cc = f"{cond}.v[{k}]" if cty.kind is IRGpuTypeKind.VECTOR else cond
                    parts.append(f"({cc} ? {a}.v[{k}] : {b}.v[{k}])")
                self._def(inst, f"({ct}){{{{ {', '.join(parts)} }}}}")
            else:
                self._def(inst, f"({cond} ? {a} : {b})")
        elif op is IRGpuOp.CONVERT:
            self._emit_convert(inst)
        elif op is IRGpuOp.BITCAST:
            name = f"__v{inst.result}"
            ct = self._ctype(inst.type)
            src = self._val(inst.operands[0])
            self._line(
                f"{ct} {name}; memset(&{name}, 0, sizeof {name}); memcpy(&{name}, &{src}, sizeof {name} < sizeof {src} ? sizeof {name} : sizeof {src});"
            )
            self._values[inst.result] = name
            self._types[inst.result] = inst.type
        elif op is IRGpuOp.SPLAT:
            ct = self._ctype(inst.type)
            src = self._val(inst.operands[0])
            elems = ", ".join([src] * inst.type.rows)
            self._def(inst, f"({ct}){{{{ {elems} }}}}")
        elif op is IRGpuOp.CONSTRUCT:
            ct = self._ctype(inst.type)
            args = [self._val(x) for x in inst.operands]
            if inst.type.kind is IRGpuTypeKind.VECTOR or inst.type.kind is IRGpuTypeKind.ARRAY:
                self._def(inst, f"({ct}){{{{ {', '.join(args)} }}}}")
            elif inst.type.kind is IRGpuTypeKind.MATRIX:
                cols = [
                    f"{{ {', '.join(f'{args[c]}.v[{r}]' for r in range(inst.type.rows))} }}"
                    for c in range(inst.type.columns)
                ]
                self._def(inst, f"({ct}){{{{ {', '.join(cols)} }}}}")
            else:
                self._def(inst, f"({ct}){{ {', '.join(args)} }}")
        elif op is IRGpuOp.EXTRACT:
            src = self._val(inst.operands[0])
            sty = self._types[inst.operands[0]]
            if sty.kind is IRGpuTypeKind.VECTOR:
                self._def(inst, f"{src}.v[{inst.index}]")
            elif sty.kind is IRGpuTypeKind.ARRAY:
                self._def(inst, f"{src}.e[{inst.index}]")
            elif sty.kind is IRGpuTypeKind.STRUCT:
                fld = self._structs[sty.struct_name].fields[inst.index]
                self._def(inst, f"{src}.{fld.name}")
            elif sty.kind is IRGpuTypeKind.MATRIX:
                ct = self._ctype(inst.type)
                elems = ", ".join(f"{src}.c[{inst.index}][{r}]" for r in range(sty.rows))
                self._def(inst, f"({ct}){{{{ {elems} }}}}")
        elif op is IRGpuOp.SWIZZLE:
            src = self._val(inst.operands[0])
            idx_map = {"x": 0, "y": 1, "z": 2, "w": 3, "r": 0, "g": 1, "b": 2, "a": 3}
            if inst.type.kind is IRGpuTypeKind.SCALAR:
                self._def(inst, f"{src}.v[{idx_map[inst.text[0]]}]")
            else:
                ct = self._ctype(inst.type)
                elems = ", ".join(f"{src}.v[{idx_map[ch]}]" for ch in inst.text)
                self._def(inst, f"({ct}){{{{ {elems} }}}}")
        elif op is IRGpuOp.MAT_MUL:
            self._emit_matmul(inst)
        elif op is IRGpuOp.BUILTIN:
            self._emit_builtin(inst)
        elif op is IRGpuOp.CALL:
            args = ", ".join(self._val(x) for x in inst.operands)
            call_expr = f"{self._helper_name(inst.index)}({args})"
            if inst.result:
                self._def(inst, call_expr)
            else:
                self._line(call_expr + ";")
        elif op in (IRGpuOp.TEXTURE_SIZE, IRGpuOp.TEXTURE_LOAD, IRGpuOp.TEXTURE_SAMPLE, IRGpuOp.TEXTURE_SAMPLE_LEVEL):
            ct = self._ctype(inst.type)
            self._def(inst, f"({ct}){{0}}")
        elif op is IRGpuOp.IF:
            self._line(f"if ({self._val(inst.operands[0])}) {{")
            self._indent += 1
        elif op is IRGpuOp.ELSE:
            self._indent -= 1
            self._line("} else {")
            self._indent += 1
        elif op is IRGpuOp.END_IF:
            self._indent -= 1
            self._line("}")
        elif op is IRGpuOp.LOOP:
            self._line("for (;;) {")
            self._indent += 1
        elif op is IRGpuOp.END_LOOP:
            self._indent -= 1
            self._line("}")
        elif op is IRGpuOp.BREAK:
            self._line("break;")
        elif op is IRGpuOp.CONTINUE:
            self._line("continue;")
        elif op is IRGpuOp.SWITCH:
            self._line(f"switch ({self._val(inst.operands[0])}) {{")
            self._indent += 1
            self._case_open.append(False)
        elif op is IRGpuOp.CASE:
            if self._case_open and self._case_open[-1]:
                self._indent -= 1
                self._line("}")
            labels = " ".join(f"case {lbl.strip()}:" for lbl in inst.text.split(","))
            self._line(f"{labels} {{")
            self._indent += 1
            if self._case_open:
                self._case_open[-1] = True
        elif op is IRGpuOp.DEFAULT:
            if self._case_open and self._case_open[-1]:
                self._indent -= 1
                self._line("}")
            self._line("default: {")
            self._indent += 1
            if self._case_open:
                self._case_open[-1] = True
        elif op is IRGpuOp.SWITCH_BREAK:
            self._line("break;")
        elif op is IRGpuOp.END_SWITCH:
            if self._case_open and self._case_open.pop():
                self._indent -= 1
                self._line("}")
            self._indent -= 1
            self._line("}")
        elif op is IRGpuOp.RETURN:
            if self._is_entry:
                if inst.operands:
                    v = self._val(inst.operands[0])
                    self._line(f"memcpy(__valueInOut, &{v}, sizeof {v});")
                self._line("return;")
            else:
                if inst.operands:
                    self._line(f"return {self._val(inst.operands[0])};")
                else:
                    self._line("return;")

    def _elem_byte_size(self, ty: IRGpuType) -> int:
        if ty.kind is IRGpuTypeKind.SCALAR:
            return {
                IRGpuScalar.BOOL: 4,
                IRGpuScalar.UINT8: 1,
                IRGpuScalar.INT: 4,
                IRGpuScalar.UINT: 4,
                IRGpuScalar.INT64: 8,
                IRGpuScalar.UINT64: 8,
                IRGpuScalar.FLOAT: 4,
                IRGpuScalar.FLOAT16: 2,
                IRGpuScalar.BFLOAT16: 2,
            }[ty.scalar]
        if ty.kind is IRGpuTypeKind.VECTOR:
            return self._elem_byte_size(IRGpuType(IRGpuTypeKind.SCALAR, ty.scalar)) * ty.rows
        if ty.kind is IRGpuTypeKind.STRUCT:
            return self._structs[ty.struct_name].size
        return 4

    def _emit_unary(self, inst: IRGpuInstruction, sym: str) -> None:
        a = self._val(inst.operands[0])
        if inst.type.kind is IRGpuTypeKind.VECTOR:
            ct = self._ctype(inst.type)
            elems = ", ".join(f"({sym}{a}.v[{k}])" for k in range(inst.type.rows))
            self._def(inst, f"({ct}){{{{ {elems} }}}}")
        else:
            self._def(inst, f"({sym}{a})")

    def _emit_binary(self, inst: IRGpuInstruction, sym: str) -> None:
        a = self._val(inst.operands[0])
        b = self._val(inst.operands[1])
        aty = self._types[inst.operands[0]]
        if inst.type.kind is IRGpuTypeKind.VECTOR:
            ct = self._ctype(inst.type)
            elems = ", ".join(f"({a}.v[{k}] {sym} {b}.v[{k}])" for k in range(inst.type.rows))
            self._def(inst, f"({ct}){{{{ {elems} }}}}")
        elif aty.kind is IRGpuTypeKind.VECTOR and inst.type.kind is IRGpuTypeKind.SCALAR:
            comb = " && " if sym == "==" else " || "
            expr = comb.join(f"({a}.v[{k}] {sym} {b}.v[{k}])" for k in range(aty.rows))
            self._def(inst, f"({expr})")
        else:
            if inst.op is IRGpuOp.REM and inst.type.scalar in (
                IRGpuScalar.FLOAT,
                IRGpuScalar.FLOAT16,
                IRGpuScalar.BFLOAT16,
            ):
                self._def(inst, f"fmodf({a}, {b})")
            else:
                self._def(inst, f"({a} {sym} {b})")

    def _emit_convert(self, inst: IRGpuInstruction) -> None:
        src = self._val(inst.operands[0])
        dst_ty = inst.type
        if dst_ty.kind is IRGpuTypeKind.VECTOR:
            ct = self._ctype(dst_ty)
            ec = self._SCALAR_C[dst_ty.scalar]
            elems = ", ".join(f"(({ec}){src}.v[{k}])" for k in range(dst_ty.rows))
            self._def(inst, f"({ct}){{{{ {elems} }}}}")
        else:
            ec = self._SCALAR_C[dst_ty.scalar]
            self._def(inst, f"(({ec})({src}))")

    def _emit_matmul(self, inst: IRGpuInstruction) -> None:
        a = self._val(inst.operands[0])
        b = self._val(inst.operands[1])
        aty = self._types[inst.operands[0]]
        bty = self._types[inst.operands[1]]
        ct = self._ctype(inst.type)
        if inst.type.kind is IRGpuTypeKind.VECTOR and aty.kind is IRGpuTypeKind.MATRIX:
            elems = []
            for r in range(aty.rows):
                terms = " + ".join(f"({a}.c[{c}][{r}] * {b}.v[{c}])" for c in range(aty.columns))
                elems.append(f"({terms})")
            self._def(inst, f"({ct}){{{{ {', '.join(elems)} }}}}")
        elif inst.type.kind is IRGpuTypeKind.MATRIX:
            cols = []
            for c in range(bty.columns):
                rows = []
                for r in range(aty.rows):
                    terms = " + ".join(f"({a}.c[{k}][{r}] * {b}.c[{c}][{k}])" for k in range(aty.columns))
                    rows.append(f"({terms})")
                cols.append(f"{{ {', '.join(rows)} }}")
            self._def(inst, f"({ct}){{{{ {', '.join(cols)} }}}}")
        else:
            self._def(inst, f"({ct}){{0}}")

    def _scalar_builtin(self, name: str, args: list[str], scalar: IRGpuScalar) -> str:
        is_float = scalar in (IRGpuScalar.FLOAT, IRGpuScalar.FLOAT16, IRGpuScalar.BFLOAT16)
        if name == "abs":
            return f"fabsf({args[0]})" if is_float else f"({args[0]} < 0 ? -{args[0]} : {args[0]})"
        if name == "min":
            return f"fminf({args[0]}, {args[1]})" if is_float else f"({args[0]} < {args[1]} ? {args[0]} : {args[1]})"
        if name == "max":
            return f"fmaxf({args[0]}, {args[1]})" if is_float else f"({args[0]} > {args[1]} ? {args[0]} : {args[1]})"
        if name == "clamp":
            if is_float:
                return f"fminf(fmaxf({args[0]}, {args[1]}), {args[2]})"
            return f"({args[0]} < {args[1]} ? {args[1]} : ({args[0]} > {args[2]} ? {args[2]} : {args[0]}))"
        if name == "saturate":
            return f"fminf(fmaxf({args[0]}, 0.0f), 1.0f)"
        if name in ("mix", "lerp"):
            return f"({args[0]} + ({args[1]} - {args[0]}) * {args[2]})"
        if name == "step":
            return f"({args[1]} < {args[0]} ? 0.0f : 1.0f)"
        if name == "smoothstep":
            e0, e1, x = args
            t = f"fminf(fmaxf(({x} - {e0}) / ({e1} - {e0}), 0.0f), 1.0f)"
            return f"({t} * {t} * (3.0f - 2.0f * {t}))"
        if name == "fract":
            return f"({args[0]} - floorf({args[0]}))"
        if name == "rsqrt":
            return f"(1.0f / sqrtf({args[0]}))"
        if name == "sign":
            return (
                f"({args[0]} > 0.0f ? 1.0f : ({args[0]} < 0.0f ? -1.0f : 0.0f))"
                if is_float
                else f"({args[0]} > 0 ? 1 : ({args[0]} < 0 ? -1 : 0))"
            )
        if name == "fma":
            return f"fmaf({args[0]}, {args[1]}, {args[2]})"
        unary_map = {
            "floor": "floorf",
            "ceil": "ceilf",
            "round": "roundf",
            "trunc": "truncf",
            "sqrt": "sqrtf",
            "exp": "expf",
            "exp2": "exp2f",
            "log": "logf",
            "log2": "log2f",
            "sin": "sinf",
            "cos": "cosf",
            "tan": "tanf",
            "asin": "asinf",
            "acos": "acosf",
            "atan": "atanf",
            "sinh": "sinhf",
            "cosh": "coshf",
            "tanh": "tanhf",
        }
        if name in unary_map:
            return f"{unary_map[name]}({args[0]})"
        if name == "pow":
            return f"powf({args[0]}, {args[1]})"
        if name == "atan2":
            return f"atan2f({args[0]}, {args[1]})"
        return args[0] if args else "0"

    def _emit_builtin(self, inst: IRGpuInstruction) -> None:
        name = inst.text
        ops = [self._val(x) for x in inst.operands]
        otys = [self._types[x] for x in inst.operands]
        if name == "dot":
            n = otys[0].rows
            expr = " + ".join(f"({ops[0]}.v[{k}] * {ops[1]}.v[{k}])" for k in range(n))
            self._def(inst, f"({expr})")
            return
        if name == "length":
            n = otys[0].rows
            expr = " + ".join(f"({ops[0]}.v[{k}] * {ops[0]}.v[{k}])" for k in range(n))
            self._def(inst, f"sqrtf({expr})")
            return
        if name == "distance":
            n = otys[0].rows
            expr = " + ".join(
                f"(({ops[0]}.v[{k}] - {ops[1]}.v[{k}]) * ({ops[0]}.v[{k}] - {ops[1]}.v[{k}]))" for k in range(n)
            )
            self._def(inst, f"sqrtf({expr})")
            return
        if name == "normalize":
            n = otys[0].rows
            ct = self._ctype(inst.type)
            sq = " + ".join(f"({ops[0]}.v[{k}] * {ops[0]}.v[{k}])" for k in range(n))
            ln = f"__len_{inst.result}"
            self._line(f"float {ln} = sqrtf({sq});")
            elems = ", ".join(f"({ln} > 0.0f ? {ops[0]}.v[{k}] / {ln} : 0.0f)" for k in range(n))
            self._def(inst, f"({ct}){{{{ {elems} }}}}")
            return
        if name == "cross":
            ct = self._ctype(inst.type)
            a, b = ops[0], ops[1]
            self._def(
                inst,
                f"({ct}){{{{ ({a}.v[1]*{b}.v[2] - {a}.v[2]*{b}.v[1]), ({a}.v[2]*{b}.v[0] - {a}.v[0]*{b}.v[2]), ({a}.v[0]*{b}.v[1] - {a}.v[1]*{b}.v[0]) }}}}",
            )
            return
        if name == "pack4x8unorm":
            v = ops[0]
            parts = [
                f"(((uint32_t)roundf(fminf(fmaxf({v}.v[{k}], 0.0f), 1.0f) * 255.0f)) << {k * 8}u)" for k in range(4)
            ]
            self._def(inst, f"({' | '.join(parts)})")
            return
        if name == "unpack4x8unorm":
            ct = self._ctype(inst.type)
            u = ops[0]
            parts = [f"(((float)(({u} >> {k * 8}u) & 0xFFu)) / 255.0f)" for k in range(4)]
            self._def(inst, f"({ct}){{{{ {', '.join(parts)} }}}}")
            return
        if inst.type.kind is IRGpuTypeKind.VECTOR:
            ct = self._ctype(inst.type)
            elems = []
            for k in range(inst.type.rows):
                cargs = [
                    f"{op}.v[{k}]" if ty.kind is IRGpuTypeKind.VECTOR else op for op, ty in zip(ops, otys, strict=True)
                ]
                elems.append(self._scalar_builtin(name, cargs, inst.type.scalar))
            self._def(inst, f"({ct}){{{{ {', '.join(elems)} }}}}")
        else:
            self._def(inst, self._scalar_builtin(name, ops, inst.type.scalar))
