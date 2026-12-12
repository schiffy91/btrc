# Native and themed UI

Status: design for the `m2/ui-prefabs` track, 2026-12-11. Builds on
`Library.UI.Native`, `Library.UI.Render` (`UISurface`), `Library.UI.Theme`,
`Library.UI.Material`, `Library.UI.Icons`, and the accessibility, focus and
scroll work on `m2/ui-foundation`.

Apps should feel native on each OS. A prefab is therefore a semantic
component (a toolbar, a table, a slider) with two renderers:

- **Native mode** (the default) builds the component from the platform's
  real controls: AppKit on macOS, UIKit on iOS and iPadOS, framework Views on
  Android, DOM elements on the web. The system draws them, including Liquid
  Glass on macOS 26 and iOS 26, and supplies their accessibility, keyboard
  behaviour, scrolling physics and appearance.
- **Themed mode** draws the component with the GPU engine from theme tokens,
  so it looks the same on every platform. An app or a window opts in.

Windows and Linux each get two native toolkits, chosen when the program
starts: WinUI 3 (Windows App SDK) or Win32 common controls on Windows, Qt 6
or GTK 4 with libadwaita on Linux. Section 8 fixes the selection rule, the
provider interface those four toolkits implement and the conformance suite
every provider must pass, so separate agents can build them independently.

## 1. Component model

A prefab has four parts. Only the last two differ between modes.

| Part | What it holds | Written |
| --- | --- | --- |
| Schema | name, typed props with defaults, named slots, the tokens it reads | once, in `.prefab.toml` or a BTRC class |
| Semantics | role, label, value, state, which command each action runs, keyboard contract | once |
| Native renderer | builds and patches `Library.UI.Native` views (`IButton`, `IToolbar`, ...) | once, against the `I*` interfaces, never per platform |
| Themed renderer | declares elements in `UILayoutArena`, records render commands, describes itself to the accessibility tree, handles input | once |

The native renderer is written against the platform-neutral interfaces in
`Library.UI.Native`, so all platform code stays in that package's providers.
Changing the Windows or Linux toolkit later changes those providers only,
not any prefab.

In BTRC (names agreed with the `ui-prefab-authoring` brief):

```btrc
interface IUIPrefab {
	PrefabSchema schema();                                                             // name, props, slots, tokens
	IView mount(PrefabProps props, PrefabBindings bindings, UIMountContext context);  // native
	IThemedPrefab? themed(PrefabProps props, PrefabBindings bindings);                // themed; null places the native views
	void audit(PrefabProps props, PrefabAudit audit);
}
interface IThemedPrefab {
	void measure(UILayoutArena layout, UIId id);         // constraints down, sizes up
	void emitCommands(UILayoutArena layout, UIRenderCommandBuffer commands, ThemeTokens tokens);
	void describe(AccessibilityTree tree, UILayoutArena layout);
	bool pointer(UIId target, AppPointerEvent event);
	bool key(AppKeyboardEvent event);
	IThemedTextInput? textInput();                       // the input method's client while focused
	bool perform(long long key, AccessibleAction action);
}
```

Every prop is a `StateCell` of its type: one the user bound
(`playing = "{playing}"`) or one holding a constant. Controls read those
cells, so a changed prop patches the one control it feeds in O(1) in both
modes, and there is no separate `patch` method. `PrefabProps.patch(next)`
sets the cells of a new set of props and reports when a prop now binds a
different cell, which needs a remount.

`UIPrefabRegistry.add(prefab)` makes a name available to `.ui.toml`,
`.prefab.toml` and BTRC. The standard library's prefabs register through the
same registry as client prefabs. Adding a prefab under a name already taken
replaces it, and every mounted `UIPrefabNode` of that name rebuilds in
place from the new prefab; if the new one fails to mount, the old views stay
and `lastError()` says why. That is the hot-reload path: reload the file
with `TOMLPrefab.load` and add it again.

## 2. Describing a UI once for both modes

`.ui.toml` and `*.prefab.toml` name prefabs and bind them to state and
commands. Nothing in them is mode-specific, except where an app chooses the
mode:

```toml
[app]
presentation = "native"        # default; "themed" draws everything with the engine

[window]
presentation = "themed"        # optional per-window override

[layout]
preset = "flow_bar"
items = [{ preset = "Toggle", title = "Loop", command = "transport.loop", presentation = "themed" }]
```

A use's `presentation` wins over its window's, and the window's over the
app's (`UIPresentations.resolve`); native is the default. BTRC code sets
the same with `UIWindowSpec.presentation(...)`,
`UIPrefabNode.presentation(...)` and `UIPresentations.setApp(...)`.

A prefab resolved to themed, and whose `themed` renderer is not null,
mounts as a `ThemedPrefabHost`: a GPU view drawn by a `UISurface` in a
container sized to the prefab, sitting among the window's native views. The
host lays the prefab out, records its commands with the window's theme
tokens, publishes its elements through `AccessibilityBridge`, routes the
input method to a prefab with `textInput()`, routes keys to the host last
pressed, and redraws when a command it can run changes state. A themed
prefab's slots go through `PrefabBindings.placeSlot`: a use of a prefab
with a themed renderer draws on the same surface, and anything else is a
native view placed over the element the slot reserves. A prefab without a
themed renderer mounts natively whatever the setting says. The fonts come
from `UIPresentations.useFonts`, or the system's on first use, which loads
on the UI thread; an app that mounts themed prefabs from a UI callback
calls `useFonts` at startup.

A `.prefab.toml` composes other prefabs, so a client prefab built from
stdlib prefabs works in both modes without extra code:

```toml
[prefab]
name = "TransportBar"

[props.playing]
type = "bool"
default = false

[props.position]
type = "string"
default = "1.1.1"

[props.play]
type = "command"
default = "transport.play"

[slots.trailing]
required = false

[theme.tokens]
"transport.record" = "accent.red"

[body]
preset = "Toolbar"
id = "transport"
items = [
	{ preset = "Button", symbol = "backward.end", command = "transport.locate-start", label = "Go to Start" },
	{ preset = "toggle", label = "Play", command = "play" },
	{ preset = "label", text = "{position}", mono_digits = true },
	{ preset = "slot", slot = "trailing" },
]
```

