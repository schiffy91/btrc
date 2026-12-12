# BTRC GUI

`import Library.UI.Native;` selects the native provider for the compilation target
through the `[[package.providers]]` entries in `btrc.toml`: `MacOS.GUIProvider`
(AppKit) for `macos`, and `Shim.GUIProvider` for `linux` (native Wayland),
`windows` (Win32 and Common Controls 6, with WebView2 for the web view),
`android` (the system's views through JNI) and `ios` (UIKit, for iOS and iPadOS). The
shim provider is one portable implementation over a C contract that each of
its platforms implements once (see "The shim provider" below). Call
`GUI.initialize()`, create a window and controls
with `GUI.createWindow`, `GUI.createColumn`, `GUI.createRow`,
`GUI.createButton`, `GUI.createTextField` and the other `GUI.create*`
factories, attach them, then enter `GUI.run()`.

The facade returns portable `I*` interfaces. `IApplication` declares every
view factory, so providers agree on one contract. `GUI` owns capacity
validation, the single application slot (`ApplicationSlot`) and run/close; a
provider's private `GUIProvider` supplies only the application and the native
services (image handles, the directory picker, text rasterization and
capture). The providers drain a closing subtree in `run()` for at most 10 s,
then throw `Native subtree shutdown did not complete`; on macOS the pending
owners stay retained so a later `GUI.close()` can finish them.

## Application and scheduling

`GUI.post(work)` schedules UI-thread work; `GUI.requestQuit()` stops admission.
`GUI.postAfter(delaySeconds, work)` schedules one cancellable delayed delivery
and returns an `ICallbackRegistration`. It shares the immediate-work capacity
(`GUI.initialize(workCapacity)`, default 256, 1 to 65536); overflow rejects
the new work without losing accepted work. Canceling its alias or closing the
application releases a waiting receiver without waiting for its deadline.
Delivery is never inline, errors propagate from `run()` after teardown, and
native views remain alive through the admitted call. Delay must be finite and
nonnegative. Delayed work may run late and is not a real-time or
display-synchronization API. Native GPU completion required for shutdown must
not use a domain callback that Quit intentionally abandons. Work must be posted
from the UI thread; worker-thread publication is a separate capability that
does not exist yet.

`run()` closes owned windows and detached views before returning or propagating
a work error. `GUI.close()` covers setup without loop entry and returns a
`CallbackCancellation`; `CALLBACK_CANCELLATION_PENDING` keeps the application owner. Enter `GUI.run()`
to drain that shutdown on the native executor. Closed aliases remain closed
after reinitialization. A work exception requests orderly quit and is rethrown
by `run()` after teardown.

`button.onAction(receiver, scope)` registers an `IButtonAction.invoke()` receiver
in a normal `CallbackScope` and returns an `ICallbackRegistration`. Keep that
scope with the independent component/application owner. Cancel before replacing
the receiver; scope cancellation and button close discard queued old clicks.
Model setters never synthesize actions. Native delivery is queued in click
order (a bounded `ActionMailbox`) and dispatched on the UI executor after
native event dispatch; callers do not poll an action queue.

Button and select typography is portable: bordered buttons and selects accept
fonts up to 20 points (`ButtonTypography.borderedMaximumSize()`,
`SelectTypography.maximumSize()`) and reject larger sizes instead of
overflowing the bezel; borderless buttons accept up to
`ButtonTypography.maximumSize()`, and cannot be re-bordered until their font
fits. `setBordered(false)` hides only the bezel; `setTransparent(true)` hides
all button drawing and is for hit targets, not labels.

[Native.btrc](../../tests/fixtures/gui/Native.btrc) is a portable application fixture:
edit a native text field, apply the window title through a queued button action,
then quit through the same application lifecycle. Its nested row/column layout
uses native intrinsic sizes, not manually assigned control frames.

## Views and layout

`IWindow`, `IView`, `IContainer`, `IStack`, `IGrid`, `IPanel`,
`IScrollView`, `IButton`, `ITextField`, `ILabel`, `ISelect`, `ISlider`,
`IImageView`, `IProgressIndicator`, `ILevelIndicator` and `IGPUView` are the
portable view contracts; they expose no SDK objects. Interface conversion
preserves the same owner: closing through a detached `IView` invalidates its
control aliases. `arrange(x, y, width, height)` uses logical points from the
parent's top-left and requires attachment first. Fitting sizes are native
minima, so a flexible text field may report zero minimum width. Visibility
denotes the control's own flag, not actual on-screen exposure.

`GUI.createRow(spacing)` and `GUI.createColumn(spacing)` return `IStack`.
Attach ordinary controls or nested stacks; the provider performs recursive
layout. Spacing defaults to eight logical points; `setPadding(top, right,
bottom, left)` sets nonnegative insets. `STACK_ALIGN_START`/`_CENTER`/`_END`
control cross-axis alignment. Native control sizes and reading order are
retained. Hidden children keep their space and parent; detach removes them
from layout. `layout()` flushes pending layout without rebuilding controls,
reading active editors, or replacing their undo state.
`GUI.createContainer()` remains the plain grouping primitive for explicit
placement. `GUI.createPanel(fill, radius)` is a filled container that can also
switch its descendants to a dark or light appearance.

`GUI.createGrid(columns, rows, columnSpacing, rowSpacing)` returns `IGrid`.
Set cells to detached child views; nested grids are ordinary children. Cells
own their attached subtrees: replacing or clearing a cell detaches its
previous view without closing it, allowing explicit reuse, and closing the
grid closes every occupied cell. A child must be detached before it moves to
another cell or container. Explicit row/column sizes return to content sizing
with `fitRow`/`fitColumn`; hidden rows and columns take no space.

Containers (`IContainer` and its stack, panel, scroll and grid forms) take
subtree lifecycle responsibility on `attach`; `detach` returns the same open
child. Closing an attached child through an alias is rejected. Parent close
and ordinary scope cleanup close descendants despite surviving aliases;
detached children remain independent. Multiple parents, ancestor cycles and
reentrant mutations are rejected. Children do not strongly retain their parent.

`IView.close()` starts shutdown once and reports completion. `pollClose()`
advances already-started cleanup without retrying failed native operations; it
reports `CALLBACK_CANCELLATION_NOT_REQUESTED` on a live view. Native controls complete immediately. A
container retains pending children, closes siblings independently, and removes
a child only after `CALLBACK_CANCELLATION_COMPLETE`. `isOpen() == false` means admission has
stopped, not that native cleanup finished. Dropping an unfinished subtree
owner is a diagnosed lifecycle error, not permission to free native borrowers.

`IWindow.attachRoot(view)` transfers a detached root to the window; replace it
explicitly with `detachRoot()` first. `root()` returns an alias, not another
lifecycle owner. The root fills the content area and resizes with the window.
Explicit window close and ordinary owner scope cleanup close the root subtree,
including controls held by aliases. Dimensions exclude native window chrome.
`isOpen()` and `isVisible()` remain safe after native or explicit close and
return false; operations needing a live native window still reject access.
The native close button closes an application-owned window's subtree from the
application loop, outside the native callback; consumers need not poll a
closing application-owned window themselves.

`IView.onPointer` and `onScroll` register synchronous, scoped native handlers;
return true to consume an event. A consumed press captures drag/release until
release, focus loss, detach, cancellation or close. Coordinates are view-local,
top-left logical points. `IWindow.onKey` routes keys before the focused control.

`GUI.modifierState()` returns the `AppKeyModifiers` held right now, outside
any event (macOS reads the session's state; the shim provider its
platform's). `Library.UI.Native.KeyChords` makes shortcuts configurable:
`KeyChord.parse("Primary+Shift+Z")` reads a chord (`Primary` is Cmd on Apple
targets and Ctrl elsewhere), and a `KeyChordMap` binds the caller's action
numbers to chords, rebinds and unbinds them, and as an `IWindowKeyHandler`
calls its `IKeyChordHandler` for the first chord a key press matches.
`AppKeyCode` covers every letter and digit, `- = , . /` and the page keys on keyboards that provide them.

In the viewer, `ImageGallery` registers its own touch handler. A contact or
compositor frame can change both pan and zoom. The viewer takes a multi-touch
sequence through release and consumes its matching precise scroll and magnify
events. A discrete wheel remains available. Single-pointer editing tools and
the grid keep their existing handlers.

`IView.onTouch` delivers contact frames with stable IDs, phases, positions
and a monotonic timestamp. The view that consumes the first frame keeps
the stream until it ends or the system cancels it. Direct positions are
view-local points. Indirect positions are normalized over the reporting
surface. `GUI.touchCapability()` describes the raw streams.

| Target | Touch input and system gestures |
| --- | --- |
| macOS | AppKit delivers individual trackpad fingers through `NSTouch`. A system shortcut such as switching Spaces can cancel the stream. |
| iOS and iPadOS | UIKit delivers the contacts of each `UIEvent`. Indirect and indirect-pointer touches carry the position UIKit supplies. UIKit does not expose the individual fingers on a trackpad. System edge gestures and interruptions can cancel touches. |
| Windows | `WM_POINTER` provides touchscreens and supported precision touchpads. The foreground Raw Input digitizer collection supplies other precision touchpad reports. Windows can reserve navigation gestures. |
| Android | A `MotionEvent` supplies every pointer and its ID. Touchscreen coordinates are direct. A touchpad supplies indirect contacts when Android reports them to the view. System navigation or a parent taking a gesture can send `ACTION_CANCEL`. |
| Wayland | `wl_touch` delivers touchscreen frames. Compositors with `zwp_pointer_gestures_v1` can deliver pinch, swipe and hold gestures. They may consume or cancel their own shortcuts. The protocol exposes no individual trackpad contacts. |

A Wayland gesture carries its finger count, pointer position at begin and
measured changes in translation, scale and rotation. A raw-only handler
receives contact frames. A handler that also implements
`IViewTouchGestureHandler` receives compositor gestures in
`AppTouchEvent.gesture` with an empty contact list.

`Library.UI.Native.TouchGestures` recognizes gestures from those frames: a
`TouchGestureSet` hands each frame to every recognizer it holds, so they run
at the same time. `PinchGestureRecognizer` (scale and centroid),
`PanGestureRecognizer` (centroid translation for a range of finger counts),
`RotateGestureRecognizer` and `SwipeGestureRecognizer` each take a finger
count and report a phase and a velocity, which an ended gesture can hand to
momentum. A custom recognizer implements `ITouchGestureRecognizer` and can
measure with `TouchCluster` and `TouchVelocity`. On macOS the system keeps
the trackpad's three- and four-finger swipes when they are turned on in
System Settings: the view sees those touches cancelled, so a recognizer with
the same finger count reports `APP_GESTURE_CANCELLED` or nothing. Keep
another path to anything such a gesture does.

`Library.UI.Native.TouchRecording` replays a recorded stream headless.
`TouchRecording.parse` reads a small text form (`surface`, `frame` and
`touch` lines) and `replay` runs it through the `TouchFrameAssembler` the shim
provider uses. The corpus includes [TouchGestures.btrc](../../../../tests/corpus/stdlib/TouchGestures.btrc).

`Library.UI.Native.Menu` describes native menus: a `Menu` of action items
(the caller's positive ids, a title, enabled, checked and an optional
`KeyChord` key equivalent), separators and submenus. `GUI.showContextMenu(view,
x, y, menu, handler, owner)` pops one up over a view at view-local points on
the executor turn after the call, never inside the input handler that asks,
and `GUI.setMenuBar(bar, handler, owner)` installs a `MenuBar` until the registration is cancelled. Query `GUI.hasSystemMenuBar()` and
`GUI.hasNativeContextMenus()` for the current provider. Each platform maps
the same menu tree and key equivalents to its presentation.

| Target | Menu bar | Context menu |
| --- | --- | --- |
| macOS | AppKit adds the application and Window menus to the system bar | `NSMenu` |
| Windows | Each window installs an `HMENU` and accelerator table | `TrackPopupMenuEx` |
| Wayland | Each window draws its bar above the content | Grabbed `xdg_popup` surfaces, including nested menus |
| Android | The activity's options menu and action bar | An anchored `PopupMenu` |
| iPadOS | `UIMenuBuilder` and hardware-keyboard equivalents | UIKit context menu, with the edit-menu presentation on earlier supported versions |
| iPhone | UIKit reserves the system menu bar for iPad | UIKit context menu |

A chosen action reaches `IMenuHandler.menuItemChosen` on the UI executor.
`MenuRecording` replays action IDs and dismissal without a display. It uses
the same snapshot of enabled actions as the shim, including disabled
submenus. A popup delivers one choice. A replay with `bar = true` accepts
additional choices before dismissal.

`GUI.chooseDirectory(request)` runs the provider's modal directory picker
(see `IDirectoryPicker.btrc`). `GUI.chooseFile(request)` runs the provider's
modal file and folder picker (see `IFilePicker.btrc`), supporting single/multiple
files, single/multiple directories, mixed files and directories (macOS), save
file, initial directory, and extension filters. On Linux both pickers ask the
desktop's `org.freedesktop.portal.FileChooser` service over the session bus and
return a backend-unavailable outcome if the desktop has no portal or cannot
satisfy the requested mode.
`GUI.createImageHandle(pixels)` converts decoded
pixels to a native image on any thread, before or after `GUI.initialize`.

## GPU views and capture

`GUI.createGPUView(capture = false)` returns `IGPUView`, an ordinary native child
for `IContainer`/`IWindow`. The view owns its frame renderer and the
pipelines and readbacks created through it. Call `poll()` from scheduled UI
work until it returns true, then `beginFrame(...)` refreshes backing-pixel
dimensions after layout and skips hidden/empty views; take `frameRenderer()`
after it, because an offscreen-backed view resizes by making a new renderer.
`frameRenderer().pass()` is the frame's render pass. `setExtendedDynamicRange(true)` asks for an HDR swapchain on macOS; `currentEdrHeadroom()` and `potentialEdrHeadroom()` report how far above SDR white the view's display can go now and at most (1.0 on SDR displays and on the shim provider). Create pipelines of
`@gpu(vertex)` and `@gpu(pixel)` functions with
`view.createPipeline(vertexFunction, pixelFunction, state)` and captures with
`view.readback(...)` so the view closes them before its device. On macOS a frame is
capturable only when the view was created with `capture = true` or after
`requestCapture()`; Linux GPU views render offscreen and are always
capturable. Shutdown closes renderer aliases immediately, drains asynchronous
work, then releases the GPU resources; the application shutdown loop keeps
polling pending views, and product code must not spin on the UI thread.

`view.configure(GPUViewConfiguration().depth(...).samples(4).space(...))`
selects a depth attachment (`GPU_DEPTH_NONE`, `GPU_DEPTH_FLOAT32`,
`GPU_DEPTH_FLOAT32_STENCIL8`), 1 or 4 samples resolved into the frame, and
the color space frames present in (`GPU_COLOR_SPACE_SRGB`,
`GPU_COLOR_SPACE_DISPLAY_P3`, `GPU_COLOR_SPACE_REC2020`,
`GPU_COLOR_SPACE_EXTENDED_LINEAR_FLOAT16`). It may be called before `poll()`.
`supportsColorSpace(space)` says whether the view's display presents a
space; a space it does not present falls back to Display P3 and then sRGB,
and `configuration().colorSpace` reports the one in use. Make pipelines from
`frameRenderer().renderState()` after configuring, and again when the
configuration or its color space changes. A view that is never configured
draws as before: no depth, one sample, sRGB. On macOS a configured view owns
the layer's color space and extended range, so `setExtendedDynamicRange`
only records its preference there. The Shim views render offscreen in the
space they settled on, and the window presents in the widest space its
views use; the painter converts the rest.

`MaterialView.tryCreate(kind)` returns the system's translucent material as
an `IMaterialView`, or null where none can show behind GPU content.
Attach it before a GPU view and call `MaterialView.showThrough(view)`: the
view's frames then composite with premultiplied alpha, and the material
shows wherever they are transparent. On macOS it is an NSVisualEffectView
or NSGlassEffectView beneath a Metal layer that is no longer opaque. The
shim places a material control beneath the window's drawn frame, presents
that frame with premultiplied alpha (`GPUSurfaceRenderer.setTransparent`)
and clears it over the material: a UIVisualEffectView (UIGlassEffect on
iOS 26) on iOS, the compositor's blur behind the window
(ext-background-effect-v1 or KWin's org_kde_kwin_blur) on Wayland, and the
system's blur behind a translucent activity, whose content is then a
TextureView, on Android 12 and later. On the Web it is a `<div>` with a
CSS backdrop filter beneath the canvas, which presents premultiplied. A
Win32 Vulkan surface composites opaque frames on most drivers, so Windows
has none. `Library.UI.Material.MaterialSurface` draws a frosted fill
wherever there is no material.

`GUI.capture(root, layers)` returns an image of a view subtree with each
`GUICaptureLayer`'s completed GPU readback composed in. It does not depend on
capturing an unlocked desktop. The Linux window already composites its GPU
children, so there the layers are only validated (see the Linux provider).

## macOS provider

AppKit providers and SDK headers live under `MacOS/`. Each GPU view owns its
own surface, device and frame renderer. Stacks and grids use AppKit layout
(`NSStackView`, `NSGridView`); detaching a stack child restores its previous
Auto Layout policy, and detaching a window root restores its previous
autoresizing policy. Failed attachment rolls back frame and resize policy;
indeterminate detach/shutdown failure remains unavailable without retrying
native cleanup. A failed container close remains unavailable and reports its
original error without retrying the child; native attachment errors roll back,
and an unsuccessful rollback leaves the container failed and retaining the
potentially attached child.

`MacOSApplication.run()` enters the real AppKit loop; `requestQuit()` requests
exit without tearing down controls inside the calling native callback. Native
application Quit uses the same request through a generated delegate. Owned
subtrees close before the loop stops; final application subscriptions drain
after loop return. A wake event is posted because AppKit observes `stop:` after
dispatching an event, not merely after running a timer. A pre-run request skips
loop entry only when no work remains to drain. The owner cannot be restarted
after closing. New windows are rejected as soon as Quit is requested, before
loop exit. Reentrant run/close and a second concurrent application owner are
rejected; failed construction cancels its unpublished subscription.

Posted work runs through an actual `NSRunLoop` one-shot block; completed
callback states are pruned on submission and delivery uses no polling timer.
Quit stops admission and skips queued domain work, but keeps native
completion callbacks alive until they return. Closing with pending work is
rejected: enter `run()` to drain it. Work may retain the application until
completion. `postAfter` uses a checked `NSTimer` stored-block binding in the
default run-loop mode, so it may run late during tracking/modal work.

The native close button is observed through a checked `NSWindow` delegate. For
application-created windows it marks the window closed immediately and signals
the run loop; closed windows are cleaned up before queued commands, cancelling
their stale button actions. Application `close()` cancels window subscriptions
and closes their trees; one failure does not skip siblings or retry an
indeterminate native close. The callback receiver contains only close state
and the wake signal, not a strong reference back to the window owner.

Button actions wake the loop through `MacOSRunLoopSignal`
(`MacOS/MacOSRunLoop.btrc`). A CoreFoundation source in the main run loop's
common modes coalesces wakeups for window cleanup and action delivery; it never
coalesces clicks. The source forwards to the existing scoped notification
adapter using a unique native name. Workers signal through an admission gate;
source teardown waits for admitted signal calls to return without blocking. Each delivery
batch is bounded by its starting size; remaining clicks schedule another
run-loop pass. Cancellation invalidates queued generations. Overflow is a
persistent error even if cancelled entries are subsequently pruned. Handler
failure requests quit and is rethrown after normal application teardown. The
application owns the wake subscription outside its receiver graph; ordinary
callback scopes own user subscriptions. Action delivery uses no polling timer,
raw receiver pointer or second reference-counting system.

If native modal work is active, Quit first stops that modal with the SDK abort
response so its caller can return. Views remain alive until callbacks drain;
the directory picker reports abort as cancellation. This uses AppKit's
[modal stop operation](https://developer.apple.com/documentation/appkit/nsapplication/stopmodal%28%29?language=objc),
not a nested polling pump. Asynchronous sheets and arbitrary nested-modal stacks
still need lifecycle integration and qualification.

`GUI.run()` enters AppKit's own run loop, the only native event dispatch; there
is no embedded pump. Applications use the target-selected factory and native
scheduling described above. GPU subtree shutdown, worker publication and broader
dialog handling still prevent full GUI qualification.

Pending window/subtree closure uses one application-owned native timer, armed
only while cleanup needs progress. It is independent of canceled domain work
and does not keep polling while idle. Closing one window retains its unfinished
tree without closing other windows; Quit also drains detached roots.

Composed capture (`MacOSComposedCapture`) inserts temporary native image views
for the GPU layers only during the synchronous snapshot. Successful and failed
captures remove them before returning, so a capture never leaves a frozen
image obscuring later GPU frames. Native regression tests check the child
hierarchy as well as rendered pixels. Capture over an opaque native background
so dark-mode controls can composite their title and bezel correctly.

The provider's `IMacOSView` interface lives with `MacOSView`. A checked
`(IMacOSView?)view` query projects the existing native owner for composition;
an incompatible implementation returns null. This is a provider integration
boundary, not a product API. The factory's `GUIProvider` and `ApplicationSlot`
modules are private, including named references through transitive imports.

Export policy: consumers import `Library.UI.Native` and the portable `I*` contracts,
never a platform module. Two provider modules stay exported on purpose as the
AppKit seam for `Library.UI.Native.Tray`: `MacOS.AppKitText` and `MacOS.MacOSRunLoop`.
Every other `MacOS.*` module and every `Linux.*` module is private to the
package; the Linux Tray talks to the StatusNotifierItem bus itself and needs no
GUI seam. The providers' own conformance fixtures, which assert native state
through their modules (AppKit readback on macOS; the provider's own event queue and a
stalled `ShimNodeView` on Linux), compile against a test data root whose copy
of this manifest re-exports them (`tests/harness/gui.py`); products
cannot. Inside the provider,
`MacOSButton(title, actions)` reports clicks through a
`MacOSActionQueue(capacity = 256)` (1 to 65536) that wraps the portable
`ActionMailbox` ring on the main thread and wakes the run loop: ordered, never
coalesced, overflow latched and reported by `take()` after native dispatch,
matched by `button.matches(action)`; close buttons before their queue. `MacOSScrollView` keeps AppKit's unflipped coordinates for native
document children while its public offsets count down from the top.

## The shim provider, and native Wayland on Linux

`Shim/GUIProvider` is selected for `linux`, `windows`, `android` and `ios` targets. Everything in `Shim/` is
portable BTRC: the application, the view tree and its layout, the windows'
frames and captures. It reaches the platform's display layer through one C
contract (`Shim/Shim.h`, `ShimControls.h`, `ShimSurface.h`, `ShimWeb.h`),
which each platform implements once: first-party native Wayland on Linux
(`Linux/Wayland/*.c`), Win32 on Windows (`Windows/Win32*.c`), Android's views
through JNI (`Android/Android*.c`), and UIKit on iOS and iPadOS (`IOS/UIKit*.m`).

On Linux the default provider speaks the Wayland protocol directly over the
compositor's socket with no GTK4, X11, Pango, Cairo, or link-time
`libwayland-client` dependency:

- Ordinary windows, controls, tooltips, select popups, modal alerts (`IWindow.showAlert`),
  clipboard transfers, text input (`zwp_text_input_manager_v3`), and software
  rendering run over the first-party wire client (`Linux/Wayland/Wire.c`,
  `Window.c`, `Scene.c`, `Platform.c`, `Input.c`, `Keymap.c`). No callback
  enters BTRC: Wayland events become plain records in the queue that
  `ShimApplication.run()` polls.
- Layout stays portable. Every frame walks the view tree back to front and
  hands `Scene.c` each control's frame and ancestor clip rectangle. Controls
  paint in software onto the window's shared-memory surface from `show()`
  onward, without starting a GPU driver until a GPU view requests one.
- `IGPUView` content is drawn by the window's GPU device onto a subsurface
  placed below the window, and `Scene.c` punches a transparent hole where each
  GPU view sits so controls placed before it stay behind it and controls placed
  after it draw over it. Only when a window creates a GPU surface does
  `Linux/Wayland/GPUConnection.c` open `libwayland-client.so.0` at runtime to supply
  the `wl_display` and `wl_surface` pointers the driver's backend needs
  (Vulkan's `VK_KHR_wayland_surface` requires both objects on one libwayland connection).
  The window hands them to the driver as a `BtrcGpuSurfaceSource`.
- `GUI.capture` composites the window's controls directly onto the software
  background or read-back GPU frame, preserving exact z-order and clipping.
- Keyboard handling reads physical key types, keypad bindings, Shift, Caps
  Lock, and Num Lock from the compositor's compiled XKB keymap, decoding named
  and numeric keysyms with the pinned xorgproto 2024.1 registry and Unicode
  17.0.0 case tables (including Greek, Cyrillic, Arabic, Hebrew, Armenian, and
  Thai layouts). Locale Compose sequences are not implemented in the first-party
  keymap reader.
- Text controls and `GUI.rasterizeText` use first-party TrueType/OpenType
  shaping and rasterization against the desktop's configured sans font (Noto
  Sans Regular/Bold is verified; select a font directory with `FONTCONFIG_FILE`
  if needed). Any UTF-8 text shapes (`Fonts/Linux/Fonts/SystemTextFont.btrc`):
  a line is split by bidi level (UAX #9 for one paragraph, with isolating
  run sequences), script and font, and each run gets the font's GSUB and
  GPOS lookups, Arabic joining forms and mirrored brackets. A character the
  desktop font lacks comes from an installed face found in the fontconfig
  family order: TrueType outlines (a variable font at its default instance),
  CFF or CFF2 outlines (a variable CFF2 face, such as the Noto Sans CJK
  collection, at weight 400, or 700 for bold), or CBDT color bitmaps, scaled
  from the nearest strike and drawn in their own colors. A character no
  installed face has draws as an outlined box. Caret stops are grapheme
  boundaries. Indic reordering and COLR color fonts are not implemented:
  those characters fall to another face or a box.
- Desktop accessibility (`Linux/Wayland/Accessibility.btrc`) speaks AT-SPI
  directly over the first-party D-Bus client, exposing windows, buttons,
  labels, editable text fields with Unicode selection/replacement, sliders,
  scrollbars, level indicators, spinners, modal alert routing, and automatic
  reconnect when `at-spi2-registryd` starts late or restarts.
- `GUI.chooseDirectory` opens `org.freedesktop.portal.FileChooser` over the
  session bus and parents the dialog via `xdg-foreign` when the compositor
  advertises it. If no directory portal is available, it returns a
  backend-unavailable outcome.
- `SharedFrameView` (`Linux/Wayland/SharedFrame.c` and `Linux/DmaBufReceiver.c`)
  presents completed DMA-BUFs two ways. A single-plane linear DRM `XRGB8888`
  or `ARGB8888` buffer backed by `udmabuf` or the kernel `system` DMA heap
  (verified via `/proc/self/fdinfo`) is read into the scene, preserving
  z-order composition and `GUI.capture`. Any other buffer, a GPU driver's
  included, is handed to the compositor without a copy through
  `zwp_linux_dmabuf_v1` (version 3 `modifier` events or the version 4 default
  feedback) when the compositor advertises its format and modifier and offers
  `wp_viewporter` and `wl_subcompositor`. It shows on a child surface above
  the window's own content. `GUI.capture` and the app driver's screenshot
  read such a frame back (`Linux/Wayland/SharedFrameCapture.c`) and draw it
  in the view's place after every control, as the compositor stacks the
  child surface above the window, with a later child surface above an
  earlier one. The 8-bit RGB formats are read through `Library.GPU`'s Vulkan
  DMA-BUF import on the first Vulkan device that imports the buffer's
  modifier. Everything else goes through EGL and OpenGL ES
  (`Linux/Wayland/SharedFrameGles.c`, the system's `libEGL` and `libGLESv2`
  opened at the first such capture): modifiers no Vulkan device lists, such
  as NVIDIA's compressed block-linear default, the 10-bit `XR30`, `AR30`,
  `XB30` and `AB30`, and `NV12` and `P010`, converted to RGB with the
  frame's encoding and range (BT.709 limited range unless the frame says
  otherwise). Where the planes' layout is byte-addressed (linear, Intel's or
  NVIDIA's tiling), each plane is imported as a one-channel `R8` or `R16`
  image and the capture converts the samples itself; otherwise the driver
  converts with the encoding and range as hints, and NVIDIA's ignores a full
  range. The route that read a format and modifier is remembered. A
  capture that no route can read fails instead of leaving a hole.

  The producer protocol is in `Linux/DmaBufReceiver.h`, and the receiver
  takes all three versions. A `BTF1` datagram is a 64-byte header and one
  descriptor per plane, for an image already complete. `BTF2` adds a 24-byte
  extension with the YUV encoding and range and, optionally, a DRM timeline
  syncobj descriptor and acquire point: a producer that synchronizes
  explicitly, as `linux-drm-syncobj-v1` clients do, may send the frame before
  its rendering finishes. The receiver holds such a frame, and the frames
  queued behind it, until the point signals (through the syncobj eventfd on
  Linux 6.6 and later, or a wait of at most 250 ms before it), and refuses it
  after 5 s. `BTF3` extends the extension to 32 bytes with a release point on
  a second syncobj descriptor (it may name the same timeline). The receiver
  signals it once nothing reads the planes: the view has a newer frame, the
  compositor has released the `wl_buffer` the frame was last committed in,
  and the software scene has unmapped it. The point carries the DMA-BUF's
  fences for reads still running on the GPU, so a producer that waits for it
  may draw into the buffer again. A refused frame is released at once. The
  render node syncobjs are imported on is open only while a stream sends
  syncobjs or a release point is outstanding. A buffer the compositor does
  not advertise or refuses is rejected.

  `UITelemetry.snapshotJson()`, and with it the app driver's `telemetry`
  call, carries a `shared_frames` section: delivered frames by how their
  acquire point was waited for (`implicit`, `signaled`, `eventfd`,
  `blocking`), release points signaled and how many waited on fences,
  whether the syncobj render node is open, and the route (`vulkan`, `egl`,
  or `egl-planes` for YUV converted from the planes) each captured format and
  modifier was read by.
- `Canvas2DView` (`Linux/Wayland/Canvas2D.c`, `Canvas2DRaster.c`) rasterizes a
  recorded drawing in memory when the drawing, the view's size or the scale
  changes, and the software scene composes the kept pixels.
- The optional [embedded-web package](../../../packages/embedded-web/README.md)
  supplies the WebKitGTK control outside `src/stdlib` through the toolkit-neutral
  external-control ABI in `EmbeddedWebHost/BtrcEmbeddedWebHost.h`. Call
  `EmbeddedWeb.install()` before the first `WebView.create()` or use
  `EmbeddedWeb.create()`. Plain `Library.UI.Native` programs that do not import
  `src/stdlib/UI/Native/WebView` never link WebKitGTK or GTK4.
- X11 is not supported by the default Linux provider (no GTK4/X11 backend;
  Xwayland is not required for Wayland sessions). X11-only environments require
  a Wayland compositor such as `labwc`.
- Every provider and application entry point except `createImageHandle`
  requires the thread that called `GUI.initialize`.
- To build a standalone Linux GUI example directly:

```sh
python -m tools.ui.build_wayland_preview tests/fixtures/gui/Wayland.btrc -o /tmp/btrc-wayland
/tmp/btrc-wayland
```

Pass `--compiler /path/to/btrcc` to use the self-hosted compiler. Both
`tests/fixtures/gui/Wayland.btrc` and `tests/fixtures/gui/Native.btrc` run inside a Wayland
session.

On Windows the same provider runs over `Windows/Win32*.c`:

- A window is a top-level `HWND`; its drawn content is presented on a child
  window that fills the client area and lies below every control. A control
  is a child window above it (`Button`, `Edit`, `Static`, `ComboBox`,
  `msctls_trackbar32`, `msctls_progress32`, `ScrollBar`), so each is what
  UI Automation and the system's themes expect. Until a control is placed
  in a window it lives in a hidden window of the shim's own.
- A control's frame is its window's. The rectangle its ancestors clip it to,
  and the GPU views placed after it, are cut out of its window region, which
  is how a scroll view clips and how drawn content shows over a control
  placed before it.
- Common Controls 6 comes from an activation context (the manifest
  `shell32.dll` carries), so a program needs no manifest of its own.
- The web view is the system's Evergreen WebView2 Runtime (supplied by
  Windows 11), discovered directly via `WEBVIEW2_BROWSER_EXECUTABLE_FOLDER`
  or the EdgeUpdate registry keys and loaded by absolute path without
  shipping `WebView2Loader.dll` beside the program. Without the runtime,
  `WebView.create()` throws with the discovery or activation error.
- A slider, a select and a scroll bar show what the program gives them and
  never change it themselves: the shim reads the mouse and keys and reports
  what a person asked for.
- A fill or picture that is not opaque is drawn over the window's own
  colour: a child window has nothing behind it to blend with.

On Android the same provider runs over `Android/Android*.c`, which reaches
the system's own views through JNI (`Android/Java`, package `dev.btrc.shim`):

- The program is the shared library of an app whose one activity is
  `ShimActivity`. Its `main` runs on a thread of its own; every call of the
  contract does its work on the activity's UI thread and returns when it is
  done, and what a person does comes back as events the program polls. No
  callback enters BTRC.
- A window is one layer of the activity's frame, and the session gives it
  the whole of it: the last window shown is the one on the screen, and a
  window keeps the size it asked for only until it is first shown. A window
  is a whole number of points each way, since a point is rarely a whole
  number of pixels.
- A control is an `android.widget` view (`Button`, `TextView`, `EditText`,
  `SeekBar`, `ProgressBar`, `ImageView`; a select is a button that opens a
  list) in a slot that clips it to its ancestors and cuts out the GPU views
  placed after it. Drawn content is presented on a `SurfaceView` beneath
  the controls.
- A window's surface is its `ANativeWindow`, handed to the GPU driver as a
  `BtrcGpuSurfaceSource` and held until the window is destroyed. The
  driver's backend chooses the graphics API that presents on it.
- The web view is `android.webkit.WebView`. Its engine fetches only over
  http and https, so the bundle's page lives at a host that resolves to
  nothing and whose every request the provider answers; the program is told
  of `app://bundle/` all the same.
- Escape in a text field is the field's, before the soft keyboard can take
  it to hide itself. Back is the window's close request.
- Dark or light is the theme controls are made in: one made before the
  appearance changed keeps the one it has. There is no folder to choose by
  path, so the directory picker reports that it is unavailable.
- An app has no pkg-config search path, so its build gives the compiler and
  the linker the GPU driver's libraries (Library.GPU's manifest names them)
  and packs them and the shim's Java into the app (`tests/targets/android/gui.py` does this
  for tests, with the SDK's own tools). `ShimActivity` also installs the
  Java halves of other packages and calls them, so those go into the app
  too: Library.UI.Theme's `Android/Appearance.java` among them, which
  `onConfigurationChanged` tells of each change.

On iOS and iPadOS the same provider runs over `IOS/UIKit*.m`:

- UIKit owns the process. An app links with `-e _btrcUIKitMain`, which
  enters `UIApplicationMain` and never returns; the program's `main` runs on
  a thread of its own. Every call of the contract does its work on the main
  thread and returns when it is done, and what a person does comes back as
  events the program polls. No callback enters BTRC, and `GUI.run` is the
  program's own loop as it is everywhere else.
- A window is a `UIWindow` of the app's scene, and the scene gives it the
  whole of itself: the last window shown is the one on the screen, and a
  window keeps the size it asked for only until it is first shown. Its
  content is the safe area, a whole number of points each way, so nothing a
  program places lies under the status bar, the sensor housing or the home
  indicator. A rotation, a split view and a resized scene are the window's
  new size (`WINDOW_RESIZED`); the contract has no size class of its own.
- A control is UIKit's (`UIButton`, `UILabel`, `UITextField`, `UISlider`,
  `UIActivityIndicatorView`, `UIProgressView`, `UIImageView`; a select is a
  button that opens a list) in a slot that clips it to its ancestors and
  cuts out the GPU views placed after it. Drawn content is presented on the
  content view's own `CAMetalLayer`, beneath the controls, which the GPU
  driver's Metal backend presents on.
