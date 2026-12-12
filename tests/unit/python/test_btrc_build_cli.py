"""Tests for the pure-BTRC declarative `btrc-build` CLI (`src/devex/build/`).

Covers:
1. Compiling `src/devex/build/Main.btrc` into a real native binary with zero
   `-Wall -Wextra` warnings and `btrc-format check` compliance.
2. Extended `btrc.toml` parsing (workspace, defaults, multiple `[bin.*]`,
   glob + runner `[tests.*]`, `[checks]` pure + layering rules, `[task.*]`,
   comments, inline tables, arrays, and precise error diagnostics).
3. End-to-end execution on a multi-package sample BTRC workspace:
   - Parallel builds (`--jobs 2`) + `build/btrc-state` `0700` permissions
   - Globbed unit tests (including ASan+UBSan) + runner tests + `--filter`
   - Built-in `check` (pure-BTRC, package layering, `btrc-format`) passing on
     clean code (respecting `pure_allow_paths` and ignoring string/comment text)
     and catching synthetic raw-C, layering, and formatting violations
   - `run` with default args and `--` passthrough flags, `list`, `task`,
     `clean` / `clean --all`, and `--dry-run`
4. Prototype `btrdaw`-shaped workspace manifest validation (`list`, `--dry-run`,
   and `check --pure --layers`).
"""

from __future__ import annotations

import os
import platform
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TOOL_TIMEOUT, TRANSPILE_TIMEOUT

REPO = Path(__file__).resolve().parents[3]
BUILD_PKG_DIR = REPO / "src" / "devex" / "build"
BUILD_MAIN = BUILD_PKG_DIR / "Main.btrc"


def _repo_python_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO)
    env["BTRC_HOME"] = str(REPO / "src")
    env["BTRC_PYTHON"] = sys.executable
    env["NO_COLOR"] = "1"
    if compiler := env.get("BTRC_TEST_BTRCC"):
        env["BTRCC"] = compiler
    elif (REPO / "bin" / "btrcc").is_file():
        env.setdefault("BTRCC", str(REPO / "bin" / "btrcc"))
    fmt = shutil.which("btrc-format")
    if fmt:
        env["BTRC_FORMAT"] = fmt
    if extra:
        # The devcontainer's shell startup file resets PKG_CONFIG_PATH when
        # the pkg-config wrapper starts. Keep the fixture's explicit search path.
        if "PKG_CONFIG_PATH" in extra:
            env.pop("BASH_ENV", None)
        env.update(extra)
    return env


def _compile_btrc_build(output_dir: Path) -> tuple[Path, subprocess.CompletedProcess[str]]:
    """Compile `src/devex/build/Main.btrc` with `btrcpy` + `btrc-native-plan`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    generated_c = output_dir / "btrc-build.c"
    link_plan = output_dir / "btrc-build.plan.json"
    binary = output_dir / ("btrc-build.exe" if os.name == "nt" else "btrc-build")
    env = _repo_python_env()

    transpile = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.compiler.python.main",
            "--strict-imports",
            "--no-cache",
            "--emit-link-plan",
            str(link_plan),
            str(BUILD_MAIN),
            "-o",
            str(generated_c),
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=TRANSPILE_TIMEOUT,
    )
    assert transpile.returncode == 0, f"btrcpy failed:\n{transpile.stdout}\n{transpile.stderr}"

    link = subprocess.run(
        [
            sys.executable,
            "-P",
            "-m",
            "src.runtime.link_plan.native_plan",
            "--plan",
            str(link_plan),
            "--generated-c",
            str(generated_c),
            "--output",
            str(binary),
            "--compile-flag",
            "-Wall",
            "--compile-flag",
            "-Wextra",
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert link.returncode == 0, f"btrc-native-plan failed:\n{link.stdout}\n{link.stderr}"
    assert binary.is_file()
    # A standalone pytest run has no shard compiler or make-built bin/btrcpy.
    # Give btrc-build its normal sibling launcher in the fixture's own bin.
    if os.name == "posix":
        wrapper = output_dir / "btrcpy"
        wrapper.write_text(
            "#!/usr/bin/env python3\nfrom src.compiler.python.main import main\nraise SystemExit(main())\n"
        )
        wrapper.chmod(0o755)
    return binary, link


@pytest.fixture(scope="module")
def btrc_build_compile_result(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Path, subprocess.CompletedProcess[str]]:
    return _compile_btrc_build(tmp_path_factory.mktemp("btrc-build-bin"))


@pytest.fixture(scope="module")
def btrc_build_bin(btrc_build_compile_result: tuple[Path, subprocess.CompletedProcess[str]]) -> Path:
    return btrc_build_compile_result[0]


def _run_cli(
    binary: Path,
    args: list[str],
    *,
    cwd: Path,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = _repo_python_env(extra_env)
    return subprocess.run(
        [str(binary), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _format_paths(paths: list[Path]) -> None:
    fmt = shutil.which("btrc-format")
    cmd = (
        [fmt, "write", *[str(p) for p in paths]]
        if fmt
        else [
            sys.executable,
            "-m",
            "src.devex.formatter",
            "write",
            *[str(p) for p in paths],
        ]
    )
    res = subprocess.run(
        cmd, cwd=REPO, env=_repo_python_env(), capture_output=True, text=True, check=False, timeout=TOOL_TIMEOUT
    )
    assert res.returncode == 0, f"btrc-format write failed:\n{res.stdout}\n{res.stderr}"


def _create_sample_workspace(root: Path) -> Path:
    """Create a realistic multi-package BTRC workspace for end-to-end tests."""
    _write_text(
        root / "btrc.toml",
        """# Sample multi-package BTRC workspace manifest
