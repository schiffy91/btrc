"""Deterministic AST and structured-IR boundary rendering contracts."""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass

import pytest

from src.compiler.python import Compiler
from src.compiler.python.application.results import CompilerOptions, CompilerOutput, CompilerResult
from src.compiler.python.cli.compiler import CompilerCommand
from src.compiler.python.ir.nodes import (
    IRCanonicalRenderer,
    IREnumDef,
    IRGpuModuleRenderer,
    IRModule,
    IRStructDef,
)
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.syntax.ast.codec import AstCanonicalRenderer


def _parse(source: str, filename: str = "boundary.btrc"):
    return Parser(Lexer(source, filename).tokenize()).parse()


class _AstCompiler:
    stdlib_directory = ""
    stdlib_archive_available = False
    freestanding_header = ""

    def __init__(self, program) -> None:
        self.program = program

    def compile(self, source: str, input_path: str, options: CompilerOptions) -> CompilerResult:
        return CompilerResult(options=options, source_bundle=None, program=self.program)


def test_emit_ast_routes_through_the_canonical_ast_owner(tmp_path, capsys) -> None:
    program = _parse("int main() { return 0; }\n")
    program.declarations[0].source_file = "/host-specific/path/boundary.btrc"
    source_path = tmp_path / "boundary.btrc"
    source_path.write_text("ignored by the injected compiler", encoding="utf-8")

    CompilerCommand(_AstCompiler(program)).run([str(source_path), "--emit-ast", "--no-cache"])

    output = capsys.readouterr().out
    expected = (AstCanonicalRenderer().render(program) + "\n").encode()
    result = CompilerResult(options=CompilerOptions(output=CompilerOutput.AST), source_bundle=None, program=program)
    assert ("\n".join(result.ast_dump_lines()) + "\n").encode() == expected
    assert output.encode() == expected
    assert "source_file=nil" in output
    assert "/host-specific/path" not in output


def test_ir_renderer_serializes_every_module_field_and_nested_body() -> None:
    source = "int main() { int value = 3; return value; }\n"
    result = Compiler().compile(
        source,
        "boundary.btrc",
        CompilerOptions(
            output=CompilerOutput.IR,
            include_stdlib=False,
            use_cache=False,
        ),
    )
    assert result.ir_module is not None

    rendered = IRCanonicalRenderer().render(result.ir_module)
    module_value = json.loads(rendered)["module"]

    fields = dataclasses.fields(IRModule)
    # Only declared lowering bookkeeping stays out of a canonical dump.
    assert {field.name for field in fields if not field.metadata.get("ir_render", True)} == {
        "temporary_names",
        "consulted_sources",
        "error_definitions",
        "error_entries",
        "archive_error_clauses",
        "archive_entry_refs",
        "error_effects",
        "gpu_targets",
        "gpu_runtime_targets",
        "gpu_metallib",
        "gpu_includes",
        "external_gpu_entries",
    }
    omitted_when_empty = {"gpu_module", "gpu_descriptors", "static_asserts"}
    assert (
        set(module_value)
        == {"$type", *(field.name for field in fields if field.metadata.get("ir_render", True))} - omitted_when_empty
    )
    assert '"$type": "IRVarDecl"' in rendered
    assert '"$type": "IRReturn"' in rendered


def test_ir_renderer_is_stable_for_unordered_state_and_type_plan_references() -> None:
    first_enum = IREnumDef(name="Color")
    first_struct = IRStructDef(name="Point")
    first = IRModule(runtime_roots={"zeta", "alpha"}, enum_defs=[first_enum], struct_defs=[first_struct])
    first.record_type_declaration_plan([first_struct, first_enum])

    second_enum = IREnumDef(name="Color")
    second_struct = IRStructDef(name="Point")
    second = IRModule(runtime_roots={"alpha", "zeta"}, enum_defs=[second_enum], struct_defs=[second_struct])
    second.record_type_declaration_plan([second_struct, second_enum])

    first_value = IRCanonicalRenderer().render(first)
    second_value = IRCanonicalRenderer().render(second)
    references = json.loads(first_value)["module"]["ordered_type_declarations"]

    assert first_value == second_value
    assert references == [
        {"$ref": {"field": "struct_defs", "index": 0}},
        {"$ref": {"field": "enum_defs", "index": 0}},
    ]


def test_ir_renderer_embeds_the_canonical_shader_instructions() -> None:
    options = CompilerOptions(output=CompilerOutput.IR, include_stdlib=False, use_cache=False)
    source = "@gpu(compute) void kernel(ElementIndex e, ReadWriteBuffer<int> values) { values[e.index] = 7; } int main() { return 0; }"
    results = [Compiler().compile(source, "boundary.btrc", options) for _ in range(2)]
    for result in results:
        assert result.successful, result.diagnostics
    rendered = [IRCanonicalRenderer().render(result.ir_module) for result in results]
    assert rendered[0] == rendered[1]
    module = json.loads(rendered[0])["module"]
    assert module["gpu_module"] == {"$gpu": IRGpuModuleRenderer.lines(results[0].ir_module.gpu_module)}
    assert module["gpu_descriptors"][0]["entry"] == "kernel__gpu"
    assert module["static_asserts"]


@dataclass
class _UnknownSemanticValue:
    spelling: str


def test_ast_renderer_rejects_unknown_structured_values() -> None:
    with pytest.raises(TypeError, match="unsupported canonical AST value: _UnknownSemanticValue"):
        AstCanonicalRenderer().render(_UnknownSemanticValue("value"))


def test_ir_renderer_rejects_unknown_structured_values() -> None:
    module = IRModule(global_decls=[_UnknownSemanticValue("int")])
    with pytest.raises(TypeError, match=r"global_decls\[0\]: _UnknownSemanticValue"):
        IRCanonicalRenderer().render(module)


def test_raw_and_optimized_ir_dumps_preserve_bodies_and_expose_dce() -> None:
    source = "int dead() { return 7; } int main() { return 0; }\n"
    compiler = Compiler()
    raw = compiler.compile(
        source,
        "boundary.btrc",
        CompilerOptions(output=CompilerOutput.IR, include_stdlib=False, use_cache=False),
    )
    optimized = compiler.compile(
        source,
        "boundary.btrc",
        CompilerOptions(output=CompilerOutput.OPTIMIZED_IR, include_stdlib=False, use_cache=False),
    )
    raw_dump = "\n".join(raw.ir_dump_lines())
    optimized_dump = "\n".join(optimized.ir_dump_lines())

    assert '"name": "dead"' in raw_dump
    assert '"name": "dead"' not in optimized_dump
    assert '"$type": "IRReturn"' in raw_dump
    assert '"$type": "IRReturn"' in optimized_dump
    assert raw_dump != optimized_dump
