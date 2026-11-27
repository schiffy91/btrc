# Hosted ABI availability families (schema 5)

`src/language/hosted_abi.toml` schema 4 gave each of the 11 target rows five complete lists of the `[platform]` names its C compile does not declare. Rows of one OS family repeat almost all of each other: the 11 rows held 16,761 list entries, and 5,299 are enough to say the same thing. Schema 5 adds a family layer that holds the shared names once. It also lets a `[[functions]]` record leave out four fields whose value is fixed or nearly always the default.

| File | Lines before | Lines after |
|---|---|---|
| `src/language/hosted_abi.toml` | 33,762 | 20,845 |
| `src/compiler/python/abi/generated.py` | 36,715 | 21,140 |
| `src/compiler/btrc/generated/hosted_abi/Tables.btrc` | 35,390 | 19,215 |

This document is the contract for that change: the schema, the expansion rule, the generator rules, how each compiler reads the tables, and what does not change. [`platform-target-contract.md`](platform-target-contract.md) §2 still owns what the tables mean, how rows are extracted and how the optimizers use them.

## What changes and what does not

| | Schema 4 | Schema 5 |
|---|---|---|
| `[[platform_targets]]` lists | every unavailable name of the row | only the names the row's family chain does not already list |
| `[[platform_targets]].family` | none | optional: the family the row belongs to |
| `[[platform_families]]` | none | one table per family: the names every member lacks |
| `[[functions]]` | `parameters_known`, `variadic`, `return_effect`, `raw_lifetime` required | each omitted when it has its default |
| Generated tables | one complete row per target | family rows and target rows, as the spec has them |
| Expansion | none needed | in each compiler's hosted-ABI owner |

Unchanged:

- `[provenance]`, `[limits]`, `[names]`, `[platform]`, and every rule about them.
- The meaning of a row: for every target and every kind, the expanded list is exactly the schema 4 list. `tests/unit/python/test_hosted_abi_platform_names.py` pins the same spot names as before, against the expanded tables.
- What the optimizers refuse and the diagnostic they print (platform-target-contract.md §2.4). They still ask the owner for one identifier set per target.
- The extractor (`src/runtime/link_plan/hosted_platform.py`) and its fragment: one complete `[[platform_targets]]` table for one row, with no `family` key. A complete row with no family is a valid schema 5 row, so the fragment is the expanded form of a row.
- `targets.toml` and the rule that the target rows and the availability rows carry exactly the same labels.

## Schema

```toml
schema_version = 5

[[platform_families]]
family = "apple"
unavailable_functions = ["..."]     # names no Apple row declares
unavailable_macros = ["..."]
unavailable_objects = ["..."]
unavailable_types = ["..."]
unavailable_typedefs = ["..."]

[[platform_families]]
family = "ios"
parent = "apple"                    # optional
unavailable_functions = ["clock_settime", "..."]   # beyond what apple lists
unavailable_macros = ["..."]
unavailable_objects = []
unavailable_types = ["..."]
unavailable_typedefs = []

[[platform_targets]]
target = "ios-aarch64"              # a targets.toml label
family = "ios"                      # optional
unavailable_functions = []          # beyond what ios and apple list
unavailable_macros = []
unavailable_objects = []
unavailable_types = []
unavailable_typedefs = []
source = "Xcode 27.2 (27B52); ..."
```

A family is a factoring device and nothing else. No compiler selects on a family name, no diagnostic prints one, and `targets.toml` does not know them. Families form a forest: a family has at most one parent.

The tree today:

```text
apple                 ios, macos
  ios                 ios-aarch64, ios-aarch64-simulator
  macos               macos-aarch64, macos-x86_64
linux-kernel          android, linux
  android             android-aarch64, android-x86_64
  linux               linux-aarch64, linux-x86_64
windows               windows-aarch64, windows-aarch64-msvc, windows-x86_64
```

`windows-aarch64-msvc` sits in `windows` because its conservative table is a superset of its gnu sibling's (platform-target-contract.md §2.3), so the family holds the MinGW list and the MSVC row adds 259 names.

## Expansion rule

For a target `T`, let `chain(T)` be its family, that family's parent, and so on until a family with no parent. `chain(T)` is empty when `T` names no family. For each kind `K` of `functions`, `macros`, `objects`, `types`, `typedefs`:

```text
unavailable_K(T) = own_K(T) ∪ own_K(F1) ∪ own_K(F2) ∪ ...     for F1, F2, ... in chain(T)
unavailable(T)   = unavailable_functions(T) ∪ ... ∪ unavailable_typedefs(T)
```

