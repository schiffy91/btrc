"""Dual-compiler parity, concurrency, formatter, and @ui destructor affinity tests."""

from __future__ import annotations

import difflib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.devex.formatter import BtrcFormatter
from tests.harness.toolchains import HOST_C_COMPILERS

REPOSITORY = Path(__file__).resolve().parents[3]
EXEC_TIMEOUT = 30
COMPILE_TIMEOUT = 120


def _reference(source: Path, output: Path, cache: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            str(source),
            "--no-cache",
            "-o",
            str(output),
        ],
        cwd=REPOSITORY,
        env={**os.environ, "BTRC_CACHE_DIR": str(cache)},
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )


def _selfhost(compiler: Path, source: Path, output: Path) -> subprocess.CompletedProcess[str]:
    compiled = subprocess.run(
        [str(compiler), str(source), "-o", str(output)],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    return compiled


def _compile_both_identical(semantic_btrcc: Path, tmp_path: Path, name: str, source_text: str) -> Path:
    source = tmp_path / f"{name}.btrc"
    source.write_text(source_text, encoding="utf-8")
    ref_c = tmp_path / f"{name}.ref.c"
    sh_c = tmp_path / f"{name}.self.c"
    ref = _reference(source, ref_c, tmp_path / f"{name}_cache")
    assert ref.returncode == 0, f"btrcpy failed for {name}:\n{ref.stderr}\n{ref.stdout}"
    sh = _selfhost(semantic_btrcc, source, sh_c)
    assert sh.returncode == 0, f"btrcc failed for {name}:\n{sh.stderr}\n{sh.stdout}"
    ref_text = ref_c.read_text(encoding="utf-8")
    sh_text = sh_c.read_text(encoding="utf-8")
    if ref_text != sh_text:
        diff = "".join(
            difflib.unified_diff(
                ref_text.splitlines(keepends=True),
                sh_text.splitlines(keepends=True),
                fromfile=f"{name}.ref.c",
                tofile=f"{name}.self.c",
            )
        )
        pytest.fail(f"C parity mismatch in {name}:\n{diff[:4000]}")
    return sh_c


def _sanitizer_compiler_and_env() -> tuple[str | None, dict[str, str]]:
    if sys.platform == "darwin":
        # Nix clang-21 on Darwin has a known ASan runtime deadlock; use Apple clang
        # with Nix toolchain environment variables cleared.
        apple_clang = Path("/usr/bin/clang")
        if not apple_clang.is_file():
            return None, {}
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"DEVELOPER_DIR", "SDKROOT", "NIX_LDFLAGS", "LIBRARY_PATH", "NIX_CFLAGS_COMPILE"}
        }
        env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        return str(apple_clang), env
    clang = shutil.which("clang")
    return clang, dict(os.environ)


def _compile_and_run_c(
    c_compiler: str,
    c_source: Path,
    binary: Path,
    *,
    extra_flags: tuple[str, ...] = ("-O2",),
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    compile_proc = subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            *extra_flags,
            str(c_source),
            "-o",
            str(binary),
            "-lm",
            "-lpthread",
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=COMPILE_TIMEOUT,
    )
    assert compile_proc.returncode == 0, f"{c_compiler} failed:\n{compile_proc.stderr}"
    run_proc = subprocess.run(
        [str(binary)],
        env=env,
        capture_output=True,
        text=True,
        timeout=EXEC_TIMEOUT,
    )
    assert run_proc.returncode == 0, (
        f"binary {binary.name} failed rc={run_proc.returncode}:\nstdout={run_proc.stdout}\nstderr={run_proc.stderr}"
    )
    return run_proc


