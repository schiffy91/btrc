"""Coverage for the deterministic automatic-header namespace snapshot and its per-target availability."""

import copy
import subprocess
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from src.compiler.codegen.hosted_abi import (
    HostedAbiManifest,
    HostedAbiManifestError,
    HostedAbiPlatformSection,
    HostedAbiPlatformTargetSpec,
    TargetManifest,
)
from src.compiler.codegen.main import CompilerCodegenCommand
from src.compiler.codegen.runtime import RuntimeManifest
from src.compiler.python.abi import generated as generated_abi
from src.compiler.python.abi.hosted import HOSTED_ABI
from tests.harness.process_limits import RUN_TIMEOUT

HOSTED_PLATFORM_FUNCTION_NAMES = HOSTED_ABI.platform_function_names
HOSTED_PLATFORM_MACROS = HOSTED_ABI.platform_macro_names
HOSTED_PLATFORM_OBJECT_NAMES = HOSTED_ABI.platform_object_names
HOSTED_PLATFORM_TYPE_NAMES = HOSTED_ABI.platform_type_names

SOURCE_ROOT = Path(__file__).resolve().parents[3] / "src"
HOSTED_SPEC = SOURCE_ROOT / "language/hosted_abi.toml"
TARGET_SPEC = SOURCE_ROOT / "language/targets.toml"
RUNTIME_SPEC = SOURCE_ROOT / "runtime/core/manifest.toml"
DRIVER = Path(__file__).parent / "fixtures/PlatformUnavailableDriver.btrc"
KINDS = HostedAbiPlatformTargetSpec.KINDS
# The generated tables are factored by family (docs/design/hosted-abi-families.md):
# FAMILIES and TARGETS hold each table's own names, and UNAVAILABLE is what the
# reference owner expands a row into, by kind.
FAMILIES = generated_abi.HOSTED_PLATFORM_FAMILIES
TARGETS = generated_abi.HOSTED_PLATFORM_TARGETS
UNAVAILABLE = {label: HOSTED_ABI.platform_unavailable(label) for label in TARGETS}
PLATFORM = {
    "functions": frozenset(generated_abi.HOSTED_PLATFORM_FUNCTION_NAMES),
    "macros": frozenset(generated_abi.HOSTED_PLATFORM_MACRO_NAMES),
    "objects": frozenset(generated_abi.HOSTED_PLATFORM_OBJECT_NAMES),
    "types": frozenset(generated_abi.HOSTED_PLATFORM_TYPE_NAMES),
    "typedefs": frozenset(generated_abi.HOSTED_PLATFORM_TYPEDEF_NAMES),
}
LABELS = tuple(row.label for row in generated_abi.TARGET_ROWS)
IOS = ("ios-aarch64", "ios-aarch64-simulator")
MACOS = ("macos-aarch64", "macos-x86_64")
LINUX = ("linux-aarch64", "linux-x86_64")
ANDROID = ("android-aarch64", "android-x86_64")
MSVC = "windows-aarch64-msvc"


def test_platform_snapshot_covers_supported_header_families() -> None:
    assert {
        "read",  # unistd.h
        "stat",  # sys/stat.h
        "getpwnam_r",  # pwd.h
        "regexec",  # regex.h
        "inet_pton",  # arpa/inet.h
        "explicit_bzero",  # supported Linux and Darwin libc seam
        "forkpty",  # canonical stdlib prototype outside the baseline headers
        "GetFileAttributesA",  # narrow Windows compatibility seam
        "btrc_gpu_dispatch",  # native runtime header
    } <= HOSTED_PLATFORM_FUNCTION_NAMES
    assert {
        "DIR",
        "pid_t",
        "pollfd",
        "regex_t",
        "sockaddr_storage",
        "BtrcGPUAsyncWaitOutcome",
    } <= HOSTED_PLATFORM_TYPE_NAMES
    assert {
        "environ",
        "in6addr_any",
        "optarg",
        "re_syntax_options",
        "tzname",
    } <= HOSTED_PLATFORM_OBJECT_NAMES
    assert {
        "BTRC_GPU_STORAGE",
        "EINVAL",
        "FILE_ATTRIBUTE_REPARSE_POINT",
        "O_CLOEXEC",
        "POLLIN",
        "WIFEXITED",
    } <= HOSTED_PLATFORM_MACROS


def test_platform_snapshot_contains_only_c_identifiers() -> None:
    for namespace in (
        HOSTED_PLATFORM_FUNCTION_NAMES,
        HOSTED_PLATFORM_TYPE_NAMES,
        HOSTED_PLATFORM_OBJECT_NAMES,
        HOSTED_PLATFORM_MACROS,
    ):
        assert namespace
        assert all(name.isascii() and name.isidentifier() for name in namespace)


def _unavailable(label: str, kind: str, name: str) -> bool:
    assert name in PLATFORM[kind], f"{name} is not a [platform] {kind[:-1]}"
    return name in UNAVAILABLE[label][kind]