- A text field keeps what is typed as typed: it does not capitalize,
  correct or substitute. A slider shows the value the program gives it and
  reports where a finger asks it to go.
- Keys are a hardware keyboard's, read before any view acts on them.
  Command-W is the window's close request; Escape in a text field is the
  field's. A pointer's hover and a wheel or trackpad's scrolling reach a
  view where the device has a pointer; a finger is a press, a drag and a
  release.
- The web view is `WKWebView`, with a scheme handler that serves the bundle
  at `app://bundle/` and a store that keeps nothing. A link a person taps
  to somewhere else is handed to the system, which opens it in Safari.
- Dark or light is one setting for the application, applied live. The
  system's folder picker lends a folder for as long as a program holds its
  security scope, not a directory to open by path, so the directory picker
  reports that it is unavailable.
- Where the system gives an app more than one scene (iPadOS), the program's
  windows live in one of them: the first to connect, or a second one the
  provider asks for when `BTRC_SHIM_SCENE=second` is in the environment.
  When the system takes that scene away, its windows are asked to close and
  move to another scene if one is connected.
- An app has no pkg-config search path, so its build gives the compiler and
  the linker the GPU driver's libraries and frameworks
  (`tests/targets/ios/gui.py` does this for tests, with Xcode's own
  tools, and packs the bundle a scene-based app needs). `BTRC_SHIM_OUTPUT`
  names a directory that receives what the program prints and its result.

