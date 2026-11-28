"""Compile and execute the emitted string runtime under Clang sanitizers."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from src.compiler.python.runtime.catalog import RuntimeHelperCatalog
from tests.harness.c_toolchains import HOST_CLANG
from tests.harness.process_limits import C_COMPILE_TIMEOUT

RUNTIME_CATALOG = RuntimeHelperCatalog()
ALLOC = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("alloc")}
STRING_OWNERSHIP = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("string_ownership")}
STRING = {helper.name: helper for helper in RUNTIME_CATALOG.definitions_in_category("string")}

# The sanitizer flags below are spelled for Clang.
CLANG = HOST_CLANG
pytestmark = pytest.mark.skipif(CLANG is None, reason="needs Clang")

_HEADERS = """\
#include <ctype.h>
#include <limits.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
"""


def _runtime_source(main: str) -> str:
    helpers = "\n\n".join(helper.c_source for group in (ALLOC, STRING_OWNERSHIP, STRING) for helper in group.values())
    return f"{_HEADERS}\n{helpers}\n\n{main}\n"


def _compile(tmp_path: Path, main: str, name: str) -> Path:
    source = tmp_path / f"{name}.c"
    binary = tmp_path / name
    source.write_text(_runtime_source(main))
    result = subprocess.run(
        [
            CLANG,
            "-std=c11",
            "-pedantic",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            f"-fsanitize={os.environ.get('BTRC_STRING_SANITIZERS', 'undefined')}",
            "-fno-omit-frame-pointer",
            "-pthread",
            str(source),
            "-o",
            str(binary),
        ],
        capture_output=True,
        text=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    return binary


def test_string_runtime_safety_and_utf8_contracts(tmp_path):
    binary = _compile(
        tmp_path,
        r"""
#define CHECK(value) do { if (!(value)) return __LINE__; } while (0)

static void free_parts(char** parts) {
    if (!parts) return;
    for (int i = 0; parts[i]; i++) __btrc_string_release(parts[i]);
    free(parts);
}

static void* exercise_pool(void* ignored) {
    (void)ignored;
    for (int i = 0; i < 600; i++) {
        char* item = __btrc_string_alloc(1);
        item[0] = 'x';
        __btrc_string_adopt(item);
        __btrc_string_release(item);
    }
    return NULL;
}

