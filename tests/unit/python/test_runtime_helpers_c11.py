"""Strict-C execution tests for the non-string runtime helper boundary cases."""

import subprocess
import sys
from pathlib import Path

import pytest

from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.c_toolchains import HOST_C_COMPILERS, HOST_CLANG
from tests.unit.python.c11_runtime_sources import RUNTIME_HELPER_HEADERS

RUNTIME_CATALOG = RuntimeHelperCatalog()
ALLOC = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("alloc")}
CYCLES = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("cycles")}
DIVMOD = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("divmod")}
HASH = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("hash")}
THREADS = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("threads")}
ERRORS = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("errors")}


HELPER_ORDER = (
    *((ERRORS, name) for name in ERRORS),
    *((ALLOC, name) for name in ALLOC),
    *((DIVMOD, name) for name in DIVMOD),
    *((HASH, name) for name in HASH),
    *((CYCLES, name) for name in CYCLES),
    *(
        (THREADS, name)
        for name in THREADS
        if name
        not in {
            "__btrc_mutex_string_retain",
            "__btrc_mutex_string_release",
            "__btrc_thread_string_dispose",
        }
    ),
)

# The warning-clean proofs hold the helpers to Clang's unused-entity warnings.
CLANG = HOST_CLANG
NO_C11_RUNTIME = not HOST_C_COMPILERS or sys.platform == "win32"


def _source(main: str) -> str:
    roots = {name for _registry, name in HELPER_ORDER}
    helpers = "\n\n".join(helper.c_source for helper in RUNTIME_CATALOG.definitions_for(roots))
    return f"{RUNTIME_HELPER_HEADERS}\n{helpers}\n\n{main}\n"


def _compile(tmp_path: Path, compiler: str, main: str, *, ubsan=False) -> Path:
    source = tmp_path / "runtime_helpers.c"
    binary = tmp_path / ("runtime_helpers_ubsan" if ubsan else "runtime_helpers")
    source.write_text(_source(main))
    command = [
        compiler,
        "-std=c11",
        "-pedantic-errors",
        "-O1",
        "-Werror=implicit-function-declaration",
        str(source),
        "-pthread",
        "-lm",
        "-o",
        str(binary),
    ]
    if ubsan:
        command[1:1] = ["-fsanitize=undefined", "-fno-sanitize-recover=all"]
    subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return binary


