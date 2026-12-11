"""Single-source dual CPU/GPU lowering and compile-time drift enforcement for ``@dsp``."""

from __future__ import annotations

import copy
import os
from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Protocol

from src.compiler.python.analyzer.program import STRING_CONSTANT_NODES
from src.compiler.python.syntax.ast import generated as ast

if TYPE_CHECKING:
    from src.compiler.python.analyzer.program import AnalysisSession, DeclarationIndex

DSP_MATH_CPU: Mapping[str, str] = MappingProxyType(
    {
        "tanh": "tanhf",
        "sin": "sinf",
        "cos": "cosf",
        "tan": "tanf",
        "asin": "asinf",
        "acos": "acosf",
        "atan": "atanf",
        "atan2": "atan2f",
        "sinh": "sinhf",
        "cosh": "coshf",
        "exp": "expf",
        "log": "logf",
        "log2": "log2f",
        "sqrt": "sqrtf",
        "fabs": "fabsf",
        "fmax": "fmaxf",
        "fmin": "fminf",
        "floor": "floorf",
        "ceil": "ceilf",
        "pow": "powf",
    }
)

DSP_MATH_GPU: Mapping[str, str] = MappingProxyType(
    {
        "tanh": "tanh",
        "sin": "sin",
        "cos": "cos",
        "tan": "tan",
        "asin": "asin",
        "acos": "acos",
        "atan": "atan",
        "atan2": "atan2",
        "sinh": "sinh",
        "cosh": "cosh",
        "exp": "exp",
        "log": "log",
        "log2": "log2",
        "sqrt": "sqrt",
        "fabs": "abs",
        "fmax": "max",
        "fmin": "min",
        "fclamp": "clamp",
        "floor": "floor",
        "ceil": "ceil",
        "pow": "pow",
    }
)

DSP_CMATH_TO_GPU: Mapping[str, str] = MappingProxyType(
    {
        "tanhf": "tanh",
        "sinf": "sin",
        "cosf": "cos",
        "tanf": "tan",
        "asinf": "asin",
        "acosf": "acos",
        "atanf": "atan",
        "atan2f": "atan2",
        "sinhf": "sinh",
        "coshf": "cosh",
        "expf": "exp",
        "logf": "log",
        "log2f": "log2",
        "sqrtf": "sqrt",
        "fabsf": "abs",
        "fmaxf": "max",
        "fminf": "min",
        "floorf": "floor",
        "ceilf": "ceil",
        "powf": "pow",
    }
)

PORTABLE_DSP_SCALARS = frozenset(
    {
        "float",
        "int",
        "uint",
        "bool",
        "Float2",
        "Float3",
        "Float4",
        "Int2",
        "Int3",
        "Int4",
        "UInt2",
        "UInt3",
        "UInt4",
    }
)

PORTABLE_DSP_KERNEL_INTRINSICS = (
    frozenset(DSP_MATH_CPU.values())
    | frozenset(DSP_MATH_GPU.values())
    | frozenset(
        {
            "Float2",
            "Float3",
            "Float4",
            "Int2",
            "Int3",
            "Int4",
            "UInt2",
            "UInt3",
            "UInt4",
            "floatBitsToUint",
            "uintBitsToFloat",
            "fma",
            "mix",
            "step",
            "smoothstep",
            "fract",
            "sign",
            "saturate",
        }
    )
)

DSP_BUFFER_TYPES = frozenset({"ReadBuffer", "WriteBuffer", "ReadWriteBuffer"})

_FORBIDDEN_ALLOC_CALLS = frozenset({"malloc", "calloc", "realloc", "aligned_alloc", "free", "strdup", "strndup"})
_FORBIDDEN_LOCK_CALLS = frozenset(
    {
        "pthread_mutex_lock",
        "pthread_mutex_trylock",
        "pthread_mutex_unlock",
        "pthread_cond_wait",
        "pthread_cond_signal",
    }
)
_FORBIDDEN_LOG_CALLS = frozenset({"print", "printf", "fprintf", "vprintf", "vfprintf", "syslog"})
_FORBIDDEN_BLOCKING_CALLS = frozenset({"sleep", "usleep", "nanosleep", "wait", "waitpid", "pthread_join", "thrd_join"})
_FORBIDDEN_IO_CALLS = frozenset(
    {
        "open",
        "close",
        "read",
        "write",
        "pread",
        "pwrite",
        "fopen",
        "fclose",
        "fread",
        "fwrite",
        "socket",
        "accept",
        "connect",
        "recv",
        "send",
    }
)
_FORBIDDEN_PLATFORM_RECEIVERS = frozenset(
    {
        "AppKit",
        "CoreAudio",
        "Metal",
        "Vulkan",
        "Win32",
        "Console",
        "Terminal",
        "PTYProcess",
        "FileSystem",
        "Path",
        "Directory",
        "Process",
        "ChildProcess",
        "BackgroundProcess",
        "PipeProcess",
        "UnixShell",
        "TCPStream",
        "TCPListener",
        "HTTPClient",
        "App",
        "Window",
        "Native",
        "UI",
        "UIWindow",
        "UINode",
        "Mutex",
        "Thread",
    }
)
_FORBIDDEN_STDLIB_SUBPATHS = (
    "/stdlib/UI/",
    "/stdlib/System/FileSystem/",
    "/stdlib/System/FileSystem.btrc",
    "/stdlib/System/Process/",
    "/stdlib/System/Process.btrc",
    "/stdlib/System/Terminal/",
    "/stdlib/Net/",
    "/stdlib/Hardware/",
)


