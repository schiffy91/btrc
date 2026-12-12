# Packages and interop

A package is a directory with a `btrc.toml`. The manifest names the package,
lists what it depends on and declares any native code it brings: C sources,
headers to bind, frameworks and libraries. This page builds one small package
that does all three. The full schema is in
[`src/language/package-manifest.md`](../../src/language/package-manifest.md).

## A package with a dependency

```text
textkit/
  btrc.toml
  src/Slug.btrc
app/
  btrc.toml
  src/Main.btrc
```

`textkit/btrc.toml` names the package and the modules other packages may
import:

```toml
manifest-version = 1

[package]
name = "textkit"
exports = ["Slug"]
```

```btrc
// textkit/src/Slug.btrc
class Slug {
    class string of(string title) {
        return title.trim().toLower().replace(" ", "-");
    }
}
```

`app/btrc.toml` depends on it by path:

```toml
manifest-version = 1

[package]
name = "app"

[dependencies]
textkit = { path = "../textkit" }
```

```btrc
// app/src/Main.btrc
import textkit.Slug;

int main() {
    print(Slug.of("  Getting Started "));
    return 0;
}
```

An import names the dependency and then the module. The compiler looks for the
module under the dependency's `src/` directory, then at its root. A module
that `exports` does not list is private to its package. When a manifest has no
`exports` key, every module can be imported.

A dependency can also come from Git:

```toml
netkit = { git = "https://example.com/netkit.git", rev = "v1.2.0" }
```

Compiling writes `btrc.lock` beside the root manifest. It records the whole
resolved graph and the exact commit of each Git dependency. `btrcpy` fetches
Git dependencies into `~/.btrc/pkgs`, or into `$BTRC_PKG_CACHE` when that is
set, and `--fetch` re-resolves a ref that has moved. Dependency cycles are an
error, and a package reached by two paths is included once.

## Calling C directly

C headers can be included in a btrc file, and their functions called without
a declaration of your own:

```btrc
#include <math.h>

int main() {
    printf("%.3f\n", sqrt(2.0));
    return 0;
}
```

This is enough for libc and for headers whose functions take and return plain
values.

## Binding a C library

When a C library hands out a resource that must be released, declare the
ownership once in the manifest and let the compiler enforce it. Given this
header and its implementation in `app/native/`:

```c
/* sessions.h */
typedef struct Session Session;

Session* session_open(const char* name);
int      session_count(Session* session);
void     session_close(Session* session);
```

add the C source, the header and a binding to `app/btrc.toml`:

```toml
[[native.sources]]
path = "native/sessions.c"
language = "c"
standard = "c11"
modules = ["Main"]

[[native.headers]]
path = "native/sessions.h"
modules = ["Main"]

[[native.include-directories]]
path = "native"
modules = ["Main"]

[[native.bindings]]
module = "Main"
header = "native/sessions.h"
language = "c"
standard = "c11"
symbols = ["Session", "session_open", "session_count", "session_close"]
owned-results = ["session_open"]
borrowed-parameters = ["session_count.session"]

[native.bindings.resources.Session]
ownership = "unique"
release = "session_close"
```

`Main.btrc` can now use the library as typed btrc values:

```btrc
import textkit.Slug;

int main() {
    var session = session_open("library");
    if (session == null) { throw "cannot open the session"; }
    print(f"{session_count(session)} entries");
    print(Slug.of("  Getting Started "));
    return 0;
}
```

```text
7 entries
getting-started
session closed
```

The last line is printed by `session_close`, which the program never calls.
The binding says three things:

- `header` and `symbols` choose what to import. The compiler reads the real
  header with a Clang-based reader, so the types are the header's own.
- `owned-results` says that `session_open` returns a resource the caller owns,
  and `borrowed-parameters` that `session_count` only looks at it.
- `ownership = "unique"` with `release` makes `Session` a value with one
  owner. The compiler calls `session_close` when that owner goes out of
  scope, so the session cannot leak or be closed twice.

`modules` scopes each entry to the modules that need it. A program that never
imports those modules does not compile or link the native code.