manifest-version = 1

[package]
name = "sample_workspace"
exports = []

[dependencies]
sample_core = { path = "packages/core" }
sample_app = { path = "packages/app" }

[workspace]
members = ["packages/*"]
build_dir = "build"

[defaults]
strict_imports = true
module_units = false
jobs = "auto"
target = "host"

[bin.cli-alpha]
entry = "packages/app/src/AlphaMain.btrc"
module_units = false

[bin.cli-beta]
entry = "packages/app/src/BetaMain.btrc"
module_units = false
args = ["--default-tag"]
bundle_name = "SampleBeta"
bundle_id = "dev.sample.beta"
bundle_icon = "assets/AppIcon.icns"

[tests.unit]
glob = "tests/unit/Test*.btrc"
module_units = false
sanitizers = ["asan", "ubsan"]

[tests.smoke-runner]
run = "cli-beta"
args = ["--smoke"]
env = { SMOKE_MODE = "1", SMOKE_LABEL = "runner-ok" }
timeout_seconds = 30

[checks]
format = true
pure_btrc = true
pure_roots = ["packages", "tests"]
pure_allow_paths = ["tests/support/"]
layers = { core = [], app = ["core"] }

[task.say-hi]
description = "Print a greeting from task runner"
cmd = ["/bin/sh", "-c", "printf 'hello-from-task\\n'"]
""",
    )

    # Package 1: packages/core
    _write_text(
        root / "packages" / "core" / "btrc.toml",
        """manifest-version = 1

[package]
name = "sample_core"
exports = ["MathOps"]
""",
    )
    _write_text(
        root / "packages" / "core" / "src" / "MathOps.btrc",
        """//! Pure math helpers; comments like #include <stdio.h> and malloc(8) are ignored.

class MathOps {
\tclass int add(int a, int b) { return a + b; }

\tclass string docHint() { return "strings with extern, int*, malloc(1), and -> are safe"; }
}
""",
    )

    # Package 2: packages/app (depends on sample_core)
    _write_text(
        root / "packages" / "app" / "btrc.toml",
        """manifest-version = 1

[package]
name = "sample_app"
exports = ["AlphaMain", "BetaMain"]

[dependencies]
sample_core = { path = "../core" }
""",
    )
    _write_text(
        root / "packages" / "app" / "src" / "AlphaMain.btrc",
        """import Library.System.Terminal.Console;
import sample_core.MathOps;

int main() {
\tint sum = MathOps.add(20, 22);
\tConsole.log(f"alpha:{sum}");
\treturn sum == 42 ? 0 : 1;
}
""",
    )
    _write_text(
        root / "packages" / "app" / "src" / "BetaMain.btrc",
        """import Library.System.Platform;
import Library.System.Terminal.Console;
import sample_core.MathOps;

int main(Vector<string> args) {
\tstring mode = Environment.get("SMOKE_MODE", "0");
\tstring label = Environment.get("SMOKE_LABEL", "none");
\tConsole.log(f"beta:{MathOps.add(3, 4)} mode={mode} label={label} args={args.join(",")}");
\treturn 0;
}
""",
    )

    # Tests package
    _write_text(
        root / "tests" / "btrc.toml",
        """manifest-version = 1

[package]
name = "sample_tests"
exports = []

[dependencies]
sample_core = { path = "../packages/core" }
sample_app = { path = "../packages/app" }
""",
    )
    _write_text(
        root / "tests" / "unit" / "TestMath.btrc",
        """import sample_core.MathOps;