class SyntheticFunctionRegistry(Protocol):
    """The declaration registry surface DSP lowering uses: it registers the
    GPU kernels it synthesizes."""

    def register_synthetic_function(self, declaration: ast.FunctionDecl) -> None: ...


class DspLowerer:
    """Dual-lower ``@dsp(elementwise)`` and ``@dsp(per_track)`` into CPU + ``@gpu(compute)``."""

    def __init__(
        self, session: AnalysisSession, index: DeclarationIndex, declarations: SyntheticFunctionRegistry
    ) -> None:
        self.session = session
        self.index = index
        self.declarations = declarations
        self.synthesized_gpu_names: set[str] = set()
        self.per_track_buffer_params: dict[str, set[str]] = {}

    def lower_program(self, program: ast.Program) -> None:
        synthetic: list[ast.FunctionDecl] = []
        for decl in list(program.declarations):
            with self.session.source(getattr(decl, "source_file", None)):
                if isinstance(decl, ast.FunctionDecl) and decl.body is not None:
                    if decl.dsp_mode == "elementwise":
                        companion = self._lower_elementwise(decl)
                        if companion is not None:
                            synthetic.append(companion)
                    elif decl.dsp_mode == "per_track":
                        companion = self._lower_per_track(decl)
                        if companion is not None:
                            synthetic.append(companion)
                    elif decl.dsp_mode in {"graph", "override"}:
                        self._rewrite_math_calls(decl.body, {"tanh": "tanhf", "sinh": "sinhf", "cosh": "coshf"})
                elif isinstance(decl, ast.ClassDecl):
                    for member in decl.members:
                        if isinstance(member, ast.MethodDecl) and member.body is not None:
                            effective = member.dsp_mode or (decl.dsp_mode if not member.is_constructor else "")
                            if effective in {"graph", "override"}:
                                self._rewrite_math_calls(
                                    member.body, {"tanh": "tanhf", "sinh": "sinhf", "cosh": "coshf"}
                                )
        for synth in synthetic:
            program.declarations.append(synth)
            self.declarations.register_synthetic_function(synth)
            self.synthesized_gpu_names.add(synth.name)

    def _is_portable_value_type(self, type_expr: ast.TypeExpr | None) -> bool:
        if type_expr is None:
            return False
        if type_expr.pointer_depth > 0 or type_expr.is_array or type_expr.is_nullable:
            return False
        if type_expr.generic_args:
            return False
        if type_expr.base in PORTABLE_DSP_SCALARS:
            return True
        return type_expr.base in self.index.struct_table

    def _is_dsp_buffer_type(self, type_expr: ast.TypeExpr | None) -> bool:
        if type_expr is None:
            return False
        if type_expr.pointer_depth > 0 or type_expr.is_array or type_expr.is_nullable:
            return False
        return (
            type_expr.base in DSP_BUFFER_TYPES
            and len(type_expr.generic_args) == 1
            and self._is_portable_value_type(type_expr.generic_args[0])
        )

    @staticmethod
    def _fresh_param_name(used: set[str], base: str) -> str:
        if base not in used:
            used.add(base)
            return base
        index = 0
        while f"{base}_{index}" in used:
            index += 1
        name = f"{base}_{index}"
        used.add(name)
        return name

    def _lower_elementwise(self, decl: ast.FunctionDecl) -> ast.FunctionDecl | None:
        if (
            decl.return_type.base != "float"
            or decl.return_type.pointer_depth > 0
            or decl.return_type.is_array
            or decl.return_type.is_nullable
            or not decl.params
            or decl.params[0].type.base != "float"
            or decl.params[0].type.pointer_depth > 0
            or decl.params[0].type.is_array
            or decl.params[0].type.is_nullable
            or any(not self._is_portable_value_type(p.type) for p in decl.params[1:])
        ):
            self.session.error(
                f"E_DSP_ELEMENTWISE_SIGNATURE: @dsp(elementwise) function '{decl.name}' must have signature "
                "'float fn(float x, ...)' with portable scalar/struct uniform parameters",
                decl.line,
                decl.col,
            )
            return None

        used_names = {p.name for p in decl.params}
        el_name = self._fresh_param_name(used_names, "dsp_el")
        in_name = self._fresh_param_name(used_names, "dsp_in")
        out_name = self._fresh_param_name(used_names, "dsp_out")
        idx_name = self._fresh_param_name(used_names, "dsp_idx")

        gpu_body = copy.deepcopy(decl.body)
        self._rewrite_math_calls(gpu_body, DSP_MATH_GPU)
        self._rewrite_elementwise_returns(gpu_body, out_name, idx_name)

        idx_decl = ast.VarDeclStmt(
            type=ast.TypeExpr(base="int", line=decl.line, col=decl.col),
            name=idx_name,
            initializer=ast.FieldAccessExpr(
                obj=ast.Identifier(name=el_name, line=decl.line, col=decl.col),
                field="index",
                arrow=False,
                optional=False,
                line=decl.line,
                col=decl.col,
            ),
            line=decl.line,
            col=decl.col,
            name_line=decl.line,
            name_col=decl.col,
        )
        sample_decl = ast.VarDeclStmt(
            type=ast.TypeExpr(base="float", line=decl.line, col=decl.col),
            name=decl.params[0].name,
            initializer=ast.IndexExpr(
                obj=ast.Identifier(name=in_name, line=decl.line, col=decl.col),
                index=ast.Identifier(name=idx_name, line=decl.line, col=decl.col),
                line=decl.line,
                col=decl.col,
            ),
            line=decl.line,
            col=decl.col,
            name_line=decl.line,
            name_col=decl.col,
        )
        gpu_body.statements = [idx_decl, sample_decl, *gpu_body.statements]

        gpu_params = [
            ast.Param(
                type=ast.TypeExpr(base="ElementIndex", line=decl.line, col=decl.col),
                name=el_name,
                line=decl.line,
                col=decl.col,
                name_line=decl.line,
                name_col=decl.col,
            ),
            ast.Param(
                type=ast.TypeExpr(
                    base="ReadBuffer",
                    generic_args=[ast.TypeExpr(base="float", line=decl.line, col=decl.col)],
                    line=decl.line,
                    col=decl.col,
                ),
                name=in_name,
                line=decl.line,
                col=decl.col,
                name_line=decl.line,
                name_col=decl.col,
            ),
            ast.Param(
                type=ast.TypeExpr(
                    base="ReadWriteBuffer",
                    generic_args=[ast.TypeExpr(base="float", line=decl.line, col=decl.col)],
                    line=decl.line,
                    col=decl.col,
                ),
                name=out_name,
                line=decl.line,
                col=decl.col,
                name_line=decl.line,
                name_col=decl.col,
            ),
            *(copy.deepcopy(p) for p in decl.params[1:]),
        ]

        companion = ast.FunctionDecl(
            return_type=ast.TypeExpr(base="void", line=decl.line, col=decl.col),
            name=f"{decl.name}__dsp_gpu",
            params=gpu_params,
            body=gpu_body,
            gpu=ast.GpuStage(kind="compute", workgroup=[], line=decl.line, col=decl.col),
            is_realtime=False,
            dsp_mode="",
            line=decl.line,
            col=decl.col,
            name_line=decl.name_line,
            name_col=decl.name_col,
            source_file=decl.source_file,
        )

        self._rewrite_math_calls(decl.body, DSP_MATH_CPU, cpu_clamp=True)
        return companion

    def _lower_per_track(self, decl: ast.FunctionDecl) -> ast.FunctionDecl | None:
        has_buffer = any(self._is_dsp_buffer_type(p.type) for p in decl.params[1:])
        valid_rest = all(
            self._is_dsp_buffer_type(p.type) or self._is_portable_value_type(p.type) for p in decl.params[1:]
        )
        if (
            decl.return_type.base != "void"
            or decl.return_type.pointer_depth > 0
            or decl.return_type.is_array
            or len(decl.params) < 2
            or decl.params[0].type.base != "int"
            or decl.params[0].type.pointer_depth > 0
            or decl.params[0].type.is_array
            or not has_buffer
            or not valid_rest
        ):
            self.session.error(
                f"E_DSP_PER_TRACK_SIGNATURE: @dsp(per_track) function '{decl.name}' must have signature "
                "'void fn(int track, ... ReadBuffer<T> / WriteBuffer<T> / ReadWriteBuffer<T> ...)'",
                decl.line,
                decl.col,
            )
            return None

        used_names = {p.name for p in decl.params}
        el_name = self._fresh_param_name(used_names, "dsp_el")
        gpu_body = copy.deepcopy(decl.body)
        self._rewrite_math_calls(gpu_body, DSP_MATH_GPU)
        track_decl = ast.VarDeclStmt(
            type=ast.TypeExpr(base="int", line=decl.line, col=decl.col),
            name=decl.params[0].name,
            initializer=ast.FieldAccessExpr(
                obj=ast.Identifier(name=el_name, line=decl.line, col=decl.col),
                field="index",
                arrow=False,
                optional=False,
                line=decl.line,
                col=decl.col,
            ),
            line=decl.line,
            col=decl.col,
            name_line=decl.line,
            name_col=decl.col,
        )
        gpu_body.statements = [track_decl, *gpu_body.statements]

        gpu_params = [
            ast.Param(
                type=ast.TypeExpr(base="ElementIndex", line=decl.line, col=decl.col),
                name=el_name,
                line=decl.line,
                col=decl.col,
                name_line=decl.line,
                name_col=decl.col,
            )
        ]
        buffer_param_names: set[str] = set()
        has_array_class = "Array" in self.index.class_table
        for param in decl.params[1:]:
            gpu_param = copy.deepcopy(param)
            if gpu_param.type.base == "WriteBuffer":
                gpu_param.type.base = "ReadWriteBuffer"
            gpu_params.append(gpu_param)
            if self._is_dsp_buffer_type(param.type):
                buffer_param_names.add(param.name)
                elem = copy.deepcopy(param.type.generic_args[0])
                if has_array_class:
                    param.type = ast.TypeExpr(
                        base="Array",
                        generic_args=[elem],
                        line=param.type.line,
                        col=param.type.col,
                    )
                else:
                    elem.pointer_depth = elem.pointer_depth + 1
                    param.type = elem

        self.per_track_buffer_params[decl.name] = buffer_param_names
        self._rewrite_math_calls(decl.body, DSP_MATH_CPU, cpu_clamp=True)

        return ast.FunctionDecl(
            return_type=ast.TypeExpr(base="void", line=decl.line, col=decl.col),
            name=f"{decl.name}__dsp_gpu",
            params=gpu_params,
            body=gpu_body,
            gpu=ast.GpuStage(kind="compute", workgroup=[], line=decl.line, col=decl.col),
            is_realtime=False,
            dsp_mode="",
            line=decl.line,
            col=decl.col,
            name_line=decl.name_line,
            name_col=decl.name_col,
            source_file=decl.source_file,
        )

    def _rewrite_elementwise_returns(self, node, out_name: str, idx_name: str) -> None:
        if node is None:
            return
        if isinstance(node, ast.Block):
            new_stmts = []
            for stmt in node.statements:
                if isinstance(stmt, ast.ReturnStmt) and stmt.value is not None:
                    assign = ast.ExprStmt(
                        expr=ast.AssignExpr(
                            target=ast.IndexExpr(
                                obj=ast.Identifier(name=out_name, line=stmt.line, col=stmt.col),
                                index=ast.Identifier(name=idx_name, line=stmt.line, col=stmt.col),
                                line=stmt.line,
                                col=stmt.col,
                            ),
                            op="=",
                            value=stmt.value,
                            line=stmt.line,
                            col=stmt.col,
                        ),
                        line=stmt.line,
                        col=stmt.col,
                    )
                    new_stmts.append(assign)
                    new_stmts.append(ast.ReturnStmt(value=None, line=stmt.line, col=stmt.col))
                else:
                    self._rewrite_elementwise_returns(stmt, out_name, idx_name)
                    new_stmts.append(stmt)
            node.statements = new_stmts
            return
        if isinstance(node, ast.IfStmt):
            self._rewrite_elementwise_returns(node.then_block, out_name, idx_name)
            if isinstance(node.else_block, ast.ElseBlock):
                self._rewrite_elementwise_returns(node.else_block.body, out_name, idx_name)
            elif isinstance(node.else_block, ast.ElseIf):
                self._rewrite_elementwise_returns(node.else_block.if_stmt, out_name, idx_name)
        elif isinstance(node, (ast.WhileStmt, ast.DoWhileStmt, ast.CForStmt, ast.ForInStmt)):
            self._rewrite_elementwise_returns(node.body, out_name, idx_name)
        elif isinstance(node, ast.SwitchStmt):
            for clause in node.cases:
                temp_block = ast.Block(statements=clause.body, line=clause.line, col=clause.col)
                self._rewrite_elementwise_returns(temp_block, out_name, idx_name)
                clause.body = temp_block.statements

    def _rewrite_math_calls(self, node, mapping: Mapping[str, str], *, cpu_clamp: bool = False) -> None:
        if node is None or isinstance(node, (str, int, float, bool)):
            return
        if isinstance(node, list):
            for item in node:
                self._rewrite_math_calls(item, mapping, cpu_clamp=cpu_clamp)
            return
        if isinstance(node, ast.CallExpr):
            for arg in node.args:
                self._rewrite_math_calls(arg, mapping, cpu_clamp=cpu_clamp)
            is_math_fclamp = (
                isinstance(node.callee, ast.FieldAccessExpr)
                and isinstance(node.callee.obj, ast.Identifier)
                and node.callee.obj.name == "Math"
                and node.callee.field == "fclamp"
            )
            is_bare_clamp = isinstance(node.callee, ast.Identifier) and node.callee.name == "clamp"
            if cpu_clamp and (is_math_fclamp or is_bare_clamp) and len(node.args) == 3:
                val, lo, hi = node.args
                inner = ast.CallExpr(
                    callee=ast.Identifier(name="fmaxf", line=node.line, col=node.col),
                    args=[val, lo],
                    arg_names=["", ""],
                    line=node.line,
                    col=node.col,
                )
                node.callee = ast.Identifier(name="fminf", line=node.line, col=node.col)
                node.args = [inner, hi]
                node.arg_names = ["", ""]
                return
            if (
                isinstance(node.callee, ast.FieldAccessExpr)
                and isinstance(node.callee.obj, ast.Identifier)
                and node.callee.obj.name == "Math"
                and node.callee.field in mapping
            ):
                node.callee = ast.Identifier(
                    name=mapping[node.callee.field],
                    line=node.callee.line,
                    col=node.callee.col,
                )
            self._rewrite_math_calls(node.callee, mapping, cpu_clamp=cpu_clamp)
            return
        if hasattr(node, "__dataclass_fields__"):
            for fname in node.__dataclass_fields__:
                if fname in {"line", "col", "name_line", "name_col", "source_file"}:
                    continue
                self._rewrite_math_calls(getattr(node, fname), mapping, cpu_clamp=cpu_clamp)


