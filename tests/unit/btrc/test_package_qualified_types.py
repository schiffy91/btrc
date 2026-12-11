"""Same-named types from different packages compile into one program.

Both compilers rename a type that several files declare to
`<package>__<Name>` and rewrite each reference to the declaration its file
means. They must agree byte for byte on the C and on every diagnostic.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import configured_c_compiler, host_c_compiler

REPO = Path(__file__).resolve().parents[3]
CC = configured_c_compiler()

pytestmark = pytest.mark.skipif(host_c_compiler() is None, reason="needs a C compiler")

AUDIO_SCHEDULER = """\
interface IClock { int now(); }
enum class Tick { Beat(int index), Rest }
class Scheduler<T> {
	public Vector<T> items;
	public Scheduler() { self.items = []; }
	public void add(T item) { self.items.push(item); }
	public int count() { return self.items.length; }
}
class Clock implements IClock {
	public int base;
	public Clock(int base) { self.base = base; }
	public int now() { return self.base + 1; }
	class Clock standard() { return Clock(100); }
}
"""

AUDIO_MIXER = """\
import ./Scheduler.btrc;
class Mixer {
	public Scheduler<int> queue;
	public Clock clock;
	public Mixer() { self.queue = new Scheduler<int>(); self.clock = Clock.standard(); }
	public int run() {
		self.queue.add(1); self.queue.add(2);
		IClock source = self.clock;
		Tick tick = Tick.Beat(3);
		int beat = tick.tag == Tick.Beat ? tick.data.Beat.index : -1;
		return self.queue.count() * 1000 + source.now() + beat;
	}
}
"""

VIDEO_SCHEDULER = """\
interface IClock { string label(); }
enum class Tick { Frame(string name), Drop }
class Scheduler {
	public string name;
	public Scheduler(string name) { self.name = name; }
	public string describe() { return f"sched:{self.name}"; }
}
class Clock implements IClock {
	public Clock() {}
	public string label() { return "vclock"; }
}
class FastClock extends Clock {
	public FastClock() {}
	public string label() { return "fast"; }
}
"""

VIDEO_COMPOSITOR = """\
import ./Scheduler.btrc;
class Compositor {
	public string run() {
		var scheduler = Scheduler("v");
		IClock clock = FastClock();
		Clock? maybe = null;
		Vector<Scheduler> all = [scheduler];
		Tick tick = Tick.Frame("f1");
		string frame = tick.tag == Tick.Frame ? tick.data.Frame.name : "drop";
		int Scheduler = all.length;
		return f"{scheduler.describe()} {clock.label()} {maybe == null} {frame} {Scheduler}";
	}
}
"""


def _run(command: list[str], *, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=REPO, capture_output=True, text=True, timeout=timeout)


def _packages(root: Path) -> Path:
    """Two packages that declare the same five type names, and an app that uses both."""

    for name, exports, modules in (
        (
            "audio",
            '["Mixer", "Scheduler"]',
            {"Scheduler": AUDIO_SCHEDULER, "Mixer": AUDIO_MIXER},
        ),
        (
            "video",
            '["Compositor", "Scheduler"]',
            {"Scheduler": VIDEO_SCHEDULER, "Compositor": VIDEO_COMPOSITOR},
        ),
    ):
        source = root / name / "src"
        source.mkdir(parents=True)
        (root / name / "btrc.toml").write_text(
            f'manifest-version = 1\n[package]\nname = "{name}"\nexports = {exports}\n'
        )
        for module, text in modules.items():
            (source / f"{module}.btrc").write_text(text)
    application = root / "app"
    (application / "src").mkdir(parents=True)
    (application / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "app"\n'
        '[dependencies]\naudio = { path = "../audio" }\nvideo = { path = "../video" }\n'
    )
    return application / "src"


def _compile_both(
    btrcc: Path, program: Path
) -> tuple[subprocess.CompletedProcess[str], str, subprocess.CompletedProcess[str]]:
    reference_c = program.with_suffix(".reference.c")
    reference = _run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--no-cache",
            str(program),
            "-o",
            str(reference_c),
        ]
    )
    selfhost = _run([str(btrcc), str(program)])
    return reference, reference_c.read_text() if reference_c.exists() else "", selfhost


def _output(generated: str, directory: Path) -> str:
    source = directory / "program.c"
    source.write_text(generated)
    built = _run([*CC, "-std=c11", "-w", str(source), "-lm", "-o", str(directory / "program")])
    assert built.returncode == 0, built.stderr
    ran = _run([str(directory / "program")])
    assert ran.returncode == 0, ran.stderr
    return ran.stdout.strip()


def test_two_packages_may_declare_the_same_type_names(semantic_btrcc: Path, tmp_path: Path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        "import audio.Mixer;\nimport video.Compositor;\n"
        'int main() { print(f"{Mixer().run()} | {Compositor().run()}"); return 0; }\n'
    )

    reference, reference_c, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost.stdout == reference_c
    for name in ("Clock", "IClock", "Tick"):
        assert f"audio__{name}" in reference_c
        assert f"video__{name}" in reference_c
    assert "video__Scheduler" in reference_c
    # A generic class appears only as its instances, whose C names carry the
    # class name in hexadecimal.
    assert b"audio__Scheduler".hex() in reference_c
    assert _output(reference_c, tmp_path) == "2104 | sched:v fast true f1 1"


def test_a_direct_import_decides_between_two_reachable_declarations(semantic_btrcc: Path, tmp_path: Path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        "import audio.Mixer;\nimport video.Scheduler;\n"
        'int main() { var scheduler = Scheduler("direct"); print(f"{Mixer().run()} {scheduler.describe()}"); return 0; }\n'
    )

    reference, reference_c, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost.stdout == reference_c
    assert _output(reference_c, tmp_path) == "2104 sched:direct"


def test_a_reference_that_fits_two_declarations_is_refused(semantic_btrcc: Path, tmp_path: Path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        "import audio.Scheduler;\nimport video.Scheduler;\nint main() { var clock = Clock(); return 0; }\n"
    )

    reference, _, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 1
    assert selfhost.returncode == 1
    assert (
        "'Clock' is ambiguous here: package 'audio' and package 'video' each declare it "
        "and this file can use both; write the qualified name, such as 'audio__Clock'"
    ) in reference.stderr
    assert selfhost.stderr == reference.stderr


def test_a_qualified_name_says_which_declaration_is_meant(semantic_btrcc: Path, tmp_path: Path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        "import audio.Scheduler;\nimport video.Scheduler;\nimport Library.Core.Text.Glob;\n"
        "int main() {\n"
        "\taudio__Clock first = audio__Clock(1);\n"
        "\tvideo__Clock second = video__Clock();\n"
        '\tVector<video__Scheduler> all = [video__Scheduler("x")];\n'
        '\tprint(f"{first.now()} {second.label()} {all.length} {Library__Glob.matches("*.c", "a.c")}");\n'
        "\treturn 0;\n}\n"
    )

    reference, reference_c, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost.stdout == reference_c
    assert _output(reference_c, tmp_path) == "2 vclock 1 true"


def test_a_qualified_name_is_valid_without_a_collision(semantic_btrcc: Path, tmp_path: Path) -> None:
    program = _packages(tmp_path) / "Main.btrc"
    program.write_text(
        'import audio.Mixer;\nint main() { audio__Mixer mixer = audio__Mixer(); print(f"{mixer.run()}"); return 0; }\n'
    )

    reference, reference_c, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost.stdout == reference_c
    # Nothing collides, so the class keeps its plain name in the C.
    assert "audio__Mixer" not in reference_c
    assert _output(reference_c, tmp_path) == "2104"


def test_a_qualified_name_still_needs_the_import(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = _packages(tmp_path)
    (source / "Helper.btrc").write_text(
        "class Helper { class int zero() { var clock = audio__Clock(1); return clock.now() * 0; } }\n"
    )
    program = source / "Main.btrc"
    program.write_text(
        "import audio.Mixer;\nimport ./Helper.btrc;\nint main() { return Helper.zero() + Mixer().run() * 0; }\n"
    )

    reference, _, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 1
    assert selfhost.returncode == 1
    assert "'Clock' is defined in Scheduler.btrc but Helper.btrc does not import it" in reference.stderr
    assert selfhost.stderr == reference.stderr


def test_modules_of_one_package_and_the_standard_library_keep_apart(semantic_btrcc: Path, tmp_path: Path) -> None:
    source = tmp_path / "app" / "src"
    source.mkdir(parents=True)
    (tmp_path / "app" / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "app"\n')
    for module, label in (("Fast", "fast"), ("Slow", "slow")):
        (source / f"{module}.btrc").write_text(
            f'class Clock {{ public Clock() {{}} public string label() {{ return "{label}"; }} }}\n'
            f"class {module}User {{ class string run() {{ Clock clock = Clock(); return clock.label(); }} }}\n"
        )
    (source / "Glob.btrc").write_text(
        'class Glob { public Glob() {} public string label() { return "own glob"; } }\n'
        "class OwnGlobUser { class string run() { return Glob().label(); } }\n"
    )
    (source / "StdGlob.btrc").write_text(
        "import Library.Core.Text.Glob;\n"
        'class StdGlobUser { class bool run() { return Glob.matches("*.btrc", "Main.btrc"); } }\n'
    )
    program = source / "Main.btrc"
    program.write_text(
        "import ./Fast.btrc;\nimport ./Slow.btrc;\nimport ./Glob.btrc;\nimport ./StdGlob.btrc;\n"
        'int main() { print(f"{FastUser.run()} {SlowUser.run()} {OwnGlobUser.run()} {StdGlobUser.run()}"); return 0; }\n'
    )

    reference, reference_c, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 0, reference.stderr
    assert selfhost.returncode == 0, selfhost.stderr
    assert selfhost.stdout == reference_c
    # Two modules of one package are told apart by module; the standard
    # library's Glob keeps its plain name and the program's own is qualified.
    for name in ("app_Fast__Clock", "app_Slow__Clock", "app__Glob"):
        assert name in reference_c
    assert _output(reference_c, tmp_path) == "fast slow own glob true"


def test_two_declarations_in_one_file_stay_a_duplicate(semantic_btrcc: Path, tmp_path: Path) -> None:
    program = tmp_path / "Main.btrc"
    program.write_text(
        "class Thing { public Thing() {} }\nclass Thing { public Thing() {} }\nint main() { return 0; }\n"
    )

    reference, _, selfhost = _compile_both(semantic_btrcc, program)

    assert reference.returncode == 1
    assert selfhost.returncode == 1
    assert "Duplicate class name 'Thing'" in reference.stderr
    assert "Duplicate class name 'Thing'" in selfhost.stderr


def _units(command: list[str], program: Path, output: Path, cache: Path) -> dict[str, str]:
    """Compile `program` into module units with the given cache; return every emitted C file."""

    output.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [
            *command,
            str(program),
            "-o",
            str(output / "program.c"),
            "--emit-units",
            str(output / "program"),
        ]
        + ["--module-units", "--jobs", "1"],
        cwd=REPO,
        env={
            **os.environ,
            "BTRC_HOME": str(REPO / "src"),
            "PYTHONPATH": str(REPO),
            "BTRC_CACHE_DIR": str(cache),
        },
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr
    return {path.name: path.read_text() for path in sorted(output.glob("program*.c"))}


@pytest.mark.parametrize("compiler", ["python", "selfhost"])
def test_a_collision_that_appears_later_recompiles_the_modules_it_renames(
    compiler: str, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    command = (
        [sys.executable, "-m", "src.compiler.python.main"]
        if compiler == "python"
        else [str(request.getfixturevalue("semantic_btrcc"))]
    )
    program = _packages(tmp_path) / "Main.btrc"
    alone = 'import audio.Mixer;\nint main() { print(f"{Mixer().run()}"); return 0; }\n'
    together = (
        "import audio.Mixer;\nimport video.Compositor;\n"
        'int main() { print(f"{Mixer().run()} | {Compositor().run()}"); return 0; }\n'
    )

    program.write_text(alone)
    before = _units(command, program, tmp_path / "warm", tmp_path / "warm-cache")
    program.write_text(together)
    warm = _units(command, program, tmp_path / "warm", tmp_path / "warm-cache")
    cold = _units(command, program, tmp_path / "cold", tmp_path / "cold-cache")

    assert not any("audio__Clock" in text for text in before.values())
    assert any("audio__Clock" in text for text in cold.values())
    # The cache filled by the build without a collision must not leak a unit
    # that still calls the class by its plain name.
    assert {name: text for name, text in warm.items() if name in cold} == cold
