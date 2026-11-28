"""Canonical hosted-ABI model, provenance, and namespace contracts."""

import copy
import os
import re
import shutil
import subprocess
import tomllib
import types
from dataclasses import fields, replace
from pathlib import Path

import pytest

from src.compiler.codegen.hosted_abi import (
    HostedAbiCatalogGenerator,
    HostedAbiManifest,
    HostedAbiManifestError,
    TargetManifest,
    TargetRowSpec,
    TargetUnion,
)
from src.compiler.codegen.runtime import RuntimeManifest
from src.compiler.python.abi import generated as generated_abi
from src.compiler.python.abi.declarations import (
    CONSUME,
    DEALLOC_FREE,
    MUTATE,
    READ,
    RETURN_ALIAS,
    RETURN_FRESH,
    VALUE,
    AbiType,
    HostedFunction,
)
from src.compiler.python.abi.hosted import HOSTED_ABI, TargetRepository, TargetSelectionError
from src.compiler.python.analyzer.analyzer import SemanticAnalyzer
from src.compiler.python.analyzer.types import CIntegerWidths
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.pipeline import CompilationPipeline
from src.compiler.python.application.results import CompilerOptions
from src.compiler.python.frontend.packages import PackageTarget
from src.compiler.python.frontend.sources import (
    CompilerStdlibSource,
    ConditionalEnvironment,
    SourceConditionals,
    SourceMacroRules,
    StdlibRepository,
)
from src.compiler.python.frontend.stage import FrontendStage
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from src.compiler.python.syntax.ast.generated import FunctionDecl, TypedefDecl
from tests.harness.c_toolchains import host_c_compiler
from tests.harness.process_limits import C_COMPILE_TIMEOUT, RUN_TIMEOUT, TRANSPILE_TIMEOUT

SOURCE_ROOT = Path(__file__).resolve().parents[3] / "src"
REPOSITORY_ROOT = SOURCE_ROOT.parent
INT = AbiType("int")
VOID_PTR = AbiType("void", 1)
HOSTED_FUNCTIONS = HOSTED_ABI.functions
HOSTED_TYPE_NAMES = HOSTED_ABI.types
HOSTED_TYPEDEF_NAMES = HOSTED_ABI.typedefs
HOSTED_NATIVE_FUNCTIONS = {name: HOSTED_ABI.functions[name] for name in HOSTED_ABI.native_names}
SOURCE_RUNTIME_HELPERS = RuntimeHelperCatalog().source_visible_names
hosted_function = HOSTED_ABI.function
hosted_macro_reference_requires_semantic_call = HOSTED_ABI.macro_reference_requires_semantic_call
hosted_return_alias_parameter = HOSTED_ABI.return_alias_parameter
hosted_return_deallocator = HOSTED_ABI.return_deallocator
hosted_return_effect = HOSTED_ABI.return_effect
hosted_source_helper_adopts_raw_string = HOSTED_ABI.source_helper_adopts_raw_string
abi_type = AbiType


def _analyze(source: str):
    program = Parser(Lexer(source, "<hosted-abi>").tokenize()).parse()
    return SemanticAnalyzer().analyze(program)


def test_registry_model_rejects_incoherent_effects() -> None:
    with pytest.raises(ValueError, match="effects must match"):
        HostedFunction(INT, (INT,), ())
    with pytest.raises(ValueError, match="unknown parameter effect"):
        HostedFunction(INT, (INT,), ("invented",))
    with pytest.raises(ValueError, match="requires exactly one alias"):
        HostedFunction(VOID_PTR, (VOID_PTR,), (READ,), return_effect=RETURN_ALIAS)
    with pytest.raises(ValueError, match="pointer parameter"):
        HostedFunction(
            VOID_PTR,
            (INT,),
            (READ,),
            return_effect=RETURN_ALIAS,
            return_alias_parameter=0,
        )
    with pytest.raises(ValueError, match="cannot consume a scalar"):
        HostedFunction(INT, (INT,), (CONSUME,), raw_lifetime=True)
    with pytest.raises(ValueError, match="requires a pointer result"):
        HostedFunction(INT, (), (), return_effect=RETURN_FRESH)


def test_registry_entries_obey_model_invariants() -> None:
    assert HOSTED_FUNCTIONS
    for spec in HOSTED_FUNCTIONS.values():
        if spec.parameters is not None:
            assert len(spec.parameters) == len(spec.effects)
        if spec.return_effect == RETURN_ALIAS:
            assert spec.return_alias_parameter is not None
        if spec.raw_lifetime:
            assert spec.effects.count(CONSUME) == 1


def test_exact_posix_effects_and_aliases_are_not_opaque() -> None:
    fchmod = hosted_function("fchmod")
    getcwd = hosted_function("getcwd")
    read = hosted_function("read")
    realpath = hosted_function("realpath")
    assert fchmod is not None and fchmod.result == INT
    assert fchmod.parameters == (INT, abi_type("mode_t"))
    assert fchmod.effects == (VALUE, VALUE)
    assert getcwd is not None and getcwd.effects == (MUTATE, VALUE)
    assert hosted_return_alias_parameter("getcwd") == 0
    assert hosted_return_effect("getcwd", alias_argument_is_null=True) == RETURN_FRESH
    assert hosted_return_deallocator("getcwd", alias_argument_is_null=True) == DEALLOC_FREE
    assert read is not None and read.effects == (VALUE, MUTATE, VALUE)
    assert realpath is not None and realpath.effects == (READ, MUTATE)
    assert hosted_return_alias_parameter("realpath") == 1


def test_qsort_and_bsearch_have_exact_nonescaping_callback_abis() -> None:
    callback = abi_type(
        "CFunction",
        generic_args=(
            abi_type("int"),
            abi_type("void", 1, True),
            abi_type("void", 1, True),
        ),
    )
    qsort = hosted_function("qsort")
    bsearch = hosted_function("bsearch")

    assert qsort is not None
    assert qsort.parameters == (VOID_PTR, abi_type("size_t"), abi_type("size_t"), callback)
    assert qsort.effects == (MUTATE, VALUE, VALUE, VALUE)
    assert qsort.callback_lifetimes == (None, None, None, "during_call")

    assert bsearch is not None
    assert bsearch.parameters == (
        abi_type("void", 1, True),
        abi_type("void", 1, True),
        abi_type("size_t"),
        abi_type("size_t"),
        callback,
    )
    assert bsearch.callback_lifetimes[-1] == "during_call"
    assert hosted_return_alias_parameter("bsearch") == 1


def test_stored_callback_lifetime_is_explicit_and_cannot_be_marked_realtime_safe() -> None:
    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    manifest = HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)
    qsort = next(function for function in manifest.functions if function.name == "qsort")
    callback_index = len(qsort.parameters) - 1
    stored_parameters = tuple(
        replace(parameter, callback_lifetime="stored_until_unregister") if index == callback_index else parameter
        for index, parameter in enumerate(qsort.parameters)
    )

    HostedAbiManifest._validate_function(replace(qsort, parameters=stored_parameters))
    with pytest.raises(HostedAbiManifestError, match="unknown callback lifetime"):
        invalid_parameters = tuple(
            replace(parameter, callback_lifetime="until_magic") if index == callback_index else parameter
            for index, parameter in enumerate(qsort.parameters)
        )
        HostedAbiManifest._validate_function(replace(qsort, parameters=invalid_parameters))
    with pytest.raises(HostedAbiManifestError, match="callback call-graph proof is unavailable"):
        HostedAbiManifest._validate_function(replace(qsort, realtime_effect="safe"))


def test_callback_capable_functions_are_spelled_on_their_rows_and_validated() -> None:
    """error-return-exceptions.md 4.3: the hosted functions that can run btrc code before they return."""

    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    manifest = HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)
    assert manifest.schema_version == 6
    by_name = {function.name: function for function in manifest.functions}

    # Three call the callback they are passed; four deliver a signal or fork into registered handlers.
    capable = {"bsearch", "glob", "qsort", "fork", "forkpty", "kill", "raise"}
    assert {name for name, function in by_name.items() if function.callback_capable} == capable
    assert all(HOSTED_ABI.callback_capable(name) for name in capable)
    # The foreign-thread entry contains what it calls, a function with no row
    # has no known effect, and a plain libc call runs no btrc code.
    assert not HOSTED_ABI.callback_capable("__btrc_native_thread_invoke")
    assert not HOSTED_ABI.callback_capable("not_a_hosted_function")
    assert not HOSTED_ABI.callback_capable("strlen")
    assert all(row.callback_capable == (row.name in capable) for row in generated_abi.HOSTED_FUNCTION_ROWS)

    with pytest.raises(HostedAbiManifestError, match="cannot be realtime-safe and callback-capable"):
        HostedAbiManifest._validate_function(replace(by_name["raise"], realtime_effect="safe"))
    with pytest.raises(HostedAbiManifestError, match="is a runtime helper: its runtime manifest row states"):
        HostedAbiManifest._validate_function(replace(by_name["__btrc_native_thread_invoke"], callback_capable=True))


