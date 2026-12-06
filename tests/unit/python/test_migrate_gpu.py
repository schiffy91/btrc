"""Unit tests for the bare `@gpu` kernel port of the migration codemod (`src.devex.migrate`).

The codemod rewrites the three mechanical rows of the table in docs/design/gpu-native.md
section 2.11. The fourth row, a call that dispatched a kernel implicitly, is a hand port:
the tool reports it with its file and line and leaves it as written.
"""

from __future__ import annotations

from pathlib import Path

from src.devex.migrate import BtrcMigrator, main


def _migrate(source: str, filename: str = "Kernel.btrc") -> tuple[str, list[tuple[str, int, int]]]:
    result = BtrcMigrator().migrate_source(source, filename=filename)
    return result.migrated, [(diag.code, diag.line, diag.col) for diag in result.diagnostics]


def test_void_kernel_takes_an_element_index_and_a_read_write_buffer() -> None:
    source = "@gpu void scale(float[] a, float s) {\n\ta[gpu_id()] = a[gpu_id()] * s;\n}\n"
    migrated, reports = _migrate(source)
    assert migrated == (
        "@gpu(compute) void scale(ElementIndex element, ReadWriteBuffer<float> a, float s) {\n"
        "\ta[element.index] = a[element.index] * s;\n"
        "}\n"
    )
    assert reports == []


def test_an_array_the_body_never_writes_becomes_a_read_buffer() -> None:
    source = (
        "@gpu void accumulate(float[] total, float[] delta, int[] hits) {\n"
        "\tint i = gpu_id();\n"
        "\ttotal[i] += delta[i];\n"
        "\thits[i]++;\n"
        "}\n"
    )
    migrated, reports = _migrate(source)
    assert migrated.startswith(
        "@gpu(compute) void accumulate(ElementIndex element, ReadWriteBuffer<float> total, "
        "ReadBuffer<float> delta, ReadWriteBuffer<int> hits) {\n"
    )
    assert "\tint i = element.index;\n\ttotal[i] += delta[i];\n\thits[i]++;\n" in migrated
    assert reports == []


def test_array_returning_kernel_stores_each_return_into_a_result_buffer() -> None:
    source = "@gpu float[] doubled(float[] a) {\n\treturn a[gpu_id()] * 2.0f;\n}\n"
    migrated, reports = _migrate(source)
    assert migrated == (
        "@gpu(compute) void doubled(ElementIndex element, ReadBuffer<float> a, ReadWriteBuffer<float> result) {\n"
        "\tresult[element.index] = a[element.index] * 2.0f; return;\n"
        "}\n"
    )
    assert reports == []


def test_every_return_of_an_array_returning_kernel_is_rewritten() -> None:
    source = (
        "@gpu float[] pick(float[] a, float[] b) {\n"
        "\tint i = gpu_id();\n"
        "\tif (a[i] > 0.0f) {\n"
        "\t\treturn a[i];\n"
        "\t}\n"
        "\treturn(b[i]);\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert migrated == (
        "@gpu(compute) void pick(ElementIndex element, ReadBuffer<float> a, ReadBuffer<float> b, "
        "ReadWriteBuffer<float> result) {\n"
        "\tint i = element.index;\n"
        "\tif (a[i] > 0.0f) {\n"
        "\t\tresult[element.index] = a[i]; return;\n"
        "\t}\n"
        "\tresult[element.index] = (b[i]); return;\n"
        "}\n"
    )


def test_a_return_that_is_an_unbraced_body_gains_braces() -> None:
    # Two statements replace one, so an unbraced body would lose its `return`.
    source = (
        "@gpu int[] atLeast(int[] a, int low) {\n"
        "\tint i = gpu_id();\n"
        "\tif (a[i] < low) return low;\n"
        "\telse return a[i];\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert migrated == (
        "@gpu(compute) void atLeast(ElementIndex element, ReadBuffer<int> a, int low, ReadWriteBuffer<int> result) {\n"
        "\tint i = element.index;\n"
        "\tif (a[i] < low) { result[element.index] = low; return; }\n"
        "\telse { result[element.index] = a[i]; return; }\n"
        "}\n"
    )


def test_kernel_without_parameters_gains_only_the_added_ones() -> None:
    migrated, _ = _migrate("@gpu float[] ones() {\n\treturn 1.0f;\n}\n")
    assert migrated == (
        "@gpu(compute) void ones(ElementIndex element, ReadWriteBuffer<float> result) {\n"
        "\tresult[element.index] = 1.0f; return;\n"
        "}\n"
    )


