"""Module-unit reuse stays exact when a dependency's body or a non-interface fact changes.

Each case builds a small program as module units, edits it once, and builds it
again with the same cache and output directory. The incremental build must
equal a clean build of the edited program in a fresh cache, unit for unit and
diagnostic for diagnostic (docs/design/stage-b-reuse-keys.md, defects SB-D1
to SB-D8). The output directory is the same in every build, because debug
builds name it in their `#line` directives and their keys.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests.harness import runner
from tests.harness.toolchains import TOOL_TIMEOUT, host_c_compiler

ROOT = Path(__file__).resolve().parents[3]
# A module-unit build of a small program, through either compiler's CLI.
_BUILD_TIMEOUT = max(TOOL_TIMEOUT, 300.0)


@dataclass(frozen=True)
class _Build:
    """One build's emitted C files, its diagnostics and how many groups it lowered."""

    units: dict[str, str]
    diagnostics: list[str]
    lowered: int


def _command(compiler: str, request) -> list[str]:
    if compiler == "python":
        return [sys.executable, "-m", "src.compiler.python.main"]
    return [str(request.getfixturevalue("immutable_btrcc"))]


def _records(cache: Path) -> dict[Path, tuple[int, int]]:
    """The reference compiler's stored unit records, each by the file it was
    last written as: every store replaces the record with a new file."""
    records = {}
    for path in cache.glob("modules-v1/*/record.txt") if cache.exists() else ():
        if not path.read_text().split("\n", 3)[3].startswith("btrc-module-unit-record\t"):
            continue
        written = path.stat()
        records[path] = (written.st_ino, written.st_mtime_ns)
    return records


def _build(
    command: list[str],
    source: Path,
    output: Path,
    cache: Path,
    *extra: str,
    environment: dict[str, str] | None = None,
    succeeds: bool = True,
) -> _Build:
    output.mkdir(parents=True, exist_ok=True)
    for stale in output.glob("p*.c"):
        stale.unlink()
    before = _records(cache)
    completed = subprocess.run(
        [
            *command,
            "Main.btrc",
            "-o",
            str(output / "p.c"),
            "--emit-units",
            str(output / "p"),
            "--module-units",
            "--jobs",
            "1",
            *extra,
        ],
        cwd=source,
        env={
            **os.environ,
            "BTRC_HOME": str(ROOT / "src"),
            "PYTHONPATH": str(ROOT),
            "BTRC_CACHE_DIR": str(cache),
            # btrcc reports its module-unit counters in its timing lines.
            **({} if command[0] == sys.executable else {"BTRC_TIMING": "1"}),
            **(environment or {}),
        },
        capture_output=True,
        text=True,
        timeout=_BUILD_TIMEOUT,
    )
    assert (completed.returncode == 0) == succeeds, completed.stderr
    diagnostics = [line for line in completed.stderr.splitlines() if not line.startswith("btrcc ")]
    if "module-units=lowered:" in completed.stderr:
        lowered = int(completed.stderr.split("module-units=lowered:", 1)[1].split(",", 1)[0])
    else:
        # btrcpy stores a record for each group it lowers.
        lowered = sum(1 for path, written in _records(cache).items() if before.get(path) != written)
    units = {path.name: path.read_text() for path in sorted(output.glob("p*.c"))}
    return _Build(units, diagnostics, lowered)


def _incremental_matches_clean(
    compiler: str,
    request,
    tmp_path: Path,
    files: dict[str, str],
    edits: dict[str, tuple[str, str] | None],
    *extra: str,
    environment: dict[str, str] | None = None,
) -> tuple[_Build, _Build, _Build]:
    """Cold build, edit, incremental build; then a clean build of the edited
    program in a fresh cache, into the same output directory. Returns the
    cold, incremental and clean builds after asserting the last two equal.
    An edit replaces the first `old` with `new`; None deletes the file."""
    root = tmp_path.resolve()
    source = root / "program"
    source.mkdir()
    for name, text in files.items():
        (source / name).write_text(text)
    command = _command(compiler, request)
    output = root / "out"
    cold = _build(command, source, output, root / "cache", *extra)
    _edit(source, edits)
    incremental = _build(command, source, output, root / "cache", *extra, environment=environment)
    clean = _build(command, source, output, root / "fresh-cache", *extra)
    assert incremental.diagnostics == clean.diagnostics
    assert incremental.units.keys() == clean.units.keys()
    for name in clean.units:
        assert incremental.units[name] == clean.units[name], name
    return cold, incremental, clean


