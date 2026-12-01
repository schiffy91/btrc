# Native interoperability

## Handoff checkpoint (2026-09-13)

This document records the implemented native contract and its open edges; it
is not a completion claim. BTRC owns typed C/Objective-C/C++ imports, explicit
ownership/borrowing/nullability, generated ABI adapters, callback lifetimes,
native GUI/GPU and realtime primitives. macOS providers are the active target.
The switched CoreAudio realtime provider, vgmstream's memory-stream callback
table and pugixml's opaque C++ owner are now qualified on fresh self-host
compilers (below); the remaining order is the final self-host product matrix.
Remove each old bridge after real consumer parity. Keep BTRSmith product
behavior in its repository's PRD/plan; do not create another wrapper or
contract system here.

Opaque C++ owners (2026-09-13): a `language = "c++"` binding projects selected
classes as a unique owner (`constructor = "default"`, `release = "delete"`)
with one checked factory whose by-value status record and `status-field`
decide publication, plus trivially copyable owner-bound views and copied
`const char*` strings. Both compilers lower one generated `extern "C"` C++
adapter unit (`generated-units`, `raii`, `-fexceptions`) per method: the C
wrapper borrows the root owner around the call, so a view used after
`close()` aborts before the SDK sees the object, and any C++ exception
becomes a BTRC exception after the borrow ends. Scoped constants project as
`pugi_status_ok`. The header reader probes the `BTRC_NATIVE_CXX` driver
(default `clang++`) for its include search list so it parses exactly one C++
standard library; that driver must pair with `BTRC_NATIVE_SYSROOT`. The real
pugixml suite (`tests/unit/python/test_native_cxx_owners.py`, 9 cases: traversal
optimized and sanitized, two use-after-close aborts, five rejected manifests)
passes on the reference compiler and on fresh self-host compiler
`8b49c232195c7d1caa6c5360751c4781`, after three self-host manifest repairs
(quoted scoped resource and initializer section names, and resources finished
in sorted name order so generated adapter units match byte for byte). Callbacks, record
snapshots, string views, variadic calls and template instantiations remain
unavailable for C++ bindings.

Unique C callback tables (2026-09-13): `resources.<record>.table` projects an
SDK record of function pointers into one ordinary BTRC interface plus a factory
returning the ordinary unique owner. Generated holders keep one ARC claim per
live native table, including SDK reopen clones answered by label, so a receiver
outlives the BTRC-side close until the SDK releases its last table. Callbacks
and releases check the creating thread; receiver exceptions terminate at the
boundary. Both compilers pass the 18-case suite (`build/CallbackTableBoth1.xml`,
`build/CallbackTableSelfhost2.xml`), and vgmstream's last handwritten C++
adapter is deleted on the strength of real WEM/Ogg/WAV/AIFF decoding through
it. The fresh self-host compiler also passes the realtime registration suite
(28 cases, `build/RealtimeRegistrationSelfhost4.xml`) after three self-host
repairs: the invocation-capability validator expected Python's auto-upgraded
pointer depth, the pipeline replaced lowering's realtime-safe externals with
the hosted allowlist, and the manifest parser rejected resource sub-tables.

Objective-C `SEL` arguments/results use the SDK's imported opaque C typedef,
not `id`, `void*` or a fabricated integer token. Both frontends require that
storage and reject incompatible definitions. A project that needs standalone
selector interning binds `<objc/objc.h>` itself and links Foundation; the
stdlib no longer ships a selector-only module.

`MacOSButton` and `MacOSActionQueue` now use checked stored target/action bindings.
The generated adapter owns native target/selector publication and cancellation;
the BTRC provider only supplies a typed receiver and independent scope.
`take()` returns an opaque `IMacOSAction` identity, not an Objective-C sender.
The preallocated ring preserves order, cancels queued generations on rebinding,
and latches capacity exhaustion for the caller to report after native dispatch.
Native receivers retain only action/mailbox state, not cancellation owners.
Dropping a queue cancels bindings even when a native action is pending.

The new queue passes reference and fresh self-hosted native/sanitizer checks,
including repeated delivery, overflow, wraparound, abandoned queues and native
destruction while opaque action aliases survive. Both BTRSmith frontends pass the
real SQLite Library/Settings journey and queued-action rebinding. A differing
target/action getter order found by product plan comparison is corrected in
reference lowering; the rebuilt product link plans now match. This does not complete native
application scheduling, portable factories, value-event snapshots or realtime
audio delivery. Capture native button drawing over an
opaque native background: transparent dark-mode captures lose destination-
dependent title rendering. The native regression checks visible title contrast.

Value-returning C one-shot calls expose an ordinary owning
`CallbackResult<NativeValue, CallbackRequest<IReceiver>>`: `.value` preserves the
native future/status and `.request` owns the completion handle. It is allocated
before native publication and uses normal class-field ARC. This replaces the
incorrect shallow-tuple projection; allocation tracking, not payload release
counts alone, must prove ignored-result, cancellation and exception cleanup.

`CallbackState`, `CallbackCancellation`, and `CallbackScope` own checked
one-shot native bindings with typed receivers and copied SDK messages.
`Library.GPU` now binds the first-party driver front
(`src/runtime/gpu/btrc_gpu_driver.h` via `src/stdlib/GPU/DriverImports.h`)
rather than a third-party GPU SDK, with monotonic-deadline waits replacing the
earlier async callback pump. Remaining raw native resource families and portable
GUI subtree shutdown follow this checked cancellation contract where native
callbacks apply.

`CallbackScope.track(ICallbackRegistration)` retains an existing cancellation
owner through ordinary interface ARC; it does not copy state or native identity.
The scope must outlive cancellation and drain. `GPUProgram.create` and
`GPUReadback.create` accept an optional owner, register the fully constructed
object, then begin native work. Never publish partial `self` from a fallible
constructor: BTRC correctly rejects that escape. Factory failure cancels the
registered object; the scope retains it until completion. Callers that omit the
owner must retain and drain the object themselves. Duplicate/self registration
is rejected, but arbitrary owning cycles are not statically proven safe.

Successful `CallbackState` cleanup releases its context on the cleanup executor,
including unpublished activation. A surviving cancellation alias retains terminal
status, not the context. Pending or failed cleanup retains the context. This
breaks the completed context/registration cycle before an unrelated worker can
collect it; it does not make abandoned active cycles safe or relax thread checks.

BTRSmith's player uses this scope for shader programs and readbacks, including
timed-out captures. Its host keeps native views alive through pending shutdown.
Twenty scope checks and four real GPU checks pass across both frontends,
including sanitizers; full product and portable-subtree qualification remain open.

