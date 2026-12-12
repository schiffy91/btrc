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
executable. A module that uses C++ (Qt) keeps C++ inside the module and
exports only the C entry; the WinUI module is C against the Windows Runtime
ABI (section 8.6).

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
     only on Windows 10 1809 or later with a Windows App Runtime from 1.4
     that the module can add to the process (section 8.6) and whose
     metadata has every interface the module calls.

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
`sharedFrame` and `accessibility`; `winui` fills `canvas` and `sharedFrame`;
`gtk` and `qt` fill every optional family but `material` and
`accessibility` (8.5).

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
  child `HWND` for `win32` and for `winui`, whose controls are islands in
  child windows of their own above it (section 8.6). A `SwapChainPanel`
  surface, a composition swap chain made with
  `CreateSwapChainForComposition` and given to the panel through
  `ISwapChainPanelNative`, needs a Direct3D backend: Vulkan, the only GPU
  backend on Windows, cannot present to one, so the driver has no surface
  kind for it yet. Bars drawn by the toolkit sit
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
| `test_shim_toolkit.py`, `test_windows_winui_starts_or_says_why` | the `winui` module compiles every Windows source of the linked-in toolkit but its table, plus its own; on Windows, `BTRC_UI_TOOLKIT=winui` starts WinUI or refuses with the probe's reason, and automatic selection starts either way |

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

### 8.6 The Windows toolkits

`win32` is the linked-in toolkit, `Windows/`. A program that links it
carries an application manifest, `Windows/Application.manifest`, embedded
from `Windows/Application.rc` by the builder's resource compiler
(`src/runtime/link_plan/windows_resources.py`): Common Controls 6,
per-monitor DPI awareness (version 2), long paths where the system enables
them, the UTF-8 code page and
Windows 10 and 11 as supported systems. Its look follows the
system's: per-monitor DPI with fonts and controls
remade on `WM_DPICHANGED`; common controls 6 from the manifest, and
otherwise through an activation context on Windows' own manifest (shell32
resource 124) for a program linked without it; the message font in Segoe UI
Variable's optical sizes where installed (`Win32Look.c`); dark title bars,
dark field and list colours and the `DarkMode_Explorer` and
`DarkMode_CFD` visual styles from build 17763; Mica behind the window
(`DWMWA_SYSTEMBACKDROP_TYPE`) from build 22621; wheel scrolling by the
system's lines and characters per notch; the common item dialogs for files
and folders; Direct2D for drawn controls, symbols and pictures
(`Win32Paint.c`) and for the canvas (`Win32Canvas2D.c`); and names and
roles for native controls through `IAccPropServices`. UI Automation
providers for drawn content and input methods through IMM are
`Win32Accessibility.c` on the ui-foundation track.

`winui` is a toolkit module, `Toolkits/WinUI/`, written in C against the
Windows Runtime ABI with no Windows App SDK headers, libraries or
packages. Its window system is Win32's, compiled into the module: windows,
events, menus, dialogs, the GPU surface, the canvas and the shared frame
are the same code. Each control is a WinUI 3 element (`Button`,
`TextBlock`, `TextBox`, `ComboBox`, `Slider`, `ProgressRing`,
`ProgressBar`, `Image`, `Border`, `ScrollBar`) in a XAML island of its own,
a `DesktopWindowXamlSource` filling the child window Win32 places, clips and
orders for it, so WinUI controls stack above GPU views as Win32's do.

The module imports only system libraries. Its probe

1. loads combase and the metadata reader (`RoGetMetaDataFile`) and makes
   the thread a single-threaded apartment;
2. checks the calling path on `Windows.Foundation`: it reads
   `IPropertyValueStatics` and `IPropertyValue` from the system's
   metadata, boxes a string through the slot it found and reads it back;