def _edit(source: Path, edits: dict[str, tuple[str, str] | None]) -> None:
    for name, change in edits.items():
        path = source / name
        if change is None:
            path.unlink()
            continue
        old, new = change
        text = path.read_text()
        assert old in text, (name, old)
        path.write_text(text.replace(old, new, 1))


def _lowered(build: _Build, groups: int) -> None:
    """The edit relowers exactly `groups` groups: the stale ones, and no more."""
    assert build.lowered == groups, build.lowered


_GPU_PROGRAM = {
    "Kernel.btrc": """@gpu(compute) void twice(ElementIndex element, ReadBuffer<float> a, ReadWriteBuffer<float> out) {
	int i = element.index;
	out[i] = a[i] * 2.0f;
}
""",
    "Use.btrc": """import ./Kernel.btrc;

class GPUBuffer<T> {
	public GPUBuffer() {}
	public BtrcGpuBuffer* driverBuffer() { return null; }
}

class GPUCommandBatch {
	public GPUCommandBatch() {}
	public void dispatch(GPUComputeShader kernel, int count, GPUArguments arguments) {}
}

void runTwice() {
	GPUBuffer<float> input = new GPUBuffer<float>();
	GPUBuffer<float> output = new GPUBuffer<float>();
	GPUCommandBatch batch = new GPUCommandBatch();
	batch.dispatch(twice, 2, input, output);
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() {
	runTwice();
	return 0;
}
""",
}


def test_gpu_kernel_body_edit_relowers_its_dispatcher(compiler: str, tmp_path, request):
    """SB-D1: editing a GPU kernel's body relowers its unit and stays byte-identical to a clean build."""
    _, incremental, _ = _incremental_matches_clean(
        compiler, request, tmp_path, _GPU_PROGRAM, {"Kernel.btrc": ("a[i] * 2.0f", "a[i] * 3.0f")}
    )
    _lowered(incremental, 2)


_DESTRUCTOR_PROGRAM = {
    "Base.btrc": """int freed = 0;

class Base {
	public int value = 1;

	public Base() {}

	public void __del__() {
		freed = freed + 1;
	}
}
""",
    "Derived.btrc": """import ./Base.btrc;

class Derived extends Base {
	public int extra = 2;

	public Derived() {}
}

int churn() {
	Derived item = Derived();
	return item.extra;
}
""",
    "Main.btrc": """import ./Base.btrc;
import ./Derived.btrc;

int main() {
	print(f"{churn()} {freed}");
	return 0;
}
""",
}


def test_inherited_destructor_body_edit_relowers_the_child(compiler: str, tmp_path, request):
    """SB-D2: `Derived_destroy` carries `Base.__del__`'s body, lowered in Derived's unit."""
    _, incremental, _ = _incremental_matches_clean(
        compiler, request, tmp_path, _DESTRUCTOR_PROGRAM, {"Base.btrc": ("freed + 1", "freed + 2")}
    )
    _lowered(incremental, 2)


def test_debug_lines_above_an_inherited_destructor_relower_the_child(compiler: str, tmp_path, request):
    """SB-D4: in a debug build, the inherited body carries Base's positions."""
    _, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _DESTRUCTOR_PROGRAM,
        {"Base.btrc": ("int freed = 0;\n", "int freed = 0;\n\n\n// moved\n")},
        "--debug",
    )
    _lowered(incremental, 2)


_DEFAULTS_PROGRAM = {
    "Lib.btrc": """int scale(int x, int factor = 3 + 4) {
	return x * factor;
}

class Meter {
	public int base = 1;

	public Meter() {}

	public int read(int offset = 2 * 5) {
		return self.base + offset;
	}
}
""",
    "Use.btrc": """import ./Lib.btrc;

int measure() {
	Meter meter = Meter();
	return scale(2) + meter.read();
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() {
	print(f"{measure()}");
	return 0;
}
""",
}


def test_debug_lines_above_a_default_argument_relower_its_callers(compiler: str, tmp_path, request):
    """Default evaluators retain the callee's locations, including after cache reuse."""
    cold, incremental, clean = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _DEFAULTS_PROGRAM,
        {"Lib.btrc": ("int scale(", "// one\n// two\nint scale(")},
        "--debug",
    )
    _lowered(incremental, 2)
    source = str(tmp_path.resolve() / "program/Lib.btrc")
    for build, offset in ((cold, 0), (incremental, 2), (clean, 2)):
        locations = {}
        for text in build.units.values():
            file, line, helper = "", 1, ""
            for value in text.splitlines():
                if value.startswith("#line "):
                    number, _, name = value[6:].partition(" ")
                    line = int(number)
                    if name:
                        file = name[1:-1]
                    continue
                if value.startswith("static int __btrc_default_") and value.endswith(" {"):
                    helper = value.split("(", 1)[0].split()[-1]
                elif value == "}":
                    helper = ""
                elif helper and value.strip().startswith("return "):
                    locations[helper] = (file, line)
                line += 1
        assert locations["__btrc_default_scale_2"] == (source, 1 + offset)
        assert locations["__btrc_default_Meter_read_1"] == (source, 10 + offset)