@pytest.mark.skipif(NO_C11_RUNTIME, reason="requires POSIX C11 runtime")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS)
def test_foreign_thread_boundary_cleans_tls_and_contains_exceptions(tmp_path: Path, c_compiler: str):
    main = r"""
static int action(void* raw) {
    int mode = *(int*)raw;
    if (__btrc_tls.native_entry_depth != 1) return -1;
    if (mode == 2) {
        int result = 73;
        if (__btrc_native_thread_invoke(action, raw, &result) != 1
                || result != 73 || __btrc_tls.native_entry_depth != 1) return -2;
    }
    if (mode == 1) __btrc_error_raise("callback failure");
    return 42;
}
static int clean(void) {
    return __btrc_tls.error_pending == 0 && __btrc_tls.foreign_wait == 0
        && __btrc_tls.native_entry_depth == 0;
}
static void* worker(void* unused) {
    (void)unused;
    if (!clean()) return (void*)1;
    for (int index = 0; index < 256; index++) {
        int mode = index % 3;
        int result = 73;
        int status = __btrc_native_thread_invoke(action, &mode, &result);
        int failed = mode == 1;
        if (status != failed || result != (failed ? 0 : 42) || !clean()) return (void*)2;
    }
    int result = 73;
    if (__btrc_native_thread_invoke(NULL, NULL, &result) != 1
            || result != 73 || !clean()) return (void*)3;
    if (__btrc_native_thread_invoke(action, NULL, NULL) != 1 || !clean()) return (void*)4;
    return NULL;
}
int main(void) {
    pthread_t thread;
    if (pthread_create(&thread, NULL, worker, NULL) != 0) return 1;
    void* result = NULL;
    if (pthread_join(thread, &result) != 0 || result != NULL) return 2;
    return 0;
}
"""
    binary = _compile(tmp_path, c_compiler, main)
    result = subprocess.run([binary], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, (result.returncode, result.stderr)


@pytest.mark.skipif(not CLANG or sys.platform == "win32", reason="requires Clang")
def test_retain_only_string_registry_is_warning_clean(tmp_path: Path):
    helpers = RUNTIME_CATALOG.definitions_for({"__btrc_string_retain"})
    names = {helper.name for helper in helpers}
    assert "__btrc_string_registry" in names
    assert "__btrc_string_registry_count" not in names

    runtime = "\n\n".join(helper.c_source for helper in helpers)
    source = tmp_path / "string_retain.c"
    binary = tmp_path / "string_retain"
    source.write_text(
        f"{RUNTIME_HELPER_HEADERS}\n{runtime}\n"
        "int main(void) {\n"
        '    char literal[] = "borrowed";\n'
        "    return __btrc_string_retain(literal) == literal ? 0 : 1;\n"
        "}\n"
    )
    compiled = subprocess.run(
        [
            CLANG,
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            str(source),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert compiled.returncode == 0, compiled.stderr
    executed = subprocess.run([str(binary)], capture_output=True, text=True, timeout=15)
    assert executed.returncode == 0, executed.stderr


@pytest.mark.skipif(NO_C11_RUNTIME, reason="requires a pthread C11 compiler")
@pytest.mark.parametrize("c_compiler", HOST_C_COMPILERS, ids=lambda path: Path(path).name)
def test_runtime_helpers_execute_boundary_cases_under_strict_c11(tmp_path: Path, c_compiler: str):
    main = r"""
typedef struct TestNode {
    __btrc_arc_header arc;
    struct TestNode* child;
} TestNode;
static const __btrc_arc_type test_type;
static void* test_slot_access(
        volatile void* raw, void* expected, void* replacement, int commit) {
    TestNode* volatile* slot = (TestNode* volatile*)raw;
    TestNode* current = *slot;
    if (commit && current == (TestNode*)expected)
        *slot = (TestNode*)replacement;
    return (void*)current;
}
static void test_visit(void* raw, __btrc_field_visit_fn fn, void* context) {
    TestNode* node = (TestNode*)raw;
    fn((volatile void*)&node->child, test_slot_access, &test_type, context);
}
static void test_destroy(void* raw) { free(raw); }
static const __btrc_arc_type test_type = {
    .visit = test_visit,
    .destroy = test_destroy,
    .hook = NULL,
    .guard = NULL,
    .raise = NULL,
};
static void* return_arg(void* arg) { return arg; }

int main(void) {
    if (__btrc_mod(INT_MIN, -1) != 0) return 1;
    if (__btrc_div(9000000000L, 2L) != 4500000000L) return 18;
    if (__btrc_div(4000000000U, 2U) != 2000000000U) return 19;
    if (__btrc_mod(3889019093U, 4U) != 1U) return 20;
    if (__btrc_mod(7.9, 2.0) != 1) return 21;
    if (__btrc_hash_real(0.0L) != __btrc_hash_real(-0.0L)) return 22;
    if (__btrc_hash_real(INFINITY) != __btrc_hash_real(INFINITY)) return 23;
    if (__btrc_hash_str(NULL) != 0) return 8;

    void* zero = __btrc_safe_calloc(0, SIZE_MAX);
    free(zero);
    void* resized = __btrc_safe_realloc(NULL, 8);
    if (__btrc_safe_realloc(resized, 0) != NULL) return 9;

    TestNode* node = (TestNode*)__btrc_safe_calloc(1, sizeof(TestNode));
    node->arc.rc = 2;
    node->arc.edge_rc = 2;
    node->arc.type = &test_type;
    node->arc.state = __BTRC_ARC_LIVE;
    __btrc_suspect(node, test_visit, test_destroy);
    __btrc_suspect(node, test_visit, test_destroy);
    if (__btrc_suspect_count != 1) return 10;
    __btrc_collect_cycles();
    if (__btrc_suspect_count != 0 || node->arc.rc != 2
            || node->arc.edge_rc != 2
            || node->arc.live_witness != node) return 11;
    free(node);

    void* token = (void*)(intptr_t)41;
    __btrc_thread_t* thread = __btrc_thread_spawn(
        return_arg, token, NULL, NULL, 0, NULL, NULL);
    if (__btrc_thread_join(thread) != token) return 14;

    int* initial = (int*)malloc(sizeof *initial);
    if (!initial) return 15;
    *initial = 41;
    __btrc_mutex_val_t* mutex = __btrc_mutex_val_create(
        initial, sizeof *initial, NULL, NULL, NULL, 0,
        NULL, NULL, NULL, NULL);
    int* snapshot = (int*)__btrc_mutex_val_get(mutex);
    if (!snapshot || *snapshot != 41 || snapshot == initial) return 16;
    free(snapshot);
    int* replacement = (int*)malloc(sizeof *replacement);
    if (!replacement) return 17;
    *replacement = 73;
    __btrc_mutex_val_set(mutex, replacement);
    snapshot = (int*)__btrc_mutex_val_get(mutex);
    if (!snapshot || *snapshot != 73 || snapshot == replacement) return 25;
    free(snapshot);
    __btrc_arc_release(mutex, &__btrc_mutex_arc_descriptor);
    __btrc_arc_release(NULL, &__btrc_mutex_arc_descriptor);
    __btrc_cycle_state_cleanup();
    return 0;
}
"""
    binary = _compile(tmp_path, c_compiler, main)
    subprocess.run([binary], check=True, timeout=15)


@pytest.mark.skipif(NO_C11_RUNTIME, reason="requires a pthread C11 compiler")
def test_overflow_guards_fail_before_undefined_behavior(tmp_path: Path):
    main = r"""
int main(int argc, char** argv) {
    if (argc != 2) return 2;
    if (strcmp(argv[1], "div") == 0) return __btrc_div(INT_MIN, -1);
    if (strcmp(argv[1], "div_long") == 0)
        return (int)__btrc_div(LONG_MIN, -1L);
    if (strcmp(argv[1], "div_zero") == 0)
        return (int)__btrc_div(1ULL, 0ULL);
    if (strcmp(argv[1], "mod_zero") == 0)
        return __btrc_mod(1U, 0U);
    if (strcmp(argv[1], "mod_real") == 0)
        return __btrc_mod(INFINITY, 2.0);
    if (strcmp(argv[1], "calloc") == 0) {
        (void)__btrc_safe_calloc(SIZE_MAX, 2); return 0;
    }
    return 0;
}
"""
    binary = None
    for c_compiler in reversed(HOST_C_COMPILERS):
        try:
            binary = _compile(tmp_path, c_compiler, main, ubsan=True)
            break
        except subprocess.CalledProcessError:
            continue
    if binary is None:
        pytest.skip("installed C compilers do not provide a UBSan runtime")
    expected = {
        "div": "Integer division overflow",
        "div_long": "Integer division overflow",
        "div_zero": "Division by zero",
        "mod_zero": "Modulo by zero",
        "mod_real": "Floating modulo conversion out of range",
        "calloc": "calloc size overflow",
    }
    for case, message in expected.items():
        result = subprocess.run([binary, case], capture_output=True, text=True, timeout=15)
        assert result.returncode != 0, case
        assert message in result.stderr, case
        assert "runtime error:" not in result.stderr, case
