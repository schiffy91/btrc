"""`language = "rc"`: Windows resource scripts, compiled by the plan builder itself.

docs/design/packages-and-interop.md, native sources. Both compilers carry an rc unit into a
Windows plan, the same bytes from each; the builder turns every rc unit of a program into one
COFF object (src/runtime/link_plan/windows_resources.py) that each Windows linker merges into
`.rsrc`. Library.UI.Native embeds the application manifest this way.
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from src.runtime.link_plan.native_plan import NativePlanBuilder, NativePlanError, NativePlanReader
from src.runtime.link_plan.windows_resources import (
    ResourceObject,
    ResourceScript,
    ResourceScriptError,
    WindowsResources,
)
from tests.harness.toolchains import C_COMPILE_TIMEOUT, TRANSPILE_TIMEOUT, ZIG_CROSS_COMPILE_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
APPLICATION = REPO / "src/stdlib/UI/Native/Windows"


class Coff:
    """The parts of a resource object the builder writes: sections, relocations, symbols."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.machine, count, _, self.symbols_at, self.symbol_count, _, _ = struct.unpack_from("<HHIIIHH", data, 0)
        self.sections = {}
        for index in range(count):
            name, _, _, size, raw, relocations, _, relocation_count, _, flags = struct.unpack_from(
                "<8sIIIIIIHHI", data, 20 + 40 * index
            )
            self.sections[name.rstrip(b"\0").decode()] = (raw, size, relocations, relocation_count, flags)

    def section(self, name: str) -> bytes:
        raw, size, *_ = self.sections[name]
        return self.data[raw : raw + size]

    def symbol(self, index: int) -> tuple[str, int, int]:
        name, value, section, _, _, _ = struct.unpack_from("<8sIhHBB", self.data, self.symbols_at + 18 * index)
        return name.rstrip(b"\0").decode(), value, section

    def relocations(self, name: str) -> list[tuple[int, int, int]]:
        _, _, at, count, _ = self.sections[name]
        return [struct.unpack_from("<IIH", self.data, at + 10 * index) for index in range(count)]


def walk(directory: bytes, data_at) -> dict:
    """Every (type, name, language) leaf of a resource directory, with its bytes."""

    def label(value: int):
        if value & 0x80000000:
            at = value & 0x7FFFFFFF
            (length,) = struct.unpack_from("<H", directory, at)
            return directory[at + 2 : at + 2 + 2 * length].decode("utf-16-le")
        return value

    def table(at: int, path: tuple) -> dict:
        found = {}
        named, numbered = struct.unpack_from("<HH", directory, at + 12)
        for index in range(named + numbered):
            key, target = struct.unpack_from("<II", directory, at + 16 + 8 * index)
            if target & 0x80000000:
                found.update(table(target & 0x7FFFFFFF, (*path, label(key))))
            else:
                found[(*path, label(key))] = data_at(target)
        return found

    return table(0, ())


def object_resources(data: bytes) -> dict:
    """The leaves of a resource object, following each data entry's relocation."""
    coff = Coff(data)
    directory, payload = coff.section(".rsrc$01"), coff.section(".rsrc$02")
    targets = {offset: coff.symbol(index)[1] for offset, index, _ in coff.relocations(".rsrc$01")}

    def data_at(entry: int) -> bytes:
        _, size, _, _ = struct.unpack_from("<IIII", directory, entry)
        return payload[targets[entry] : targets[entry] + size]

    return walk(directory, data_at)


def image_resources(path: Path) -> dict:
    """The leaves of a linked PE image's `.rsrc`."""
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 60)[0]
    count, optional = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    for index in range(count):
        name, size, address, _, raw = struct.unpack_from("<8sIIII", data, pe + 24 + optional + 40 * index)
        if name.rstrip(b"\0") == b".rsrc":
            directory = data[raw : raw + size]

            def data_at(entry: int, directory=directory, address=address) -> bytes:
                rva, length, _, _ = struct.unpack_from("<IIII", directory, entry)
                return directory[rva - address : rva - address + length]

            return walk(directory, data_at)
    return {}


def script(tmp_path: Path, text: str, files: dict[str, bytes] | None = None) -> Path:
    for name, data in (files or {"data.bin": b"payload"}).items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(data)
    path = tmp_path / "app.rc"
    path.write_text(text)
    return path


