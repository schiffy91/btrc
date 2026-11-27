"""A compiler data root whose GUI package also exports its native providers.

Products import ``Library.GUI`` and the portable contracts; the GUI manifest
exports no provider module beyond the AppKit seam ``Library.Tray`` uses. The
providers' own conformance fixtures still assert native state through their
modules: on macOS the action queue, view capture, the GPU surface and AppKit
readback through ``IMacOSView``; on Linux the provider's own event queue and a
``ShimNodeView`` whose shutdown stalls. They compile against this copy of
``src/``, which differs only in that manifest's export list. Shared semantic and numeric owners are also exposed solely for these
white-box fixtures.

``python -m tests.harness.gui_provider_root <root> <compiler arguments>`` runs the
Python compiler's CLI against such a root, as ``BTRC_HOME`` does for btrcc.
"""

import shutil
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class GUIProviderRoot:
    """Build and use the white-box data root for native provider fixtures."""

    PROVIDERS = ("MacOS", "Shim")

    @classmethod
    def create(cls, root: Path) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        shutil.copytree(REPO / "src/language", root / "language")
        shutil.copytree(REPO / "src/stdlib", root / "stdlib")
        shutil.copytree(REPO / "src/runtime", root / "runtime")
        manifest = root / "stdlib/UI/Native/btrc.toml"
        text = manifest.read_text(encoding="utf-8")
        exported = set(tomllib.loads(text)["package"]["exports"])
        # The providers stay private: fixtures reach them through GUI and WebView.
        provider = [
            f"{platform}.{path.stem}"
            for platform in cls.PROVIDERS
            for path in sorted((root / "stdlib/UI/Native" / platform).glob("*.btrc"))
            if path.stem not in ("GUIProvider", "WebViewProvider") and f"{platform}.{path.stem}" not in exported
        ]
        # White-box fixtures inspect these private owners.
        for name in (
            "ControlEvents",
            "ControlEventQueue",
            "ActionMailbox",
            "SliderValue",
            "SliderInteraction",
            "ApplicationPublisher",
            "ApplicationScheduler",
            "ApplicationNativeWake",
        ):
            if name not in exported:
                provider.append(name)
        assert text.count("exports = [") == 1, "the GUI manifest declares one export list"
        manifest.write_text(
            text.replace("exports = [", "exports = [" + "".join(f'"{name}", ' for name in provider)), encoding="utf-8"
        )
        for rel, extra in (
            ("stdlib/Media/Image/btrc.toml", ("Apple.AppleEncodedImageDecoder",)),
            ("stdlib/Media/Audio/btrc.toml", ("MacOS.MacOSAudioDevice",)),
        ):
            extra_manifest = root / rel
            extra_text = extra_manifest.read_text(encoding="utf-8")
            extra_exported = set(tomllib.loads(extra_text)["package"]["exports"])
            missing = [name for name in extra if name not in extra_exported]
            if missing:
                extra_manifest.write_text(
                    extra_text.replace("exports = [", "exports = [" + "".join(f'"{name}", ' for name in missing), 1),
                    encoding="utf-8",
                )
        return root

    @classmethod
    def compile(cls, arguments: list[str]) -> int:
        """Run the Python compiler CLI with ``arguments[0]`` as its data root."""

        from src.compiler.python.frontend import sources

        sources._DEFAULT_STDLIB_DIRECTORY = str(Path(arguments[0]) / "stdlib")
        from src.compiler.python.main import main

        sys.argv = [sys.argv[0], *arguments[1:]]
        return main()


if __name__ == "__main__":
    sys.exit(GUIProviderRoot.compile(sys.argv[1:]))