_PREDEFINED_DEFAULT_PROGRAM = {
    "Lib.btrc": """int where(int line = __LINE__) {
	return line;
}
""",
    "Use.btrc": """import ./Lib.btrc;

int at() {
	return where();
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() {
	print(f"{at()}");
	return 0;
}
""",
}


def test_lines_above_a_line_default_relower_its_callers(compiler: str, tmp_path, request):
    """A `__LINE__` default is frozen at the callee's position, even in a release build."""
    cold, incremental, clean = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _PREDEFINED_DEFAULT_PROGRAM,
        {"Lib.btrc": ("int where(", "// one\n// two\nint where(")},
    )
    assert cold.units != clean.units
    _lowered(incremental, 2)


_LOOKUP = """string? lookup(int key) {
	if (key > 0) { return "found"; }
	return null;
}
"""

_MAIN_USES = """import ./Use.btrc;

int main() {
	print(f"{use(1)}");
	return 0;
}
"""

# Each way a call can never return: a top-level function, a static method, and
# a method `self` dispatches to, each defined in `Lib` and called from `Use`.
_DIVERGENCE_PROGRAMS = {
    "function": {
        "Lib.btrc": """void fail() {
	exit(1);
}
""",
        "Use.btrc": f"""import ./Lib.btrc;

{_LOOKUP}
int use(int key) {{
	string? found = lookup(key);
	if (found == null) {{
		fail();
	}}
	string value = found;
	return value.length();
}}
""",
        "Main.btrc": _MAIN_USES,
    },
    "static": {
        "Lib.btrc": """class Fail {
	class void now() {
		exit(1);
	}
}
""",
        "Use.btrc": f"""import ./Lib.btrc;

{_LOOKUP}
int use(int key) {{
	string? found = lookup(key);
	if (found == null) {{
		Fail.now();
	}}
	string value = found;
	return value.length();
}}
""",
        "Main.btrc": _MAIN_USES,
    },
    "dispatch": {
        "Lib.btrc": """class Guard {
	public Guard() {}

	public void stop() {
		exit(1);
	}
}
""",
        "Use.btrc": f"""import ./Lib.btrc;

{_LOOKUP}
class Checker extends Guard {{
	public Checker() {{}}

	public int check(int key) {{
		string? found = lookup(key);
		if (found == null) {{
			self.stop();
		}}
		string value = found;
		return value.length();
	}}
}}

int use(int key) {{
	Checker checker = Checker();
	return checker.check(key);
}}
""",
        "Main.btrc": _MAIN_USES,
    },
}


@pytest.mark.parametrize("form", sorted(_DIVERGENCE_PROGRAMS))
def test_a_callee_that_starts_returning_replays_no_stale_warning(compiler: str, form: str, tmp_path, request):
    """SB-D5: "never returns" is a body fact; the caller's warnings depend on it."""
    cold, _, clean = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _DIVERGENCE_PROGRAMS[form],
        {"Lib.btrc": ("exit(1);", "return;")},
        "--warn-nullable",
    )
    assert not cold.diagnostics
    assert any("Possibly-null value stored" in line for line in clean.diagnostics), clean.diagnostics


_DISPATCH_PROGRAM = {
    "Base.btrc": """string? lookup(int key) {
	if (key > 0) { return "found"; }
	return null;
}

class Base {
	public Base() {}

	public void stop() {
		exit(1);
	}

	public int run(int key) {
		string? found = lookup(key);
		if (found == null) {
			self.stop();
		}
		string value = found;
		return value.length();
	}
}
""",
    "Sub.btrc": """import ./Base.btrc;

class Sub extends Base {
	public Sub() {}

	public void stop() {
		exit(2);
	}
}
""",
    "Main.btrc": """import ./Base.btrc;
import ./Sub.btrc;

int main() {
	Sub sub = Sub();
	print(f"{sub.run(1)}");
	return 0;
}
""",
}


