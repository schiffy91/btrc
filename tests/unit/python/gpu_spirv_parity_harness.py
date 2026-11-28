"""Run the self-hosted SPIR-V emitter on hand-built modules without building btrcc.

``GpuSpirvEmitter`` is btrc source, so the reference compiler can transpile a
small driver that imports it, builds the same ``IRGpuModule`` values the
Python fixtures hold and prints each entry's words. The Python emitter's words
for the same modules are then compared word for word.

``driver_source`` writes that driver: one btrc function per module, built
from the Python records field by field. ``selfhost_words`` transpiles it
with the reference compiler, builds it as strict C11, runs it and returns
the words of every entry. ``compiler`` may name another copy of the
self-hosted sources, which is how a branch without slice 3A's registry is
checked.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from src.compiler.python.ir.nodes import (
    IRGpuEntry,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuType,
    IRGpuTypeKind,
)
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT
from tests.harness.toolchains import configured_c_compiler

REPO = Path(__file__).resolve().parents[3]
# The self-hosted compiler's sources. Spirv.btrc imports the emitter
# registry beside it (ir/gpu/Shaders.btrc) to report internal errors.
COMPILER = REPO / "src" / "compiler" / "btrc"
TRANSPILE_TIMEOUT = 600

_PRELUDE = """\
import Library.Core.Collections.Vector;

import {model};
import {emitter};

IRGpuType scalarType(int scalar) {{ return IRGpuType(IRGPU_TYPE_SCALAR, scalar); }}

IRGpuType atomicType(int scalar) {{ return IRGpuType(IRGPU_TYPE_ATOMIC, scalar); }}

IRGpuType vectorType(int scalar, int rows) {{
	IRGpuType type = IRGpuType(IRGPU_TYPE_VECTOR, scalar);
	type.rows = rows;
	return type;
}}

IRGpuType matrixType(int scalar, int columns, int rows) {{
	IRGpuType type = IRGpuType(IRGPU_TYPE_MATRIX, scalar);
	type.columns = columns;
	type.rows = rows;
	return type;
}}

IRGpuType arrayType(IRGpuType element, int length) {{
	IRGpuType type = IRGpuType(IRGPU_TYPE_ARRAY, IRGPU_SCALAR_NONE);
	type.element = element;
	type.length = length;
	return type;
}}

IRGpuType structType(string name) {{
	IRGpuType type = IRGpuType(IRGPU_TYPE_STRUCT, IRGPU_SCALAR_NONE);
	type.structName = name;
	return type;
}}

IRGpuInstruction row(IRGpuFunction body, int op, int result, IRGpuType? type, Vector<int> operands, int index, string text, Vector<int> labels) {{
	IRGpuInstruction instruction = IRGpuInstruction(op);
	instruction.result = result;
	instruction.type = type;
	instruction.operands = operands;
	instruction.index = index;
	instruction.text = text;
	instruction.labels = labels;
	body.instructions.push(instruction);
	return instruction;
}}

