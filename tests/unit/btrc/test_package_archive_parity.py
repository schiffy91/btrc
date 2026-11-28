"""btrcc and the reference compiler build and consume the same package archives.

`--build-package` writes four files: the header, the implementation, the link
plan and the manifest. The first three must be byte-identical between the two
compilers. The manifest differs in one value, the `toolchain` stamp, unless the
two compilers resolve the same build identity, so it is compared with that
value set aside and the stamp is checked on its own.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.pipeline import CompilationPipeline
from src.compiler.python.application.results import CompilerOptions
from src.compiler.python.artifacts.cache import ToolchainFingerprint
from src.compiler.python.artifacts.package_archive import PackageArchiveError, PackageArtifactRepository
from src.compiler.python.cli.compiler import CompilerCommand
from tests.harness.process_limits import TOOL_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.skipif(os.name == "nt", reason="package archive publication is POSIX-only in btrcc")

PLAIN_MODULES = {
    "Shapes": (
        "int g_shapeCount = 0;\n\n"
        "enum ShapeKind { SHAPE_SQUARE, SHAPE_CIRCLE };\n\n"
        "interface Measurable {\n"
        "    int area();\n"
        "}\n\n"
        "class Square implements Measurable {\n"
        "    public int side;\n"
        "    public string label;\n\n"
        "    public Square(int side, string label) {\n"
        "        self.side = side;\n"
        "        self.label = label;\n"
        "        g_shapeCount = g_shapeCount + 1;\n"
        "    }\n\n"
        "    public int area() { return self.side * self.side; }\n\n"
        '    public string describe() { return f"{self.label}:{self.side}"; }\n'
        "}\n\n"
        "int doubledArea(Measurable shape) { return shape.area() * 2; }\n"
    ),
    "Totals": (
        'import "./Shapes.btrc";\n\n'
        "class Totals {\n"
        "    public int sum;\n\n"
        "    public Totals() { self.sum = 0; }\n\n"
        "    public void add(Square square) { self.sum = self.sum + square.area(); }\n\n"
        "    public int requirePositive() {\n"
        '        if (self.sum <= 0) { throw "empty-totals"; }\n'
        "        return self.sum;\n"
        "    }\n"
        "}\n"
    ),
}

STDLIB_MODULES = {
    "Ledger": (
        "import Library.Core.Collections.Map;\n"
        "import Library.Core.Collections.Vector;\n"
        "import Library.Core.Data.JSON;\n\n"
        "class Ledger {\n"
        "    public Vector<int> entries;\n"
        "    public Map<string, int> named;\n\n"
        "    public Ledger() {\n"
        "        self.entries = [];\n"
        "        self.named = {};\n"
        "    }\n\n"
        "    public void record(string name, int amount) {\n"
        "        self.entries.push(amount);\n"
        "        self.named.put(name, amount);\n"
        "    }\n\n"
        "    public int total() {\n"
        "        int sum = 0;\n"
        "        for amount in self.entries { sum = sum + amount; }\n"
        "        return sum;\n"
        "    }\n\n"
        "    public string summary() {\n"
        "        var value = JSONValue.makeObject();\n"
        '        value.set("total", JSONValue.makeInt(self.total()));\n'
        "        return value.stringify();\n"
        "    }\n"
        "}\n"
    ),
}

# Names the Core prelude supplies, used without an import: a package build
# composes the prelude as a program build does.
PRELUDE_MODULES = {
    "Tally": (
        "class Tally {\n"
        "    public Vector<int> items = [];\n\n"
        "    public void add(int item) { self.items.push(item); }\n\n"
        '    public string summary() { return Strings.join(["n", f"{self.items.length}"], "="); }\n'
        "}\n"
    ),
}

PLAIN_APP = (
    "import shapes.Shapes;\n"
    "import shapes.Totals;\n\n"
    "class Triangle implements Measurable {\n"
    "    public int base;\n"
    "    public Triangle(int base) { self.base = base; }\n"
    "    public int area() { return self.base * 3; }\n"
    "}\n\n"
    "int main() {\n"
    "    var totals = Totals();\n"
    '    var square = Square(4, "four");\n'
    "    totals.add(square);\n"
    "    int doubled = doubledArea(Triangle(2));\n"
    '    print(f"{square.describe()} sum={totals.requirePositive()} doubled={doubled} count={g_shapeCount}");\n'
    "    return 0;\n"
    "}\n"
)

STDLIB_APP = (
    "import ledger.Ledger;\n\n"
    "int main() {\n"
    "    var ledger = Ledger();\n"
    '    ledger.record("rent", 40);\n'
    '    ledger.record("food", 2);\n'
    '    print(f"{ledger.total()} {ledger.summary()}");\n'
    "    return 0;\n"
    "}\n"
)

PRELUDE_APP = (
    "import tally.Tally;\n\n"
    "int main() {\n"
    "    var tally = Tally();\n"
    "    tally.add(3);\n"
    "    print(tally.summary());\n"
    "    return 0;\n"
    "}\n"
)

WORKSPACES = {
    "plain": ("shapes", PLAIN_MODULES, PLAIN_APP),
    "stdlib": ("ledger", STDLIB_MODULES, STDLIB_APP),
    "prelude": ("tally", PRELUDE_MODULES, PRELUDE_APP),
}


def _write_workspace(root: Path, kind: str) -> tuple[str, Path, Path]:
    """A library package and an application depending on it, under `root`."""

    name, modules, app = WORKSPACES[kind]
    library = root / name
    (library / "src").mkdir(parents=True)
    exports = ", ".join(f'"{module}"' for module in modules)
    (library / "btrc.toml").write_text(
        f'manifest-version = 1\n\n[package]\nname = "{name}"\nexports = [{exports}]\n', encoding="utf-8"
    )
    for module, text in modules.items():
        (library / "src" / f"{module}.btrc").write_text(text, encoding="utf-8")
    application = root / "app"
    (application / "src").mkdir(parents=True)
    (application / "btrc.toml").write_text(
        f'manifest-version = 1\n\n[package]\nname = "app"\n\n[dependencies]\n{name} = {{ path = "../{name}" }}\n',
        encoding="utf-8",
    )
    main = application / "src" / "Main.btrc"
    main.write_text(app, encoding="utf-8")
    return name, library, main


def _reference() -> CompilerCommand:
    return CompilerCommand(Compiler(CompilationPipeline(package_archive_repository=PackageArtifactRepository())))


def _btrcc(compiler: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    return subprocess.run(
        [str(compiler), *arguments], cwd=REPO, env=env, capture_output=True, text=True, timeout=TOOL_TIMEOUT
    )


def _build_both(compiler: Path, root: Path, kind: str) -> tuple[str, Path, Path, Path]:
    """Build the workspace's library with each compiler; returns its name, main and both archives."""

    name, library, main = _write_workspace(root, kind)
    reference = root / "archive-reference"
    selfhost = root / "archive-selfhost"
    assert _reference().run(["--build-package", str(library), "-o", str(reference)]) == 0
    built = _btrcc(compiler, "--build-package", str(library), "-o", str(selfhost))
    assert built.returncode == 0, built.stderr
    assert built.stdout == f"Built package archive '{name}' → {selfhost}\n"
    assert built.stderr == ""
    return name, main, reference, selfhost