def _manifest() -> HostedAbiManifest:
    return HostedAbiManifest.load(HOSTED_SPEC, RuntimeManifest.load(RUNTIME_SPEC))


# --- Every row has a table (platform-target-contract.md §2.2, §2.5) ---------------------------


def test_every_target_row_has_exactly_one_table() -> None:
    assert tuple(TARGETS) == LABELS
    assert len(LABELS) == 11
    for label, row in TARGETS.items():
        assert row.target == label
        assert row.source
        assert tuple(UNAVAILABLE[label]) == KINDS


def test_the_family_tree_is_the_documented_one() -> None:
    assert {name: row.parent for name, row in FAMILIES.items()} == {
        "android": "linux-kernel",
        "apple": None,
        "ios": "apple",
        "linux": "linux-kernel",
        "linux-kernel": None,
        "macos": "apple",
        "windows": None,
    }
    assert {label: row.family for label, row in TARGETS.items()} == {
        **dict.fromkeys(ANDROID, "android"),
        **dict.fromkeys(IOS, "ios"),
        **dict.fromkeys(LINUX, "linux"),
        **dict.fromkeys(MACOS, "macos"),
        **dict.fromkeys(("windows-aarch64", MSVC, "windows-x86_64"), "windows"),
    }
    assert all(row.family == name for name, row in FAMILIES.items())


def test_tables_are_subsets_of_platform_and_never_list_iso_c_or_runtime_names() -> None:
    runtime = {row.name for row in generated_abi.HOSTED_FUNCTION_ROWS if row.origin == "runtime"}
    iso_and_runtime = {
        "functions": set(generated_abi.HOSTED_FUNCTION_NAMES) - PLATFORM["functions"],
        "macros": set(generated_abi.HOSTED_MACRO_NAMES) - PLATFORM["macros"],
        "objects": set(generated_abi.HOSTED_OBJECT_NAMES) - PLATFORM["objects"],
        "types": set(generated_abi.HOSTED_TYPE_NAMES) - PLATFORM["types"],
        "typedefs": set(generated_abi.HOSTED_TYPEDEF_NAMES) - PLATFORM["typedefs"],
    }
    # ISO C names live in [names] only, so the subset rule alone keeps them off every row.
    assert {"malloc", "printf", "strlen", "fopen"} <= iso_and_runtime["functions"]
    assert not {"malloc", "printf", "strlen", "fopen"} & PLATFORM["functions"]
    for label, row in UNAVAILABLE.items():
        for kind in KINDS:
            listed = row[kind]
            assert listed <= PLATFORM[kind], (label, kind)
            assert not listed & iso_and_runtime[kind], (label, kind)
            assert not listed & runtime, (label, kind)
            assert not {name for name in listed if name.startswith(HostedAbiManifest.RUNTIME_PREFIXES)}, (label, kind)


def test_generated_tables_equal_the_spec_rows() -> None:
    document = tomllib.loads(HOSTED_SPEC.read_text())
    assert document["schema_version"] == 5
    families = document["platform_families"]
    assert [row["family"] for row in families] == list(FAMILIES)
    for row in families:
        generated = FAMILIES[row["family"]]
        assert generated.family == row["family"]
        assert generated.parent == row.get("parent")
        for kind in KINDS:
            assert row[f"unavailable_{kind}"] == sorted(getattr(generated, kind)), (row["family"], kind)
    rows = document["platform_targets"]
    assert [row["target"] for row in rows] == list(LABELS)
    for row in rows:
        generated = TARGETS[row["target"]]
        assert generated.family == row.get("family")
        assert generated.source == row["source"]
        for kind in KINDS:
            assert row[f"unavailable_{kind}"] == sorted(getattr(generated, kind)), (row["target"], kind)


def test_a_row_expands_to_its_own_names_and_its_family_chains() -> None:
    """The reference owner, the generator and a union read straight off the spec agree, kind by kind."""

    document = tomllib.loads(HOSTED_SPEC.read_text())
    families = {row["family"]: row for row in document["platform_families"]}
    expanded = {row.target: row for row in _manifest().platform_tree().expanded()}
    assert tuple(expanded) == LABELS
    for row in document["platform_targets"]:
        label = row["target"]
        chain = [row]
        above = row.get("family")
        while above is not None:
            chain.append(families[above])
            above = families[above].get("parent")
        assert expanded[label].family is None
        assert expanded[label].source == row["source"]
        for kind in KINDS:
            listed = [name for table in chain for name in table[f"unavailable_{kind}"]]
            # No table repeats a name its chain already lists, so the union is a disjoint one.
            assert len(listed) == len(set(listed)), (label, kind)
            assert UNAVAILABLE[label][kind] == frozenset(listed), (label, kind)
            assert getattr(expanded[label], kind) == tuple(sorted(listed)), (label, kind)
        assert HOSTED_ABI.platform_unavailable_names(label) == frozenset().union(*UNAVAILABLE[label].values())
    # A family is not a row: nothing is unavailable "on apple".
    assert HOSTED_ABI.platform_unavailable("apple") == dict.fromkeys(KINDS, frozenset())
    assert HOSTED_ABI.platform_unavailable_names("apple") == frozenset()


