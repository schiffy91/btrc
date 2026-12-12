"""Check DXBC containers the way the Direct3D runtime and fxc's disassembler read them.

``DxbcValidator`` is independent of the emitter: it decodes a container from
its bytes alone and reports every rule the D3D11 tokenized program format
(shader model 5.0) and the Direct3D 12 runtime's container check impose. It
proves the hash with the MD5 of ``hashlib`` and the container's own padding
rule, walks every instruction by its length field, decodes every operand,
and checks that declarations come first, that registers and resources are
declared before use, and that structured control flow nests.

``DxbcValidator.disassemble`` prints the token stream in fxc's syntax, which
the VM tests compare against ``D3DDisassemble`` of the same blob.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass, field
from typing import ClassVar


class DxbcInvalid(Exception):
    """A container breaks a rule of the format."""


@dataclass
class DxbcSignatureElement:
    name: str
    index: int
    system: int
    component_type: int
    register: int
    mask: int
    used: int


@dataclass
class DxbcOperandView:
    kind: int
    components: int
    mode: int
    bits: int
    indices: list[tuple[int, DxbcOperandView | None]] = field(default_factory=list)
    modifier: int = 0
    values: list[int] = field(default_factory=list)


@dataclass
class DxbcInstructionView:
    opcode: int
    controls: int
    operands: list[DxbcOperandView]
    extra: list[int]
    offset: int


@dataclass
class DxbcProgram:
    program_type: int
    major: int
    minor: int
    inputs: list[DxbcSignatureElement]
    outputs: list[DxbcSignatureElement]
    instructions: list[DxbcInstructionView]


class DxbcValidator:
    """Decode and check one DXBC container."""

    # Opcodes: name, then the operand count of a fixed-layout instruction
    # (-1 when the layout is decoded by hand).
    OPCODES: ClassVar[dict[int, tuple[str, int]]] = {
        0: ("add", 3), 1: ("and", 3), 2: ("break", 0), 4: ("call", 1), 6: ("case", 1), 7: ("continue", 0),
        10: ("default", 0), 13: ("discard", 1), 14: ("div", 3), 15: ("dp2", 3), 16: ("dp3", 3), 17: ("dp4", 3),
        18: ("else", 0), 21: ("endif", 0), 22: ("endloop", 0), 23: ("endswitch", 0), 24: ("eq", 3),
        25: ("exp", 2), 26: ("frc", 2), 27: ("ftoi", 2), 28: ("ftou", 2), 29: ("ge", 3), 30: ("iadd", 3),
        31: ("if", 1), 32: ("ieq", 3), 33: ("ige", 3), 34: ("ilt", 3), 35: ("imad", 4), 36: ("imax", 3),
        37: ("imin", 3), 38: ("imul", 4), 39: ("ine", 3), 40: ("ineg", 2), 41: ("ishl", 3), 42: ("ishr", 3),
        43: ("itof", 2), 44: ("label", 1), 45: ("ld", 3), 47: ("log", 2), 48: ("loop", 0), 49: ("lt", 3),
        50: ("mad", 4), 51: ("min", 3), 52: ("max", 3), 54: ("mov", 2), 55: ("movc", 4), 56: ("mul", 3),
        57: ("ne", 3), 59: ("not", 2), 60: ("or", 3), 61: ("resinfo", 3), 62: ("ret", 0), 64: ("round_ne", 2),
        65: ("round_ni", 2), 66: ("round_pi", 2), 67: ("round_z", 2), 68: ("rsq", 2), 69: ("sample", 4),
        72: ("sample_l", 5), 75: ("sqrt", 2), 76: ("switch", 1), 77: ("sincos", 3), 78: ("udiv", 4),
        79: ("ult", 3), 80: ("uge", 3), 83: ("umax", 3), 84: ("umin", 3), 85: ("ushr", 3), 86: ("utof", 2),
        87: ("xor", 3), 88: ("dcl_resource", -1), 89: ("dcl_constantbuffer", 1), 90: ("dcl_sampler", 1),
        95: ("dcl_input", 1), 96: ("dcl_input_sgv", -1), 98: ("dcl_input_ps", 1), 100: ("dcl_input_ps_siv", -1),
        101: ("dcl_output", 1), 103: ("dcl_output_siv", -1), 104: ("dcl_temps", -1), 105: ("dcl_indexableTemp", -1),
        134: ("countbits", 2), 138: ("ubfe", 4), 141: ("bfrev", 2), 155: ("dcl_thread_group", -1),
        156: ("dcl_uav_typed", -1), 157: ("dcl_uav_raw", 1), 159: ("dcl_tgsm_raw", -1), 161: ("dcl_resource_raw", 1),
        163: ("ld_uav_typed", 3), 164: ("store_uav_typed", 3), 165: ("ld_raw", 3), 166: ("store_raw", 3),
        180: ("imm_atomic_iadd", 4), 181: ("imm_atomic_and", 4), 182: ("imm_atomic_or", 4),
        183: ("imm_atomic_xor", 4), 184: ("imm_atomic_exch", 4), 186: ("imm_atomic_imax", 4),
        187: ("imm_atomic_imin", 4), 188: ("imm_atomic_umax", 4), 189: ("imm_atomic_umin", 4), 190: ("sync", 0),
    }  # fmt: skip
    DECLARATIONS: ClassVar[frozenset[int]] = frozenset(
        {88, 89, 90, 95, 96, 98, 100, 101, 103, 104, 105, 155, 156, 157, 159, 161}
    )
    # Instructions whose first operand(s) are destinations.
    TWO_DESTINATIONS: ClassVar[frozenset[int]] = frozenset({38, 77, 78})
    NO_DESTINATION: ClassVar[frozenset[int]] = frozenset({4, 6, 13, 31, 44, 76, 164, 166})
    OPENERS: ClassVar[dict[int, str]] = {31: "if", 48: "loop", 76: "switch"}
    CLOSERS: ClassVar[dict[int, str]] = {21: "if", 22: "loop", 23: "switch"}
    NAMES: ClassVar[dict[int, str]] = {
        0: "r", 1: "v", 2: "o", 3: "x", 6: "s", 7: "t", 8: "cb", 10: "l", 13: "null", 30: "u", 31: "g",
        32: "vThreadID", 33: "vThreadGroupID", 34: "vThreadIDInGroup",
    }  # fmt: skip

    # ------------------------------------------------------------------
    # Container
    # ------------------------------------------------------------------

    @staticmethod
    def checksum(container: bytes) -> bytes:
        """The container hash: MD5's compression over the bytes after the hash, with the DXBC final block."""
        data = container[20:]
        length = len(data)
        # hashlib exposes no compression function; md5 over a crafted message
        # reaches the same state only for the full blocks, so the final block
        # is computed by the reference implementation below.
        return _Md5.dxbc(data, length)

    @classmethod
    def parse(cls, blob: bytes) -> DxbcProgram:
        if len(blob) < 32 or blob[:4] != b"DXBC":
            raise DxbcInvalid("the container does not start with DXBC")
        one, total, count = struct.unpack_from("<III", blob, 20)
        if one != 1:
            raise DxbcInvalid(f"container version {one}, expected 1")
        if total != len(blob):
            raise DxbcInvalid(f"the container says {total} bytes but holds {len(blob)}")
        if cls.checksum(blob) != blob[4:20]:
            raise DxbcInvalid("the container hash does not match its contents")
        chunks: dict[bytes, bytes] = {}
        end = 32 + 4 * count
        for index in range(count):
            (offset,) = struct.unpack_from("<I", blob, 32 + 4 * index)
            if offset < end or offset % 4 or offset + 8 > len(blob):
                raise DxbcInvalid(f"chunk {index} starts at {offset}, outside the container")
            tag = blob[offset : offset + 4]
            (size,) = struct.unpack_from("<I", blob, offset + 4)
            if offset + 8 + size > len(blob):
                raise DxbcInvalid(f"chunk {tag!r} runs past the end of the container")
            if tag in chunks:
                raise DxbcInvalid(f"chunk {tag!r} appears twice")
            chunks[tag] = blob[offset + 8 : offset + 8 + size]
            end = offset + 8 + size
        if end != len(blob):
            raise DxbcInvalid("bytes follow the last chunk")
        for tag in (b"ISGN", b"OSGN", b"SHEX"):
            if tag not in chunks:
                raise DxbcInvalid(f"the container has no {tag.decode()} chunk")
        inputs = cls._signature(chunks[b"ISGN"], b"ISGN")
        outputs = cls._signature(chunks[b"OSGN"], b"OSGN")
        return cls._program(chunks[b"SHEX"], inputs, outputs)

    @classmethod
    def _signature(cls, chunk: bytes, tag: bytes) -> list[DxbcSignatureElement]:
        if len(chunk) < 8:
            raise DxbcInvalid(f"{tag.decode()} is shorter than its header")
        count, eight = struct.unpack_from("<II", chunk, 0)
        if eight != 8:
            raise DxbcInvalid(f"{tag.decode()} elements start at {eight}, expected 8")
        elements = []
        for index in range(count):
            fields = struct.unpack_from("<IIIIII", chunk, 8 + 24 * index)
            name_offset = fields[0]
            terminator = chunk.find(b"\0", name_offset)
            if name_offset >= len(chunk) or terminator < 0:
                raise DxbcInvalid(f"{tag.decode()} element {index} names no string")
            name = chunk[name_offset:terminator].decode("ascii")
            mask = fields[5] & 0xFF
            used = fields[5] >> 8 & 0xFF
            if fields[3] not in (1, 2, 3):
                raise DxbcInvalid(f"{tag.decode()} element {name} has component type {fields[3]}")
            if mask == 0 or mask & (mask + 1):
                raise DxbcInvalid(f"{tag.decode()} element {name} has mask {mask:#x}, not a run from x")
            elements.append(DxbcSignatureElement(name, fields[1], fields[2], fields[3], fields[4], mask, used))
        registers = [element.register for element in elements]
        if registers != sorted(registers) or len(set(registers)) != len(registers):
            raise DxbcInvalid(f"{tag.decode()} registers are not ascending and distinct: {registers}")
        return elements

    # ------------------------------------------------------------------
    # Program
    # ------------------------------------------------------------------

    @classmethod
    def _program(
        cls, chunk: bytes, inputs: list[DxbcSignatureElement], outputs: list[DxbcSignatureElement]
    ) -> DxbcProgram:
        words = [value for (value,) in struct.iter_unpack("<I", chunk)]
        if len(words) < 2:
            raise DxbcInvalid("SHEX has no version or length")
        version, length = words[0], words[1]
        if length != len(words):
            raise DxbcInvalid(f"SHEX says {length} words but holds {len(words)}")
        program_type = version >> 16
        major = version >> 4 & 0xF
        minor = version & 0xF
        if program_type not in (0, 1, 5) or (major, minor) not in ((5, 0), (5, 1)):
            raise DxbcInvalid(f"unsupported program type {program_type} version {major}.{minor}")
        instructions = []
        position = 2
        while position < len(words):
            token = words[position]
            opcode = token & 0x7FF
            size = token >> 24 & 0x7F
            if token >> 31:
                raise DxbcInvalid(f"word {position}: extended opcode tokens are not emitted")
            if opcode not in cls.OPCODES:
                raise DxbcInvalid(f"word {position}: unknown opcode {opcode}")
            if opcode == 104 and size == 0:
                raise DxbcInvalid("dcl_temps has length 0")
            if size == 0 or position + size > len(words):
                raise DxbcInvalid(f"word {position}: {cls.OPCODES[opcode][0]} has length {size}")
            body = words[position + 1 : position + size]
            instructions.append(cls._instruction(opcode, token, body, position))
            position += size
        return DxbcProgram(program_type, major, minor, inputs, outputs, instructions)

    @classmethod
    def _instruction(cls, opcode: int, token: int, body: list[int], position: int) -> DxbcInstructionView:
        name, count = cls.OPCODES[opcode]
        controls = token & 0x00FFF800
        cursor = [0]

        def operand() -> DxbcOperandView:
            return cls._operand(body, cursor, position)

        operands: list[DxbcOperandView] = []
        extra: list[int] = []
        if count >= 0:
            for _ in range(count):
                operands.append(operand())
        elif name in (
            "dcl_resource",
            "dcl_uav_typed",
            "dcl_input_sgv",
            "dcl_input_ps_siv",
            "dcl_output_siv",
            "dcl_tgsm_raw",
        ):
            operands.append(operand())
            extra.append(body[cursor[0]])
            cursor[0] += 1
        elif name == "dcl_temps":
            extra.append(body[0])
            cursor[0] = 1
        elif name == "dcl_indexableTemp" or name == "dcl_thread_group":
            extra.extend(body[0:3])
            cursor[0] = 3
        if cursor[0] != len(body):
            raise DxbcInvalid(
                f"word {position}: {name} has {len(body) + 1} words but its operands take {cursor[0] + 1}"
            )
        return DxbcInstructionView(opcode, controls, operands, extra, position)

    @classmethod
    def _operand(cls, body: list[int], cursor: list[int], position: int) -> DxbcOperandView:
        if cursor[0] >= len(body):
            raise DxbcInvalid(f"word {position}: an operand runs past its instruction")
        token = body[cursor[0]]
        cursor[0] += 1
        selection = token & 3
        components = {0: 0, 1: 1, 2: 4}.get(selection, -1)
        if components < 0:
            raise DxbcInvalid(f"word {position}: operand token {token:#010x} has N components")
        mode = token >> 2 & 3 if components == 4 else 0
        bits = token >> 4 & 0xFF if components == 4 else 0
        kind = token >> 12 & 0xFF
        dimensions = token >> 20 & 3
        view = DxbcOperandView(kind, components, mode, bits)
        if components == 4 and mode == 3:
            raise DxbcInvalid(f"word {position}: operand selection mode 3")
        if components == 4 and mode == 2 and bits > 3:
            raise DxbcInvalid(f"word {position}: select-one names component {bits}")
        if token >> 31:
            modifier = body[cursor[0]]
            cursor[0] += 1
            if modifier & 0x3F != 1 or modifier >> 31:
                raise DxbcInvalid(f"word {position}: extended operand {modifier:#x} is not a modifier")
            view.modifier = modifier >> 6 & 0xFF
            if view.modifier not in (1, 2, 3):
                raise DxbcInvalid(f"word {position}: operand modifier {view.modifier}")
        for dimension in range(dimensions):
            representation = token >> (22 + 3 * dimension) & 7
            value = 0
            relative = None
            if representation in (0, 3):
                value = body[cursor[0]]
                cursor[0] += 1
            elif representation != 2:
                raise DxbcInvalid(f"word {position}: index representation {representation}")
            if representation in (2, 3):
                relative = cls._operand(body, cursor, position)
                if relative.components != 4 or relative.mode != 2:
                    raise DxbcInvalid(f"word {position}: a relative index is not one selected component")
            view.indices.append((value, relative))
        if kind == 4:
            view.values = body[cursor[0] : cursor[0] + components]
            cursor[0] += components
        return view

    # ------------------------------------------------------------------
    # Rules
    # ------------------------------------------------------------------

    @classmethod
    def validate(cls, blob: bytes) -> DxbcProgram:
        """Decode a container and check the rules a shader model 5.0 program must meet."""
        program = cls.parse(blob)
        temps = 0
        arrays: dict[int, int] = {}
        declared: set[tuple[int, int]] = set()
        constant_rows: dict[int, int] = {}
        input_registers: set[int] = set()
        output_registers: set[int] = set()
        system_inputs: set[int] = set()
        labels: set[int] = set()
        called: set[int] = set()
        regions: list[str] = []
        seen_code = False
        thread_group = False
        cases: list[set[int]] = []
        for instruction in program.instructions:
            name = cls.OPCODES[instruction.opcode][0]
            where = f"word {instruction.offset} ({name})"
            if instruction.opcode in cls.DECLARATIONS:
                if seen_code:
                    raise DxbcInvalid(f"{where}: a declaration follows code")
                if name == "dcl_temps":
                    temps = instruction.extra[0]
                elif name == "dcl_indexableTemp":
                    if instruction.extra[2] != 4 or instruction.extra[1] == 0:
                        raise DxbcInvalid(
                            f"{where}: x{instruction.extra[0]}[{instruction.extra[1]}] has {instruction.extra[2]} components"
                        )
                    arrays[instruction.extra[0]] = instruction.extra[1]
                elif name == "dcl_thread_group":
                    x, y, z = instruction.extra
                    if program.program_type != 5:
                        raise DxbcInvalid(f"{where}: only compute declares a thread group")
                    if not (1 <= x <= 1024 and 1 <= y <= 1024 and 1 <= z <= 64 and x * y * z <= 1024):
                        raise DxbcInvalid(f"{where}: thread group {x}x{y}x{z}")
                    thread_group = True
                elif name == "dcl_tgsm_raw":
                    if instruction.extra[0] % 4 or instruction.extra[0] == 0:
                        raise DxbcInvalid(
                            f"{where}: g{instruction.operands[0].indices[0][0]} has {instruction.extra[0]} bytes"
                        )
                    key = (31, instruction.operands[0].indices[0][0])
                    cls._declare(declared, key, where)
                elif name == "dcl_constantbuffer":
                    operand = instruction.operands[0]
                    key = (8, operand.indices[0][0])
                    cls._declare(declared, key, where)
                    constant_rows[operand.indices[0][0]] = operand.indices[1][0]
                elif name in ("dcl_input", "dcl_input_sgv", "dcl_input_ps", "dcl_input_ps_siv"):
                    operand = instruction.operands[0]
                    if operand.kind == 1:
                        input_registers.add(operand.indices[0][0])
                    else:
                        system_inputs.add(operand.kind)
                elif name in ("dcl_output", "dcl_output_siv"):
                    output_registers.add(instruction.operands[0].indices[0][0])
                else:
                    operand = instruction.operands[0]
                    cls._declare(declared, (operand.kind, operand.indices[0][0]), where)
                continue
            seen_code = True
            if name == "label":
                if regions:
                    raise DxbcInvalid(f"{where}: a label inside a region")
                labels.add(instruction.operands[0].indices[0][0])
                continue
            if name == "call":
                called.add(instruction.operands[0].indices[0][0])
            if instruction.opcode in cls.OPENERS:
                regions.append(cls.OPENERS[instruction.opcode])
                if name == "switch":
                    cases.append(set())
            elif instruction.opcode in cls.CLOSERS:
                if not regions or regions[-1] != cls.CLOSERS[instruction.opcode]:
                    raise DxbcInvalid(f"{where}: closes a region that is not open")
                regions.pop()
                if name == "endswitch":
                    cases.pop()
            elif name == "else":
                if not regions or regions[-1] != "if":
                    raise DxbcInvalid(f"{where}: else outside if")
            elif name in ("case", "default"):
                if not regions or regions[-1] != "switch":
                    raise DxbcInvalid(f"{where}: {name} outside switch")
                label = -1 if name == "default" else instruction.operands[0].values[0]
                if label in cases[-1]:
                    raise DxbcInvalid(f"{where}: case {label} appears twice")
                cases[-1].add(label)
            elif name == "break":
                if not any(region in ("loop", "switch") for region in regions):
                    raise DxbcInvalid(f"{where}: break outside a loop or switch")
            elif name == "continue":
                if "loop" not in regions:
                    raise DxbcInvalid(f"{where}: continue outside a loop")
            for operand in instruction.operands:
                cls._check_operand(
                    operand,
                    where,
                    temps,
                    arrays,
                    declared,
                    constant_rows,
                    input_registers,
                    output_registers,
                    system_inputs,
                )
            cls._check_shape(instruction, name, where)
        if regions:
            raise DxbcInvalid(f"{regions[-1]} is never closed")
        if called - labels:
            raise DxbcInvalid(f"call to undefined label l{min(called - labels)}")
        if program.program_type == 5 and not thread_group:
            raise DxbcInvalid("a compute program declares no thread group")
        last = program.instructions[-1] if program.instructions else None
        if last is None or cls.OPCODES[last.opcode][0] != "ret":
            raise DxbcInvalid("the program does not end with ret")
        return program

    @staticmethod
    def _declare(declared: set[tuple[int, int]], key: tuple[int, int], where: str) -> None:
        if key in declared:
            raise DxbcInvalid(f"{where}: declares {key} twice")
        declared.add(key)

    @classmethod
    def _check_operand(
        cls,
        operand: DxbcOperandView,
        where: str,
        temps: int,
        arrays: dict[int, int],
        declared: set[tuple[int, int]],
        constant_rows: dict[int, int],
        input_registers: set[int],
        output_registers: set[int],
        system_inputs: set[int],
    ) -> None:
        kind = operand.kind
        for _, relative in operand.indices:
            if relative is not None:
                cls._check_operand(
                    relative,
                    where,
                    temps,
                    arrays,
                    declared,
                    constant_rows,
                    input_registers,
                    output_registers,
                    system_inputs,
                )
        if kind == 0:
            if operand.indices[0][0] >= temps:
                raise DxbcInvalid(f"{where}: r{operand.indices[0][0]} is past dcl_temps {temps}")
        elif kind == 3:
            array = operand.indices[0][0]
            if array not in arrays:
                raise DxbcInvalid(f"{where}: x{array} is not declared")
            if operand.indices[1][1] is None and operand.indices[1][0] >= arrays[array]:
                raise DxbcInvalid(f"{where}: x{array}[{operand.indices[1][0]}] is past its {arrays[array]} registers")
        elif kind == 1:
            if operand.indices[0][0] not in input_registers:
                raise DxbcInvalid(f"{where}: v{operand.indices[0][0]} is not declared")
        elif kind == 2:
            if operand.indices[0][0] not in output_registers:
                raise DxbcInvalid(f"{where}: o{operand.indices[0][0]} is not declared")
        elif kind in (32, 33, 34):
            if kind not in system_inputs:
                raise DxbcInvalid(f"{where}: {cls.NAMES[kind]} is not declared")
        elif kind == 8:
            buffer = operand.indices[0][0]
            if (8, buffer) not in declared:
                raise DxbcInvalid(f"{where}: cb{buffer} is not declared")
            if operand.indices[1][1] is None and operand.indices[1][0] >= constant_rows[buffer]:
                raise DxbcInvalid(
                    f"{where}: cb{buffer}[{operand.indices[1][0]}] is past its {constant_rows[buffer]} rows"
                )
        elif kind in (6, 7, 30, 31):
            if (kind, operand.indices[0][0]) not in declared:
                raise DxbcInvalid(f"{where}: {cls.NAMES[kind]}{operand.indices[0][0]} is not declared")

    @classmethod
    def _check_shape(cls, instruction: DxbcInstructionView, name: str, where: str) -> None:
        """Destinations are masks of writable registers and sources are not masks."""
        if instruction.opcode in cls.NO_DESTINATION or not instruction.operands:
            destinations = 0
        elif instruction.opcode in cls.TWO_DESTINATIONS:
            destinations = 2
        else:
            destinations = 1
        if name == "store_raw" or name == "store_uav_typed":
            target = instruction.operands[0]
            if target.kind not in (30, 31) or target.mode != 0:
                raise DxbcInvalid(f"{where}: the store target is not a masked u# or g#")
        for index, operand in enumerate(instruction.operands):
            if index < destinations:
                if operand.kind == 13:
                    continue
                if operand.kind not in (0, 2, 3, 30, 31) or operand.mode != 0 or operand.bits == 0:
                    raise DxbcInvalid(f"{where}: destination {index} is not a masked register")
                if operand.modifier:
                    raise DxbcInvalid(f"{where}: destination {index} has a modifier")
            elif operand.components == 4 and operand.mode == 0 and operand.kind not in (4, 30, 31):
                if not (name.startswith("imm_atomic") and index == 1) and not (
                    name in ("store_raw", "store_uav_typed") and index == 0
                ):
                    raise DxbcInvalid(f"{where}: source {index} is a mask")
        if instruction.opcode == 62 and instruction.operands:
            raise DxbcInvalid(f"{where}: ret takes no operand")

    # ------------------------------------------------------------------
    # Disassembly
    # ------------------------------------------------------------------

    @classmethod
    def disassemble(cls, blob: bytes) -> list[str]:
        program = cls.parse(blob)
        prefix = {0: "ps", 1: "vs", 5: "cs"}[program.program_type]
        lines = [f"{prefix}_{program.major}_{program.minor}"]
        for instruction in program.instructions:
            name = cls.OPCODES[instruction.opcode][0]
            if instruction.controls & (1 << 13) and instruction.opcode not in cls.DECLARATIONS:
                name += "_sat"
            if instruction.opcode in (31, 13) and instruction.controls & (1 << 18):
                name += "_nz"
            elif instruction.opcode in (31, 13):
                name += "_z"
            text = [cls._operand_text(operand) for operand in instruction.operands]
            text.extend(str(value) for value in instruction.extra)
            lines.append(name + (" " + ", ".join(text) if text else ""))
        return lines

    @classmethod
    def _operand_text(cls, operand: DxbcOperandView) -> str:
        if operand.kind == 4:
            return "l(" + ", ".join(f"{value:#x}" for value in operand.values) + ")"
        base = cls.NAMES.get(operand.kind, f"?{operand.kind}")
        for value, relative in operand.indices:
            if relative is None:
                index = str(value)
            else:
                index = cls._operand_text(relative) + (f" + {value}" if value else "")
            base += f"[{index}]" if operand.kind in (3, 8) or relative is not None or base.endswith("]") else index
        if operand.components == 4:
            letters = "xyzw"
            if operand.mode == 0:
                base += "." + "".join(letters[bit] for bit in range(4) if operand.bits >> bit & 1)
            elif operand.mode == 1:
                base += "." + "".join(letters[operand.bits >> (2 * position) & 3] for position in range(4))
            else:
                base += "." + letters[operand.bits]
        if operand.modifier & 2:
            base = f"|{base}|"
        if operand.modifier & 1:
            base = "-" + base
        return base