def _function_record(pointer_depth: int, **keys: object) -> dict[str, object]:
    return {
        "name": "probe",
        "origin": "stdlib",
        "result": {"base": "char", "pointer_depth": pointer_depth, "is_const": False},
        "parameters": [],
        **keys,
    }


def test_function_records_spell_only_what_differs_from_the_default() -> None:
    """hosted-abi-families.md: an omitted key has its default, and no record spells one."""

    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    manifest = HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)
    records = tomllib.loads((SOURCE_ROOT / "language/hosted_abi.toml").read_text())["functions"]
    defaults = dict(HostedAbiManifest._FUNCTION_DEFAULTS)
    assert defaults == {
        "parameters_known": True,
        "variadic": False,
        "return_effect": "value",
        "raw_lifetime": False,
        "realtime_effect": "unknown",
        "callback_capable": False,
    }
    assert len(records) == len(manifest.functions)
    adopting = set(manifest.names.runtime_adopting_helpers)
    for record, function in zip(records, manifest.functions, strict=True):
        assert record["name"] == function.name
        pointer = record["result"]["pointer_depth"] > 0
        # A record that takes a pointer away from its caller says whether the raw-lifetime
        # checks apply, unless it is an adopting helper, which cannot have a raw lifetime.
        consumes = any(
            parameter["effect"] == "consume" and parameter["pointer_depth"] > 0 for parameter in record["parameters"]
        )
        chooses_lifetime = consumes and function.name not in adopting
        assert ("raw_lifetime" in record) == chooses_lifetime, function.name
        # A pointer result has a real choice of lifetime, so it always says which;
        # a scalar result has only "value", which is the default and never spelled.
        assert ("return_effect" in record) == pointer, function.name
        for key, default in defaults.items():
            assert getattr(function, key) == record.get(key, default), (function.name, key)
            if (key, pointer) != ("return_effect", True) and (key, chooses_lifetime) != ("raw_lifetime", True):
                assert record.get(key) != default, (function.name, key)


@pytest.mark.parametrize(
    "key", ("parameters_known", "variadic", "return_effect", "raw_lifetime", "realtime_effect", "callback_capable")
)
def test_function_record_refuses_a_spelled_default(key: str) -> None:
    default = HostedAbiManifest._FUNCTION_DEFAULTS[key]
    loaded = HostedAbiManifest._function(_function_record(0), 7)
    assert getattr(loaded, key) == default
    with pytest.raises(HostedAbiManifestError, match=rf"functions\[7\]\.{key} repeats its default; omit it"):
        HostedAbiManifest._function(_function_record(0, **{key: default}), 7)


def test_function_record_with_a_pointer_result_spells_its_return_effect() -> None:
    with pytest.raises(
        HostedAbiManifestError, match=r"functions\[7\] has a pointer result and must spell return_effect"
    ):
        HostedAbiManifest._function(_function_record(1), 7)
    # For a pointer, "value" is a choice and not a default.
    assert HostedAbiManifest._function(_function_record(1, return_effect="value"), 7).return_effect == "value"
    assert HostedAbiManifest._function(_function_record(1, return_effect="fresh"), 7).return_effect == "fresh"
    with pytest.raises(HostedAbiManifestError, match=r"functions\[7\]\.variadic must be a boolean"):
        HostedAbiManifest._function(_function_record(0, variadic=0), 7)


def test_function_record_that_consumes_a_pointer_spells_raw_lifetime() -> None:
    """raw_lifetime turns on the raw-lifetime call checks, so its permissive default needs a guard."""

    consumed = {"base": "void", "pointer_depth": 1, "is_const": False, "effect": "consume"}
    record = _function_record(0, name="probe_free", parameters=[consumed])
    with pytest.raises(HostedAbiManifestError, match=r"functions\[7\] consumes a pointer and must spell raw_lifetime"):
        HostedAbiManifest._function(record, 7)
    # Either answer is a choice there, so false is not a spelled default.
    assert HostedAbiManifest._function({**record, "raw_lifetime": False}, 7).raw_lifetime is False
    assert HostedAbiManifest._function({**record, "raw_lifetime": True}, 7).raw_lifetime is True
    # A runtime-adopting helper cannot have a raw lifetime, so for it the key has only its default.
    adopting = frozenset({"probe_free"})
    assert HostedAbiManifest._function(record, 7, adopting).raw_lifetime is False
    with pytest.raises(HostedAbiManifestError, match=r"functions\[7\]\.raw_lifetime repeats its default; omit it"):
        HostedAbiManifest._function({**record, "raw_lifetime": False}, 7, adopting)
    # A scalar is not taken away from anyone, and neither is a borrowed pointer.
    for parameter in ({**consumed, "pointer_depth": 0}, {**consumed, "effect": "read"}):
        assert HostedAbiManifest._function({**record, "parameters": [parameter]}, 7).raw_lifetime is False

    # The record the rule exists for: a reallocator stripped of its raw-lifetime contract.
    records = tomllib.loads((SOURCE_ROOT / "language/hosted_abi.toml").read_text())
    index, realloc = next(
        (index, record) for index, record in enumerate(records["functions"]) if record["name"] == "__btrc_safe_realloc"
    )
    assert realloc["raw_lifetime"] is True
    stripped = {key: value for key, value in realloc.items() if key not in ("raw_lifetime", "consume_deallocator")}
    with pytest.raises(HostedAbiManifestError, match=rf"functions\[{index}\] consumes a pointer and must spell"):
        HostedAbiManifest._function(stripped, index, frozenset(records["names"]["runtime_adopting_helpers"]))


def test_an_opaque_signature_renders_in_both_languages() -> None:
    """No record has parameters_known = false today, so one row is made opaque and rendered."""

    manifest = _hosted_manifest()
    targets = TargetManifest.load(SOURCE_ROOT / "language/targets.toml", manifest)
    opaque = replace(manifest.functions[0], parameters_known=False, parameters=())
    HostedAbiManifest._validate_function(opaque)
    artifacts = HostedAbiCatalogGenerator(replace(manifest, functions=(opaque, *manifest.functions[1:])), targets)
    python, btrc = (
        next(item for item in artifacts.artifacts() if item.path.suffix == suffix).content.decode()
        for suffix in (".py", ".btrc")
    )

    rendered = types.ModuleType("rendered_hosted_abi")
    exec(compile(python, "rendered_hosted_abi", "exec"), rendered.__dict__)
    rows = rendered.HOSTED_FUNCTION_ROWS
    assert rows[0].name == opaque.name and rows[0].parameters is None
    assert all(row.parameters is not None for row in rows[1:])
    assert rows[1:] == generated_abi.HOSTED_FUNCTION_ROWS[1:]
    assert HostedFunction.from_generated(rows[0]).parameters is None
    assert generated_abi.HOSTED_FUNCTION_ROWS[0].parameters is not None

    # The self-hosted row starts known and with no parameters; the opaque one says so.
    first = btrc.split("if (index == 0) {", 1)[1].split("if (index == 1) {", 1)[0]
    assert f'"{opaque.name}"' in first
    assert "self.emptyParameters());" in first
    assert "row.parametersKnown = false;" in first
    assert (
        first.index("self.emptyParameters());")
        < first.index("row.parametersKnown = false;")
        < first.index("return row;")
    )
    assert btrc.count("row.parametersKnown = false;") == 1
    assert "self.parametersKnown = true;" in btrc
    checked_in = (SOURCE_ROOT / "compiler/btrc/generated/hosted_abi/Tables.btrc").read_text()
    assert "row.parametersKnown = false;" not in checked_in
    assert btrc.split("if (index == 1) {", 1)[1] == checked_in.split("if (index == 1) {", 1)[1]


