# Hosted ABI availability families (schemas 5 and 6)

`src/language/hosted_abi.toml` schema 4 gave each of the 11 target rows five complete lists of the `[platform]` names its C compile does not declare. Rows of one OS family repeat almost all of each other: the 11 rows held 16,761 list entries, and 5,300 are enough to say the same thing. Schema 5 adds a family layer that holds the shared names once. It also stops spelling two things the rest of the spec already determines: four `[[functions]]` fields at their defaults, and `names.owned`, which is the union of four other lists.

| File | Lines before | Lines after |
|---|---|---|
| `src/language/hosted_abi.toml` | 33,762 | 16,870 |
| `src/compiler/python/abi/generated.py` | 36,715 | 17,162 |
| `src/compiler/btrc/generated/hosted_abi/Tables.btrc` | 35,390 | 15,244 |

This document is the contract for that change: the schema, the expansion rule, the generator rules, how each compiler reads the tables, and what does not change. [`platform-target-contract.md`](platform-target-contract.md) §2 still owns what the tables mean, how rows are extracted and how the optimizers use them.

## What changes and what does not

| | Schema 4 | Schema 5 |
|---|---|---|
| `[[platform_targets]]` lists | every unavailable name of the row | only the names the row's family chain does not already list |
| `[[platform_targets]].family` | none | optional: the family the row belongs to |
| `[[platform_families]]` | none | one table per family: the names every member lacks |
| `[[functions]]` | `parameters_known`, `variadic`, `return_effect`, `raw_lifetime` required | each omitted when it has its default |
| `names.owned` | spelled, and required to equal a union | not spelled; derived |
| Generated tables | one complete row per target, and the owned names | family rows and target rows as the spec has them; no owned names |
| Expansion and the owned union | none needed | in each compiler's hosted-ABI owner |

Unchanged:

- `[provenance]`, `[limits]`, `[platform]`, every other `[names]` list, and every rule about them.
- The meaning of a row: for every target and every kind, the expanded list is exactly the schema 4 list. `tests/unit/python/test_hosted_abi_platform_names.py` pins the same spot names as before, against the expanded tables.
- The owned names: the derived set is the 3,967 names schema 4 spelled.
- What the optimizers refuse and the diagnostic they print (platform-target-contract.md §2.4). They still ask the owner for one identifier set per target.
- The extractor (`src/runtime/link_plan/hosted_platform.py`) and its fragment: one complete `[[platform_targets]]` table for one row, with no `family` key. A complete row with no family is a valid schema 5 row, so the fragment is the expanded form of a row.
- `targets.toml` and the rule that the target rows and the availability rows carry exactly the same labels.

## Schema

```toml
schema_version = 6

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

The forest today:

```text
apple                 ios, macos-aarch64, macos-x86_64
  ios                 ios-aarch64, ios-aarch64-simulator
linux-kernel          android, linux
  android             android-aarch64, android-x86_64
  linux               linux-aarch64, linux-x86_64