def test_verify_mode_accepts_a_record_whose_answers_moved(compiler: str, tmp_path, request):
    """A record a replay would reject, because a "never returns" answer moved,
    is not a disagreement for BTRC_VERIFY_VALIDATION_RECORDS (btrcc; btrcpy
    keeps no analysis records)."""
    _, _, clean = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _DISPATCH_PROGRAM,
        {"Sub.btrc": ("exit(2);", "return;")},
        "--warn-nullable",
        environment={"BTRC_VERIFY_VALIDATION_RECORDS": "1"},
    )
    assert any("Possibly-null value stored" in line for line in clean.diagnostics), clean.diagnostics


_IMPORT_ORDER_PROGRAM = {
    "First.btrc": """#define FIRST_LIMIT 4

int first() { return FIRST_LIMIT; }
""",
    "Second.btrc": """#define SECOND_LIMIT 5

int second() { return SECOND_LIMIT; }
""",
    "Main.btrc": """import ./First.btrc;
import ./Second.btrc;

int main() {
	print(f"{first() + second()}");
	return 0;
}
""",
}


def test_swapping_two_imports_matches_a_clean_build(compiler: str, tmp_path, request):
    """SB-D6: the import order decides every unit's directive and prototype order."""
    cold, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _IMPORT_ORDER_PROGRAM,
        {"Main.btrc": ("import ./First.btrc;\nimport ./Second.btrc;", "import ./Second.btrc;\nimport ./First.btrc;")},
    )
    assert cold.lowered >= 3
    _lowered(incremental, cold.lowered)


_TUPLE_PROGRAM = {
    "Lib.btrc": """int pick(int value) {
	(int, string) pair = (value, "lib");
	return pair._0;
}
""",
    "Use.btrc": """import ./Lib.btrc;

int combine(int value) {
	(double, int) left = (1.5, value);
	(int, string) right = (value, "use");
	return left._1 + right._0 + pick(value);
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() {
	print(f"PASS {combine(2)}");
	return 0;
}
""",
}


def _run_tuple_units(build: _Build, tmp_path: Path, monkeypatch, expected: int) -> None:
    """Use the corpus's multi-unit native runner on the retained build bytes."""
    source = tmp_path / "program" / "Main.btrc"
    golden = source.parent / "expected" / "Main.stdout"
    golden.parent.mkdir(exist_ok=True)
    golden.write_text(f"PASS {expected}\n")
    with monkeypatch.context() as native:
        native.setattr(
            runner, "BTRC_CFLAGS", [*runner.BTRC_CFLAGS, "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror"]
        )
        runner._compile_run_check(tuple(build.units.values()), str(source), source.name)


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
def test_a_new_tuple_shape_in_one_body_keeps_other_units_exact(compiler: str, debug, tmp_path, request, monkeypatch):
    """SB-D7: moving discovery of an existing shape changes only Lib's unit."""
    # Use already owns (double, int). Add its earlier discovery without moving
    # source lines, so debug positions in other units remain unchanged too.
    # Reuse Use's mentioned local name too: a new referenced identifier would
    # exercise the separate whole-program mentioned-name invalidation guard.
    cold, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _TUPLE_PROGRAM,
        {
            "Lib.btrc": (
                '(int, string) pair = (value, "lib");',
                '(double, int) left = (0.5, value); (int, string) pair = (left._1, "lib");',
            )
        },
        *(["--debug"] if debug else []),
    )
    changed = {name for name, text in incremental.units.items() if text != cold.units[name]}
    assert len(changed) == 1 and next(iter(changed)).startswith("p.unit-Lib-"), changed
    _lowered(incremental, 1)
    _run_tuple_units(cold, tmp_path, monkeypatch, 6)
    _run_tuple_units(incremental, tmp_path, monkeypatch, 6)


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
def test_a_new_tuple_shape_reuses_units_with_unchanged_declarations(
    compiler: str, debug, tmp_path, request, monkeypatch
):
    """A new shared shape invalidates only units whose declaration closure changes."""
    cold, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _TUPLE_PROGRAM,
        {"Lib.btrc": ("return pair._0;", "(int, int) left = (value, 7); return pair._0 + left._1;")},
        *(["--debug"] if debug else []),
    )
    shape = "struct btrc_Tuple_int_int {"
    assert not any(shape in text for text in cold.units.values())
    assert any(shape in text for text in incremental.units.values())
    changed = {name for name, text in incremental.units.items() if text != cold.units[name]}
    assert len(changed) == 1 and next(iter(changed)).startswith("p.unit-Lib-"), changed
    _lowered(incremental, 1)
    _run_tuple_units(cold, tmp_path, monkeypatch, 6)
    _run_tuple_units(incremental, tmp_path, monkeypatch, 13)


