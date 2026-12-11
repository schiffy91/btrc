"""Self-hosted runtime type/object provider reachability contracts."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.btrc.selfhost_snippet_harness import compile_source

REPO = Path(__file__).resolve().parents[3]
SELFHOST = REPO / "src/compiler/btrc"
TYPE_CASES = (
    ("Mutex", "__btrc_mutex_val_t"),
    ("Thread", "__btrc_thread_t"),
)
EXTERN_MUTEX_SOURCE = "extern Mutex<int> acquire(); int main(){ Mutex<int> value = acquire(); return 0; }"


def _strict_compile(source: Path, output: Path, compiler: str) -> None:
    compiled = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pthread",
            "-c",
            str(source),
            "-o",
            str(output),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert compiled.returncode == 0, compiled.stderr


def _strict_build_and_run(source: Path, output: Path, compiler: str) -> str:
    compiled = subprocess.run(
        [
            compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pthread",
            str(source),
            "-o",
            str(output),
            "-lm",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert compiled.returncode == 0, compiled.stderr
    executed = subprocess.run(
        [str(output)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert executed.returncode == 0, executed.stderr
    return executed.stdout


def test_runtime_catalog_owns_generated_provider_indexes() -> None:
    catalog = (SELFHOST / "ir/runtime/Catalog.btrc").read_text()
    references = (SELFHOST / "ir/runtime/References.btrc").read_text()

    assert "private Map<string, string> typeProviders;" in catalog
    assert "private Map<string, string> objectProviders;" in catalog
    assert "row.providedTypes" in catalog
    assert "row.providedObjects" in catalog
    assert "helperProvidingType" in catalog
    assert "helperProvidingObject" in catalog
    assert "runtime type '%s' is provided by both" in catalog
    assert "runtime object '%s' is provided by both" in catalog

    assert "self.catalog.helperProvidingType(identifier)" in references
    assert "self.catalog.helperProvidingObject(name)" in references
    # collectNode walks the IR with `cur` and binds a native payload once.
    assert "self.collectTypeProviderReferences(((IRDeclarationPayload)cur.payload).cType, used);" in references
    assert "self.collectTypeProviderReferences(((IRConversionPayload)cur.payload).targetType, used);" in references
    assert "var nat = (IRNativePayload)cur.payload;" in references
    assert "self.collectTypeProviderReferences(nat.targetType, used);" in references
    assert "self.collectTypeProviderReferences(parameters.get(index).cType, used);" in references
    assert "if (cur.kind == IRK_VAR) {\n\t\t\t\tself.collectObjectProviderReference(cur.name, used);" in references
    assert "typeUsesArcCallbackAbi" not in references
    assert 'used.put("__btrc_arc_callback_types", true)' not in references


def test_enum_value_irvar_roots_only_surviving_object_provider(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    model = json.dumps(str(SELFHOST / "ir/Model.btrc"))
    generated = json.dumps(str(SELFHOST / "generated/runtime/Catalog.btrc"))
    catalog = json.dumps(str(SELFHOST / "ir/runtime/Catalog.btrc"))
    references = json.dumps(str(SELFHOST / "ir/runtime/References.btrc"))
    source = f"""
        import Library.Core.Collections.Map;
        import Library.Core.Collections.Vector;
        import {model};
        import {generated};
        import {catalog};
        import {references};

        int main() {{
            Vector<GeneratedRuntimeHelperRow> rows = [];
            Vector<string> empty = [];
            Vector<string> liveObjects = ["live_runtime_object"];
            Vector<string> deadObjects = ["dead_runtime_object"];
            rows.push(GeneratedRuntimeHelperRow(
                "test", "live_provider", empty, empty, empty,
                empty, liveObjects, false, "unknown", empty));
            rows.push(GeneratedRuntimeHelperRow(
                "test", "dead_provider", empty, empty, empty,
                empty, deadObjects, false, "unknown", empty));

            IRModule module = IRModule();
            IREnumDef live = IREnumDef("Live");
            live.values.push(IREnumValue(
                "LIVE", IRNode.variable("live_runtime_object")));
            IREnumDef dead = IREnumDef("Dead");
            dead.values.push(IREnumValue(
                "DEAD", IRNode.variable("dead_runtime_object")));
            module.enumDefs.push(live);
            module.enumDefs.push(dead);
            module.enumDefs.pop();

            RuntimeHelperCatalog providers = RuntimeHelperCatalog(rows);
            Map<string, bool> roots =
                RuntimeReferenceCollector(providers).requiredBy(module);
            if (!roots.has("live_provider")) {{ return 1; }}
            if (roots.has("dead_provider")) {{ return 2; }}
            return 0;
        }}
    """
    result, emitted = compile_source(
        semantic_btrcc,
        tmp_path,
        source,
        no_stdlib=False,
    )
    assert result.returncode == 0, result.stderr

    for compiler in HOST_C_COMPILERS:
        _strict_build_and_run(
            emitted,
            tmp_path / f"enum-provider-{Path(compiler).name}",
            compiler,
        )


def test_runtime_identifier_scan_excludes_quoted_and_commented_names(semantic_btrcc, tmp_path):
    references = json.dumps(str(SELFHOST / "ir/runtime/References.btrc"))
    cases = (
        ("first /* hidden */ second // ignored\nlast", ("first", "second", "last")),
        ('"escaped \\" hidden" after \'x\' end', ("after", "end")),
        ("a 7suffix a_7 _lead a", ("a", "a_7", "_lead")),
        ('before "unterminated\\', ("before",)),
        ("before 'unterminated", ("before",)),
        ("before /* unterminated", ("before",)),
        ("before // trailing", ("before",)),
        ("/", ()),
        ("", ()),
    )
    checks = []
    for text, names in cases:
        assertions = "\n".join(f"assert(found.has({json.dumps(name)}));" for name in names)
        checks.append(f"""{{
            Map<string, bool> found = {{}};
            RuntimeReferenceCollector.collectIdentifiers({json.dumps(text)}, found);
            assert(found.length == {len(names)});
            {assertions}
        }}""")
    source = f"""
        import Library.Core.Collections.Map;
        import {references};
        int main() {{
            {"".join(checks)}
            Map<string, bool> candidates = {{"keep": true, "hidden": true}};
            Map<string, bool> selected = {{"prior": true}};
            RuntimeReferenceCollector.collectIdentifiers(
                "keep discard /* hidden */", selected, candidates);
            assert(selected.length == 2 && selected.has("keep") && selected.has("prior"));
            return 0;
        }}
    """
    result, emitted = compile_source(semantic_btrcc, tmp_path, source, no_stdlib=False)
    assert result.returncode == 0, result.stderr
    for compiler in HOST_C_COMPILERS:
        _strict_build_and_run(emitted, tmp_path / f"identifier-scan-{Path(compiler).name}", compiler)


@pytest.mark.parametrize(("base", "c_type"), TYPE_CASES)
def test_live_type_only_sizeof_retains_catalog_provider(
    semantic_btrcc: Path,
    tmp_path: Path,
    base: str,
    c_type: str,
) -> None:
    result, generated = compile_source(
        semantic_btrcc,
        tmp_path,
        f"int main() {{ return (int)sizeof({base}<int>); }}",
    )
    assert result.returncode == 0, result.stderr
    emitted = generated.read_text()
    assert f"}} {c_type};" in emitted

    for compiler in HOST_C_COMPILERS:
        _strict_compile(
            generated,
            tmp_path / f"live-{base.lower()}-{Path(compiler).name}.o",
            compiler,
        )


@pytest.mark.parametrize(("base", "c_type"), TYPE_CASES)
def test_dead_type_only_sizeof_does_not_pin_catalog_provider(
    semantic_btrcc: Path,
    tmp_path: Path,
    base: str,
    c_type: str,
) -> None:
    result, generated = compile_source(
        semantic_btrcc,
        tmp_path,
        f"int dead() {{ return (int)sizeof({base}<int>); }} int main() {{ return 0; }}",
    )
    assert result.returncode == 0, result.stderr
    emitted = generated.read_text()
    assert f"}} {c_type};" not in emitted

    for compiler in HOST_C_COMPILERS:
        _strict_compile(
            generated,
            tmp_path / f"dead-{base.lower()}-{Path(compiler).name}.o",
            compiler,
        )


def test_live_runtime_object_reference_retains_catalog_provider(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    result, generated = compile_source(
        semantic_btrcc,
        tmp_path,
        EXTERN_MUTEX_SOURCE,
    )
    assert result.returncode == 0, result.stderr
    emitted = generated.read_text()
    assert "static const __btrc_arc_type __btrc_mutex_arc_descriptor" in emitted
    assert "&__btrc_mutex_arc_descriptor" in emitted

    for compiler in HOST_C_COMPILERS:
        _strict_compile(
            generated,
            tmp_path / f"live-object-{Path(compiler).name}.o",
            compiler,
        )


def test_dead_runtime_object_reference_does_not_pin_catalog_provider(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    result, generated = compile_source(
        semantic_btrcc,
        tmp_path,
        "extern Mutex<int> acquire(); int dead(){ Mutex<int> value = acquire(); return 0; } int main(){ return 0; }",
    )
    assert result.returncode == 0, result.stderr
    emitted = generated.read_text()
    assert "static const __btrc_arc_type __btrc_mutex_arc_descriptor" not in emitted
    assert "&__btrc_mutex_arc_descriptor" not in emitted

    for compiler in HOST_C_COMPILERS:
        _strict_compile(
            generated,
            tmp_path / f"dead-object-{Path(compiler).name}.o",
            compiler,
        )


def test_generated_runtime_metadata_and_sources_match_manifest(semantic_btrcc, tmp_path):
    from src.compiler.codegen.runtime import RuntimeManifest

    generated = json.dumps(str(SELFHOST / "generated/runtime/Catalog.btrc"))
    catalog = json.dumps(str(SELFHOST / "ir/runtime/Catalog.btrc"))
    source = f"""
        import Library.Core.Collections.Vector;
        import {generated};
        import {catalog};
        #include <assert.h>
        #include <stdio.h>

        void writeValues(Vector<string>? values) {{
            if (values == null) {{ printf("-1\\n"); return; }}
            printf("%d\\n", values.length);
            for value in values {{ printf("%s\\n", value); }}
        }}
        int main() {{
            var data = GeneratedRuntimeCatalogData();
            var providers = RuntimeHelperCatalog(data.rows, data.intrinsicEffects);
            for row in data.rows {{
                printf("%s\\n", row.name);
                writeValues(row.dependencies); writeValues(row.headers);
                writeValues(row.providedTypes); writeValues(row.providedObjects);
                writeValues(providers.dependencies(row.name));
                var headers = providers.headers(row.name);
                writeValues(headers);
                int length = headers.length;
                headers.push("private-copy");
                assert(providers.headers(row.name).length == length);
                printf("%s\\n", providers.source(row.name));
            }}
            return 0;
        }}
    """
    result, emitted = compile_source(semantic_btrcc, tmp_path, source, no_stdlib=False)
    assert result.returncode == 0, result.stderr
    executable = tmp_path / "runtime-metadata"
    actual = _strict_build_and_run(emitted, executable, HOST_C_COMPILERS[0])
    expected = []
    for row in RuntimeManifest.load(REPO / "src/runtime/core/manifest.toml").helpers_for("btrc"):
        expected.append(row.name)
        for values in (row.dependencies, row.headers, row.provided_types, row.provided_objects):
            expected.append(str(len(values) if values else -1))
            expected.extend(values)
        for values in (row.dependencies, row.headers):
            expected.append(str(len(values)))
            expected.extend(values)
        expected.append(row.source)
    assert actual == "\n".join(expected) + "\n"