`CallbackRequest<TReceiver>` is the one-shot caller-executor runtime owner for
generated Objective-C block bindings in both compilers. It reuses `CallbackState`
and `CallbackScope`: an outstanding gate admission begins before publication and
ends only at actual native completion. Cancelling suppresses consumer delivery
without releasing the receiver early. There is no native token or invented
unregister call. Inline completion waits for publication; admitted delivery must
drain before cleanup. The native holder must retain its ordinary ARC claim until
release. Wrong-thread calls, duplicate completion and premature destruction are
errors. The focused callback run passes 72 cases across both compilers, including
native inline/run-loop completion, publication failures and sanitizers. Four
additional native-object cases observe destruction after claimed/abandoned late
delivery, rather than inferring lifetime from a successful exit.

`IApplication.post(IApplicationWork)` uses this binding for bounded UI-thread
work on the real AppKit loop. Quit rejects new submissions and abandons queued
domain delivery without suppressing the native callbacks needed to drain it.
Work errors, including empty messages, surface from `run()` after teardown.
The application/button/container parity run passes 12 cases with fresh self-host
compilation, native lifetimes and sanitizers. Recursive scheduling exercises
2,048 tasks; capacity rejection, pre-run quit and native quit with pending work
preserve owned views until callback return.

Quit cancels an active native modal loop before awaiting admitted work that may
be blocked inside it. A real AppKit modal watchdog failed before this repair;
reference optimized/sanitizer runs now pass native and portable Quit. The directory
picker treats the SDK abort response as cancellation while rejecting unknown
responses. Fresh self-host qualification of these additions is in progress.
Asynchronous sheets/nested-dialog stacks, worker publication and automatic
native-control action draining remain open.

Unqualified `id` in Objective-C method signatures projects as a managed native object, not
`void*` or a presumed `NSObject` subclass. It retains actual object identity and
uses generated ARC retain/release adapters. Typed Objective-C instances may
upcast to `id`; returning from `id` (or a superclass) to a concrete class takes
the checked conversion `(T?)value`, which asks `isKindOfClass:` and yields null
on a mismatch (package-manifest.md, "Checked Objective-C downcasts"), never an
unchecked cast. No methods are statically available on `id`.
Protocol-qualified objects, generic object projections and `Class` remain
unsupported. This enables actual AppKit APIs such as progress-indicator
start/stop methods without handwritten native wrappers.

Native record inputs use ordinary owning BTRC classes, not managed references
hidden inside C records. Package bindings select `owned-records`, `record-inputs`
and typed `object-fields`; generated adapters materialize call-scoped SDK records.
A checked native descriptor graph is stored in an acyclic metadata catalog.
Mapped objects remain owned by the input; a callee's independently retained
object has a separate lifetime. The Metal-layer native-record regression verifies
both with weak observation and sanitizers. See the package manifest specification
for the supported mapping and its explicit borrowed-descriptor lifetime promise.

`GUI/MacOS/MacOSGPUSurface` owns an AppKit child view and Metal layer through
this path, handing a `BtrcGpuSurfaceSource` to `Library.GPU`. Real tests compose it with native scrolling/editing
and exercise fractional sizing, backing-pixel rounding, empty/restored bounds,
repeated explicit close and scope teardown, with both compilers and sanitizers.
Layout must call `refreshBackingSize` after attachment or display-scale changes;
automatic resize notifications and cross-display behavior remain unverified.
This is a rendering target, not a production renderer. A real SDK test now
configures a device, clears and presents at three sizes, and reads GPU pixels
back to verify their color. Both compilers pass optimized and ASan/UBSan runs.
Combined native/GPU capture and product integration remain open.

`GUI/MacOS/MacOSViewCapture.captureTiff` now returns owned native-view pixels
without desktop capture. It bounds backing-pixel count and encoded byte length,
and copies SDK data before its owner is released. Real capture was inspected
while the Mac was locked. Both compilers pass optimized/sanitized tests for
changed editor pixels, scrolling beneath a stable header, limits and retained
output after view teardown. This captures AppKit-drawn content only: GPU
readback composition remains open. C ImageIO and AppKit now compose in one
consumer: matching complete C/Objective-C records share the C SDK storage
type, independent of import order. Size, alignment, field types and offsets
must agree; mismatches remain errors. Both compilers pass real capture/decode
and packed nested-record ABI tests, optimized and sanitized. Objective-C-only
records retain their field-wise value projections.

Named opaque handle aliases now preserve slot-level const in `Handle const*`
through import, pointer operations, validation and C lowering. Both compilers
accept reads/copies/submission and reject slot writes, const-dropping and
incompatible callback signatures. This is deliberately narrower than arbitrary
layered native qualifiers. Reuse source-declarator qualifier-depth semantics;
flattened typedef constness cannot distinguish a read-only slot from a read-only
pointee. The native GPU driver layer replaces the earlier callback-driven GPU
wait path with monotonic-deadline waits in `btrc_gpu_driver.h`; other
asynchronous SDK request owners still need explicit lifetime and cancellation
handling.

Current native-window increment: `GUI/MacOS/MacOSWindow` owns creation, title,
content size and explicit close in BTRC, sharing `AppKitText` with the native
text field. Both parsers preserve SDK keyword names in member position, such as
`NSWindow.new()`; native classes no longer claim nonexistent BTRC allocator
symbols. Real AppKit window/field composition passes with both compilers and
sanitizers, alongside keyword-member AST parity and record rejection. Application
delegate binding, portable recursive layout and product GPU composition
remain unfinished.

`GUI/MacOS/MacOSScrollView` now owns a persistent native vertical viewport and
document. AppKit handles clipping, overlay scrollers and wheel behavior; BTRC
validates geometry, preserves/clamps top-relative offsets and detaches on close.
Both compilers pass tests composing nested scroll views beside a pinned native
editor, dispatching a pixel-wheel event and checking retained focus/selection,
including sanitizers and both import orders. This is not collection recycling
or product acceptance.

`GUI/MacOS/MacOSApplication` implements main-thread startup; `run()` enters
AppKit's own run loop, the only native event dispatch, and there is no embedded
pump (`nextEvent`, `dispatchEvent`, `updateWindows`, `waitForEvents` and
`pumpEvents` were removed; see native-ui-api-inventory.md). Read-only Objective-C object globals now project as owned
value reads through generated ARC/exception adapters; they never expose writable
native pointer slots. SDK nullability is preserved, nonnull reads are checked,
and local shadowing retains ordinary local semantics. Mutable object globals
remain rejected. Unsigned SDK constants retain their unsigned literal type,
including the full-width `NSEventMaskAny`.