int main() {
\tif (MathOps.add(10, 5) != 15) { return 1; }
\tif (MathOps.docHint().isEmpty()) { return 1; }
\treturn 0;
}
""",
    )
    _write_text(
        root / "tests" / "unit" / "TestStrings.btrc",
        """int main() {
\tstring joined = ["btrc", "build"].join("-");
\treturn joined == "btrc-build" ? 0 : 1;
}
""",
    )
    # Allowed raw-C fixture under pure_allow_paths = ["tests/support/"]
    _write_text(
        root / "tests" / "support" / "AllowedShim.btrc",
        """// Allowed by pure_allow_paths so PureChecker skips raw-C rules here.
int main() {
\t// Intentional raw pointer syntax only in allow-listed support path:
\tvoid* allowed = null;
\treturn allowed == null ? 0 : 1;
}
""",
    )

    _format_paths([root / "packages", root / "tests"])
    return root


class TestBuildCliCompilationAndHygiene:
    def test_compiles_with_zero_wall_wextra_warnings_and_help(
        self, btrc_build_compile_result: tuple[Path, subprocess.CompletedProcess[str]]
    ) -> None:
        binary, link = btrc_build_compile_result
        assert "warning:" not in link.stderr.lower(), f"Unexpected C warnings:\n{link.stderr}"
        assert "warning:" not in link.stdout.lower(), f"Unexpected C warnings:\n{link.stdout}"

        res = _run_cli(binary, ["--help"], cwd=REPO)
        assert res.returncode == 0, res.stderr
        for subcmd in ("build", "test", "check", "run", "task", "clean", "list"):
            assert subcmd in res.stdout

    def test_devex_build_passes_format_check(self) -> None:
        fmt = shutil.which("btrc-format")
        cmd = (
            [fmt, "check", str(BUILD_PKG_DIR)]
            if fmt
            else [
                sys.executable,
                "-m",
                "src.devex.formatter",
                "check",
                str(BUILD_PKG_DIR),
            ]
        )
        res = subprocess.run(
            cmd, cwd=REPO, env=_repo_python_env(), capture_output=True, text=True, check=False, timeout=TOOL_TIMEOUT
        )
        assert res.returncode == 0, f"btrc-format check failed:\n{res.stdout}\n{res.stderr}"

    def test_devex_build_passes_its_own_pure_check(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        proto_manifest = tmp_path / "self-check.toml"
        _write_text(
            proto_manifest,
            """manifest-version = 1