def test_apple_rows_record_the_pinned_xcode_extraction() -> None:
    """MAC-P1-05 uses the four rows extracted with pinned Xcode 27B52 and SDK 27.2."""

    for label in (*IOS, *MACOS):
        assert TARGETS[label].source.startswith("Xcode 27.2 (27B52); "), label
        assert "27.2.sdk" in TARGETS[label].source, label
    assert TARGETS[MSVC].source == "conservative copy pending runner extraction"
    for label in (*LINUX, *ANDROID, "windows-aarch64", "windows-x86_64"):
        assert "extracted" in TARGETS[label].source, label


@pytest.mark.parametrize(
    ("table", "field"),
    (
        *(("platform_families", kind) for kind in KINDS),
        ("platform_families", "parent"),
        ("platform_targets", "macros"),
        ("platform_targets", "family"),
        ("platform_targets", "source"),
    ),
)
def test_fingerprint_covers_the_availability_tables(table: str, field: str) -> None:
    """Every column of a family table and of a target table reaches the fingerprint."""

    manifest = _manifest()
    assert manifest.fingerprint == generated_abi.HOSTED_ABI_FINGERPRINT == HOSTED_ABI.fingerprint
    # The linux family lists names of every kind, and linux-aarch64 lists macros of its own.
    if table == "platform_families":
        row = next(row for row in manifest.platform_families if row.family == "linux")
    else:
        row = next(row for row in manifest.platform_targets if row.target == "linux-aarch64")
    value = getattr(row, field)
    assert value
    if field in ("parent", "family"):
        changed_value = None
    else:
        changed_value = value + " (changed)" if field == "source" else value[:-1]
    rows = tuple(replace(row, **{field: changed_value}) if item is row else item for item in getattr(manifest, table))
    assert replace(manifest, **{table: rows}).fingerprint != manifest.fingerprint
    tables = (SOURCE_ROOT / "compiler/btrc/generated/hosted_abi/Tables.btrc").read_text()
    assert f'self.fingerprint = "{manifest.fingerprint}";' in tables


# --- Spot names (§2.5; fork replaced by clock_settime in batch 57: iOS declares fork) -----------


def test_ios_rows_refuse_clock_settime_that_macos_declares() -> None:
    for label in IOS:
        assert _unavailable(label, "functions", "clock_settime"), label
    for label in MACOS:
        assert not _unavailable(label, "functions", "clock_settime"), label


def test_search_only_path_descriptors_are_linux_and_android_macros() -> None:
    for label in LABELS:
        assert _unavailable(label, "macros", "O_PATH") != label.startswith(("linux-", "android-")), label


def test_windows_api_names_are_unavailable_on_every_non_windows_row() -> None:
    for label in LABELS:
        windows = label.startswith("windows-")
        assert _unavailable(label, "functions", "GetFileAttributesA") != windows, label


def test_arc4random_uniform_exists_on_apple_and_android_but_not_linux_gnu() -> None:
    for label in (*MACOS, *IOS, *ANDROID):
        assert not _unavailable(label, "functions", "arc4random_uniform"), label
    for label in LINUX:
        assert _unavailable(label, "functions", "arc4random_uniform"), label


def test_explicit_bzero_exists_on_linux_and_on_no_android_api_level() -> None:
    for label in LINUX:
        assert not _unavailable(label, "functions", "explicit_bzero"), label
    # Bionic in NDK r29 declares explicit_bzero at no API level.
    for label in ANDROID:
        assert _unavailable(label, "functions", "explicit_bzero"), label


@pytest.mark.parametrize(
    ("kind", "name"),
    (
        ("functions", "regcomp"),
        ("functions", "regexec"),
        ("functions", "regerror"),
        ("functions", "regfree"),
        ("functions", "fnmatch"),
        ("functions", "glob"),
        ("functions", "globfree"),
        ("macros", "REG_EXTENDED"),
        ("macros", "REG_NOTBOL"),
        ("macros", "FNM_PATHNAME"),
        ("macros", "GLOB_NOMATCH"),
        ("types", "regex_t"),
        ("types", "regmatch_t"),
        ("types", "glob_t"),
    ),
)
def test_posix_matching_exists_on_every_row_but_msvc(kind: str, name: str) -> None:
    """The gnu Windows rows declare regex, fnmatch and glob through the overlay's
    first-party POSIX matching engine (src/runtime/windows-posix); MSVC builds have no overlay."""
    assert name in PLATFORM[kind]
    for label in LABELS:
        assert _unavailable(label, kind, name) == (label == MSVC), label


