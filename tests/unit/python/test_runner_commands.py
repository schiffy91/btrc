import errno
import platform
from types import SimpleNamespace

import pytest

from tests.harness import runner
from tests.harness import skips as capabilities
from tests.harness.toolchains import ProcessLimits


@pytest.mark.parametrize("standard", ("-std=c11", "-std=gnu11"))
def test_corpus_command_preserves_configured_cflags_once(
    standard: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = [standard, "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-O3"]
    monkeypatch.setattr(runner, "BTRC_CC", ["clang"])
    monkeypatch.setattr(runner, "BTRC_CFLAGS", configured)
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        runner.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="Apple clang version 18.0.0"),
    )

    command = runner._gcc_flags("int main(void) { return 0; }", "/tmp/program.c", "/tmp/program")

    assert [argument for argument in command if argument.startswith("-std=")] == [standard]
    for flag in configured:
        assert command.count(flag) == 1


def test_loopback_listener_probe_reports_permission_denial(monkeypatch: pytest.MonkeyPatch) -> None:
    class DeniedSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def bind(self, _address):
            raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(capabilities.socket, "socket", lambda *_args: DeniedSocket())

    assert capabilities.loopback_listener_error() == (
        "IPv4 loopback listeners are unavailable: bind failed: Operation not permitted (errno 1)"
    )


def test_loopback_listener_probe_reports_listen_denial(monkeypatch: pytest.MonkeyPatch) -> None:
    class ListenDeniedSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def bind(self, _address):
            pass

        def listen(self, _backlog):
            raise PermissionError(errno.EACCES, "Permission denied")

    monkeypatch.setattr(capabilities.socket, "socket", lambda *_args: ListenDeniedSocket())

    assert capabilities.loopback_listener_error() == (
        "IPv4 loopback listeners are unavailable: listen failed: Permission denied (errno 13)"
    )


def test_only_declared_listener_tests_run_the_loopback_probe(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listener = tmp_path / "listener.btrc"
    listener.write_text("// BTRC_TEST_REQUIRES: loopback-listener\nint main() { return 0; }\n")
    socketpair_only = tmp_path / "socketpair.btrc"
    socketpair_only.write_text("int main() { socketpair(0, 0, 0, null); return 0; }\n")
    probes = 0

    def unavailable():
        nonlocal probes
        probes += 1
        return "IPv4 loopback listeners are unavailable"

    monkeypatch.setattr(runner, "loopback_listener_error", unavailable)

    runner._require_test_capabilities(socketpair_only)
    with pytest.raises(pytest.skip.Exception, match="loopback listeners are unavailable"):
        runner._require_test_capabilities(listener)
    assert probes == 1


def test_runtime_capability_check_runs_after_successful_c_compilation(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "listener.btrc"
    source.write_text("// BTRC_TEST_REQUIRES: loopback-listener\nint main() { return 0; }\n")
    subprocess_calls = []

    def run(command, **_kwargs):
        subprocess_calls.append(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(runner, "_gcc_flags", lambda *_args: ["cc", "program.c"])
    monkeypatch.setattr(runner.subprocess, "run", run)
    monkeypatch.setattr(
        runner,
        "_require_test_capabilities",
        lambda _path: pytest.skip("IPv4 loopback listeners are unavailable"),
    )

    with pytest.raises(pytest.skip.Exception, match="loopback listeners are unavailable"):
        runner._compile_run_check("int main(void) { return 0; }", str(source), source.name)

    assert subprocess_calls == [["cc", "program.c"]]


@pytest.mark.parametrize("raw", ("", "0", "-1", "nan", "inf", "not-a-number"))
def test_transpile_timeout_rejects_non_positive_or_non_finite_values(raw: str) -> None:
    with pytest.raises(ValueError, match="BTRC_TEST_TRANSPILE_TIMEOUT must be a positive number"):
        ProcessLimits.positive_seconds(raw, name="BTRC_TEST_TRANSPILE_TIMEOUT", default=300.0)


def test_transpile_timeout_uses_default_and_accepts_fractional_seconds() -> None:
    assert ProcessLimits.positive_seconds(None, name="timeout", default=300.0) == 300.0
    assert ProcessLimits.positive_seconds("12.5", name="timeout", default=300.0) == 12.5


def test_selfhost_transpile_uses_configured_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    observed = {}

    def run(command, **kwargs):
        observed["command"] = command
        observed["timeout"] = kwargs["timeout"]
        assert not kwargs.get("text")
        return SimpleNamespace(returncode=0, stdout=b"int main(void) { return 0; }\r\n", stderr=b"")

    monkeypatch.setattr(runner, "BTRC_TRANSPILE_TIMEOUT", 432.5)
    monkeypatch.setattr(runner.subprocess, "run", run)

    output = runner._transpile_btrc("/tmp/btrcc", "/tmp/program.btrc")

    assert output == "int main(void) { return 0; }\r\n"
    assert observed == {
        "command": ["/tmp/btrcc", "/tmp/program.btrc"],
        "timeout": 432.5,
    }


def test_python_corpus_runner_uses_the_strict_import_default(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    program = tmp_path / "program.btrc"
    program.write_text("int main() { return 0; }\n")
    observed = {}

    class CapturingCompiler:
        def compile(self, _source, source_path, options):
            observed["options"] = options
            observed["source_path"] = source_path
            raise RuntimeError("captured before compiling")

    monkeypatch.setattr(runner, "_PYTHON_COMPILER", CapturingCompiler())

    with pytest.raises(RuntimeError, match="captured before compiling"):
        runner._transpile_python(str(program), program.name)

    assert observed["options"].strict_imports is True
    assert observed["options"].use_cache is False
    assert observed["source_path"] == str(program)


@pytest.mark.parametrize(
    ("operating_system", "expected"),
    [
        ("linux", "spirv,ptx"),
        ("windows", "dxbc,spirv,ptx"),
        ("macos", "auto"),
        ("ios", "auto"),
        ("android", "auto"),
    ],
)
def test_corpus_gpu_target_embeds_ptx_beside_spirv_on_linux_and_windows(operating_system: str, expected: str) -> None:
    assert runner.runnable_gpu_target(operating_system) == expected


def test_selfhost_transpile_forwards_explicit_gpu_target(monkeypatch: pytest.MonkeyPatch) -> None:
    observed = {}

    def run(command, **kwargs):
        observed["command"] = command
        return SimpleNamespace(returncode=0, stdout=b"int main(void) { return 0; }\n", stderr=b"")

    monkeypatch.setattr(runner.subprocess, "run", run)

    output, _ = runner.CorpusTranspiler.selfhost("/tmp/btrcc", "/tmp/program.btrc", gpu_target="spirv,ptx")

    assert output.startswith("int main")
    assert observed["command"] == ["/tmp/btrcc", "--gpu-target", "spirv,ptx", "/tmp/program.btrc"]
