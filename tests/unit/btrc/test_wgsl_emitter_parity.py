"""Stage 6 WGSL parity: the self-hosted ``GpuWgslEmitter`` prints the text ``WgslEmitter`` prints.

Both emitters run on the hand-built modules of
``tests/unit/python/test_wgsl_emitter.py`` and on the modules the reference
compiler's Stage 4 builds from its source programs. The self-hosted emitter
receives them as the records ``GpuModuleText`` writes, which the driver
``fixtures/WgslEmitterDriver.btrc`` reads back into ``IRGpuModule`` values;
the reference compiler builds that driver. The same driver asks the
self-hosted registry for D33, so both compilers refuse the same entries with
the same text. Across the GPU corpus, both compilers embed the same WGSL.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.backend.gpu_shaders import GpuShaderEmitters
from src.compiler.python.backend.wgsl_emitter import WgslEmitter
from src.compiler.python.ir.nodes import (
    IRGpuEntry,
    IRGpuInstruction,
    IRGpuInterfaceField,
    IRGpuInterfaceRole,
    IRGpuModule,
    IRGpuOp,
    IRGpuScalar,
    IRGpuStage,
    IRGpuType,
    IRGpuTypeKind,
)
from tests.harness.corpus_files import language_test_files
from tests.unit.python.test_wgsl_emitter import (
    GpuTypes,
    WgslFixtures,
    WgslPayloads,
    WgslRejections,
    WgslSources,
)

REPO = Path(__file__).resolve().parents[3]
DRIVER = REPO / "tests/unit/btrc/fixtures/WgslEmitterDriver.btrc"


class GpuModuleText:
    """Writes modules as the records the driver reads.

    One record per line, words separated by one space, enumerations as the
    integers of ``src/compiler/btrc/ir/Model.btrc`` and an empty string as
    ``-``.
    """

    @classmethod
    def render(cls, modules: dict[str, IRGpuModule]) -> str:
        lines: list[str] = []
        for name, module in modules.items():
            lines.append(f"module {cls._word(name)}")
            for struct in module.structs:
                lines.append(
                    f"struct {cls._word(struct.name)} {struct.size} {struct.align} {cls._word(struct.c_name)}"
                )
                for field in struct.fields:
                    placement = f"{field.offset} {field.size} {field.align}"
                    lines.append(
                        f"field {cls._word(field.name)} {placement} {cls._type(field.type)}"
                    )
            for function in module.functions:
                counts = f"{function.value_count} {function.label_count}"
                lines.append(
                    f"function {cls._word(function.name)} {counts} {cls._type(function.return_type)}"
                )
                lines.extend(
                    f"param {cls._word(slot.name)} {cls._type(slot.type)}"
                    for slot in function.params
                )
                lines.extend(
                    f"local {cls._word(slot.name)} {cls._type(slot.type)}"
                    for slot in function.locals
                )
                lines.extend(
                    cls._instruction(instruction)
                    for instruction in function.instructions
                )
            for entry in module.entries:
                lines.extend(cls._entry(entry))
            lines.append("end")
        return "\n".join(lines) + "\n"

    @classmethod
    def _word(cls, text: str) -> str:
        assert " " not in text and "\n" not in text and text != "-", repr(text)
        return text if text else "-"

    @classmethod
    def _numbers(cls, values: list[int]) -> str:
        return " ".join(str(value) for value in [len(values), *values])

    @classmethod
    def _scalar(cls, scalar: IRGpuScalar | None) -> int:
        return 0 if scalar is None else list(IRGpuScalar).index(scalar) + 1

    @classmethod
    def _type(cls, type: IRGpuType | None) -> str:
        if type is None:
            type = GpuTypes.VOID
        kind = list(IRGpuTypeKind).index(type.kind)
        words = [
            kind,
            cls._scalar(type.scalar),
            type.rows,
            type.columns,
            type.length,
            cls._word(type.struct_name),
        ]
        text = " ".join(str(word) for word in words)
        if type.kind is IRGpuTypeKind.ARRAY:
            text += " " + cls._type(type.element)
        return text

    @classmethod
    def _instruction(cls, instruction: IRGpuInstruction) -> str:
        words = [
            "inst",
            str(list(IRGpuOp).index(instruction.op)),
            str(instruction.result),
            str(instruction.index),
            str(instruction.line),
            cls._word(instruction.text),
            cls._numbers(instruction.operands),
            cls._numbers(instruction.labels),
        ]
        if instruction.type is None:
            words.append("0")
        else:
            words.extend(["1", cls._type(instruction.type)])
        return " ".join(words)

    @classmethod
    def _interface(cls, record: str, field: IRGpuInterfaceField) -> str:
        role = list(IRGpuInterfaceRole).index(field.role)
        placement = (
            f"{role} {field.location} {field.field_index} {field.buffer} {field.offset}"
        )
        return f"{record} {cls._word(field.name)} {placement} {cls._type(field.type)}"

    @classmethod
    def _entry(cls, entry: IRGpuEntry) -> list[str]:
        shape = 0 if entry.dispatch_shape is None else entry.dispatch_shape.value
        workgroup = " ".join(str(extent) for extent in entry.workgroup_size)
        names = f"{cls._word(entry.name)} {cls._word(entry.c_name)} {cls._word(entry.symbol)}"
        head = f"entry {names} {list(IRGpuStage).index(entry.stage)}"
        tail = f"{entry.function_index} {cls._word(entry.uniform_struct)} {shape} {workgroup} {entry.required_features}"
        lines = [
            head + " " + tail,
            "functions " + cls._numbers(entry.functions),
            "structs " + cls._numbers(entry.structs),
        ]
        for resource in entry.resources:
            words = [
                "resource",
                cls._word(resource.name),
                str(resource.slot),
                str(resource.kind.value),
                str(resource.access.value),
                str(resource.dimension),
                str(cls._scalar(resource.sample_type)),
                str(resource.format),
                "1" if resource.element_indexed else "0",
            ]
            if resource.element is None:
                words.append("0")
            else:
                words.extend(["1", cls._type(resource.element)])
            lines.append(" ".join(words))
        lines.extend(
            f"shared {cls._word(shared.name)} {shared.length} {cls._type(shared.element)}"
            for shared in entry.shared
        )
        lines.extend(cls._interface("input", field) for field in entry.inputs)
        lines.extend(cls._interface("output", field) for field in entry.outputs)
        lines.extend(
            f"vertexbuffer {cls._word(buffer.struct_name)} {buffer.stride} {1 if buffer.per_instance else 0}"
            for buffer in entry.vertex_buffers
        )
        return lines


def reference_outputs(modules: dict[str, IRGpuModule]) -> dict[str, tuple[str, str]]:
    """`{module.entry: (status, text)}` from the reference emitter and registry, as the driver prints them."""
    registry = GpuShaderEmitters((), False)
    outputs = {}
    for name, module in modules.items():
        for entry in module.entries:
            reason = registry.wgsl_rejection(module, entry)
            key = name + "." + entry.name
            if reason is None:
                outputs[key] = ("wgsl", WgslEmitter.emit(module, entry))
            else:
                outputs[key] = ("d33", reason + "\n")
    return outputs


def hand_built() -> dict[str, IRGpuModule]:
    """The fixtures, then the D33 cases."""
    modules = dict(WgslFixtures.all())
    for key, (module, _) in WgslRejections.all().items():
        modules["refused_" + key.replace(".", "_")] = module
    return modules


def selfhost_outputs(
    driver: Path, modules: dict[str, IRGpuModule], directory: Path
) -> dict[str, tuple[str, str]]:
    """`{module.entry: (status, text)}` from the self-hosted emitter and registry."""
    records = directory / "modules.txt"
    records.write_text(GpuModuleText.render(modules), encoding="utf-8")
    result = subprocess.run(
        [str(driver), str(records)], capture_output=True, text=True, timeout=300
    )
    assert result.returncode == 0, result.stderr
    outputs: dict[str, tuple[str, str]] = {}
    key = ""
    for line in result.stdout.splitlines(keepends=True):
        if line.startswith("== "):
            _, key, status = line.split()
            outputs[key] = (status, "")
        else:
            outputs[key] = (outputs[key][0], outputs[key][1] + line)
    return outputs


@pytest.fixture(scope="module")
def driver(reference_driver) -> Path:
    return reference_driver(DRIVER, compile_flags=("-pedantic-errors",))


@pytest.fixture(scope="module")
def hand_built_outputs(driver, tmp_path_factory) -> dict[str, tuple[str, str]]:
    return selfhost_outputs(
        driver, hand_built(), tmp_path_factory.mktemp("wgsl-parity")
    )


def test_both_compilers_cover_the_same_entries(hand_built_outputs):
    assert list(hand_built_outputs) == list(reference_outputs(hand_built()))


def test_selfhost_text_and_refusals_are_the_reference_ones(hand_built_outputs):
    for key, output in reference_outputs(hand_built()).items():
        assert hand_built_outputs[key] == output, key


def test_selfhost_text_is_the_committed_text(hand_built_outputs):
    for key in WgslFixtures.entries():
        assert hand_built_outputs[key] == ("wgsl", WgslFixtures.golden(key)), key


def test_selfhost_registry_reports_d33_with_the_reference_text(hand_built_outputs):
    for key, (_, reason) in WgslRejections.all().items():
        name = "refused_" + key.replace(".", "_") + "." + key.split(".")[1]
        assert hand_built_outputs[name] == ("d33", reason + "\n"), key


def test_selfhost_text_is_the_reference_text_for_what_stage_4_builds(driver, tmp_path):
    modules = WgslSources.all()
    expected = reference_outputs(modules)
    assert selfhost_outputs(driver, modules, tmp_path) == expected
    assert all(status == "wgsl" for status, _ in expected.values())


def corpus_wgsl(
    compiler: list[str], source: Path, output: Path
) -> dict[str, str] | None:
    """The WGSL payloads one compiler embeds for one program; None when D33 refuses it."""
    command = [
        *compiler,
        str(source),
        "--no-cache",
        "--gpu-target",
        "wgsl",
        "-o",
        str(output),
    ]
    result = subprocess.run(
        command, cwd=REPO, capture_output=True, text=True, timeout=300
    )
    if result.returncode != 0 and "--gpu-target wgsl: " in result.stderr:
        return None
    assert result.returncode == 0, result.stderr
    return WgslPayloads.read(output.read_text(encoding="utf-8"), source.stem)


def test_both_compilers_embed_the_same_wgsl_for_the_gpu_corpus(
    immutable_btrcc, tmp_path
):
    corpus = REPO / "tests/corpus"
    reference = [sys.executable, "-m", "src.compiler.python.main"]
    compared = 0
    for relative in sorted(language_test_files(corpus)):
        if Path(relative).parts[0] != "gpu":
            continue
        source = corpus / relative
        expected = corpus_wgsl(reference, source, tmp_path / f"{source.stem}.py.c")
        selfhosted = corpus_wgsl(
            [str(immutable_btrcc)], source, tmp_path / f"{source.stem}.btrc.c"
        )
        assert selfhosted == expected, relative
        if expected:
            compared += len(expected)
    assert compared, "the GPU corpus embeds no WGSL payload"
