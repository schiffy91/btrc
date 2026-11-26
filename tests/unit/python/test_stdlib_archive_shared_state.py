"""Cross-TU ownership contracts for mutable stdlib-archive helper state."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import src.compiler.python.artifacts.stdlib as archive
from src.compiler.python.application.compiler import Compiler
from src.compiler.python.application.pipeline import CompilationPipeline
from src.compiler.python.ir.nodes import IRHelperDecl, IRModule
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.c_toolchains import HOST_C_COMPILERS
from tests.unit.python.stdlib_archive_state_fixture import PROGRAM_SOURCE

ARCHIVE = CompilationPipeline().stdlib_archive
SHARED = ARCHIVE
RUNTIME_CATALOG = RuntimeHelperCatalog()
CYCLES = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("cycles")}
STRING_OWNERSHIP = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("string_ownership")}
TRYCATCH = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("trycatch")}

AR = shutil.which("ar")


def _helper_declarations(roots: set[str]) -> list[IRHelperDecl]:
    return [IRHelperDecl.from_runtime(definition) for definition in RUNTIME_CATALOG.definitions_for(roots)]


ARCHIVE_PROBE_SOURCE = r"""
#include "btrc_stdlib.h"

static unsigned char destroyed_tokens[300];
static unsigned char cleanup_tokens[130];
static void* volatile cleanup_slots[130];

static void noop_destroy(void* object) {
    (void)object;
}

static void no_children(
        void* object, __btrc_field_visit_fn visit_slot, void* context) {
    (void)object;
    (void)visit_slot;
    (void)context;
}

static const __btrc_arc_type suspect_type = {
    .visit = no_children,
    .destroy = noop_destroy,
    .hook = NULL,
    .guard = NULL,
    .raise = NULL,
};
static __btrc_arc_header suspect_node = {
    .rc = 1,
    .edge_rc = 1,
    .live_witness = NULL,
    .type = &suspect_type,
    .incoming = NULL,
    .deferred_next = NULL,
    .suppress_hook = 0,
    .state = __BTRC_ARC_LIVE,
};

char* archive_make_managed_string(void) {
    return __btrc_strcat("archive", "-owned");
}

size_t archive_observed_string_live_count(void) {
    return __btrc_string_live_count();
}

void archive_retain_managed_string(char* value) {
    (void)__btrc_string_retain(value);
}

void archive_release_managed_string(char* value) {
    __btrc_string_release(value);
}

static void* take_cleanup_slot(void* raw) {
    void* volatile* slot = (void* volatile*)raw;
    void* value = *slot;
    *slot = NULL;
    return value;
}

static void register_cleanup_slot(
        void* volatile* slot, __btrc_cleanup_fn fn) {
    if (__btrc_tls.cleanup_cap < 1) __btrc_tls.cleanup_cap = 64;
    if (!__btrc_tls.cleanup_stack) {
        __btrc_tls.cleanup_stack = (__btrc_cleanup_entry*)__btrc_safe_realloc(
            NULL, sizeof(__btrc_cleanup_entry) * (size_t)__btrc_tls.cleanup_cap);
    }
    if (__btrc_tls.cleanup_top + 1 >= __btrc_tls.cleanup_cap) {
        __btrc_tls.cleanup_cap *= 2;
        __btrc_tls.cleanup_stack = (__btrc_cleanup_entry*)__btrc_safe_realloc(
            __btrc_tls.cleanup_stack,
            sizeof(__btrc_cleanup_entry) * (size_t)__btrc_tls.cleanup_cap);
    }
    __btrc_tls.cleanup_top++;
    __btrc_tls.cleanup_stack[__btrc_tls.cleanup_top].slot = (void*)slot;
    __btrc_tls.cleanup_stack[__btrc_tls.cleanup_top].take = take_cleanup_slot;
    __btrc_tls.cleanup_stack[__btrc_tls.cleanup_top].fn = fn;
    __btrc_tls.cleanup_stack[__btrc_tls.cleanup_top].visit = NULL;
    __btrc_tls.cleanup_stack[__btrc_tls.cleanup_top].try_level = __btrc_tls.try_top;
    __btrc_tls.cleanup_stack[__btrc_tls.cleanup_top].direct = 1;
}