Both compilers pass actual key dispatch into the native editor, scrolling,
sanitizers and both import orders (8 cases per compiler), plus object-global
reads/storage rejections (9 cases per compiler). The self-hosted checks use fresh
compiler `d6eda046e0dd835f6c2fa479c4650dbe`. This is not completed application
shutdown/delegate handling or product/native-GPU integration.

ImageIO decoding, BackgroundJobs, CoreAudio, LocalApplicationChannel and the macOS directory picker now own their behavior in BTRC using typed header imports. The picker uses managed Objective-C instances and generated message/ARC adapters. General C++ objects and remaining providers are unfinished. Native object identity and layout are preserved; wrappers do not mirror objects into unrelated pointer bags.

`GUI/MacOS/MacOSTextField` owns a real AppKit field through generated Objective-C adapters. It snapshots active editing via `validateEditing`, preserves same-value updates, and explicitly detaches on close. Native modules may select different methods of the same SDK class: both frontends merge compatible selections, preserve every contributing header (including categories), and reject conflicting signatures or lifetime metadata. Both frontends support SDK-proven superclass conversions and attach `NSTextField` through `NSView.addSubview` from BTRC. Implicit downcasts/sibling conversions are rejected; explicit cast semantics are not qualified by these checks. Real AppKit editing/selection/undo/redo/cleanup passes with both compilers and sanitizers. Event binding, native/GPU capture and BTRSmith integration remain unfinished; standalone editor tests are not product acceptance.

Objective-C methods now accept/return complete nested mutable scalar records, enabling native frame geometry. Generated C-compatible value structs cross the adapter boundary; structured field-by-field conversions preserve SDK values without assuming native packing or copying object storage. These are value projections, not a native buffer-layout/borrowing contract. Const/pointer/object/array/union/bitfield members remain explicitly unsupported. `MacOSTextField` is positioned through `IView.arrange(x, y, width, height)` in top-left logical points of its parent, which rejects nonfinite coordinates and negative dimensions and positions the actual AppKit control. Both compilers pass fractional-frame, editing and unsupported-record tests on the same frozen source. Recursive layout, collection recycling and native/GPU composition are still to be implemented.

Platform packages expose neutral APIs and isolate concrete SDK providers. Audio contracts live under `Audio`, with the CoreAudio implementation/header under `Audio/MacOS`; native control providers live under `GUI/MacOS`. Nested imports such as `Library.Media.Audio.AudioDevice` resolve exact package paths. Linux providers exist alongside the macOS ones and are selected by `[[package.providers]]` `os = ["linux"]` rows: `Audio/Linux` (ALSA), `GUI/Linux` (GTK4/Shim, native GPU surface), `Tray/Linux` (D-Bus, through the first-party wire client) and `LocalApplicationChannel/Linux` (`SO_PEERCRED`); `Digest`, `BackgroundJobs` and `Image` (its own PNG and JPEG codecs, through `Image/Portable`) use portable BTRC providers on Linux. Windows and Android select the same portable image decoder. BTRSmith's approved `docs/NativePlatformPlan.md` owns the consolidated UI/API delivery plan.

The legacy GUI `Surface` owns packed pixels through `OwnedBuffer<unsigned int>`, resize rollback, fills and readback in BTRC. Remaining font functions import their real header declarations, with explicit read-only string borrows. FreeType and font dispatch still require migration. The unused standalone GLFW/OpenGL presenter and its build wiring have been removed; native application windows and GPU views use the portable GUI interfaces and typed SDK providers. This is not BTRSmith visual acceptance.

`build/GuiOwnerIntegration.xml` recorded that ownership through both compilers,
sanitizers, allocation failures, existing GUI examples, actual FreeType rendering
and the then-existing window presenter (74 checks). Those historical artifacts
are not a current presenter regression gate. Retained raster/FreeType tests and
the native-plan GUI window, subtree, and GPU tests cover the current boundaries.

## Compiler boundary

- C enum imports use SDK-owned tags/typedefs with target-derived underlying types; const enum pointers and record fields retain their declared C storage type. Anonymous typedefs are not fabricated enum tags. Both compiler consumers execute real C tests, including negative values, unsigned storage, anonymous typedefs and rejected const mutations. Direct enum-tag selection and Objective-C enum-record value adapters are not established by this increment.
- An object-like macro named in a binding's `symbols` imports as a typed constant. Clang's preprocessor expands the macro name, so nested object-like macros, function-like invocations (a libc may spell `UINT32_MAX` as `UINT32_C(4294967295)`), `#` and `##` mean what they mean in the SDK's C; the reader then builds every literal, cast, enumerator operand and operator of the expansion through Clang's Sema. An integer constant expression becomes the same `enum_constant` record (`NativeConstant`) as an enumerator, so `( 1L << 2 )` is a `long`, `UINT32_MAX` an `unsigned int` and `((uint16_t)0xFFFF)` a `uint16_t`. An ordinary string literal, optionally parenthesized, nested or concatenated from adjacent literals, becomes a `string_constant` record (`NativeStringConstant`) typed `const char*` and carrying the literal's text. Both compilers project it like an SDK `const char* const` global: it is read-only, its address cannot be taken, and it does not convert to an integer. In a C binding, whose C unit includes the header, generated C names the macro itself in both cases. An Objective-C or C++ binding's C11 unit does not include its header, yet it can see a macro of the same name through another header: AppKit's unit sees IOLLEvent.h's `NX_DEVICE*KEYMASK` through CoreGraphics, and a re-declaration such as `static const int NX_DEVICELALTKEYMASK = 32;` expanded the macro inside itself (macOS CI on `c7f785e` failed that way in every AppKit test). So neither compiler declares an Objective-C or C++ integer constant, enumerator or macro alike, in the C unit: each reference folds to the constant's value cast to its projected type, `((int)32)` or `((unsigned long)1099511627776U)`, which is also an integer constant expression wherever C requires one. Adapters in the binding's own Objective-C or C++ unit still name the SDK symbol, because that unit includes the header. An imported integer constant of any binding is a value, not storage: `&NAME` is refused in both compilers with `Native constant 'NAME' is a value and has no address` (before, a C binding's `&MACRO` reached the C compiler, and an Objective-C binding's `&NAME` addressed the C unit's private copy). A macro that is itself function-like, wide or UTF-16/32 literals, literals that embed a NUL or are not UTF-8, and non-constant operands refuse with the reason, and a macro the binding does not name is never imported. Objective-C bindings refuse string constants, because their C11 unit does not include the Objective-C header and so cannot name the macro. `tests/unit/python/test_native_macro_constants.py` checks the reader, a Linux build and run, and diagnostic parity between the two compilers. `FreeType/FreeType.h` and `Audio/MacOS/Hardware.h` (CoreAudio's `kAudio*Key` strings) no longer re-spell SDK macros: they are umbrella includes, and their bindings name the SDK macros directly. `GUI/MacOS/AppKitEvents.h` is an umbrella include as well, and its Objective-C binding names `NX_DEVICELALTKEYMASK`, `NX_DEVICERALTKEYMASK`, `NX_DEVICELSHIFTKEYMASK` and `NX_DEVICERSHIFTKEYMASK` directly. `tests/unit/python/test_native_macro_constants.py` pins the folding on Linux with a C++ binding whose C unit sees a same-named macro, and checks that both compilers refuse the address of a C or C++ constant with the same diagnostic.
- Extend ordinary package imports with package-owned native bindings. Keep existing `#include` behavior compatible; it is not a typed import. Bindings identify headers, language, selected declarations and semantic overrides—not hand-copied function signatures or arbitrary build commands.
- Read headers through Clang with the actual target, SDK, language standard and package defines/includes. Import declaration identity, qualified types, layout, enums, overloads, availability and ownership attributes. Cache by those inputs and transitive header contents, never by pathname alone.
- Prefer a pinned Clang LibTooling reader for complete C-family semantics. Any build-time C++ reader exposes semantic data only; it does not become a product runtime or independent BTRC compiler. Both frontends consume the same versioned typed schema. Clang's debug AST dump is not the persistent schema.
- Integrate foreign declarations into source visibility, analysis and structured IR. Lower ownership and native calls in IR generation; emitters only render. Generated BTRC translation units stay strict C11. Necessary C++/Objective-C adapters become typed native-plan units, compiled for the selected architecture with the declared foreign toolchain.
- Unknown layout, ambiguous ownership, unsupported conversions or unavailable target APIs produce source-mapped errors. Never silently erase a type to `void*`, guess an integer return, trust a function as realtime, or fall back to another SDK.