[checks]
format = false
pure_btrc = true
pure_roots = ["src/devex/build"]
""",
        )
        res = _run_cli(
            btrc_build_bin,
            ["--manifest", str(proto_manifest), "--dir", str(REPO), "check", "--pure"],
            cwd=REPO,
        )
        assert res.returncode == 0, f"Self pure-BTRC check failed:\n{res.stdout}\n{res.stderr}"
        assert "PASSED" in res.stdout


class TestManifestParsingAndDiagnostics:
    def test_list_parses_full_extended_manifest(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = _create_sample_workspace(tmp_path / "ws")
        res = _run_cli(btrc_build_bin, ["list"], cwd=ws)
        assert res.returncode == 0, f"list failed:\n{res.stdout}\n{res.stderr}"
        assert "package:   sample_workspace" in res.stdout
        assert "build_dir: build" in res.stdout
        assert "members:   packages/*" in res.stdout
        assert "cli-alpha" in res.stdout
        assert "cli-beta" in res.stdout
        assert "bundle=SampleBeta" in res.stdout
        assert "unit" in res.stdout
        assert "sanitizers=address,undefined" in res.stdout
        assert "smoke-runner" in res.stdout
        assert "run=cli-beta" in res.stdout
        assert "layers:    core, app" in res.stdout
        assert "say-hi" in res.stdout

    @pytest.mark.parametrize(
        ("toml_body", "expected_fragment"),
        [
            ('[workspace]\nbuild_dir = "build"\n', "manifest-version"),
            ("manifest-version = 2\n", "unsupported manifest-version"),
            ("manifest-version = 1\n[bogus]\nx = 1\n", "unexpected key 'bogus'"),
            ("manifest-version = 1\n[workspace]\nunknown_opt = true\n", "unexpected key 'unknown_opt'"),
            ("manifest-version = 1\n[bin.app]\nmodule_units = true\n", "required key 'entry'"),
            ('manifest-version = 1\n[bin.app]\nentry = "../outside.btrc"\n', "must not escape"),
            ("manifest-version = 1\n[tests.empty]\ntimeout_seconds = 10\n", "either 'glob' or 'run'"),
            (
                'manifest-version = 1\n[bin.a]\nentry = "a.btrc"\n[tests.both]\nglob = "t/*.btrc"\nrun = "a"\n',
                "cannot declare both 'glob' and 'run'",
            ),
            ('manifest-version = 1\n[tests.badrun]\nrun = "missing-bin"\n', "unknown binary 'missing-bin'"),
            (
                'manifest-version = 1\n[tests.badsan]\nglob = "t/*.btrc"\nsanitizers = ["bogus"]\n',
                "unsupported sanitizer 'bogus'",
            ),
            ('manifest-version = 1\n[defaults]\njobs = "fast"\n', 'expected "auto" or a positive integer'),
            ("manifest-version = 1\n[defaults]\njobs = 0\n", "jobs must be between 1 and 64"),
            ('manifest-version = 1\n[defaults]\ntarget = "mars-mips"\n', "unsupported target 'mars-mips'"),
            ("manifest-version = 1\n[task.empty]\ncmd = []\n", "must not be empty"),
            ("manifest-version = 1\n[checks]\nmax_class_loc = -1\n", "expected a non-negative integer"),
            ("manifest-version = 1\n[checks]\nwarn_class_loc = -5\n", "expected a non-negative integer"),
            ("manifest-version = 1\n[bin.broken\n", "expected ']'"),
        ],
    )
    def test_invalid_manifest_diagnostics(
        self, btrc_build_bin: Path, tmp_path: Path, toml_body: str, expected_fragment: str
    ) -> None:
        manifest = tmp_path / "btrc.toml"
        _write_text(manifest, toml_body)
        res = _run_cli(btrc_build_bin, ["--manifest", str(manifest), "list"], cwd=tmp_path)
        assert res.returncode != 0, f"Expected failure for invalid manifest:\n{toml_body}\nstdout:\n{res.stdout}"
        assert expected_fragment in res.stderr, f"Expected {expected_fragment!r} in stderr:\n{res.stderr}"

    def test_unknown_flags_and_commands_rejected(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = _create_sample_workspace(tmp_path / "ws")
        bad_cmd = _run_cli(btrc_build_bin, ["deploy"], cwd=ws)
        assert bad_cmd.returncode == 2
        assert "unknown command" in bad_cmd.stderr

        bad_flag = _run_cli(btrc_build_bin, ["build", "--not-a-flag"], cwd=ws)
        assert bad_flag.returncode == 2
        assert "unknown option" in bad_flag.stderr

    def test_dry_run_plans_flags_sanitizers_and_leaves_disk_clean(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = _create_sample_workspace(tmp_path / "ws")
        build_dir = ws / "build"
        assert not build_dir.exists()

        dev_res = _run_cli(btrc_build_bin, ["build", "--dry-run", "--target", "linux-x86_64", "--jobs", "2"], cwd=ws)
        assert dev_res.returncode == 0, dev_res.stderr
        assert "[dry-run] compile cli-alpha:" in dev_res.stdout
        assert "[dry-run] compile cli-beta:" in dev_res.stdout
        assert "--target linux-x86_64" in dev_res.stdout
        # Development builds compile at -O0 -g and hot units at -O1.
        assert "--optimization 0 --debug-info --hot-optimization 1 --workspace-path " in dev_res.stdout
        assert "--hot-path" not in dev_res.stdout
        assert not build_dir.exists()

        rel_res = _run_cli(btrc_build_bin, ["build", "cli-alpha", "--release", "--dry-run"], cwd=ws)
        assert rel_res.returncode == 0, rel_res.stderr
        assert "--optimization 2" in rel_res.stdout
        assert "--debug-info" not in rel_res.stdout
        assert "--hot-optimization" not in rel_res.stdout

        san_res = _run_cli(btrc_build_bin, ["build", "cli-alpha", "--sanitize", "--dry-run"], cwd=ws)
        assert san_res.returncode == 0, san_res.stderr
        assert "-fsanitize=address,undefined" in san_res.stdout
        assert "-fno-sanitize-recover=all" in san_res.stdout
        if platform.system() == "Darwin" and Path("/usr/bin/clang").is_file():
            assert "--cc /usr/bin/clang" in san_res.stdout
            assert "unset:SDKROOT" in san_res.stdout

        run_res = _run_cli(btrc_build_bin, ["run", "cli-beta", "--dry-run", "--", "--extra", "val"], cwd=ws)
        assert run_res.returncode == 0, run_res.stderr
        assert "[dry-run] run cli-beta:" in run_res.stdout
        assert "--default-tag --extra val" in run_res.stdout
        assert not build_dir.exists()

        manifest = ws / "btrc.toml"
        manifest.write_text(manifest.read_text(encoding="utf-8") + '\n[build]\noptimize = ["nope"]\n', encoding="utf-8")
        unknown_res = _run_cli(btrc_build_bin, ["build", "--dry-run"], cwd=ws)
        assert unknown_res.returncode == 1
        assert "[build].optimize names no package 'nope'" in unknown_res.stderr


class TestEndToEndMultiPackageWorkspace:
    def test_e2e_build_test_check_run_task_clean(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = _create_sample_workspace(tmp_path / "e2e-ws")

        # 1. Parallel build of 2 binaries (--jobs 2) + 0700 state dir verification.
        build_res = _run_cli(btrc_build_bin, ["build", "--jobs", "2"], cwd=ws)
        assert build_res.returncode == 0, f"build failed:\n{build_res.stdout}\n{build_res.stderr}"
        assert "Built cli-alpha in " in build_res.stdout
        assert "Built cli-beta in " in build_res.stdout
        assert "Total: 2/2 targets built in " in build_res.stdout

        alpha_bin = ws / "build" / "bin" / "cli-alpha"
        beta_bin = ws / "build" / "bin" / "cli-beta"
        assert alpha_bin.is_file()
        assert beta_bin.is_file()

        state_dir = ws / "build" / "btrc-state"
        assert state_dir.is_dir()
        if os.name != "nt":
            assert stat.S_IMODE(state_dir.stat().st_mode) == 0o700

        alpha_out = subprocess.run([str(alpha_bin)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT)
        assert alpha_out.stdout.strip() == "alpha:42"

        # 2. `run` with default args + `--` passthrough args (including `--help`-like flags).
        run_res = _run_cli(btrc_build_bin, ["run", "cli-beta", "--no-build", "--", "--user-flag", "abc"], cwd=ws)
        assert run_res.returncode == 0, f"run failed:\n{run_res.stdout}\n{run_res.stderr}"
        assert "beta:7 mode=0 label=none args=--default-tag,--user-flag,abc" in run_res.stdout

        # 3. Run all test suites (glob unit suite with ASan+UBSan + runner smoke suite).
        test_res = _run_cli(btrc_build_bin, ["test", "--jobs", "2"], cwd=ws)
        assert test_res.returncode == 0, f"test failed:\n{test_res.stdout}\n{test_res.stderr}"
        assert "PASS unit/TestMath" in test_res.stdout
        assert "PASS unit/TestStrings" in test_res.stdout
        assert "PASS smoke-runner/cli-beta" in test_res.stdout
        assert "Tests PASSED: 3/3 passed" in test_res.stdout

        # 4. `--filter` narrows glob suite cleanly.
        filtered = _run_cli(btrc_build_bin, ["test", "unit", "--filter", "Math"], cwd=ws)
        assert filtered.returncode == 0, f"filtered test failed:\n{filtered.stdout}\n{filtered.stderr}"
        assert "PASS unit/TestMath" in filtered.stdout
        assert "TestStrings" not in filtered.stdout
        assert "Tests PASSED: 1/1 passed" in filtered.stdout

        # 5. Full `check` (pure + layers + format) passes cleanly.
        check_ok = _run_cli(btrc_build_bin, ["check"], cwd=ws)
        assert check_ok.returncode == 0, f"check failed:\n{check_ok.stdout}\n{check_ok.stderr}"
        assert "Pure-BTRC & layering check PASSED" in check_ok.stdout
        assert "Format check PASSED" in check_ok.stdout

        # 6. `task` executes custom workspace task.
        task_res = _run_cli(btrc_build_bin, ["task", "say-hi"], cwd=ws)
        assert task_res.returncode == 0, f"task failed:\n{task_res.stdout}\n{task_res.stderr}"
        assert "hello-from-task" in task_res.stdout

        # 7. Synthetic pure-BTRC C leakage violation is caught with exact file:line!
        bad_c_file = ws / "packages" / "core" / "src" / "BadC.btrc"
        _write_text(
            bad_c_file,
            """#include <stdlib.h>