int archive_grow_shared_state(void) {
    (void)&__btrc_thread_spawn;
    (void)&__btrc_throw;
    if (__btrc_tls.destroyed != NULL || __btrc_tls.destroyed_count != 0
            || __btrc_tls.destroyed_cap != 0) return 1;
    if (__btrc_tls.cleanup_stack != NULL || __btrc_tls.cleanup_top != -1
            || __btrc_tls.cleanup_cap != 64) return 2;
    if (__btrc_suspects != NULL || __btrc_suspect_count != 0
            || __btrc_suspect_cap != 0) return 3;

    __btrc_tls.tracking = 1;
    for (int i = 0; i < 300; i++) {
        __btrc_mark_destroyed(&destroyed_tokens[i]);
    }
    for (int i = 0; i < 130; i++) {
        cleanup_slots[i] = &cleanup_tokens[i];
        register_cleanup_slot(&cleanup_slots[i], noop_destroy);
    }
    __btrc_suspect(&suspect_node, no_children, noop_destroy);
    if (__btrc_tls.destroyed_count != 300 || __btrc_tls.destroyed_cap < 300) return 4;
    if (__btrc_tls.cleanup_top != 129 || __btrc_tls.cleanup_cap < 130) return 5;
    if (__btrc_suspect_count != 1 || __btrc_suspect_cap < 1) return 6;
    return 0;
}

