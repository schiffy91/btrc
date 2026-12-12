# Compilation caches and artifact publication

How `btrcpy`, `btrcc` and `btrc-native-plan` reuse earlier work and publish
their outputs. The [compiler architecture guide](../compiler/architecture.md#units-and-caches) carries the summary;
this page is the detailed contract. `btrcpy --help` and `btrcc --help` list
the flags named here.

## Reference compilation cache

The reference compiler caches complete emitted generations, including split C
units and debug source maps, after resolving current sources and imports. Each
generation contains checksummed C files, its native link plan and diagnostics;
missing or corrupt payloads cause recompilation. Native SDK builds can reuse
output after the actual reader validates current headers and binding contracts;
the reader's identity and admitted semantics participate in the key. Warnings
and source locations survive reuse. Profiling, freestanding output,
prebuilt-stdlib builds and unavailable native reader identity bypass this cache.
The default aggregate artifact limit is 512 MiB; a larger successful build
forgoes caching.
Use `--no-cache` to run the full pipeline. Cache placement follows
`BTRC_CACHE_DIR`, the nearest package's `.btrc-cache`, then the user cache.

## Self-hosted compilation cache

The self-hosted CLI also caches complete emitted generations for named outputs
on POSIX hosts. It resolves current sources, packages and native declarations
before lookup, verifies the compiler and native reader contents, and checks the
cached plan against current package facts. Missing, corrupt or unsupported
entries fall back to compilation. Its private cache lives under
`$BTRC_CACHE_DIR/selfhost-artifacts-v1`, or
`$HOME/.cache/btrc/selfhost-artifacts-v1`; the aggregate limit is 512 MiB.
`btrcc --no-cache` disables compilation-cache reuse. Cached results still pass
through output publication. Both CLIs can retain a complete owned generation
when its current bytes, modes, paths and ownership record match the requested
outputs. They recover first and verify under directory locks with fresh source
and path guards, preserving output inodes and timestamps without staging new
payloads. This also applies after a full `--no-cache` compilation. Changed,
missing or unowned output uses normal publication. Windows artifact storage
remains unfinished.

## Whole-generation eviction

Both CLIs keep the complete generations in one cache directory under 512 MiB
together, evicting the least recently used first. A generation's last use is
its directory's modification time: the reference compiler touches the
directory on a hit and the self-hosted CLI replaces a `last-used` marker inside
it. Size is the sum of the entry's files.

Eviction runs after each successful store. The storing process takes the cache
directory's eviction lock without waiting (`.btrc-cache-eviction.lock` for the
reference cache, `eviction.lock` in `selfhost-artifacts-v1`); a process that
finds it held leaves eviction to the holder. It then walks generations oldest
first until the total is under the limit, never the one it just stored, and
takes each generation's own lock without waiting: the reference
`.<key>.artifacts.publish.lock`, or the self-host entry's `.artifacts.lock`
lease. A generation whose lock another process holds is being read or
published and is skipped; so is a reference generation with a pending
publication journal. The reference cache removes the directory and keeps its
lock file. The self-host cache removes the entry with its lease file while
holding the lease, so a reader waiting on it fails its path check after the
lease is granted and misses. The newest generation is always kept, so one
generation larger than the limit stays until a later store. The reference
cache does not evict on Windows.

## Output publication

