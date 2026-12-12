"""Shared steps for tests that run the Web provider, renamed DomHost, on a desktop host."""

from __future__ import annotations

import re
from pathlib import Path

_PAGE_ONLY_PROVIDERS = re.compile(
    r'\[\[package\.providers\]\]\nmodule = "(?:AccessibilityBridge|TextInputBridge|MaterialView)"\n'
    r'implementation = "DomHost\.[^"]+"\nos = \["web", "macos", "linux", "windows"\]\n'
)


def keep_host_services(ui_native: Path, manifest: str) -> str:
    """Leave accessibility, text input and materials to the desktop host.

    The page's ARIA mirror, textarea and CSS backdrop need a browser, so the DOM
    host application stops pumping the first two, and the page's providers for
    all three are dropped. Call it on the manifest text after the web-only
    providers are widened to the desktop hosts; it returns the new text.
    """

    application = ui_native / "DomHost/WebApplication.btrc"
    source = application.read_text(encoding="utf-8")
    for line in (
        "import Library.UI.Native.DomHost.WebAccessibilityProvider;\n",
        "import Library.UI.Native.DomHost.WebTextInputProvider;\n",
        "\t\tWebAccessibilityHost.pump();\n",
        "\t\tWebTextInputHost.pump();\n",
    ):
        assert line in source, line
        source = source.replace(line, "", 1)
    application.write_text(source, encoding="utf-8")

    manifest = manifest.replace("Web/WebAccessibility", "DomHost/WebAccessibility")
    manifest, removed = _PAGE_ONLY_PROVIDERS.subn("", manifest)
    assert removed == 3, removed
    return manifest
