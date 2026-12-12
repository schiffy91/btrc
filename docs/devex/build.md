# btrc-build

`btrc-build` builds, tests, checks, bundles and watches a workspace described by
its `btrc.toml`. It is a compiled btrc program (`src/devex/build/`); the flake
exports it as `.#btrc-build`.

```bash
btrc-build list                 # binaries, test suites, checks and tasks
btrc-build build [BIN...]       # compile and link [bin.*] targets
btrc-build test [SUITE...]      # build and run [tests.*] suites
btrc-build check                # format, pure-BTRC, layering and class-size checks
btrc-build run BIN [-- ARGS]    # build and run one binary
btrc-build task NAME            # run a [task.*] command
btrc-build clean [--all]        # remove the build directory (and .btrc-cache)
btrc-build bundle [BIN]         # package the app for the target platform
btrc-build watch [BIN...]       # build, then rebuild on every source change
btrc-build update               # move the btrc flake input and btrc.lock pins
```

`-m PATH` names the manifest and `-C DIR` the directory to run in; otherwise
the nearest `btrc.toml` upward from the current directory is used.

## Workspace manifest

The workspace tables sit beside the package tables (`[package]`,
`[dependencies]`, `[[native.*]]`) described in
[`src/language/package-manifest.md`](../../src/language/package-manifest.md).
Both compilers ignore them. Every table rejects keys it does not know, and every
path is relative to the workspace root and may not leave it.

### `[workspace]`

| Key | Default | Meaning |
| --- | --- | --- |
| `members` | `[]` | Globs of member package directories |
| `build_dir` | `"build"` | Output directory; binaries land in `<build_dir>/bin` |

### `[defaults]`