windows               windows-aarch64, windows-aarch64-msvc, windows-x86_64
```

- `windows-aarch64-msvc` sits in `windows` because its conservative table is a superset of its gnu sibling's (platform-target-contract.md §2.3), so the family holds the MinGW list and the MSVC row adds 259 names.
- The two macOS rows sit directly under `apple`. They share one name beyond what every Apple row lacks (`mkstemp_dprotected_np`). A `macos` family would hold that one name, cost more lines than it saves, and stop being a legal family the day an extraction drops the name. The smallest family, `ios`, holds 11 names.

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

The messages, with the table, key and the offending names filled in (the first five when there are more):

| Rule | Message |
|---|---|
| 2 | `unknown platform_families[3] keys: ...`, `missing platform_families[3] keys: ...` |
| 3 | `platform_families[3].family is not a family name: 'Linux'`, `platform_families lists family 'linux' more than once`, `platform_families must be listed in family order` |
| 4 | `platform_families['ios-aarch64'] has the name of a target` |
| 5 | `platform_families['ios'].parent names unknown family 'appel'`, `platform_families['apple'] is its own ancestor` |
| 6 | `platform_families['ios'] groups fewer than two rows`, `platform_families['mingw'] lists no name` |
| 9 | `platform_targets['linux-x86_64'].family names unknown family 'linus'` |
| 10 | `platform_families[3].unavailable_macros must be sorted: 'AF_ALG' follows 'AF_APPLETALK'`, `... must not contain duplicates: ['environ']`, `... contains an invalid identifier: ['not-a-name']`, `platform_families['linux'].unavailable_functions lists names outside platform.functions: ['malloc']`, `... lists btrc runtime names, which are ported, not filtered: [...]` |
| 11 | `platform_targets['ios-aarch64'].unavailable_functions repeats names family 'ios' lists: [...]` |
| 12 | `platform_families['ios'].unavailable_functions omits names every member lists: [...]` |

A table that fails while it is being read is named by its position (`platform_families[3]`), because its name may be the fault. A table that fails afterwards is named by its `family` or `target`. Rule 4's message can only name a label without an underscore, because rule 3 refuses the others first.

Rules 6, 11 and 12 make the spec canonical: for a given forest and a given meaning (the expanded lists), at most one spelling passes. A reviewer reading a diff therefore knows that a name which moved changed either the forest or what some row declares. Rule 11 says a name appears at most once on the path from a root to a target. Rule 12, applied at every family, then says each name sits as high on that path as it can. That spelling is, for family `F` with member targets `M(F)`:

```text
common_K(F) = ⋂ unavailable_K(T) for T in M(F)
own_K(F)    = common_K(F) − common_K(parent(F))        (common_K(F) for a root)
own_K(T)    = unavailable_K(T) − common_K(family(T))   (unavailable_K(T) with no family)
```

It passes unless rule 6 refuses the forest itself: a family whose members share nothing beyond its parent has no passing spelling, and the fix is to move its rows (see [Landing an extraction](#landing-an-extraction)).

`HostedAbiPlatformTree` owns both directions: `expanded()` applies the expansion rule, `factoring(parents, rows)` applies these equations to complete rows placed in a forest, and `factored()` applies them to the tree's own rows. For a spec that passes the rules, `factored()` returns the same lists; the test suite checks that on the checked-in spec.

### `[[functions]]` defaults

| Key | When omitted | Rule |
|---|---|---|
| `parameters_known` | `true` | |
| `variadic` | `false` | |
| `return_effect` | `"value"` | may be omitted only when `result.pointer_depth` is 0. A pointer result must spell its effect. |
| `raw_lifetime` | `false` | a record with a `consume` pointer parameter must spell it, unless the function is in `names.runtime_adopting_helpers`. |
| `realtime_effect` | `"unknown"` | already optional in schema 4 |
| `callback_capable` | `false` | schema 6; see below |

The two guarded keys follow one principle: where the author has a real choice about lifetime, the record says which, and where the rest of the record leaves only one legal value, the record says nothing.

- **`return_effect`.** A scalar result has only one legal effect, `value`, so omitting it loses nothing. A pointer result has a choice, so it stays explicit: `functions[7] has a pointer result and must spell return_effect`. For a pointer result `return_effect = "value"` is therefore a choice and not a default.
- **`raw_lifetime`.** `true` is what turns on the raw-lifetime call checks, so `false` is the permissive side. A record that takes a pointer away from its caller has the choice and spells it: `functions[7] consumes a pointer and must spell raw_lifetime`. There `raw_lifetime = false` is a choice and not a default. A runtime-adopting helper is the one consumer that cannot have a raw lifetime (the generator already refuses it), so for it the key has only its default. A record that consumes no pointer cannot be `true` either.

**Schema 6** adds one key to this layer and changes nothing else: `callback_capable`. It is `true` on a function that can run btrc code before it returns: `bsearch`, `glob` and `qsort` call the callback they are passed, and `fork`, `forkpty`, `kill` and `raise` run registered handlers synchronously. A call to one can come back with the thread's error pending, so error-return lowering follows it with a guard ([error-return-exceptions.md](error-return-exceptions.md), section 4.3). The key is spelled on the concrete record and never on a family. The generator refuses it on a `realtime_effect = "safe"` record and on a record whose origin is `runtime`, because a runtime helper states its effect in its runtime manifest row (`error_effect`). `HostedAbiRepository.callback_capable(name)` answers for the reference compiler, and the self-hosted row carries the column `callbackCapable`.

Removing the compiler's jump-buffer runtime leaves the hosted C declarations
from `<setjmp.h>` available on targets that provide them. BTRC `throw` uses
the pending-error runtime in `src/runtime/core/errors.c`.

A record that spells a default is refused (`functions[7].variadic repeats its default; omit it`), so the 395 records keep one style. `parameters` stays required, also when empty, and an opaque signature still says `parameters_known = false`. The loaded `HostedAbiFunctionSpec` values are the same as before for every record. The type shapes inside a record (`pointer_depth = 0`, `is_const = false`) keep every key: dropping them would shorten lines but remove none.

### `names.owned`

Schema 4 spelled the 3,967 owned names and required the list to equal the union of `names.functions`, `names.macros`, `names.objects` and `names.types`. Schema 5 drops the key. A spec that spells it is refused (`unknown names keys: owned`), so the list cannot drift from the four it is made of. `HostedAbiNameSets.owned` is that union, sorted, for the generator's own checks, and it is not part of the fingerprint payload because the four lists are.

## Fingerprint

`HostedAbiManifest.fingerprint` covers the family tables and the target tables as the spec spells them (names, parents, family references, own lists, sources), plus `schema_version`. Any edit to either array changes it. Schema 5 changes the value once because the payload changed shape.

## Generated forms

The generated modules stay data. They carry the family rows and the target rows as the spec has them, no expanded table and no owned names.

Python (`src/compiler/python/abi/generated.py`):

- `GeneratedPlatformFamilyRow(family, parent, functions, macros, objects, types, typedefs)`, with `parent` a name or `None`.
- `GeneratedPlatformTargetRow(target, family, functions, macros, objects, types, typedefs, source)`, with `family` a name or `None`. The five sets hold the row's own names only.
- `HOSTED_PLATFORM_FAMILIES` and `HOSTED_PLATFORM_TARGETS`, immutable mappings keyed by family name and by label.
- `HOSTED_PLATFORM_UNAVAILABLE` and `HOSTED_OWNED_NAMES` are gone. A stale reader fails on import instead of reading a partial set.
- `GeneratedHostedFunctionRow` declares defaults for every field after `parameters`, and a row spells only the fields that differ.

btrc (`src/compiler/btrc/generated/hosted_abi/Tables.btrc`):

- `GeneratedPlatformFamilyRow` (`family`, `parent`, five `Map<string, bool>`) and `GeneratedPlatformTargetRow` (`target`, `family`, `source`, five `Map<string, bool>`). An absent `parent` or `family` is `""`, as every optional string in this module is.
- `GeneratedHostedAbiData.platformFamily(string name)` and `platformTarget(string label)`. Each builds one row on first use and memoizes it, in small methods like the other tables. `platformUnavailable` is gone for the same reason as its Python counterpart.
- `objectNames()` joins `functionNames()`, `macroNames()` and `typeNames()`, and `ownedNames()` is gone.
- `GeneratedHostedFunctionRow`'s constructor takes `name`, `origin`, `result` and `parameters` and sets the remaining fields to the same defaults as the Python row (`semanticResult` starts as `result`, as before for a row without one). A row that differs assigns the fields after construction. The fields and what they hold are unchanged, so `HostedAbi.btrc` reads them as before.

## The owners

Expansion belongs to each compiler's hosted-ABI owner. Both implement the expansion rule the same way: start from the target row, then walk `family`, `parent`, `parent` until there is none, adding each table's names.

- **Python**, `HostedAbiRepository` in `src/compiler/python/abi/hosted.py`:
  - `platform_unavailable(label)` returns the five expanded sets by kind, memoized. An unknown label has five empty sets.
  - `platform_unavailable_names(label)` returns the union of those five, as before. The optimizer reads only this.
- **btrc**, `HostedAbiRepository` in `src/compiler/btrc/analyzer/HostedAbi.btrc`:
  - `platformUnavailableNames(label)` returns the same union, memoized, as before. It adds the five maps of the target row and of each family in the chain. `Pipeline.btrc` and `ModuleUnits.btrc` call it unchanged.

Both owners fail closed when a chain names a family the generated tables lack (Python raises `ValueError`, btrc throws, with the same text). The generator rules make that unreachable, and the generated-source gate keeps the tables equal to the generator's output. Neither owner checks for a cycle, for the same reason.

The btrc owner has no per-kind view because nothing in the compiler reads one. The per-kind parity is still tested: the driver `tests/unit/python/fixtures/PlatformUnavailableDriver.btrc` prints the raw family and target rows and the owner's union, and the test expands the raw rows itself and compares all of it with the Python tables and the generator's `expanded()`.

The owned names are taken the same way on both sides, as the union of the hosted function, macro, object and type names:

- **Python**: `HostedAbiRepository.owned_names`, which `owned_name`, `source_function_symbol` and the `#if` name classification read.
- **btrc**: `HostedAbiRepository.ownedNameSet()`, which the compiler pipeline passes to the source-macro rules. A compile without a repository (`FeConditionalEnvironment.standard`) cannot import the analyzer's owner, so the frontend takes the same union in `FeConditionalEnvironment.hostedOwnedNames(data)`. The driver `tests/unit/python/fixtures/HostedOwnedNamesDriver.btrc` prints both, and the test compares each with the Python set.