def _without_stamp(manifest: Path) -> tuple[str, str]:
    """The manifest text with its toolchain stamp replaced, and that stamp."""

    text = manifest.read_text(encoding="utf-8")
    stamp = json.loads(text)["toolchain"]
    marked = f'"toolchain":{json.dumps(stamp, ensure_ascii=False)}'
    assert text.count(marked) == 1
    return text.replace(marked, '"toolchain":"<stamp>"'), stamp


@pytest.mark.parametrize("kind", sorted(WORKSPACES))
def test_selfhost_builds_the_reference_archive_byte_for_byte(immutable_btrcc: Path, tmp_path: Path, kind: str) -> None:
    name, _, reference, selfhost = _build_both(immutable_btrcc, tmp_path, kind)

    names = sorted(path.name for path in selfhost.iterdir() if not path.name.startswith("."))
    assert names == [f"{name}.c", f"{name}.h", f"{name}.link.json", f"{name}.manifest"]
    assert names == sorted(path.name for path in reference.iterdir() if not path.name.startswith("."))
    for payload in (f"{name}.link.json", f"{name}.h", f"{name}.c"):
        assert (selfhost / payload).read_bytes() == (reference / payload).read_bytes(), payload
        assert (selfhost / payload).stat().st_mode & 0o777 == 0o644, payload

    selfhost_manifest, selfhost_stamp = _without_stamp(selfhost / f"{name}.manifest")
    reference_manifest, reference_stamp = _without_stamp(reference / f"{name}.manifest")
    assert selfhost_manifest == reference_manifest
    assert reference_stamp == ToolchainFingerprint().compiler_identity()
    assert selfhost_stamp.startswith(("source:", "binary:"))