extern "C" void rawFn();
int main() {
\tint* p = (int*)malloc(4);
\tfree(p);
\treturn p->val;
}
""",
        )
        pure_fail = _run_cli(btrc_build_bin, ["check", "--pure"], cwd=ws)
        assert pure_fail.returncode != 0
        assert "BadC.btrc:1:" in pure_fail.stderr
        assert "#include" in pure_fail.stderr
        assert "extern" in pure_fail.stderr
        assert "malloc(" in pure_fail.stderr
        assert "int*" in pure_fail.stderr
        assert "->" in pure_fail.stderr
        bad_c_file.unlink()

        # 8. Synthetic package-layering violation (core importing app) is caught!
        bad_layer_file = ws / "packages" / "core" / "src" / "LayerLeak.btrc"
        _write_text(
            bad_layer_file,
            """import sample_app.AlphaMain;

class LayerLeak {}
""",
        )
        layer_fail = _run_cli(btrc_build_bin, ["check", "--layers"], cwd=ws)
        assert layer_fail.returncode != 0
        assert "LayerLeak.btrc:1:" in layer_fail.stderr
        assert "'core' may not import 'app'" in layer_fail.stderr
        bad_layer_file.unlink()

        # 9. `clean` removes `build/` and `clean --all` also removes `.btrc-cache`.
        member_cache = ws / "packages" / "core" / ".btrc-cache"
        member_cache.mkdir(parents=True)
        (member_cache / "entry.tmp").write_text("cached", encoding="utf-8")

        clean_res = _run_cli(btrc_build_bin, ["clean"], cwd=ws)
        assert clean_res.returncode == 0, clean_res.stderr
        assert not (ws / "build").exists()
        assert member_cache.exists()

        (ws / "build").mkdir()
        clean_all = _run_cli(btrc_build_bin, ["clean", "--all"], cwd=ws)
        assert clean_all.returncode == 0, clean_all.stderr
        assert not (ws / "build").exists()
        assert not member_cache.exists()


class TestBtrdawPrototypeManifest:
    def test_btrdaw_prototype_list_dry_run_and_check(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        """Validate a prototype manifest matching `btrdaw`'s exact workspace schema."""
        proto = tmp_path / "btrdaw-proto"
        _write_text(
            proto / "btrc.toml",
            """manifest-version = 1

[workspace]
members = ["packages/*", "plugins/*"]
build_dir = "build"

[defaults]
strict_imports = true
module_units = true
jobs = "auto"
target = "host"

[build]
optimize = ["engine", "btrdaw_plugin_sdk"]

[bin.btrdaw-plugin-host]
entry = "packages/plugin-host/src/PluginHostWorkerMain.btrc"
module_units = false

[bin.btrdaw-relay]
entry = "packages/collab/src/RelayMain.btrc"
module_units = false

[bin.btrdaw-engine]
entry = "packages/engine/src/EngineMain.btrc"
module_units = false

[bin.btrdaw-mcp]
entry = "packages/mcp/src/Main.btrc"
module_units = false

[bin.btrdaw-ui]
entry = "packages/ui/src/Main.btrc"
module_units = true
args = []
bundle_name = "BTRDAW"
bundle_id = "dev.btrdaw.app"
bundle_icon = "assets/AppIcon.icns"
bundle_helpers = ["btrdaw-plugin-host", "btrdaw-relay"]

[tests.unit]
glob = "tests/unit/Test*.btrc"
module_units = false
sanitizers = ["asan", "ubsan"]
depends_on = ["btrdaw-plugin-host"]
unset_env = ["DISPLAY", "WAYLAND_DISPLAY"]

[tests.qa-ui]
run = "btrdaw-ui"
args = ["--qa-suite", "build/qa-report.json"]
env = { BTRC_GUI_BACKGROUND = "1", BTRC_UI_WATCHDOG_FAIL = "1" }
timeout_seconds = 180

[checks]
format = true
pure_btrc = true
pure_roots = ["packages", "plugins", "tests", "tools"]
pure_allow_paths = ["tests/support/"]
forbid_tokens = ["juce::", "JUCE"]
headless_layers = ["plugin-sdk", "plugin-host", "engine", "collab", "mcp"]
layers = { plugin-sdk = [], plugin-host = ["plugin-sdk"], engine = ["plugin-sdk"], collab = ["engine", "plugin-sdk"], mcp = ["engine", "collab", "plugin-host", "plugin-sdk"], ui = ["mcp", "plugin-sdk"] }

[task.clean-cache]
description = "Remove build artifacts"
cmd = ["rm", "-rf", "build"]
""",
        )

        # Populate matching minimal package tree for self-contained check verification.
        pkg_specs = [
            ("plugin-sdk", "btrdaw_plugin_sdk", "Sdk.btrc", "class Sdk {}\n"),
            (
                "plugin-host",
                "btrdaw_plugin_host",
                "PluginHostWorkerMain.btrc",
                "import btrdaw_plugin_sdk.Sdk;\nint main() { return 0; }\n",
            ),
            ("engine", "btrdaw_engine", "EngineMain.btrc", "import btrdaw_plugin_sdk.Sdk;\nint main() { return 0; }\n"),
            (
                "collab",
                "btrdaw_collab",
                "RelayMain.btrc",
                "import btrdaw_engine.EngineMain;\nint main() { return 0; }\n",
            ),
            (
                "mcp",
                "btrdaw_mcp",
                "Main.btrc",
                "import btrdaw_collab.RelayMain;\nimport btrdaw_engine.EngineMain;\nint main() { return 0; }\n",
            ),
            ("ui", "btrdaw_ui", "Main.btrc", "import btrdaw_mcp.Main;\nint main() { return 0; }\n"),
        ]
        for folder, pkg_name, file_name, code in pkg_specs:
            _write_text(
                proto / "packages" / folder / "btrc.toml",
                f'manifest-version = 1\n\n[package]\nname = "{pkg_name}"\nexports = []\n',
            )
            _write_text(proto / "packages" / folder / "src" / file_name, code)

        list_res = _run_cli(btrc_build_bin, ["list"], cwd=proto)
        assert list_res.returncode == 0, list_res.stderr
        assert "Binaries (5)" in list_res.stdout
        assert "btrdaw-ui" in list_res.stdout
        assert "bundle=BTRDAW" in list_res.stdout
        assert "qa-ui" in list_res.stdout
        assert "clean-cache" in list_res.stdout

        dry_res = _run_cli(btrc_build_bin, ["build", "btrdaw-ui", "--dry-run", "--jobs", "4"], cwd=proto)
        assert dry_res.returncode == 0, dry_res.stderr
        assert "--module-units --jobs 4" in dry_res.stdout
        # [build].optimize names packages by directory or by [package].name.
        real_proto = proto.resolve()
        for hot in ("engine", "plugin-sdk"):
            assert f"--hot-path {real_proto / 'packages' / hot}" in dry_res.stdout or (
                f"--hot-path {proto / 'packages' / hot}" in dry_res.stdout
            ), dry_res.stdout
        assert dry_res.stdout.count("--hot-path") == 2

        # The plan takes every job; the compiler's forked workers stop at eight.
        wide_res = _run_cli(btrc_build_bin, ["build", "btrdaw-ui", "--dry-run", "--jobs", "16"], cwd=proto)
        assert wide_res.returncode == 0, wide_res.stderr
        assert "--module-units --jobs 8 " in wide_res.stdout
        assert "--jobs 16" in wide_res.stdout

        check_res = _run_cli(btrc_build_bin, ["check", "--pure", "--layers"], cwd=proto)
        assert check_res.returncode == 0, f"btrdaw prototype check failed:\n{check_res.stdout}\n{check_res.stderr}"
        assert "Pure-BTRC & layering check PASSED (6 files" in check_res.stdout

        # Verify headless UI import prohibition and UI->engine bypass prohibition.
        _write_text(
            proto / "packages" / "engine" / "src" / "UiLeak.btrc",
            "import Library.UI.Native;\nclass UiLeak {}\n",
        )
        _write_text(
            proto / "packages" / "ui" / "src" / "Bypass.btrc",
            "import btrdaw_engine.EngineMain;\nclass Bypass {}\n",
        )
        fail_res = _run_cli(btrc_build_bin, ["check", "--layers"], cwd=proto)
        assert fail_res.returncode != 0
        assert "forbidden UI import in headless layer 'engine'" in fail_res.stderr
        assert "'ui' may not import 'engine'" in fail_res.stderr