class DspAnalyzer:
    """Compile-time drift enforcement for ``@dsp`` callables and ``dsp_only = true`` packages."""

    def __init__(self, session: AnalysisSession, index: DeclarationIndex, lowerer: DspLowerer) -> None:
        self.session = session
        self.index = index
        self.lowerer = lowerer
        self._decl_sources: dict[str, object] = {}

    def analyze(
        self,
        program: ast.Program,
        *,
        dsp_only_roots: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self._decl_sources = {
            decl.name: getattr(decl, "source_file", None)
            for decl in program.declarations
            if isinstance(decl, (ast.ClassDecl, ast.InterfaceDecl, ast.FunctionDecl)) and decl.name
        }
        self._check_dsp_only_packages(program, dsp_only_roots)
        self._check_dsp_callables(program)

    @staticmethod
    def _dsp_only_owner(source_file: object, roots: tuple[tuple[str, str], ...]) -> str | None:
        if not roots or not isinstance(source_file, str) or not source_file:
            return None
        real = os.path.normcase(os.path.realpath(source_file))
        for pkg_name, root in roots:
            sep = os.sep
            prefix = root if root.endswith(sep) else root + sep
            if real == root or real.startswith(prefix):
                return pkg_name
        return None

    def _check_dsp_only_packages(
        self,
        program: ast.Program,
        dsp_only_roots: tuple[tuple[str, str], ...],
    ) -> None:
        if not dsp_only_roots:
            return
        for decl in program.declarations:
            source_file = getattr(decl, "source_file", None)
            pkg = self._dsp_only_owner(source_file, dsp_only_roots)
            if not pkg:
                continue
            with self.session.source(source_file):
                if isinstance(decl, ast.FunctionDecl):
                    if decl.gpu is not None and decl.name not in self.lowerer.synthesized_gpu_names:
                        self.session.error(
                            f"E_DSP_PACKAGE_RAW_GPU: dsp_only package '{pkg}' cannot declare raw @gpu({decl.gpu.kind}) "
                            f"shader '{decl.name}'; use @dsp(elementwise), @dsp(per_track), or Library.Media.DSP",
                            decl.line,
                            decl.col,
                        )
                elif isinstance(decl, ast.ClassDecl):
                    for member in decl.members:
                        if isinstance(member, ast.MethodDecl) and member.gpu is not None:
                            self.session.error(
                                f"E_DSP_PACKAGE_RAW_GPU: dsp_only package '{pkg}' cannot declare raw "
                                f"@gpu({member.gpu.kind}) shader '{decl.name}.{member.name}'; use @dsp(elementwise), "
                                "@dsp(per_track), or Library.Media.DSP",
                                member.line,
                                member.col,
                            )
                elif isinstance(decl, ast.PreprocessorDirective):
                    stripped = decl.text.lstrip()
                    if stripped.startswith("#") and stripped[1:].lstrip().startswith("include"):
                        self.session.error(
                            f"E_DSP_PACKAGE_NATIVE: dsp_only package '{pkg}' cannot use raw C #include directives",
                            decl.line,
                            decl.col,
                        )

    def _check_dsp_callables(self, program: ast.Program) -> None:
        callables: list[tuple[str, str, ast.FunctionDecl | ast.MethodDecl, str | None]] = []
        raw_gpu_names: set[str] = set()
        for decl in program.declarations:
            source_file = getattr(decl, "source_file", None)
            if isinstance(decl, ast.FunctionDecl):
                if decl.gpu is not None and decl.name not in self.lowerer.synthesized_gpu_names:
                    raw_gpu_names.add(decl.name)
                if decl.dsp_mode and decl.body is not None:
                    callables.append((decl.name, decl.dsp_mode, decl, source_file))
            elif isinstance(decl, ast.ClassDecl):
                if decl.is_aspect:
                    continue
                for member in decl.members:
                    if isinstance(member, ast.MethodDecl):
                        if member.gpu is not None:
                            raw_gpu_names.add(f"{decl.name}.{member.name}")
                        effective = member.dsp_mode or (decl.dsp_mode if not member.is_constructor else "")
                        if effective and member.body is not None:
                            callables.append((f"{decl.name}.{member.name}", effective, member, source_file))

        if not callables:
            return

        for label, mode, decl, source_file in callables:
            with self.session.source(source_file):
                if mode in {"elementwise", "per_track"}:
                    self._check_kernel(label, mode, decl, raw_gpu_names, visiting=frozenset({label}))
                else:
                    self._check_graph(label, mode, decl, raw_gpu_names, visiting=frozenset({label}))

    @staticmethod
    def _is_forbidden_stdlib_file(source_file: object) -> bool:
        if not isinstance(source_file, str) or not source_file:
            return False
        norm = source_file.replace("\\", "/")
        return any(sub in norm for sub in _FORBIDDEN_STDLIB_SUBPATHS)

    @staticmethod
    def _is_media_dsp_file(source_file: object) -> bool:
        if not isinstance(source_file, str) or not source_file:
            return False
        norm = source_file.replace("\\", "/")
        return "/stdlib/Media/DSP/" in norm

    def _is_portable_kernel_type(self, type_expr: ast.TypeExpr | None) -> bool:
        if type_expr is None:
            return True
        if type_expr.pointer_depth > 0 or type_expr.is_array or type_expr.is_nullable:
            return False
        if type_expr.generic_args:
            return False
        return type_expr.base in PORTABLE_DSP_SCALARS or type_expr.base in self.index.struct_table

    def _check_kernel(
        self,
        label: str,
        mode: str,
        decl: ast.FunctionDecl | ast.MethodDecl,
        raw_gpu_names: set[str],
        visiting: frozenset[str],
    ) -> None:
        buf_params = self.lowerer.per_track_buffer_params.get(decl.name, set()) if mode == "per_track" else set()
        for param in decl.params:
            if param.name in buf_params:
                continue
            if not self._is_portable_kernel_type(param.type):
                self.session.error(
                    f"E_DSP_KERNEL_TYPE: @dsp({mode}) kernel '{label}' cannot use non-portable parameter type "
                    f"'{param.type.base}' on '{param.name}'",
                    param.line,
                    param.col,
                )
        self._walk_kernel(label, mode, decl.body, raw_gpu_names, visiting)

    def _walk_kernel(self, label: str, mode: str, node, raw_gpu_names: set[str], visiting: frozenset[str]) -> None:
        if node is None or isinstance(node, (str, int, float, bool)):
            return
        if isinstance(node, list):
            for item in node:
                self._walk_kernel(label, mode, item, raw_gpu_names, visiting)
            return
        if isinstance(node, ast.NewExpr):
            self.session.error(
                f"E_DSP_ALLOC: @dsp({mode}) kernel '{label}' cannot allocate with 'new {node.type.base}'",
                node.line,
                node.col,
            )
            return
        if isinstance(node, (ast.ThrowStmt, ast.TryCatchStmt)):
            self.session.error(
                f"E_DSP_THROW: @dsp({mode}) kernel '{label}' cannot throw or catch exceptions",
                node.line,
                node.col,
            )
            return
        if isinstance(node, (ast.SpawnExpr, ast.ParallelForStmt)):
            self.session.error(
                f"E_DSP_BLOCKING: @dsp({mode}) kernel '{label}' cannot spawn threads",
                node.line,
                node.col,
            )
            return
        if isinstance(node, (ast.WhileStmt, ast.DoWhileStmt, ast.ForInStmt)):
            self.session.error(
                f"E_DSP_KERNEL_LOOP: @dsp({mode}) kernel '{label}' only permits bounded C-style 'for' loops",
                node.line,
                node.col,
            )
            return
        if isinstance(
            node,
            (
                *STRING_CONSTANT_NODES,
                ast.FStringLiteral,
                ast.ListLiteral,
                ast.MapLiteral,
                ast.LambdaExpr,
                ast.NullLiteral,
                ast.DeleteStmt,
                ast.KeepStmt,
                ast.ReleaseStmt,
                ast.SizeofExpr,
                ast.GotoStmt,
            ),
        ):
            self.session.error(
                f"E_DSP_KERNEL_OP: @dsp({mode}) kernel '{label}' forbids non-portable operation '{type(node).__name__}'",
                node.line,
                node.col,
            )
            return
        if isinstance(node, ast.UnaryExpr) and node.op in {"&", "*"}:
            self.session.error(
                f"E_DSP_KERNEL_PTR: @dsp({mode}) kernel '{label}' forbids raw pointer operator '{node.op}'",
                node.line,
                node.col,
            )
            return
        if isinstance(node, ast.FieldAccessExpr) and node.arrow:
            self.session.error(
                f"E_DSP_KERNEL_PTR: @dsp({mode}) kernel '{label}' forbids raw pointer dereference '->'",
                node.line,
                node.col,
            )
            return
        if isinstance(node, ast.VarDeclStmt):
            declared = node.type or self.session.node_types.get(id(node.initializer))
            if declared is not None and not self._is_portable_kernel_type(declared):
                self.session.error(
                    f"E_DSP_KERNEL_TYPE: @dsp({mode}) kernel '{label}' cannot declare non-portable local "
                    f"'{node.name}' of type '{declared.base}'",
                    node.line,
                    node.col,
                )
            self._walk_kernel(label, mode, node.initializer, raw_gpu_names, visiting)
            return
        if isinstance(node, ast.CallExpr):
            for arg in node.args:
                self._walk_kernel(label, mode, arg, raw_gpu_names, visiting)
            self._check_kernel_call(label, mode, node, raw_gpu_names, visiting)
            return
        if hasattr(node, "__dataclass_fields__"):
            for fname in node.__dataclass_fields__:
                if fname in {"line", "col", "name_line", "name_col", "source_file"}:
                    continue
                self._walk_kernel(label, mode, getattr(node, fname), raw_gpu_names, visiting)

    def _check_kernel_call(
        self,
        label: str,
        mode: str,
        call: ast.CallExpr,
        raw_gpu_names: set[str],
        visiting: frozenset[str],
    ) -> None:
        callee = call.callee
        if isinstance(callee, ast.Identifier):
            name = callee.name
            if name in PORTABLE_DSP_KERNEL_INTRINSICS:
                return
            if name in _FORBIDDEN_ALLOC_CALLS:
                self.session.error(
                    f"E_DSP_ALLOC: @dsp({mode}) kernel '{label}' cannot allocate via '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_LOG_CALLS:
                self.session.error(
                    f"E_DSP_LOG: @dsp({mode}) kernel '{label}' cannot log via '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_LOCK_CALLS:
                self.session.error(
                    f"E_DSP_LOCK: @dsp({mode}) kernel '{label}' cannot acquire lock via '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_BLOCKING_CALLS or name in _FORBIDDEN_IO_CALLS:
                self.session.error(
                    f"E_DSP_IO: @dsp({mode}) kernel '{label}' cannot perform blocking/IO call '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in self.index.class_table:
                self.session.error(
                    f"E_DSP_ALLOC: @dsp({mode}) kernel '{label}' cannot construct class '{name}'",
                    call.line,
                    call.col,
                )
                return
            target = self.index.function_table.get(name)
            if isinstance(target, ast.FunctionDecl) and target.dsp_mode == "elementwise":
                if name in visiting:
                    self.session.error(
                        f"E_DSP_RECURSION: @dsp({mode}) kernel '{label}' cannot recurse into '{name}'",
                        call.line,
                        call.col,
                    )
                    return
                if target.body is not None:
                    self._check_kernel(name, "elementwise", target, raw_gpu_names, visiting | {name})
                return
            self.session.error(
                f"E_DSP_KERNEL_CALL: @dsp({mode}) kernel '{label}' cannot allocate or call non-@dsp function '{name}'",
                call.line,
                call.col,
            )
            return
        if isinstance(callee, ast.FieldAccessExpr):
            recv_name = callee.obj.name if isinstance(callee.obj, ast.Identifier) else ""
            if recv_name == "Math" and callee.field in DSP_MATH_GPU:
                return
            self.session.error(
                f"E_DSP_KERNEL_CALL: @dsp({mode}) kernel '{label}' cannot call non-portable member "
                f"'{recv_name}.{callee.field}'"
                if recv_name
                else f"E_DSP_KERNEL_CALL: @dsp({mode}) kernel '{label}' cannot call member '{callee.field}'",
                call.line,
                call.col,
            )
            return
        self.session.error(
            f"E_DSP_KERNEL_CALL: @dsp({mode}) kernel '{label}' cannot perform indirect call",
            call.line,
            call.col,
        )

    def _check_graph(
        self,
        label: str,
        mode: str,
        decl: ast.FunctionDecl | ast.MethodDecl,
        raw_gpu_names: set[str],
        visiting: frozenset[str],
    ) -> None:
        self._walk_graph(label, mode, decl.body, raw_gpu_names, visiting)

    def _walk_graph(self, label: str, mode: str, node, raw_gpu_names: set[str], visiting: frozenset[str]) -> None:
        if node is None or isinstance(node, (str, int, float, bool)):
            return
        if isinstance(node, list):
            for item in node:
                self._walk_graph(label, mode, item, raw_gpu_names, visiting)
            return
        if isinstance(node, ast.NewExpr):
            self.session.error(
                f"E_DSP_ALLOC: @dsp function '{label}' cannot allocate with 'new {node.type.base}'",
                node.line,
                node.col,
            )
            return
        if isinstance(node, (ast.ThrowStmt, ast.TryCatchStmt)):
            self.session.error(
                f"E_DSP_THROW: @dsp function '{label}' cannot throw or catch exceptions",
                node.line,
                node.col,
            )
            return
        if isinstance(node, (ast.SpawnExpr, ast.ParallelForStmt)):
            self.session.error(
                f"E_DSP_BLOCKING: @dsp function '{label}' cannot spawn threads",
                node.line,
                node.col,
            )
            return
        if isinstance(node, ast.Identifier):
            if mode != "override" and node.name in raw_gpu_names:
                self.session.error(
                    f"E_DSP_RAW_GPU: @dsp function '{label}' cannot call or reference raw @gpu shader '{node.name}'; "
                    "use Library.Media.DSP or @dsp(elementwise)/@dsp(per_track)",
                    node.line,
                    node.col,
                )
            return
        if isinstance(node, ast.CallExpr):
            self._check_graph_call(label, mode, node, raw_gpu_names, visiting)
            for arg in node.args:
                self._walk_graph(label, mode, arg, raw_gpu_names, visiting)
            return
        if isinstance(node, ast.BinaryExpr):
            self._walk_graph(label, mode, node.left, raw_gpu_names, visiting)
            self._walk_graph(label, mode, node.right, raw_gpu_names, visiting)
            self._check_graph_operator(label, mode, node.left, node.op, node, raw_gpu_names, visiting, right=node.right)
            return
        if isinstance(node, ast.UnaryExpr):
            self._walk_graph(label, mode, node.operand, raw_gpu_names, visiting)
            self._check_graph_operator(label, mode, node.operand, node.op, node, raw_gpu_names, visiting, unary=True)
            return
        if hasattr(node, "__dataclass_fields__"):
            for fname in node.__dataclass_fields__:
                if fname in {"line", "col", "name_line", "name_col", "source_file"}:
                    continue
                self._walk_graph(label, mode, getattr(node, fname), raw_gpu_names, visiting)

    def _check_graph_call(
        self,
        label: str,
        mode: str,
        call: ast.CallExpr,
        raw_gpu_names: set[str],
        visiting: frozenset[str],
    ) -> None:
        callee = call.callee
        if isinstance(callee, ast.Identifier):
            name = callee.name
            if name in _FORBIDDEN_ALLOC_CALLS:
                self.session.error(
                    f"E_DSP_ALLOC: @dsp function '{label}' cannot allocate via '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_LOG_CALLS:
                self.session.error(
                    f"E_DSP_LOG: @dsp function '{label}' cannot log via '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_LOCK_CALLS:
                self.session.error(
                    f"E_DSP_LOCK: @dsp function '{label}' cannot acquire lock via '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_BLOCKING_CALLS or name in _FORBIDDEN_IO_CALLS:
                self.session.error(
                    f"E_DSP_IO: @dsp function '{label}' cannot perform blocking/IO call '{name}()'",
                    call.line,
                    call.col,
                )
                return
            if name in _FORBIDDEN_PLATFORM_RECEIVERS:
                self.session.error(
                    f"E_DSP_PLATFORM: @dsp function '{label}' cannot call platform/OS module '{name}'",
                    call.line,
                    call.col,
                )
                return
            if mode != "override" and name in self.index.class_table:
                self.session.error(
                    f"E_DSP_ALLOC: @dsp function '{label}' cannot allocate class '{name}'",
                    call.line,
                    call.col,
                )
                return
            if mode != "override" and name in raw_gpu_names:
                self.session.error(
                    f"E_DSP_RAW_GPU: @dsp function '{label}' cannot call raw @gpu shader '{name}'",
                    call.line,
                    call.col,
                )
                return
            target = self.index.function_table.get(name)
            if isinstance(target, ast.FunctionDecl):
                if target.is_ui or target.ui_effect:
                    self.session.error(
                        f"E_DSP_UI: @dsp function '{label}' cannot call @ui/@blocking function '{name}'",
                        call.line,
                        call.col,
                    )
                    return
                src = getattr(target, "source_file", None)
                if self._is_forbidden_stdlib_file(src):
                    self.session.error(
                        f"E_DSP_PLATFORM: @dsp function '{label}' cannot call platform/OS function '{name}'",
                        call.line,
                        call.col,
                    )
                    return
                if (
                    target.body is not None
                    and target.dsp_mode != "override"
                    and not self._is_media_dsp_file(src)
                    and name not in visiting
                ):
                    self._walk_graph(label, mode, target.body, raw_gpu_names, visiting | {name})
            return
        if isinstance(callee, ast.FieldAccessExpr):
            self._walk_graph(label, mode, callee.obj, raw_gpu_names, visiting)
            recv_name = callee.obj.name if isinstance(callee.obj, ast.Identifier) else ""
            recv_type = self.session.node_types.get(id(callee.obj))
            recv_base = recv_type.base if recv_type is not None else recv_name
            if recv_name in _FORBIDDEN_PLATFORM_RECEIVERS or recv_base in _FORBIDDEN_PLATFORM_RECEIVERS:
                target_name = recv_name or recv_base
                code = (
                    "E_DSP_LOG"
                    if target_name == "Console"
                    else ("E_DSP_LOCK" if target_name == "Mutex" else "E_DSP_PLATFORM")
                )
                self.session.error(
                    f"{code}: @dsp function '{label}' cannot call '{target_name}.{callee.field}()'",
                    call.line,
                    call.col,
                )
                return
            if recv_base:
                cls_info = self.index.class_table.get(recv_base)
                if cls_info is not None:
                    cls_src = self._decl_sources.get(recv_base)
                    if self._is_forbidden_stdlib_file(cls_src):
                        self.session.error(
                            f"E_DSP_PLATFORM: @dsp function '{label}' cannot call platform/OS method "
                            f"'{recv_base}.{callee.field}()'",
                            call.line,
                            call.col,
                        )
                        return
                    method = cls_info.methods.get(callee.field)
                    if isinstance(method, ast.MethodDecl):
                        if method.is_ui or method.ui_effect:
                            self.session.error(
                                f"E_DSP_UI: @dsp function '{label}' cannot call @ui/@blocking method "
                                f"'{recv_base}.{callee.field}()'",
                                call.line,
                                call.col,
                            )
                            return
                        if mode != "override" and method.gpu is not None:
                            self.session.error(
                                f"E_DSP_RAW_GPU: @dsp function '{label}' cannot call raw @gpu method "
                                f"'{recv_base}.{callee.field}()'",
                                call.line,
                                call.col,
                            )
                            return
                        mkey = f"{recv_base}.{callee.field}"
                        if (
                            method.body is not None
                            and method.dsp_mode != "override"
                            and not self._is_media_dsp_file(cls_src)
                            and mkey not in visiting
                        ):
                            self._walk_graph(label, mode, method.body, raw_gpu_names, visiting | {mkey})
                iface_info = self.index.interface_table.get(recv_base)
                if iface_info is not None:
                    iface_src = self._decl_sources.get(recv_base)
                    if self._is_forbidden_stdlib_file(iface_src):
                        self.session.error(
                            f"E_DSP_PLATFORM: @dsp function '{label}' cannot call platform/OS interface "
                            f"'{recv_base}.{callee.field}()'",
                            call.line,
                            call.col,
                        )
                        return

    def _check_graph_operator(
        self,
        label: str,
        mode: str,
        operand,
        operator: str,
        site,
        raw_gpu_names: set[str],
        visiting: frozenset[str],
        *,
        unary: bool = False,
        right=None,
    ) -> None:
        left_type = self.session.node_types.get(id(operand))
        right_type = self.session.node_types.get(id(right)) if right is not None else None
        owner_name = ""
        method = None
        if left_type is not None and left_type.base in self.index.class_table:
            owner_name = left_type.base
            info = self.index.class_table[owner_name]
            if unary and operator == "-":
                method = info.methods.get("op_neg") or info.methods.get("__neg__")
            elif not unary:
                alg_base = {"+": "op_add", "-": "op_sub", "*": "op_mul", "/": "op_div"}.get(operator)
                if alg_base is not None:
                    cands = [
                        m
                        for m in info.methods.values()
                        if m.access != "class"
                        and (
                            m.name == alg_base
                            or (m.name.startswith(f"{alg_base}__") and not m.name.startswith(f"{alg_base}__static__"))
                        )
                        and len(m.params) == 1
                    ]
                    if len(cands) == 1:
                        method = cands[0]
                    elif len(cands) > 1 and right_type is not None:
                        for cand in cands:
                            if cand.params[0].type.base == right_type.base:
                                method = cand
                                break
                        if method is None:
                            method = cands[0]
        if method is None and not unary and right_type is not None and right_type.base in self.index.class_table:
            alg_base = {"+": "op_add", "-": "op_sub", "*": "op_mul", "/": "op_div"}.get(operator)
            if alg_base is not None:
                owner_name = right_type.base
                rinfo = self.index.class_table[owner_name]
                for m in rinfo.methods.values():
                    if m.access == "class" and m.name.startswith(f"{alg_base}__static__") and len(m.params) == 2:
                        if left_type is not None and m.params[0].type.base == left_type.base:
                            method = m
                            break
                if method is None and operator in {"+", "*"}:
                    for m in rinfo.methods.values():
                        if (
                            m.access != "class"
                            and (
                                m.name == alg_base
                                or (
                                    m.name.startswith(f"{alg_base}__")
                                    and not m.name.startswith(f"{alg_base}__static__")
                                )
                            )
                            and len(m.params) == 1
                            and (left_type is None or m.params[0].type.base == left_type.base)
                        ):
                            method = m
                            break
        if not isinstance(method, ast.MethodDecl):
            return
        cls_src = self._decl_sources.get(owner_name)
        if method.is_ui or method.ui_effect:
            self.session.error(
                f"E_DSP_UI: @dsp function '{label}' cannot invoke @ui/@blocking operator '{owner_name}.{method.name}'",
                site.line,
                site.col,
            )
            return
        mkey = f"{owner_name}.{method.name}"
        if (
            method.body is not None
            and method.dsp_mode != "override"
            and not self._is_media_dsp_file(cls_src)
            and mkey not in visiting
        ):
            self._walk_graph(label, mode, method.body, raw_gpu_names, visiting | {mkey})