@pytest.mark.parametrize("kind", sorted(WORKSPACES))
def test_selfhost_manifest_names_what_the_reference_names(immutable_btrcc: Path, tmp_path: Path, kind: str) -> None:
    """The partition contract alone: what each archive provides, field by field."""

    name, _, reference, selfhost = _build_both(immutable_btrcc, tmp_path, kind)
    expected = json.loads((reference / f"{name}.manifest").read_text(encoding="utf-8"))
    actual = json.loads((selfhost / f"{name}.manifest").read_text(encoding="utf-8"))
    assert list(actual) == list(expected)
    for field in sorted(expected):
        if field not in {"toolchain", "artifacts"}:
            assert actual[field] == expected[field], field
    assert sorted(actual["artifacts"]) == sorted(expected["artifacts"])


def test_each_compiler_reads_an_archive_of_its_own_build_identity(immutable_btrcc: Path, tmp_path: Path) -> None:
    name, main, reference, selfhost = _build_both(immutable_btrcc, tmp_path, "plain")
    target = json.loads((reference / f"{name}.manifest").read_text(encoding="utf-8"))["target"]
    stamp = json.loads((selfhost / f"{name}.manifest").read_text(encoding="utf-8"))["toolchain"]
    current = ToolchainFingerprint().compiler_identity()

    crossed = _btrcc(immutable_btrcc, str(main), "--package-archive", str(reference), "-o", str(tmp_path / "crossed.c"))
    if stamp == current:
        assert PackageArtifactRepository().load(str(selfhost), target)["package"] == name
        assert crossed.returncode == 0, crossed.stderr
        return
    with pytest.raises(PackageArchiveError, match="was built by a different compiler version") as refused:
        PackageArtifactRepository().load(str(selfhost), target)
    assert f"(archive: {stamp}, current: {current})" in str(refused.value)
    assert crossed.returncode == 1
    assert crossed.stderr == (
        f"error: package archive '{name}' in '{reference}' was built by a different compiler version "
        f"(archive: {current}, current: {stamp}); regenerate it with --build-package\n"
    )
    assert not (tmp_path / "crossed.c").exists()