Prop types are `bool`, `int`, `number`, `string`, `choice` (with
`values`), `command`, `token`, `symbol` and `list` (strings, given as an
array or bound to a `bindStringList` cell). The body is one widget in the
`.ui.toml` widget language, which gains `row`, `column` and `slot` presets.
Inside it, `{name}` and `bind = "name"` read props, and `command = "name"`
runs the command a command prop names, or the command `name` itself. A
control with a command is enabled while the command can run, and a toggle
shows whether it is checked. A PascalCase preset names a registered
prefab; a use passes props as keys and fills slots with `items` that carry
`slot = "<name>"` (no `slot` means the slot `content`).

Errors (unknown key, prop or slot, wrong type, a binding to a missing prop
or cell, a missing required prop or slot, an unregistered prefab, a
recursive prefab) carry `file:line: path` from `TOMLDocument`'s positions;
a recursive prefab fails as it mounts with `recursive prefab: A > B > A`.
`TOMLPrefab.write()` gives a canonical file that parses back to the same
prefab and writes the same text again, which the tests check.

**The built-in prefabs.** `Library.UI.Prefabs` registers ten prefabs with
`PrefabLibrary.addAll()`: `Button`, `Toggle`, `Slider`, `TextField`,
`List`, `Toolbar`, `Split` (sidebar and content), `Inspector`, `Tabs` and
`Dialog`. Each takes a `command` prop and runs it through `Commands`, so a
native and a themed use of the same prefab run the same command, show the
same enabled and checked state, and record the same history; a slider's
drag previews and commits as one step in both modes. Shortcuts shown in
tooltips come from `PrefabShortcuts.use(keymap)`. The native renderers use
`Library.UI.Native` controls; `List` is a column of borderless buttons and
`Split`, `Toolbar` and `Inspector` are stacks until the views of 8.7 have
BTRC interfaces.

**Tokens in native mode.** Native controls take the system's colours. Only
the tokens a platform lets an app set reach a native control: an accent or
tint (`contentTintColor`/`bezelColor` on AppKit, `tintColor` on UIKit, CSS
`accent-color` on the web, the `android:colorAccent` theme attribute). All
other tokens apply to themed renderers and to GPU content.

**Custom GPU content** (timelines, canvases, image viewers, waveforms) is a
`Canvas` element whose `draw` names a registered drawn component. It is
drawn by the engine in both modes; in native mode it is one native GPU view
among native controls (section 4).

## 3. Native mode mapping

"Exists" means a `Library.UI.Native` interface already covers it. Rows marked
"new" add an interface to `Library.UI.Native`, implemented first on macOS and
the web.

| Prefab | `Library.UI.Native` | macOS (AppKit) | Web (DOM) | iOS / iPadOS (UIKit) | Android (framework) |
| --- | --- | --- | --- | --- | --- |
| Button | `IButton` (exists) | `NSButton` | `<button>` | `UIButton` | `Button` |
| Toggle / Switch | new `ISwitch` (today `IButton.setSelected`) | `NSSwitch` | `<input type=checkbox switch>`, `role=switch` | `UISwitch` | `Switch` |
| Checkbox (tri-state) | new `ICheckbox` | `NSButton` checkbox, mixed state | `<input type=checkbox>` `.indeterminate` | `UIButton` checkbox config | `CheckBox` |
| SegmentedToggle, TriToggle | new `ISegmentedControl` (today composed buttons) | `NSSegmentedControl` | `role=radiogroup` of `<input type=radio>` | `UISegmentedControl` | `RadioGroup` |
| Slider, ScrubSlider | `ISlider` (exists, preview/commit/cancel) | `NSSlider` | `<input type=range>` | `UISlider` | `SeekBar` |
| RotaryKnob | `ISlider` with a circular style | `NSSlider` circular | GPU content (no DOM knob) | GPU content | GPU content |
| NumberStepper, BpmScrubber | new `IStepper` | `NSStepper` + `NSTextField` | `<input type=number>` | `UIStepper` | `NumberPicker` |
| TextField, TextArea | `ITextField` (exists) | `NSTextField`, `NSTextView` | `<input>`, `<textarea>` | `UITextField`, `UITextView` | `EditText` |
| SearchField | composite today; new native mapping | `NSSearchField`, `NSSearchToolbarItem` | `<input type=search>` | `UISearchBar` / `UISearchController` | `SearchView` |
| Select, ComboBox | `ISelect` (exists) | `NSPopUpButton`, `NSComboBox` | `<select>`, `<input list>` | `UIButton` with `UIMenu` | `Spinner` |
| ProgressBar / Ring | `IProgressIndicator` (needs a determinate value) | `NSProgressIndicator` | `<progress>` | `UIProgressView`, `UIActivityIndicatorView` | `ProgressBar` |
| LevelMeter | `ILevelIndicator` (exists) for slow meters; GPU content at audio rate | `NSLevelIndicator` | `<meter>` | GPU content | GPU content |
| DataTable, VirtualList | new `ITableView` with a data source (row count, cell for row, keyed reload) | view-based `NSTableView` | `role=grid` with windowed rows | `UICollectionView` list layout | `ListView` with an adapter |
| TreeTable, source list | new `IOutlineView` | `NSOutlineView` | `role=treegrid` | `UICollectionView` outline | `ExpandableListView` |
| VirtualGallery, filmstrip | new `ICollectionView` | `NSCollectionView` | CSS grid with windowed `<img>` | `UICollectionView` | `GridView` |
| Toolbar, transport bar | new `IToolbar` | `NSToolbar` (system glass on macOS 26) | `<header role=toolbar>` | `UINavigationBar`, `UIToolbar` | `android.widget.Toolbar` |
| Sidebar, Inspector, SplitWorkspace | `SplitView` is composed today; new `ISplitLayout` | `NSSplitViewController` sidebar, content and inspector items | CSS grid with `<nav>`, `<main>`, `<aside>` and a `role=separator` handle | `UISplitViewController` columns | side panels with a draggable divider |
| TabBar / TabView | new `ITabView` | `NSTabView`, or segmented control in the toolbar | `role=tablist` buttons | `UITabBarController` | `TabHost` |
| ModalSheet | `IWindow.presentSheet` (exists, macOS) | `beginSheet:` | `<dialog>` `showModal()` | `UISheetPresentationController` with detents | `Dialog` |
| Popover | `Popover` is composed today; new native mapping | `NSPopover` | `popover` attribute with anchor positioning | `UIPopoverPresentationController` | `PopupWindow` |
| Menu, ContextMenu | `Menu`, `GUI.showContextMenu` (exist) | `NSMenu` | `role=menu` element (browsers have no menu API) | `UIMenu`, `UIContextMenuInteraction` | `PopupMenu` |
| AlertDialog | `IWindow.confirm` (exists) | `NSAlert` | `<dialog>` | `UIAlertController` | `AlertDialog` |
| Tooltip | `IView.setToolTip` (exists) | `toolTip` | `title` | `UIToolTipInteraction` (iPadOS) | `View.setTooltipText` |
| DatePicker, ColorPicker | new | `NSDatePicker`, `NSColorWell` | `<input type=date>`, `<input type=color>` | `UIDatePicker`, `UIColorWell` | `DatePicker` |
| CommandPalette, ToastStack, Badge, EmptyState | composed from the rows above | | | | |
| Timeline, WaveformStrip, CurveEditor, HistogramView | GPU content (section 4) | | | | |

