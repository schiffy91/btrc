"""Library.UI.Declarative reads its theme tokens from Library.UI.Theme, and the preview audit rejects hard-coded colours."""

import json
import subprocess
from pathlib import Path

from tests.unit.python.test_adaptive_ui_toml_presets import _compile_and_link_host, _repo_env
from tests.unit.python.test_adaptive_ui_toml_presets import preview_bin as preview_bin
from tests.unit.python.test_adaptive_ui_toml_presets import preview_build as preview_build

ROOT = Path(__file__).resolve().parents[3]
PROBE = ROOT / "tests/native/gui/theme/ThemeDeclarative.btrc"

COLORED = """schema = 1

[window]
title = "Colours"
theme = "studio-light"

[theme]
primary = "#ff2d55"

[layout]
preset = "grid"
columns = { compact = 1, regular = 2 }

[slots.cell]
title = "Cell"
tint = "#ff3b30"
"""


def test_declarative_tokens_come_from_the_theme_package(tmp_path: Path) -> None:
    executable = _compile_and_link_host(PROBE.read_text(), tmp_path, "ThemeDeclarative")
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout == "PASS: declarative tokens come from Library.UI.Theme\n"


def test_preview_audit_fails_a_hard_coded_colour(preview_bin: Path, tmp_path: Path) -> None:
    document = tmp_path / "colours.ui.toml"
    document.write_text(COLORED, encoding="utf-8")
    finding = f"{document}:16: slots.cell.tint: hard-coded colour '#ff3b30'; name a semantic token such as accent.primary, or add one to [theme.tokens]"

    human = subprocess.run(
        [str(preview_bin), str(document), "--audit"],
        cwd=ROOT,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert human.returncode != 0, human.stdout
    assert "btrc-ui-preview [FAIL]" in human.stdout
    assert f"  [FAIL] {finding}\n" in human.stdout

    machine = subprocess.run(
        [str(preview_bin), str(document), "--audit", "--json"],
        cwd=ROOT,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    payload = json.loads(machine.stdout)
    assert payload["passed"] is False
    assert payload["theme"] == "studio-light"
    assert payload["colorFindings"] == [finding]

    document.write_text(COLORED.replace('tint = "#ff3b30"\n', ""), encoding="utf-8")
    clean = subprocess.run(
        [str(preview_bin), str(document), "--audit", "--json"],
        cwd=ROOT,
        env=_repo_env(),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert json.loads(clean.stdout)["colorFindings"] == []
