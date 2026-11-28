"""Library.Core.Bytes.BitReader, Bits and the Bytes loads keep ownership work out of decoder loops.

Entropy decoders call peek/skip/read once per code. The reference compiler's C
for those methods, and for a caller's loop over a local reader, must contain no
retain or release, no allocation, no cleanup registration and no try frame;
only the out-of-range throw may call into the runtime. The loop passes plain
locals as arguments, as the module documents: a call nested in a reader
method's arguments still makes the compiler retain the reader around it.
"""

from __future__ import annotations

import re

import pytest

from src.compiler.python import Compiler, CompilerOptions

SOURCE = """
import Library.Core.Bytes;
import Library.Core.Bytes.BitReader;
import Library.Core.Bytes.Bits;

long long decodeLoop(BitReader reader, int codes) {
    long long checksum = 0LL;
    for (int i = 0; i < codes; i++) {
        long long code = reader.peek(16);
        int length = 1 + Bits.countLeadingZeros((unsigned long long)code << 48);
        reader.skip(length);
        checksum += reader.read(5);
        reader.alignToByte();
    }
    return checksum;
}

long long loadLoop(Bytes data, int count) {
    long long checksum = 0LL;
    for (int i = 0; i < count; i++) {
        checksum += (long long)data.loadU32BE((long long)i) + (long long)data.loadU16LE((long long)i);
        checksum += (long long)(data.loadU64BE((long long)i) ^ Bits.byteSwap64(data.loadU64LE((long long)i)));
    }
    return checksum;
}

int main() {
    Bytes data = Bytes.zeros(64);
    print(f"{decodeLoop(BitReader(data, BitOrder.JPEG_STUFFED), 8)} {loadLoop(data, 8)}");
    return 0;
}
"""

HOT_FUNCTIONS = (
    "decodeLoop",
    "loadLoop",
    "BitReader_peek",
    "BitReader_skip",
    "BitReader_read",
    "BitReader_alignToByte",
    "BitReader_refill",
    "BitReader_refillStuffed",
    "BitReader_takeLoadedBytes",
    "BitReader_loadBigEndian",
    "BitReader_loadLittleEndian",
    "Bits_countLeadingZeros",
    "Bits_byteSwap64",
    "Bytes_loadU16LE",
    "Bytes_loadU32BE",
    "Bytes_loadU64BE",
    "Bytes_loadU64LE",
)

FORBIDDEN = (
    "__btrc_arc_retain",
    "__btrc_arc_release",
    "__btrc_register_cleanup",
    "__btrc_register_direct_cleanup",
    "__btrc_cleanup_mark",
    "__btrc_push_try",
    "setjmp",
    "__btrc_safe_realloc",
    "__btrc_safe_calloc",
    "__btrc_string_alloc",
    "malloc(",
    "calloc(",
    "realloc(",
    "snprintf",
)


@pytest.fixture(scope="module")
def generated() -> str:
    result = Compiler().compile(SOURCE, "bit_reader_hot_path.btrc", CompilerOptions(use_cache=False))
    assert result.failure is None, result.failure
    assert result.analyzed is None or not result.analyzed.errors, result.analyzed.errors
    assert result.c_source is not None
    return result.c_source


def _body(generated: str, symbol: str) -> str:
    match = re.search(rf"\b{re.escape(symbol)}\([^;{{]*?\)\s*\{{(?P<body>.*?)\n\}}", generated, re.DOTALL)
    assert match is not None, f"{symbol} has no definition in the generated C"
    return match.group("body")


@pytest.mark.parametrize("symbol", HOT_FUNCTIONS)
def test_hot_path_makes_no_ownership_or_allocation_calls(generated: str, symbol: str) -> None:
    body = _body(generated, symbol)
    found = [token for token in FORBIDDEN if token in body]
    assert found == [], f"{symbol} calls {found}:\n{body}"


def test_width_check_throws_a_literal(generated: str) -> None:
    for symbol in ("BitReader_peek", "BitReader_skip", "BitReader_read"):
        body = _body(generated, symbol)
        assert '"BitReader reads 1 to 57 bits at a time"' in body, body