def test_environ_exists_on_linux_and_not_on_the_msvc_row() -> None:
    for label in LINUX:
        assert not _unavailable(label, "objects", "environ"), label
    assert _unavailable(MSVC, "objects", "environ")


@pytest.mark.parametrize(
    ("kind", "name"),
    (
        ("macros", "PATH_MAX"),
        ("macros", "STDIN_FILENO"),
        ("macros", "S_ISDIR"),
        ("macros", "O_ACCMODE"),
        ("macros", "timerisset"),
        ("types", "timezone"),
        ("objects", "daylight"),
        ("objects", "tzname"),
    ),
)
def test_msvc_row_refuses_mingw_posix_additions(kind: str, name: str) -> None:
    assert _unavailable(MSVC, kind, name)
    # The gnu sibling declares them through MinGW-w64, so only the MSVC row refuses them.
    assert not _unavailable("windows-aarch64", kind, name)


def test_msvc_row_is_at_least_as_strict_as_its_gnu_sibling() -> None:
    for kind in KINDS:
        assert UNAVAILABLE["windows-aarch64"][kind] <= UNAVAILABLE[MSVC][kind], kind


# --- Generator rules fail closed ----------------------------------------------------------------


def _first(document: dict, label: str) -> dict:
    return next(row for row in document["platform_targets"] if row["target"] == label)


def _family(document: dict, name: str) -> dict:
    return next(row for row in document["platform_families"] if row["family"] == name)


def _listed(table: dict, key: str, *names: str) -> None:
    """Add ``names`` to one list of a table, keeping it sorted."""

    table[key] = sorted({*table[key], *names})


def _rename_family(document: dict, old: str, new: str) -> None:
    """Rename one family and every reference to it, so only the name itself can be at fault."""

    for row in (*document["platform_families"], *document["platform_targets"]):
        for key in ("family", "parent"):
            if row.get(key) == old:
                row[key] = new


def _undeclared_by_ios(document: dict) -> str:
    """A ``[platform]`` function no table on an iOS row's chain lists, so a row could add it."""

    listed = {*_family(document, "ios")["unavailable_functions"], *_family(document, "apple")["unavailable_functions"]}
    return next(
        name
        for name in document["platform"]["functions"]
        if name not in listed and not name.startswith(HostedAbiManifest.RUNTIME_PREFIXES)
    )


def _add_mingw_family(document: dict) -> None:
    """Group the two gnu Windows rows, which share nothing beyond what the windows family lists."""

    mingw = {"family": "mingw", "parent": "windows", **{f"unavailable_{kind}": [] for kind in KINDS}}
    document["platform_families"].insert(6, mingw)
    for label in ("windows-aarch64", "windows-x86_64"):
        _first(document, label)["family"] = "mingw"


def _every_ios_row_lists(document: dict) -> None:
    for label in IOS:
        _listed(_first(document, label), "unavailable_functions", _undeclared_by_ios(document))


# linux-x86_64 is platform_targets[5], windows-aarch64-msvc is [9] and the linux family is platform_families[3].
PLATFORM_TARGET_VIOLATIONS = {
    "iso-c": (
        lambda document: _listed(_first(document, "linux-x86_64"), "unavailable_functions", "malloc"),
        r"platform_targets\['linux-x86_64'\]\.unavailable_functions lists names outside platform.functions: "
        r"\['malloc'\]",
    ),
    "runtime": (
        lambda document: _listed(_first(document, "linux-x86_64"), "unavailable_functions", "btrc_gpu_dispatch"),
        r"lists btrc runtime names, which are ported, not filtered: \['btrc_gpu_dispatch'\]",
    ),
    "wrong-kind": (
        lambda document: _first(document, "linux-x86_64").update(unavailable_objects=["EINVAL"]),
        "unavailable_objects lists names outside platform.objects",
    ),
    "unsorted": (
        lambda document: _first(document, MSVC).update(
            unavailable_typedefs=list(reversed(_first(document, MSVC)["unavailable_typedefs"]))
        ),
        r"platform_targets\[9\]\.unavailable_typedefs must be sorted",
    ),
    "repeated": (
        lambda document: _first(document, "linux-x86_64").update(unavailable_objects=["environ", "environ"]),
        "must not contain duplicates",
    ),
    "empty-source": (
        lambda document: _first(document, "linux-x86_64").update(source=""),
        "source must be a non-empty string",
    ),
    "missing-kind": (
        lambda document: _first(document, "linux-x86_64").pop("unavailable_types"),
        "missing platform_targets.5. keys: unavailable_types",
    ),
    "unknown-key": (
        lambda document: _first(document, "linux-x86_64").update(available_functions=["fork"]),
        "unknown platform_targets.5. keys: available_functions",
    ),
    "duplicate-row": (
        lambda document: document["platform_targets"].insert(5, copy.deepcopy(_first(document, "linux-x86_64"))),
        "platform_targets lists target 'linux-x86_64' more than once",
    ),
    "out-of-order": (
        lambda document: document["platform_targets"].reverse(),
        "platform_targets must be listed in target order",
    ),
    "none": (lambda document: document.update(platform_targets=[]), "platform_targets must be a non-empty array"),
    "unknown-family": (
        lambda document: _first(document, "linux-x86_64").update(family="linus"),
        r"platform_targets\['linux-x86_64'\]\.family names unknown family 'linus'",
    ),
    "empty-family": (
        lambda document: _first(document, "linux-x86_64").update(family=""),
        r"platform_targets\[5\]\.family must be a non-empty string",
    ),
    "row-repeats-family": (
        lambda document: _listed(
            _first(document, "ios-aarch64"),
            "unavailable_functions",
            _family(document, "ios")["unavailable_functions"][0],
        ),
        r"platform_targets\['ios-aarch64'\]\.unavailable_functions repeats names family 'ios' lists: \['",
    ),
    "row-repeats-ancestor": (
        lambda document: _listed(
            _first(document, "ios-aarch64"), "unavailable_macros", _family(document, "apple")["unavailable_macros"][0]
        ),
        r"platform_targets\['ios-aarch64'\]\.unavailable_macros repeats names family 'apple' lists: \['",
    ),
}