@pytest.mark.parametrize("kind", sorted(WORKSPACES))
def test_selfhost_consumer_matches_the_reference_consumer(immutable_btrcc: Path, tmp_path: Path, kind: str) -> None:
    """Each compiler links the archive it built; the consumer C and plan are the same bytes."""

    name, main, reference, selfhost = _build_both(immutable_btrcc, tmp_path, kind)
    reference_c = tmp_path / "consumer-reference.c"
    selfhost_c = tmp_path / "consumer-selfhost.c"
    reference_plan = tmp_path / "consumer-reference.link.json"
    selfhost_plan = tmp_path / "consumer-selfhost.link.json"
    assert (
        _reference().run(
            [
                str(main),
                "--no-cache",
                "--package-archive",
                str(reference),
                "-o",
                str(reference_c),
                "--emit-link-plan",
                str(reference_plan),
            ]
        )
        == 0
    )
    compiled = _btrcc(
        immutable_btrcc,
        str(main),
        "--no-cache",
        "--package-archive",
        str(selfhost),
        "-o",
        str(selfhost_c),
        "--emit-link-plan",
        str(selfhost_plan),
    )
    assert compiled.returncode == 0, compiled.stderr
    consumer = selfhost_c.read_text(encoding="utf-8")
    assert f'#include "{name}.h"' in consumer
    assert consumer == reference_c.read_text(encoding="utf-8")
    assert selfhost_plan.read_bytes() == reference_plan.read_bytes()


def _reference_refusal(archive: Path, target: str) -> str:
    with pytest.raises(PackageArchiveError) as refused:
        PackageArtifactRepository().load(str(archive), target)
    return str(refused.value)


@pytest.mark.parametrize("damage", ["missing-directory", "no-manifest", "two-manifests", "schema"])
def test_selfhost_refuses_a_damaged_archive_in_the_reference_words(
    immutable_btrcc: Path, tmp_path: Path, damage: str
) -> None:
    """Damage both compilers judge before the toolchain stamp, so one archive serves both."""

    name, main, archive, _ = _build_both(immutable_btrcc, tmp_path, "plain")
    manifest = archive / f"{name}.manifest"
    target = json.loads(manifest.read_text(encoding="utf-8"))["target"]
    if damage == "missing-directory":
        archive = tmp_path / "absent"
    elif damage == "no-manifest":
        manifest.unlink()
    elif damage == "two-manifests":
        (archive / "other.manifest").write_text("{}", encoding="utf-8")
    else:
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        payload["schema"] = 999
        manifest.write_text(json.dumps(payload), encoding="utf-8")
    expected = _reference_refusal(archive, target)
    refused = _btrcc(immutable_btrcc, str(main), "--package-archive", str(archive), "-o", str(tmp_path / "app.c"))
    assert (refused.returncode, refused.stderr) == (1, f"error: {expected}\n")
    assert not (tmp_path / "app.c").exists()


def _edit_manifest(archive: Path, name: str, field: str, value: str) -> None:
    manifest = archive / f"{name}.manifest"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload[field] = value
    manifest.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8"
    )


@pytest.mark.parametrize(
    "damage",
    [
        "wrong-target",
        "target-spec",
        "modified-header",
        "missing-implementation",
        "empty-plan",
        "stale-source",
        "override",
    ],
)
def test_selfhost_authenticates_its_own_archive_like_the_reference(
    immutable_btrcc: Path, tmp_path: Path, damage: str
) -> None:
    """Damage judged after the stamp: each compiler refuses its own archive with the same words."""

    name, main, reference, selfhost = _build_both(immutable_btrcc, tmp_path, "plain")
    target = json.loads((reference / f"{name}.manifest").read_text(encoding="utf-8"))["target"]
    for archive in (reference, selfhost):
        if damage == "wrong-target":
            _edit_manifest(
                archive, name, "target", next(label for label in Compiler.target_labels() if label != target)
            )
        elif damage == "target-spec":
            _edit_manifest(archive, name, "target_spec", "0" * 64)
        elif damage == "modified-header":
            with (archive / f"{name}.h").open("a", encoding="utf-8") as header:
                header.write("\n/* tampered */\n")
        elif damage == "missing-implementation":
            (archive / f"{name}.c").unlink()
        elif damage == "empty-plan":
            (archive / f"{name}.link.json").write_text("", encoding="utf-8")
    if damage == "stale-source":
        with (tmp_path / name / "src" / "Shapes.btrc").open("a", encoding="utf-8") as source:
            source.write("\n// edited\n")
    if damage == "override":
        main.write_text(
            "class Square { public int v; public Square(int v) { self.v = v; } }\n"
            "int main() { var square = Square(1); return square.v - 1; }\n",
            encoding="utf-8",
        )
        compiler = Compiler(CompilationPipeline(package_archive_repository=PackageArtifactRepository()))
        result = compiler.compile(
            main.read_text(encoding="utf-8"), str(main), CompilerOptions(package_archives=(str(reference),))
        )
        assert result.failure is not None
        expected = result.failure.message
    else:
        expected = _reference_refusal(reference, target).replace(str(reference), str(selfhost))
    refused = _btrcc(immutable_btrcc, str(main), "--package-archive", str(selfhost), "-o", str(tmp_path / "app.c"))
    assert (refused.returncode, refused.stderr) == (1, f"error: {expected}\n")
    assert not (tmp_path / "app.c").exists()