def test_static_method_kernel_is_ported_like_a_function() -> None:
    source = (
        "class Kernels {\n\tclass @gpu void scale(float[] a, float s) {\n\t\ta[gpu_id()] = a[gpu_id()] * s;\n\t}\n}\n"
    )
    migrated, reports = _migrate(source)
    assert "\tclass @gpu(compute) void scale(ElementIndex element, ReadWriteBuffer<float> a, float s) {\n" in migrated
    assert "\t\ta[element.index] = a[element.index] * s;\n" in migrated
    assert reports == []


def test_comments_and_string_literals_keep_their_gpu_id() -> None:
    source = (
        "// gpu_id() names the element\n"
        "@gpu void mark(int[] a) {\n"
        "\t/* a[gpu_id()] = 0; */\n"
        "\ta[gpu_id()] = 1;\n"
        "}\n"
        "\n"
        "void note() {\n"
        '\tprint("@gpu void f(float[] a) uses gpu_id()");\n'
        "}\n"
    )
    migrated, reports = _migrate(source)
    assert "// gpu_id() names the element\n" in migrated
    assert "\t/* a[gpu_id()] = 0; */\n" in migrated
    assert '\tprint("@gpu void f(float[] a) uses gpu_id()");\n' in migrated
    assert "@gpu(compute) void mark(ElementIndex element, ReadWriteBuffer<int> a) {\n" in migrated
    assert "\ta[element.index] = 1;\n" in migrated
    assert reports == []


def test_non_gpu_code_and_staged_entry_points_are_left_alone() -> None:
    source = (
        "struct Corner {\n"
        "\t@position Float4 position;\n"
        "}\n"
        "\n"
        "@realtime float[] gain(float[] samples, float s) {\n"
        "\treturn samples;\n"
        "}\n"
        "\n"
        "@gpu(compute) void scale(ElementIndex element, ReadWriteBuffer<float> a, float s) {\n"
        "\ta[element.index] = a[element.index] * s;\n"
        "}\n"
        "\n"
        "@gpu(compute, workgroup = [8, 8, 1]) void tiled(WorkgroupPosition pos, ReadWriteBuffer<float> a) {\n"
        "\ta[0] = 1.0f;\n"
        "}\n"
        "\n"
        "@gpu(vertex) Corner place(@vertex_input Corner corner) {\n"
        "\treturn corner;\n"
        "}\n"
        "\n"
        "@gpu(pixel) Float4 shade(Corner corner) {\n"
        "\treturn corner.position;\n"
        "}\n"
        "\n"
        "@gpu(stage) Float4 exposure(PixelCoordinate p, Float4 color, float ev) {\n"
        "\treturn color;\n"
        "}\n"
        "\n"
        "int compute(int vertex, int pixel) {\n"
        "\treturn vertex + pixel;\n"
        "}\n"
    )
    result = BtrcMigrator().migrate_source(source, filename="Staged.btrc")
    assert not result.changed
    assert result.diagnostics == []
    assert result.unmigrated_issues == []