int archive_verify_program_growth_and_reset(void) {
    if (__btrc_tls.destroyed_count != 3 || __btrc_tls.destroyed_cap < 3) return 20;
    if (__btrc_tls.cleanup_top != 2 || __btrc_tls.cleanup_cap < 3) return 21;
    if (__btrc_suspect_count != 1 || __btrc_suspect_cap < 1) return 22;
    __btrc_tls.tracking = 0;
    __btrc_cycle_state_cleanup();
    __btrc_try_state_cleanup();
    if (__btrc_tls.destroyed != NULL || __btrc_tls.destroyed_count != 0
            || __btrc_tls.destroyed_cap != 0 || __btrc_tls.tracking != 0) return 23;
    if (__btrc_tls.cleanup_stack != NULL || __btrc_tls.cleanup_top != -1
            || __btrc_tls.cleanup_cap != 64) return 24;
    if (__btrc_suspects != NULL || __btrc_suspect_count != 0
            || __btrc_suspect_cap != 0 || __btrc_visit_table != NULL
            || __btrc_destroy_table != NULL) return 25;
    return 0;
}
"""


def test_mutable_helper_groups_have_complete_ownership():
    expected_groups = {
        "try_stack": frozenset(
            {
                "__btrc_tls_state",
                "__btrc_try_level",
                "__btrc_trycatch_globals",
                "__btrc_try_capacity",
                "__btrc_launder_state",
            }
        ),
        "cleanup_stack": frozenset(
            {
                "__btrc_cleanup_types",
                "__btrc_cleanup_capacity",
            }
        ),
        "arc_runtime": frozenset(
            {
                "__btrc_arc_lock_state",
                "__btrc_arc_shutdown_state",
                "__btrc_arc_snapshot_state",
                "__btrc_arc_snapshot_gate_state",
                "__btrc_arc_topology_state",
                "__btrc_suspect_state",
                "__btrc_suspect_capacity",
                "__btrc_arc_reverse_state",
                "__btrc_cycle_collector_state",
            }
        ),
        "string_registry": frozenset(
            {
                "__btrc_string_registry",
                "__btrc_string_registry_lock_state",
                "__btrc_string_registry_lock",
                "__btrc_string_registry_hash",
                "__btrc_string_registry_slot",
                "__btrc_string_registry_count",
                "__btrc_string_registry_resize",
                "__btrc_string_live_count",
            }
        ),
    }
    expected_names = frozenset().union(*SHARED.HELPER_GROUPS.values())
    assert expected_groups == SHARED.HELPER_GROUPS
    assert expected_names == SHARED.HELPER_NAMES
    assert set(SHARED.API_ROOTS) == set(expected_groups)
    assert "__btrc_suspect" in SHARED.API_ROOTS["arc_runtime"]
    assert "__btrc_cycle_state_cleanup" in SHARED.API_ROOTS["arc_runtime"]
    assert "__btrc_arc_thread_state_cleanup" in SHARED.API_ROOTS["arc_runtime"]
    assert "__btrc_try_state_cleanup" in SHARED.API_ROOTS["try_stack"]

    state_contracts = (
        (
            TRYCATCH["__btrc_try_level"].c_source
            + TRYCATCH["__btrc_trycatch_globals"].c_source
            + TRYCATCH["__btrc_try_capacity"].c_source
            + TRYCATCH["__btrc_launder_state"].c_source,
            (
                "__btrc_tls.try_stack",
                "__btrc_tls.try_top",
                "__btrc_tls.try_cap",
                "__btrc_tls.launder_slot",
            ),
        ),
        (
            TRYCATCH["__btrc_cleanup_types"].c_source + TRYCATCH["__btrc_cleanup_capacity"].c_source,
            ("__btrc_tls.cleanup_stack", "__btrc_tls.cleanup_top", "__btrc_tls.cleanup_cap"),
        ),
        (
            CYCLES["__btrc_destroyed_tracking"].c_source + CYCLES["__btrc_destroyed_capacity"].c_source,
            ("__btrc_tls.destroyed", "__btrc_tls.destroyed_count", "__btrc_tls.destroyed_cap"),
        ),
        (
            CYCLES["__btrc_suspect_state"].c_source + CYCLES["__btrc_suspect_capacity"].c_source,
            (
                "__btrc_suspects",
                "__btrc_suspect_count",
                "__btrc_suspect_cap",
                "__btrc_visit_table",
                "__btrc_destroy_table",
            ),
        ),
        (
            STRING_OWNERSHIP["__btrc_string_registry"].c_source
            + STRING_OWNERSHIP["__btrc_string_registry_lock_state"].c_source
            + STRING_OWNERSHIP["__btrc_string_registry_count"].c_source,
            (
                "__btrc_string_shards",
                "__btrc_string_shard_locks",
                "inline_buckets",
                "bucket_count",
            ),
        ),
    )
    for source, symbols in state_contracts:
        assert all(symbol in source for symbol in symbols)


def test_all_cross_tu_runtime_storage_has_one_explicit_owner_group():
    runtime_families = (CYCLES, TRYCATCH, STRING_OWNERSHIP)
    mutable_helpers = set()
    for helpers in runtime_families:
        for name, helper in helpers.items():
            for unit in SHARED.split_toplevel_units(helper.c_source):
                declaration = unit.lstrip()
                if declaration.startswith("typedef"):
                    continue
                if SHARED.function_definition_prototype(unit) is not None:
                    continue
                if declaration.startswith("static ") and not declaration.startswith("static const "):
                    mutable_helpers.add(name)

    assert mutable_helpers <= SHARED.HELPER_NAMES
    assert {
        name
        for name, helper in CYCLES.items()
        if any(
            unit.lstrip().startswith("static ")
            and not unit.lstrip().startswith("static const ")
            and SHARED.function_definition_prototype(unit) is None
            for unit in SHARED.split_toplevel_units(helper.c_source)
        )
    } == SHARED.HELPER_GROUPS["arc_runtime"]


@pytest.mark.parametrize(
    ("root", "expected_groups"),
    [
        ("__btrc_try_level", {"try_stack", "cleanup_stack"}),
        ("__btrc_destroyed_tracking", {"arc_runtime"}),
    ],
)
def test_shared_api_completion_reaches_fixed_point_and_externalizes(root, expected_groups):
    module = IRModule(helper_decls=_helper_declarations({root}))

    archive_owned, declarations = ARCHIVE.transform_module(module)
    expected = set()
    for group_name in expected_groups:
        expected.update(SHARED.HELPER_GROUPS[group_name])
        expected.update(SHARED.API_ROOTS[group_name])

    assert expected <= set(archive_owned)
    assert expected <= {helper.name for helper in module.helper_decls}
    for name in expected:
        assert "static " not in declarations[name]
        helper = next(helper for helper in module.helper_decls if helper.name == name)
        assert "static " not in helper.c_source


def test_worker_arc_state_finalizer_has_cross_tu_linkage():
    module = IRModule(helper_decls=_helper_declarations({"__btrc_thread_spawn"}))

    archive_owned, declarations = ARCHIVE.transform_module(module)
    cleanup_name = "__btrc_arc_thread_state_cleanup"
    assert cleanup_name in archive_owned
    assert "void __btrc_arc_thread_state_finalize(void);" in declarations[cleanup_name]
    cleanup = next(helper for helper in module.helper_decls if helper.name == cleanup_name)
    assert cleanup.c_source.startswith("void __btrc_arc_thread_state_finalize(void)")
    assert "\nvoid __btrc_arc_thread_state_cleanup(void)" in cleanup.c_source
    spawn = next(helper for helper in module.helper_decls if helper.name == "__btrc_thread_spawn")
    assert "__btrc_arc_thread_state_finalize();" in spawn.c_source


def test_archive_completes_the_thread_handle_lifecycle_api():
    module = IRModule(helper_decls=_helper_declarations({"__btrc_thread_spawn"}))

    archive_owned, declarations = ARCHIVE.transform_module(module)
    helpers = {helper.name for helper in module.helper_decls}
    lifecycle = SHARED.ARCHIVE_API_GROUPS["thread_handle"]

    assert lifecycle <= helpers
    assert lifecycle == SHARED.ARCHIVE_API_NAMES
    assert lifecycle <= set(archive_owned)
    assert "__btrc_thread_t* __btrc_thread_spawn(" in declarations["__btrc_thread_spawn"]
    assert "void* __btrc_thread_join(" in declarations["__btrc_thread_join"]
    assert "void __btrc_thread_free(" in declarations["__btrc_thread_free"]
    assert "static " not in declarations["__btrc_thread_spawn"]
    assert "__btrc_thread_guard" not in declarations["__btrc_thread_spawn"]
    spawn = next(helper for helper in module.helper_decls if helper.name == "__btrc_thread_spawn")
    assert spawn.c_source.startswith("static int __btrc_thread_guard(")
    assert "\n__btrc_thread_t* __btrc_thread_spawn(" in spawn.c_source
    assert {"__btrc_thread_finish", "__btrc_thread_destroy_handle"} <= helpers
    assert {"__btrc_thread_finish", "__btrc_thread_destroy_handle"}.isdisjoint(archive_owned)
    assert "__btrc_thread_finish" not in lifecycle
    assert "__btrc_thread_destroy_handle" not in lifecycle


GUARDED_LOCK_HELPER = """#if defined(BTRC_TEST_PLATFORM_LOCK)
static int __btrc_test_native_lock = 0;