def test_owned_names_are_the_union_of_the_four_namespaces(tmp_path: Path) -> None:
    """The spec spells the hosted functions, macros, objects and types; every reader takes their union."""

    spec = SOURCE_ROOT / "language/hosted_abi.toml"
    names = tomllib.loads(spec.read_text())["names"]
    assert "owned" not in names
    union = {*names["functions"], *names["macros"], *names["objects"], *names["types"]}
    manifest = _hosted_manifest()
    assert manifest.names.owned == tuple(sorted(union))
    assert HOSTED_ABI.owned_names == frozenset(union)
    assert not hasattr(generated_abi, "HOSTED_OWNED_NAMES")
    assert "ownedNames" not in (SOURCE_ROOT / "compiler/btrc/generated/hosted_abi/Tables.btrc").read_text()
    for name in ("printf", "EINVAL", "environ", "FILE", "pid_t", "__btrc_string_adopt"):
        assert HOSTED_ABI.owned_name(name), name
    assert not HOSTED_ABI.owned_name("notHosted")
    assert HOSTED_ABI.source_function_symbol("printf") == "__btrc_source_printf"
    assert HOSTED_ABI.source_function_symbol("notHosted") == "notHosted"
    # A typedef is a type, so the typedef names add nothing; the native audit sets are not owned names.
    assert set(names["typedefs"]) <= union
    # Spelling the union again is refused, so it cannot drift from the four lists.
    spelled = tmp_path / "hosted_abi.toml"
    spelled.write_text(spec.read_text().replace("[names]\n", '[names]\nowned = ["printf"]\n', 1))
    with pytest.raises(HostedAbiManifestError, match="unknown names keys: owned"):
        HostedAbiManifest.load(spelled, RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml"))


def test_self_hosted_owned_names_equal_the_reference_union(selfhost_driver) -> None:
    """Both self-hosted readers, the repository and the frontend without one, take the same union."""

    driver = selfhost_driver(Path(__file__).parent / "fixtures/HostedOwnedNamesDriver.btrc")
    result = subprocess.run([str(driver)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    owners: dict[str, set[str]] = {}
    for line in result.stdout.splitlines():
        owner, name = line.split(" ")
        owners.setdefault(owner, set()).add(name)
    assert owners == {"repository": set(HOSTED_ABI.owned_names), "frontend": set(HOSTED_ABI.owned_names)}


def _row_shape(row: generated_abi.GeneratedAbiTypeRow) -> str:
    arguments = "".join(f"{_row_shape(argument)}," for argument in row.generic_args)
    return f"{row.base}/{row.pointer_depth}/{'c' if row.is_const else 'm'}<{arguments}>"


def test_self_hosted_function_rows_equal_the_reference_rows(selfhost_driver) -> None:
    """Both renderings give a row the same defaults, so every column of every row must agree."""

    driver = selfhost_driver(Path(__file__).parent / "fixtures/HostedFunctionRowsDriver.btrc")
    result = subprocess.run([str(driver)], capture_output=True, text=True, timeout=RUN_TIMEOUT)
    assert result.returncode == 0, result.stderr
    expected = []
    for row in generated_abi.HOSTED_FUNCTION_ROWS:
        parameters = "".join(
            f"{_row_shape(parameter.type_shape)}!{parameter.effect}!{parameter.callback_lifetime or ''};"
            for parameter in row.parameters or ()
        )
        # The self-hosted row has no absent value: -1, "" and the plain result stand in.
        expected.append(
            f"{row.name} {row.origin} {_row_shape(row.result)} {int(row.parameters is not None)} [{parameters}] "
            f"{int(row.variadic)} {int(row.semantic_result is not None)} "
            f"{_row_shape(row.semantic_result or row.result)} {row.return_effect} "
            f"{-1 if row.return_alias_parameter is None else row.return_alias_parameter} "
            f"({row.return_alias_null_effect or ''}) {int(row.raw_lifetime)} ({row.return_deallocator or ''}) "
            f"({row.return_alias_shape or ''}) ({row.consume_deallocator or ''}) "
            f"({row.return_alias_null_deallocator or ''}) {row.realtime_effect} {int(row.callback_capable)}"
        )
    assert len(expected) == 380
    assert sorted(result.stdout.splitlines()) == sorted(expected)


def test_cfunction_is_public_syntax_for_one_word_noncapturing_callback() -> None:
    source = """
        int compare(const void* left, const void* right) { return 0; }
        int main() {
            CFunction<int, const void*, const void*> callback = compare;
            return 0;
        }
    """
    program = Parser(Lexer(source, "<cfunction>").tokenize()).parse()
    callback = program.declarations[1].body.statements[0]
    assert callback.type.base == "__fn_ptr"
    assert not _analyze(source).errors


@pytest.mark.parametrize(
    "declaration",
    (
        "int compare(const void* value) { return 0; }",
        "void compare(const void* left, const void* right) {}",
        "int compare(void* left, void* right) { return 0; }",
    ),
)
def test_qsort_rejects_wrong_callback_arity_result_and_qualifiers(declaration: str) -> None:
    source = f"""
        {declaration}
        int main() {{
            int values[2] = {{2, 1}};
            qsort(values, 2, sizeof(int), compare);
            return 0;
        }}
    """
    errors = _analyze(source).errors
    assert any("Argument 4 to hosted function 'qsort()' expects" in error and "CFunction" in error for error in errors)


def test_qsort_rejects_capturing_lambda_callback() -> None:
    errors = _analyze("""
        int main() {
            int values[2] = {2, 1};
            int direction = 1;
            qsort(values, 2, sizeof(int),
                (const void* left, const void* right) => direction);
            return 0;
        }
    """).errors
    assert any("capturing lambda" in error.lower() for error in errors)


def test_qsort_exact_bodyless_declaration_uses_cfunction_spelling() -> None:
    good = """
        extern void qsort(void* base, size_t count, size_t size,
            CFunction<int, const void*, const void*> compare);
        int main() { return 0; }
    """
    bad = good.replace("const void*, const void*", "void*, void*")
    assert not _analyze(good).errors
    assert any("does not match compiler-owned C ABI" in error for error in _analyze(bad).errors)


def test_freopen_models_path_borrows_stream_mutation_and_alias_result() -> None:
    freopen = hosted_function("freopen")
    assert freopen is not None
    assert freopen.effects == (READ, READ, MUTATE)
    assert hosted_return_alias_parameter("freopen") == 2
    assert hosted_return_effect("freopen") == RETURN_ALIAS


def test_rlimit_access_models_mutable_readback_and_read_only_update() -> None:
    getrlimit = hosted_function("getrlimit")
    setrlimit = hosted_function("setrlimit")

    assert getrlimit is not None and getrlimit.effects == (VALUE, MUTATE)
    assert setrlimit is not None and setrlimit.effects == (VALUE, READ)
    assert setrlimit.parameters is not None
    assert setrlimit.parameters[1].is_const


def test_macro_safety_predicate_fails_closed() -> None:
    assert not hosted_macro_reference_requires_semantic_call("strlen")
    assert hosted_macro_reference_requires_semantic_call("memset")
    assert hosted_macro_reference_requires_semantic_call("read")
    assert hosted_macro_reference_requires_semantic_call("printf")
    assert hosted_macro_reference_requires_semantic_call("strstr")


def test_hosted_type_namespace_contains_portable_and_platform_typedefs() -> None:
    assert {"FILE", "size_t", "pid_t"} <= HOSTED_TYPE_NAMES
    assert {"FILE", "size_t", "pid_t", "DIR"} <= HOSTED_TYPEDEF_NAMES
    assert "tm" in HOSTED_TYPE_NAMES
    assert "tm" not in HOSTED_TYPEDEF_NAMES


def test_every_shipped_native_source_prototype_has_an_exact_spec() -> None:
    declarations = {}
    typedefs = {}
    # The union over every target: each conditioned text of a file is scanned.
    programs = [
        Parser(Lexer(text, str(path)).tokenize()).parse()
        for path in (SOURCE_ROOT / "stdlib").rglob("*.btrc")
        for text in sorted(
            {
                SourceConditionals(environment).condition(path.read_text(), str(path)).text
                for environment in ConditionalEnvironment.every_target()
            }
        )
    ]
    for program in programs:
        for declaration in program.declarations:
            if isinstance(declaration, TypedefDecl):
                typedefs[declaration.alias] = declaration.original
            if (
                isinstance(declaration, FunctionDecl)
                and declaration.body is None
                and declaration.name.startswith(("btrc_", "std_"))
            ):
                declarations.setdefault(declaration.name, []).append(declaration)
    assert declarations.keys() == HOSTED_NATIVE_FUNCTIONS.keys()
    analyzer = SemanticAnalyzer()
    analyzer.index.typedef_table.update(typedefs)
    for name, variants in declarations.items():
        spec = HOSTED_NATIVE_FUNCTIONS[name]
        assert spec.parameters is not None
        assert spec.return_effect != "opaque" or spec.result.pointer_depth == 0
        for declaration in variants:
            assert analyzer.declarations.hosted_abi_type(declaration.return_type) == spec.result
            assert (
                tuple(analyzer.declarations.hosted_abi_type(parameter.type) for parameter in declaration.params)
                == spec.parameters
            )
        if name.startswith("btrc_") and name.endswith("_destroy"):
            assert spec.raw_lifetime
            assert spec.consume_deallocator == name
        if name.startswith("std_"):
            assert not spec.raw_lifetime


def test_native_headers_are_exact_or_the_gpu_driver_abi() -> None:
    """A shipped header's btrc_/std_ function has an exact hosted spec, or is the GPU driver's.

    The driver ABI's btrc_gpu_ functions belong to the header a package binds,
    not to the hosted ABI, which lists none of them.
    """
    names = set()
    pattern = re.compile(r"\b((?:btrc|std)_[A-Za-z0-9_]+)\s*\(")
    stdlib = SOURCE_ROOT / "stdlib"
    headers = [path for path in stdlib.rglob("*.h") if path.relative_to(stdlib).parts[0] != "Windows"]
    headers += sorted((SOURCE_ROOT / "runtime" / "gpu").glob("*.h"))
    for path in headers:
        names.update(pattern.findall(path.read_text()))
    driver = {name for name in names if SourceMacroRules.gpu_driver_name(name)}
    assert "btrc_gpu_available" in driver
    assert names - driver == set(HOSTED_NATIVE_FUNCTIONS)
    assert not driver & HOSTED_ABI.owned_names


def test_native_thread_boundary_is_exact() -> None:
    invoke = hosted_function("__btrc_native_thread_invoke")
    assert hosted_function("std_background_jobs_submit") is None
    assert invoke is not None and invoke.parameters is not None
    assert invoke.parameters[0] == abi_type("CFunction", generic_args=(INT, VOID_PTR))
    assert invoke.callback_lifetimes == ("during_call", None, None)


def test_local_application_channel_effects_are_exact() -> None:
    request = hosted_function("std_local_application_channel_request")
    poll = hosted_function("std_local_application_channel_server_poll")
    close = hosted_function("std_local_application_channel_server_close")

    assert request is None
    assert poll is None
    assert close is None


def test_hosted_abi_lists_no_gpu_compute_runtime() -> None:
    """The old compute runtime's names and rows are gone; the GPU driver ABI is bound, not hosted."""

    names = tomllib.loads((SOURCE_ROOT / "language/hosted_abi.toml").read_text())
    assert "native_internal" not in names["names"]
    assert not hasattr(generated_abi, "HOSTED_NATIVE_INTERNAL_NAMES")
    assert not any(row.origin == "native_gpu" for row in generated_abi.HOSTED_FUNCTION_ROWS)
    gpu_prefixes = ("btrc_gpu_", "BTRC_GPU_", "BtrcGPU", "BtrcGpu")
    for namespace in (
        HOSTED_ABI.owned_names,
        HOSTED_ABI.typedefs,
        HOSTED_ABI.platform_function_names,
        HOSTED_ABI.platform_macro_names,
        HOSTED_ABI.platform_type_names,
        HOSTED_ABI.platform_typedef_names,
    ):
        assert not [name for name in namespace if name.startswith(gpu_prefixes)]
    for name in ("btrc_gpu_acquire_compute", "btrc_gpu_available", "btrc_gpu_create_bind_group"):
        assert hosted_function(name) is None


def test_source_string_adopters_are_derived_from_the_canonical_registry() -> None:
    assert hosted_source_helper_adopts_raw_string("__btrc_string_adopt", 0)
    assert not hosted_source_helper_adopts_raw_string("__btrc_string_alloc", 0)
    assert not hosted_source_helper_adopts_raw_string("__btrc_string_adopt", 1)
    assert not hosted_source_helper_adopts_raw_string("__btrc_str_track", 0)


def test_generated_registry_is_current_and_has_one_domain_owner() -> None:
    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    manifest = HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)
    targets = TargetManifest.load(SOURCE_ROOT / "language/targets.toml", manifest)
    artifacts = HostedAbiCatalogGenerator(manifest, targets).artifacts()
    artifact = next(item for item in artifacts if item.path.suffix == ".btrc")
    path = REPOSITORY_ROOT.joinpath(*artifact.path.parts)
    expected = artifact.content.decode()
    assert path.name == "Tables.btrc"
    assert path.read_text() == expected
    assert "class GeneratedHostedAbiData" in expected
    assert '#include "' not in expected


def test_selfhost_realtime_names_do_not_materialize_function_descriptors(tmp_path: Path) -> None:
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("requires the configured C compiler")
    source = tmp_path / "RealtimeNames.btrc"
    source.write_text(
        f'import "{SOURCE_ROOT / "compiler/btrc/analyzer/HostedAbi.btrc"}";\n'
        f'import "{SOURCE_ROOT / "compiler/btrc/generated/hosted_abi/Tables.btrc"}";\n'
        "int main() {\n"
        "    var abi = HostedAbiRepository(GeneratedHostedAbiData());\n"
        "    var names = abi.realtimeSafeFunctions().keys();\n"
        "    names.sort();\n"
        "    for name in names { print(name); }\n"
        "    return 0;\n"
        "}\n"
    )
    result = Compiler().compile(source.read_text(), str(source), CompilerOptions())
    assert result.failure is None, result.failure
    generated = tmp_path / "names.c"
    generated.write_text(result.c_source)
    executable = tmp_path / "names"
    subprocess.run(
        [
            *compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(generated),
            "-o",
            str(executable),
        ],
        check=True,
        capture_output=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    run = subprocess.run([str(executable)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT)
    assert run.stdout.splitlines() == sorted(
        name for name, spec in HOSTED_FUNCTIONS.items() if spec.realtime_effect == "safe"
    )
    # Querying a name set must not retain constructors for complete ABI records.
    assert "GeneratedHostedFunctionRow_init(" not in result.c_source


def test_source_runtime_helper_roots_are_generated_from_the_registry() -> None:
    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    manifest = HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)
    generated_names = {function.name for function in manifest.functions if function.origin == "runtime"}
    assert generated_names == SOURCE_RUNTIME_HELPERS

    source_runtime = (SOURCE_ROOT / "compiler/btrc/analyzer/HostedAbi.btrc").read_text()
    assert "class SourceRuntimeSymbols" in source_runtime
    assert not any(name in source_runtime for name in SOURCE_RUNTIME_HELPERS)


def test_root_path_cannot_spoof_compiler_stdlib_provenance(tmp_path: Path) -> None:
    # Exercise the actual configured stdlib root without publishing a package
    # lock into the checkout (or an immutable installed compiler directory).
    library = tmp_path / "stdlib"
    shutil.copytree(SOURCE_ROOT / "stdlib", library, ignore=shutil.ignore_patterns("btrc.lock"))
    shutil.copytree(SOURCE_ROOT / "runtime", tmp_path / "runtime")
    stdlib_path = library / "System/Process/Process.btrc"
    source = '#include "System/Process/Process.btrc"\nextern char** environ;\nint main() { return 0; }'
    pipeline = CompilationPipeline(frontend=FrontendStage(StdlibRepository(directory=str(library))))
    options = CompilerOptions(include_stdlib=False, use_ast_cache=False)
    resolved = pipeline.resolve(
        source,
        str(stdlib_path),
        options,
    )
    parsed = pipeline.parse(resolved, "Process.btrc", options)
    declaration = next(item for item in parsed.program.declarations if getattr(item, "name", "") == "environ")
    assert not CompilerStdlibSource.authenticated(declaration.source_file)
    errors = SemanticAnalyzer().analyze(parsed.program).errors
    assert any("environ" in error and "hosted C symbol" in error for error in errors)


def test_resolved_stdlib_import_receives_authenticated_provenance(tmp_path: Path) -> None:
    root = tmp_path / "Main.btrc"
    source = "import Library.System.Process;\nint main() { return 0; }"
    pipeline = CompilationPipeline()
    options = CompilerOptions(include_stdlib=False, use_ast_cache=False)
    resolved = pipeline.resolve(source, str(root), options)
    parsed = pipeline.parse(resolved, root.name, options)
    declaration = next(item for item in parsed.program.declarations if getattr(item, "name", "") == "Process")
    assert CompilerStdlibSource.authenticated(declaration.source_file)


def test_hosted_function_definitions_are_mangled_source_shadows() -> None:
    source = "int memcpy(int value) { return value + 1; } int main() { return memcpy(41); }"
    analyzed = _analyze(source)
    assert not analyzed.errors
    assert analyzed.function_table["memcpy"].body is not None


def test_stdlib_cannot_take_hosted_lifetime_value_through_user_shadow() -> None:
    source = "void free(void* value) { (void)value; } void wrapper() { __fn_ptr<void, void*> sink = free; (void)sink; }"
    program = Parser(Lexer(source, "<hosted-value-shadow>").tokenize()).parse()
    source_free, stdlib_wrapper = program.declarations
    source_free.source_file = "<user>"
    stdlib_wrapper.source_file = CompilerStdlibSource()
    errors = SemanticAnalyzer().analyze(program).errors
    assert any("Hosted lifetime function 'free' must be called directly" in error for error in errors)


def test_stdlib_source_owner_stamps_nested_declaration_provenance() -> None:
    source = "class Wrapper { public void inspect(void* value) { (void)value; } }"
    program = Parser(Lexer(source, "<archive-provenance>").tokenize()).parse()
    for declaration in program.declarations:
        declaration.source_file = CompilerStdlibSource()
        CompilerStdlibSource.stamp_nested(declaration)
    declaration = program.declarations[0]
    assert CompilerStdlibSource.authenticated(declaration.source_file)
    assert CompilerStdlibSource.authenticated(declaration.members[0].source_file)


def test_generated_enum_names_are_safe_but_anonymous_values_are_raw() -> None:
    assert not _analyze("enum Error { EINVAL = 1 }; int main() { return EINVAL; }").errors
    errors = _analyze("enum { EINVAL = 1 }; int main() { return EINVAL; }").errors
    assert any("EINVAL" in error and "hosted C symbol" in error for error in errors)


# The compilation-target spec (src/language/targets.toml, PLAN.md D21) and its
# generated rows: docs/design/c-preprocessor-conditionals.md, "Shared owners",
# and docs/design/platform-target-contract.md §1.1-§1.3 (schema 2).

TARGET_SPEC = SOURCE_ROOT / "language/targets.toml"
TARGET_LABELS = (
    "android-aarch64",
    "android-x86_64",
    "ios-aarch64",
    "ios-aarch64-simulator",
    "linux-aarch64",
    "linux-x86_64",
    "macos-aarch64",
    "macos-x86_64",
    "windows-aarch64",
    "windows-aarch64-msvc",
    "windows-x86_64",
)


def _target_document() -> dict:
    return tomllib.loads(TARGET_SPEC.read_text())


def _hosted_manifest() -> HostedAbiManifest:
    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    return HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)


def _macro(document: dict, name: str, value: int | None = None) -> dict:
    return next(row for row in document["predefined_macros"] if row["name"] == name and value in (None, row["value"]))


def _row(document: dict, label: str) -> dict:
    return next(row for row in document["targets"] if row["label"] == label)


def _set(row_label: str, /, **columns):
    return lambda document: _row(document, row_label).update(columns)


def _duplicate_target(document: dict) -> None:
    document["targets"].insert(1, dict(document["targets"][0]))


def _swap_targets(document: dict) -> None:
    targets = document["targets"]
    targets[0], targets[1] = targets[1], targets[0]


def _overlapping_rows(document: dict) -> None:
    document["predefined_macros"].append({"name": "__linux__", "value": 2, "architectures": ["aarch64"]})


def _derived_row(document: dict) -> None:
    document["predefined_macros"].append({"name": "__SIZEOF_LONG__", "value": 8, "operating_systems": ["linux"]})


# One failing fixture per generator rule (platform-target-contract.md §1.1,
# §1.3, and C4's rules that still hold): each mutation of the shipped spec
# must fail with its rule's message.
TARGET_RULE_VIOLATIONS = {
    # Document shape.
    "schema": (lambda document: document.update(schema_version=1), "unsupported target spec schema version: 1"),
    "unknown-key": (lambda document: document.update(environments=[]), "unknown target spec keys: environments"),
    "missing-aliases": (lambda document: document.pop("aliases"), "missing target spec keys: aliases"),
    "unknown-alias-key": (
        lambda document: document["aliases"].update(operating_systems={}),
        "unknown aliases keys: operating_systems",
    ),
    "unknown-row-key": (_set("linux-x86_64", abi="sysv"), "unknown targets\\[5\\] keys: abi"),
    "missing-row-key": (lambda document: _row(document, "linux-x86_64").pop("triple"), "missing targets\\[5\\] keys"),
    "row-type": (_set("linux-x86_64", sizeof_long="8"), "targets\\[5\\].sizeof_long must be an integer"),
    "empty-targets": (lambda document: document.update(targets=[]), "targets must be a non-empty array of tables"),
    "alias-value": (
        lambda document: document["aliases"]["architectures"].update(x64=""),
        "aliases.architectures must map identifiers to non-empty strings",
    ),
    "row-strings": (_set("linux-x86_64", triple_aliases=[""]), "triple_aliases must be an array of non-empty strings"),
    "row-boolean": (_set("linux-x86_64", compiler_host="true"), "compiler_host must be a boolean"),
    "macro-name": (
        lambda document: _macro(document, "__linux__").update(name="__linux-gnu__"),
        "name is not an identifier",
    ),
    "missing-conditionals-key": (
        lambda document: document["conditionals"].pop("foreign_macro_names"),
        "missing conditionals keys: foreign_macro_names",
    ),
    "conditionals-array": (
        lambda document: document["conditionals"].update(undefined_macro_names="__cplusplus"),
        "undefined_macro_names must be an array",
    ),
    # Labels.
    "duplicate-target": (_duplicate_target, "target 'android-aarch64' appears more than once"),
    "label-order": (_swap_targets, "targets must be listed in label order"),
    "label": (_set("linux-x86_64", label="linux-x64"), "target 'linux-x64' must be labelled 'linux-x86_64'"),
    "explicit-default-label": (
        _set("windows-x86_64", label="windows-x86_64-gnu"),
        "target 'windows-x86_64-gnu' must be labelled 'windows-x86_64'",
    ),
    "unknown-operating-system": (
        _set("linux-x86_64", operating_system="freebsd"),
        "target 'linux-x86_64' has unknown operating system 'freebsd'",
    ),
    "unknown-target-architecture": (
        _set("linux-x86_64", architecture="riscv64"),
        "target 'linux-x86_64' has unknown architecture 'riscv64'",
    ),
    # Environments and their defaults.
    "environment-fit": (
        _set("macos-x86_64", environment="gnu"),
        "target 'macos-x86_64' has environment 'gnu', which macos does not take",
    ),
    "default-environment-without-row": (
        lambda document: document["aliases"]["default_environments"].update(freebsd="gnu"),
        "default environment of 'freebsd' names an operating system with no row",
    ),
    "default-environment-fit": (
        lambda document: document["aliases"]["default_environments"].update(linux="simulator"),
        "default environment 'simulator' does not fit operating system 'linux'",
    ),
    "default-environment-row": (
        _set("windows-aarch64", environment="msvc"),
        "windows-aarch64 must have exactly one row in its default environment 'gnu'",
    ),
    "architecture-alias-canonical": (
        lambda document: document["aliases"]["architectures"].update(x86_64="aarch64"),
        "architecture alias 'x86_64' is a canonical architecture",
    ),
    "architecture-alias-target": (
        lambda document: document["aliases"]["architectures"].update(x64="x86"),
        "architecture alias 'x64' names 'x86', which is not a canonical architecture",
    ),
    # Deployment minimum and triples.
    "apple-minimum": (_set("macos-aarch64", minimum_version="14"), "minimum_version must be MAJOR.MINOR"),
    "android-minimum": (_set("android-x86_64", minimum_version="29.0"), "minimum_version must be an API level"),
    "apple-minimum-minor": (_set("macos-aarch64", minimum_version="14.100"), "minimum_version must be MAJOR.MINOR"),
    "versionless-minimum": (_set("linux-x86_64", minimum_version="1"), "minimum_version must be empty"),
    "triple": (
        _set("linux-x86_64", triple="x86_64-linux-gnu"),
        "triple 'x86_64-linux-gnu' is not clang's cc1 form 'x86_64-unknown-linux-gnu'",
    ),
    "apple-triple-version": (
        _set("macos-aarch64", triple="arm64-apple-macosx14.0"),
        "is not clang's cc1 form 'arm64-apple-macosx14.0.0'",
    ),
    "simulator-triple": (
        _set("ios-aarch64-simulator", triple="arm64-apple-ios17.0.0"),
        "is not clang's cc1 form 'arm64-apple-ios17.0.0-simulator'",
    ),
    "msvc-pinned-version": (
        _set("windows-aarch64-msvc", triple="aarch64-pc-windows-msvc"),
        "is not clang's cc1 form 'aarch64-pc-windows-msvc19.40.0'",
    ),
    "alias-is-a-triple": (
        _set("linux-x86_64", triple_aliases=["x86_64-unknown-linux-gnu"]),
        "triple alias 'x86_64-unknown-linux-gnu' is the triple of 'linux-x86_64'",
    ),
    "alias-shared": (
        _set("android-x86_64", triple_aliases=["x86_64-linux-android29", "x86_64-linux-gnu"]),
        "target 'linux-x86_64' triple alias 'x86_64-linux-gnu' is also an alias of 'android-x86_64'",
    ),
    "alias-order": (
        _set("macos-aarch64", triple_aliases=["arm64-apple-macosx14.0", "aarch64-apple-macosx14.0.0"]),
        "triple_aliases must be sorted and unique",
    ),
    "zig-target": (_set("linux-x86_64", zig_target=""), "zig_target must be 'x86_64-linux-gnu'"),
    "zig-target-apple": (_set("ios-aarch64", zig_target="aarch64-ios"), "zig_target must be ''"),
    "target-arguments": (
        _set("linux-x86_64", target_arguments=["--target=x86_64-unknown-linux-gnu", "-fPIC"]),
        "target_arguments must be exactly \\['--target=x86_64-unknown-linux-gnu'\\]",
    ),
    # Data model.
    "sizeof-pointer": (_set("linux-x86_64", sizeof_pointer=4), "sizeof_pointer must be 8: there is no 32-bit row"),
    "sizeof-long": (_set("windows-x86_64", sizeof_long=8), "sizeof_long must be 4"),
    "sizeof-long-unix": (_set("linux-x86_64", sizeof_long=4), "sizeof_long must be 8"),
    "sizeof-wchar": (_set("linux-x86_64", sizeof_wchar_t=2), "sizeof_wchar_t must be 4"),
    "sizeof-wchar-windows": (_set("windows-aarch64-msvc", sizeof_wchar_t=4), "sizeof_wchar_t must be 2"),
    "sizeof-long-double": (_set("linux-x86_64", sizeof_long_double=12), "sizeof_long_double must be 8 or 16"),
    "pinned-size-value": (
        lambda document: _macro(document, "__SIZEOF_INT__").update(value=8),
        "'__SIZEOF_INT__' must be one row of value 4 on every target",
    ),
    "pinned-size-selector": (
        lambda document: _macro(document, "__CHAR_BIT__").update(operating_systems=["linux"]),
        "'__CHAR_BIT__' must be one row of value 8 on every target",
    ),
    # Sysroots, hosts and Apple capabilities.
    "sysroot-kind": (_set("linux-x86_64", sysroot_kind="glibc"), "unknown sysroot_kind 'glibc'"),
    "sysroot-name": (
        _set("linux-x86_64", sysroot_name="linux"),
        "must name a sysroot_name exactly when sysroot_kind is xcrun",
    ),
    "xcrun-sysroot-name": (
        _set("macos-x86_64", sysroot_name=""),
        "must name a sysroot_name exactly when sysroot_kind is xcrun",
    ),
    "sysroot-fit": (
        _set("android-x86_64", sysroot_kind="xcrun", sysroot_name="macosx"),
        "'android-x86_64' must have sysroot_kind 'ndk' and sysroot_name ''",
    ),
    "xcrun-sdk-fit": (
        _set("ios-aarch64-simulator", sysroot_name="iphoneos"),
        "must have sysroot_kind 'xcrun' and sysroot_name 'iphonesimulator'",
    ),
    "compiler-host-mobile": (_set("ios-aarch64", compiler_host=True), "'ios-aarch64' compiler_host must be false"),
    "compiler-host-environment": (
        _set("windows-aarch64-msvc", compiler_host=True),
        "'windows-aarch64-msvc' compiler_host must be false",
    ),
    "compiler-host-desktop": (_set("linux-aarch64", compiler_host=False), "'linux-aarch64' compiler_host must be true"),
    "objective-c": (_set("linux-x86_64", objective_c=True), "objective_c and frameworks must be false"),
    "frameworks": (_set("ios-aarch64", frameworks=False), "objective_c and frameworks must be true"),
    # Predefined-macro rows.
    "unknown-os": (
        lambda document: _macro(document, "__linux__").update(operating_systems=["freebsd"]),
        "'__linux__' selects unknown operating systems",
    ),
    "unknown-architecture": (
        lambda document: _macro(document, "__aarch64__").update(architectures=["riscv64"]),
        "'__aarch64__' selects unknown architectures",
    ),
    "unknown-environment": (
        lambda document: _macro(document, "_WIN32").update(environments=["mingw"]),
        "'_WIN32' selects unknown environments \\['mingw'\\]",
    ),
    "empty-environment-elsewhere": (
        lambda document: _macro(document, "__linux__").update(operating_systems=["", "linux"]),
        "operating_systems contains an invalid identifier",
    ),
    "dead-row": (
        lambda document: _macro(document, "__APPLE_EMBEDDED_SIMULATOR__").update(operating_systems=["macos"]),
        "'__APPLE_EMBEDDED_SIMULATOR__' has a row that selects no target",
    ),
    "derived-row": (_derived_row, "'__SIZEOF_LONG__' is derived from the target columns and cannot be a row"),
    "unreserved-name": (
        lambda document: _macro(document, "__linux__").update(name="linux"),
        "'linux' is not a reserved name",
    ),
    "lowercase-underscore-name": (
        lambda document: _macro(document, "__linux__").update(name="_linux"),
        "'_linux' is not a reserved name",
    ),
    "target-name-outside-apple": (
        lambda document: _macro(document, "TARGET_OS_MAC").update(operating_systems=["ios", "linux", "macos"]),
        "'TARGET_OS_MAC' is not a reserved name \\(a TARGET_ name may select only macos and ios\\)",
    ),
    "target-name-every-target": (
        lambda document: _macro(document, "TARGET_OS_TV").pop("operating_systems"),
        "'TARGET_OS_TV' is not a reserved name",
    ),
    "negative-value": (
        lambda document: _macro(document, "__STDC__").update(value=-1),
        "outside \\[0, 2\\*\\*63 - 1\\]",
    ),
    "wide-value": (
        lambda document: _macro(document, "__STDC__").update(value=2**63),
        "outside \\[0, 2\\*\\*63 - 1\\]",
    ),
    "overlapping-rows": (_overlapping_rows, "'__linux__' has rows that both select 'android-aarch64'"),
    "overlapping-environments": (
        lambda document: _macro(document, "TARGET_OS_EMBEDDED", 1).update(environments=["", "simulator"]),
        "'TARGET_OS_EMBEDDED' has rows that both select 'ios-aarch64-simulator'",
    ),
    # Conditionals.
    "unreserved-undefined": (
        lambda document: document["conditionals"].update(undefined_macro_names=["ANDROID"]),
        "undefined macro name 'ANDROID' is not a reserved name",
    ),
    "undefined-in-table": (
        lambda document: document["conditionals"].update(undefined_macro_names=["__cplusplus", "__linux__"]),
        "undefined macro name '__linux__' is also a predefined macro",
    ),
    "undefined-derived": (
        lambda document: document["conditionals"].update(undefined_macro_names=["__LP64__", "__cplusplus"]),
        "undefined macro name '__LP64__' is also a predefined macro",
    ),
    "reserved-foreign": (
        lambda document: document["conditionals"].update(foreign_macro_names=["__FOREIGN"]),
        "foreign macro name '__FOREIGN' is a reserved name",
    ),
    "hosted-foreign": (
        lambda document: document["conditionals"].update(foreign_macro_names=["printf"]),
        "foreign macro name 'printf' is already a hosted-ABI name",
    ),
    "predefined-foreign": (
        lambda document: document["conditionals"].update(foreign_macro_names=["NDEBUG", "TARGET_OS_IPHONE"]),
        "foreign macro name 'TARGET_OS_IPHONE' is also a predefined macro",
    ),
    "unsorted": (
        lambda document: document["conditionals"].update(foreign_macro_names=["bool", "NDEBUG"]),
        "foreign_macro_names must be sorted and unique",
    ),
    "repeated": (
        lambda document: document["conditionals"].update(foreign_macro_names=["NDEBUG", "NDEBUG"]),
        "foreign_macro_names must be sorted and unique",
    ),
    "empty-selector": (
        lambda document: _macro(document, "__linux__").update(operating_systems=[]),
        "operating_systems must name a value",
    ),
    "unsorted-selector": (
        lambda document: _macro(document, "__linux__").update(operating_systems=["linux", "android"]),
        "operating_systems must be sorted and unique",
    ),
}


def test_target_spec_loads_and_satisfies_the_generator_rules() -> None:
    targets = TargetManifest.load(TARGET_SPEC, _hosted_manifest())
    assert targets.labels == TARGET_LABELS
    assert {"__CHAR_BIT__", "__STDC_VERSION__", "__BYTE_ORDER__"} <= {macro.name for macro in targets.predefined_macros}
    assert dict(targets.architecture_aliases) == {"arm64": "aarch64", "x64": "x86_64"}
    assert dict(targets.default_environments) == {"linux": "gnu", "windows": "gnu"}
    assert [target.label for target in targets.targets if target.compiler_host] == [
        "linux-aarch64",
        "linux-x86_64",
        "macos-aarch64",
        "macos-x86_64",
        "windows-aarch64",
        "windows-x86_64",
    ]


@pytest.mark.parametrize("violation", tuple(TARGET_RULE_VIOLATIONS))
def test_target_spec_generator_rules_fail_closed(violation: str) -> None:
    mutate, message = TARGET_RULE_VIOLATIONS[violation]
    hosted = _hosted_manifest()
    document = copy.deepcopy(_target_document())
    TargetManifest.from_document(copy.deepcopy(document), hosted)
    mutate(document)
    with pytest.raises(HostedAbiManifestError, match=message):
        TargetManifest.from_document(document, hosted)


def test_generated_target_rows_equal_the_spec() -> None:
    targets = TargetManifest.load(TARGET_SPEC, _hosted_manifest())
    columns = [column.name for column in fields(TargetRowSpec)]
    assert list(generated_abi.GeneratedTargetRow._fields) == columns
    assert [tuple(row) for row in generated_abi.TARGET_ROWS] == [
        tuple(getattr(target, column) for column in columns) for target in targets.targets
    ]
    assert [row.label for row in generated_abi.TARGET_ROWS] == sorted(TARGET_LABELS)
    assert dict(generated_abi.TARGET_ARCHITECTURE_ALIASES) == dict(targets.architecture_aliases)
    assert dict(generated_abi.TARGET_DEFAULT_ENVIRONMENTS) == dict(targets.default_environments)
    assert generated_abi.TARGET_ENVIRONMENTS == ("", "gnu", "msvc", "simulator")
    with pytest.raises(TypeError):
        generated_abi.TARGET_ARCHITECTURE_ALIASES["amd64"] = "x86_64"  # type: ignore[index]
    assert [tuple(row) for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS] == [
        (macro.name, macro.value, macro.operating_systems, macro.architectures, macro.environments)
        for macro in (*targets.predefined_macros, *targets.derived_macros)
    ]
    # M3's name list must stay exactly the predefined and derived row names.
    row_names = {row[0] for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS}
    assert len(generated_abi.TARGET_PREDEFINED_MACRO_NAMES) == len(row_names)
    assert set(generated_abi.TARGET_PREDEFINED_MACRO_NAMES) == row_names
    assert targets.undefined_macro_names == generated_abi.TARGET_UNDEFINED_MACRO_NAMES
    assert targets.foreign_macro_names == generated_abi.TARGET_FOREIGN_MACRO_NAMES
    assert targets.fingerprint == generated_abi.TARGET_SPEC_FINGERPRINT
    tables = (SOURCE_ROOT / "compiler/btrc/generated/hosted_abi/Tables.btrc").read_text()
    assert f'self.targetSpecFingerprint = "{targets.fingerprint}";' in tables
    for name in ("minimumVersion", "tripleAliases", "targetArguments", "sizeofLong", "sizeofWcharT", "charSigned"):
        assert re.search(rf"\tpublic [A-Za-z<>]+ {name};", tables), name
    for name in ("sysrootKind", "compilerHost", "objectiveC", "frameworks", "zigTarget", "wcharSigned"):
        assert re.search(rf"\tpublic [A-Za-z<>]+ {name};", tables), name
    for target in targets.targets:
        assert f'built.push(GeneratedTargetRow("{target.label}", "{target.operating_system}", ' in tables
    assert 'built.put("x64", "x86_64");' in tables
    btrc_names = re.findall(
        r'values\.push\("([^"]+)"\);',
        "".join(re.findall(r"void pushPredefinedMacroNames\d+\(Vector<string> values\) \{(.*?)\n\t\}", tables, re.S)),
    )
    assert sorted(btrc_names) == sorted(row_names)
    assert 'built.put("windows", "gnu");' in tables
    assert "public Map<string, string> architectureAliases() {" in tables
    assert "public Map<string, string> defaultEnvironments() {" in tables


def _derived(label: str) -> dict[str, int]:
    return {
        row.name: row.value
        for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS
        if row.name in TargetManifest.DERIVED_MACRO_NAMES and _row_selects(_target_row(label), row)
    }


def test_derived_macros_come_only_from_the_row_columns() -> None:
    targets = TargetManifest.load(TARGET_SPEC, _hosted_manifest())
    assert not {macro.name for macro in targets.predefined_macros} & set(TargetManifest.DERIVED_MACRO_NAMES)
    assert {macro.name for macro in targets.derived_macros} == set(TargetManifest.DERIVED_MACRO_NAMES)
    keys = [
        (macro.name, label)
        for macro in targets.derived_macros
        for label in targets.labels
        if macro.selects(next(target for target in targets.targets if target.label == label))
    ]
    assert keys == sorted(keys)
    assert len(keys) == len(targets.derived_macros)
    assert _derived("linux-x86_64") == {
        "__SIZEOF_LONG__": 8,
        "__SIZEOF_WCHAR_T__": 4,
        "__SIZEOF_LONG_DOUBLE__": 16,
        "__LP64__": 1,
        "_LP64": 1,
    }
    assert _derived("windows-aarch64-msvc") == {
        "__SIZEOF_LONG__": 4,
        "__SIZEOF_WCHAR_T__": 2,
        "__SIZEOF_LONG_DOUBLE__": 8,
        "__WCHAR_UNSIGNED__": 1,
    }
    assert _derived("android-aarch64") == {
        "__SIZEOF_LONG__": 8,
        "__SIZEOF_WCHAR_T__": 4,
        "__SIZEOF_LONG_DOUBLE__": 16,
        "__LP64__": 1,
        "_LP64": 1,
        "__CHAR_UNSIGNED__": 1,
        "__WCHAR_UNSIGNED__": 1,
        "__ANDROID_API__": 29,
        "__ANDROID_MIN_SDK_VERSION__": 29,
    }
    assert _derived("ios-aarch64-simulator") == {
        "__SIZEOF_LONG__": 8,
        "__SIZEOF_WCHAR_T__": 4,
        "__SIZEOF_LONG_DOUBLE__": 8,
        "__LP64__": 1,
        "_LP64": 1,
        "__ENVIRONMENT_OS_VERSION_MIN_REQUIRED__": 170000,
        "__ENVIRONMENT_IPHONE_OS_VERSION_MIN_REQUIRED__": 170000,
    }
    assert _derived("macos-x86_64")["__ENVIRONMENT_MAC_OS_X_VERSION_MIN_REQUIRED__"] == 140000
    # A column change moves its derived macros with it.
    document = _target_document()
    _row(document, "linux-x86_64").update(char_signed=False)
    changed = TargetManifest.from_document(document, _hosted_manifest())
    linux = next(target for target in changed.targets if target.label == "linux-x86_64")
    assert any(macro.name == "__CHAR_UNSIGNED__" and macro.selects(linux) for macro in changed.derived_macros)


def test_conditional_environment_selects_rows_on_all_three_axes() -> None:
    """Since Stage 24 commit 1c the reference selects by environment too, so
    every row gets exactly its environment-aware rows; the self-hosted half
    is test_preprocessor_conditionals.py's per-row probe."""

    environment_dependent = set()
    for target in generated_abi.TARGET_ROWS:
        exact = {row.name: row.value for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS if _row_selects(target, row)}
        environment = ConditionalEnvironment(PackageTarget.from_row(target))
        assert {name: environment.target_value(name) for name in exact} == exact, target.label
        assert all(environment.selects(name) == (name in exact) for name in _predefined_names()), target.label
        pair = {
            (row.name, row.value)
            for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS
            if (not row.operating_systems or target.operating_system in row.operating_systems)
            and (not row.architectures or target.architecture in row.architectures)
        }
        if pair != set(exact.items()):
            environment_dependent.add(target.label)
    # The rows commit 1b selected wrongly, by operating system and architecture only.
    assert {"ios-aarch64", "ios-aarch64-simulator", "windows-aarch64", "windows-aarch64-msvc"} <= environment_dependent


def _predefined_names() -> set[str]:
    return {row.name for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS}


def test_target_union_merges_targets_and_names_a_disagreement() -> None:
    union = TargetUnion(TargetManifest.load(TARGET_SPEC, _hosted_manifest()))
    # The conditional environments select by environment too (Stage 24
    # commit 1c), so every row is its own key.
    assert union.labels == TARGET_LABELS
    first, *rest = union.labels
    owners = union.owners(
        {label: {"Vector": {"Vector.btrc"}} for label in union.labels} | {first: {"Map": {"Map.btrc"}}}
    )
    assert owners == {"Map": {"Map.btrc"}, "Vector": {"Vector.btrc"}}
    merged = union.merge("Vector.btrc", {label: {"Vector": 1} for label in union.labels} | {first: {"Only": 2}})
    assert merged == {"Only": 2, "Vector": 1}
    disagreeing = {label: {"Vector": 1} for label in union.labels} | {rest[-1]: {"Vector": 2}}
    with pytest.raises(
        HostedAbiManifestError, match=f"Vector.btrc: 'Vector' differs between targets '{first}' and '{rest[-1]}'"
    ):
        union.merge("Vector.btrc", disagreeing)
    with pytest.raises(HostedAbiManifestError, match="must cover exactly the spec targets"):
        union.merge("Vector.btrc", {first: {}})


# Every OS-ARCH pair either compiler might be asked for: the spec's rows and
# near misses on each axis.
_CANDIDATE_OPERATING_SYSTEMS = ("linux", "macos", "windows", "ios", "android")
_CANDIDATE_ARCHITECTURES = ("x86_64", "aarch64", "riscv64")


def _two_part_labels() -> set[str]:
    """The rows an OS-ARCH spelling selects: each OS's default environment.

    Both compilers accept every row (platform-target-contract.md §1.5); an
    OS-ARCH spelling without an environment names the default-environment
    rows, so the simulator and MSVC rows need their suffix.
    """

    return {row.label for row in generated_abi.TARGET_ROWS if row.label.count("-") == 1}


def test_target_rows_equal_the_reference_package_targets() -> None:
    accepted = set()
    for operating_system in _CANDIDATE_OPERATING_SYSTEMS:
        for architecture in _CANDIDATE_ARCHITECTURES:
            label = f"{operating_system}-{architecture}"
            try:
                target = PackageTarget.parse(label)
            except ValueError:
                continue
            accepted.add(target.label)
    assert accepted == _two_part_labels()


def test_target_rows_equal_the_self_hosted_package_targets(tmp_path: Path, immutable_btrcc: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    source = project / "Main.btrc"
    source.write_text("int main() { return 0; }\n")
    (project / "btrc.toml").write_text('manifest-version = 1\n\n[package]\nname = "targets"\n')
    environment = {**os.environ, "BTRC_CACHE_DIR": str(tmp_path / "cache"), "BTRC_HOME": str(SOURCE_ROOT)}
    accepted = set()
    for operating_system in _CANDIDATE_OPERATING_SYSTEMS:
        for architecture in _CANDIDATE_ARCHITECTURES:
            label = f"{operating_system}-{architecture}"
            result = subprocess.run(
                [str(immutable_btrcc), "--strict-imports", "--target", label, str(source)],
                cwd=REPOSITORY_ROOT,
                env=environment,
                capture_output=True,
                text=True,
                timeout=TRANSPILE_TIMEOUT,
            )
            if result.returncode == 0:
                accepted.add(label)
            else:
                assert f"error: unsupported target '{label}'; expected one of " in result.stderr, result.stderr
    assert accepted == _two_part_labels()


def _target_row(label: str):
    return next(row for row in generated_abi.TARGET_ROWS if row.label == label)


def _row_selects(target, row) -> bool:
    return (
        (not row.operating_systems or target.operating_system in row.operating_systems)
        and (not row.architectures or target.architecture in row.architectures)
        and (not row.environments or target.environment in row.environments)
    )


def _selected_value(label: str, name: str) -> int:
    target = _target_row(label)
    values = [
        row.value
        for row in generated_abi.TARGET_PREDEFINED_MACRO_ROWS
        if row.name == name and _row_selects(target, row)
    ]
    assert len(values) == 1, f"{name} on {label}"
    return values[0]


def _table_widths(label: str) -> tuple[int, int, int, int]:
    char_bit = _selected_value(label, "__CHAR_BIT__")
    return (
        char_bit,
        char_bit * _selected_value(label, "__SIZEOF_SHORT__"),
        char_bit * _selected_value(label, "__SIZEOF_INT__"),
        char_bit * _selected_value(label, "__SIZEOF_LONG_LONG__"),
    )


def test_reference_analyzer_widths_equal_every_target_row() -> None:
    for label in TARGET_LABELS:
        widths = CIntegerWidths.for_target(_target_row(label))
        assert _table_widths(label) == (widths.char, widths.short, widths.int_, widths.long_long), label
        long_bits = _selected_value(label, "__CHAR_BIT__") * _selected_value(label, "__SIZEOF_LONG__")
        assert widths.long == long_bits, label


def test_reference_analyzer_target_less_widths_are_the_host_rows() -> None:
    host = TargetRepository.host()
    if host is None:
        with pytest.raises(TargetSelectionError):
            CIntegerWidths.for_target()
    else:
        assert CIntegerWidths.for_target() == CIntegerWidths.for_target(host)


def test_self_hosted_analyzer_widths_equal_every_target_row(tmp_path: Path) -> None:
    # The self-hosted analyzer takes these ranks' ranges from <limits.h> of the
    # C compiler that builds btrcc (ConstantValidator.builtinCastRange); the
    # test fixture builds btrcc with the configured C compiler probed here.
    constants = (SOURCE_ROOT / "compiler/btrc/analyzer/validation/Constants.btrc").read_text()
    for base, limit in (("signed char", "SCHAR"), ("short", "SHRT"), ("int", "INT"), ("long long", "LLONG")):
        pattern = rf'base == "{base}"[^{{]*\{{\s*return self\.signedCastRange\({limit}_MIN, {limit}_MAX\);'
        assert re.search(pattern, constants), base
    compiler = host_c_compiler()
    if compiler is None:
        pytest.skip("requires the configured C compiler")
    probe = tmp_path / "limits.c"
    executable = tmp_path / "limits"
    probe.write_text(
        "#include <limits.h>\n#include <stdio.h>\n"
        'int main(void) { printf("%d %d %d %d %lld\\n", CHAR_BIT, SCHAR_MAX, SHRT_MAX, INT_MAX, LLONG_MAX); '
        "return 0; }\n"
    )
    subprocess.run(
        [*compiler, "-std=c11", str(probe), "-o", str(executable)],
        check=True,
        capture_output=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    result = subprocess.run([str(executable)], capture_output=True, text=True, check=True, timeout=RUN_TIMEOUT)
    char_bit, schar_max, short_max, int_max, long_long_max = map(int, result.stdout.split())
    limits = (char_bit, (schar_max + 1).bit_length(), (short_max + 1).bit_length(), (int_max + 1).bit_length())
    for label in TARGET_LABELS:
        char, short, int_, long_long = _table_widths(label)
        assert limits == (char, char, short, int_), label
        assert (long_long_max + 1).bit_length() == long_long, label


def test_hosted_arithmetic_type_classification_is_shared_and_validated() -> None:
    runtime = RuntimeManifest.load(SOURCE_ROOT / "runtime/core/manifest.toml")
    manifest = HostedAbiManifest.load(SOURCE_ROOT / "language/hosted_abi.toml", runtime)
    assert HOSTED_ABI.arithmetic_types == frozenset(manifest.names.arithmetic_types)
    assert {"pid_t", "size_t", "ssize_t", "uint64_t", "time_t", "double_t"} <= HOSTED_ABI.arithmetic_types
    assert not {"pthread_t", "FILE", "jmp_buf", "va_list", "max_align_t"} & HOSTED_ABI.arithmetic_types
    invalid = replace(manifest, names=replace(manifest.names, arithmetic_types=("UnknownType",)))
    with pytest.raises(HostedAbiManifestError, match="arithmetic types must be hosted typedef names"):
        invalid._validate(runtime)