Bindings also cover C++ (`language = "c++"`), Objective-C, Java through JNI
and COM interfaces, and callbacks from native code into btrc. Each has a
section in the manifest reference. The standard library's own platform code is
bound the same way.

## Building with native code

A program with native sources needs more than one C file compiled, so the
compiler writes a link plan and a small builder follows it:

```bash
./bin/btrcpy --emit-link-plan build/app.link.json app/src/Main.btrc -o build/app.c
python3 -m src.runtime.link_plan.native_plan \
    --plan build/app.link.json --generated-c build/app.c --output build/app
./build/app
```

The plan is JSON. It lists the translation units, include directories,
defines, frameworks, libraries and pkg-config packages for one target.
Manifests cannot inject compiler flags or shell commands. Pass
`--target OS-ARCH` to plan for another platform; without it the compiler
plans for the host. The Nix package installs the builder as
`btrc-native-plan`.

On Linux and Windows a package can also declare a GUI toolkit module, a
shared library the program loads at run time to draw its native controls
with another toolkit (`docs/design/native-and-themed-ui.md`, section 8):

```toml
[[native.toolkits]]
name = "gtk"
os = ["linux"]
modules = ["Shim.Shim"]
language = "c"
standard = "c11"
sources = ["Toolkits/GTK/Toolkit.c"]
pkg-config = ["gtk4", "libadwaita-1"]
```

When the program reaches one of `modules`, the builder links the sources
into `libbtrc-toolkit-gtk.so` (`btrc-toolkit-gtk.dll` on Windows) beside the
executable, with the package's include directories and defines and the
toolkit's own `pkg-config` packages and `libraries`. A module whose
`pkg-config` packages the build machine lacks is left out and named in the
build report's warnings; the program then runs on the toolkits it has.

A Windows program can carry resources such as its application manifest.
Declare a resource script as a source in `rc`, selected for Windows only:

```toml
[[native.sources]]
path = "Windows/Application.rc"
language = "rc"
standard = "win32"
os = ["windows"]
```

```text
// 1 is CREATEPROCESS_MANIFEST_RESOURCE_ID and 24 is RT_MANIFEST.
1 24 "Application.manifest"
```

The builder compiles every resource script of a program into one object
itself, the same bytes for every Windows toolchain. It reads a subset of the
resource-definition language: resources whose data is a file, named by a
number or an identifier, of a numbered type, `RCDATA` or a named type of the
program's own, and `LANGUAGE` statements. It has no preprocessor, so a
script writes `24` where winuser.h would spell `RT_MANIFEST`, and it refuses
resources that rc.exe converts from another format, such as `ICON`,
`DIALOG` and `VERSIONINFO`. A file a script names must sit in the script's
directory or below. `Library.UI.Native` embeds its application manifest this
way.

## Callbacks

A C function pointer is typed `CFunction<Result, Parameters...>`. It carries
no context, so it accepts a named function or a lambda that captures nothing.
`OwnedClosure<T>` from `Library.Interop.Callback` pairs a function pointer
with a context and the function that destroys it, for C APIs that take a
`void*` user-data argument. A lambda that captures variables cannot be
converted to a `CFunction`; the compiler rejects the conversion where it is
written. [Callback representations](../specs/callbacks.md) is the contract.

## Building with Nix

The flake's `lib` builds and tests packages from another flake:

```nix
btrc.lib.buildPackage pkgs {
  name = "app";
  src = ./.;
  programs.app = "src/Main.btrc";   # binary name -> entry file, relative to src
}
```

`btrc.lib.vmTest` runs a btrc program as the script of a NixOS VM test, and
`btrc.lib.withTestkit` adds the test helpers in `src/devex/testkit` to a
source tree.

## Precompiled archives

`--build-stdlib DIR` compiles the standard library once into an archive, and
`--stdlib DIR` compiles a program against it, emitting only the program's C.
`--build-package PKG_DIR -o DIR` and `--package-archive DIR` do the same for a
package. See [the precompiled-stdlib design](../design/precompiled-stdlib.md).