3. adds the newest runtime it can use to the process. With
   `Microsoft.WindowsAppRuntime.Bootstrap.dll` beside the module or the
   program, it calls that bootstrapper's `MddBootstrapInitialize2`.
   Otherwise, on Windows 11, it adds the newest installed
   `Microsoft.WindowsAppRuntime.1.N_8wekyb3d8bbwe` package for its
   architecture (N from 8 down to 4) through Windows' own dynamic
   dependencies (`TryCreatePackageDependency`, `AddPackageDependency`),
   since the runtime installer's packages do not carry the bootstrapper.
   Last, it looks for a bootstrapper inside those packages;
4. resolves every interface `XamlInterfaces.h` names: its identifier from
   the metadata's `GuidAttribute` and each method's vtable slot from the
   order of its methods (an `OverloadAttribute` gives an overload's ABI
   name), from `RoGetMetaDataFile` or the `.winmd` files beside
   `Microsoft.UI.Xaml.dll`.

A failed step is the reason `GUI.toolkitReason()` reports, and automatic
selection goes on to `win32`. Initialization then makes a dispatcher queue
on the thread, an `Application` composed with an outer object whose
`IXamlMetadataProvider` forwards to the WinUI controls' provider, the XAML
manager, and merges `XamlControlsResources` into the application's
resources. Islands take their parent's `WindowId` from
`Windowing_GetWindowIdFromWindow` in the runtime's
`Microsoft.Internal.FrameworkUdk.dll`, as the SDK's `Microsoft.UI.Interop.h`
does; the runtime has no Windows Runtime class for it.

XAML applies the WinUI styles by control type only once a control is in a
live tree, while a program measures a control as soon as it has made it.
So each control is given its named style (`DefaultButtonStyle` and the
like) from `XamlControlsResources` when it is made, a button's title is a
`TextBlock` rather than a string XAML would present in a later layout
pass, a progress ring, whose style has no name, gets a 32 point minimum,
and a level bar, whose sizes are theme resources that resolve only in a
live tree, gets win32's 100 by 16. Event handlers answer only their delegate type's identifier,
read from the metadata like an interface's or, for a parameterized type
such as `EventHandler<Object>`, derived from its signature. A slider's
press and release come from its pointer events, which its thumb handles:
the module adds its handlers with `AddHandler` and handled events included,
boxed as the `IReference<PointerEventHandler>` that method takes.

Reading identifiers and slots from the installed metadata, rather than
copying them from SDK headers, means a runtime that lacks a method the
module calls refuses at the probe instead of calling a wrong slot. The
module has no `material` family: a material sits beneath the drawn
content, which on Windows is a Vulkan swap chain in a child window that
cannot show what is behind it.

The GPU view's surface is the one place `winui` is meant to differ from
`win32` and does not yet. A WinUI GPU view belongs in a `SwapChainPanel`,
which composes with the XAML around it, but a panel takes only a swap
chain made for composition, and Vulkan cannot make one. The Direct3D 12
backend being built on m2/d3d12 can. Until it lands, `surfaceSource` in
`WinUIToolkit.c`, the module's only surface entry, returns Win32's
content window. When it lands, that function is the hook: it creates the
panel in a XAML island over the content window and returns a new surface
kind in `btrc_gpu_driver.h` carrying the panel's `ISwapChainPanelNative`,
for the backend to call `SetSwapChain`, resize the buffers on the panel's
size changes and follow its `CompositionScale`. A backend that cannot take
the panel keeps getting the window. The same change can give `winui` a
`material` family, since a panel whose swap chain has alpha shows what
lies beneath it.

### 8.7 Composite view families

The proposal for version 2 families, written on the Windows toolkit track
(8.8), is implemented as families appended to ABI 1 under the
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

### 8.8 Proposal: ABI version 2 families