_SPAN_PROGRAM = {
    "Lib.btrc": """int pick(int value) {
	int storage[2] = {value, value};
	Span<int> view = Span(storage);
	double other[1] = {0.5};
	Span<double> flag = Span(other);
	return view.isEmpty() || flag.isEmpty() ? 0 : value;
}
""",
    "Use.btrc": """import ./Lib.btrc;

int combine(int value) {
	double left[2] = {1.5, 2.5};
	Span<double> dv = Span(left);
	int right[2] = {value, value};
	Span<int> iv = Span(right);
	return (dv.isEmpty() ? 0 : 1) + (iv.isEmpty() ? 0 : 1) + pick(value);
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() {
	print(f"{combine(2)}");
	return 0;
}
""",
}


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
def test_reordered_span_shapes_keep_other_units_exact(compiler: str, debug, tmp_path, request):
    """Reordering existing Span shapes changes only the edited module."""
    cold, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _SPAN_PROGRAM,
        {
            "Lib.btrc": (
                "\tint storage[2] = {value, value};\n\tSpan<int> view = Span(storage);\n"
                "\tdouble other[1] = {0.5};\n\tSpan<double> flag = Span(other);\n",
                "\tdouble other[1] = {0.5};\n\tSpan<double> flag = Span(other);\n"
                "\tint storage[2] = {value, value};\n\tSpan<int> view = Span(storage);\n",
            )
        },
        *(["--debug"] if debug else []),
    )
    changed = {name for name, text in incremental.units.items() if text != cold.units[name]}
    assert len(changed) == 1 and next(iter(changed)).startswith("p.unit-Lib-"), changed
    _lowered(incremental, 1)
    root = tmp_path.resolve()
    warm = _build(
        _command(compiler, request), root / "program", root / "out", root / "cache", *(["--debug"] if debug else [])
    )
    assert warm.units == incremental.units and warm.diagnostics == incremental.diagnostics
    _lowered(warm, 0)


_INSTANCE_ORDER_PROGRAM = {
    "Lib.btrc": """class Box<T> {
	public T value;

	public Box(T value) { self.value = value; }

	public T get() { return self.value; }
}
""",
    "Use.btrc": """import ./Lib.btrc;

float total() {
	Box<int> whole = new Box<int>(2);
	Box<float> part = new Box<float>(0.5);
	return whole.get() + part.get();
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() {
	print(f"{total()}");
	return 0;
}
""",
}


_METHOD_INSTANCE_ORDER_PROGRAM = {
    "Lib.btrc": """class Converter {
    public Converter() {}
    public T identity<T>(T value) { return value; }
}
""",
    "Use.btrc": """import ./Lib.btrc;

float total() {
    Converter converter = new Converter();
    int whole = converter.identity(2);
    float part = converter.identity(0.5);
    return whole + part;
}
""",
    "Main.btrc": _INSTANCE_ORDER_PROGRAM["Main.btrc"],
}


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
@pytest.mark.parametrize(
    "files,first,second",
    [
        pytest.param(
            _INSTANCE_ORDER_PROGRAM,
            "Box<int> whole = new Box<int>(2);",
            "Box<float> part = new Box<float>(0.5);",
            id="class",
        ),
        pytest.param(
            _METHOD_INSTANCE_ORDER_PROGRAM,
            "int whole = converter.identity(2);",
            "float part = converter.identity(0.5);",
            id="method",
        ),
    ],
)
def test_swapping_instance_uses_keeps_the_template_unit_exact(
    compiler: str, debug, files, first, second, tmp_path, request
):
    """G12/SB-29: discovery order changes only Use, never the template unit."""
    # Preserve line count and indentation so debug output in Lib cannot move.
    original = files["Use.btrc"]
    between = original[original.index(first) + len(first) : original.index(second)]
    cold, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        files,
        {"Use.btrc": (first + between + second, second + between + first)},
        *(["--debug"] if debug else []),
    )
    changed = {name for name, text in incremental.units.items() if text != cold.units[name]}
    assert len(changed) == 1 and next(iter(changed)).startswith("p.unit-Use-"), changed
    _lowered(incremental, 1)