def test_a_script_names_file_resources_by_number_or_identifier(tmp_path):
    path = script(
        tmp_path,
        '// comment\n1 24 "data.bin" /* block\ncomment */\nLANGUAGE 0x07, 0x01\nlogo RCDATA "sub/logo.png"\n'
        'Help Docs "data.bin"\n',
        {"data.bin": b"payload", "sub/logo.png": b"\x89PNG"},
    )
    resources = ResourceScript(path).resources()
    assert [(item.type, item.name, item.language, item.data) for item in resources] == [
        (24, 1, 0x0409, b"payload"),
        (10, "LOGO", 0x0407, b"\x89PNG"),
        ("DOCS", "HELP", 0x0407, b"payload"),
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('#include <winuser.h>\n1 24 "data.bin"\n', "has no preprocessor"),
        ('1 RT_MANIFEST "data.bin"\n', "RT_MANIFEST is a winuser.h macro; write its number"),
        ('1 ICON "data.bin"\n', "ICON resources are not supported"),
        ('1 24 "../data.bin"\n', "must be a relative path inside the script's directory"),
        ('1 24 "missing.bin"\n', "cannot be read"),
        ("1 24 data\n", "expects a quoted file name"),
        ("1 24\n", "expects a name, a type and a quoted file name"),
        ('70000 24 "data.bin"\n', "is larger than 65535"),
        ('LANGUAGE 9\n1 24 "data.bin"\n', "LANGUAGE expects a primary and a sublanguage number"),
    ],
)
def test_the_compiler_refuses_what_it_does_not_support(text, message, tmp_path):
    with pytest.raises(ResourceScriptError, match=message):
        ResourceObject(ResourceScript(script(tmp_path, text)).resources(), "x86_64").encode()


def test_one_resource_declared_twice_is_refused(tmp_path):
    path = script(tmp_path, '1 24 "data.bin"\n1 24 "data.bin"\n')
    with pytest.raises(ResourceScriptError, match="declared twice"):
        ResourceObject(ResourceScript(path).resources(), "x86_64")


@pytest.mark.parametrize(("architecture", "machine", "relocation"), [("x86_64", 0x8664, 3), ("aarch64", 0xAA64, 2)])
def test_the_object_has_cvtres_shape_for_each_machine(architecture, machine, relocation, tmp_path):
    path = script(tmp_path, '1 24 "data.bin"\nlogo RCDATA "data.bin"\nHelp Docs "odd.bin"\n', None)
    (tmp_path / "data.bin").write_bytes(b"payload")
    (tmp_path / "odd.bin").write_bytes(b"abc")
    output = tmp_path / "resources.o"
    WindowsResources.compile([path], architecture, output)
    data = output.read_bytes()
    coff = Coff(data)
    assert coff.machine == machine and list(coff.sections) == [".rsrc$01", ".rsrc$02"]
    assert {flags for *_, flags in coff.sections.values()} == {0x40000040}
    assert [kind for *_, kind in coff.relocations(".rsrc$01")] == [relocation] * 3
    assert [coff.symbol(index)[0] for index in (0, 2)] == [".rsrc$01", ".rsrc$02"]
    assert object_resources(data) == {
        ("DOCS", "HELP", 0x0409): b"abc",
        (10, "LOGO", 0x0409): b"payload",
        (24, 1, 0x0409): b"payload",
    }
    # Each resource's data starts eight-byte aligned, as cvtres places it.
    assert all(coff.symbol(index)[1] % 8 == 0 for index in range(4, coff.symbol_count))


def test_the_application_manifest_asks_for_what_the_toolkits_rely_on():
    root = ElementTree.parse(APPLICATION / "Application.manifest").getroot()
    names = {
        "asm": "urn:schemas-microsoft-com:asm.v1",
        "v3": "urn:schemas-microsoft-com:asm.v3",
        "compatibility": "urn:schemas-microsoft-com:compatibility.v1",
        "s2005": "http://schemas.microsoft.com/SMI/2005/WindowsSettings",
        "s2016": "http://schemas.microsoft.com/SMI/2016/WindowsSettings",
        "s2019": "http://schemas.microsoft.com/SMI/2019/WindowsSettings",
    }
    identity = root.find("asm:dependency/asm:dependentAssembly/asm:assemblyIdentity", names)
    assert identity is not None
    assert (identity.get("name"), identity.get("version")) == ("Microsoft.Windows.Common-Controls", "6.0.0.0")
    settings = root.find("v3:application/v3:windowsSettings", names)
    assert settings is not None
    assert settings.findtext("s2016:dpiAwareness", namespaces=names) == "PerMonitorV2"
    assert settings.findtext("s2016:longPathAware", namespaces=names) == "true"
    assert settings.findtext("s2019:activeCodePage", namespaces=names) == "UTF-8"
    supported = root.findall("compatibility:compatibility/compatibility:application/compatibility:supportedOS", names)
    assert [item.get("Id") for item in supported] == ["{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"]
    resources = ResourceScript(APPLICATION / "Application.rc").resources()
    assert [(item.type, item.name) for item in resources] == [(24, 1)]
    assert resources[0].data == (APPLICATION / "Application.manifest").read_bytes()


def run(command, **kwargs):
    kwargs.setdefault("timeout", ZIG_CROSS_COMPILE_TIMEOUT)
    kwargs["env"] = {**os.environ, "BTRC_HOME": str(REPO / "src")}
    return subprocess.run(command, **kwargs)


