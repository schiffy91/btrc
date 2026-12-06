"""Every PTX payload the compiler writes loads into the CUDA driver (docs/design/gpu-native.md 9.5).

The PTX comes from the emitter's fixture modules and from every compute entry
of the GPU and ML corpora, compiled with `--gpu-target spirv,ptx` (the Linux
default of 4.2). `tests/native/gpu/cuda/ptx_load.c` makes a compute pipeline
of each one through the backend, which is `cuModuleLoadDataEx` and
`cuModuleGetFunction`. This needs an NVIDIA GPU; everywhere else it skips.

On an NVIDIA machine: `nix develop --command python3 -m pytest -c
src/compiler/python/pyproject.toml --rootdir=. tests/unit/python/test_ptx_assembles.py`.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.backend.ptx_emitter import PtxEmitter
from tests.unit.python import ptx_emitter_fixtures as fixtures
from tests.unit.python.gpu_cuda_fixtures import NVIDIA_REASON, SKIPPED, build_native_test, run_native_test

REPO = Path(__file__).resolve().parents[3]
CORPORA = (REPO / "tests" / "corpus" / "gpu", REPO / "tests" / "corpus" / "ml")
PAYLOAD = re.compile(r"static const char (\w+)__ptx\[\] = \{([^}]*)\};")


@pytest.fixture(scope="module")
def loader(tmp_path_factory) -> Path:
    executable = build_native_test("cc", "ptx_load", tmp_path_factory.mktemp("ptx-load"))
    probe = run_native_test(executable)
    if probe.returncode == SKIPPED:
        pytest.skip(NVIDIA_REASON)
    assert probe.returncode == 0, probe.stdout + probe.stderr
    return executable


def corpus_payloads(output: Path) -> dict[str, str]:
    """PTX text by `<program>.<entry c name>` for every compute entry in the corpora."""

    payloads: dict[str, str] = {}
    for corpus in CORPORA:
        for source in sorted(corpus.glob("[A-Z]*.btrc")):
            generated = output / f"{source.stem}.c"
            compiled = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "src.compiler.python.main",
                    str(source),
                    "--gpu-target",
                    "spirv,ptx",
                    "-o",
                    str(generated),
                ],
                cwd=REPO,
                capture_output=True,
                text=True,
                check=False,
                timeout=600,
            )
            assert compiled.returncode == 0, f"{source}: {compiled.stderr}"
            for name, data in PAYLOAD.findall(generated.read_text(encoding="utf-8")):
                values = [int(value) for value in data.replace("\n", " ").split(",") if value.strip()]
                assert values[-1] == 0, f"{source}: {name}: the payload does not end with a zero byte"
                payloads[f"{source.stem}.{name}"] = bytes(values[:-1]).decode("utf-8")
    return payloads


def test_every_ptx_payload_loads(loader, tmp_path):
    texts = {
        f"fixture.{name}": PtxEmitter.emit(module, module.entries[0]) for name, module in fixtures.all_modules().items()
    }
    texts.update(corpus_payloads(tmp_path))
    files = []
    for name, text in texts.items():
        if ".visible .entry " not in text and ".func " in text:
            # @gpu(stage) functions emit device .func helpers fused at runtime
            # by btrc_gpu_ptx_fuse.c rather than standalone .visible .entry kernels.
            assert ".version " in text and ".target " in text, name
            continue
        path = tmp_path / f"{name}.ptx"
        path.write_text(text, encoding="utf-8")
        files.append(str(path))
    loaded = run_native_test(loader, *files)
    rejected = [line for line in loaded.stdout.splitlines() if line.startswith("rejected")]
    assert rejected == [], "\n".join(rejected)
    assert loaded.returncode == 0, loaded.stderr