This is a proposal for review; `ShimToolkit.h` stays at version 1 until
the owner of the seam implements it. It makes the later families of 8.3
concrete for the components the prefabs need: toolbars, split and
navigation views, tables, popovers, content dialogs, tab views and window
backdrops. Version 2 appends one optional family per item after
`sharedFrame`, appends members to `material`, and keeps every version 1
rule: no callbacks, since BTRC polls events; programmatic setters raise no
events; strings are UTF-8, borrowed for the call; everything runs on the
`init` thread. Each family's functions are `btrcShim<Family><Verb>` with
the member name in lower camel case, as today's X-macros spell them. Every
object a family makes is a `BtrcShimControl` with the caller's `id`,
destroyed by `btrcShimControlDestroy`, and its events carry that id in
`control`. New event types are appended to `BtrcShimEventType`.

A `symbol` argument is a name from BTRC's symbol set. Each toolkit maps it
to a glyph of Segoe Fluent Icons on Windows or a freedesktop icon name on
Linux, and shows the label alone where it has none.

**Hosts** come first, because split panes, popovers, dialogs and tabs each
return one. A host is a control in which BTRC places controls absolutely,
as it places them in a window today.

- `hostBeginPlacement(host)`, `hostPlace(host, control, x, y, width,
  height, clipX, clipY, clipWidth, clipHeight)`, `hostPlaceHole(...)` and
  `hostEndPlacement(host)` take the parameters of the window calls.
- `hostWidth(host)` and `hostHeight(host)` in points; event `HOST_RESIZED`.

Win32 makes a host a child window with `WS_CLIPCHILDREN` and reparents
controls into it. Qt uses a `QWidget` without a layout and GTK a
`GtkFixed`. WinUI differs: a host inside a XAML container (a pane, flyout,
dialog or tab) is a `Canvas`, and a control placed there is its XAML
element itself, positioned with `Canvas.SetLeft`/`SetTop`, not an island of
its own. The `winui` controls therefore need to move between their own
island and a host's `Canvas`. A GPU view can sit in a XAML host only once
the `SwapChainPanel` surface of 8.6 exists.

**Toolbar** (command bar), one per window:

- `toolbarCreate(window, id)`; `toolbarAddButton(toolbar, item, label,
  symbol, toolTip)`; `toolbarAddToggle(toolbar, item, label, symbol,
  checked)`; `toolbarAddMenu(toolbar, item, label, symbol, menu)` with a
  `Menu.h` menu; `toolbarAddSearch(toolbar, item, placeholder)`;
  `toolbarAddSpace(toolbar, flexible)`; `toolbarAddSeparator(toolbar)`.
- `toolbarSetItemEnabled`, `toolbarSetItemChecked`, `toolbarSetItemLabel`
  (each `toolbar, item, value`) and `toolbarContentInset(toolbar)`, the
  points the bar takes from the content's top.
- Events `TOOLBAR_ITEM` (`data1` item), `TOOLBAR_TOGGLE` (`data1` item,
  `data2` checked) and `TOOLBAR_SEARCH` (`data1` item, the text).

| Toolkit | Toolbar |
|---|---|
| Win32 | `TOOLBARCLASSNAME` with `TBSTYLE_FLAT` and `TBSTYLE_LIST`, glyphs drawn into its image list, a `WC_EDIT` with a cue banner for search, in a rebar band for the overflow chevron |
| WinUI | `CommandBar` of `AppBarButton`, `AppBarToggleButton` and `AppBarSeparator`, with an `AutoSuggestBox` as its content for search, in an island across the window's top |
| Qt | `QToolBar` in a `QMainWindow`: `QAction`s, checkable ones for toggles, a `QLineEdit` with a clear button |
| GTK | `AdwHeaderBar` in an `AdwToolbarView`: icon `GtkButton`s, `GtkToggleButton`s, `GtkMenuButton`, `GtkSearchEntry` |

**Split** (and navigation view):

- `splitCreate(window, id, panes)` with 2 panes (sidebar, content) or 3
  (sidebar, content, inspector); `splitPane(split, pane)` returns the
  pane's host.