def test_legacy_space_separated_gpu_annotations_migrate_to_call_syntax() -> None:
    source = (
        "// @gpu pixel stays untouched in comments\n"
        "@gpu compute void scale(ElementIndex element, ReadWriteBuffer<float> a) {\n"
        "\ta[element.index] = a[element.index] * 2.0f;\n"
        "}\n"
        "\n"
        "@gpu compute(workgroup = [8, 8, 1]) void tiled(WorkgroupPosition pos, ReadWriteBuffer<float> a) {\n"
        "\ta[0] = 1.0f;\n"
        "}\n"
        "\n"
        "@gpu compute(workgroup=[16]) void compact(WorkgroupPosition pos) {}\n"
        "\n"
        "@gpu compute (int, int) tupleReturn() { return (1, 2); }\n"
        "\n"
        "@gpu vertex Corner place(@vertex_input Corner corner) { return corner; }\n"
        "\n"
        "@gpu pixel Float4 shade(Corner corner) { return corner.position; }\n"
        "\n"
        "@gpu stage Float4 expose(PixelCoordinate p, Float4 color, float gain) { return color; }\n"
        "\n"
        "void note() {\n"
        '\tprint("@gpu vertex and @gpu compute(workgroup = [8])");\n'
        "}\n"
    )
    expected = (
        "// @gpu pixel stays untouched in comments\n"
        "@gpu(compute) void scale(ElementIndex element, ReadWriteBuffer<float> a) {\n"
        "\ta[element.index] = a[element.index] * 2.0f;\n"
        "}\n"
        "\n"
        "@gpu(compute, workgroup = [8, 8, 1]) void tiled(WorkgroupPosition pos, ReadWriteBuffer<float> a) {\n"
        "\ta[0] = 1.0f;\n"
        "}\n"
        "\n"
        "@gpu(compute, workgroup=[16]) void compact(WorkgroupPosition pos) {}\n"
        "\n"
        "@gpu(compute) (int, int) tupleReturn() { return (1, 2); }\n"
        "\n"
        "@gpu(vertex) Corner place(@vertex_input Corner corner) { return corner; }\n"
        "\n"
        "@gpu(pixel) Float4 shade(Corner corner) { return corner.position; }\n"
        "\n"
        "@gpu(stage) Float4 expose(PixelCoordinate p, Float4 color, float gain) { return color; }\n"
        "\n"
        "void note() {\n"
        '\tprint("@gpu vertex and @gpu compute(workgroup = [8])");\n'
        "}\n"
    )
    migrated, reports = _migrate(source)
    assert migrated == expected
    assert reports == []
    second, second_reports = _migrate(migrated)
    assert second == migrated
    assert second_reports == []


def test_port_is_idempotent() -> None:
    source = (
        "@gpu float[] doubled(float[] a) {\n"
        "\treturn a[gpu_id()] * 2.0f;\n"
        "}\n"
        "\n"
        "@gpu void halve(float[] a) {\n"
        "\ta[gpu_id()] = a[gpu_id()] / 2.0f;\n"
        "}\n"
        "\n"
        "int main() {\n"
        "\tfloat[] values = [1.0f, 2.0f];\n"
        "\tfloat[] r = doubled(values);\n"
        "\thalve(values);\n"
        "\treturn 0;\n"
        "}\n"
    )
    first, first_reports = _migrate(source)
    second, second_reports = _migrate(first)
    assert first != source
    assert second == first
    # The hand ports are still due, so the second run names the same sites.
    assert second_reports == first_reports


def test_implicit_dispatch_call_is_reported_with_its_file_and_line_and_not_rewritten() -> None:
    source = (
        "@gpu float[] doubled(float[] a) {\n"
        "\treturn a[gpu_id()] * 2.0f;\n"
        "}\n"
        "\n"
        "@gpu void halve(float[] a) {\n"
        "\ta[gpu_id()] = a[gpu_id()] / 2.0f;\n"
        "}\n"
        "\n"
        "int main() {\n"
        "\tfloat[] values = [1.0f, 2.0f];\n"
        "\tfloat[] r = doubled(values);\n"
        "\thalve(values);\n"
        "\treturn 0;\n"
        "}\n"
    )
    result = BtrcMigrator().migrate_source(source, filename="Dispatch.btrc")
    assert "\tfloat[] r = doubled(values);\n\thalve(values);\n" in result.migrated
    assert [(diag.path, diag.line, diag.col, diag.code) for diag in result.diagnostics] == [
        ("Dispatch.btrc", 11, 14, "BTRC-MIG007"),
        ("Dispatch.btrc", 12, 2, "BTRC-MIG007"),
    ]
    assert result.unmigrated_issues == result.diagnostics
    message = result.diagnostics[0].message
    assert "implicit dispatch of `@gpu` kernel `doubled` needs a hand port" in message
    assert "batch.dispatch(doubled, count, ...)" in message


def test_kernel_that_already_uses_an_added_name_is_reported_for_a_hand_port() -> None:
    source = (
        "@gpu float[] first(float[] element) {\n"
        "\treturn element[gpu_id()];\n"
        "}\n"
        "\n"
        "@gpu float[] second(float[] a) {\n"
        "\tfloat result = a[gpu_id()];\n"
        "\treturn result;\n"
        "}\n"
        "\n"
        "@gpu void third(float[] a) {\n"
        "\tfloat result = a[gpu_id()];\n"
        "\ta[gpu_id()] = result;\n"
        "}\n"
    )
    result = BtrcMigrator().migrate_source(source, filename="Names.btrc")
    assert "@gpu float[] first(float[] element) {\n\treturn element[gpu_id()];\n}\n" in result.migrated
    assert "@gpu float[] second(float[] a) {\n\tfloat result = a[gpu_id()];\n\treturn result;\n}\n" in result.migrated
    # A void kernel gains no `result` parameter, so its own `result` is no collision.
    assert "@gpu(compute) void third(ElementIndex element, ReadWriteBuffer<float> a) {\n" in result.migrated
    assert [(diag.code, diag.line, diag.col) for diag in result.diagnostics] == [
        ("BTRC-MIG008", 1, 1),
        ("BTRC-MIG008", 5, 1),
    ]
    assert "`first` needs a hand port (it already uses the name `element`)" in result.diagnostics[0].message
    assert "`second` needs a hand port (it already uses the name `result`)" in result.diagnostics[1].message
    assert result.unmigrated_issues == result.diagnostics


