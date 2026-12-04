"""Dual-compiler parity for Stage 5 verifiability checks.

Covers @nothrow, @noalloc, @alloc(arena), @must_close, and strict nullability
by default. Passing programs must emit byte-identical C across both compilers;
failing programs must fail in both compilers with matching rendered diagnostics.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.unit.btrc.parity_wave_harness import ParityHarness
from tests.unit.btrc.parity_wave_harness import message as _message

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="requires the POSIX self-host driver")


@pytest.fixture
def harness(immutable_btrcc: Path, tmp_path: Path) -> ParityHarness:
    return ParityHarness(immutable_btrcc, tmp_path)


PASSING_VERIFIABILITY = """
class Arena {
\tpublic int offset = 0;
\tpublic Arena() {}
\tpublic int allocBytes(int n) {
\t\tstring tag = f"bump:{n}";
\t\tself.offset = self.offset + tag.length;
\t\treturn self.offset;
\t}
}

@must_close(close)
class Handle {
\tpublic int id;
\tpublic bool closed = false;
\tpublic Handle(int id) { self.id = id; }
\tpublic void close() { self.closed = true; }
}

@must_close(submit, cancel)
class Batch {
\tpublic int count = 0;
\tpublic Batch() {}
\tpublic void submit() { self.count = self.count + 1; }
\tpublic void cancel() { self.count = -1; }
}

class Wrapper {
\tpublic Handle? handle;
\tpublic Wrapper(Handle? h) { self.handle = h; }
\tclass Wrapper ok(Handle h) { return Wrapper(h); }
\tpublic int peek() {
\t\tvar h = self.handle;
\t\tif (h == null) { return 0; }
\t\treturn h.id;
\t}
\tpublic void dispose() {
\t\tvar h = self.handle;
\t\tif (h != null) { h.close(); }
\t\tself.handle = null;
\t}
}

void helperClose(Handle h) { h.close(); }

Handle? maybeOpen(bool ok) {
\tif (!ok) { return null; }
\treturn Handle(7);
}

Wrapper openWrapped() {
\tHandle h = Handle(9);
\treturn Wrapper.ok(h);
}

void tryThrowWithOuterHandle(bool fail) {
\tHandle h = Handle(3);
\ttry {
\t\tif (fail) { throw "boom"; }
\t} catch (string e) {
\t}
\thelperClose(h);
}

void tryFinallyHandle(bool fail) {
\tHandle h = Handle(4);
\ttry {
\t\tif (fail) { return; }
\t} finally {
\t\th.close();
\t}
}

int earlyReturnNull(bool ok) {
\tHandle? h = maybeOpen(ok);
\tif (h == null) { return 0; }
\tint id = h.id;
\th.close();
\treturn id;
}

void customCloseMethods(bool run) {
\tBatch b = Batch();
\tif (run) {
\t\tb.submit();
\t} else {
\t\tb.cancel();
\t}
}

@nothrow
int safeMath(int x) {
\ttry {
\t\tif (x < 0) { throw "neg"; }
\t\treturn x * 2;
\t} catch (string err) {
\t\treturn 0;
\t}
}

@noalloc
int sumLoop(int n) {
\tint total = 0;
\tfor (int i = 0; i < n; i++) { total = total + i; }
\treturn total;
}

@alloc(arena)
int arenaWork(Arena a, int n) {
\treturn a.allocBytes(n);
}

int main() {
\tArena a = Arena();
\tWrapper w = openWrapped();
\tint v = safeMath(3) + sumLoop(4) + arenaWork(a, 2) + earlyReturnNull(true) + w.peek();
\tw.dispose();
\ttryThrowWithOuterHandle(true);
\ttryFinallyHandle(true);
\tcustomCloseMethods(true);
\treturn v > 0 ? 0 : 1;
}
"""


def test_passing_verifiability_contracts_have_byte_identical_c_parity(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("VerifiabilityPass", PASSING_VERIFIABILITY)
    assert reference.returncode == 0, reference.diagnostics
    assert selfhost.returncode == 0, selfhost.diagnostics
    assert reference.diagnostics == selfhost.diagnostics == ()
    assert reference.c_path.read_text(encoding="utf-8") == selfhost.c_path.read_text(encoding="utf-8")


NOTHROW_VIOLATION = """
void inner() { throw "fail"; }