int main(void) {
    char* value = __btrc_substring("abc", -4, INT_MAX);
    CHECK(strcmp(value, "abc") == 0); __btrc_string_release(value);
    value = __btrc_substring(NULL, 0, 1);
    CHECK(strcmp(value, "") == 0); __btrc_string_release(value);
    value = __btrc_trim(" \tAbC\r\n");
    CHECK(strcmp(value, "AbC") == 0); __btrc_string_release(value);

    const char utf8[] = "\xC3\xA9" "aB";
    value = __btrc_toUpper(utf8);
    CHECK(memcmp(value, "\xC3\xA9" "AB", 5) == 0); __btrc_string_release(value);
    value = __btrc_swapCase(utf8);
    CHECK(memcmp(value, "\xC3\xA9" "Ab", 5) == 0); __btrc_string_release(value);

    value = __btrc_replace("aaaa", "aa", "bbb");
    CHECK(strcmp(value, "bbbbbb") == 0); __btrc_string_release(value);
    value = __btrc_replace("abcabc", "bc", "");
    CHECK(strcmp(value, "aa") == 0); __btrc_string_release(value);

    char** parts = __btrc_split("a,", ",");
    CHECK(parts[0] && parts[1] && !parts[2]);
    CHECK(strcmp(parts[0], "a") == 0 && strcmp(parts[1], "") == 0);
    free_parts(parts);
    parts = __btrc_split("", ",");
    CHECK(parts[0] && !parts[1] && strcmp(parts[0], "") == 0);
    free_parts(parts);

    value = __btrc_repeat("ab", -3);
    CHECK(strcmp(value, "") == 0); __btrc_string_release(value);
    value = __btrc_repeat("ab", 3);
    CHECK(strcmp(value, "ababab") == 0); __btrc_string_release(value);
    value = __btrc_removePrefix("abc", "abcdef");
    CHECK(strcmp(value, "abc") == 0); __btrc_string_release(value);

    CHECK(__btrc_find("abc", "", 3) == 3);
    CHECK(__btrc_find("abc", "a", -8) == 0);
    CHECK(__btrc_find("abc", "", 4) == -1);
    CHECK(!__btrc_isDigitStr(NULL));
    CHECK(__btrc_isBlank(NULL));
    CHECK(!__btrc_isAlphaStr("\xC3\xA9"));

    CHECK(__btrc_charLen("\xF0\x9F\x98\x80") == 1);
    CHECK(__btrc_charLen("\xC0\xAF") == 2);
    CHECK(__btrc_charLen("\xE2\x82") == 2);
    CHECK(__btrc_charLen("\xED\xA0\x80") == 3);
    CHECK(__btrc_charLen(NULL) == 0);

    value = __btrc_longLongToString(LLONG_MIN);
    CHECK(strcmp(value, "-9223372036854775808") == 0); __btrc_string_release(value);
    CHECK(__btrc_parseInt("999999999999") == INT_MAX);
    CHECK(__btrc_parseInt("  -2147483649tail") == INT_MIN);
    CHECK(__btrc_parseLong("+12tail") == 12L);
    CHECK(__btrc_parseLong("999999999999999999999999") == LONG_MAX);
    CHECK(__btrc_parseLong("-999999999999999999999999") == LONG_MIN);
    CHECK(__btrc_parseLong(NULL) == 0L);
    CHECK(__btrc_parseBool("true"));
    CHECK(__btrc_parseBool("yes"));
    CHECK(!__btrc_parseBool("false"));
    CHECK(!__btrc_parseBool("0"));
    CHECK(!__btrc_parseBool(""));
    CHECK(!__btrc_parseBool(NULL));

    pthread_t first, second;
    CHECK(pthread_create(&first, NULL, exercise_pool, NULL) == 0);
    CHECK(pthread_create(&second, NULL, exercise_pool, NULL) == 0);
    CHECK(pthread_join(first, NULL) == 0);
    CHECK(pthread_join(second, NULL) == 0);
    CHECK(__btrc_string_adopt(NULL) == NULL);
    char* borrowed_literal = (char*)"literal";
    CHECK(__btrc_string_retain(borrowed_literal) == borrowed_literal);
    __btrc_string_release(borrowed_literal);
    CHECK(__btrc_string_live_count() == 0);
    return 0;
}
""",
        "string_runtime",
    )
    result = subprocess.run([binary], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_a_shards_strings_spread_over_its_buckets(tmp_path):
    """The bucket comes from pointer bits the shard index does not use.

    Every string in a shard shares the bits that chose the shard. A bucket
    taken from those bits too left each shard 64 usable buckets however far it
    grew, 16,384 for the whole registry, so a lookup among two million strings
    walked a chain of about 60 entries.
    """

    binary = _compile(
        tmp_path,
        r"""
#define COUNT 200000
#define CHECK(value) do { if (!(value)) { fprintf(stderr, "failed: %s\n", #value); return 1; } } while (0)

int main(void) {
    static char* values[COUNT];
    for (int i = 0; i < COUNT; i++) values[i] = __btrc_string_alloc(1);
    CHECK(__btrc_string_live_count() == COUNT);
    size_t used = 0;
    for (size_t shard = 0; shard < __BTRC_STRING_SHARD_COUNT; shard++) {
        __btrc_string_shard* state = &__btrc_string_shards[shard];
        size_t count = state->buckets ? state->bucket_count : __BTRC_STRING_INLINE_BUCKETS;
        __btrc_string_entry** buckets = state->buckets ? state->buckets : state->inline_buckets;
        for (size_t index = 0; index < count; index++) used += buckets[index] != NULL;
    }
    /* About four in five strings head their own bucket at this load; at most
     * one in twelve could when a shard reached only 64 of its buckets. */
    CHECK(used >= COUNT / 2);
    for (int i = 0; i < COUNT; i++) CHECK(*__btrc_string_slot(values[i]) != NULL);
    for (int i = 0; i < COUNT; i++) __btrc_string_release(values[i]);
    CHECK(__btrc_string_live_count() == 0);
    return 0;
}
""",
        "string_registry_spread",
    )
    result = subprocess.run([binary], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "statement,error",
    [
        ('(void)__btrc_repeat("ab", INT_MAX);', "repeat overflow"),
        (
            "char* s = __btrc_string_alloc(1); "
            "(*__btrc_string_slot(s))->references = SIZE_MAX; "
            "(void)__btrc_string_retain(s);",
            "reference overflow",
        ),
    ],
)
def test_string_runtime_overflow_paths_fail_cleanly(tmp_path, statement, error):
    binary = _compile(
        tmp_path,
        f"int main(void) {{ {statement} return 0; }}",
        "overflow_" + error.split()[0],
    )
    result = subprocess.run([binary], capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert error in result.stderr