RESOURCES = '[[native.sources]]\npath = "Resources/app.rc"\nlanguage = "rc"\nstandard = "win32"\nos = ["windows"]\n'


def package(root: Path, entries: str = RESOURCES) -> Path:
    (root / "Resources").mkdir(parents=True, exist_ok=True)
    (root / "Resources/app.rc").write_text('1 24 "app.manifest"\n')
    (root / "Resources/app.manifest").write_bytes((APPLICATION / "Application.manifest").read_bytes())
    (root / "btrc.toml").write_text('manifest-version = 1\n[package]\nname = "ResourceTest"\n' + entries)
    source = root / "Main.btrc"
    source.write_text("int main() { return 0; }\n")
    return source


def frontend_command(frontend: str, request) -> list[str]:
    if frontend == "reference":
        return [sys.executable, "-m", "src.compiler.python.main"]
    return [str(request.getfixturevalue("immutable_btrcc"))]


def compile_plan(source: Path, frontend: str, target: str, request) -> tuple[subprocess.CompletedProcess, Path]:
    plan = source.parent / f"{frontend}-{target}.json"
    command = [*frontend_command(frontend, request), str(source), "--target", target, "--no-cache"]
    command += ["-o", str(source.parent / f"{frontend}-{target}.c"), "--emit-link-plan", str(plan)]
    return run(command, capture_output=True, text=True, timeout=TRANSPILE_TIMEOUT), plan


@pytest.mark.parametrize("target", ["windows-x86_64", "windows-aarch64", "linux-x86_64"])
def test_both_compilers_write_the_same_rc_unit(target, request, tmp_path):
    source = package(tmp_path)
    plans = {}
    for frontend in ("reference", "selfhost"):
        result, plan = compile_plan(source, frontend, target, request)
        assert result.returncode == 0, result.stderr
        plans[frontend] = plan.read_text()
    assert plans["reference"] == plans["selfhost"]
    units = [unit for unit in json.loads(plans["reference"])["units"] if unit["language"] == "rc"]
    expected = [os.path.realpath(tmp_path / "Resources/app.rc")] if target.startswith("windows") else []
    assert [unit["path"] for unit in units] == expected
    assert all(unit["standard"] == "win32" for unit in units)
    NativePlanReader().read(plan)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (('os = ["windows"]', 'os = ["windows", "linux"]'), "in rc must select"),
        (('os = ["windows"]\n', ""), "in rc must select"),
        (('standard = "win32"', 'standard = "c11"'), "unsupported"),
    ],
)
def test_both_compilers_refuse_a_bad_rc_source(change, message, request, tmp_path):
    source = package(tmp_path, RESOURCES.replace(*change))
    for frontend in ("reference", "selfhost"):
        result, _ = compile_plan(source, frontend, "windows-x86_64", request)
        assert result.returncode != 0 and message in result.stderr, (frontend, result.stderr)


def test_the_reader_refuses_rc_units_for_other_targets(request, tmp_path):
    source = package(tmp_path)
    result, plan = compile_plan(source, "reference", "windows-x86_64", request)
    assert result.returncode == 0, result.stderr
    linux = json.loads(compile_plan(source, "reference", "linux-x86_64", request)[1].read_text())
    document = json.loads(plan.read_text())
    document["target"], document["toolchain"] = linux["target"], linux["toolchain"]
    plan.write_text(json.dumps(document, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n")
    with pytest.raises(NativePlanError, match="rc units require a windows target"):
        NativePlanReader().read(plan)


@pytest.mark.skipif(sys.platform == "win32", reason="cross-builds the Windows program with zig")
def test_the_builder_embeds_what_zigs_resource_compiler_embeds(request, tmp_path):
    source = package(tmp_path / "package")
    result, plan = compile_plan(source, "reference", "windows-x86_64", request)
    assert result.returncode == 0, result.stderr
    output = tmp_path / "program.exe"
    NativePlanBuilder(runner=run).build(
        plan_path=plan,
        generated_c=source.parent / "reference-windows-x86_64.c",
        output=output,
        frontend=tuple(frontend_command("reference", request)),
        optimization=0,
        jobs=1,
    )
    manifest = (APPLICATION / "Application.manifest").read_bytes()
    assert image_resources(output) == {(24, 1, 0x0409): manifest}
    # zig's own resource compiler, run on the same script, embeds the same tree.
    zig = shutil.which("zig")
    assert zig is not None
    (tmp_path / "main.c").write_text("int main(void) { return 0; }\n")
    reference = tmp_path / "reference.exe"
    built = run(
        [zig, "cc", "-target", "x86_64-windows-gnu", str(tmp_path / "main.c"), str(source.parent / "Resources/app.rc")]
        + ["-o", str(reference)],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT * 4,
    )
    assert built.returncode == 0, built.stderr
    assert image_resources(reference) == image_resources(output)