# The same list rules hold for a family table, and the tables form a canonical forest.
PLATFORM_FAMILY_VIOLATIONS = {
    "iso-c": (
        lambda document: _listed(_family(document, "linux"), "unavailable_functions", "malloc"),
        r"platform_families\['linux'\]\.unavailable_functions lists names outside platform.functions: \['malloc'\]",
    ),
    "runtime": (
        lambda document: _listed(_family(document, "linux"), "unavailable_functions", "btrc_gpu_dispatch"),
        r"platform_families\['linux'\]\.unavailable_functions lists btrc runtime names, which are ported, "
        r"not filtered: \['btrc_gpu_dispatch'\]",
    ),
    "wrong-kind": (
        lambda document: _listed(_family(document, "linux"), "unavailable_objects", "EINVAL"),
        r"platform_families\['linux'\]\.unavailable_objects lists names outside platform.objects",
    ),
    "unsorted": (
        lambda document: _family(document, "linux").update(
            unavailable_macros=list(reversed(_family(document, "linux")["unavailable_macros"]))
        ),
        r"platform_families\[3\]\.unavailable_macros must be sorted",
    ),
    "repeated": (
        lambda document: _family(document, "linux").update(unavailable_objects=["environ", "environ"]),
        "must not contain duplicates",
    ),
    "missing-kind": (
        lambda document: _family(document, "linux").pop("unavailable_types"),
        "missing platform_families.3. keys: unavailable_types",
    ),
    "unknown-key": (
        lambda document: _family(document, "linux").update(source="glibc"),
        "unknown platform_families.3. keys: source",
    ),
    "removals": (
        lambda document: _family(document, "linux").update(available_functions=["fork"]),
        "unknown platform_families.3. keys: available_functions",
    ),
    "not-a-name": (
        lambda document: _rename_family(document, "linux", "Linux"),
        r"platform_families\[3\]\.family is not a family name: 'Linux'",
    ),
    "target-name": (
        lambda document: _rename_family(document, "macos", "macos-aarch64"),
        r"platform_families\['macos-aarch64'\] has the name of a target",
    ),
    "duplicate-family": (
        lambda document: document["platform_families"].insert(3, copy.deepcopy(_family(document, "linux"))),
        "platform_families lists family 'linux' more than once",
    ),
    "out-of-order": (
        lambda document: document["platform_families"].reverse(),
        "platform_families must be listed in family order",
    ),
    "none": (
        lambda document: document.update(platform_families=[]),
        "platform_families must be a non-empty array",
    ),
    "unknown-parent": (
        lambda document: _family(document, "ios").update(parent="appel"),
        r"platform_families\['ios'\]\.parent names unknown family 'appel'",
    ),
    "own-parent": (
        lambda document: _family(document, "apple").update(parent="apple"),
        r"platform_families\['apple'\] is its own ancestor",
    ),
    "cycle": (
        lambda document: _family(document, "apple").update(parent="ios"),
        r"platform_families\['apple'\] is its own ancestor",
    ),
    "one-member": (
        lambda document: _first(document, "macos-x86_64").pop("family"),
        r"platform_families\['macos'\] groups fewer than two rows",
    ),
    "shares-nothing": (
        _add_mingw_family,
        r"platform_families\['mingw'\] lists no name",
    ),
    "family-repeats-parent": (
        lambda document: _listed(
            _family(document, "ios"), "unavailable_types", _family(document, "apple")["unavailable_types"][0]
        ),
        r"platform_families\['ios'\]\.unavailable_types repeats names family 'apple' lists: \['",
    ),
    "not-factored": (
        _every_ios_row_lists,
        r"platform_families\['ios'\]\.unavailable_functions omits names every member lists: \['",
    ),
}