WEAK_PARITY_PROGRAM = r"""
interface IObserver {
	int id();
}

class Base {
	public int tag;

	public Base(int t) { self.tag = t; }
}

class Parent extends Base implements IObserver {
	public Child? child = null;
	class weak Parent? cached = null;

	public Parent(int t) { super(t); }

	public int id() { return self.tag; }

	public void __del__() { gParentDestroyed = gParentDestroyed + 1; }
}

class Child {
	public weak Parent? owner = null;
	public weak Base? baseRef = null;
	public weak IObserver? obsRef = null;

	public Child(Parent p) {
		self.owner = p;
		self.baseRef = p;
		self.obsRef = p;
	}

	public void __del__() { gChildDestroyed = gChildDestroyed + 1; }
}

class WeakBox<T> {
	public weak T? item = null;

	public WeakBox(T? v) { self.item = v; }
}

int gParentDestroyed = 0;
int gChildDestroyed = 0;
weak Parent? gWeak = null;

int earlyReturnWithWeak(Parent p) {
	weak Parent? localW = p;
	Parent? promoted = localW;
	if (promoted != null) {
		return promoted.tag;
	}
	return -1;
}

int unwindWeakOnThrow(Parent p) {
	try {
		weak Parent? localW = p;
		if (localW != null) {
			throw "boom";
		}
	} catch (string err) {
		if (err == "boom") {
			return 1;
		}
	}
	return 0;
}

int main() {
	int weak = 7;
	weak = weak + 3;
	if (weak != 10) { return 1; }

	Child? c = null;
	WeakBox<Parent>? box = null;
	{
		Parent p = Parent(42);
		c = Child(p);
		p.child = c;
		gWeak = p;
		Parent.cached = p;
		box = new WeakBox<Parent>(p);

		if (earlyReturnWithWeak(p) != 42) { return 2; }
		if (unwindWeakOnThrow(p) != 1) { return 3; }

		weak Parent? localW = p;
		Parent? s1 = c.owner;
		if (s1 == null || s1.tag != 42) { return 4; }
		Base? b1 = c.baseRef;
		if (b1 == null || b1.tag != 42) { return 5; }
		IObserver? o1 = c.obsRef;
		if (o1 == null || o1.id() != 42) { return 6; }
		Parent? g1 = gWeak;
		if (g1 == null || g1.tag != 42) { return 7; }
		Parent? sc1 = Parent.cached;
		if (sc1 == null || sc1.tag != 42) { return 8; }
		Parent? bx1 = box.item;
		if (bx1 == null || bx1.tag != 42) { return 9; }
		Parent? l1 = localW;
		if (l1 == null || l1.tag != 42) { return 10; }
		int opt = c.owner?.tag ?? -1;
		if (opt != 42) { return 11; }

		Parent p2 = Parent(77);
		localW = p2;
		Parent? l2 = localW;
		if (l2 == null || l2.tag != 77) { return 12; }
		localW = null;
		if (localW != null) { return 13; }

		weak Parent? ephemeral = Parent(99);
		if (ephemeral != null) { return 14; }
		if (gParentDestroyed != 1) { return 15; }
	}
	if (gParentDestroyed != 3) { return 16; }
	if (gChildDestroyed != 0) { return 17; }
	if (c == null) { return 18; }
	if (c.owner != null) { return 19; }
	if (c.baseRef != null) { return 20; }
	if (c.obsRef != null) { return 21; }
	if (gWeak != null) { return 22; }
	if (Parent.cached != null) { return 23; }
	if (box == null || box.item != null) { return 24; }
	int optDead = c.owner?.tag ?? -99;
	if (optDead != -99) { return 25; }

	c = null;
	box = null;
	if (gChildDestroyed != 1) { return 26; }
	print("WEAK_PARITY_OK");
	return 0;
}
"""


