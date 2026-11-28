"""GPU IR validation and the canonical dump used by both compilers."""

from pathlib import Path

import pytest

from src.compiler.python import Compiler, CompilerOptions
from src.compiler.python.application.results import CompilerOutput
from src.compiler.python.ir.nodes import (
    IRGpuEntry,
    IRGpuField,
    IRGpuFunction,
    IRGpuInstruction,
    IRGpuModule,
    IRGpuOp,
    IRGpuResource,
    IRGpuScalar,
    IRGpuSlot,
    IRGpuStruct,
    IRGpuType,
    IRGpuTypeKind,
)
from src.compiler.python.ir.verifier import GpuModuleVerifier

CORPUS = Path(__file__).resolve().parents[2] / "corpus/gpu"
SOURCES = tuple(sorted(path.name for path in CORPUS.glob("*.btrc")))
I32 = IRGpuType(IRGpuTypeKind.SCALAR, IRGpuScalar.INT)
BOOL = IRGpuType(IRGpuTypeKind.SCALAR, IRGpuScalar.BOOL)


def dump_source(path):
    result = Compiler().compile(
        path.read_text(), str(path), CompilerOptions(output=CompilerOutput.GPU_IR, dce=False, use_cache=False)
    )
    assert result.successful, result.diagnostics
    return "\n".join(result.gpu_ir_dump_lines()) + "\n"


@pytest.mark.parametrize("filename", SOURCES)
def test_canonical_shader_dump(filename):
    text = dump_source(CORPUS / filename)
    assert text.startswith("gpu-module\n")
    assert "object at 0x" not in text


def instruction(op, result=0, type=None, args=(), **rest):
    return IRGpuInstruction(op, result, type, list(args), **rest)


def probe_module(body, **kwargs):
    function = IRGpuFunction(
        "probe", IRGpuType(), locals=[IRGpuSlot("local", I32)], instructions=body, value_count=4, label_count=3
    )
    return IRGpuModule(functions=[function], **kwargs)


def validate(body, **kwargs):
    GpuModuleVerifier(probe_module(body, **kwargs)).validate()


CONST = instruction(IRGpuOp.CONST, 1, I32, text="42")
CONDITION = instruction(IRGpuOp.CONST, 1, BOOL, text="true")
IF = instruction(IRGpuOp.IF, args=[1], index=1, labels=[1, 2, 3])
THEN = instruction(IRGpuOp.CONST, 2, I32, text="1")
END = instruction(IRGpuOp.END_IF)


INVALID_INSTRUCTIONS = [
    ([instruction(IRGpuOp.CONST, 1, text="0")], "untyped result"),
    ([CONST, CONST], "invalid value definition"),
    ([instruction(IRGpuOp.ADD, 1, I32, [2, 2])], "value outside its region"),
    (
        [CONDITION, IF, THEN, instruction(IRGpuOp.ELSE), instruction(IRGpuOp.NEG, 3, I32, [2]), END],
        "value outside its region",
    ),
    (
        [instruction(IRGpuOp.REF_LOCAL, 1, I32, index=0), instruction(IRGpuOp.NEG, 2, I32, [1])],
        "invalid reference use",
    ),
    ([END], "mismatched region end"),
    ([instruction(IRGpuOp.RETURN), CONST], "instruction after terminator"),
    ([instruction(IRGpuOp.CONTINUE)], "continue outside loop"),
    ([CONDITION, instruction(IRGpuOp.IF, args=[1], index=1, labels=[1, 1, 2])], "invalid block label"),
    ([instruction(IRGpuOp.CALL, index=0)], "call does not target an earlier function"),
    ([instruction(IRGpuOp.CONST, 1, I32, text="042")], "invalid constant"),
]


@pytest.mark.parametrize(("instructions", "reason"), INVALID_INSTRUCTIONS)
def test_invalid_instruction_sequence(instructions, reason):
    with pytest.raises(ValueError, match=reason):
        validate(instructions)


def test_closed_entry_and_complete_layout():
    with pytest.raises(ValueError, match="entry omits a reachable struct"):
        validate(
            [],
            entries=[
                IRGpuEntry(resources=[IRGpuResource(element=IRGpuType(IRGpuTypeKind.STRUCT, struct_name="Missing"))])
            ],
        )
    with pytest.raises(ValueError, match="invalid field layout"):
        validate([], structs=[IRGpuStruct("S", [IRGpuField("x", I32, 1, 4, 4)], 8, 4)])
    with pytest.raises(ValueError, match="entry omits a required feature"):
        validate(
            [],
            entries=[
                IRGpuEntry(resources=[IRGpuResource(element=IRGpuType(IRGpuTypeKind.SCALAR, IRGpuScalar.FLOAT16))])
            ],
        )