The shared conformance suite (`tests/native/gui/conformance`) is the
regression: each case runs through both compilers on X11 and on Wayland with
real input (XTEST; a wlroots compositor's virtual pointer and keyboard) in a
private session from `.github/ci/headless-session.sh`. `LinuxGUIShutdown.btrc`
proves a subtree that never finishes closing fails `run()` after the drain
deadline, `LinuxEventBoundary.btrc` that a burst of input is delivered
losslessly in bounded turns, and `ShimPlacement.btrc` that controls are
placed at `show()`. Linux CI runs every shard in such a session with Mesa's
lavapipe Vulkan driver, so they run there as they do locally.

## Raster surfaces

The rest of this file covers the offscreen raster surface. `Surface` owns its
pixel buffer, resizing, fills, bitmap text, blending and readback in BTRC.
Native windows and product controls use `Library.UI.Native`; painted widget
trees use `Library.UI.Canvas`. The legacy immediate-mode widgets (`RasterGUI`,
`GUIApp`, `Theme`, `GUIInput`, `Color`) and the declarative `View` tree were
removed: they duplicated `Library.UI.Canvas` and `Library.Media.Image` inside the
OS-native group.

Raster is opt-in: import it with `import Library.UI.Fonts.Raster;`; no native
raster archive or header is needed. `Surface.opened()` reports invalid
dimensions or backing-allocation failure. Failed resize preserves the old
image; successful resize preserves overlapping pixels and clears newly exposed
pixels. `pixels()` is a synchronous borrow, invalidated by resize or owner
destruction; there is no opaque `Surface.handle` or native surface destructor.

## Layout

| File | Role |
|------|------|
| `Native.btrc` | The `GUI` facade: application slot, view factories, scheduling, directory picker, text rasterization and capture. |
| `ApplicationSlot.btrc` | Package-private single application owner the facade publishes and clears. |
| `IApplication.btrc` | `IApplication` lifecycle and view-factory contract, `IApplicationWork`. |
| `IWindow.btrc`, `IView.btrc` | Window and view contracts, pointer/scroll/key handler interfaces. |
| `IContainer.btrc`, `IStack.btrc`, `IGrid.btrc`, `IPanel.btrc`, `IScrollView.btrc` | Container contracts: plain grouping, rows/columns, grids, filled panels, vertical scrolling. |
| `IButton.btrc`, `ITextField.btrc`, `ILabel.btrc`, `ISelect.btrc`, `ISlider.btrc` | Control contracts, with the portable `ButtonTypography` and `SelectTypography` limits. |
| `IImageView.btrc`, `IImageHandle.btrc` | Image presentation and worker-safe native image handles. |
| `IProgressIndicator.btrc`, `ILevelIndicator.btrc` | Indicator contracts. |
| `ICanvas2DView.btrc`, `Canvas2DView.btrc`, `Canvas2D.btrc` | A view that keeps a recorded 2D drawing and redraws it itself, and the recorder: `Canvas2DDrawing`, `Canvas2DPath`, `Canvas2DGradient`. `Canvas2DList.c` checks and walks a drawing for each platform's painter. |
| `ISharedFrameView.btrc`, `SharedFrameView.btrc` | A view that shows frames another process publishes without a copy, polled with `presentPending()` or pushed through `onFrameAvailable`. |
| `IGPUView.btrc` | GPU child view contract: frames, `@gpu` pipelines, readbacks. |
| `GPUFrameStream.btrc` | `GPUFrameStream<T>`: host-written per-frame GPU buffers, three deep so a frame never overwrites what an earlier frame still reads. |
| `IDirectoryPicker.btrc` | Directory-picker request/outcome values and contract. |
| `IFilePicker.btrc` | File- and folder-picker modes, filters, request/outcome values and contract. |
| `GUICaptureLayer.btrc` | `GUICaptureLayer`: completed GPU readback pixels for `GUI.capture`. |
| `../Fonts/TextRun.btrc` | `TextRun` and `TextRasterization`: one shaped line rasterized by the provider's system text. |
| `ActionMailbox.btrc` | Bounded, ordered click storage both providers deliver button actions from. |
| `../Fonts/GUIInt.btrc` | Saturating integer geometry for raster measurement. |
| `../Fonts/Raster.btrc` | BTRC-owned `Surface` storage, resize, clear/fill/blend, bitmap and scalable text, readback/PPM. Colors are `Library.Media.Image` `RGBA` values. |
| `../Fonts/Font.btrc` / `../Fonts/IFontFace.btrc` | Managed per-surface selection, the `IFontFace` contract and owned glyph/metric snapshots; scalable rasterization lives in `Raster.btrc`. |
| `../Fonts/Fonts.btrc` | First-party `Fonts.load` factory dispatching by magic bytes to `OpenType/` and `Bitmap/` readers without `libfreetype`. |
| `MacOS/` | AppKit provider: `GUIProvider`, `MacOS*` views and application, run-loop signal, composed capture, SDK headers. |
| `Shim/` | The provider for platforms whose toolkit is reached through a C contract: `GUIProvider`, `WebViewProvider`, `Shim*` views and application, the window compositor `ShimPainter` and its shaders (`ShimPainterShaders`), and the contract's headers (`ShimSurface.h` describes a window's surface to the GPU driver). |
| `Linux/` | Native Wayland provider (`Wayland/`: wire protocol, windows, controls, software scene, AT-SPI accessibility, shared-frame DMA-BUF receiver, lazy GPU subsurface bridge), portal directory picker, and desktop font configuration. |
| `Android/` | The contract over Android's views through JNI: `AndroidShim` (windows, events, controls, text), `JavaText.h` (the UTF-8 and UTF-16 conversion every Java string crosses), `AndroidSurface`, `AndroidWeb`, and `Java`, package `dev.btrc.shim` (`ShimActivity`, `Shim`, `ShimWeb`, `Slot`), the Java an app compiles in. |
| `IOS/` | The contract in UIKit, for iOS and iPadOS: `UIKitShim` (the app's entry, scenes, windows, events, text), `UIKitControls` (UIKit's controls in clipping slots), `UIKitSurface` (the content's `CAMetalLayer`), `UIKitWeb` (`WKWebView`). |
| `Windows/` | The contract in Win32: `Win32Shim` (windows, events, text), `Win32Controls` (Common Controls 6 as child windows, placed and clipped by window regions), `Win32Surface`, `Win32Web` (WebView2). |

## Quick start

Render to an offscreen buffer, inspect pixels or save a PPM:

```btrc
import Library.Media.Image;
import Library.UI.Fonts.Raster;

var surface = Surface(320, 200);
surface.clear(RGBA(250, 248, 245));
surface.text(16, 16, "rendered offscreen", RGBA(43, 38, 34), 2);
surface.savePpm("out.ppm");
```

## Fonts (UTF-8 + scalable)

Raster text is UTF-8 throughout: `Surface.text` and `Surface.textWidth` decode
codepoints, including replacement characters for malformed input. Bitmap text
uses the bundled 8×8 cells; scalable text uses owned glyph snapshots.

Two backends:

- **Bitmap (default, zero-dependency).** A bundled 8×8 font (5×7 glyphs in an
  8×8 cell) covering digits, A–Z and common punctuation; lowercase maps to
  uppercase and non-ASCII codepoints render as a box.
- **Scalable (explicit, owned).** `Font(face)` accepts an `IFontFace` whose
  metrics and glyphs are immutable owned snapshots. Select the font separately
  on each surface; its measurement follows that selection:

  ```btrc
  import Library.UI.Fonts.Raster;
  import Library.UI.Fonts.Font;

  // face is an IFontFace supplied by the font provider.
  var font = new Font(face);
  surface.setFont(font);
  surface.text(10, 10, "Música", RGBA(255, 255, 255), 1);
  surface.setFont(null); // explicitly restore this surface's bitmap font
  ```

  The surface retains its selection after the caller's local font goes out of
  scope. Draw and measurement retain their own local snapshot. Selection and
  pixel mutation belong to the surface's synchronous owner; this is not a
  concurrent drawing API. Missing glyphs are skipped, never silently replaced
  by another font. `Font.use()` and global `Font.useBitmap()` are removed:
  selection is explicit, independent between surfaces, and unaffected by
  loading or destroying another font. Native GUI controls use system fonts and
  are not affected by raster font selection.

File loading is first-party and carries no native SDK or `libfreetype` dependency:

```btrc
import Library.UI.Fonts;

surface.setFont(Fonts.load("/path/to/font.ttf", 18));
```

`Fonts.load(path, pixelSize)` detects the font format from file header magic
bytes rather than filename extensions and reads the file into memory at open,
so loaded faces continue to work if the source file is later unlinked.

Hinted and unhinted TrueType outlines (`.ttf`, `.ttc` face 0, `.woff`,
`.woff2`) decode through the first-party zlib and Brotli WOFF containers, the
TrueType bytecode interpreter (general projection and freedom vectors, twilight
zone, control-value tables, super-rounding, deltas, and point-flag flips), and
the anti-aliased scanline coverage rasterizer. Name-keyed and CID-keyed
(`FDArray`/`FDSelect`) CFF1 and CFF2 OpenType fonts (`.otf`, `.otc` face 0,
`.woff`, `.woff2`) support Type 2 charstrings, `BlueValues`/`OtherBlues`/`FamilyBlues`
alignment zones with small-size blue boost, horizontal stem fitting,
`hintmask`/`cntrmask`, `flex`, accented `endchar` (`seac`), custom
`FontMatrix`, and arbitrary UPM and pixel sizes. Bitmap fonts support X11
`.pcf`, gzip-compressed `.pcf.gz`, Adobe BDF 2.1/2.2 (`.bdf`), and bitmap-only
SFNT `CBLC`/`CBDT` color PNG strikes and `EBLC`/`EBDT` (`bloc`/`bdat`)
monochrome/grayscale strikes at their stored pixel sizes.

`Fonts.load(path, pixelSize)` throws on a missing path, an unloadable or
corrupt file, or a nonpositive pixel size instead of silently falling back to
the bundled 8×8 bitmap font. Face metrics are computed at load. Stateful outline
and bitmap-strike faces admit one `glyph()` call at a time (overlapping calls
throw) and return immutable owned snapshots with an explicit 64 MiB bitmap
limit.

Known limitations compared to `libfreetype`: legacy PostScript Type 1
(`.pfb`/`.pfa`) and `FREETYPE_PROPERTIES` environment tuning are not
supported. `Fonts.load` draws a variable CFF2 font at its default instance;
system text picks a weight, but advances stay the default instance's (HVAR is
not applied). Unhinted TrueType outlines are rasterized
directly at the requested pixel size without a separate autohinter, and CFF1
vertical stems are not grid-fitted. `FontSnapshotConformance.btrc`,
`GUIFontConformance.btrc`, `HintedFontConformance.btrc`,
`CFFMeasurementConformance.btrc`, `MonochromeFontConformance.btrc`,
`LegacyBDFFontConformance.btrc`, and `ColorBitmapFontConformance.btrc` in
`tests/native/gui/` cover the snapshot domain and first-party loader.

## Dynamic resizing

`Surface.resize(w, h)` changes the owned pixel buffer dimensions; callers
redraw at the new size.

## Caveats

- Surfaces draw into CPU-owned offscreen pixels. Native window/control
  presentation belongs to the portable GUI factory and its selected provider.
- Drawing is rectangles, blending and text; it is intentionally minimal.