void report(string name, IRGpuModule module, IRGpuEntry entry) {{
	GpuSpirvEmitter emitter = GpuSpirvEmitter();
	Vector<unsigned int> words = emitter.emit(module, entry);
	printf("entry %s %d\\n", name, words.length);
	for word in words {{
		printf("%u\\n", word);
	}}
}}
"""


def _type(type: IRGpuType | None) -> str:
    if type is None:
        return "null"
    scalar = f"IRGPU_SCALAR_{type.scalar.name}" if type.scalar is not None else "IRGPU_SCALAR_NONE"
    if type.kind == IRGpuTypeKind.VOID:
        return "IRGpuType(IRGPU_TYPE_VOID, IRGPU_SCALAR_NONE)"
    if type.kind == IRGpuTypeKind.SCALAR:
        return f"scalarType({scalar})"
    if type.kind == IRGpuTypeKind.ATOMIC:
        return f"atomicType({scalar})"
    if type.kind == IRGpuTypeKind.VECTOR:
        return f"vectorType({scalar}, {type.rows})"
    if type.kind == IRGpuTypeKind.MATRIX:
        return f"matrixType({scalar}, {type.columns}, {type.rows})"
    if type.kind == IRGpuTypeKind.ARRAY:
        return f"arrayType({_type(type.element)}, {type.length})"
    return f'structType("{type.struct_name}")'


def _integers(values: list[int]) -> str:
    return "[" + ", ".join(str(value) for value in values) + "]"


def _boolean(value: bool) -> str:
    return "true" if value else "false"


def _instruction(instruction: IRGpuInstruction) -> str:
    return (
        f"\trow(body, IRGPU_OP_{instruction.op.name}, {instruction.result}, {_type(instruction.type)}, "
        f'{_integers(instruction.operands)}, {instruction.index}, "{instruction.text}", '
        f"{_integers(instruction.labels)});"
    )


def _function(lines: list[str], function: IRGpuFunction) -> None:
    lines.append(f'\tbody = IRGpuFunction("{function.name}", {_type(function.return_type)});')
    for slot in function.params:
        lines.append(f'\tbody.params.push(IRGpuSlot("{slot.name}", {_type(slot.type)}));')
    for slot in function.locals:
        lines.append(f'\tbody.locals.push(IRGpuSlot("{slot.name}", {_type(slot.type)}));')
    lines.append(f"\tbody.valueCount = {function.value_count};")
    lines.append(f"\tbody.labelCount = {function.label_count};")
    lines.extend(_instruction(instruction) for instruction in function.instructions)
    lines.append("\tmodule.functions.push(body);")


def _entry(lines: list[str], entry: IRGpuEntry) -> None:
    lines.append(f'\tentry = IRGpuEntry("{entry.name}", IRGPU_STAGE_{entry.stage.name});')
    lines.append(f'\tentry.cName = "{entry.c_name}";')
    lines.append(f'\tentry.symbol = "{entry.symbol}";')
    lines.append(f"\tentry.functionIndex = {entry.function_index};")
    lines.append(f"\tentry.functions = {_integers(entry.functions)};")
    lines.append(f"\tentry.structs = {_integers(entry.structs)};")
    lines.append(f'\tentry.uniformStruct = "{entry.uniform_struct}";')
    shape = entry.dispatch_shape.name if entry.dispatch_shape is not None else "NONE"
    lines.append(f"\tentry.dispatchShape = IRGPU_DISPATCH_{shape};")
    for axis, extent in zip("XYZ", entry.workgroup_size, strict=True):
        lines.append(f"\tentry.workgroup{axis} = {extent};")
    lines.append(f"\tentry.requiredFeatures = {entry.required_features};")
    for resource in entry.resources:
        lines.append(
            f'\tresource = IRGpuResource("{resource.name}", {resource.slot}, '
            f"IRGPU_RESOURCE_{resource.kind.name}, IRGPU_ACCESS_{resource.access.name});"
        )
        lines.append(f"\tresource.element = {_type(resource.element)};")
        lines.append(f"\tresource.dimension = {resource.dimension};")
        sample = resource.sample_type.name if resource.sample_type is not None else "NONE"
        lines.append(f"\tresource.sampleType = IRGPU_SCALAR_{sample};")
        lines.append(f"\tresource.format = {resource.format};")
        lines.append(f"\tresource.elementIndexed = {_boolean(resource.element_indexed)};")
        lines.append("\tentry.resources.push(resource);")
    for slot in entry.specializations:
        lines.append(f'\tentry.specializations.push(IRGpuSlot("{slot.name}", {_type(slot.type)}));')
    for shared in entry.shared:
        lines.append(
            f'\tentry.shared.push(IRGpuSharedMemory("{shared.name}", {_type(shared.element)}, {shared.length}));'
        )
    for target, fields in (("inputs", entry.inputs), ("outputs", entry.outputs)):
        for field in fields:
            lines.append(
                f'\tinterfaceField = IRGpuInterfaceField("{field.name}", {_type(field.type)}, '
                f"IRGPU_ROLE_{field.role.name}, {field.location}, {field.field_index});"
            )
            lines.append(f"\tinterfaceField.buffer = {field.buffer};")
            lines.append(f"\tinterfaceField.offset = {field.offset};")
            lines.append(f"\tentry.{target}.push(interfaceField);")
    for buffer in entry.vertex_buffers:
        lines.append(
            f'\tentry.vertexBuffers.push(IRGpuVertexBuffer("{buffer.struct_name}", {buffer.stride}, '
            f"{_boolean(buffer.per_instance)}));"
        )
    lines.append("\tmodule.entries.push(entry);")


def _module(name: str, module: IRGpuModule) -> list[str]:
    lines = [f"IRGpuModule {name}() {{", "\tIRGpuModule module = IRGpuModule();"]
    lines.append('\tIRGpuStruct declared = IRGpuStruct("");')
    lines.append('\tIRGpuFunction body = IRGpuFunction("", IRGpuType(IRGPU_TYPE_VOID, IRGPU_SCALAR_NONE));')
    lines.append('\tIRGpuEntry entry = IRGpuEntry("", IRGPU_STAGE_COMPUTE);')
    lines.append('\tIRGpuResource resource = IRGpuResource("", 0, IRGPU_RESOURCE_BUFFER, IRGPU_ACCESS_READ);')
    lines.append(
        '\tIRGpuInterfaceField interfaceField = IRGpuInterfaceField("", scalarType(IRGPU_SCALAR_FLOAT), '
        "IRGPU_ROLE_VARYING, 0, 0);"
    )
    for struct in module.structs:
        lines.append(f'\tdeclared = IRGpuStruct("{struct.name}");')
        lines.append(f"\tdeclared.size = {struct.size};")
        lines.append(f"\tdeclared.align = {struct.align};")
        lines.append(f'\tdeclared.cName = "{struct.c_name}";')
        for field in struct.fields:
            lines.append(
                f'\tdeclared.fields.push(IRGpuField("{field.name}", {_type(field.type)}, {field.offset}, '
                f"{field.size}, {field.align}));"
            )
        lines.append("\tmodule.structs.push(declared);")
    for function in module.functions:
        _function(lines, function)
    for entry in module.entries:
        _entry(lines, entry)
    lines.extend(["\treturn module;", "}", ""])
    return lines


def driver_source(modules: list[tuple[str, IRGpuModule]], directory: Path, compiler: Path = COMPILER) -> str:
    """A btrc program that emits every entry of `modules` and prints its
    words. `directory` is where the program will be written: its imports are
    relative to it."""
    model = os.path.relpath(compiler / "ir" / "Model.btrc", directory)
    emitter = os.path.relpath(compiler / "ir" / "gpu" / "Spirv.btrc", directory)
    lines = [_PRELUDE.format(model=f"./{model}", emitter=f"./{emitter}")]
    for index, (_, module) in enumerate(modules):
        lines.extend(_module(f"buildModule{index}", module))
    lines.append("int main() {")
    lines.append("\tIRGpuModule module = IRGpuModule();")
    for index, (name, module) in enumerate(modules):
        lines.append(f"\tmodule = buildModule{index}();")
        for position, entry in enumerate(module.entries):
            lines.append(f'\treport("{name}.{entry.name}", module, module.entries.get({position}));')
    lines.extend(["\treturn 0;", "}", ""])
    return "\n".join(lines)


def selfhost_words(
    modules: list[tuple[str, IRGpuModule]], directory: Path, compiler: Path = COMPILER
) -> dict[str, list[int]]:
    """The words `GpuSpirvEmitter` produces for every entry of `modules`,
    keyed by "<module>.<entry>"."""
    program = directory / "SpirvParityDriver.btrc"
    generated = directory / "SpirvParityDriver.c"
    binary = directory / "SpirvParityDriver"
    program.write_text(driver_source(modules, directory, compiler))
    transpiled = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(program),
            "--no-cache",
            "-o",
            str(generated),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        env={**os.environ, "BTRC_CACHE_DIR": str(directory / "reference-cache")},
        timeout=TRANSPILE_TIMEOUT,
        check=False,
    )
    assert transpiled.returncode == 0, transpiled.stderr
    built = subprocess.run(
        [
            *configured_c_compiler(),
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(generated),
            "-o",
            str(binary),
            "-lm",
        ],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
        check=False,
    )
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(binary)], capture_output=True, text=True, timeout=RUN_TIMEOUT, check=False)
    assert ran.returncode == 0, ran.stderr
    words: dict[str, list[int]] = {}
    current: list[int] = []
    for line in ran.stdout.splitlines():
        if line.startswith("entry "):
            current = []
            words[line.split(" ")[1]] = current
        else:
            current.append(int(line))
    return words