@pytest.mark.parametrize("violation", tuple(PLATFORM_FAMILY_VIOLATIONS))
def test_platform_family_rules_fail_closed(violation: str, tmp_path: Path) -> None:
    mutate, message = PLATFORM_FAMILY_VIOLATIONS[violation]
    document = tomllib.loads(HOSTED_SPEC.read_text())
    mutate(document)
    with pytest.raises(HostedAbiManifestError, match=message):
        _load(document, tmp_path)


def test_a_spec_without_families_lists_every_row_in_full(tmp_path: Path) -> None:
    """Schema 4's shape is still a spec: the expanded rows, with no family table, mean the same."""

    manifest = _manifest()
    document = tomllib.loads(HOSTED_SPEC.read_text())
    del document["platform_families"]
    document["platform_targets"] = [
        {
            "target": row.target,
            **{f"unavailable_{kind}": list(getattr(row, kind)) for kind in KINDS},
            "source": row.source,
        }
        for row in manifest.platform_tree().expanded()
    ]
    flat = _load(document, tmp_path)
    assert flat.platform_families == ()
    assert flat.platform_tree().expanded() == manifest.platform_tree().expanded() == flat.platform_targets
    assert flat.fingerprint != manifest.fingerprint


@pytest.mark.parametrize("violation", tuple(PLATFORM_TARGET_VIOLATIONS))
def test_platform_target_rules_fail_closed(violation: str, tmp_path: Path) -> None:
    mutate, message = PLATFORM_TARGET_VIOLATIONS[violation]
    document = tomllib.loads(HOSTED_SPEC.read_text())
    mutate(document)
    with pytest.raises(HostedAbiManifestError, match=message):
        _load(document, tmp_path)


def _load(document: dict, tmp_path: Path) -> HostedAbiManifest:
    """Load a mutated hosted spec through the generator's own reader."""

    return _load_text(_toml(document), tmp_path)


def _load_text(text: str, tmp_path: Path) -> HostedAbiManifest:
    path = tmp_path / "hosted_abi.toml"
    path.write_text(text)
    return HostedAbiManifest.load(path, RuntimeManifest.load(RUNTIME_SPEC))


def _toml(document: dict) -> str:
    """A minimal TOML writer for the hosted spec's shapes (tables, arrays of tables, scalars, arrays)."""

    def value(item: object) -> str:
        if isinstance(item, bool):
            return "true" if item else "false"
        if isinstance(item, int):
            return str(item)
        if isinstance(item, str):
            return '"' + item.replace("\\", "\\\\").replace('"', '\\"') + '"'
        if isinstance(item, list):
            return "[" + ", ".join(value(element) for element in item) + "]"
        assert isinstance(item, dict)
        return "{ " + ", ".join(f"{key} = {value(element)}" for key, element in item.items()) + " }"

    lines = [f"{key} = {value(item)}" for key, item in document.items() if not isinstance(item, (dict, list))]
    lines += [f"{key} = {value(item)}" for key, item in document.items() if isinstance(item, list) and not item]
    for key, item in document.items():
        if isinstance(item, dict):
            lines.append(f"[{key}]")
            lines.extend(f"{name} = {value(element)}" for name, element in item.items())
        elif isinstance(item, list) and item:
            for table in item:
                lines.append(f"[[{key}]]")
                lines.extend(f"{name} = {value(element)}" for name, element in table.items())
    return "\n".join(lines) + "\n"


def test_toml_writer_round_trips_the_spec(tmp_path: Path) -> None:
    document = tomllib.loads(HOSTED_SPEC.read_text())
    assert _load(document, tmp_path).fingerprint == _manifest().fingerprint


@pytest.mark.parametrize(
    ("mutate", "message"),
    (
        (
            lambda rows: rows.pop(),
            r"hosted platform_targets lack a table for targets \['windows-x86_64'\]",
        ),
        (
            lambda rows: rows.append(replace(rows[-1], target="windows-x86_64-msvc")),
            r"hosted platform_targets name unknown targets \['windows-x86_64-msvc'\]",
        ),
    ),
)
def test_every_target_label_needs_exactly_one_table(mutate, message: str) -> None:
    """A missing extraction fails the generator, so no row can ship without a table."""

    manifest = _manifest()
    rows = list(manifest.platform_targets)
    mutate(rows)
    changed = replace(manifest, platform_targets=tuple(rows))
    with pytest.raises(HostedAbiManifestError, match=message):
        TargetManifest.load(TARGET_SPEC, changed)


# --- Landing an extraction (hosted-abi-families.md, fold-platform) --------------------------------