`own_K` is the list the table itself spells. The rule is a plain union, so it has no order of application, and a family can only add names to its members. There are no removals. A family lists a name only if every member lacks it; when one member starts to declare the name, the name leaves the family list and moves to the lists of the members that still lack it.

## Generator rules

`HostedAbiManifest` in `src/compiler/codegen/hosted_abi.py` loads and validates the spec. Every rule fails the generator with a message that names the table, the key and the offending names.

Families:

1. `platform_families` is optional at the root. When present it is a non-empty array of tables.
2. A family table has exactly the keys `family`, the five `unavailable_*` lists, and optionally `parent`. A missing or unknown key is an error.
3. `family` matches `[a-z][a-z0-9]*(-[a-z0-9]+)*`. Family names are unique and the tables are listed in name order.
4. A family name is not a target label.
5. `parent` names another family in the spec. A family is never its own ancestor, so the parents form no cycle.
6. A family groups at least two rows, counting its member targets and its child families, and lists at least one name. A family with one child, or with nothing to share, would be indirection only.

Targets (rules 7 and 8 are schema 4's, unchanged):

7. Target labels are unique, listed in label order, and exactly the `targets.toml` labels.
8. `source` is a non-empty string.
9. `family`, when present, names a family in the spec.

Lists, on family and target tables alike (rule 10 is schema 4's):

10. Each list is sorted, has no duplicate, holds only identifiers, is a subset of the matching `[platform]` list, and names no btrc runtime name.
11. No repeat along a chain: a table never lists, for a kind, a name that one of its ancestors lists for that kind.
12. Factoring is maximal: for each family and kind, no name is in the own lists of all of the family's children. Such a name belongs on the family.

The messages, with the table, key and first five offending names filled in:

| Rule | Message |
|---|---|
| 2 | `unknown platform_families[3] keys: ...`, `missing platform_families[3] keys: ...` |
| 3 | `platform_families[3].family is not a family name: 'Linux'`, `platform_families lists family 'linux' more than once`, `platform_families must be listed in family order` |
| 4 | `platform_families['macos-aarch64'] has the name of a target` |
| 5 | `platform_families['ios'].parent names unknown family 'appel'`, `platform_families['apple'] is its own ancestor` |
| 6 | `platform_families['macos'] groups fewer than two rows`, `platform_families['mingw'] lists no name` |
| 9 | `platform_targets['linux-x86_64'].family names unknown family 'linus'` |
| 10 | `platform_families[3].unavailable_macros must be sorted`, `... must not contain duplicates`, `platform_families['linux'].unavailable_functions lists names outside platform.functions: ['malloc']`, `... lists btrc runtime names, which are ported, not filtered: [...]` |
| 11 | `platform_targets['ios-aarch64'].unavailable_functions repeats names family 'ios' lists: [...]` |
| 12 | `platform_families['ios'].unavailable_functions omits names every member lists: [...]` |

A table that fails while it is being read is named by its position (`platform_families[3]`), because its name may be the fault. A table that fails afterwards is named by its `family` or `target`.

Rules 6, 11 and 12 make the spec canonical. For a given tree and a given meaning (the expanded lists), exactly one spelling passes. A reviewer reading a diff therefore knows that a name which moved changed either the tree or what some row declares. Rule 11 says a name appears at most once on the path from a root to a target. Rule 12, applied at every family, then says each name sits as high on that path as it can. The canonical lists are, for family `F` with member targets `M(F)`:

```text
common_K(F) = ⋂ unavailable_K(T) for T in M(F)
own_K(F)    = common_K(F) − common_K(parent(F))        (common_K(F) for a root)
own_K(T)    = unavailable_K(T) − common_K(family(T))   (unavailable_K(T) with no family)
```

`HostedAbiPlatformTree` owns both directions: `expanded()` applies the expansion rule, `refactored(rows)` applies these equations to complete rows, and `factored()` is `refactored(expanded())`. For a spec that passes the rules, `factored()` returns the same lists; the test suite checks that on the checked-in spec.

### `[[functions]]` defaults

| Key | When omitted | Rule |
|---|---|---|
| `parameters_known` | `true` | |
| `variadic` | `false` | |
| `raw_lifetime` | `false` | |
| `return_effect` | `"value"` | may be omitted only when `result.pointer_depth` is 0. A pointer result must spell its effect. |
| `realtime_effect` | `"unknown"` | already optional in schema 4 |

A scalar result has only one legal effect, `value`, so omitting it loses nothing. A pointer result has a real choice about lifetime, so it stays explicit: `functions[7] has a pointer result and must spell return_effect`. For a pointer result `return_effect = "value"` is therefore a choice and not a default. A record that spells a default is refused (`functions[7].variadic repeats its default; omit it`), so the 395 records keep one style. `parameters` stays required, also when empty, and an opaque signature still says `parameters_known = false`. The loaded `HostedAbiFunctionSpec` values are the same as before for every record. The type shapes inside a record (`pointer_depth = 0`, `is_const = false`) keep every key: dropping them would shorten lines but remove none.

## Fingerprint

`HostedAbiManifest.fingerprint` covers the family tables and the target tables as the spec spells them (names, parents, family references, own lists, sources), plus `schema_version`. Any edit to either array changes it. Schema 5 changes the value once because the payload changed shape.

## Generated forms

The generated modules stay data. They carry the family rows and the target rows as the spec has them and no expanded table.

Python (`src/compiler/python/abi/generated.py`):

- `GeneratedPlatformFamilyRow(family, parent, functions, macros, objects, types, typedefs)`, with `parent` a name or `None`.
- `GeneratedPlatformTargetRow(target, family, functions, macros, objects, types, typedefs, source)`, with `family` a name or `None`. The five sets hold the row's own names only.
- `HOSTED_PLATFORM_FAMILIES` and `HOSTED_PLATFORM_TARGETS`, immutable mappings keyed by family name and by label.
- `HOSTED_PLATFORM_UNAVAILABLE` is gone. A stale reader fails on import instead of reading a partial set.
- `GeneratedHostedFunctionRow` declares defaults for every field after `parameters`, and a row spells only the fields that differ.

btrc (`src/compiler/btrc/generated/hosted_abi/Tables.btrc`):

- `GeneratedPlatformFamilyRow` (`family`, `parent`, five `Map<string, bool>`) and `GeneratedPlatformTargetRow` (`target`, `family`, `source`, five `Map<string, bool>`). An absent `parent` or `family` is `""`, as every optional string in this module is.
- `GeneratedHostedAbiData.platformFamily(string name)` and `platformTarget(string label)`. Each builds one row on first use and memoizes it, in small methods like the other tables. `platformUnavailable` is gone for the same reason as its Python counterpart.
- `GeneratedHostedFunctionRow`'s constructor takes `name`, `origin`, `result` and `parameters` and sets the remaining fields to the same defaults as the Python row (`semanticResult` starts as `result`, as before for a row without one). A row that differs assigns the fields after construction. The fields and what they hold are unchanged, so `HostedAbi.btrc` reads them as before.

## The owners

Expansion belongs to each compiler's hosted-ABI owner. Both implement the expansion rule the same way: start from the target row, then walk `family`, `parent`, `parent` until there is none, adding each table's names.

- **Python**, `HostedAbiRepository` in `src/compiler/python/abi/hosted.py`:
  - `platform_unavailable(label)` returns the five expanded sets by kind, memoized. An unknown label has five empty sets.
  - `platform_unavailable_names(label)` returns the union of those five, as before. The optimizer reads only this.
- **btrc**, `HostedAbiRepository` in `src/compiler/btrc/analyzer/HostedAbi.btrc`:
  - `platformUnavailableNames(label)` returns the same union, memoized, as before. It adds the five maps of the target row and of each family in the chain. `Pipeline.btrc` and `ModuleUnits.btrc` call it unchanged.

Both owners fail closed when a chain names a family the generated tables lack (Python raises `ValueError`, btrc throws). The generator rules make that unreachable, and the generated-source gate keeps the tables equal to the generator's output. Neither owner checks for a cycle, for the same reason.

The btrc owner has no per-kind view because nothing in the compiler reads one. The per-kind parity is still tested: the driver `tests/unit/python/fixtures/PlatformUnavailableDriver.btrc` prints the raw family and target rows and the owner's union, and the test expands the raw rows itself and compares all of it with the Python tables and the generator's `expanded()`.

## Landing an extraction

The extractor still writes one complete table per row. `fold-platform` merges fragments into the spec and rewrites the availability section in canonical form:

```sh
python3 -m src.runtime.link_plan.hosted_platform --target linux-x86_64 --output build/hosted-platform
python3 -m src.compiler.codegen.main fold-platform --fragment build/hosted-platform/linux-x86_64.toml
python3 -m src.compiler.codegen.main generate
```

`fold-platform`:

1. reads the tree from the spec's `family` and `parent` keys and expands every row along its chain. It tolerates lists that are not canonical, so it also normalizes a hand edit;
2. replaces the rows that the fragments name with the fragments' complete lists, `source` and leading comments. A fragment for a label the spec lacks becomes a row with no family;
3. computes the canonical lists with `HostedAbiPlatformTree.refactored()`;
4. rewrites everything from the availability section's header comment to the end of the file. The bytes before the section are untouched. Each row keeps the comment lines directly above its table.

The section is the tail of the file and holds only these two arrays. `fold-platform` refuses a spec where another table follows the first availability table, and a fragment that holds anything but complete `[[platform_targets]]` tables. It writes the spec through a staged file, so a refusal leaves the spec as it was.

To change the tree, edit the `family` and `parent` keys (a new family needs only its `family` line), then run `fold-platform` with no fragment. The generator's rules check the result on the next `generate` or `check`.

## Equivalence at the change

The schema 4 spec at `12fe46dbf` and the schema 5 spec were compared when this landed. The old loader read the old spec and the new loader read the new one:

- for all 11 targets, each of the five expanded lists and the `source` are identical (16,761 entries expanded from 5,299);
- `[provenance]`, `[limits]`, `[names]` and `[platform]` are identical, and all 395 `[[functions]]` records load to the same values (1,515 default keys left the file);
- the old Python module's `HOSTED_PLATFORM_UNAVAILABLE` rows equal `HostedAbiRepository.platform_unavailable` for every label and kind, the 395 function rows are equal field by field, and every other constant but the fingerprint is equal;
- a driver built from the new `.btrc` sources prints rows that expand to the old lists, an owner set equal to the old union, and function rows equal to the old ones.

## Alternatives not taken

- **Removals** (a target naming family names it does declare). They would save nothing here, because the family lists are intersections. They would add an order of application, a rule for a removal that is not in the family list, and a second spelling for the same meaning.
- **Several parents per row.** Names that only Apple declares are missing from both `linux-kernel` and `windows` (1,147 entries), and a shared mixin would list them once. A graph of families needs path-independent rules for repeats and has no unique canonical form. The tree already removes 68% of the entries.
- **One list instead of five kinds.** Every name is unavailable in each kind it has or in none (platform-target-contract.md §2.3), so the kinds could be derived from `[platform]`. That would change the extractor's fragment and save only the typedef duplicates (505 entries).
- **Expanding in the generator.** The generated modules would stay as large as they were, which is the cost this change removes.

## Tests

No test was dropped. The ones that read the tables now read them through the owners or compare the raw rows with the spec:

- `tests/unit/python/test_hosted_abi_platform_names.py`:
  - every target has one row, and the tree is the one above;
  - expanded lists are subsets of `[platform]` and hold no ISO C or runtime name;
  - generated family and target rows equal the spec rows;
  - the Python owner's expansion, `HostedAbiPlatformTree.expanded()` and a union read straight off the spec agree for every row and kind;
  - the spot names (`clock_settime`, `O_PATH`, `GetFileAttributesA`, the POSIX matching names, the MSVC row), unchanged, against the expanded sets;
  - the fingerprint covers every column of a family table and of a target table;
  - each generator rule above fails closed, for target tables and for family tables;
  - a spec with no family table and complete rows still loads and means the same;
  - `fold-platform` reproduces the checked-in section, folds a fragment, normalizes a hand edit and refuses a fragment that is not complete rows;
  - the self-hosted rows equal the reference rows, and the self-hosted owner's set equals the reference owner's for every label.
- `tests/unit/btrc/test_hosted_availability.py`: the single-identifier-set invariant per row, on the expanded sets. Its compile probes are unchanged.
- `tests/unit/btrc/test_c_tag_alias_contract.py`: the owner no longer lists a typedef-name table in place, so the scan needs no exemption.
- `tests/unit/python/test_hosted_abi_contract.py`:
  - the `[[functions]]` defaults: every record loads as its spelled keys plus the defaults, a spelled default is refused, and a pointer result spells its effect;
  - new: the driver `tests/unit/python/fixtures/HostedFunctionRowsDriver.btrc` prints every column of every self-hosted function row, and the test compares them with the Python rows. Both renderings now fill in defaults, and this is the check that they fill in the same ones;
  - its other tests are unchanged and still regenerate `Tables.btrc` and read the function rows through the owner.