def test_selfhost_refuses_a_library_that_defines_main(immutable_btrcc: Path, tmp_path: Path) -> None:
    package = tmp_path / "bad_lib"
    (package / "src").mkdir(parents=True)
    (package / "btrc.toml").write_text(
        'manifest-version = 1\n[package]\nname = "bad_lib"\nexports = ["Entry"]\n', encoding="utf-8"
    )
    (package / "src" / "Entry.btrc").write_text("int main() { return 0; }\n", encoding="utf-8")
    expected = Compiler(
        CompilationPipeline(package_archive_repository=PackageArtifactRepository())
    ).build_package_archive(str(package), str(tmp_path / "reference"))
    assert expected.failure is not None
    refused = _btrcc(immutable_btrcc, "--build-package", str(package), "-o", str(tmp_path / "selfhost"))
    assert (refused.returncode, refused.stderr, refused.stdout) == (1, f"error: {expected.failure.message}\n", "")
    assert not (tmp_path / "selfhost").exists() or list((tmp_path / "selfhost").iterdir()) == []


def test_selfhost_build_package_command_line(immutable_btrcc: Path, tmp_path: Path) -> None:
    _, library, _ = _write_workspace(tmp_path, "plain")

    missing_output = _btrcc(immutable_btrcc, "--build-package", str(library))
    assert missing_output.returncode == 1
    assert missing_output.stderr.startswith("btrcc: error: --build-package requires -o/--output DIR\nusage: btrcc ")

    missing_directory = _btrcc(immutable_btrcc, "--build-package")
    assert missing_directory.returncode == 1
    assert missing_directory.stderr.startswith("btrcc: error: --build-package requires a package directory\n")

    missing_archive = _btrcc(immutable_btrcc, str(tmp_path / "Main.btrc"), "--package-archive")
    assert missing_archive.returncode == 1
    assert missing_archive.stderr.startswith("btrcc: error: --package-archive requires an archive directory\n")

    no_manifest = _btrcc(immutable_btrcc, "--build-package", str(tmp_path), "-o", str(tmp_path / "out"))
    assert (no_manifest.returncode, no_manifest.stderr) == (
        1,
        f"error: package directory '{tmp_path}' does not contain btrc.toml\n",
    )

    discovered = tmp_path / "discovered"
    (discovered / "src" / "Nested").mkdir(parents=True)
    (discovered / "btrc.toml").write_text('manifest-version = 1\n\n[package]\nname = "discovered"\n', encoding="utf-8")
    (discovered / "src" / "Nested" / "Leaf.btrc").write_text("int leafValue() { return 7; }\n", encoding="utf-8")
    (discovered / "src" / "Root.btrc").write_text("int rootValue() { return 3; }\n", encoding="utf-8")
    reference = tmp_path / "discovered-reference"
    selfhost = tmp_path / "discovered-selfhost"
    assert _reference().run(["--build-package", str(discovered), "-o", str(reference)]) == 0
    built = _btrcc(immutable_btrcc, "--build-package", str(discovered), "-o", str(selfhost))
    assert built.returncode == 0, built.stderr
    exports = json.loads((selfhost / "discovered.manifest").read_text(encoding="utf-8"))["exports"]
    assert exports == ["Nested.Leaf", "Root"]
    assert exports == json.loads((reference / "discovered.manifest").read_text(encoding="utf-8"))["exports"]
    for payload in ("discovered.h", "discovered.c", "discovered.link.json"):
        assert (selfhost / payload).read_bytes() == (reference / payload).read_bytes(), payload