@pytest.mark.parametrize(
    "files,old,new",
    [
        pytest.param(
            _INSTANCE_ORDER_PROGRAM,
            "Box<float> part = new Box<float>(0.5);",
            "Box<double> part = new Box<double>(0.5);",
            id="class",
        ),
        pytest.param(
            _METHOD_INSTANCE_ORDER_PROGRAM,
            "float part = converter.identity(0.5);",
            "int part = converter.identity(3);",
            id="method",
        ),
    ],
)
def test_changed_instance_set_invalidates_template_units(compiler: str, files, old, new, tmp_path, request):
    """Canonical order must still key every actually demanded specialization."""
    cold, incremental, _ = _incremental_matches_clean(compiler, request, tmp_path, files, {"Use.btrc": (old, new)})
    templates = [name for name in cold.units if name.startswith("p.unit-Lib-")]
    assert len(templates) == 1
    assert incremental.units[templates[0]] != cold.units[templates[0]]
    assert cold.lowered >= 3
    # The reference's whole-program facts key conservatively invalidates every
    # group. btrcc keys each group by the program facts it reads, so only the
    # edited group and the template group whose instance set moved relower.
    _lowered(incremental, 2 if compiler == "btrc" else cold.lowered)


_DEPENDENT_INSTANCE_PROGRAM = {
    "Lib.btrc": """struct ZRecord { int value; };

class ABox<T> {
    public T value;
    public ABox(T value) { self.value = value; }
    public T get() { return self.value; }
}
""",
    "Use.btrc": """import ./Lib.btrc;

int total() {
    ZRecord record = {7};
    ABox<int> number = new ABox<int>(2);
    ABox<ZRecord> wrapped = new ABox<ZRecord>(record);
    ZRecord result = wrapped.get();
    return number.get() + result.value;
}
""",
    "Main.btrc": """import ./Use.btrc;

int main() { return total() == 9 ? 0 : 1; }
""",
}


def test_canonical_instance_order_preserves_by_value_dependencies(compiler: str, tmp_path, request):
    """ABox sorts before ZRecord, but its by-value field needs ZRecord first."""
    first = "ABox<int> number = new ABox<int>(2);"
    second = "ABox<ZRecord> wrapped = new ABox<ZRecord>(record);"
    cold, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        _DEPENDENT_INSTANCE_PROGRAM,
        {"Use.btrc": (first + "\n    " + second, second + "\n    " + first)},
    )
    _lowered(incremental, 1)
    templates = [name for name in cold.units if name.startswith("p.unit-Lib-")]
    assert len(templates) == 1
    assert incremental.units[templates[0]] == cold.units[templates[0]]
    definitions = [text for text in incremental.units.values() if "struct btrc_ABox_ZRecord {" in text]
    assert definitions
    for text in definitions:
        assert text.index("struct ZRecord {") < text.index("struct btrc_ABox_ZRecord {")


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
def test_an_unrelated_line_shift_reuses_every_other_unit(compiler: str, debug: bool, tmp_path, request):
    """The fixes stay narrow: lines added above a plain function relower only its group."""
    files = dict(_DEFAULTS_PROGRAM)
    files["Other.btrc"] = "int other() { return 3; }\n"
    files["Main.btrc"] = files["Main.btrc"].replace("import ./Use.btrc;", "import ./Use.btrc;\nimport ./Other.btrc;")
    _, incremental, _ = _incremental_matches_clean(
        compiler,
        request,
        tmp_path,
        files,
        {"Other.btrc": ("int other()", "// moved\nint other()")},
        *(["--debug"] if debug else []),
    )
    _lowered(incremental, 1)


# r13: a generic's type parameter may not hide a struct with a flexible array
# member that its file can see. `Lib` is unchanged when `Mid` starts importing
# that struct, so its class validation may replay from its record; the refusal
# must not replay away with it.
_SHADOW_FORMS = {
    "class": (
        "class Holder<Packet> {\n\tpublic Holder() {}\n\n\tpublic int size() { return 1; }\n}\n",
        "\tHolder<int> holder = new Holder<int>();\n\treturn holder.size() - 1;\n",
        "Type parameter 'Packet' of 'Holder' is named like struct 'Packet'",
    ),
    "method": (
        "class Holder {\n\tpublic Holder() {}\n\n\tpublic int pick<Packet>(Packet* value) { return 0; }\n}\n",
        "\tHolder holder = new Holder();\n\tint value = 0;\n\treturn holder.pick(&value);\n",
        "Type parameter 'Packet' of 'Holder.pick' is named like struct 'Packet'",
    ),
}