def _make_class_source(class_name: str, total_lines: int, *, leading_lines: int = 0) -> str:
    """Generate a valid BTRC class spanning exactly `total_lines` lines."""
    assert total_lines >= 4
    lines = ["// leading comment" for _ in range(leading_lines)]
    lines.append(f"class {class_name} {{")
    # Include a string with '}' and a nested static `class` method to verify accurate brace/keyword tracking.
    lines.append('\tclass string tricky() { return "} class Fake { }"; }')
    filler_count = total_lines - 3
    for i in range(filler_count):
        lines.append(f"\tpublic int field{i} = {i}; // }}")
    lines.append("}")
    return "\n".join(lines) + "\n"


class TestClassLocGovernance:
    def _init_loc_workspace(self, root: Path, extra_checks: str = "") -> Path:
        _write_text(
            root / "btrc.toml",
            f"""manifest-version = 1

[checks]
format = false
pure_btrc = true
pure_roots = ["src"]
{extra_checks}
""",
        )
        return root

    def test_class_at_or_below_500_loc_has_zero_warnings_and_errors(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = self._init_loc_workspace(tmp_path / "loc-ok")
        _write_text(ws / "src" / "Compact.btrc", _make_class_source("Compact", 500))
        res = _run_cli(btrc_build_bin, ["check"], cwd=ws)
        assert res.returncode == 0, f"Unexpected failure:\n{res.stdout}\n{res.stderr}"
        assert "REVIEW:" not in res.stdout
        assert "REVIEW:" not in res.stderr
        assert "Review flags" not in res.stdout
        assert "PASSED" in res.stdout

    def test_class_between_501_and_2000_loc_emits_review_flag_and_exits_zero(
        self, btrc_build_bin: Path, tmp_path: Path
    ) -> None:
        ws = self._init_loc_workspace(tmp_path / "loc-warn")
        _write_text(ws / "src" / "Borderline.btrc", _make_class_source("Borderline", 501, leading_lines=2))
        _write_text(ws / "src" / "MaxAllowed.btrc", _make_class_source("MaxAllowed", 2000))

        # Default check emits REVIEW flags and exits 0.
        res = _run_cli(btrc_build_bin, ["check"], cwd=ws)
        assert res.returncode == 0, f"Review warnings should not fail default check:\n{res.stdout}\n{res.stderr}"
        assert "Review flags (classes > 500 LOC):" in res.stdout
        assert "REVIEW: src/Borderline.btrc:3: class Borderline is 501 LOC (warn_class_loc = 500)" in res.stdout
        assert "REVIEW: src/MaxAllowed.btrc:1: class MaxAllowed is 2000 LOC (warn_class_loc = 500)" in res.stdout

        # --strict-warnings promotes review flags to a non-zero exit code.
        strict = _run_cli(btrc_build_bin, ["check", "--strict-warnings"], cwd=ws)
        assert strict.returncode != 0
        assert "--strict-warnings" in strict.stderr

    def test_class_over_2000_loc_hard_fails_with_nonzero_exit(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = self._init_loc_workspace(tmp_path / "loc-fail")
        _write_text(ws / "src" / "Monolith.btrc", _make_class_source("Monolith", 2001, leading_lines=4))

        res = _run_cli(btrc_build_bin, ["check"], cwd=ws)
        assert res.returncode != 0
        assert "src/Monolith.btrc:5: class Monolith is 2001 LOC (max_class_loc = 2000)" in res.stderr
        assert "REVIEW: src/Monolith.btrc:5:" not in res.stdout

    def test_class_loc_allow_paths_grandfathers_legacy_files(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = self._init_loc_workspace(
            tmp_path / "loc-allow",
            extra_checks='class_loc_allow_paths = ["src/legacy/", "src/Grandfathered.btrc"]',
        )
        _write_text(ws / "src" / "legacy" / "OldGiant.btrc", _make_class_source("OldGiant", 2100))
        _write_text(ws / "src" / "Grandfathered.btrc", _make_class_source("Grandfathered", 750))
        _write_text(ws / "src" / "Clean.btrc", _make_class_source("Clean", 120))

        ok = _run_cli(btrc_build_bin, ["check"], cwd=ws)
        assert ok.returncode == 0, f"Grandfathered paths should pass:\n{ok.stdout}\n{ok.stderr}"
        assert "REVIEW:" not in ok.stdout
        assert "OldGiant" not in ok.stderr
        assert "Grandfathered" not in ok.stdout

        # A non-grandfathered oversized class in the same workspace still hard-fails.
        _write_text(ws / "src" / "NewGiant.btrc", _make_class_source("NewGiant", 2050))
        fail = _run_cli(btrc_build_bin, ["check", "--class-loc"], cwd=ws)
        assert fail.returncode != 0
        assert "src/NewGiant.btrc:1: class NewGiant is 2050 LOC (max_class_loc = 2000)" in fail.stderr
        assert "OldGiant" not in fail.stderr

    def test_enum_class_ignored_and_zero_thresholds_disable_rule(self, btrc_build_bin: Path, tmp_path: Path) -> None:
        ws = self._init_loc_workspace(tmp_path / "loc-enum")
        enum_lines = ["enum class LargeSum {"] + [f"\tVariant{i}," for i in range(600)] + ["}"]
        _write_text(ws / "src" / "LargeSum.btrc", "\n".join(enum_lines) + "\n")
        res = _run_cli(btrc_build_bin, ["check", "--class-loc"], cwd=ws)
        assert res.returncode == 0, f"enum class should not trigger class LOC rule:\n{res.stdout}\n{res.stderr}"
        assert "REVIEW:" not in res.stdout

        disabled_ws = self._init_loc_workspace(
            tmp_path / "loc-disabled",
            extra_checks="max_class_loc = 0\nwarn_class_loc = 0",
        )
        _write_text(disabled_ws / "src" / "Giant.btrc", _make_class_source("Giant", 2200))
        list_res = _run_cli(btrc_build_bin, ["list"], cwd=disabled_ws)
        assert list_res.returncode == 0
        assert "class_loc: disabled" in list_res.stdout
        ok = _run_cli(btrc_build_bin, ["check"], cwd=disabled_ws)
        assert ok.returncode == 0, f"Zero thresholds should disable class LOC rule:\n{ok.stdout}\n{ok.stderr}"
        assert "REVIEW:" not in ok.stdout