The header reader now recognizes Objective-C selectors in standard
`+[Class selector:]` / `-[Class selector:]` spelling, including implicit property
accessors. Its typed data preserves interface identity, protocols, generic
arguments, instance versus class objects, qualified block signatures,
non-escaping parameters, Clang method families, consumed receivers and borrowed
interior results such as `NSString.UTF8String`. Both codecs validate these
fields. Package selectors feed source-level methods. Managed object storage is
being qualified; block copy/disposal and borrowed strings remain unfinished and
must be implemented before App's Objective-C can be removed.

Reference extraction/import verification passes 206 checks, including actual
Foundation methods and malformed lifetime/selector metadata
(`build/NativeObjCReferenceIntegration.xml`); structure/naming/ABI checks pass
59 (`build/NativeObjCHygiene.xml`). Fresh self-hosted reader/import/channel
verification passes 188 checks (`build/NativeObjCSelfhostIntegration.xml`,
compiler `08566d6f8e2b5ac17baf3fb689c32d4e`).

The C-family IR now represents message sends, autorelease pools and catch-all
exception boundaries explicitly. Only an `objective-c` translation unit may
emit them; ordinary generated programs remain C11, and realtime functions reject
these operations. Adapter bodies must nest the exception handler **inside** the
autorelease pool: letting an exception escape a pool leaked a marker in the
actual Foundation regression. Compile adapters with ARC, Objective-C exceptions
and ARC exception cleanup enabled; translate failure before leaving that scope.
Both emitters produce identical adapter code. The fresh reference/self-hosted
emitter/IR suite passes 121 checks (`build/ObjectiveCAdapterEmission.xml`, compiler
`e99a955de023a18ca4af88cbaa47eb49`), including real Foundation execution at O0,
O2 and with ASan/UBSan: 64-bit values, multiple selector arguments, and 1,000
normal/throwing calls per run with strong and autoreleased object cleanup.
Optimizer/realtime regressions pass 128 checks, CLI regressions 65, and
structure/naming/ABI checks 59. Formatting, Ruff and generated-code checks pass.
Mixed BTRC cleanup inside native scopes still requires implementation and
qualification; no additional App bridge is claimed removed.

Generated adapters now have a separate native-plan representation: schema 2
embeds emitted source with a unique name, language/standard and explicit
memory-management policy. The production builder compiles these units in private
temporary storage, keeps handwritten MRC units unchanged, chooses the C++ linker
when needed, and publishes only a successfully linked executable. Existing plans
without adapters remain schema 1; source-package containment is not relaxed.
Reference/self-hosted plan, builder, adapter and package integration passes 147
checks (`build/GeneratedNativePlanIntegration.xml`, fresh compiler
`3e7399829db7aa959b9e7c4e193f262c`); structure/naming/ABI/build-safety checks pass
86. Real Foundation and C++ exception tests execute the resulting binaries;
failure tests preserve existing output and remove temporary units.

Source imports now populate structured adapter units during lowering. For
example, selecting `+[NSThread isMainThread]` from a package's Foundation header
exposes `NSThread.isMainThread()` through its ordinary BTRC module import. Scalar
class methods call generated ARC thunks; SDK headers never enter the main C11
unit. Each thunk catches native exceptions inside its autorelease pool, returns
failure to C, and only then raises a BTRC exception. Method exceptions are
contained, and a BTRC error never unwinds across the native scope. Throwing foreign
destructors during pool drainage remain unqualified. The scalar checkpoint below
predates managed instance support. Protocol/generic objects and class objects, consumed
arguments/receivers, interior pointers and aggregate values remain unsupported.
Selector-to-method name collisions are rejected, not guessed.

Reference and fresh self-hosted verification execute the real Foundation entrypoint plus
64-bit/multi-argument, floating-point and void calls through the production
builder. The source-level failure probe runs 1,000 normal/throwing calls at O2
and under ASan/UBSan, with actual autoreleased-object counts returning to zero.
The final native/package/adapter suite passes 436 tests
(`build/ObjectiveCSourceFinalIntegration.xml`, compiler
`6bb876283350b7f9f5145110ce785222`); strengthened exception-message checks pass
four more (`build/ObjectiveCSourceFinalMessages.xml`). Optimizer, realtime, IR,
ABI and repository checks pass 247 (`build/ObjectiveCSourceFinalHygiene.xml`).
Ruff, formatting and generated-source checks pass. This is scoped qualification,
not the full compiler/platform matrix or completed provider migration.