def test_the_checked_in_section_is_its_own_canonical_fold() -> None:
    text = HOSTED_SPEC.read_text()
    assert HostedAbiPlatformSection(text).folded() == text
    tree = _manifest().platform_tree()
    factored = tree.factored()
    assert (factored.families, factored.targets) == (tree.families, tree.targets)


def _fragment(row: HostedAbiPlatformTargetSpec, *notes: str) -> str:
    """One complete row as the extractor writes it (HostedPlatformExtractor.fragment)."""

    table = {
        "target": row.target,
        **{f"unavailable_{kind}": list(getattr(row, kind)) for kind in KINDS},
        "source": row.source,
    }
    return "".join(f"# {note}\n" for note in notes) + _toml({"platform_targets": [table]})


def test_folding_a_fragment_moves_only_what_the_row_changed(tmp_path: Path) -> None:
    """linux-x86_64 starts declaring a name every Linux and Android row lacked."""

    text = HOSTED_SPEC.read_text()
    before = {row.target: row for row in _manifest().platform_tree().expanded()}
    gained = _manifest().platform_families[4].macros[0]
    assert _manifest().platform_families[4].family == "linux-kernel"
    linux = before["linux-x86_64"]
    extracted = replace(
        linux, macros=tuple(name for name in linux.macros if name != gained), source="re-extracted for the test"
    )
    folded = HostedAbiPlatformSection(text).folded((_fragment(extracted, "a note the extractor wrote"),))

    section = text.index("# Per-target availability")
    assert folded[:section] == text[:section]
    manifest = _load_text(folded, tmp_path)
    after = {row.target: row for row in manifest.platform_tree().expanded()}
    assert after == {**before, "linux-x86_64": extracted}
    # The name left the family every row shared and went to the rows that still lack it.
    families = {row.family: row for row in manifest.platform_families}
    rows = {row.target: row for row in manifest.platform_targets}
    assert gained not in families["linux-kernel"].macros
    assert gained in families["android"].macros
    assert gained in rows["linux-aarch64"].macros
    assert gained not in rows["linux-x86_64"].macros
    assert {label: row.family for label, row in rows.items()} == {label: row.family for label, row in TARGETS.items()}
    # The fragment's note replaces the row's; every other row keeps the notes above its table.
    assert '# a note the extractor wrote\n[[platform_targets]]\ntarget = "linux-x86_64"\n' in folded
    assert "# glibc floor: 2.31 (zig's default for x86_64-linux-gnu)." not in folded
    assert "# glibc floor: 2.31 (zig's default for aarch64-linux-gnu)." in folded
    assert HostedAbiPlatformSection(folded).folded() == folded


def test_folding_canonicalizes_a_hand_edit_and_a_new_family(tmp_path: Path) -> None:
    """A row re-listing its family's names, and a family added by name only, fold to the canonical form."""

    manifest = _manifest()
    document = tomllib.loads(HOSTED_SPEC.read_text())
    before = {row.target: row for row in manifest.platform_tree().expanded()}
    _listed(
        _first(document, "ios-aarch64"), "unavailable_functions", *_family(document, "ios")["unavailable_functions"]
    )
    with pytest.raises(HostedAbiManifestError, match="repeats names family 'ios' lists"):
        _load(document, tmp_path)
    # Every Unix-like row lacks the Windows API names; a new root family over them holds those once.
    document["platform_families"].append({"family": "unix"})
    for name in ("apple", "linux-kernel"):
        _family(document, name)["parent"] = "unix"
    folded = _load_text(HostedAbiPlatformSection(_toml(document)).folded(), tmp_path)
    assert {row.target: row for row in folded.platform_tree().expanded()} == before
    families = {row.family: row for row in folded.platform_families}
    assert list(families) == sorted(families)
    assert "GetFileAttributesA" in families["unix"].functions
    old_families = {row.family: row for row in manifest.platform_families}
    for kind in KINDS:
        shared = set(getattr(families["unix"], kind))
        assert shared == set(getattr(old_families["apple"], kind)) & set(getattr(old_families["linux-kernel"], kind))
        for name in ("apple", "linux-kernel"):
            assert set(getattr(families[name], kind)) == set(getattr(old_families[name], kind)) - shared
    assert {row.target: row for row in folded.platform_targets} == {
        row.target: row for row in manifest.platform_targets
    }


@pytest.mark.parametrize(
    ("fragment", "message"),
    (
        ('[[platform_targets]]\ntarget = "linux-x86_64"\nfamily = "linux"\n', "missing platform_targets.0. keys"),
        ("[names]\nfunctions = []\n", r"holds more than platform_families and platform_targets tables: \['names'\]"),
        ('[[platform_families]]\nfamily = "bsd"\n', "an availability fragment holds only platform_targets tables"),
        ("[[platform_targets]\n", "cannot read an availability fragment"),
    ),
)
def test_folding_refuses_a_fragment_that_is_not_complete_rows(fragment: str, message: str) -> None:
    with pytest.raises(HostedAbiManifestError, match=message):
        HostedAbiPlatformSection(HOSTED_SPEC.read_text()).folded((fragment,))


