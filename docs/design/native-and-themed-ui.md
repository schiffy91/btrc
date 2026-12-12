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
	string name();
	PrefabSchema schema();
	IView mount(PrefabProps props, PrefabBindings bindings, UIMountContext context);  // native
	void patch(PrefabProps props, PrefabBindings bindings);                            // both
	IThemedPrefab themed(PrefabProps props, PrefabBindings bindings);                 // themed
	void audit(PrefabAudit audit);
}
interface IThemedPrefab {
	void measure(UILayoutArena layout, UIId id);         // constraints down, sizes up
	void emitCommands(UILayoutArena layout, UIRenderCommandBuffer commands, ThemeTokens tokens);
	void describe(AccessibilityTree tree, UILayoutArena layout);
	bool pointer(UIId target, AppPointerEvent event);
	bool key(AppKeyboardEvent event);
	bool perform(long long key, AccessibleAction action);
}
```

`UIPrefabRegistry.register(prefab)` makes a name available to `.ui.toml`,
`.prefab.toml` and BTRC. The standard library's prefabs register through the
same registry as client prefabs.

## 2. Describing a UI once for both modes

`.ui.toml` and `*.prefab.toml` name prefabs and bind them to state and
commands. Nothing in them is mode-specific, except where an app chooses the
mode:

```toml
[app]
presentation = "native"        # default; "themed" draws everything with the engine

[window.main]
presentation = "themed"        # optional per-window override
```

A `.prefab.toml` composes other prefabs, so a client prefab built from
stdlib prefabs works in both modes without extra code:

```toml
[prefab]
name = "TransportBar"

[props]
playing = { type = "bool", default = false }
position = { type = "string", default = "1.1.1" }

[slots]
trailing = { required = false }

[theme.tokens]
"transport.record" = "accent.red"

[[body]]
kind = "Toolbar"
id = "transport"
items = [
	{ kind = "Button", symbol = "backward.end", command = "transport.locate-start", label = "Go to Start" },
	{ kind = "Toggle", symbol = "play", checked = "{playing}", command = "transport.play", label = "Play" },
	{ kind = "Button", symbol = "record.circle", command = "transport.record", label = "Record", tint = "transport.record" },
	{ kind = "Label", text = "{position}", monospaced_digits = true },
	{ slot = "trailing" },
]
```

Errors (unknown prop, wrong type, missing required slot, recursive prefab,
unknown kind, unknown token) carry the file and line from
`TOMLDocument`'s positions. Files load through `UITemplateCache`, which
already re-parses when the file's identity token changes; the hot-reload
path re-validates and patches mounted instances. Writing a parsed document
back out gives the same document (round trip), which the tests check.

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
`command = "clip.split"` with optional `args`. Both renderers call one
binding, `IUICommands`, shaped after `stdlib-commands-design.md`:

- `state(name)`: enabled, checked, title and shortcut. Native mode applies
  it to the control and to `NSToolbarItem`/`NSMenuItem` validation; themed
  mode reads it when recording.
- `invoke(name, args, source)` for presses, menu choices and shortcuts.
- `begin`, `update`, `commit`, `cancel` for continuous input. Native sliders
  already report preview, commit and cancel (`ISlider.onPreview`,
  `onCommit`, `onCancel`), which map one to one; themed sliders call the same
  session from pointer and key input. A drag is one history step in both
  modes.

The interface lives in `Library.UI.Declarative` until `Library.Core.Commands`
lands; then `Commands` implements it, and the binding source resolves
`action` names in `.ui.toml` the same way. The template audit fails on an
action that names no registered command.

## 7. Order of work

1. The toolkit seam from section 8: `ShimToolkit.h`, the dispatcher, the
   selection rule, module loading, the existing Wayland and Win32 backends
   moved behind the table, and the conformance suite passing on both. The
   four toolkit agents start from this commit.
2. `Library.UI.Declarative`: `IUIPrefab`, `UIPrefabRegistry`,
   `.prefab.toml` loading, validation, round trip and hot reload, the
   `presentation` setting, `IUICommands`.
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
ABI (section 8.5).

Linux's own BTRC services that speak to Wayland directly (AT-SPI for drawn
content, the Unicode text input, the alert, the portal's window parent and
`LinuxSharedFrameView`) run only when the chosen toolkit is the linked-in
one; under `qt` or `gtk` the toolkit provides them, and alerts go through
`btrcShimWindowShowMessage`. The web view, which places WebKitGTK or
WebView2 through the linked-in toolkit's controls, reports itself
unavailable under any other toolkit until that toolkit brings a web family.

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
     installed (its bootstrapper's `MddBootstrapInitialize2` succeeds) whose
     metadata has every interface the module calls (section 8.5).

Each toolkit is tried once. `GUI.toolkit()` returns the chosen name and
`GUI.toolkitReason()` says why, followed by the toolkits that could not
start (for example `automatic: fallback (gtk: no gtk toolkit is linked in
and no module for it was found; qt: ...)`). A choice is made once per
process; a shim call before it reaches the linked-in toolkit without
choosing it, and `btrcShimInit` with no choice takes the linked-in one.
macOS reports `appkit`, the web `dom`, iOS `uikit` and Android `android`.

### 8.3 The provider interface

`ShimToolkit.h` (ABI version 1) has this shape. The table and every
family begin with their own `size`, as the provider was built, so later
versions append members and families at the end and a provider built
against an older version keeps working.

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
} BtrcShimToolkit;
```