Managed instances use distinct opaque C handle types for the actual native
objects. Generated ARC bridges borrow call arguments, retain returned objects,
and release BTRC-owned references on scope exit or exception cleanup. Native
objects never receive BTRC object headers or cycle descriptors. A BTRC owner
may hold a native object field, but native object graphs are not traversed by
BTRC's cycle collector. Generated ownership operations are non-throwing at the
C boundary and abort on a caught native ownership exception.

The reference compiler passes the real Foundation object probe at O2 and with
ASan/UBSan (`build/ObjectiveCManagedFieldsReference.xml`): 1,000 iterations of
nullable construction, instance calls, native argument/return aliasing, BTRC
function returns, field replacement, explicit release and exception cleanup,
with native live-object counts returning to zero. The matching self-hosted
implementation also passes the source suite: 16 reference/self-hosted checks
(`build/ObjectiveCManagedSource.xml`, compiler `1805067ff0d31bfc5b960bf3ade0631b`).
Final-tree source/emitter verification passed 54 checks
(`build/ObjectiveCManagedFinal.xml`, compiler `3f6ad1dbae0175b182cc065ec52b722d`);
the broader reference native-import suite passed 155, optimizer/realtime 69 and
repository/ABI/IR checks 92. These checks predate the buffer support below and do not
qualify collections, indirect calls, arbitrary ownership annotations or remove
an App provider.

The next increment imports `instancetype` as the selected native receiver type,
scalar-pointer parameters with their const/nullability qualifiers, and enum
constants as typed values without including Objective-C headers in C11. Required
arguments and native non-null results are checked at the BTRC boundary. Raw
pointer storage remains caller-owned; borrowed interior results remain unsupported.

Actual `NSString`/`NSURL` round-trips pass reference O2 and ASan/UBSan checks for
ASCII, accented and Japanese paths, byte counts using imported
`NSUTF8StringEncoding`, short-buffer rejection, and null arguments. Filesystem
output is checked against macOS's canonical decomposed UTF-8, not assumed to be
byte-identical to the input. A native method violating its non-null return
annotation also raises a checked BTRC error and releases its owner. These eight
checks (`build/ObjectiveCPathReference.xml`) and the full 161-check reference
suite (`build/ObjectiveCPathFullReference.xml`) pass. Fresh reference/self-hosted
source and emitter qualification passed 68 checks (`build/ObjectiveCPathIntegration.xml`,
compiler `bb574eaee0dd748a51d290e4b4cf367e`). This still does not remove the picker provider.

Scalar globals from Objective-C headers now use generated typed address accessors.
Reads and writes address the SDK-owned storage; `&name` preserves its identity,
including static constants such as `NSNotFound` and `NSModalResponseOK`. No SDK
values are hand-copied into BTRC declarations. Local bindings shadow imported names;
read-only globals remain const. These accessor-backed addresses require runtime
initialization and are rejected in static initializers. Native object/pointer globals
remain unsupported until their ownership semantics can be preserved. Real AppKit
constant and mutable-storage tests pass O2 and ASan/UBSan through both compilers.
Final source/emitter verification passes 82 checks (`build/ObjectiveCGlobalsVerified.xml`,
fresh compiler `2948d65354f227e566a54626f5bb5317`). The reference native/optimizer
run passes 177 checks (`build/ObjectiveCGlobalsFinalReference.xml`); structure,
naming, ABI, optimizer and static-initializer checks pass 93
(`build/ObjectiveCGlobalsFinalHygiene.xml`). Inherited AppKit selectors and the
actual picker replacement remain next; no provider was retired in this increment.

Selected inherited Objective-C methods now use Clang's superclass/category lookup.
The shared model preserves the requested receiver separately from the method's
declaring owner and canonical identity. `instancetype` projects to the receiver,
so an inherited `NSMutableString.stringWithUTF8String` factory creates a mutable
native object that can call its own and inherited methods. This does not yet
implement general BTRC conversions between native superclass/subclass handles.
Actual AppKit extraction and Foundation mutation/byte-copy tests pass O2 and
ASan/UBSan through both compilers, with identical link plans. The reference
reader/import suite passes 235 checks (`build/ObjectiveCInheritedReference.xml`);
fresh self-hosted reader and reference/self-hosted source/emitter integration
passes 135 (`build/ObjectiveCInheritedIntegration.xml`, compiler
`290ab963862937b939418c28f7388271`). Structure, naming, ABI, static-initializer
and optimizer checks pass 93 (`build/ObjectiveCInheritedHygiene.xml`). That
checkpoint qualified inherited imports, not the picker migration described below.

The directory picker now puts `NSString`, `NSOpenPanel` and `NSURL` operations
in `MacOSDirectoryPicker.btrc`, using caller-owned filesystem buffers, inherited
methods and SDK response constants. `ApplicationWindow.chooseDirectory` accepts
the concrete provider and snapshots typed outcomes without holding the native
application lock. BTRSmith supplies the macOS provider explicitly. The old
picker implementation, path storage, ABI entries and build inputs are removed.

Reference tests exercise real panel configuration, main-thread rejection,
native cancellation and programmatic completion of a real modal session with
its actual selected directory. Injected SDK failures cover missing URL, unknown
response, exceptions and insufficient buffers; Unicode filesystem bytes survive
later calls. O2 and ASan/UBSan pass (`build/DirectoryPickerReference.xml`). These
tests do not prove a user clicking the native acceptance button: automated
button actions did not dismiss the remote AppKit panel. That UI check remains
pending. Fresh reference/self-hosted integration passes 61 checks with compiler
`d4ff54f2a286b785e7255b1016239e90` (`build/DirectoryPickerIntegration.xml`);
its three skipped window checks pass when explicitly configured (one native
titlebar test and two real-window GPU tests). Nix App/GPU libraries rebuild
without the old picker symbols. Both reference and self-hosted BTRSmith consumers
build with identical native link plans, load a real PSARC fixture, present 120
frames and tear down cleanly. The self-hosted run reuses the reference catalog
and state. This is local integration with current libraries, not synchronized-pin
package qualification.

Native `realtime-safe` annotations are explicit reviewed assertions on selected header functions, not inferred from C linkage. Both frontends retain their declaration provenance and the IR verifier checks generated adapters. Known allocation/blocking/I/O effects cannot be overridden; ordinary function pointers do not gain realtime proof. Non-null checks trap without logging on certified paths. This enables the remaining BTRC render migration; it does not certify arbitrary audio plugins or remove callback lifetime requirements.