- `splitSetWidths(split, pane, minimum, preferred, maximum)`,
  `splitSetCollapsed(split, pane, collapsed)`, `splitCollapsed(split,
  pane)`, `splitWidth(split, pane)`.
- A sidebar can be a navigation list instead of a host:
  `splitAddItem(split, item, parent, label, symbol)` (parent -1 for the
  top level) and `splitSelectItem(split, item)`.
- Events `SPLIT_RESIZED` (`data1` pane, `x` width), `SPLIT_COLLAPSED`
  (`data1` pane, `data2` collapsed) and `SPLIT_ITEM` (`data1` item).

| Toolkit | Split |
|---|---|
| Win32 | Host windows with a divider the toolkit drags (`IDC_SIZEWE`); the list is a `WC_TREEVIEW` with `TVS_FULLROWSELECT` |
| WinUI | `NavigationView` (left pane, `NavigationViewItem`s) whose content is the content host; the inspector a `SplitView` with its pane on the right |
| Qt | `QSplitter` of hosts; the list a `QTreeView` |
| GTK | `AdwOverlaySplitView`, a second one for the inspector; the list a `GtkListBox` with the `navigation-sidebar` style |

**Table** (and list and outline), realized a page at a time so BTRC keeps
the rows:

- `tableCreate(id, outline)`; `tableAddColumn(table, column, title, width,
  flags)` with flags for resizable, sortable, editable and check box.
- `tableSetRowCount(table, rows)`; `tableSetCell(table, row, column, text,
  symbol, checked)`; `tableReloadRows(table, first, count)`;
  `tableSetOutline(table, row, depth, expandable, expanded)`.
- `tableSetSelection(table, first, count, extend)`,
  `tableSelectedCount(table)`, `tableSelected(table, index)`,
  `tableScrollToRow(table, row)`, `tableSetSort(table, column, ascending)`.
- Events `TABLE_VISIBLE` (`data1` first row, `data2` count): BTRC answers
  with `tableSetCell` for those rows and a small overscan. Then
  `TABLE_SELECTION`, `TABLE_ACTIVATED` (`data1` row), `TABLE_SORT`
  (`data1` column, `data2` ascending), `TABLE_EXPANDED` (`data1` row,
  `data2` expanded), `TABLE_EDITED` (row, column and the text) and
  `TABLE_TOGGLED` (row, column, `down` checked).

| Toolkit | Table |
|---|---|
| Win32 | `WC_LISTVIEW`, `LVS_REPORT` with `LVS_OWNERDATA`: `LVN_ODCACHEHINT` gives `TABLE_VISIBLE` and `LVN_GETDISPINFO` reads the cells set. An outline is the same list with `LVIF_INDENT` and a drawn expander, since a tree view has neither columns nor a virtual mode |
| WinUI | WinUI has no data grid: a header `Grid` over an `ItemsRepeater` in a `ScrollViewer`, whose element factory, written in C, builds the rows it is asked for and reports them as `TABLE_VISIBLE` |
| Qt | `QTableView`, or `QTreeView` for an outline, over a model whose `data` reads the cells set; the visible range from the viewport |
| GTK | `GtkColumnView` over a `GListModel` of row numbers (`GtkTreeListModel` for an outline), its factory's `bind` giving the visible rows |

**Popover** (flyout):

- `popoverCreate(id)` returns a host; `popoverSetSize(popover, width,
  height)`.
- `popoverShow(popover, anchor, window, x, y, width, height, edge)`
  anchors to a control, or to a rectangle of the window when `anchor` is
  null; `edge` is the preferred side. `popoverClose(popover)`.
- Event `POPOVER_CLOSED`, `data1` 1 when the person dismissed it.

| Toolkit | Popover |
|---|---|
| Win32 | An owned `WS_POPUP` window with rounded corners and the transient backdrop (`DWMSBT_TRANSIENTWINDOW`), closed when it loses activation |
| WinUI | A `Popup` with `ShouldConstrainToRootBounds` false, so it is a window of its own and may leave the anchor's small island, holding a `Flyout`-styled presenter |
| Qt | A `QWidget` with `Qt::Popup` |
| GTK | `GtkPopover`, parented to the anchor, with `pointing-to` |