UI_AFFINITY_PROGRAM = r"""
typedef void (*DestroyFn)(void*);

@ui
class UiBase {
	public int id;

	public UiBase(int id) { self.id = id; }

	public void __del__() {
		gDelCount = gDelCount + 1;
		gDelThread = btrc_current_thread_token();
	}
}

class UiButton extends UiBase {
	public UiButton(int id) { super(id); }
}

int gDelCount = 0;
uint64_t gDelThread = 0;
int gDispatchCalls = 0;
bool gHasPending = false;
DestroyFn gPendingFn;
void* gPendingObj = null;

void mockDispatcher(DestroyFn fn, void* obj) {
	gDispatchCalls = gDispatchCalls + 1;
	gPendingFn = fn;
	gPendingObj = obj;
	gHasPending = true;
}

int main() {
	uint64_t mainTok = btrc_current_thread_token();
	btrc_register_ui_destructor_dispatcher(mockDispatcher, mainTok);

	{
		UiButton w1 = UiButton(1);
	}
	if (gDelCount != 1 || gDispatchCalls != 0 || gDelThread != mainTok) { return 1; }

	UiButton? w2 = UiButton(2);
	weak UiButton? weakBtn = w2;
	Atomic<int> ready;
	ready.init(0);
	Atomic<int> go;
	go.init(0);
	Atomic<int>* readyPtr = &ready;
	Atomic<int>* goPtr = &go;
	Thread<int> t = spawn(() => {
		UiButton? held = w2;
		readyPtr->store(1, MemoryOrder.RELEASE);
		while (goPtr->load(MemoryOrder.ACQUIRE) == 0) {}
		if (held == null) { return -1; }
		return held.id;
	});
	while (ready.load(MemoryOrder.ACQUIRE) == 0) {}
	w2 = null;
	go.store(1, MemoryOrder.RELEASE);
	int tid = t.join();
	if (tid != 2) { return 2; }
	if (gDispatchCalls != 1) { return 3; }
	if (gDelCount != 1) { return 4; }
	if (weakBtn != null) { return 5; }
	if (!gHasPending || gPendingObj == null) { return 6; }

	gHasPending = false;
	gPendingFn(gPendingObj);
	gPendingObj = null;
	if (gDelCount != 2 || gDelThread != mainTok) { return 7; }

	btrc_clear_ui_destructor_dispatcher();
	UiButton? w3 = UiButton(3);
	Atomic<int> ready2;
	ready2.init(0);
	Atomic<int> go2;
	go2.init(0);
	Atomic<int>* ready2Ptr = &ready2;
	Atomic<int>* go2Ptr = &go2;
	Thread<int> t2 = spawn(() => {
		UiButton? held = w3;
		ready2Ptr->store(1, MemoryOrder.RELEASE);
		while (go2Ptr->load(MemoryOrder.ACQUIRE) == 0) {}
		if (held == null) { return -1; }
		return held.id;
	});
	while (ready2.load(MemoryOrder.ACQUIRE) == 0) {}
	w3 = null;
	go2.store(1, MemoryOrder.RELEASE);
	int tid2 = t2.join();
	if (tid2 != 3 || gDispatchCalls != 1 || gDelCount != 3) { return 8; }

	print("UI_AFFINITY_OK");
	return 0;
}
"""


WEAK_STRESS_PROGRAM = r"""
class Target {
	public int id;
	public int magic;

	public Target(int id) {
		self.id = id;
		self.magic = 0x12345678;
	}

	public void __del__() {
		if (self.magic != 0x12345678) {
			gBadReads.fetchAdd(1, MemoryOrder.RELAXED);
		}
		self.magic = 0;
		gDestroyed.fetchAdd(1, MemoryOrder.RELAXED);
	}
}

class Holder {
	public weak Target? slot = null;
}

Atomic<int> gDestroyed;
Atomic<int> gBadReads;
Atomic<int> gPromotions;
Atomic<int> gDone;

int main() {
	gDestroyed.init(0);
	gBadReads.init(0);
	gPromotions.init(0);
	gDone.init(0);
	Holder holder = Holder();

	Thread<int> r1 = spawn(() => {
		int seen = 0;
		while (gDone.load(MemoryOrder.ACQUIRE) == 0) {
			Target? t = holder.slot;
			if (t != null) {
				if (t.magic != 0x12345678) {
					gBadReads.fetchAdd(1, MemoryOrder.RELAXED);
				}
				seen = seen + 1;
			}
		}
		gPromotions.fetchAdd(seen, MemoryOrder.RELAXED);
		return seen;
	});

	Thread<int> r2 = spawn(() => {
		int seen = 0;
		while (gDone.load(MemoryOrder.ACQUIRE) == 0) {
			Target? t = holder.slot;
			if (t != null) {
				if (t.magic != 0x12345678) {
					gBadReads.fetchAdd(1, MemoryOrder.RELAXED);
				}
				seen = seen + 1;
			}
		}
		gPromotions.fetchAdd(seen, MemoryOrder.RELAXED);
		return seen;
	});

	int iterations = 250;
	for (int i = 0; i < iterations; i++) {
		Target t = Target(i);
		holder.slot = t;
		for (int spin = 0; spin < 32; spin++) {
			Target? check = holder.slot;
			if (check != null && check.id != i) {
				gBadReads.fetchAdd(1, MemoryOrder.RELAXED);
			}
		}
		if (i % 5 == 0) {
			holder.slot = null;
		}
	}
	gDone.store(1, MemoryOrder.RELEASE);
	int c1 = r1.join();
	int c2 = r2.join();
	if (c1 < 0 || c2 < 0) { return 1; }
	if (holder.slot != null) { return 2; }
	if (gBadReads.load(MemoryOrder.ACQUIRE) != 0) { return 3; }
	if (gDestroyed.load(MemoryOrder.ACQUIRE) != iterations) { return 4; }
	print("WEAK_STRESS_OK");
	return 0;
}
"""


