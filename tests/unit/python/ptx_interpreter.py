"""An interpreter for the subset of PTX that the btrc emitter writes.

It lets `test_ptx_emitter.py` run emitted kernels on a machine with no NVIDIA
GPU. It executes the instructions; it does not check the text the way
`ptxas` does, so `test_ptx_assembles.py` loads every payload into a real
driver where there is one. Registers hold raw bits and the instruction's type
says how to read them. Every floating-point instruction rounds to the
precision of its type, so results compare exactly with a correctly rounded
reference. Threads are generators that yield at `bar.sync`.
"""

from __future__ import annotations

import math
import re
import struct
from fractions import Fraction

SIZES = {
    "pred": 1,
    "b8": 8,
    "u8": 8,
    "s8": 8,
    "b16": 16,
    "u16": 16,
    "s16": 16,
    "f16": 16,
    "b32": 32,
    "u32": 32,
    "s32": 32,
    "f32": 32,
    "b64": 64,
    "u64": 64,
    "s64": 64,
    "f64": 64,
}


def f32_bits(value: float) -> int:
    try:
        return struct.unpack("<I", struct.pack("<f", value))[0]
    except OverflowError:
        return 0x7F800000 if value > 0 else 0xFF800000


def bits_f32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def f64_bits(value: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def bits_f64(bits: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", bits & 0xFFFFFFFFFFFFFFFF))[0]


def f16_bits(value: float) -> int:
    try:
        return struct.unpack("<H", struct.pack("<e", value))[0]
    except OverflowError:
        return 0x7C00 if value > 0 else 0xFC00


def bits_f16(bits: int) -> float:
    return struct.unpack("<e", struct.pack("<H", bits & 0xFFFF))[0]


def signed(bits: int, width: int) -> int:
    bits &= (1 << width) - 1
    return bits - (1 << width) if bits >> (width - 1) else bits


class Region:
    def __init__(self, base: int, data: bytearray, space: str) -> None:
        self.base = base
        self.data = data
        self.space = space


class Memory:
    def __init__(self) -> None:
        self.regions: list[Region] = []
        self.next = 0x10000

    def add(self, data: bytearray, space: str) -> int:
        base = self.next
        self.next += (len(data) + 0xFFF) // 0x1000 * 0x1000 + 0x1000
        self.regions.append(Region(base, data, space))
        return base

    def find(self, address: int, size: int, space: str) -> tuple[bytearray, int]:
        for region in self.regions:
            if region.base <= address and address + size <= region.base + len(region.data):
                if space not in ("", region.space):
                    raise RuntimeError(f"address {address:#x} is in {region.space}, accessed as {space}")
                return region.data, address - region.base
        raise RuntimeError(f"bad address {address:#x} size {size} ({space})")


class Function:
    def __init__(self, name: str, entry: bool) -> None:
        self.name = name
        self.entry = entry
        self.ret: tuple[str, int] | None = None  # (name, size)
        self.params: list[tuple[str, int]] = []
        self.code: list[tuple] = []
        self.labels: dict[str, int] = {}
        self.regs: dict[str, str] = {}
        self.locals: list[tuple[str, int, int]] = []


PARAM = re.compile(r"\.param\s+(?:\.align\s+(\d+)\s+)?\.(\w+)\s+([\w$]+)(?:\[(\d+)\])?")


def param_size(match: re.Match) -> int:
    kind = match.group(2)
    if match.group(4):
        assert kind == "b8"
        return int(match.group(4))
    return SIZES[kind] // 8


class Module:
    def __init__(self, text: str) -> None:
        self.functions: dict[str, Function] = {}
        self.shared: list[tuple[str, int, int]] = []
        self.version = self.target = self.address_size = ""
        self.parse(text)

    def parse(self, text: str) -> None:
        lines = [line.split("//")[0].rstrip() for line in text.split("\n")]
        index = 0
        while index < len(lines):
            line = lines[index].strip()
            index += 1
            if not line:
                continue
            if line.startswith(".version"):
                self.version = line.split()[1]
            elif line.startswith(".target"):
                self.target = line.split()[1]
            elif line.startswith(".address_size"):
                self.address_size = line.split()[1]
            elif line.startswith(".shared"):
                match = re.fullmatch(r"\.shared\s+\.align\s+(\d+)\s+\.b8\s+([\w$]+)\[(\d+)\];", line)
                assert match, line
                self.shared.append((match.group(2), int(match.group(3)), int(match.group(1))))
            elif line.startswith((".func", ".visible .entry")):
                header = line
                while not header.rstrip().endswith(")") or header.count("(") != header.count(")"):
                    header += " " + lines[index].strip()
                    index += 1
                index = self.parse_function(header, lines, index)
            else:
                raise RuntimeError("unexpected module line: " + line)

    def parse_function(self, header: str, lines: list[str], index: int) -> int:
        entry = header.startswith(".visible .entry")
        rest = header[len(".visible .entry") if entry else len(".func") :].strip()
        function_ret = None
        if rest.startswith("("):
            close = rest.index(")")
            match = PARAM.fullmatch(rest[1:close].strip())
            assert match, rest
            function_ret = (match.group(3), param_size(match))
            rest = rest[close + 1 :].strip()
        name, _, params = rest.partition("(")
        function = Function(name.strip(), entry)
        function.ret = function_ret
        params = params.rsplit(")", 1)[0].strip()
        if params:
            for part in params.split(","):
                match = PARAM.fullmatch(part.strip())
                assert match, part
                function.params.append((match.group(3), param_size(match)))
        assert lines[index].strip() == "{", lines[index]
        index += 1
        depth = 0
        while True:
            line = lines[index].strip()
            index += 1
            if not line:
                continue
            if line == "{":
                depth += 1
                function.code.append(("scope",))
                continue
            if line == "}":
                if depth == 0:
                    break
                depth -= 1
                function.code.append(("endscope",))
                continue
            if line.endswith(":"):
                label = line[:-1]
                assert label not in function.labels, "duplicate label " + label
                function.labels[label] = len(function.code)
                continue
            assert line.endswith(";"), line
            line = line[:-1].strip()
            if line.startswith(".reg"):
                match = re.fullmatch(r"\.reg\s+\.(\w+)\s+(%\w+)<(\d+)>", line)
                assert match, line
                for number in range(int(match.group(3))):
                    reg = match.group(2) + str(number)
                    assert reg not in function.regs, "register declared twice: " + reg
                    function.regs[reg] = match.group(1)
                continue
            if line.startswith(".local"):
                match = re.fullmatch(r"\.local\s+\.align\s+(\d+)\s+\.b8\s+([\w$]+)\[(\d+)\]", line)
                assert match, line
                function.locals.append((match.group(2), int(match.group(3)), int(match.group(1))))
                continue
            if line.startswith(".param"):
                match = PARAM.fullmatch(line)
                assert match, line
                function.code.append(("param", match.group(3), param_size(match)))
                continue
            predicate = None
            if line.startswith("@"):
                guard, line = line.split(None, 1)
                predicate = (guard[1:].lstrip("!"), guard[1] == "!")
            opcode, _, operand_text = line.partition(" ")
            function.code.append(("ins", opcode, split_operands(operand_text), predicate))
        self.functions[function.name] = function
        return index


def split_operands(text: str) -> list[str]:
    operands, depth, current = [], 0, ""
    for char in text:
        if char in "([":
            depth += 1
        if char in ")]":
            depth -= 1
        if char == "," and depth == 0:
            operands.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        operands.append(current.strip())
    return operands


class Thread:
    def __init__(self, machine: Machine, tid, ctaid, ntid, nctaid) -> None:
        self.machine = machine
        self.special = {}
        for name, vector in (
            ("%tid", tid),
            ("%ctaid", ctaid),
            ("%ntid", ntid),
            ("%nctaid", nctaid),
        ):
            for axis, value in zip("xyz", vector, strict=True):
                self.special[f"{name}.{axis}"] = value


class Frame:
    def __init__(self, function: Function) -> None:
        self.function = function
        self.regs: dict[str, int] = {}
        self.symbols: dict[str, int] = {}  # name -> address
        self.scopes: list[list[str]] = []


class Machine:
    def __init__(self, module: Module) -> None:
        self.module = module
        self.memory = Memory()
        self.executed: dict[str, int] = {}

    def alloc(self, size: int, space: str = "global") -> int:
        return self.memory.add(bytearray(size), space)

    def read(self, address: int, size: int) -> bytes:
        data, offset = self.memory.find(address, size, "")
        return bytes(data[offset : offset + size])

    def write(self, address: int, payload: bytes) -> None:
        data, offset = self.memory.find(address, len(payload), "")
        data[offset : offset + len(payload)] = payload

    def call_function(self, name: str, arguments: list[bytes]) -> bytes:
        function = self.module.functions[name]
        frame = Frame(function)
        for (pname, psize), payload in zip(function.params, arguments, strict=True):
            assert len(payload) == psize
            frame.symbols[pname] = self.memory.add(bytearray(payload), "param")
        result = self.memory.add(bytearray(function.ret[1]), "param")
        frame.symbols[function.ret[0]] = result
        thread = Thread(self, (0, 0, 0), (0, 0, 0), (1, 1, 1), (1, 1, 1))
        for _ in self.run(thread, frame):
            raise RuntimeError("barrier in a helper")
        value = self.read(result, function.ret[1])
        self.memory.regions = self.memory.regions[:0]
        self.memory.next = 0x10000
        return value

    def launch(self, name: str, grid, block, params: list[bytes]) -> None:
        function = self.module.functions[name]
        assert function.entry
        assert len(params) == len(function.params), (len(params), function.params)
        for gz in range(grid[2]):
            for gy in range(grid[1]):
                for gx in range(grid[0]):
                    shared = {}
                    for symbol, size, _ in self.module.shared:
                        shared[symbol] = self.memory.add(bytearray(b"\xcd" * size), "shared")
                    threads = []
                    for tz in range(block[2]):
                        for ty in range(block[1]):
                            for tx in range(block[0]):
                                thread = Thread(self, (tx, ty, tz), (gx, gy, gz), block, grid)
                                frame = Frame(function)
                                frame.symbols.update(shared)
                                for (pname, psize), payload in zip(function.params, params, strict=True):
                                    assert len(payload) == psize, (
                                        pname,
                                        len(payload),
                                        psize,
                                    )
                                    frame.symbols[pname] = self.memory.add(bytearray(payload), "param")
                                threads.append(self.run(thread, frame))
                    alive = threads
                    while alive:
                        waiting = []
                        for generator in alive:
                            try:
                                next(generator)
                                waiting.append(generator)
                            except StopIteration:
                                pass
                        assert len(waiting) in (0, len(alive)), "threads disagree at bar.sync"
                        alive = waiting

    # ------------------------------------------------------------------
    def run(self, thread: Thread, frame: Frame):
        function = frame.function
        for symbol, size, _ in function.locals:
            frame.symbols[symbol] = self.memory.add(bytearray(b"\xab" * size), "local")
        pc = 0
        code = function.code
        while pc < len(code):
            item = code[pc]
            pc += 1
            if item[0] == "scope":
                frame.scopes.append([])
                continue
            if item[0] == "endscope":
                for symbol in frame.scopes.pop():
                    del frame.symbols[symbol]
                continue
            if item[0] == "param":
                frame.symbols[item[1]] = self.memory.add(bytearray(item[2]), "param")
                frame.scopes[-1].append(item[1])
                continue
            _, opcode, operands, predicate = item
            if predicate is not None:
                value = self.reg(frame, predicate[0], "pred")
                if bool(value) == predicate[1]:
                    continue
            self.executed[opcode] = self.executed.get(opcode, 0) + 1
            parts = opcode.split(".")
            base = parts[0]
            if base == "bra":
                pc = function.labels[operands[0]]
                continue
            if base == "ret":
                return
            if base == "bar":
                assert opcode == "bar.sync" and operands == ["0"]
                yield
                continue
            if base == "call":
                yield from self.call(thread, frame, operands)
                continue
            self.execute(thread, frame, parts, operands)

    def call(self, thread: Thread, frame: Frame, operands: list[str]):
        ret = None
        if operands[0].startswith("("):
            ret = operands[0][1:-1].strip()
            operands = operands[1:]
        name = operands[0]
        arguments = [part.strip() for part in operands[1][1:-1].split(",") if part.strip()]
        callee = self.module.functions[name]
        assert not callee.entry
        assert len(arguments) == len(callee.params), (name, arguments)
        inner = Frame(callee)
        for (pname, psize), argument in zip(callee.params, arguments, strict=True):
            data, offset = self.memory.find(frame.symbols[argument], psize, "param")
            assert offset == 0 and len(data) == psize, (name, pname, len(data), psize)
            inner.symbols[pname] = self.memory.add(bytearray(data), "param")
        if callee.ret is not None:
            assert ret is not None
            data, _ = self.memory.find(frame.symbols[ret], callee.ret[1], "param")
            assert len(data) == callee.ret[1]
            inner.symbols[callee.ret[0]] = frame.symbols[ret]
        else:
            assert ret is None
        yield from self.run(thread, inner)

    # ------------------------------------------------------------------
    def reg(self, frame: Frame, name: str, kind: str) -> int:
        declared = frame.function.regs.get(name)
        assert declared is not None, f"undeclared register {name} in {frame.function.name}"
        self.check(declared, kind, name)
        assert name in frame.regs, f"register {name} read before written in {frame.function.name}"
        return frame.regs[name]

    @staticmethod
    def check(declared: str, kind: str, name: str) -> None:
        if declared == "pred" or kind == "pred":
            assert declared == kind == "pred", f"{name}: {declared} used as {kind}"
            return
        assert SIZES[declared] >= SIZES[kind], f"{name}: {declared} too small for {kind}"
        if kind[0] == "f" and kind != "f16":
            assert declared[0] in "fb" and SIZES[declared] == SIZES[kind], f"{name}: {declared} used as {kind}"
        if declared[0] == "f":
            assert kind[0] in "fb" and SIZES[declared] == SIZES[kind], f"{name}: {declared} used as {kind}"

    def value(self, thread: Thread, frame: Frame, operand: str, kind: str) -> int:
        """Raw bits of an operand read at type `kind`."""
        if operand.startswith("%"):
            if operand in thread.special:
                assert kind in ("u32", "b32", "s32")
                return thread.special[operand]
            bits = self.reg(frame, operand, kind)
            return bits if kind == "pred" else bits & ((1 << SIZES[kind]) - 1)
        if operand.startswith("0f"):
            assert kind == "f32" and len(operand) == 10, operand
            return int(operand[2:], 16)
        if operand.startswith("0d"):
            assert kind == "f64" and len(operand) == 18, operand
            return int(operand[2:], 16)
        if re.fullmatch(r"-?\d+U?", operand):
            assert kind[0] != "f", f"integer literal {operand} for {kind}"
            return int(operand.rstrip("U")) & ((1 << SIZES[kind]) - 1) if kind != "pred" else int(operand)
        if operand in frame.symbols:
            assert kind in ("u64", "b64")
            return frame.symbols[operand]
        raise RuntimeError("bad operand " + operand)

    def set(self, frame: Frame, name: str, kind: str, bits: int) -> None:
        declared = frame.function.regs.get(name)
        assert declared is not None, f"undeclared register {name} in {frame.function.name}"
        self.check(declared, kind, name)
        frame.regs[name] = (1 if bits else 0) if kind == "pred" else bits & ((1 << SIZES[declared]) - 1)

    def number(self, thread, frame, operand: str, kind: str):
        bits = self.value(thread, frame, operand, kind)
        if kind == "f32":
            return bits_f32(bits)
        if kind == "f64":
            return bits_f64(bits)
        if kind[0] == "s":
            return signed(bits, SIZES[kind])
        return bits

    @staticmethod
    def encode(kind: str, value) -> int:
        if kind == "f32":
            return f32_bits(value)
        if kind == "f64":
            return f64_bits(value)
        return int(value) & ((1 << SIZES[kind]) - 1)

    def address(self, thread, frame, operand: str) -> int:
        assert operand.startswith("[") and operand.endswith("]"), operand
        inner = operand[1:-1]
        offset = 0
        if "+" in inner:
            inner, _, text = inner.partition("+")
            offset = int(text)
        if inner.startswith("%"):
            return self.value(thread, frame, inner, "u64") + offset
        assert inner in frame.symbols, f"unknown symbol {inner} in {frame.function.name}"
        return frame.symbols[inner] + offset

    # ------------------------------------------------------------------
    def execute(self, thread, frame, parts: list[str], operands: list[str]) -> None:
        base = parts[0]
        kind = parts[-1]
        num = lambda operand, k=kind: self.number(thread, frame, operand, k)  # noqa: E731
        put = lambda value, k=kind: self.set(frame, operands[0], k, self.encode(k, value))  # noqa: E731
        is_float = kind in ("f32", "f64")

        def rounded(value):
            if kind == "f32":
                return bits_f32(f32_bits(value))
            return value

        if base == "mov":
            assert len(parts) == 2
            if kind == "pred":
                self.set(
                    frame,
                    operands[0],
                    "pred",
                    self.value(thread, frame, operands[1], "pred"),
                )
            elif operands[1] in frame.symbols:
                assert kind == "u64"
                self.set(frame, operands[0], kind, frame.symbols[operands[1]])
            else:
                self.set(
                    frame,
                    operands[0],
                    kind,
                    self.value(thread, frame, operands[1], kind),
                )
        elif base in ("add", "sub", "mul", "div"):
            a, b = num(operands[1]), num(operands[2])
            if is_float:
                assert parts[1] == "rn" and len(parts) == 3, parts
                try:
                    result = {
                        "add": lambda: a + b,
                        "sub": lambda: a - b,
                        "mul": lambda: a * b,
                        "div": lambda: a / b,
                    }[base]()
                except ZeroDivisionError:
                    result = (
                        math.nan if (a == 0 or math.isnan(a)) else math.copysign(math.inf, a) * math.copysign(1.0, b)
                    )
                except OverflowError:
                    result = math.inf
                put(rounded(result))
            else:
                if base == "mul":
                    assert parts[1] == "lo" and len(parts) == 3, parts
                else:
                    assert len(parts) == 2, parts
                if base == "div":
                    result = 0 if b == 0 else (abs(a) // abs(b)) * (1 if (a < 0) == (b < 0) else -1)
                else:
                    result = {"add": a + b, "sub": a - b, "mul": a * b}[base]
                put(result)
        elif base == "rem":
            a, b = num(operands[1]), num(operands[2])
            put(0 if b == 0 else (abs(a) % abs(b)) * (1 if a >= 0 else -1))
        elif base == "fma":
            assert parts[1] == "rn"
            a, b, c = num(operands[1]), num(operands[2]), num(operands[3])
            if any(math.isnan(v) or math.isinf(v) for v in (a, b, c)):
                put(rounded(a * b + c))
            else:
                exact = Fraction(a) * Fraction(b) + Fraction(c)
                put(float(exact) if kind == "f64" else round_f32(exact))
        elif base in ("neg", "abs"):
            a = num(operands[1])
            put(-a if base == "neg" else abs(a))
            if is_float and base == "neg" and a == 0:
                self.set(
                    frame,
                    operands[0],
                    kind,
                    self.value(thread, frame, operands[1], kind) ^ (1 << (SIZES[kind] - 1)),
                )
        elif base in ("min", "max"):
            a, b = num(operands[1]), num(operands[2])
            if is_float and (math.isnan(a) or math.isnan(b)):
                put(b if math.isnan(a) else a)
            else:
                put(min(a, b) if base == "min" else max(a, b))
        elif base == "sqrt":
            assert parts[1] == "rn"
            a = num(operands[1])
            put(rounded(math.sqrt(a)) if a >= 0 else (a if a == 0 else math.nan))
        elif base in ("and", "or", "xor"):
            assert kind in ("pred", "b32", "b64"), parts
            a = self.value(thread, frame, operands[1], kind)
            b = self.value(thread, frame, operands[2], kind)
            self.set(
                frame,
                operands[0],
                kind,
                {"and": a & b, "or": a | b, "xor": a ^ b}[base],
            )
        elif base == "not":
            assert kind in ("pred", "b32", "b64")
            a = self.value(thread, frame, operands[1], kind)
            self.set(frame, operands[0], kind, (not a) if kind == "pred" else ~a)
        elif base in ("shl", "shr"):
            a = num(operands[1])
            count = self.value(thread, frame, operands[2], "u32")
            width = SIZES[kind]
            if base == "shl":
                assert kind[0] == "b"
                put(0 if count >= width else a << count)
            else:
                assert kind[0] in "us"
                put((-1 if a < 0 else 0) if count >= width else a >> count)
        elif base == "popc":
            self.set(
                frame,
                operands[0],
                "u32",
                bin(self.value(thread, frame, operands[1], kind)).count("1"),
            )
        elif base == "brev":
            bits = self.value(thread, frame, operands[1], kind)
            self.set(frame, operands[0], kind, int(format(bits, f"0{SIZES[kind]}b")[::-1], 2))
        elif base == "setp":
            compare = parts[1]
            a, b = num(operands[1]), num(operands[2])
            unordered = is_float and (math.isnan(a) or math.isnan(b))
            if compare == "nan":
                result = unordered
            elif compare in ("eq", "ne", "lt", "le", "gt", "ge"):
                if compare in ("lt", "le", "gt", "ge"):
                    assert kind[0] in "sf", parts
                result = (not unordered or compare == "ne") and {
                    "eq": a == b,
                    "ne": a != b,
                    "lt": a < b,
                    "le": a <= b,
                    "gt": a > b,
                    "ge": a >= b,
                }[compare]
                if unordered and compare == "ne":
                    assert not is_float, "setp.ne on floats is ordered; use neu"
            elif compare in ("lo", "ls", "hi", "hs"):
                assert kind[0] == "u", parts
                result = {"lo": a < b, "ls": a <= b, "hi": a > b, "hs": a >= b}[compare]
            elif compare == "neu":
                assert is_float
                result = unordered or a != b
            else:
                raise RuntimeError("setp " + compare)
            self.set(frame, operands[0], "pred", result)
        elif base == "selp":
            assert kind in ("b16", "b32", "b64", "f32", "f64"), parts
            chosen = operands[1] if self.value(thread, frame, operands[3], "pred") else operands[2]
            self.value(thread, frame, operands[1], kind)
            self.value(thread, frame, operands[2], kind)
            self.set(frame, operands[0], kind, self.value(thread, frame, chosen, kind))
        elif base == "cvta":
            assert parts == ["cvta", "to", "global", "u64"]
            self.set(frame, operands[0], "u64", self.value(thread, frame, operands[1], "u64"))
        elif base == "cvt":
            self.convert(thread, frame, parts, operands)
        elif base in ("ld", "st"):
            space, kind = parts[1], parts[2]
            assert space in ("global", "shared", "local", "param"), parts
            size = SIZES[kind] // 8
            if base == "ld":
                address = self.address(thread, frame, operands[1])
                data, offset = self.memory.find(address, size, space)
                bits = int.from_bytes(data[offset : offset + size], "little")
                if kind[0] == "s":
                    bits = signed(bits, size * 8)
                declared = frame.function.regs[operands[0]]
                self.check(declared, kind, operands[0])
                frame.regs[operands[0]] = bits & ((1 << SIZES[declared]) - 1)
            else:
                address = self.address(thread, frame, operands[0])
                data, offset = self.memory.find(address, size, space)
                if space == "param":
                    inner = operands[0][1:-1].partition("+")[0]
                    assert not inner.startswith("%"), "st.param through a register"
                declared = frame.function.regs.get(operands[1])
                if declared is not None:
                    assert SIZES[declared] >= SIZES[kind]
                    if declared[0] == "f" or kind[0] == "f":
                        assert SIZES[declared] == SIZES[kind]
                    bits = frame.regs[operands[1]]
                else:
                    bits = self.value(thread, frame, operands[1], kind)
                data[offset : offset + size] = (bits & ((1 << (size * 8)) - 1)).to_bytes(size, "little")
        elif base == "atom":
            space, op, kind = parts[1], parts[2], parts[3]
            assert space in ("global", "shared")
            address = self.address(thread, frame, operands[1])
            data, offset = self.memory.find(address, 4, space)
            old = int.from_bytes(data[offset : offset + 4], "little")
            operand = self.value(thread, frame, operands[2], kind)
            if op in ("and", "or", "xor", "exch"):
                assert kind == "b32", parts
                new = {
                    "and": old & operand,
                    "or": old | operand,
                    "xor": old ^ operand,
                    "exch": operand,
                }[op]
            elif op == "add":
                assert kind in ("u32", "s32")
                new = old + operand
            elif op in ("min", "max"):
                assert kind in ("u32", "s32")
                a, b = (signed(old, 32), signed(operand, 32)) if kind == "s32" else (old, operand)
                new = min(a, b) if op == "min" else max(a, b)
            else:
                raise RuntimeError("atom " + op)
            data[offset : offset + 4] = (new & 0xFFFFFFFF).to_bytes(4, "little")
            self.set(frame, operands[0], kind, old)
        else:
            raise RuntimeError("unknown opcode " + ".".join(parts))

    def convert(self, thread, frame, parts: list[str], operands: list[str]) -> None:
        dst, src = parts[-2], parts[-1]
        mode = parts[1] if len(parts) == 4 else ""
        if src == "f16":
            assert dst == "f32" and not mode
            declared = frame.function.regs[operands[1]]
            assert declared == "b16", "f16 source must be a .b16 register"
            self.set(frame, operands[0], "f32", f32_bits(bits_f16(frame.regs[operands[1]])))
            return
        if dst == "f16":
            assert src == "f32" and mode == "rn"
            assert frame.function.regs[operands[0]] == "b16"
            frame.regs[operands[0]] = f16_bits(self.number(thread, frame, operands[1], "f32"))
            return
        value = self.number(thread, frame, operands[1], src)
        if dst[0] == "f":
            if src[0] == "f":
                if SIZES[dst] > SIZES[src]:
                    assert not mode
                    result = value
                elif SIZES[dst] < SIZES[src]:
                    assert mode == "rn"
                    result = value
                else:
                    assert mode in ("rni", "rzi", "rmi", "rpi")
                    if math.isnan(value) or math.isinf(value):
                        result = value
                    else:
                        result = {
                            "rzi": math.trunc,
                            "rmi": math.floor,
                            "rpi": math.ceil,
                            "rni": round,
                        }[mode](value)
                        result = math.copysign(float(result), value) if result == 0 else float(result)
            else:
                assert mode == "rn"
                result = round_f32(Fraction(value)) if dst == "f32" else float(value)
            self.set(frame, operands[0], dst, self.encode(dst, result))
            return
        if src[0] == "f":
            assert mode in ("rni", "rzi", "rmi", "rpi"), parts
            width = SIZES[dst]
            low, high = (-(1 << (width - 1)), (1 << (width - 1)) - 1) if dst[0] == "s" else (0, (1 << width) - 1)
            if math.isnan(value):
                result = 0
            elif math.isinf(value):
                result = high if value > 0 else low
            else:
                result = {
                    "rzi": math.trunc,
                    "rmi": math.floor,
                    "rpi": math.ceil,
                    "rni": round,
                }[mode](value)
                result = max(low, min(high, result))
            self.set(frame, operands[0], dst, result & ((1 << width) - 1))
            return
        assert not mode
        self.set(frame, operands[0], dst, value & ((1 << SIZES[dst]) - 1))


def round_f32(exact: Fraction) -> float:
    """Correctly rounded float32 of an exact rational."""
    if exact == 0:
        return 0.0
    sign = -1 if exact < 0 else 1
    magnitude = abs(exact)
    exponent = math.floor(math.log2(magnitude)) if magnitude > 0 else 0
    while Fraction(2) ** exponent > magnitude:
        exponent -= 1
    while Fraction(2) ** (exponent + 1) <= magnitude:
        exponent += 1
    exponent = max(exponent, -126)
    quantum = Fraction(2) ** (exponent - 23)
    scaled = magnitude / quantum
    integer = scaled.numerator // scaled.denominator
    remainder = scaled - integer
    if remainder > Fraction(1, 2) or (remainder == Fraction(1, 2) and integer % 2 == 1):
        integer += 1
    result = float(integer * quantum)
    if result > 3.4028234663852886e38:
        result = math.inf
    return sign * result