@pytest.mark.parametrize("form", sorted(_SHADOW_FORMS))
def test_a_newly_visible_flexible_struct_refuses_an_unchanged_generic(compiler: str, form: str, tmp_path, request):
    declaration, body, refusal = _SHADOW_FORMS[form]
    root = tmp_path.resolve()
    source = root / "program"
    source.mkdir()
    (source / "Packet.btrc").write_text("struct Packet { int length; int items[]; };\n")
    (source / "Mid.btrc").write_text("int midValue() { return 0; }\n")
    (source / "Lib.btrc").write_text("import ./Mid.btrc;\n\n" + declaration)
    (source / "Main.btrc").write_text("import ./Lib.btrc;\n\nint main() {\n" + body + "}\n")
    command = _command(compiler, request)
    output = root / "out"
    cold = _build(command, source, output, root / "cache")
    assert not cold.diagnostics
    (source / "Mid.btrc").write_text("import ./Packet.btrc;\n\nint midValue() { return 0; }\n")
    incremental = _build(command, source, output, root / "cache", succeeds=False)
    clean = _build(command, source, output, root / "fresh-cache", succeeds=False)
    assert incremental.diagnostics == clean.diagnostics
    assert any(refusal in line for line in clean.diagnostics), clean.diagnostics


@pytest.mark.parametrize("starts_throwing", [False, True])
def test_module_error_effect_edits_rebuild_only_their_readers(
    compiler, request, tmp_path, monkeypatch, starts_throwing
):
    throwing = 'if (x > 0) { throw "leaf"; } '
    before, after = (throwing, "") if starts_throwing else ("return x;", throwing + "return x;")
    files = {
        "Leaf.btrc": "int leaf(int x) { " + (throwing if starts_throwing else "") + "return x; }",
        "Middle.btrc": "import ./Leaf.btrc;\nint middle(int x) { return leaf(x); }",
        "Independent.btrc": "int independent() { return 7; }",
        "Main.btrc": """import ./Middle.btrc;
import ./Independent.btrc;
int main() { try { middle(1); } catch (string e) { print(e); } return independent(); }""",
    }
    _, incremental, _ = _incremental_matches_clean(
        compiler, request, tmp_path, files, {"Leaf.btrc": (before, after)}, "--no-stdlib"
    )
    _lowered(incremental, 3)


def test_external_function_values_share_a_thunk_after_its_first_owner_changes(compiler, request, tmp_path, monkeypatch):
    files = {
        "Target.btrc": 'int target(int x) { if (x > 0) { throw "target"; } return x; }',
        "A.btrc": "import ./Target.btrc;\nCFunction<int, int>? pickA() { return target; }",
        "B.btrc": "import ./Target.btrc;\nCFunction<int, int>? pickB() { return target; }",
        "Main.btrc": """import ./A.btrc;
import ./B.btrc;
int main() { CFunction<int, int>? a = pickA(); CFunction<int, int>? b = pickB(); return a != b ? 1 : 0; }""",
    }
    cold, edited, _ = _incremental_matches_clean(
        compiler, request, tmp_path, files, {"A.btrc": ("return target;", "return null;")}, "--no-stdlib"
    )
    for build in (cold, edited):
        definitions = [
            name
            for name, text in build.units.items()
            if any("__btrc_entry_target(" in line and line.rstrip().endswith("{") for line in text.splitlines())
        ]
        assert len(definitions) == 1, definitions
    assert any("__btrc_entry_target(" in text for name, text in edited.units.items() if ".unit-B-" in name)


# One program for the edit kinds an incremental build must get exactly right.
# `Report` is a leaf: nothing imports it but `Main`.
_EDITS_PROGRAM = {
    "Geometry.btrc": """// Geometry: points and the arithmetic on them.
class Point {
\tpublic int x;
\tpublic int y;

\tpublic Point(int x, int y) {
\t\tself.x = x;
\t\tself.y = y;
\t}

\tpublic int sum() { return self.x + self.y; }
}

int scale(int value) { return value * 2; }
""",
    "Shapes.btrc": """import ./Geometry.btrc;

int area(int width, int height) {
\tPoint corner = new Point(width, height);
\treturn corner.x * corner.y + scale(1) + corner.sum();
}
""",
    "Report.btrc": """import ./Geometry.btrc;

class Entry {
\tpublic int weight;

\tpublic Entry(int weight) { self.weight = weight; }
}

int report() {
\tVector<int> values = [1, 2, 3];
\tint total = 0;
\tfor value in values { total += value; }
\treturn total;
}
""",
    "Extra.btrc": """int extra() { return 7; }
""",
    "Main.btrc": """import ./Shapes.btrc;
import ./Report.btrc;
import ./Extra.btrc;

int main() {
\tprint(f"{area(3, 4)} {report()} {extra()}");
\treturn 0;
}
""",
}