Readers only ask whether a name is in the set, so its order does not matter.

## Landing an extraction

The extractor still writes one complete table per row. `fold-platform` is the only way the availability section is written. It merges fragments into the spec, moves rows between families, and rewrites the section in canonical form:

```sh
python3 -m src.runtime.link_plan.hosted_platform --target linux-x86_64 --output build/hosted-platform
python3 -m src.compiler.codegen.main fold-platform --fragment build/hosted-platform/linux-x86_64.toml
python3 -m src.compiler.codegen.main generate
```

Its arguments:

| Argument | Effect |
|---|---|
| `--fragment FILE` | replace or add the rows the fragment holds, with their `source` and the comments above them |
| `--family TARGET=FAMILY` | place a target row in a family; `TARGET=` places it in none |
| `--parent FAMILY=PARENT` | place a family under a parent; `FAMILY=` makes it a root. Adds a family the spec lacks |
| `--remove TARGET` | take a target row out |

One rule governs all of them: **a fold never changes what a target lacks, except where a fragment says so.** A forest change is therefore an argument and never a hand edit of the `family` and `parent` keys. The fold:

1. reads the section, which must pass rules 6, 11 and 12 and be in the exact text form the fold writes;
2. expands every row along its chain, under the forest the spec has;
3. takes the complete rows of the fragments and removes the rows `--remove` names;
4. applies `--family` and `--parent` to the forest, and drops a family of the spec that is left with no target;
5. computes the canonical lists for the requested forest with `HostedAbiPlatformTree.factoring`;
6. reads its own output back and refuses if any row expands differently from step 3 (`fold-platform would change what these targets lack: [...]`);
7. writes the result to a staged file, loads it through `HostedAbiManifest.load` and `TargetManifest.load`, and only then replaces the spec.