The family members are the existing functions; their contracts stay the
comments on their declarations. The dispatcher rejects a table whose
version, name or required members do not check out, and answers for an
absent optional family: creators return null, queries false, zero or an
empty string, and `btrcShimMaterialLimitation` says which toolkit lacks
material views. `btrcShimToolkitHas(family)` tells BTRC which optional
families the chosen toolkit has. `wayland` fills `canvas` and `material`;
`win32` and `winui` fill `canvas` and `sharedFrame`.

The families below come in later ABI versions, appended after
`sharedFrame`, each optional, as the toolkits and the prefab components
need them. The ui-foundation track's `ShimAccessibility.h` joins as one
when it merges, and the completeness test then requires it in the lists
and the rename header.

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
  child windows of their own above it (section 8.5). A `SwapChainPanel`
  surface, a composition swap chain made with
  `CreateSwapChainForComposition` and given to the panel through
  `ISwapChainPanelNative`, needs a Direct3D backend: Vulkan, the only GPU
  backend on Windows, cannot present to one, so the driver has no surface
  kind for it yet. Bars drawn by the toolkit sit
  above the GPU view, so content scrolls under them (section 4).
- **Accessibility.** For a GPU view's drawn elements, the operations of the
  foundation track's `IAccessibilityHost` (update with the node list,
  exposed count and element, perform an action, hit test), implemented
  with `GtkAccessible`, `QAccessibleInterface`, a WinUI `AutomationPeer`, or
  UI Automation providers (Win32, as `Win32Accessibility.c` does today).
  Toolkit controls are accessible by themselves.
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

### 8.5 The Windows toolkits

`win32` is the linked-in toolkit, `Windows/`. Its look follows the
system's: per-monitor DPI awareness (version 2) with fonts and controls
remade on `WM_DPICHANGED`; common controls 6 through an activation context
on Windows' own manifest (shell32 resource 124), since the manifest
languages have no resource compiler; the message font in Segoe UI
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
3. loads `Microsoft.WindowsAppRuntime.Bootstrap.dll` from beside the
   module or the program, or from an installed
   `Microsoft.WindowsAppRuntime.1.N_8wekyb3d8bbwe` package for its
   architecture (N from 8 down to 4), and calls `MddBootstrapInitialize2`;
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
resources.

Reading identifiers and slots from the installed metadata, rather than
copying them from SDK headers, means a runtime that lacks a method the
module calls refuses at the probe instead of calling a wrong slot. The
module has no `material` family: a material sits beneath the drawn
content, which on Windows is a Vulkan swap chain in a child window that
cannot show what is behind it.