_EDITS: dict[str, dict[str, tuple[str, str] | None]] = {
    "leaf-body": {"Report.btrc": ("\treturn total;", "\treturn total + 1;")},
    # Shapes does not change, but the default it now omits is lowered into it.
    "interface": {
        "Geometry.btrc": (
            "int scale(int value) { return value * 2; }",
            "int scale(int value, int by = 3) { return value * by; }",
        )
    },
    "instance-set": {
        "Report.btrc": (
            "\treturn total;",
            "\tVector<Entry> entries = [new Entry(5)];\n\ttotal += entries.get(0).weight;\n\treturn total;",
        )
    },
    # The deleted module's import and call go with it.
    "deleted-module": {
        "Extra.btrc": None,
        "Main.btrc": (
            'import ./Extra.btrc;\n\nint main() {\n\tprint(f"{area(3, 4)} {report()} {extra()}");',
            'int main() {\n\tprint(f"{area(3, 4)} {report()}");',
        ),
    },
    "renamed-type": {
        "Geometry.btrc": (
            "class Point {\n\tpublic int x;\n\tpublic int y;\n\n\tpublic Point(",
            "class Spot {\n\tpublic int x;\n\tpublic int y;\n\n\tpublic Spot(",
        ),
        "Shapes.btrc": ("Point corner = new Point(", "Spot corner = new Spot("),
    },
    "comment-only": {
        "Geometry.btrc": ("// Geometry: points and the arithmetic on them.", "// Geometry: points, and arithmetic.")
    },
}
_EDIT_OUTPUTS = {
    "leaf-body": "21 7 7",
    "interface": "22 6 7",
    "instance-set": "21 11 7",
    "deleted-module": "21 6",
    "renamed-type": "21 6 7",
    "comment-only": "21 6 7",
}


@pytest.mark.parametrize("debug", [False, True], ids=["release", "debug"])
@pytest.mark.parametrize("edit", sorted(_EDITS))
def test_each_edit_kind_builds_the_clean_units(compiler: str, edit: str, debug: bool, tmp_path, request):
    """An incremental build after each kind of edit emits a clean build's C,
    byte for byte, and relowers the edited group alone where its interface
    and its instance demand are unchanged."""
    _, incremental, _ = _incremental_matches_clean(
        compiler, request, tmp_path, _EDITS_PROGRAM, _EDITS[edit], *(["--debug"] if debug else [])
    )
    if edit == "leaf-body":
        _lowered(incremental, 1)
    elif edit == "comment-only":
        assert incremental.lowered <= 1, incremental.lowered
    else:
        # How many more groups relower depends on each compiler's keys, which
        # cover more than the consulted facts (stage-b-reuse-keys.md); a
        # deleted module relowers only its importer in btrcc.
        assert incremental.lowered >= 1, incremental.lowered
    if edit == "deleted-module":
        assert not any(".unit-Extra-" in name for name in incremental.units)
    if edit == "renamed-type":
        assert not any("Point" in text for text in incremental.units.values())


@pytest.mark.parametrize("edit", sorted(_EDITS))
def test_both_compilers_emit_the_same_units_after_each_edit(edit: str, tmp_path, request):
    """Clean builds of each edited program, through each compiler, are equal
    unit for unit, and the program runs."""
    root = tmp_path.resolve()
    source = root / "program"
    source.mkdir()
    for name, text in _EDITS_PROGRAM.items():
        (source / name).write_text(text)
    _edit(source, _EDITS[edit])
    builds = {
        compiler: _build(_command(compiler, request), source, root / "out", root / f"cache-{compiler}")
        for compiler in ("python", "btrc")
    }
    assert builds["python"].diagnostics == builds["btrc"].diagnostics
    assert builds["python"].units.keys() == builds["btrc"].units.keys()
    for name, text in builds["btrc"].units.items():
        assert builds["python"].units[name] == text, name
    executable = root / "program.exe"
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("a native C compiler is unavailable")
    units = [str(path) for path in sorted((root / "out").glob("p*.c"))]
    subprocess.run(
        [*compiler, "-std=c11", "-w", *units, "-o", str(executable), "-lm", "-lpthread"],
        check=True,
        timeout=_BUILD_TIMEOUT,
    )
    completed = subprocess.run([str(executable)], capture_output=True, text=True, timeout=_BUILD_TIMEOUT)
    assert completed.stdout.strip() == _EDIT_OUTPUTS[edit]