def test_folding_refuses_a_fragment_row_that_names_a_family() -> None:
    row = _manifest().platform_tree().expanded()[5]
    fragment = _fragment(row).replace('target = "linux-x86_64"\n', 'target = "linux-x86_64"\nfamily = "linux"\n')
    with pytest.raises(HostedAbiManifestError, match="lists everything itself and names no family: 'linux-x86_64'"):
        HostedAbiPlatformSection(HOSTED_SPEC.read_text()).folded((fragment,))


def test_fold_platform_command_rewrites_the_spec_in_place(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "repository"
    spec = root / "src/language/hosted_abi.toml"
    spec.parent.mkdir(parents=True)
    spec.write_text(HOSTED_SPEC.read_text())
    command = CompilerCodegenCommand(root)
    assert command.run(["fold-platform"]) == 0
    assert spec.read_text() == HOSTED_SPEC.read_text()

    row = _manifest().platform_tree().expanded()[5]
    fragment = tmp_path / "linux-x86_64.toml"
    fragment.write_text(_fragment(replace(row, source="re-extracted for the test")))
    assert command.run(["fold-platform", "--fragment", str(fragment)]) == 0
    assert 'source = "re-extracted for the test"' in spec.read_text()
    assert _load_text(spec.read_text(), tmp_path).platform_tree().expanded()[5].source == "re-extracted for the test"
    assert [path.name for path in spec.parent.iterdir()] == ["hosted_abi.toml"]

    folded = spec.read_text()
    assert command.run(["fold-platform", "--fragment", str(tmp_path / "missing.toml")]) == 1
    assert "cannot read an availability table" in capsys.readouterr().err
    assert spec.read_text() == folded
    with pytest.raises(SystemExit):
        command.run(["check", "--fragment", str(fragment)])


# --- The self-hosted tables (GeneratedHostedAbiData.platformTarget and platformFamily) ------------


@pytest.fixture(scope="module")
def platform_driver(selfhost_driver) -> Path:
    return selfhost_driver(DRIVER, compile_flags=("-pedantic-errors",))


def test_self_hosted_tables_equal_the_reference_tables(platform_driver: Path) -> None:
    """The self-hosted rows equal the reference rows, and so does what each owner expands them into."""

    result = subprocess.run(
        [str(platform_driver), *LABELS, "linux-x86_64", "riscv64-linux"],
        capture_output=True,
        text=True,
        timeout=RUN_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr
    own: dict[tuple[str, str, str], set[str]] = {}
    names: dict[str, set[str]] = {}
    sources: dict[str, list[str]] = {}
    families: dict[str, str] = {}
    parents: dict[str, str] = {}
    missing = []
    for line in result.stdout.splitlines():
        table, name, record, *rest = line.split(" ", 3)
        assert record != "unmemoized", line
        if record == "missing":
            assert table == "target", line  # "family NAME missing": a chain names a family the data lacks
            missing.append(name)
        elif record == "source":
            sources.setdefault(name, []).append(rest[0])
        elif record == "family":
            families[name] = rest[0]
        elif record == "parent":
            parents[name] = rest[0]
        elif record == "names":
            names.setdefault(name, set()).add(rest[0])
        else:
            assert record == "own", line
            kind, value = rest[0].split(" ")
            own.setdefault((table, name, kind), set()).add(value)
    assert missing == ["riscv64-linux"]
    assert sources == {label: [TARGETS[label].source] * (2 if label == "linux-x86_64" else 1) for label in LABELS}
    assert families == {label: row.family for label, row in TARGETS.items() if row.family is not None}
    assert parents == {name: row.parent for name, row in FAMILIES.items() if row.parent is not None}
    for kind in KINDS:
        for label, row in TARGETS.items():
            assert own.get(("target", label, kind), set()) == set(getattr(row, kind)), (label, kind)
        for name, row in FAMILIES.items():
            assert own.get(("family", name, kind), set()) == set(getattr(row, kind)), (name, kind)
    assert {key[:2] for key in own} <= {
        *(("target", label) for label in LABELS),
        *(("family", name) for name in FAMILIES),
    }
    for label in LABELS:
        # The self-hosted owner's set, and the same union taken over the rows the driver printed.
        assert names[label] == HOSTED_ABI.platform_unavailable_names(label), label
        chain = [("target", label)]
        family = families.get(label)
        while family is not None:
            chain.append(("family", family))
            family = parents.get(family)
        for kind in KINDS:
            expanded = set().union(*(own.get((*table, kind), set()) for table in chain))
            assert expanded == UNAVAILABLE[label][kind], (label, kind)
    assert "riscv64-linux" not in names