def test_archive_helper_is_compiled_into_the_consumers_shader(immutable_btrcc: Path, tmp_path: Path) -> None:
    fixture = REPO / "tests/corpus/gpu/package"
    workspace = tmp_path / "workspace"
    shutil.copytree(fixture, workspace)
    library = workspace / "shaderhelpers"
    main = workspace / "app/src/Main.btrc"
    ref_archive, native_archive = tmp_path / "reference", tmp_path / "native"
    assert _reference().run(["--build-package", str(library), "-o", str(ref_archive)]) == 0
    build = _btrcc(immutable_btrcc, "--build-package", str(library), "-o", str(native_archive))
    assert build.returncode == 0, build.stderr
    ref_c = tmp_path / "app.c"
    assert (
        _reference().run(
            [str(main), "--gpu-target", "wgsl", "--package-archive", str(native_archive), "-o", str(ref_c)]
        )
        == 0
    )
    consume = _btrcc(immutable_btrcc, str(main), "--gpu-target", "wgsl", "--package-archive", str(ref_archive))
    assert consume.returncode == 0, consume.stderr
    for text in [ref_c.read_text(), consume.stdout]:
        assert "shaderhelpers.h" in text
        payload = re.search(r"static const char scale__gpu__wgsl\[\] = \{(.*?)\};", text, re.S)
        assert payload, text
        wgsl = bytes(int(token, 0) for token in re.findall(r"0x[0-9a-fA-F]+|\d+", payload[1])).decode()
        assert re.search(r"fn \w*scaleWeight\w*\(", wgsl)
        assert wgsl.count("scaleWeight") >= 2  # Helper definition and call in the kernel.


def test_archive_keeps_guard_for_consumer_callback(immutable_btrcc: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BTRC_ERROR_RETURN", "1")
    monkeypatch.setitem(
        WORKSPACES,
        "callback",
        (
            "callback_lib",
            {"Apply": "int apply(CFunction<int, int> f, int x) { return f(x) + 1; }"},
            """import callback_lib.Apply;
int risky(int x) { if (x > 0) { throw "archive"; } return x; }
int main() { try { apply(risky, 1); } catch (string e) { print(e); return 0; } return 1; }""",
        ),
    )
    name, library, main = _write_workspace(tmp_path, "callback")
    command = CompilerCommand(
        Compiler(CompilationPipeline(package_archive_repository=PackageArtifactRepository())), error_return="1"
    )
    for compiler in ("reference", "selfhost"):
        archive = tmp_path / compiler
        source = tmp_path / (compiler + ".c")
        build = ["--build-package", str(library), "-o", str(archive)]
        consume = [str(main), "--no-stdlib", "--package-archive", str(archive), "-o", str(source)]
        for args in (build, consume):
            if compiler == "reference":
                assert command.run(args) == 0
            else:
                result = _btrcc(immutable_btrcc, *args)
                assert result.returncode == 0, result.stderr
        manifest = json.loads((archive / (name + ".manifest")).read_text())
        assert manifest["error_return"]
        assert "T:apply\tR\t1" in manifest["effect_clauses"]
        exe = tmp_path / (compiler + "-app")
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-pedantic-errors",
                "-I",
                str(archive),
                str(source),
                str(archive / (name + ".c")),
                "-o",
                str(exe),
            ],
            check=True,
            capture_output=True,
            timeout=TOOL_TIMEOUT,
        )
        ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
        assert (ran.returncode, ran.stdout) == (0, "archive\n"), ran.stderr