@nothrow
void outer() { inner(); }

int main() { outer(); return 0; }
"""


def test_nothrow_transitive_violation_matches_in_both_compilers(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("NothrowFail", NOTHROW_VIOLATION)
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert reference.diagnostics == selfhost.diagnostics
    assert [_message(b) for b in reference.diagnostics] == [
        "error: @nothrow callable 'outer' reaches forbidden throw operation 'throw statement' via outer -> inner"
    ]


NOALLOC_VIOLATION = """
string formatTag(int n) { return f"n={n}"; }

@noalloc
int hotLoop(int n) {
\tstring s = formatTag(n);
\treturn s.length;
}

int main() { return hotLoop(3); }
"""


def test_noalloc_transitive_violation_matches_in_both_compilers(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("NoallocFail", NOALLOC_VIOLATION)
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert reference.diagnostics == selfhost.diagnostics
    assert [_message(b) for b in reference.diagnostics] == [
        "error: @noalloc callable 'hotLoop' reaches forbidden allocation 'string interpolation' via hotLoop -> formatTag"
    ]


ALLOC_ARENA_VIOLATION = """
@alloc(arena)
int badArena(int n) {
\tVector<int> items = [n];
\treturn items.length;
}

int main() { return badArena(1); }
"""


def test_alloc_arena_heap_violation_matches_in_both_compilers(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("AllocArenaFail", ALLOC_ARENA_VIOLATION)
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert reference.diagnostics == selfhost.diagnostics
    assert [_message(b) for b in reference.diagnostics] == [
        "error: @alloc(arena) callable 'badArena' reaches forbidden heap allocation 'collection literal' via badArena"
    ]


MUST_CLOSE_EARLY_RETURN_LEAK = """
@must_close(close)
class Resource {
\tpublic int v = 0;
\tpublic Resource() {}
\tpublic void close() { self.v = 1; }
}

int leaky(bool early) {
\tResource r = Resource();
\tif (early) { return 1; }
\tr.close();
\treturn 0;
}

int main() { return leaky(true); }
"""


def test_must_close_early_return_leak_matches_in_both_compilers(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("MustCloseEarlyLeak", MUST_CLOSE_EARLY_RETURN_LEAK)
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert reference.diagnostics == selfhost.diagnostics
    assert [_message(b) for b in reference.diagnostics] == [
        "error: @must_close resource 'r' of type 'Resource' may leak on exit"
    ]


MUST_CLOSE_THROW_INSIDE_TRY_LEAK = """
@must_close(close)
class Resource {
\tpublic int v = 0;
\tpublic Resource() {}
\tpublic void close() { self.v = 1; }
}

void leakyInnerThrow() {
\ttry {
\t\tResource r = Resource();
\t\tthrow "err";
\t} catch (string e) {
\t}
}

int main() { leakyInnerThrow(); return 0; }
"""


def test_must_close_inner_try_throw_leak_matches_in_both_compilers(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("MustCloseTryLeak", MUST_CLOSE_THROW_INSIDE_TRY_LEAK)
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert reference.diagnostics == selfhost.diagnostics
    assert [_message(b) for b in reference.diagnostics] == [
        "error: @must_close resource 'r' of type 'Resource' may leak on exit"
    ]


STRICT_NULLABLE_ERROR = """
class Box {
\tpublic int val;
\tpublic Box(int v) { self.val = v; }
}

int read(Box? b) { return b.val; }

int main() { return read(null); }
"""


def test_strict_nullable_is_compile_error_by_default_in_both_compilers(harness: ParityHarness) -> None:
    reference, selfhost = harness.compile("StrictNullableErr", STRICT_NULLABLE_ERROR)
    assert reference.returncode != 0
    assert selfhost.returncode != 0
    assert reference.diagnostics == selfhost.diagnostics
    assert [_message(b) for b in reference.diagnostics] == [
        "error: Non-optional access '.val' on nullable type 'Box?' — use '?.val' or check for null"
    ]
