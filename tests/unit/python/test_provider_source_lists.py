"""No test lists a native provider's C files by hand.

A probe or fixture that links a provider without a BTRC program takes its
files from the link plan through ``tests.harness.native.ProviderSources``.
A list of its own goes stale the first time one provider file calls into
another, which broke the Android, Windows and Wayland probes in turn.

``KNOWN`` counts the names each older test still spells out, some of them
only to read a file. It may shrink and never grow, and no other test may
name a provider's C file.
"""

import re
import subprocess
from pathlib import Path

from tests.harness.toolchains import TOOL_TIMEOUT

ROOT = Path(__file__).resolve().parents[3]
NATIVE = ROOT / "src/stdlib/UI/Native"
LITERAL = re.compile(r"""["']([\w./-]*?([\w-]+\.(?:c|cpp|m|mm)))["']""")
JOINED = re.compile(r"""(?i)provider\w*\s*/\s*f["'][^"'\n]*\.(?:c|cpp|m|mm)["']""")

KNOWN = {
    "tests/unit/btrc/test_native_header_descriptions.py": 1,
    "tests/unit/python/native_ui_shell_fixtures.py": 2,
    "tests/unit/python/test_canvas2d_raster.py": 2,
    "tests/unit/python/test_continuous_gestures_and_responsive.py": 10,
    "tests/unit/python/test_first_party_wayland_window.py": 1,
    "tests/unit/python/test_gpu_fused_pipeline_safety.py": 1,
    "tests/unit/python/test_gpu_webgpu_driver.py": 2,
    "tests/unit/python/test_linux_dmabuf_receiver.py": 1,
    "tests/unit/python/test_native_gui_runtime.py": 1,
    "tests/unit/python/test_native_ui2_macos_controls.py": 1,
    "tests/unit/python/test_native_ui2_macos_select_capture.py": 1,
    "tests/unit/python/test_native_ui_conformance_android.py": 6,
    "tests/unit/python/test_native_ui_material_macos.py": 1,
    "tests/unit/python/test_native_ui_shell_windows.py": 2,
    "tests/unit/python/test_native_ui_web_sineater.py": 5,
    "tests/unit/python/test_qualification_bundle.py": 1,
    "tests/unit/python/test_shim_toolkit.py": 10,
    "tests/unit/python/test_stdlib_dependencies.py": 6,
    "tests/unit/python/test_stdlib_platform_gaps_runtime.py": 6,
    "tests/unit/python/test_ui_drawn_compile.py": 7,
    "tests/unit/python/test_ui_surface_gui.py": 1,
    "tests/unit/python/test_ui_text_input_gui.py": 1,
    "tests/unit/python/test_ui_web_accessibility.py": 1,
    "tests/unit/python/test_wasm32_web_target.py": 5,
    "tests/unit/python/test_wave_f2_displaylink_and_primitives.py": 5,
    "tests/unit/python/test_wave_g2_ui_parity.py": 22,
    "tests/unit/python/test_wave_h_cross_platform_primitives.py": 1,
    "tests/unit/python/test_wayland_keyboard_layout.py": 1,
    "tests/unit/python/test_wayland_labels.py": 4,
    "tests/unit/python/test_wayland_public_text_field.py": 1,
    "tests/unit/python/test_wayland_unicode_text.py": 6,
    "tests/unit/python/test_web_frame_and_canvas_views.py": 7,
}


def _provider_files() -> set[str]:
    return {path.name for path in NATIVE.rglob("*") if path.suffix in (".c", ".cpp", ".m", ".mm")}


def _named(text: str, provider: set[str]) -> int:
    return sum(1 for match in LITERAL.finditer(text) if match.group(2) in provider) + len(JOINED.findall(text))


def test_no_test_lists_provider_sources_by_hand() -> None:
    provider = _provider_files()
    tracked = subprocess.run(
        ["git", "ls-files", "tests/*.py"], cwd=ROOT, capture_output=True, text=True, check=True, timeout=TOOL_TIMEOUT
    ).stdout.split()
    counts = {
        relative: count
        for relative in tracked
        if relative != "tests/unit/python/test_provider_source_lists.py"
        and (count := _named((ROOT / relative).read_text(encoding="utf-8", errors="replace"), provider))
    }
    grown = {relative: count for relative, count in counts.items() if count > KNOWN.get(relative, 0)}
    assert not grown, "take provider sources from tests.harness.native.ProviderSources, not a list: " + ", ".join(
        f"{relative} names {count}" for relative, count in sorted(grown.items())
    )
