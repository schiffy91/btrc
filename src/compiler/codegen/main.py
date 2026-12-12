"""Process entry point for deterministic compiler source generation."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

from . import GeneratedSourceError
from .ast import AstCatalogGenerator, NativeAbiCatalogGenerator
from .builtins import BuiltinCatalogGenerator
from .gpu import GpuCatalogGenerator, GpuManifest
from .hosted_abi import HostedAbiCatalogGenerator, HostedAbiManifest, HostedAbiPlatformSection, TargetManifest
from .intrinsic_effects import IntrinsicEffectManifest
from .native_headers import NativeHeaderDescriptionSet
from .runtime import RuntimeCatalogGenerator, RuntimeManifest
from .stdlib_symbols import StdlibSymbolIndexGenerator
from .textmate import TextMateGrammarGenerator
from .verification import (
    BoundaryCheckReport,
    BoundaryManifest,
    CompilerBoundaryVerifier,
    CompilerVerificationError,
    GeneratedSourceSet,
)
from .vocabulary import InfixOperatorGenerator


class CompilerCodegenCommand:
    """Load shared specifications and publish or verify generated sources."""

    def __init__(self, repository_root: Path):
        self._repository_root = repository_root

    def run(self, argv: list[str]) -> int:
        parser = argparse.ArgumentParser(prog="compiler-codegen")
        parser.add_argument(
            "operation",
            choices=(
                "generate",
                "check",
                "dump-ast",
                "verify-lexer",
                "boundary-capture",
                "boundary-check",
                "fold-platform",
                "native-headers",
                "native-headers-check",
            ),
        )
        parser.add_argument("source", nargs="?")
        parser.add_argument("--manifest", type=Path)
        parser.add_argument("--candidate", type=Path)
        parser.add_argument("--revision")
        parser.add_argument("--require-observed", action="store_true")
        parser.add_argument(
            "--report",
            type=Path,
            help="boundary-check: write which records this host checked (btrc.boundary-check/1 JSON)",
        )
        parser.add_argument(
            "--selfhost-compiler",
            type=Path,
            help="boundary-check: the tree's self-hosted compiler, already built by the reference compiler, "
            "to run instead of building BtrccMain again",
        )
        parser.add_argument(
            "--fragment",
            type=Path,
            action="append",
            default=[],
            help="fold-platform: a complete [[platform_targets]] row the hosted-platform extractor wrote (repeatable)",
        )
        parser.add_argument(
            "--remove",
            action="append",
            default=[],
            metavar="TARGET",
            help="fold-platform: take a target row out of the spec (repeatable)",
        )
        parser.add_argument(
            "--family",
            action="append",
            default=[],
            metavar="TARGET=FAMILY",
            help="fold-platform: place a target row in a family, or in none with TARGET= (repeatable)",
        )
        parser.add_argument(
            "--parent",
            action="append",
            default=[],
            metavar="FAMILY=PARENT",
            help="fold-platform: place a family under a parent, or under none with FAMILY=; "
            "adds a family the spec lacks (repeatable)",
        )
        arguments = parser.parse_args(argv)
        if arguments.report is not None and arguments.operation != "boundary-check":
            parser.error(f"{arguments.operation} does not accept --report")
        placements: dict[str, dict[str, str | None]] = {}
        for option in ("fragment", "remove", "family", "parent"):
            values = getattr(arguments, option)
            if values and arguments.operation != "fold-platform":
                parser.error(f"{arguments.operation} does not accept --{option}")
            if option in ("fragment", "remove"):
                continue
            placements[option] = {}
            for value in values:
                name, separator, above = value.partition("=")
                if not separator or not name or name in placements[option]:
                    parser.error(f"--{option} {value}: expected one NAME=NAME per name, or NAME= for none")
                placements[option][name] = above or None
        if arguments.selfhost_compiler is not None and (
            arguments.operation != "boundary-check" or arguments.candidate is not None
        ):
            parser.error("--selfhost-compiler belongs to a boundary-check that captures its candidate")
        try:
            verifier = CompilerBoundaryVerifier(self._repository_root)
            if arguments.operation == "dump-ast":
                if arguments.source is None:
                    parser.error("dump-ast requires SOURCE")
                sys.stdout.buffer.write(verifier.canonical_ast(Path(arguments.source)))
                return 0
            if arguments.operation == "verify-lexer":
                if arguments.source is not None:
                    parser.error("verify-lexer does not accept SOURCE")
                return verifier.verify_lexer()
            if arguments.operation in {"boundary-capture", "boundary-check"}:
                if arguments.source is not None:
                    parser.error(f"{arguments.operation} does not accept SOURCE")
                manifest = verifier.boundary_manifest(arguments.manifest)
                if arguments.operation == "boundary-capture":
                    if arguments.require_observed:
                        parser.error("boundary-capture does not accept --require-observed")
                    report = verifier.capture_boundary_candidate(
                        manifest,
                        arguments.candidate,
                        revision=arguments.revision,
                    )
                    print(
                        f"captured {report.record_count} boundary records "
                        f"({report.byte_count} bytes) from {report.revision} at {report.candidate_root}"
                    )
                    return 0
                if arguments.revision is not None:
                    parser.error("boundary-check does not accept --revision")
                if arguments.candidate is None:
                    verifier.capture_boundary_candidate(
                        manifest, force_observed=False, selfhost_compiler=arguments.selfhost_compiler
                    )
                report = verifier.check_boundary_candidate(
                    manifest,
                    arguments.candidate,
                    require_observed=arguments.require_observed,
                )
                print(f"checked {report.checked_records} frozen boundary records")
                for capability in report.skipped_capabilities:
                    print(f"skipped incompatible observed capability: {capability}")
                unchecked = len(manifest.records) - report.checked_records
                print(f"unchecked {unchecked} of {len(manifest.records)} frozen boundary records on this host")
                if arguments.report is not None:
                    self._write_boundary_report(arguments.report, manifest, report)
                return 0
            if arguments.manifest is not None or arguments.candidate is not None:
                parser.error(f"{arguments.operation} does not accept boundary paths")
            if arguments.revision is not None or arguments.require_observed:
                parser.error(f"{arguments.operation} does not accept boundary gate options")
            if arguments.source is not None:
                parser.error(f"{arguments.operation} does not accept SOURCE")
            if arguments.operation in {"native-headers", "native-headers-check"}:
                return self._native_headers(arguments.operation == "native-headers")
            if arguments.operation == "fold-platform":
                self._fold_platform(
                    arguments.fragment, placements["family"], placements["parent"], tuple(arguments.remove)
                )
                return 0
            sources = self._sources()
            if arguments.operation == "generate":
                sources.publish(self._repository_root)
            else:
                sources.check(self._repository_root)
        except (CompilerVerificationError, GeneratedSourceError, ValueError) as error:
            sys.stderr.write(f"compiler-codegen: {error}\n")
            return 1
        return 0

    def _native_headers(self, write: bool) -> int:
        """Write or check each stdlib package's btrc.headers (src/compiler/codegen/native_headers.py)."""
        reader = os.environ.get("BTRC_NATIVE_HEADER_READER") or None
        descriptions = NativeHeaderDescriptionSet(self._repository_root)
        if write:
            if reader is None:
                sys.stderr.write("compiler-codegen: native-headers needs BTRC_NATIVE_HEADER_READER\n")
                return 1
            for path in descriptions.generate(reader):
                print(f"wrote {os.path.relpath(path, self._repository_root)}")
            return 0
        problems = descriptions.check(reader)
        for problem in problems:
            sys.stderr.write(f"compiler-codegen: {problem}\n")
        if problems:
            sys.stderr.write("compiler-codegen: run `make native-headers` with a header reader\n")
        return 1 if problems else 0

    def _fold_platform(
        self,
        fragments: list[Path],
        families: dict[str, str | None],
        parents: dict[str, str | None],
        removed: tuple[str, ...],
    ) -> None:
        """Merge extractor fragments into the hosted spec and rewrite its availability section canonically.

        docs/design/hosted-abi-families.md, "Landing an extraction". The folded
        spec replaces the checked-in one only after the generator's own loaders
        accept it, so a refusal of any kind leaves the spec as it was. Run
        ``generate`` afterwards to render it.
        """

        spec = self._repository_root / "src/language/hosted_abi.toml"
        staged = spec.with_name(f".{spec.name}.partial")
        try:
            texts = tuple(path.read_text(encoding="utf-8") for path in (spec, *fragments))
            folded_text = HostedAbiPlatformSection(texts[0]).folded(texts[1:], families, parents, removed)
            staged.write_text(folded_text, encoding="utf-8")
            runtime = RuntimeManifest.load(self._repository_root / "src/runtime/core/manifest.toml")
            folded = HostedAbiManifest.load(staged, runtime)
            TargetManifest.load(self._repository_root / "src/language/targets.toml", folded)
        except (OSError, UnicodeDecodeError, ValueError) as error:
            staged.unlink(missing_ok=True)
            raise GeneratedSourceError(f"fold-platform left the hosted spec as it was: {error}") from error
        staged.replace(spec)
        names = ", ".join(family.family for family in folded.platform_families) or "none"
        print(f"folded {len(folded.platform_targets)} target rows into the families {names}")

    @staticmethod
    def _write_boundary_report(path: Path, manifest: BoundaryManifest, report: BoundaryCheckReport) -> None:
        """Record every frozen boundary record and whether this host checked it.

        The count checked inside the dev shell is lower than outside it, because
        observed-behavior capabilities whose recorded compiler output differs on
        this host are skipped as incompatible. The qualification report renders
        that delta from this file.
        """

        skipped = {tuple(reversed(item.split("@", 1))) for item in report.skipped_capabilities}
        records = [
            {
                "id": record.id,
                "fixture": record.fixture,
                "capability": record.capability,
                "checked": (record.fixture, record.capability) not in skipped,
            }
            for record in manifest.records
        ]
        document = {
            "schema": "btrc.boundary-check/1",
            "created_at": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
            "total_records": len(records),
            "checked_records": report.checked_records,
            "skipped_capabilities": list(report.skipped_capabilities),
            "records": records,
        }
        if sum(1 for record in records if record["checked"]) != report.checked_records:
            raise CompilerVerificationError("boundary report disagrees with the records the check counted")
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = path.with_name(f".{path.name}.partial")
        staged.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")
        staged.replace(path)

    def _sources(self) -> GeneratedSourceSet:
        runtime = RuntimeManifest.load(self._repository_root / "src/runtime/core/manifest.toml")
        intrinsic_effects = IntrinsicEffectManifest.load(self._repository_root / "src/language/intrinsic_effects.toml")
        hosted_abi = HostedAbiManifest.load(
            self._repository_root / "src/language/hosted_abi.toml",
            runtime,
        )
        targets = TargetManifest.load(self._repository_root / "src/language/targets.toml", hosted_abi)
        gpu = GpuManifest.load(self._repository_root / "src/language/gpu.toml")
        return GeneratedSourceSet(
            (
                *AstCatalogGenerator(self._repository_root).artifacts(),
                *InfixOperatorGenerator(self._repository_root).artifacts(),
                *NativeAbiCatalogGenerator(self._repository_root).artifacts(),
                *RuntimeCatalogGenerator(runtime, intrinsic_effects).artifacts(),
                *HostedAbiCatalogGenerator(hosted_abi, targets).artifacts(),
                *GpuCatalogGenerator(gpu).artifacts(),
                *BuiltinCatalogGenerator(self._repository_root, targets).artifacts(),
                *StdlibSymbolIndexGenerator(self._repository_root, targets).artifacts(),
                *TextMateGrammarGenerator(self._repository_root).artifacts(),
            )
        )


if __name__ == "__main__":
    raise SystemExit(CompilerCodegenCommand(Path(__file__).resolve().parents[3]).run(sys.argv[1:]))