Both CLIs accept `--emit-c` to explicitly select their default C output mode.
It can accompany `-o PATH`, `--emit-units` and `--emit-link-plan`, with the same
publication and cache behavior as an invocation without an output-mode flag.
Without `-o`, `btrcc` writes C to stdout and `btrcpy` writes `<input>.c`.
`--emit-c` cannot accompany an inspection mode (`--emit-ir`,
`--emit-optimized-ir`, or the reference CLI's `--emit-tokens`/`--emit-ast`).
Conflicting output modes fail before publication.

The reference CLI now publishes regular primary C, secondary units and the
requested link plan as one recoverable generation. A failed replacement rolls
back; the next successful compilation recovers an interrupted attempt before
publishing its own layout. Obsolete owned units/plans are removed only when
their recorded contents are unchanged, and resolved compiler inputs are
protected from replacement and retirement. Output symlinks keep their targets
and existing file permissions are preserved.

## Recovery state

Recovery state is durable and separate from compilation caches, including with
`--no-cache`. Set `BTRC_STATE_DIR` to an absolute private state directory, or use
the default: `~/Library/Application Support/btrc/generations` on macOS,
`$LOCALAPPDATA/btrc/generations` on Windows, and
`${XDG_STATE_HOME:-~/.local/state}/btrc/generations` on Linux. Retain this state
while its outputs may require recovery. Inspection-only requests do not create
it. Freestanding header creation and output requests containing devices retain
their separate I/O behavior; they are not covered by the regular-file
transaction. The POSIX self-host CLI uses the same generation protocol; native
Windows publication support and the complete release/product matrix remain open.

## Native-plan builds and publication locks

`btrc-native-plan` holds the publication directory locks while reading the plan,
compiling its generated C units and linking. Generated primary/secondary C and
link-plan paths may be symlinks to regular files: discovery locks both the
requested parent and resolved target parent, then rechecks those bindings before
starting tools. C compilation retains the requested filenames so relative quoted
includes keep their meaning. Native package/header inputs retain their no-follow
validation. A pending publication journal stops the build
with a recovery-required error; rerun the owning compiler with its retained
state to recover before building. The reader never recovers paths from an
untrusted journal. Lock files remain in place after successful builds. This
coordinates with both CLIs' named-primary regular-file generations. Direct
external writes do not participate. The self-host writer acquires the same
private per-primary generation owner, then the sorted union of current and
interrupted output directories and the shared publication lock. It validates
private authority and path bindings after waiting, recovers the authorized
journal, then writes durable intent before replacing public files. The committed
ownership manifest is the final validator. Retirement requires the previous
owned digest; changed files and current source inputs are preserved with an
explicit error. Invalid journals never enlarge recovery authority.

## Cross-frontend recovery

Both frontends can recover the other's regular-file generation. The self-host
validates all requested primary, secondary and link-plan paths before writing,
stages and flushes the payloads, and checks prepared bytes and permissions before
journaling. Existing output symlinks and target permissions are preserved through
validated canonical targets. Recovery restores the previous validator last and
retains journals when durability or cleanup is uncertain. A failed directory
flush never counts as successful publication. Snapshot-close and lock-release
failures also produce a nonzero self-host CLI result, preserving the original
diagnostic when cleanup fails too. A cleanup error after commit can leave the
complete new generation installed; rerunning the owning compiler validates and
recovers state before another publication. Self-host stdout/secondary-only
requests retain their separate staging path; native Windows private-state and
locking support remains unfinished. Retirement digests are computed through one
immutable file snapshot in 64 KiB reads. The self-host writer revalidates resolved
outputs after waiting for the generation owner, before persisting recovery intent;
outputs redirected into private state are rejected without creating that intent.

## Package archives

`--build-package PKG_DIR -o DIR` compiles one package without dead-code
elimination and publishes four files into `DIR`: `<name>.h`, `<name>.c`,
`<name>.link.json` and, last, `<name>.manifest`. `--package-archive DIR`
(repeatable) links a program against such an archive: the compiler
authenticates the manifest, removes the archive's declarations from its own
module, includes the archive header and prunes what only archive code reached.
`btrc-native-plan --package-archive DIR=LIB` loads the same manifest when it
links the static or shared library built from the archive.

Both CLIs implement this, in `artifacts/package_archive.py` and
`artifacts/PackageArchive.btrc`. The manifest is canonical JSON: sorted keys,
no insignificant whitespace, UTF-8. It records the SHA-256 of each payload, the
digest of every source that reached the compile, the canonical target label,
the `targets.toml` fingerprint and a `toolchain` stamp. The stamp is the
compiler build identity described under "Module record interchange" below: the
reference compiler's `ToolchainFingerprint.compiler_identity()` and the
identity `BtrccCompilerIdentity` resolves for the self-hosted binary. Two
compilers built from one source tree with a valid build receipt stamp the same
value and accept each other's archives; any other pairing is refused as a
different compiler version. The payloads go through the regular-file
transaction as publication `btrc-pkg-<name>`, and a reader refuses an archive
whose journal is pending.

Package archive schema 2 and stdlib archive schema 7 require
`error_return: true` and a sorted `effect_clauses` array. An archive keeps
guards for unknown callees and callbacks that its consumer might supply.
Consumers solve the complete source graph when selecting their own guards.

The self-hosted compiler does not build or consume the stdlib archive
(`--build-stdlib`, `--stdlib`).

## Module record interchange

Compiler builds capture a source snapshot before transpilation and publish it
beside generated C in a `.compiler-build` receipt. Native compilation verifies
that C and binds the receipt to the resulting executable. Source edits between
those steps never restamp old C. Bundles preserve the receipt and verify it
against the copied binary.

The snapshot covers both compiler implementations, language specifications,
runtime assets, stdlib sources and manifests, and compiler build/generator code.
It hashes sorted repository-relative paths and file contents, so relocation does
not change identity. A complete reference source installation uses this identity.
The self-host compiler accepts it only when its binary, grammar and stdlib
manifest/lock/symbol files match the receipt; otherwise it uses the executable's
digest together with the current resource digests. Missing receipts remain
compatible with existing binaries without allowing resource edits to reuse stale
entries.

Both owners wrap module identities with the same `btrc-module-cache-v1\n`
domain and length framing. They share `modules-v1/<key>/` under `BTRC_CACHE_DIR`,
or under the nearest source package's `build/btrc/` by default. Without a package
manifest, the default is the input file's directory plus `build/btrc/`.
Program fact differences below still prevent general cross-frontend cache reuse.

A module bundle contains `unit.c`, `interface.header`, `link-plan.json` and
`record.txt`. The record starts with `btrc-module-cache-entry-v2`, the key,
then SHA-256 digests of metadata, C, interface and fragment separated by spaces.
Each of those three rows ends with a newline; module metadata follows.
Analysis records retain the v1 receipt with metadata/C digests and two files.
Both readers and writers hold `.btrc-publications.lock` in that entry. Directories
are private (0700 on POSIX), and files are regular, owner-only files (0600).
Writers replace payloads first and the receipt last. Missing, corrupt, mismatched
or interrupted entries are misses. The combined payload limit is 512 MiB.
Whole-generation caches remain separate; the self-host generation reader verifies
every component of each module bundle it references.

The language interface starts with `btrc-module-interface-v1\n`, followed by
canonical declaration text framed with decimal UTF-8 byte lengths and colons.
It preserves generic bodies and omits ordinary bodies and source positions as
described below. It is a language declaration snapshot, not a generated C include.
The link fragment is compact, newline-terminated JSON with sorted keys: `kept`,
`name`, `schema` (1) and `sha256` (the C digest). Its stable unit name has no output
path. The enclosing freshly resolved native plan binds paths and supplies package
requirements. Replay also checks that the header matches the current interface
and that the fragment matches the record's unit name, C and kept state.

Both module owners encode metadata as `btrc-module-unit-record\t7`. The
generated C travels separately. The five flags record whether the group is
kept, whether it releases cyclable values, whether it defines the entry,
the program-wide cyclable-release fact, and whether the group contains an
error source. The record includes its exports, helpers, roots
and instances. The counted sections hold sorted error-effect clauses, the
individual effect atoms the unit read when deleting guards, realtime proofs,
reference edges and consulted source digests. Both true and false reads are
recorded. The owner solves the union of all units' clauses from an empty set
on every build and relowers any unit whose recorded answers have changed.
Section order and count spelling are fixed. Earlier record versions are cache
misses. Paths containing tabs or newlines forgo reuse.

The final two rows contain declaration roots and their dependency digest.
Before reuse, each compiler resolves those names through the current shared
IR declaration inventory and checks its emitted content and relative order,
including global preprocessor directives. Unknown names stay in the root set
so a new provider invalidates an old record. Interface keys include the group's
transitive imports and its include component; unrelated interfaces are excluded.
Generic demand and standard-library reachability remain conservative global facts.

Both owners frame module-key fields as a decimal UTF-8 byte length, a colon,
then the bytes. A source digest hashes successive triples of canonical path,
decimal source line and line text. The self-host validation-record owner uses
that same source digest when supplying it to module lowering.

The context digest starts with `btrc-module-context-v1\n`, then frames debug,
DCE, strict imports, stdlib inclusion and strict stdlib analysis as `0`/`1`,
followed by the canonical target, resolved debug output prefix and absolute
primary path, and the number of native defines. The debug paths use the same
resolution as the generated source labels, so changing the working directory
cannot reuse labels pointing to another output. Define name/value pairs follow
in name order. Release contexts use empty output paths. The outer digest starts with
`btrc-module-unit-v9\n` and frames context digest, group, source digest and
program identity.

The program-facts digest starts with `btrc-module-program-v1\n`. Its sections,
in order, are `files`, `realtime`, `class-views`, `method-views`,
`classes`, `methods`, `callable-policy`, `callables`, `stdlib`, `method-names`,
`unreached` and `reached`. Each section frames its name, decimal value count
and values. Nested rows use the same byte-length framing. Type arguments use
the position-free canonical AST rendering. Instance rows and name sets are
sorted; source traversal, specialization emission and reached declaration
order are preserved. Boolean values are `0` or `1`.

The scoped program identity starts with `btrc-module-program-scope-v1\n` and
frames the group's transitive interface digest followed by the program-facts
digest. Generic callable selection remains different: the reference compiler
records `demanded` plus its per-specialization callable matrix; the self-host
compiler records `all`. This keeps those entries separate until lowering
agrees. Neither owner supplies a policy value when there are no class instances.

Unit filenames use ASCII alphanumeric bytes from the UTF-8 stem, replacing
other bytes with hyphens, trimming edge hyphens and using `group` if empty;
the group path's SHA-256 suffix keeps different paths distinct.

Declaration interfaces use the canonical AST field order and quoting, omitting
line, column, name-position and source-file fields. Non-template function,
method and property bodies render as `nil` when absent or as
`(ElidedBody defined consumed=<indices>)` when present. Consumed parameter
indices are sorted decimal integers separated by commas; properties have none.
Generic class and method bodies remain in the interface. Each declaration's
UTF-8 text is hashed with SHA-256; a declaration-sequence digest hashes those
lowercase hexadecimal digests in order.

Position-free identities encode floating values as `binary64:` followed by
16 lowercase hexadecimal digits for their IEEE binary64 bits, preserving
signed zero and full precision. Wide source integers retain their full
unsigned magnitude. Ordinary AST inspection output keeps its display format.
Both pipelines capture these interfaces before semantic analysis. Source
declarations belong to `group:<canonical-group>`, inline standard-library
declarations to `<stdlib>`, imported native declarations to `<native>`, and
unmapped source declarations to `<other>`. The frontend retains inline-stdlib
membership across combined and split parse coordinates. Within each group,
declaration order is preserved.

The program-interface digest starts with `btrc-program-interface-v1\n`, then
frames each source/stdlib group name and digest in sorted group order, followed
by the `<native>` and `<other>` name/digest pairs. Source-file traversal order
remains a separate program fact, since it controls directive/prototype order.
Neither lowering pipeline falls back to hashing an analyzed declaration tree.

Per-source interface records contain `validation-interface-v3` and the complete
language interface header. Their keys start with `validation-interface-v3\n` and frame
validation context, group and source digest. The context includes canonical
target, strict imports, stdlib inclusion and strict stdlib analysis. Native
records use `validation-natives-v2`, with keys framing context and native input
identity after `validation-natives-v2\n`; absent native identity disables native
reuse. Malformed framing, invalid UTF-8 and NUL bytes are misses. Native digest
records require lowercase SHA-256 text. A private body edit rerenders only its
source group's interface and keeps the program-interface digest unchanged.

Generic callable selection still prevents general interchange. Issue #8 still
requires complete invalidation coverage, stamped-output integration and the real
application's warm-build budget.

## Source identity

Source text read by the CLI/reference import resolver and the POSIX self-host
source reader now carries the identity of the stream that supplied its bytes.
Version and requested-path checks run after reading and again in publication
guards, including after lock contention. A detected edit, replacement,
retarget or removal rejects publication instead of treating a replacement at
the same filename as the original input. Metadata is copied; source descriptors
do not stay open throughout compilation. The reference library API still
accepts in-memory root text and exposes identities for file-backed dependencies.
These checks do not lock out uncooperative external writers, and they do not
yet cover every reference metadata/SDK reader or native Windows publication.

## Import-directive cache

Both CLIs also cache import-directive spans by source content, compiler identity
and grammar. They reparse those small fragments while still reading current
sources and resolving paths, packages, directory imports and native SDK
declarations afresh. Corrupt entries, unavailable storage and fragments needing
surrounding comment context fall back to full scanning. `--no-cache` bypasses
directive reuse in both CLIs; the reference CLI's `--profile` also bypasses it.
This does not cache an old filesystem dependency graph. For self-host named
outputs on POSIX, spans live under `$BTRC_CACHE_DIR/selfhost-directives-v1` or
`$HOME/.cache/btrc/selfhost-directives-v1`, with an 8 MiB limit per entry.