| Key | Default | Meaning |
| --- | --- | --- |
| `strict_imports` | `true` | Pass `--strict-imports` to the compiler |
| `module_units` | `false` | Build with module units (per-module C and objects) |
| `jobs` | `"auto"` | Parallel jobs, `"auto"` or 1 to 64 |
| `target` | `"host"` | Target triple such as `macos-arm64` or `windows-x86_64` |
| `release` | `false` | Release builds by default: `-O2` without debug info. Development builds choose the level per unit (see [`[build]`](#build)); sanitizer builds use `-O1 -g` with the sanitizers |

### `[build]`

Development builds compile with `-g` and choose the optimization level per
unit. The workspace's own code compiles at `-O0`, so an edit recompiles
quickly. These units compile at `-O1`, so the app still runs at speed:

- units with code from a `.btrc` file that declares `@realtime`, `@dsp` or
  `@gpu` code (an annotation inside a comment or a string does not count);
- units of the packages listed in `optimize`;
- units with no code from the workspace: the standard library, the runtime
  and the program's primary unit. An edit never touches them, so they cost
  only a cold build.

Release builds compile everything at `-O2`.

| Key | Default | Meaning |
| --- | --- | --- |
| `optimize` | `[]` | Packages whose units always compile at `-O1` in development builds, each named by its `[package].name`, its `[dependencies]` alias or its directory (`"packages/engine"` or `"engine"`) |

List the packages whose plain code runs per sample or per frame. In btrdaw
the mixer and graph code in `engine` carries no annotation. On the Linux PC a
32 s offline bounce of its demo song takes 9.8 s without `optimize` and 8.1 s
with `optimize = ["engine", "plugin-sdk"]`, against 7.9 s with everything at
`-O1` and 24.8 s with everything at `-O0`. A one-file edit recompiles one
unit either way, so the level adds little to it; it is the cold build that
pays, 27 s of native build for btrdaw-ui against 19 s at `-O0` and 33 s at
`-O1`.

```toml
[build]
optimize = ["engine", "plugin-sdk"]
```

With module units each `.btrc` file is a unit of its own. Without them the
program is one unit, which compiles at `-O1` if any of its code is hot.
`btrc-native-plan` makes the choice from the `#line` directives of the
generated C: `--hot-optimization 1 --workspace-path ROOT`, plus `--hot-path
DIR` for each `optimize` package. The object cache keys each object by its
level, so a unit that becomes hot or stops being hot recompiles once.

### `[bin.NAME]`

| Key | Meaning |
| --- | --- |
| `entry` | Main source file (required) |
| `module_units` | Overrides `[defaults].module_units` |
| `args`, `env` | Arguments and environment for `btrc-build run` |
| `bundle_name`, `bundle_id`, `bundle_icon`, `bundle_info_plist`, `bundle_entitlements`, `bundle_helpers` | Older bundle keys, read when there is no `[bundle]` table |

### `[tests.NAME]`

`glob` or `globs` select test programs; `run` names a `[bin.*]` to run instead.
`module_units`, `sanitizers` (`asan`, `ubsan`), `args`, `env`, `unset_env`,
`depends_on` and `timeout_seconds` tune the suite.

### `[checks]`

`format`, `pure_btrc`, `pure_roots`, `pure_allow_paths`, `forbid_tokens`,
`layers`, `headless_layers`, `layer_prefixes`, `max_class_loc`,
`warn_class_loc` and `class_loc_allow_paths` configure `btrc-build check`.

### `[task.NAME]`

`cmd` (required argument vector), `description`, `cwd` and `env`.

### `[bundle]`

One app per workspace. `btrc-build bundle` and `btrc-build build --bundle` use
it.

| Key | Default | Meaning |
| --- | --- | --- |
| `bin` | required | The `[bin.*]` that is the app's main executable |
| `id` | required | Reverse-DNS identifier: `CFBundleIdentifier`, the desktop file name, the MSIX identity name |
| `name` | `bin` | Display name and output name (`<name>.app`, `<name>.AppDir`) |
| `version` | `"1.0.0"` | One to four numbers from 0 to 65535 |
| `summary` | `""` | One-line description (desktop `Comment`, MSIX description) |
| `executable` | `bin` | Installed executable name on every platform |
| `icon` | `""` | PNG icon for Linux and Windows |
| `helpers` | `[]` | Other `[bin.*]` targets installed beside the executable |
| `resources` | `[]` | Files or directories copied into the bundle's resources |
| `substitutions` | `{}` | Extra `@KEY@` placeholders for templates |

Templates (`info_plist`, `desktop_entry`, `appx_manifest`) may use
`@BUNDLE_NAME@`, `@BUNDLE_ID@`, `@BUNDLE_VERSION@`, `@BUNDLE_EXECUTABLE@`,
`@BUNDLE_SUMMARY@` and the `substitutions` keys; the AppX template also gets
`@BUNDLE_WINDOWS_VERSION@` (four parts) and `@BUNDLE_ARCH@`. An unknown
`@UPPER_CASE@` placeholder left in a template is an error.

`[bundle.macos]`:

| Key | Default | Meaning |
| --- | --- | --- |
| `executable` | `[bundle].executable` | Name in `Contents/MacOS` |
| `icon` | `""` | `.icns` copied to `Contents/Resources` and named by `CFBundleIconFile` |
| `info_plist` | generated | Info.plist template |
| `entitlements` | none | Entitlements for the app's signature |
| `helper_entitlements` | `{}` | Helper name to entitlements file, for helpers that need their own |
| `signing_identity` | `"-"` | `codesign` identity; `-` signs ad hoc |
| `category` | `""` | `LSApplicationCategoryType` |
| `minimum_system_version` | `""` | `LSMinimumSystemVersion` |
| `hardened_runtime` | `true` | Sign with `--options runtime` |

`[bundle.linux]`:

| Key | Default | Meaning |
| --- | --- | --- |
| `executable` | `[bundle].executable` | Name in `usr/bin` |
| `desktop_entry` | generated | `.desktop` template |
| `categories` | `["Utility"]` | Desktop `Categories` |
| `exclude_libraries` | `[]` | Extra library name prefixes left to the host |
| `appimage` | `true` | Also build an AppImage with `appimagetool` |

`[bundle.windows]`:

| Key | Default | Meaning |
| --- | --- | --- |
| `executable` | `[bundle].executable` | Name of the `.exe` |
| `appx_manifest` | generated | `AppxManifest.xml` template |
| `publisher` | `"CN=<name>"` | MSIX publisher; must match the signing certificate's subject |
| `publisher_display_name` | `name` | Publisher shown to users |

```toml
[bundle]
bin = "btrdaw-ui"
name = "BTRDAW"
id = "dev.btrdaw.app"
version = "0.4.0"
summary = "Digital audio workstation"
icon = "assets/AppIcon.png"
helpers = ["btrdaw-plugin-host", "btrdaw-relay"]
resources = ["assets/fonts"]

[bundle.macos]
icon = "assets/AppIcon.icns"
info_plist = "packaging/macos/Info.plist"
entitlements = "packaging/macos/entitlements.plist"
helper_entitlements = { btrdaw-plugin-host = "packaging/macos/plugin-host-entitlements.plist" }
```

### `[update]`

| Key | Default | Meaning |
| --- | --- | --- |
| `input` | `"btrc"` | Flake input that `btrc-build update` moves |
| `flakes` | `[]` | Further directories holding a `flake.lock` with the same input, such as `nix/edge` |

## `btrc-build bundle`

```bash
btrc-build bundle [BIN] [--target T] [--out DIR] [--identity ID] [--debug]
                  [--no-build] [--no-appimage] [--dry-run] [--verbose]
```

It builds the app and its helpers (release unless `--debug`, skipped with
`--no-build`), then packages them for the target into `--out`, by default the
build directory. Output is assembled next to its destination and moved into
place only after it verifies, so a failed bundle leaves no partial app.

**macOS** (macOS host): `<name>.app` with `Contents/Info.plist`, the executable
and helpers in `Contents/MacOS`, and the icon and resources in
`Contents/Resources`. Every library the executables load outside `/usr/lib` and
`/System` is copied into `Contents/Frameworks`, following `@rpath`,
`@loader_path` and `@executable_path` references and each library's own
dependencies. Copied libraries get the install name `@rpath/<name>`;
executables reference them as `@executable_path/../Frameworks/<name>` and
libraries as `@loader_path/<name>`, and absolute run paths are deleted.
Non-system frameworks are rejected. Signing goes inside out: libraries, then
each helper with its own entitlements, then the app with the app entitlements,
all with `codesign --force --sign ID --options runtime`. Signing inside out
rather than with `--deep` keeps each helper's entitlements. An ad hoc
signature has no Team ID, so under the hardened runtime library validation
would refuse the bundle's own Frameworks; when it signs ad hoc with the
hardened runtime and the bundle carries libraries, `btrc-build` adds
`com.apple.security.cs.disable-library-validation` to a copy of each
executable's entitlements. A real identity needs no exception. The bundle must
then pass `codesign --verify --deep --strict` and no Mach-O inside it may have
a load command naming `/nix/store/`. A plist template whose
`CFBundleExecutable` differs from the executable, or whose
`CFBundleIdentifier` differs from `[bundle].id`, is an error (a warning for
the older `bundle_*` keys).

**Linux** (Linux host): `<name>.AppDir`, an FHS tree with `usr/bin`,
`usr/lib`, `usr/share/<executable>` for resources,
`usr/share/applications/<id>.desktop` and
`usr/share/icons/hicolor/<W>x<H>/apps/<id>.png`, plus `AppRun`, the desktop
file, the icon and `.DirIcon` at the root. Libraries come from `ldd`, minus
the C runtime, graphics, audio and display libraries every desktop provides.
`patchelf` sets the standard interpreter (`/lib64/ld-linux-x86-64.so.2` or
`/lib/ld-linux-aarch64.so.1`) and run paths `$ORIGIN/../lib` on programs and
`$ORIGIN` on libraries; no ELF may keep a `/nix/store/` interpreter or run
path. Unless `--no-appimage` or `appimage = false`, `appimagetool` then writes
`<name>-<version>-<arch>.AppImage`. On NixOS the patched programs need
`appimage-run` or an FHS environment, like any AppImage.

**Windows** (any host, `--target windows-x86_64` or `windows-arm64`):
`<name>.msix-layout`, the directory `makeappx pack /d` takes. Off Windows the
executables cross-build with zig, and native headers come from zig's MinGW-w64
tree (`btrc-build` sets `BTRC_NATIVE_TARGET` and `BTRC_NATIVE_SYSROOT` for the
compiler unless `BTRC_NATIVE_TARGET` already names a Windows triple). The
layout holds the executable
and helpers, `Assets/` with the icon, resources, and `AppxManifest.xml`
declaring a full-trust desktop app. It needs `[bundle].icon`. Every DLL an
executable imports (read from its PE import table) must be a Windows system DLL
or sit beside it in the build directory, from where it is copied. Packing and
signing the `.msix` (`makeappx`, `signtool`) need Windows SDK tools and are
left to a Windows host.

## `btrc-build watch`

```bash
btrc-build watch [BIN...] [--release] [--target T] [--debounce MS] [--max-rebuilds N]
```

It builds the named binaries (all `[bin.*]` by default) with module units, then
watches the workspace with `Library.System.FileSystem.FileWatcher` and rebuilds
whenever a `.btrc`, `.toml`, C, C++ or Objective-C source changes. The build
directory, hidden directories and editor temporary files are ignored. Events
arriving within `--debounce` milliseconds (default 50) of each other become one
rebuild, so an editor's save burst builds once. A failed build prints its
diagnostics and keeps watching; an edit to the root `btrc.toml` reloads it.
Each rebuild reports the time from the first change it saw to the linked
binary. `--max-rebuilds N` stops after N rebuilds (for tests).

## `btrc-build update`

```bash
btrc-build update [--workspace PATH]... [--check] [--verbose]
```

For each workspace (the current one by default; `--workspace` repeats) it moves
the `[update].input` flake input (default `btrc`) in the root `flake.lock` and
in each `[update].flakes` directory, with `nix flake update <input>` (or
`nix flake lock --update-input` before Nix 2.19). It prints each move as
`<lock>: <input> moved from <old> to <new>`. Then it rewrites `btrc.lock`: a
git package whose URL names the same repository as the flake input and whose
requested `rev` follows the flake's branch (`HEAD`, the flake's `ref`, or
`main`/`master` when the flake names none) is repinned to the new commit.
Packages pinned to another `rev` are reported and left alone. The lock's graph
hash is recomputed, so the file is byte for byte what `btrcpy --fetch` would
write when the package's manifest did not change; when it did, the next compile
refreshes that package's stamp and keeps the new pin.

`--check` changes nothing: it asks `nix flake prefetch --refresh` for the
input's newest revision and exits 1 when any lock would move.