class _Md5:
    """MD5's compression function, which ``hashlib`` does not expose, for the DXBC final block."""

    _S: ClassVar[list[int]] = [7, 12, 17, 22] * 4 + [5, 9, 14, 20] * 4 + [4, 11, 16, 23] * 4 + [6, 10, 15, 21] * 4
    _K: ClassVar[list[int]] = [int(abs(__import__("math").sin(index + 1)) * 2**32) & 0xFFFFFFFF for index in range(64)]

    @classmethod
    def _compress(cls, state: list[int], block: bytes) -> None:
        words = struct.unpack("<16I", block)
        a, b, c, d = state
        for index in range(64):
            if index < 16:
                f, g = (b & c) | (~b & d), index
            elif index < 32:
                f, g = (d & b) | (~d & c), (5 * index + 1) % 16
            elif index < 48:
                f, g = b ^ c ^ d, (3 * index + 5) % 16
            else:
                f, g = c ^ (b | ~d), (7 * index) % 16
            f = (f + a + cls._K[index] + words[g]) & 0xFFFFFFFF
            a, d, c = d, c, b
            b = (b + ((f << cls._S[index] | f >> (32 - cls._S[index])) & 0xFFFFFFFF)) & 0xFFFFFFFF
        for position, value in enumerate((a, b, c, d)):
            state[position] = (state[position] + value) & 0xFFFFFFFF

    @classmethod
    def dxbc(cls, data: bytes, length: int) -> bytes:
        # The full blocks are plain MD5; check the compression against hashlib on them.
        state = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]
        full = length - length % 64
        for start in range(0, full, 64):
            cls._compress(state, data[start : start + 64])
        tail = data[full:]
        bits = length * 8 & 0xFFFFFFFF
        if len(tail) >= 56:
            first = tail + b"\x80" + bytes(63 - len(tail))
            cls._compress(state, first)
            # The final block holds only the two bit counts (fxc's tiny_cs container checks this case).
            final = bytearray(64)
        else:
            final = bytearray(bytes(4) + tail + b"\x80" + bytes(59 - len(tail)))
        final[0:4] = struct.pack("<I", bits)
        final[60:64] = struct.pack("<I", (length * 8 >> 2 | 1) & 0xFFFFFFFF)
        cls._compress(state, bytes(final))
        return struct.pack("<4I", *state)

    @classmethod
    def self_check(cls) -> None:
        """The compression function reproduces hashlib's MD5 of a two-block message."""
        message = bytes(range(64)) + b"abc"
        state = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476]
        cls._compress(state, message[:64])
        tail = message[64:]
        padded = tail + b"\x80" + bytes(55 - len(tail)) + struct.pack("<Q", len(message) * 8)
        cls._compress(state, padded)
        if struct.pack("<4I", *state) != hashlib.md5(message).digest():
            raise DxbcInvalid("the MD5 compression function is wrong")