static void __btrc_test_lock_raw(void) { __btrc_test_native_lock = 1; }
static void __btrc_test_unlock_raw(void) { __btrc_test_native_lock = 0; }
#else
static atomic_flag __btrc_test_lock_flag = ATOMIC_FLAG_INIT;

static void __btrc_test_lock_raw(void) {
    while (atomic_flag_test_and_set_explicit(
            &__btrc_test_lock_flag, memory_order_acquire)) {}
}
static void __btrc_test_unlock_raw(void) {
    atomic_flag_clear_explicit(
        &__btrc_test_lock_flag, memory_order_release);
}
#endif
"""


@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_guarded_state_keeps_one_cross_tu_owner(tmp_path: Path, c_compiler: str):
    """A helper whose state sits behind #if still gets exactly one owner.

    The source is written here rather than taken from a runtime helper: the
    property belongs to the archive splitter, and pinning it to whichever
    helper currently happens to carry a platform branch made the runtime
    responsible for a test it does not own.
    """

    source = GUARDED_LOCK_HELPER
    declarations = SHARED.derive_shared_declarations(source)
    implementation = SHARED.derive_shared_implementation(source)
    assert "extern #" not in declarations
    assert "static " not in declarations
    assert "#if defined(BTRC_TEST_PLATFORM_LOCK)" in declarations
    assert "extern int __btrc_test_native_lock;" in declarations
    assert "extern atomic_flag __btrc_test_lock_flag;" in declarations
    header = tmp_path / "lock.h"
    header.write_text("#include <stdatomic.h>\n" + declarations + "\n")
    owner = tmp_path / "owner.c"
    owner.write_text('#include "lock.h"\n' + implementation + "\n")
    consumer = tmp_path / "consumer.c"
    consumer.write_text(
        '#include "lock.h"\nint main(void) { __btrc_test_lock_raw(); __btrc_test_unlock_raw(); return 0; }\n'
    )
    binary = tmp_path / "lock"
    compiled = subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(owner),
            str(consumer),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert compiled.returncode == 0, compiled.stderr
    run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stderr


def test_runtime_directives_are_not_declarations_or_functions():
    source = "\n".join(
        [
            "#if defined(NATIVE)",
            "#define INITIAL \\",
            "    ((Value){0})",
            "static int value = 0;",
            "#else",
            "static int value = 1;",
            "#endif",
        ]
    )
    units = SHARED.split_toplevel_units(source)
    assert len(units) == 6
    assert units[1].startswith("#define INITIAL")
    assert SHARED.function_definition_prototype(units[1]) is None
    declarations = SHARED.derive_shared_declarations(source)
    assert "extern #" not in declarations
    assert declarations.count("extern int value;") == 2


def test_string_registry_declarations_are_derived_without_initializers():
    source = "\n".join(STRING_OWNERSHIP[name].c_source for name in SHARED.HELPER_GROUPS["string_registry"])
    declarations = SHARED.derive_shared_declarations(source)
    implementation = SHARED.derive_shared_implementation(source)

    assert "typedef struct __btrc_string_entry {" in declarations
    assert "typedef struct __btrc_string_shard {" in declarations
    assert "typedef struct __btrc_string_shard_lock {" in declarations
    assert "extern __btrc_string_shard __btrc_string_shards[__BTRC_STRING_SHARD_COUNT];" in declarations
    assert "extern __btrc_string_shard_lock __btrc_string_shard_locks[__BTRC_STRING_SHARD_COUNT];" in declarations
    assert "void __btrc_string_shard_acquire(size_t shard);" in declarations
    assert "void __btrc_string_shard_release(size_t shard);" in declarations
    assert "size_t __btrc_string_live_count(void);" in declarations
    assert "typedef struct __btrc_string_entry" not in implementation
    assert "__btrc_string_shard __btrc_string_shards[__BTRC_STRING_SHARD_COUNT];" in implementation
    assert "__btrc_string_shard_lock __btrc_string_shard_locks[__BTRC_STRING_SHARD_COUNT];" in implementation
    assert "size_t __btrc_string_live_count(void) {" in implementation


def test_archive_header_inlines_private_noninline_helpers():
    source = "\n".join(
        (
            "static int state = 0;",
            "static void cleanup(void) { state = 0; }",
            "static inline int current(void) { return state; }",
        )
    )

    header_source = SHARED.inline_toplevel_functions(source)

    assert "static int state = 0;" in header_source
    assert "static inline void cleanup(void)" in header_source
    assert header_source.count("static inline int current(void)") == 1


def test_archive_header_inlines_helpers_after_preprocessor_prefixes():
    source = "\n".join(
        (
            "#if defined(__APPLE__)",
            "#include <sys/types.h>",
            "#endif",
            "static int platform_bound(void) { return 3; }",
        )
    )

    header_source = SHARED.inline_toplevel_functions(source)

    assert "static inline int platform_bound(void)" in header_source


def _compile_object(
    compiler: str,
    include_dir: Path,
    source: Path,
    output: Path,
) -> None:
    subprocess.run(
        [
            compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            # This gate proves the archive's cross-translation-unit ownership
            # contract, not optimizer diagnostics. GCC's O1 range propagation
            # loses the non-negative postcondition of __btrc_string_length
            # across generated wrapper calls and reports false
            # -Wstringop-overflow findings for otherwise guarded memcpy sizes.
            "-O0",
            f"-I{include_dir}",
            "-c",
            str(source),
            "-o",
            str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )


@pytest.mark.skipif(
    not HOST_C_COMPILERS or AR is None or sys.platform == "win32",
    reason="requires a hosted C11 compiler and archiver",
)
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_shared_capacity_growth_and_reset_cross_archive_boundary(
    tmp_path: Path,
    c_compiler: str,
):
    output = tmp_path / "stdlib"
    compiler = Compiler(CompilationPipeline(archive_repository=archive.StdlibArtifactRepository()))
    assert compiler.build_stdlib_archive(str(output)).successful

    archive_probe = output / "archive_probe.c"
    program = output / "program.c"
    archive_probe.write_text(ARCHIVE_PROBE_SOURCE)
    program.write_text(PROGRAM_SOURCE)

    stdlib_object = output / "btrc_stdlib.o"
    archive_probe_object = output / "archive_probe.o"
    program_object = output / "program.o"
    _compile_object(
        c_compiler,
        output,
        output / archive.IMPL_NAME,
        stdlib_object,
    )
    _compile_object(
        c_compiler,
        output,
        archive_probe,
        archive_probe_object,
    )
    _compile_object(
        c_compiler,
        output,
        program,
        program_object,
    )

    library = output / "libbtrc.a"
    subprocess.run(
        [AR, "rcs", str(library), str(stdlib_object), str(archive_probe_object)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    binary = output / "shared_state"
    subprocess.run(
        [
            c_compiler,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(program_object),
            str(library),
            "-lm",
            "-pthread",
            "-o",
            str(binary),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    subprocess.run([binary], check=True, capture_output=True, text=True, timeout=30)