Native callback slots preserve incoming non-null promises on imported record
fields. BTRC callbacks accept those arguments without a copied SDK struct;
extraction/invocation/address-taking stays rejected until a checked indirect
adapter can preserve the preconditions. Non-null callback results also remain
rejected. Both compilers' real Apple mixer tests register an
`AURenderCallbackStruct`, call BTRC through the SDK and verify the supplied samples
at the mixer output, with and without sanitizers. The combined native consumer,
realtime and CoreAudio run passed **331 tests** (`build/NativeCallbackIntegration.xml`,
fresh compiler `29daa057077fd827916b7ad4f38ad27b`); naming/build/ABI hygiene passed
86 tests. Formatting, Ruff and generated-code consistency checks passed. This
qualifies the callback increment, not physical guitar operation or the full
platform matrix. It predates the CoreAudio replacement described below.

Clang recommends [LibTooling for full AST access](https://clang.llvm.org/docs/Tooling.html); its stable [C interface intentionally omits AST information](https://clang.llvm.org/docs/LibClang.html). Preserve the SDK's [ownership attributes](https://clang.llvm.org/docs/AttributeReference.html), supplementing only missing semantics.

## Lifetime and ABI

The one ownership model for C function tables, Objective-C protocols and blocks, JNI, COM and GObject, with its `native_abi.asdl` extension and ordered plan, is [native-interop-ownership.md](native-interop-ownership.md).

| Boundary | Required behavior |
|---|---|
| C values | Preserve typedef identity, pointer qualifiers, enum representation, record layout and exact callback signatures. Native headers remain the layout authority. |
| C resources | Distinguish owned results, borrowed views, consumed parameters and fallible creation. Associate the correct release operation with an owner; borrowing cannot outlive it. Not every native pointer is reference-counted. |
| Objective-C | Preserve class/protocol identity, selector signatures, nullability, method-family ownership, retain/release, autorelease pools and block copy/disposal. Keep exceptions inside the adapter boundary and make their policy explicit. |
| C++ | Resolve overloads and explicitly requested template instantiations with Clang. Preserve constructor/destructor, move/copy and borrowed-reference semantics. Catch exceptions in adapters and translate to a declared BTRC error; no foreign unwinding through generated C. |
| Callbacks | Reuse exact `CFunction`, owned closures and registration/drain barriers. Distinguish call-only versus retained callbacks and thread affinity. Foreign declarations cannot manufacture `RealtimeFunction` proof. |

Named importer exceptions, where a native handle is still released by hand
because the importer cannot declare it as a resource:

- **Unmanaged void-pointer handles.** A resource must be a record-pointer
  typedef, so a handle declared `typedef void*` cannot carry its release.
  Such a handle is kept on a single exit path that cannot throw before the
  release. No stdlib module holds one now: the case was libjpeg-turbo's
  `tjhandle`, until the Linux image decoder moved to BTRC's own PNG and JPEG
  codecs.

Raw ABI access remains an explicitly unsafe boundary, not the normal application API. Generated adapters may perform ABI/lifetime operations; filesystem, decoder, window and audio policy belongs in BTRC owners.

## Output checkpoints

Scope: migrate every handwritten native bridge, stdlib first. The initial providers are proofs, not the completion boundary. Audit all native sources, including runtime/tool/test code; retain only code with a concrete ABI, runtime, third-party or verification purpose. Do not merely rename C files or recreate pointer façades in BTRC.

1. **Typed C import:** real CoreFoundation string creation/query/release with inferred types and constants, plus record/callback coverage. Both frontends reject wrong argument types, ownership escape and double consumption. Run the actual SDK-linked executable, not a mock API.
2. **First migrated provider:** move ImageIO decode orchestration and cleanup into `MacOSEncodedImageDecoder`. Verify real PNG/JPEG/TIFF, invalid input, limits and every partial-failure cleanup path. Remove the superseded C implementation only after provider parity.
3. **Foreign objects:** actual Foundation object/block and an existing package's C++ RAII API. Verify shared identity, borrowed returns, destruction exactly once, exceptions and callbacks through generated adapters.
4. **Audio:** migrate CoreAudio lifecycle/state into BTRC using the proven ownership/callback primitives. Verify permissions, hot-plug, partial initialization, stop/drain and physical input/output; retain bounded allocation-free processing.

Each checkpoint includes focused reference/self-host parity, native execution and sanitizers where supported. Compiler completion still requires the full AGENTS.md matrix, bootstrap and synchronized pinned builds. Do not migrate the entire stdlib ahead of these working consumers.

## Migration inventory

The initial tracked-file inventory (2026-09-09) counted 58 native stdlib sources/headers (about 12.5k lines); that figure is historical. The current inventory below (2026-10-02) is regenerated from the tracked tree, and is still not a completed semantic audit: BTRC has 19 native stdlib headers (452 lines, no `.c`/`.m` sources) holding 37 `static inline` adapters, ten `src/runtime/core/` files, six `src/runtime/gpu/` files, 17 `src/runtime/windows-posix/` files, one Clang reader, six native-package example files and 69 test fixtures/probes. Inspect every file within each owner; a directory classification alone does not justify retaining its contents.

"Native files" counts tracked C, C++ and Objective-C sources and headers; "`static inline`" counts lines containing `static inline` in them, i.e. the remaining hand-written C adapters. Reproduce both with:

```sh
git ls-files src/stdlib | grep -E '\.(c|h|m|mm|cpp|cc|hpp)$' \
  | while read f; do printf '%s %s\n' "$(dirname "$f")" "$(grep -c 'static inline' "$f")"; done \
  | awk '{files[$1]++; inl[$1]+=$2} END {for (d in files) print d, files[d], inl[d]}' | sort
```

| Owner | Native files | `static inline` | BTRC destination / required proof |
|---|---:|---:|---|
| `src/stdlib/Media/Audio/Linux/` | 1 | 12 | `Alsa.h` keeps ALSA's enum-typed setters, the hint list's triple pointer and the scheduler call behind plain adapters; device policy lives in `LinuxAudioDevice.btrc`. |
| `src/stdlib/Media/Audio/MacOS/` | 1 | 0 | `Hardware.h` includes SDK headers only; the binding imports CoreAudio's string-key macros directly. BTRC owns inventory, configuration/rollback, aggregates, AUHAL setup/render/drain and retryable cleanup. Old session C/header/ABI removed; both-compiler runtime checks pass. |
| `src/stdlib/System/Concurrency/` | 1 | 0 | `NativeThreads.h` includes pthread/errno SDK headers only. `BackgroundJobs` owns queues, cancellation, completion, worker joins and disposal; old C executor/header/ABI/archive target removed. |
| `src/stdlib/Interop/DBus/Linux/` | 1 | 1 | `Socket.h` imports Linux SDK declarations and wraps the CMSG macros for receiving Unix descriptors. `Library.Interop.DBus` speaks the D-Bus wire protocol in BTRC over that socket; `Tray/Linux` and `Bluetooth/Linux` use it, so neither carries a D-Bus header or links libdbus. |
| `src/stdlib/Crypto/Hash/Apple/` | 1 | 0 | `CommonDigest.h` includes CommonCrypto only; `Apple.NativeSHA256Provider` binds `CC_SHA256` directly, on macOS, iOS and iPadOS. Linux and Windows use the portable BTRC `NativeSHA256Provider`. |
| `src/stdlib/GPU/` | 4 | 0 | `DriverImports.h` includes `btrc_gpu_driver.h` only; platform backends (`Metal/MetalDriver.m`, `Vulkan/VulkanDriver.c`, `Cuda/CudaDriver.c`) implement `BtrcGpuDriver` over OS frameworks, vendored Khronos Vulkan headers (`Vulkan/khronos/`), and dynamically loaded CUDA driver entry points. The driver front (`btrc_gpu.c`, `btrc_gpu_driver.h`) lives in `src/runtime/gpu/`. |
| `src/stdlib/GUI/FreeType/` | 1 | 0 | `FreeType.h` includes the FreeType SDK only; declarations and `FT_LOAD_*` constants come from the installed SDK. |
| `src/stdlib/UI/Native/Linux/` | 2 | 13 | `Wayland/Surface.c` supplies `BtrcGpuSurfaceSource` (`WAYLAND`) for `Library.GPU`; GTK4 shim units live under `Linux/`. |
| `src/stdlib/UI/Native/MacOS/` | 4 | 0 | `AppKit.h`, `AppKitEvents.h`, `CoreText.h` and `QuartzCore.h` include SDK headers only; the bindings name the four `NX_DEVICE*KEYMASK` macros directly (see the macro-constant rule above); controls, windows, fonts and Metal-layer surfaces (`BtrcGpuSurfaceSource`) are BTRC owners over generated Objective-C adapters. |
| `src/stdlib/Media/Image/Apple/` | 1 | 0 | `ImageIO.h` includes SDK headers only. Decode policy and cleanup moved to `AppleEncodedImageDecoder` (formerly `Image/MacOS/MacOSEncodedImageDecoder`; macOS and iOS share it); old C implementation/header removed. |
| `src/stdlib/Net/IPC/` | 1 | 0 | `Socket.h` holds SDK includes and the `LocalSocketAddress` typedef only. Peer credentials are a `LocalPeerCredentials` contract with macOS (`getpeereid`) and Linux (`SO_PEERCRED`, `LinuxKernel/LocalPeerCredentialsProvider.btrc`) providers selected by `[[package.providers]]`. The binding imports every socket and poll declaration the channel calls: `connect`/`bind`/`accept` project glibc's transparent-union address as `const sockaddr*` (closed 2026-10-02, D039), and `poll` takes the imported `pollfd` record. The hosted-row collision is resolved by tag aliases: an imported tagged record answers to its C spelling, so the channel's `struct pollfd` and `struct sockaddr*` name the imported `pollfd` and `sockaddr` rather than distinct hosted types. The channel calls no `fcntl`: descriptor flags belong to `Library.System.FileSystem.IO`'s `DescriptorFlags` in the root prelude, which keeps hosted declarations so the compiler never needs the header reader; a binding may still select `fcntl` through a whole-function variadic shape. Only `sys/stat.h` (the `S_ISSOCK`/`S_ISDIR` function-like macros), `errno.h`, `time.h` and `limits.h` remain hosted includes; `geteuid` and `unlink` keep their hosted rows and are declared through `Socket.h`'s `unistd.h`. Client/server ownership, framing, budgets, deadlines, permissions and conditional endpoint cleanup moved to BTRC; old C/header/hosted ABI/archive target removed. A Windows provider and Linux self-hosted qualification remain open. |
| `src/stdlib/UI/Native/Tray/MacOS/` | 1 | 0 | `AppKit.h` includes the SDK only; menus, callbacks and teardown are BTRC. |
| `src/runtime/windows-posix/` | 17 | — | Typed Windows providers; audit compatibility headers individually, no success-only POSIX shims. |
| `src/runtime/core/` | 10 | — | Separate unavoidable runtime machinery from movable stdlib policy; preserve bootstrap, ARC, exceptions and threading semantics. |
| `src/runtime/gpu/` | 6 | — | Compiler-only `@gpu` compute runtime. |
| `src/compiler/native_readers/NativeHeaderReader.cpp` | 1 | — | Build-time Clang AST access remains justified C++; no product policy here. |
| Native tests/examples | 75 | — | 69 under `tests/` and six in `examples/native-package/`. Keep genuine foreign-ABI oracles; update consumers and remove fixtures for retired bridges, not independent correctness coverage. |

`src/stdlib/UI/Native/` holds no native files: it is BTRC only.

**Named importer exception (2026-10-01): record-typedef resources.** A
`[native.bindings.resources.X]` entry must name a record-pointer typedef
(`FT_Face`). fontconfig declares `typedef struct _FcPattern
FcPattern` and passes `FcPattern*`, so `FcPattern` cannot be a resource, and
`Linux/LinuxFonts.btrc` destroys its two patterns explicitly with no throwing
call between creation and destruction. The Linux GUI's `SDL.h` keeps only the
`SDL_Event` union flattening, the cross-thread folder-dialog transaction and
the synthetic-input pushes; every other SDL and fontconfig call is a direct
binding.

BTRSmith's 14 production adapter files under `packages/{miniz,pugixml,sqlite,vgmstream,yaml,zlib}/native/` are also in scope; their nine native release probes/fixtures require individual review. Preserve pinned upstream implementations. Move our resource management, parser/decoder orchestration and error mapping into the package's BTRC objects, then delete superseded adapters after parity and real-content tests. Any remaining native file must have a specific documented purpose; migration is not complete with these bridges merely hidden behind new wrappers.

`EncodedImageDispatch` owns admission and content recognition (`EncodedImageSignature`) for every system decoder, and `AppleEncodedImageDecoder` owns the ImageIO format checks; its private decode transaction retains input and pixels while SDK handles borrow them. `__del__` releases the native resources before managed fields. `Image.tryCreate` makes pixel-allocation failure recoverable; CoreGraphics draws directly into the final buffer, followed by in-place BTRC alpha conversion. No resource or borrowed SDK value escapes through the public API. This is a verified concrete owner, not general compiler-checked native ownership.

The retired C implementation/header, fake decoder and old C smoke test are removed, together with obsolete hosted-ABI registrations. Retained C test code has two specific purposes: independently encode a multi-frame TIFF with the SDK, and intercept actual SDK calls to inject failures/count resource releases. Neither implements a decoder. Regression coverage includes actual PNG/JPEG/GIF/TIFF, portable DDS, limits/corrupt input, first-frame selection, all 65,536 channel/alpha combinations and 16 partial-failure paths. Actual generated providers execute under strict C11 and Apple ASan/UBSan.

## Implementation and verification

The poll-driven channel server now owns its listener, endpoint identity and
bounded peer collection in BTRC. Each peer owns its partial-frame/response
buffers and idle deadline. Requests retain a separate managed identity token,
not a raw server pointer or the server itself. Nonblocking EINTR yields rather
than monopolizing the application loop. Endpoint cleanup requires the recorded
user/device/inode and a successful bind; a preparation/bind collision cannot
delete an interloper. The remaining 710-line C server, header, old C-only fault
test, hosted ABI and archive target are removed. Their fault scenarios are now
real socket/filesystem tests in BTRC, including server replacement and stale
requests. Post-removal macOS verification passes all 16 channel tests through
both compilers, including ASan/UBSan and native link-plan parity
(`build/LocalChannelServerMigration.xml`, fresh self-hosted compiler
`63948e161d6fe1bc62aa1b286a2c6992`). Independent peers exercise the actual wire
protocol; the build asserts there are no handwritten channel compilation units.
Linux's reference path passes nine channel/ABI checks with GCC, Clang and
sanitizers (`build/LocalChannelServerLinux.xml`). Its `_GNU_SOURCE` definition
comes from the package plan before SDK headers are read. The final naming,
ABI, build-safety and package suite passes 117 tests
(`build/LocalChannelServerFinalHygiene.xml`). SDK structure fields retain their
native spellings after deletion of the C bridge. Linux self-hosted, Windows
provider selection and packaged BTRSmith qualification remain incomplete.

The subsequent BTRSmith consumer build exposed a strict-import regression:
transitive SDK typedefs made hosted `size_t` appear privately owned by the
channel module. Both visibility checkers now keep existing hosted SDK typedefs
globally available without exporting new SDK aliases or source-defined
typedefs. The minimal reference reproduction and visibility suite pass 35
checks; an additional source-typedef boundary test passes with all 34 visibility
tests. Fresh self-hosted qualification is recorded below; the earlier 16-test
report predates this compiler correction.
The BTRSmith retry exposed a second defect: duplicate SDK declarations imported
by multiple providers. Both importers now validate shared declarations' types,
record layouts, constants and call contracts, retaining every importing module
until visibility is checked. Analysis receives one canonical declaration,
preferring complete SDK record fields over an opaque projection. Conflicting
layouts or borrowing/realtime assertions are errors, not first-import-wins
behavior. Private SDK storage layouts preserve qualifiers while being compared;
comparison does not attempt to expose those fields as BTRC types.

The complete reference native-import suite passes 148 tests
(`build/NativeSharedSdkReferenceAll.xml`), including real shared CoreFoundation
calls under ASan/UBSan, both record import orders, incompatible declarations and
sibling visibility. The structure/naming/visibility suite passes 62 checks
(`build/NativeSharedSdkHygiene.xml`). BTRSmith's reference
`BTRSmithAgentOperationChannel` consumer builds and runs successfully against
the sibling sources: actual application requests, malformed-message recovery,
reconnection and borrowed-session lifetime pass. Its synthetic capture fixture
is not visual acceptance. Fresh self-hosted compiler
`0eafff7f6e2dad35bf71c795a26025ec` passes all 154 native-import/channel checks
without skips (`build/NativeSharedSdkSelfhostIntegration.xml`). The BTRSmith
self-hosted consumer also builds and runs successfully, with an identical link
plan to the reference path. These checks precede the Objective-C metadata
extension; its fresh qualification is separate. Sibling overrides do not
qualify the pinned packaged app.

CoreAudio's live provider now uses `CoreAudioUnit` in BTRC, with no handwritten
session/render C implementation or hosted session ABI. It owns the SDK unit,
channel maps, buffers, callback admission counters and the retained program.
Setup precomputes exact slice-clock offsets; the realtime callback performs
bounded copying/slicing and reviewed SDK calls without allocation, ARC or
checked runtime arithmetic. Stop/drain precedes disposal; failed uninitialization
or disposal preserves ownership for retry. The SDK owns record layouts.

Reference verification passed ten SDK fault/sanitizer cases, including partial
setup, delayed configuration, inventory changes, failed teardown and the live
provider's pending-cleanup path. The callback test covers 1–65,536 frames,
16–8,192-frame program limits, input/output channel selection, exact clocks,
partial input failure and buffer guards. Final verification passed **26 tests**
through both compilers, including real output-device callbacks/drain and
ASan/UBSan (`build/CoreAudioUnitMigration.xml`, fresh compiler
`d9265f0e7167e4bf4d5b1ababd08802b`). Naming/ABI/build/package checks passed 117
tests (`build/CoreAudioUnitHygiene.xml`). `UnitFaults.c` supplies SDK-shaped test
responses only. A subsequent reference-analyzer fix handles missing source
metadata on directly parsed ASTs; its regression verification is separate and
passes 65 storage and 18 native-global tests (`build/CoreAudioCopiedStorageFinal.xml`,
`build/NativeGlobalProvenanceFinal.xml`). It requires a fresh compiler before
final-tree qualification.

BackgroundJobs owns queues, cancellation, completion and worker lifetime in
BTRC. Its retained runtime entry handles ARC/exception thread-local state around
an SDK-created worker; that allocating boundary is never used for audio.
ImageIO owns decoding policy and explicit SDK-resource release in BTRC.
Neither migration establishes general compiler-managed native ownership.

The prior typed-callback checkpoint passed 331 native/realtime/CoreAudio tests
on compiler `29daa057077fd827916b7ad4f38ad27b`
(`build/NativeCallbackIntegration.xml`). That report predates the current
CoreAudio replacement. Historical reports are not final-tree qualification.

Next: qualify remaining consumers, migrate the remaining native providers and
implement general owned C resources and
Objective-C/C++ object adapters. A fresh complete compiler/platform matrix and
physical guitar/app acceptance remain required.