Missing today, in the order the apps need them: `IToolbar`, `ISplitLayout`,
`ITableView` and `IOutlineView`, native `Popover`, `ISegmentedControl`,
`ISwitch`, `IStepper`, native `SearchField`, `ICollectionView`, `ITabView`,
a determinate `IProgressIndicator`, `ICheckbox`, then the pickers.

**Backend seam.** Each new interface is declared once in `Library.UI.Native`.
macOS and the web implement it in their BTRC providers (AppKit through the
Objective-C bindings, the DOM through `WebDom.c`). Every other platform
reaches its toolkit through the shim's C provider table (section 8), where
each new interface is an optional family. A provider that has not
implemented a family leaves it null, and the factory reports the control as
unavailable (`GUI.createToolbar()` returns null). The prefab then mounts its
themed renderer inside a native GPU view in that window, so apps keep
running on every platform and nothing is a stub. Windows and Linux keep the
`Unavailable` provider modules only where the shim does not apply.

## 4. GPU content inside native chrome

Native chrome and engine content are sibling layers. The bars sit above the
content in the window's view hierarchy; the content extends under them. The
system's glass samples whatever is beneath it, so we never draw glass over
native content.

- **macOS.** The window uses `NSWindowStyleMaskFullSizeContentView`, an
  `NSToolbar` with the unified style, and an `NSSplitViewController` whose
  sidebar and inspector items float over the content on macOS 26. The
  content view (an `NSScrollView` or the engine's GPU view) fills the window.
  The engine reads the view's `safeAreaInsets` and lays out within them
  while drawing under the bars. `NSBackgroundExtensionView` extends content
  under the floating sidebar.
- **Native scrolling for GPU content.** A long engine view (timeline,
  gallery) sits inside a real `NSScrollView`: the document view is an empty
  view of the content's size, and the GPU view stays fixed in the clip view
  and draws the visible rectangle at the clip view's offset. The user gets
  the platform's elastic scrolling, scroll bars and the system's scroll edge
  effect under the toolbar, and the engine still builds only what is
  visible. iOS does the same with `UIScrollView`; the web uses a scroll
  container with a sized spacer and a `position: sticky` canvas.
- **iOS and iPadOS.** `UINavigationBar`, `UIToolbar` and
  `UISplitViewController` columns draw their own glass;
  `contentInsetAdjustmentBehavior` and the view's safe area place content.
- **Web.** Bars are `position: sticky` elements with `backdrop-filter` over a
  scrolling body; `env(safe-area-inset-*)` and `scroll-padding-top` keep the
  first row visible.
- **Themed mode.** One `UISurface` draws the whole window, and
  `MaterialSurface` samples the engine's own content beneath a bar.

## 5. Accessibility and keyboard

**Native mode.** Accessibility, focus rings, Full Keyboard Access, tab order
and text input come from the controls. A prefab adds what only it knows:

- the label, help text and identifier (`setAccessibilityLabel`,
  `accessibilityIdentifier` / `id`) from its props, so VoiceOver and
  `btrc-drive` find the same element;
- relations such as a form label for its field (`<label for>`,
  `accessibilityTitleUIElement`);
- key equivalents on menu items, so the menu bar shows the shortcut.

A GPU content region exposes its drawn elements through the foundation
track's `AccessibilityBridge`, which attaches them as children of the GPU
view's own accessibility node, so a timeline's clips sit inside the native
window's tree. The GPU view takes part in the window's key view loop: Tab
enters it, `FocusScope` and `KeyboardGroup` move focus inside, and Tab past
the last stop hands focus to the next native key view.

**Themed mode.** `FocusScope`, `KeyboardGroup`, `FocusTrap` and the
accessibility tree cover everything, on one GPU view per window.

## 6. Commands

A prefab action names a command, never a callback:
`command = "clip.split"` with optional `args`. Prefabs take the
application's `Library.Core.Commands` dispatcher directly
(`UITOMLDocument.useCommands(commands)`, or `PrefabBindings(commands)` in
code); there is no separate interface, because Core cannot implement one
defined in a UI package. A mounted prefab hears command events through
`Commands.observe` and stops with `Commands.forget` when it unmounts.
Shortcut text comes from `CommandKeymap.shortcut(name)` in
`Library.UI.Interaction`.

- `registry.state(name)`: enabled, checked and title. Native mode applies
  it to the control and to `NSToolbarItem`/`NSMenuItem` validation; themed
  mode reads it when recording.
- `invoke(name, args, source)` for presses, menu choices and shortcuts.
- `begin`, `update`, `commit`, `cancel` for continuous input. Native sliders
  already report preview, commit and cancel (`ISlider.onPreview`,
  `onCommit`, `onCancel`), which map one to one; themed sliders call the same
  session from pointer and key input. A drag is one history step in both
  modes.

`CommandBindingSource` in `Library.UI.Interaction` resolves `action` names
in `.ui.toml` the same way, and buttons and toggles there now follow its
`enabled:<command>` and `checked:<command>` cells. `PrefabAudit` reports an
action that names no registered command.

## 7. Order of work

1. The toolkit seam from section 8: `ShimToolkit.h`, the dispatcher, the
   selection rule, module loading, the existing Wayland and Win32 backends
   moved behind the table, and the conformance suite passing on both. The
   four toolkit agents start from this commit.
2. `Library.UI.Declarative`: `IUIPrefab`, `UIPrefabRegistry`,
   `.prefab.toml` loading, validation, round trip and hot reload, the
   `presentation` setting, command binding through `Library.Core.Commands`.
3. `Library.UI.Native` on macOS and the web: `IToolbar`, `ISplitLayout`,
   `ITableView`/`IOutlineView`, native `Popover`, `ISegmentedControl`,
   `ISwitch`, `IStepper`, native `SearchField`, GPU views that report safe
   area and scroll under bars.
4. Native renderers for the prefabs the apps need first: toolbar and
   transport bar, sidebar and inspector, tables, sliders and knobs, menus,
   sheets and popovers.
5. Themed renderers for the same prefabs, then the remaining prefabs.
6. iOS and Android families in `UIKitShim.m` and `AndroidShim.c`.
7. A seven-screen gallery checked with `btrc-ui-preview --audit` in both
   modes.

## 8. Toolkit providers on Windows and Linux

### 8.1 Where the seam is

macOS and the web have one toolkit each and keep their BTRC providers.
Linux, Windows, iOS and Android already share one C contract, the shim
(`Shim/Shim.h`, `Shim/ShimControls.h`, `Shim/ShimSurface.h`): BTRC holds
opaque handles, places controls, and polls events; no toolkit callback
enters BTRC. Today each OS links exactly one implementation of those
functions.

The seam turns that contract into a table. `Shim/ShimToolkit.h` declares
`BtrcShimToolkit`: one function pointer per shim function, grouped into
families, each family generated from an X-macro list of its functions. The
dispatcher, `Shim/ShimDispatch.c`, defines every `btrcShim*` symbol BTRC
binds by forwarding to the chosen table, so the BTRC code that calls the
shim did not change. The linked-in toolkit's sources include
`Shim/ShimBuiltinNames.h` first, which renames their definitions to
`btrcShimBuiltin*`; its table (`Linux/Wayland/Toolkit.c`,
`Windows/Win32Toolkit.c`) points at them. `tests/unit/python/test_shim_toolkit.py`
holds the lists, the headers and the rename header together.

| OS | Toolkits | Linked how |
| --- | --- | --- |
| Linux | `qt` (Qt 6 Widgets), `gtk` (GTK 4 with libadwaita), `wayland` (today's first-party drawn controls) | `qt` and `gtk` are toolkit modules loaded at run time; `wayland` is linked in |
| Windows | `winui` (WinUI 3, Windows App SDK), `win32` (common controls, today's backend) | `winui` is a toolkit module; `win32` is linked in |
| iOS, Android | `uikit`, `android` | linked in, no dispatcher (`Shim/ShimSingleToolkit.c` answers the selection calls) |

A toolkit module is a shared library (`libbtrc-toolkit-qt.so`,
`libbtrc-toolkit-gtk.so`, `btrc-toolkit-winui.dll`). Loading it at run time
keeps a GNOME machine without Qt, or a Windows machine without the App SDK
runtime, able to start the program. Each module exports one C symbol:

```c
const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);
```

It returns null when it cannot serve that ABI version. The loader searches
`$BTRC_UI_TOOLKIT_PATH` (separated by `:`, or `;` on Windows), then the
executable's directory, then `<executable>/../lib/btrc`, and stops at the
first file it finds: a file that fails to load or to pass the table checks
is reported, not skipped. The package manifest declares a module with a
`[[native.toolkits]]` entry (name, OS, sources, `pkg-config` packages or
libraries, language `c` or `c++`), and the link plan builds it next to the
executable. Modules that use C++ (Qt, WinUI) keep C++ inside the module and
export only the C entry.

Linux's own BTRC services that speak to Wayland directly (AT-SPI for drawn
content, the Unicode text input, the alert and `LinuxSharedFrameView`) run
only when the chosen toolkit is the linked-in one; under `qt` or `gtk` the
toolkit provides them: its own AT-SPI bridge, its input method support, and
alerts through `btrcShimWindowShowMessage`. Two services reach every
toolkit through optional families (8.3): the portal's parent window
(`Linux/PortalParent.c` asks the `portal` family) and the web view
(`WebView/Linux/GtkWeb.c` is an `external` control, which GTK adopts as a
widget and the other toolkits have WebKitGTK paint). A shared frame view
under `qt` or `gtk` is that toolkit's `sharedFrame` family.

### 8.2 Selection rule

`GUI.initialize` chooses the toolkit before it starts the shim. The rule is
`ToolkitChoice.order`, a pure BTRC function the corpus test
`tests/corpus/stdlib/ToolkitChoice.btrc` covers; the shim provider tries
its candidates in order with `btrcShimToolkitUse(name)`
(`Shim/ShimSelection.h`), which loads the module, checks its table and runs
its `probe`. The order:

1. `BTRC_UI_TOOLKIT` in the environment (`qt`, `gtk`, `wayland`, `winui`,
   `win32`), alone. If that toolkit fails to load or probe, initialization
   fails with its reason. Tests rely on this being strict.
2. The user's choice, `toolkit = "..."` in `$XDG_CONFIG_HOME/btrc/ui.toml`
   on Linux or `%APPDATA%\btrc\ui.toml` on Windows. Falls through on
   failure.
3. The app's preference, `GUI.preferToolkit(name)` before
   `GUI.initialize`, or `toolkit = "..."` under `[app]` in `.ui.toml`.
   Falls through on failure.
4. Automatic:
   - Linux: `qt` when any entry of `XDG_CURRENT_DESKTOP` (split at `:`,
     case ignored) is `KDE`, `LXQt`, `Deepin`, `DDE` or `UKUI`, or
     `KDE_FULL_SESSION` is `true`; otherwise `gtk`. If the first fails, try
     the other, then `wayland`.
   - Windows: `winui`, then `win32`. The `winui` module's `probe` succeeds
     only when the Windows App SDK runtime it was built for is installed
     (its bootstrapper's `MddBootstrapInitialize2` succeeds) on Windows 10
     1809 or later.

Each toolkit is tried once. `GUI.toolkit()` returns the chosen name and
`GUI.toolkitReason()` says why, followed by the toolkits that could not
start (for example `automatic: fallback (gtk: no gtk toolkit is linked in
and no module for it was found; qt: ...)`). A choice is made once per
process; a shim call before it reaches the linked-in toolkit without
choosing it, and `btrcShimInit` with no choice takes the linked-in one.
macOS reports `appkit`, the web `dom`, iOS `uikit` and Android `android`.

### 8.3 The provider interface

`ShimToolkit.h` (ABI version 1) has this shape. The table and every
family begin with their own `size`, as the provider was built. Later
versions append families at the end of the table, never members to a
family, so a provider built against an older version keeps working: the
dispatcher takes any table at least as long as the first ABI 1 table
(`BTRC_SHIM_TOOLKIT_FIRST_SIZE`) and reads the families past its end as
absent.

```c
typedef struct BtrcShimToolkit {
	unsigned int size;
	unsigned int abiVersion;            /* BTRC_SHIM_TOOLKIT_ABI (1) */
	const char* name;                   /* "qt", "gtk", "winui", ... */
	bool (*probe)(char* reason, unsigned int reasonSize); /* display reachable, libraries usable */
	/* Required, every member set. */
	const BtrcShimCoreFamily* core;         /* Shim.h and Menu.h: init, events, wake, windows, clipboard, dialogs, menus, automation */
	const BtrcShimControlsFamily* controls; /* ShimControls.h: buttons, labels, text, sliders, selects, ... */
	const BtrcShimSurfaceFamily* surface;   /* ShimSurface.h: btrcShimWindowSurfaceSource */
	/* Optional: null makes the interface unavailable on this toolkit. */
	const BtrcShimCanvasFamily* canvas;           /* Canvas2D.h */
	const BtrcShimMaterialFamily* material;       /* Material.h */
	const BtrcShimSharedFrameFamily* sharedFrame; /* SharedFrame.h */
	/* Appended to ABI 1: a table that ends before one of them lacks it. */
	const BtrcShimAccessibilityFamily* accessibility; /* ShimAccessibility.h */
	const BtrcShimExternalFamily* external;           /* ShimExternal.h */
	const BtrcShimPortalFamily* portal;               /* ShimPortal.h */
	const BtrcShimHostFamily* host;                   /* ShimViews.h */
	const BtrcShimToolbarFamily* toolbar;
	const BtrcShimSplitFamily* split;
	const BtrcShimTableFamily* table;
	const BtrcShimPopoverFamily* popover;
	const BtrcShimDialogFamily* dialog;
	const BtrcShimTabsFamily* tabs;
	const BtrcShimBackdropFamily* backdrop;
	const BtrcShimAccessibilityHooksFamily* accessibilityHooks; /* the element store's hooks */
	void (*connect)(const BtrcShimHostServices* services);   /* the program's services, for modules */
} BtrcShimToolkit;
```

`accessibility`, `external` and `portal` were appended after the first
modules were written. The table's `size` says whether a provider has them:
the dispatcher accepts any table at least `BTRC_SHIM_TOOLKIT_FIRST_SIZE`
long (the table up to `sharedFrame`), copies it into a zeroed table of its
own size, and so reads the members a shorter table lacks as absent. A
module built before the append still loads and the ABI version stays 1.

The family members are the existing functions; their contracts stay the
comments on their declarations. The dispatcher rejects a table whose
version, name or required members do not check out, and answers for an
absent optional family: creators return null, queries false, zero or an
empty string, and `btrcShimMaterialLimitation` says which toolkit lacks
material views. `btrcShimToolkitHas(family)` tells BTRC which optional
families the chosen toolkit has. `wayland` fills `canvas`, `material`,
`accessibility`, `external` and `portal` (its shared frame view is
`LinuxSharedFrameView`, which needs no family); `win32` fills `canvas`,
`sharedFrame` and `accessibility`; `gtk` and `qt` fill every optional
family but `material` and `accessibility` (8.5).

The `accessibility` family carries the public functions of
`ShimAccessibility.h`: a drawn view's elements handed over per view,
announcements, the exposed-element readers, hit testing, and the
input-method test drivers. `ShimAccessibility.c` is the element store
behind the linked-in tables; a module may build it in and implement its
publishing hooks (`btrcShimAccessibilityPublished`, `...PlatformRead` and
the rest), or implement the family itself. Without the family,
`AccessibilityBridge.attach` returns null and `platformApi()` answers
"none"; drawn text input still works, since it runs on core events, and
only the drivers refuse.

Hosts, toolbars, split views, tables, popovers, content dialogs, tab views
and backdrops are now families of their own (8.7). The families below
come later, each optional, as the toolkits and the prefab components need
them; the first five items record the mappings 8.7 started from.

- **Hosts.** A host is a native area in which BTRC places controls
  absolutely, with the placement calls that today take a window
  (`beginPlacement`, `place`, `placeHole`, `endPlacement`). A window's
  content is a host; so are each split pane and each popover. A host
  reports its size with `BTRC_SHIM_EVENT_HOST_RESIZED`.
- **Toolbar.** `create(window, id)`, `addButton(item, label, symbol,
  toolTip)`, `addToggle(item, label, symbol, checked)`, `addSearch(item,
  placeholder)`, `addControl(item, control)`, `addSpace(flexible)`,
  `addSeparator`, `setItemEnabled`, `setItemChecked`, `setItemLabel`,
  `contentInset` (the height the bar takes from the content's safe area).
  Events `TOOLBAR_ITEM`, `TOOLBAR_TOGGLE`, `TOOLBAR_SEARCH`. Mapping:
  `AdwHeaderBar` in an `AdwToolbarView`, `QToolBar` in a `QMainWindow`,
  WinUI `CommandBar` in the title bar area, Win32 `TOOLBARCLASSNAME`.
- **Split.** Sidebar, content and inspector panes, each a host; minimum,
  maximum and preferred widths; `setCollapsed(pane, bool)`. Events
  `SPLIT_COLLAPSED`, `SPLIT_RESIZED`. Mapping: `AdwOverlaySplitView` (and a
  second one for the inspector), `QSplitter`, WinUI `NavigationView` pane
  plus `SplitView`, Win32 child windows with a divider.
- **Table.** Columns (title, width, resizable, sortable); `setRowCount`;
  `setCell(row, column, text, symbol, checked)`; `reloadRows(first,
  count)`; `setOutline(row, depth, expandable, expanded)` for trees;
  `scrollToRow`; `setSelection`. The provider realizes only visible rows
  and reports `TABLE_VISIBLE(first, count)`; BTRC answers with `setCell`
  for those rows plus a small overscan, which keeps the no-callback rule.
  Events also cover selection, activation, sort, expand and inline edit.
  Mapping: `GtkColumnView` over a `GListModel`, `QTableView` and
  `QTreeView` over a model, WinUI `ListView` (`TreeView` for outlines), Win32
  `WC_LISTVIEW` in virtual mode (`LVS_OWNERDATA`) and `WC_TREEVIEW`.
- **Popover.** `create(anchorControl or anchor rectangle, preferredEdge)`,
  returning a host; `show`, `close`. Events `POPOVER_CLOSED`. Mapping:
  `GtkPopover`, a `QWidget` with `Qt::Popup`, WinUI `Flyout`, a Win32
  `WS_POPUP` window.
- **Choice, stepper, search.** `AdwToggleGroup` or linked `GtkToggleButton`s,
  `GtkSwitch`, `GtkCheckButton` (inconsistent), `GtkSpinButton`,
  `GtkSearchEntry`; `QButtonGroup`, `QCheckBox` (tristate), `QSpinBox`,
  `QLineEdit` with a clear button; WinUI `SelectorBar` or `RadioButtons`,
  `ToggleSwitch`, `CheckBox` (three-state), `NumberBox`, `AutoSuggestBox`;
  Win32 grouped `BS_AUTORADIOBUTTON`, `BS_AUTO3STATE`, `UPDOWN_CLASS`,
  `WC_EDIT` with `EM_SETCUEBANNER`.
- **Surface** (required since version 1; listed for its mapping). A GPU
  view is a control whose `surfaceSource` fills a
  `BtrcGpuSurfaceSource`: `BTRC_GPU_SURFACE_WAYLAND` from a subsurface of the
  toplevel for `gtk`, `qt` and `wayland`; `BTRC_GPU_SURFACE_WIN32` from a
  child `HWND` for `win32`. WinUI content cannot sit above a child `HWND`,
  so `winui` hosts a `SwapChainPanel` and needs a new driver surface kind
  (`src/runtime/gpu/btrc_gpu_driver.h`) for a composition swap chain,
  created with `CreateSwapChainForComposition` and given to the panel
  through `ISwapChainPanelNative`. The WinUI toolkit agent owns that driver
  change; it blocks only the `winui` GPU view. Bars drawn by the toolkit sit
  above the GPU view, so content scrolls under them (section 4).
- **Accessibility** (appended to version 1; listed for its mapping). A GPU
  view's drawn elements are published with `GtkAccessible`,
  `QAccessibleInterface`, a WinUI `AutomationPeer`, or UI Automation
  providers (Win32, as `Win32Accessibility.c` does). Toolkit controls are
  accessible by themselves.
- **Automation.** `perform(control, action, value)` drives a control
  through the toolkit's own accessibility action (activate, set value,
  focus, expand) from inside the process, and `accessibleName(control)` and
  `accessibleRole(control)` read back what assistive technology sees.
  Tests use this instead of injecting OS input.

Every function runs on the thread that called `init`, except `pushWake`.
Strings in are UTF-8 and borrowed for the call; strings out stay valid
until the next call on the same object. A control's programmatic setter
never produces an event; only a person, or `automation.perform`, does.

### 8.4 Conformance suite

A toolkit is held to the same suite as every other GUI provider: the GUI
conformance suite, `tests/native/gui/conformance` (its README says how it
runs), run once per toolkit with `BTRC_UI_TOOLKIT` set. Its Linux driver,
`tests/unit/python/test_native_ui_conformance.py`, runs every case of
`cases.toml` through both compilers, plain and sanitized, inside
`.github/ci/headless-session.sh`; `BTRC_UI_TOOLKIT=qt` (or `gtk`) in that
session holds that toolkit to it, and its strictness means a toolkit that
cannot start fails the run rather than quietly testing another. The
Windows driver, `test_native_ui_conformance_windows.py`, does the same for
`winui` and `win32`. A provider is conformant when every case passes or
appears in `.github/ci/expected-skips/<platform>.json` with the reason
"family not yet implemented by <toolkit>". Finishing a family means
removing its ledger lines.

The seam adds what the suite cannot see from the facade:

| Test | Checks |
| --- | --- |
| `tests/unit/python/test_shim_toolkit.py` | the lists name every toolkit function of the shim headers in order, member names follow function names, the rename header renames exactly the listed functions, every linked-in toolkit source includes it first, the dispatcher answers for every optional function, and the manifest builds the dispatcher only on Linux and Windows |
| `tests/native/gui/toolkit/ToolkitDispatch.c` (run by the same test) | against a fake linked-in toolkit and modules built from `ToolkitModule.c`: calls before a choice reach the linked-in toolkit, bad names and bad modules (missing, unset member, other ABI, refusing probe, no table, short family, wrong name) are refused with their reason, a module is loaded, chosen once and serves every call, `btrcShimInit` keeps a choice or takes the linked-in toolkit, and absent optional families answer null, false or empty |
| `tests/corpus/stdlib/ToolkitChoice.btrc` | the selection rule of 8.2 for every platform |
| conformance case `toolkit.report` | the running toolkit is one of the platform's, honours `BTRC_UI_TOOLKIT`, has a reason, and refuses a preference once the application exists |

Each toolkit agent adds its module's own probe and the cases its new
families need (toolbar, split, table, popover and the rest of 8.3), owns
one module directory, `src/stdlib/UI/Native/Toolkits/{Qt,GTK,WinUI}/`, or
the existing `Windows/` sources for Win32's new families, and needs nothing
else from the others.

### 8.5 The Linux toolkit modules

Both modules live in `src/stdlib/UI/Native/Toolkits/` and are declared
by `[[native.toolkits]]` entries in `src/stdlib/UI/Native/btrc.toml`, so
the link plan builds `libbtrc-toolkit-gtk.so` and `libbtrc-toolkit-qt.so`
beside every Linux program whose host has the packages (`gtk4`,
`libadwaita-1` and `wayland-client` for GTK; `Qt6Widgets` and
`wayland-client` for Qt, plus `qtwayland` at run time). The development
shell `nix develop .#embedded-web` has all of them. Each module exports
only `btrcShimToolkitEntry`; the shared drawing list (`Canvas2DList.c`)
and the dma-buf receiver (`Linux/DmaBufReceiver.c`) are compiled into each
module with hidden visibility, and both files build as C11 and as C++20
for that reason.

`gtk` is C11 against GTK 4 and libadwaita. A window is an `AdwWindow`
with an `AdwHeaderBar` over an `AdwToastOverlay` holding the content, a
fixed-position canvas in which BTRC places controls. ABI 1 has no toast
calls, so the overlay waits for a toast family, and `AdwNavigationSplitView`
waits for the module to fill the `split` family of 8.7. `qt` is C++20 against
Qt 6 Widgets with no moc: a window is a `QMainWindow` whose central widget
is the content. Neither restyles a control: GTK's controls take
libadwaita's stylesheet and Qt's take the desktop's style (Breeze under
Plasma), and both follow the desktop's dark preference unless BTRC asks
for one.

| Shim area | `gtk` | `qt` |
| --- | --- | --- |
| Windows | `AdwWindow`, header bar, sheets as modal transient windows, full screen | `QMainWindow`, sheets as window-modal dialogs, full screen (other modes refused) |
| Buttons, labels, fields | `GtkButton`, `GtkLabel`, `GtkEntry` with its input method context | `QPushButton`, `QLabel`, `QLineEdit` with its input method support |
| Slider, select, levels | `GtkScale`, a `GtkMenuButton` with a list popover (BTRC chooses what it shows), `GtkLevelBar`, `AdwSpinner` | `QSlider`, `QComboBox`, `QProgressBar` (a busy bar is the spinner) |
| Scroll bars | `GtkScrollbar`; drawn views get the toolkit's kinetic scroll deltas | `QScrollBar`; drawn views get Qt's pixel deltas |
| Menus | `GMenu` models in a primary `GtkMenuButton` and `GtkPopoverMenu`, shortcuts through a `GtkShortcutController` | `QMenuBar` and `QMenu`, shortcuts as `QKeySequence` |
| Alerts, prompts | `AdwAlertDialog` | `QMessageBox`, `QInputDialog` |
| File and folder choosers | BTRC's portal pickers, parented through the `portal` family; `GtkFileDialog` for the shim's own dialog calls | BTRC's portal pickers, parented through the `portal` family; `QFileDialog` for the shim's own dialog calls |
| GPU views | a Wayland subsurface below the toplevel (`Surface.c`) | a Wayland subsurface below the toplevel (`Wayland.cpp`), Qt on its Wayland platform only |
| `canvas` | cairo | `QPainter` |
| `sharedFrame` | dma-bufs shown as `GdkDmabufTexture`s in a `GtkGraphicsOffload`, zero copy | linear 32-bit dma-bufs mapped and copied into a `QImage` |
| `external` (web view) | adopts WebKitGTK's own `WebKitWebView` | WebKitGTK renders offscreen and paints; Qt forwards input |
| `portal` | `gdk_wayland_toplevel_export_handle`, or the X11 window id | `zxdg_exporter_v2` on Qt's connection, or the X11 window id |
| Accessibility | GTK's AT-SPI bridge | Qt's AT-SPI bridge |
| Tray | the toolkit-independent StatusNotifierItem (`Tray/Linux`) | the same |

Neither module has `material`: GTK and Qt Widgets cannot blur what lies
behind a widget. Toolbars, split views, tables and tabs are the families
of 8.7, which neither module fills yet; the mappings in 8.3 name the
widgets they will use. Neither sets `accessibility` either: GTK and Qt
publish their own widgets through their AT-SPI bridges, and drawn views
wait for the module to answer through the program's element store (8.7). Qt has no
web engine of its own that is not a large new dependency (QtWebEngine
brings Chromium), so the Qt module shows WebKitGTK through `external`.

Under `BTRC_UI_TOOLKIT=gtk` and `BTRC_UI_TOOLKIT=qt` in the headless Wayland
session, each module passes 181 of the driver's 185 tests (every case through
both compilers, plain and sanitized). The four left are `picker.directory`, which times out waiting for the
portal's chooser in that session under every toolkit, the linked-in
`wayland` one included.

Three behaviours of the modules come from the suite. GTK reports pointer
positions rounded to Wayland's 1/256 of a point, because its float
transform otherwise turns a whole position into one a hair below it. Qt's
select opens its list on a click rather than on the press, as GTK's does,
since Qt closes a list opened by a press when a held button comes up
outside it. And a control keeps the keyboard, as far as BTRC hears, while
its own popup has it.

### 8.7 Composite view families

The proposal for version 2 families, written on the Windows toolkit track
(its section 8.6), is implemented as families appended to ABI 1 under the
rule of 8.3: `BTRC_SHIM_TOOLKIT_ABI` stays 1, a provider built before them
keeps loading, and the dispatcher reads the families past a table's end as
absent. `Shim/ShimViews.h` declares the functions and their contracts, and
`Shim.h` appends their events after `BTRC_SHIM_EVENT_TEXT_COMMAND`.

| Family | Functions | Events |
| --- | --- | --- |
| `host` | `hostBeginPlacement`, `hostPlace`, `hostPlaceHole`, `hostEndPlacement`, `hostWidth`, `hostHeight` | `HOST_RESIZED` |
| `toolbar` | `toolbarCreate(window, id)`, `toolbarAddButton`, `toolbarAddToggle`, `toolbarAddMenu`, `toolbarAddSearch`, `toolbarAddSpace`, `toolbarAddSeparator`, `toolbarSetItemEnabled`, `toolbarSetItemChecked`, `toolbarSetItemLabel`, `toolbarContentInset` | `TOOLBAR_ITEM`, `TOOLBAR_TOGGLE`, `TOOLBAR_SEARCH` |
| `split` | `splitCreate(window, id, panes)`, `splitPane`, `splitSetWidths`, `splitSetCollapsed`, `splitCollapsed`, `splitWidth`, `splitAddItem`, `splitSelectItem` | `SPLIT_RESIZED`, `SPLIT_COLLAPSED`, `SPLIT_ITEM` |
| `table` | `tableCreate(id, outline)`, `tableAddColumn`, `tableSetRowCount`, `tableSetCell`, `tableReloadRows`, `tableSetOutline`, `tableSetSelection`, `tableSelectedCount`, `tableSelected`, `tableScrollToRow`, `tableSetSort` | `TABLE_VISIBLE`, `TABLE_SELECTION`, `TABLE_ACTIVATED`, `TABLE_SORT`, `TABLE_EXPANDED`, `TABLE_EDITED`, `TABLE_TOGGLED` |
| `popover` | `popoverCreate(id)` (a host), `popoverSetSize`, `popoverShow`, `popoverClose` | `POPOVER_CLOSED` |
| `dialog` | `dialogCreate(window, id, title)`, `dialogSetButtons`, `dialogContent` (a host), `dialogShow`, `dialogClose` | `DIALOG_CLOSED` |
| `tabs` | `tabsCreate(id, style)`, `tabsInsert` (a host per tab), `tabsRemove`, `tabsSelect`, `tabsSetLabel`, `tabsSetAddButton` | `TAB_SELECTED`, `TAB_CLOSE_REQUESTED`, `TAB_MOVED`, `TAB_ADD_REQUESTED` |
| `backdrop` | `windowSetBackdrop(window, kind)`, `backdropLimitation` | none |
| `accessibilityHooks` | the element store's seven publishing hooks | none |

Three choices differ from the proposal. The backdrop is a family of its
own, not members appended to `material`, because families never gain
members. A table that sets `split`, `popover`, `dialog` or `tabs` must set
`host`, since each of them hands out hosts; the dispatcher refuses it
otherwise. And `HOST_RESIZED` names the view a host belongs to in
`control` and the pane or tab in `data1`, since a host has no id of its
own. Without a family, its creators answer null, its queries zero or
false, `btrcShimBackdropLimitation` names the toolkit that lacks it, and
`btrcShimToolkitHas` answers false for its name.

**Accessibility from a module.** The element store
(`ShimAccessibility.c`) is built into the program with the linked-in
toolkit. It now calls its publishing hooks (`btrcShimAccessibilityPublished`,
`...Speak`, `...PushAction`, `...PlatformCount`, `...PlatformRead`,
`...PlatformPerform`, `...PlatformKeyAt`) by their own names, which the
dispatcher forwards to the chosen toolkit's `accessibilityHooks`; the
linked-in toolkits set that family for their own hooks. Before it checks
a module's table, the dispatcher calls the module's `connect` with
`BtrcShimHostServices`: the store as an accessibility family, and its
helpers (`accessibleViewOf`, `accessibleNode`, `accessibleHit`,
`accessibleTakes` and the rest). A module whose window procedure answers
UI Automation or the input method then points its `accessibility`
family's store members at the services' store, keeps its own platform
name and text input members, and sets `accessibilityHooks`; it reads the
elements BTRC handed over through the helpers and keeps no store of its
own. A module may still build `ShimAccessibility.c` in instead. Linked-in
sources include `Shim/ShimBuiltinNames.h` first, as before, which now also
renames the hooks; `Win32Accessibility.c` does.

`win32` and `wayland` set `accessibilityHooks` and leave the composite
families null for now, which makes those views unavailable there; the
toolkit agents fill them in for `win32`, `winui`, `qt` and `gtk`. iOS and
Android link one toolkit without the dispatcher; they gain these functions
with the BTRC views that call them. `test_shim_toolkit.py` holds the lists
to `ShimViews.h` and the hooks, and `ToolkitDispatch.c` adds three runs: a
module's composite families serve calls, a table from before them lacks
only them, and a module publishes drawn content through the program's
store, which calls the module's hooks with the elements it kept.