A refusal at any step leaves the spec as it was and says so: `fold-platform left the hosted spec as it was: ...`. That includes the generator's own rules, so a fragment for a label `targets.toml` lacks, a fragment naming an ISO C name, and a forest that leaves a family with one row or with nothing to share are all refused before anything is written.

Examples:

```sh
# A new target, placed in a family in the same fold. The row lacks exactly what its fragment says.
python3 -m src.compiler.codegen.main fold-platform --fragment build/hosted-platform/linux-riscv64.toml --family linux-riscv64=linux
# A family that shares nothing any more: move its rows up. The emptied family goes.
python3 -m src.compiler.codegen.main fold-platform --family ios-aarch64=apple --family ios-aarch64-simulator=apple
# A new family over two roots.
python3 -m src.compiler.codegen.main fold-platform --parent unix= --parent apple=unix --parent linux-kernel=unix
```

What the fold refuses in its input, because it would otherwise drop or misread it:

- a section that is not what the fold would write back, line for line: a comment that is not directly above a table, a comment inside a table or after the last one, a key out of place, a table that is not one of the two arrays. The message gives the line;
- a table header that shares its line with anything (`[[platform_targets]] # x`): the count of header lines must equal the count of parsed tables, or every later table would get its neighbour's comments;
- a section that is not canonical, such as a row that names a family and still lists that family's names. Hand-written `family` keys over lists written for another forest are caught here;
- two fragments, or a fragment and `--remove`, for one target;
- a fragment that carries the extractor's `# spot check failed: ...` line;
- a fragment that is not complete rows in the extractor's own form.

Two hand edits remain possible because the result is itself a valid spec: deleting a `family` line from a row whose own lists stay disjoint from everything, and deleting a whole table. Either one changes what a row lacks by exactly the lines it removes, and no fold is involved. The spot-name tests and `test_the_family_tree_is_the_documented_one` are the guard there, with review.

## Equivalence at the change

The schema 4 spec at `12fe46dbf` and the schema 5 spec were compared when this landed. The old loader read the old spec and the new loader read the new one:

- for all 11 targets, each of the five expanded lists and the `source` are identical (16,761 entries expanded from 5,300);
- `[provenance]`, `[limits]`, `[platform]` and every `[names]` list the new spec spells are identical, the derived `owned` is the old list name for name, and all 395 `[[functions]]` records load to the same values (1,515 default keys left the file);
- the old Python module's `HOSTED_PLATFORM_UNAVAILABLE` rows equal `HostedAbiRepository.platform_unavailable` for every label and kind, the old `HOSTED_OWNED_NAMES` is `HostedAbiRepository.owned_names`, the 395 function rows are equal field by field, and every other constant but the fingerprint is equal;
- drivers built from the new `.btrc` sources print rows that expand to the old lists, an owner set equal to the old union, both owned-name sets equal to the old list, and function rows equal to the old ones.

## Alternatives not taken

- **Removals** (a target naming family names it does declare). They would save nothing here, because the family lists are intersections. They would add an order of application, a rule for a removal that is not in the family list, and a second spelling for the same meaning.
- **Several parents per row.** Names that only Apple declares are missing from both `linux-kernel` and `windows` (1,147 entries), and a shared mixin would list them once. A graph of families needs path-independent rules for repeats and has no unique canonical form. The tree already removes 68% of the entries.
- **One list instead of five kinds.** Every name is unavailable in each kind it has or in none (platform-target-contract.md §2.3), so the kinds could be derived from `[platform]`. That would change the extractor's fragment and save only the typedef duplicates (505 entries).
- **Expanding in the generator.** The generated modules would stay as large as they were, which is the cost this change removes.
- **Pruning an emptied family inside a fold.** A routine extraction would then change the forest as a side effect. The fold refuses instead and the forest changes only when someone asks for it. Keeping no family that hangs on one name makes that refusal rare.
- **One btrc reader for the owned names.** The frontend cannot import the analyzer's repository, and a union inside the generated module would be behavior there. Two four-line unions, compared by a test, were the smaller cost.

## Tests

No test was dropped. The ones that read the tables now read them through the owners or compare the raw rows with the spec:

- `tests/unit/python/test_hosted_abi_platform_names.py`:
  - every target has one row, and the forest is the one above;
  - expanded lists are subsets of `[platform]` and hold no ISO C or runtime name;
  - generated family and target rows equal the spec rows;
  - the Python owner's expansion, `HostedAbiPlatformTree.expanded()` and a union read straight off the spec agree for every row and kind;
  - the spot names (`clock_settime`, `O_PATH`, `GetFileAttributesA`, the POSIX matching names, the MSVC row), unchanged, against the expanded sets;
  - the fingerprint covers every column of a family table (on `linux`) and of a target table (on `windows-aarch64-msvc`, which lists names of all five kinds);
  - each generator rule above fails closed, for target tables and for family tables, and the list messages name the offending names;
  - a spec with no family table and complete rows still loads and means the same;
  - `fold-platform`: the checked-in section is its own fold; a fragment moves only what its row changed; moving rows between families, adding a family above or between, and dissolving one never change what a row lacks; a new row placed in a family lacks exactly what its fragment says; a row can be removed; each refusal above is refused, at the section level and through the command, and the command leaves the spec byte for byte when it refuses;
  - the self-hosted rows equal the reference rows, and the self-hosted owner's set equals the reference owner's for every label.
- `tests/unit/btrc/test_hosted_availability.py`: the single-identifier-set invariant per row, on the expanded sets. Its compile probes are unchanged.
- `tests/unit/btrc/test_c_tag_alias_contract.py`: the owner no longer lists a typedef-name table in place, so the scan needs no exemption.
- `tests/unit/python/test_hosted_abi_contract.py`:
  - the `[[functions]]` defaults: every record loads as its spelled keys plus the defaults, a spelled default is refused, a pointer result spells its effect, and a record that consumes a pointer spells `raw_lifetime` unless it is an adopting helper;
  - an opaque signature (`parameters_known = false`, which no record has today) renders in both languages;
  - the owned names are the union of the four namespaces for the generator and the Python owner, and a spec that spells them is refused;
  - the driver `tests/unit/python/fixtures/HostedOwnedNamesDriver.btrc` prints both self-hosted owned-name sets, and the test compares them with the Python set;
  - the driver `tests/unit/python/fixtures/HostedFunctionRowsDriver.btrc` prints every column of every self-hosted function row, and the test compares them with the Python rows. Both renderings fill in defaults, and this is the check that they fill in the same ones;
  - its other tests are unchanged and still regenerate `Tables.btrc` and read the function rows through the owner.