def test_weak_references_full_dual_compiler_parity_and_execution(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    c_path = _compile_both_identical(semantic_btrcc, tmp_path, "weak_parity", WEAK_PARITY_PROGRAM)
    for compiler in HOST_C_COMPILERS:
        tag = Path(compiler).name
        run = _compile_and_run_c(compiler, c_path, tmp_path / f"weak_parity_{tag}")
        assert run.stdout.strip() == "WEAK_PARITY_OK"

    san_cc, san_env = _sanitizer_compiler_and_env()
    if san_cc is not None:
        asan_run = _compile_and_run_c(
            san_cc,
            c_path,
            tmp_path / "weak_parity_asan",
            extra_flags=("-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all"),
            env=san_env,
        )
        assert asan_run.stdout.strip() == "WEAK_PARITY_OK"


def test_ui_class_destructor_affinity_dual_compiler_parity_and_execution(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    c_path = _compile_both_identical(semantic_btrcc, tmp_path, "ui_affinity", UI_AFFINITY_PROGRAM)
    for compiler in HOST_C_COMPILERS:
        tag = Path(compiler).name
        run = _compile_and_run_c(compiler, c_path, tmp_path / f"ui_affinity_{tag}")
        assert run.stdout.strip() == "UI_AFFINITY_OK"

    san_cc, san_env = _sanitizer_compiler_and_env()
    if san_cc is not None:
        for mode, flags in (
            ("asan", ("-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all")),
            ("tsan", ("-O1", "-g", "-fsanitize=thread")),
        ):
            run = _compile_and_run_c(
                san_cc,
                c_path,
                tmp_path / f"ui_affinity_{mode}",
                extra_flags=flags,
                env=san_env,
            )
            assert run.stdout.strip() == "UI_AFFINITY_OK"


def test_weak_references_multithreaded_asan_and_tsan_stress(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    c_path = _compile_both_identical(semantic_btrcc, tmp_path, "weak_stress", WEAK_STRESS_PROGRAM)
    san_cc, san_env = _sanitizer_compiler_and_env()
    if san_cc is None:
        pytest.skip("requires clang with sanitizer support")
    for mode, flags in (
        ("plain", ("-O2",)),
        ("asan", ("-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all")),
        ("tsan", ("-O1", "-g", "-fsanitize=thread")),
    ):
        run = _compile_and_run_c(
            san_cc,
            c_path,
            tmp_path / f"weak_stress_{mode}",
            extra_flags=flags,
            env=san_env,
        )
        assert run.stdout.strip() == "WEAK_STRESS_OK"


@pytest.mark.parametrize(
    ("case_id", "source_text", "expected_diagnostic"),
    (
        (
            "non_nullable_field",
            "class A {}\nclass B { public weak A f; }\nint main() { return 0; }\n",
            "weak reference must have a nullable type (use 'T?')",
        ),
        (
            "non_nullable_local",
            "class A {}\nint main() { A a = A(); weak A w = a; return 0; }\n",
            "weak reference must have a nullable type (use 'T?')",
        ),
        (
            "primitive_field",
            "class B { public weak int? f; }\nint main() { return 0; }\n",
            "weak reference requires a nullable class or interface type",
        ),
        (
            "string_field",
            "class B { public weak string? f; }\nint main() { return 0; }\n",
            "weak reference requires a nullable class or interface type",
        ),
        (
            "struct_field",
            "struct Pt { int x; };\nclass B { public weak Pt? f; }\nint main() { return 0; }\n",
            "weak reference requires a nullable class or interface type",
        ),
        (
            "weak_var_inferred",
            "class A {}\nint main() { A a = A(); weak var w = a; return 0; }\n",
            "weak",
        ),
        (
            "keep_weak_field",
            "class A {}\nclass B { public keep weak A? f = null; }\nint main() { return 0; }\n",
            "weak cannot be combined with 'keep'",
        ),
        (
            "weak_state_field",
            "class A {}\nclass B { @state public weak A? f = null; }\nint main() { return 0; }\n",
            "weak",
        ),
        (
            "addr_of_weak",
            "class A {}\nint main() { weak A? w = null; void* p = &w; return p != null ? 1 : 0; }\n",
            "cannot take address of weak reference",
        ),
        (
            "delete_weak",
            "class A {}\nint main() { weak A? w = null; delete w; return 0; }\n",
            "cannot delete weak reference",
        ),
        (
            "release_weak",
            "class A {}\nint main() { weak A? w = null; release w; return 0; }\n",
            "cannot release weak reference",
        ),
        (
            "keep_weak",
            "class A {}\nint main() { weak A? w = null; keep w; return 0; }\n",
            "cannot keep weak reference",
        ),
        (
            "no_narrow_weak_local",
            "class A { public int x = 1; }\nint main() { A a = A(); weak A? w = a; if (w != null) { int v = w.x; return v; } return 0; }\n",
            "Non-optional access",
        ),
        (
            "no_narrow_weak_ternary",
            "class A { public int x = 1; }\nint main() { A a = A(); A b = A(); weak A? w = a; A chosen = w != null ? w : b; return chosen.x; }\n",
            "Possibly-null value",
        ),
        (
            "capture_weak_local",
            "class A {}\nint main() { A a = A(); weak A? w = a; var f = () => { return w != null ? 1 : 0; }; return f(); }\n",
            "weak",
        ),
        (
            "generic_weak_primitive",
            "class WeakBox<T> { public weak T? item = null; }\nint main() { WeakBox<int> b = new WeakBox<int>(); return 0; }\n",
            "weak reference requires a nullable class or interface type",
        ),
    ),
)
def test_weak_reference_diagnostics_match_both_compilers(
    semantic_btrcc: Path,
    tmp_path: Path,
    case_id: str,
    source_text: str,
    expected_diagnostic: str,
) -> None:
    source = tmp_path / f"{case_id}.btrc"
    source.write_text(source_text, encoding="utf-8")
    ref = _reference(source, tmp_path / f"{case_id}.ref.c", tmp_path / f"{case_id}_cache")
    sh = _selfhost(semantic_btrcc, source, tmp_path / f"{case_id}.self.c")
    assert ref.returncode != 0, f"{case_id}: expected btrcpy failure"
    assert sh.returncode != 0, f"{case_id}: expected btrcc failure"
    ref_out = ref.stderr + ref.stdout
    sh_out = sh.stderr + sh.stdout
    assert expected_diagnostic in ref_out, f"{case_id}: btrcpy missing {expected_diagnostic!r}:\n{ref_out}"
    assert expected_diagnostic in sh_out, f"{case_id}: btrcc missing {expected_diagnostic!r}:\n{sh_out}"


def test_formatter_round_trip_weak_references_and_ui_classes() -> None:
    formatter = BtrcFormatter()
    for sample in (WEAK_PARITY_PROGRAM, UI_AFFINITY_PROGRAM, WEAK_STRESS_PROGRAM):
        first = formatter.format(sample)
        second = formatter.format(first)
        assert first == second
        assert "weak " in first