**Content dialog**, modal to its window without a nested loop:

- `dialogCreate(window, id, title)`; `dialogSetButtons(dialog, primary,
  secondary, close, defaultButton)`, a null label omitting a button;
  `dialogContent(dialog)` returns its host.
- `dialogShow(dialog)` and `dialogClose(dialog)`.
- Event `DIALOG_CLOSED`, `data1` the button: 0 close or dismissed, 1
  primary, 2 secondary.

| Toolkit | Dialog |
|---|---|
| Win32 | An owned captioned window with push buttons (`BS_DEFPUSHBUTTON` for the default) while its owner is disabled; not `DialogBox`, whose modal loop would block the poll |
| WinUI | `ContentDialog` in a window-sized island shown only while it is open, above the other islands, which also gives it its smoke layer: a control island is too small to hold one |
| Qt | `QDialog` with a `QDialogButtonBox`, opened with `open` (window modal) |
| GTK | `AdwAlertDialog` with an extra child, `adw_dialog_present` |

**Tab view**:

- `tabsCreate(id, style)`, style 0 for document tabs (closable and
  reorderable) or 1 for pages; `tabsInsert(tabs, index, tab, label,
  symbol, closable)` returns the tab's host.
- `tabsRemove(tabs, tab)`, `tabsSelect(tabs, tab)`, `tabsSetLabel(tabs,
  tab, label)`, `tabsSetAddButton(tabs, shown)`.
- Events `TAB_SELECTED` (`data1` tab), `TAB_CLOSE_REQUESTED` (`data1`
  tab), `TAB_MOVED` (`data1` tab, `data2` new index), `TAB_ADD_REQUESTED`.

| Toolkit | Tabs |
|---|---|
| Win32 | `WC_TABCONTROL` with owner-drawn tabs for the close buttons, and the selected tab's host below; reordering dragged by the toolkit |
| WinUI | `TabView` of `TabViewItem`s (`TabCloseRequested`, `AddTabButtonClick`, `CanReorderTabs`) |
| Qt | `QTabWidget` with closable, movable tabs |
| GTK | `AdwTabView` with an `AdwTabBar` (`close-page`, `page-reordered`) |

**Backdrop**, appended to `material`: a window's system backdrop rather
than a material view.

- `materialSetBackdrop(window, kind)`, kind 0 none, 1 base (Mica), 2 alt
  (Mica Alt, for tabbed windows), 3 transient (acrylic); false where the
  toolkit cannot, with `materialLimitation` saying why.

| Toolkit | Backdrop |
|---|---|
| Win32 | `DWMWA_SYSTEMBACKDROP_TYPE` (`DWMSBT_MAINWINDOW`, `DWMSBT_TABBEDWINDOW`, `DWMSBT_TRANSIENTWINDOW`) from build 22621, which `Win32Look.c` sets to Mica today |
| WinUI | The same DWM attribute, since its windows are Win32's, with the islands' backgrounds left transparent |
| Qt | False: Qt has no backdrop API |
| GTK | False: GTK has none; the `wayland` toolkit's material views use the compositor's blur |

On Windows a backdrop shows only where nothing opaque covers it. A GPU view
is a Vulkan swap chain in an opaque child window, so `win32` and `winui`
show the backdrop around and beneath native controls, and behind drawn
content only once that content presents with alpha (8.6).

The proposal leaves out one family the Windows toolkits also need,
accessibility and text input for drawn content (8.3), because it is the
ui-foundation track's to place. In a toolkit module the element store
(`ShimAccessibility.c`) stays in the program while the window procedure
that answers UI Automation and the input method runs in the module, so
version 2 needs a way for a module to reach the program as well as the
reverse, for instance a host-services table the dispatcher hands a module
before `init`.