def test_kernel_shapes_outside_the_mechanical_rows_are_reported_and_left_alone() -> None:
    source = (
        "@gpu float[] defaulted(float[] a, float s = 2.0f) {\n"
        "\treturn a[gpu_id()] * s;\n"
        "}\n"
        "\n"
        "@gpu void cStyle(float a[]) {\n"
        "\ta[gpu_id()] = 0.0f;\n"
        "}\n"
        "\n"
        "@gpu float scalar(float[] a) {\n"
        "\treturn a[gpu_id()];\n"
        "}\n"
        "\n"
        "@gpu void declared(float[] a);\n"
        "\n"
        "int helper() {\n"
        "\treturn gpu_id();\n"
        "}\n"
    )
    result = BtrcMigrator().migrate_source(source, filename="Shapes.btrc")
    assert not result.changed
    assert [(diag.code, diag.line, diag.col) for diag in result.diagnostics] == [
        ("BTRC-MIG008", 1, 1),
        ("BTRC-MIG008", 5, 1),
        ("BTRC-MIG008", 9, 1),
        ("BTRC-MIG008", 13, 1),
        ("BTRC-MIG008", 16, 9),
    ]
    messages = [diag.message for diag in result.diagnostics]
    assert "`defaulted` needs a hand port (a parameter has a default value)" in messages[0]
    assert "`cStyle` needs a hand port (a parameter is not `type name` or `type[] name`)" in messages[1]
    assert "`scalar` needs a hand port (its return type is not `void`, `int[]` or `float[]`)" in messages[2]
    assert "`declared` needs a hand port (it has no body)" in messages[3]
    assert messages[4].startswith("`gpu_id()` outside an `@gpu` kernel needs a hand port")


def test_cli_ports_the_kernel_and_keeps_reporting_the_dispatch_call(tmp_path: Path, capsys) -> None:
    kernel = tmp_path / "Kernel.btrc"
    kernel.write_text(
        "@gpu float[] doubled(float[] a) {\n"
        "\treturn a[gpu_id()] * 2.0f;\n"
        "}\n"
        "\n"
        "int main() {\n"
        "\tfloat[] values = [1.0f, 2.0f];\n"
        "\tfloat[] r = doubled(values);\n"
        "\treturn 0;\n"
        "}\n",
        encoding="utf-8",
    )

    assert main(["--check", "--diff", str(kernel)]) == 1
    captured = capsys.readouterr()
    assert "+@gpu(compute) void doubled(ElementIndex element, ReadBuffer<float> a, " in captured.out
    assert f"{kernel}:7:14: warning: BTRC-MIG007: implicit dispatch of `@gpu` kernel `doubled`" in captured.err
    assert "would update 1" in captured.err
    assert "1 manual-review flag(s)" in captured.err

    assert main(["--in-place", str(kernel)]) == 0
    capsys.readouterr()
    assert kernel.read_text(encoding="utf-8") == (
        "@gpu(compute) void doubled(ElementIndex element, ReadBuffer<float> a, ReadWriteBuffer<float> result) {\n"
        "\tresult[element.index] = a[element.index] * 2.0f; return;\n"
        "}\n"
        "\n"
        "int main() {\n"
        "\tfloat[] values = [1.0f, 2.0f];\n"
        "\tfloat[] r = doubled(values);\n"
        "\treturn 0;\n"
        "}\n"
    )

    # Nothing is left to rewrite, and the hand port still fails the check.
    assert main(["--check", str(kernel)]) == 1
    captured = capsys.readouterr()
    assert "would update 0" in captured.err
    assert f"{kernel}:7:14: warning: BTRC-MIG007:" in captured.err
