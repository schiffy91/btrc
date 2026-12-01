"""`--gpu-target wgsl` stays a working target once the WGSL-string classes are gone.

Every entry of the GPU corpus and of the UI shaders (ImageGrid's and
ShimPainter's, reached through tests/fixtures/gpu) that the WGSL subset allows
(docs/design/gpu-native.md, sections 4.2 and D33) compiles to WGSL that naga
accepts. Nothing here needs wgpu-native or a GPU: the payloads are read out of
the emitted C, where each is a char array of decimal byte values ending in 0
(section 4.3), and handed to naga.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.gui import GUIProviderRoot

REPO = Path(__file__).resolve().parents[3]
NAGA = shutil.which("naga")
PAYLOAD = re.compile(r"static const char (\w+)__wgsl\[\] = \{([0-9,\s]*)\};")
UI_PROGRAMS = ("ImageGridShaders", "ShimPainterShaders")
# D33: the program uses a feature outside the WGSL subset, which is not a failure of this target.
OUTSIDE_SUBSET = "--gpu-target wgsl: "


def wgsl_payloads(c_source: str) -> dict[str, str]:
    """Each entry's WGSL text by descriptor name."""
    payloads = {}
    for name, body in PAYLOAD.findall(c_source):
        values = [int(value) for value in body.replace("\n", " ").split(",") if value.strip()]
        assert values and values[-1] == 0, f"{name}: a WGSL payload ends in its NUL"
        payloads[name] = bytes(values[:-1]).decode("utf-8")
    return payloads


def compile_wgsl(source: Path, output: Path, data_root: Path | None = None) -> str | None:
    """The emitted C, or None when the program is outside the WGSL subset (D33)."""
    arguments = ["--strict-imports", "--gpu-target", "wgsl", str(source), "-o", str(output)]
    command = (
        [sys.executable, "-m", "tests.harness.gui", "provider", str(data_root), *arguments]
        if data_root
        else [sys.executable, "-m", "src.compiler.python.main", *arguments]
    )
    completed = subprocess.run(command, cwd=REPO, capture_output=True, text=True, timeout=600)
    if completed.returncode and OUTSIDE_SUBSET in completed.stderr:
        return None
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return output.read_text(encoding="utf-8")


def validate(name: str, wgsl: str, directory: Path) -> None:
    path = directory / f"{name}.wgsl"
    path.write_text(wgsl, encoding="utf-8")
    completed = subprocess.run([NAGA, str(path)], capture_output=True, text=True, timeout=60)
    assert completed.returncode == 0, f"naga rejected {name}:\n{completed.stdout}{completed.stderr}\n{wgsl}"


@pytest.fixture(scope="module")
def provider_root(tmp_path_factory) -> Path:
    return GUIProviderRoot.create(tmp_path_factory.mktemp("wgsl-gui-provider") / "data")


@pytest.mark.skipif(NAGA is None, reason="naga WGSL validator is not installed")
@pytest.mark.parametrize("program", UI_PROGRAMS)
def test_ui_shaders_compile_to_wgsl_naga_accepts(program, provider_root, tmp_path):
    source = REPO / "tests/fixtures/gpu" / f"{program}.btrc"
    c_source = compile_wgsl(source, tmp_path / f"{program}.c", provider_root)
    assert c_source is not None, f"{program}: the UI shaders must stay inside the WGSL subset"
    payloads = wgsl_payloads(c_source)
    expected = {
        "ImageGridShaders": {"imageGridVertex", "imageGridPixel", "imagePreviewVertex", "imagePreviewPixel"},
        "ShimPainterShaders": {"shimPainterVertex", "shimPainterPixel"},
    }[program]
    found = {name for name in payloads if any(name.removesuffix("__gpu").endswith(entry) for entry in expected)}
    assert len(found) == len(expected), f"{program}: WGSL payloads {sorted(payloads)} lack one of {sorted(expected)}"
    for name, wgsl in payloads.items():
        validate(name, wgsl, tmp_path)


@pytest.mark.skipif(NAGA is None, reason="naga WGSL validator is not installed")
def test_gpu_corpus_compiles_to_wgsl_naga_accepts(tmp_path):
    programs = sorted(path for path in (REPO / "tests/corpus/gpu").glob("*.btrc") if path.stem[0].isupper())
    assert programs
    validated = 0
    for source in programs:
        c_source = compile_wgsl(source, tmp_path / f"{source.stem}.c")
        if c_source is None:
            continue
        for name, wgsl in wgsl_payloads(c_source).items():
            validate(name, wgsl, tmp_path)
            validated += 1
    assert validated > 0, "the GPU corpus has entries a typed call or pipeline names"
