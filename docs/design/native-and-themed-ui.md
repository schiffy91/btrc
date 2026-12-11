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

Windows and Linux native toolkits are waiting on the owner's choice. This
design fixes the seam they will plug into and builds neither.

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

**Backend seam.** Each new interface gets a module in `Library.UI.Native`
with a `[[package.providers]]` entry per platform, as `MaterialView` does.
macOS and the web get real providers first, iOS and Android next.
Windows and Linux get the existing `Unavailable` pattern until the owner
picks their toolkits: the factory reports that the control is not available
(`GUI.createToolbar()` returns null), and the prefab mounts its themed
renderer inside a native GPU view in that window. Apps keep running on every
platform, and nothing is a stub. Controls that already exist on Windows and
Linux (`IButton`, `ISlider` and the rest) keep their current providers.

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

1. `Library.UI.Declarative`: `IUIPrefab`, `UIPrefabRegistry`,
   `.prefab.toml` loading, validation, round trip and hot reload, the
   `presentation` setting, `IUICommands`.
2. `Library.UI.Native` on macOS and the web: `IToolbar`, `ISplitLayout`,
   `ITableView`/`IOutlineView`, native `Popover`, `ISegmentedControl`,
   `ISwitch`, `IStepper`, native `SearchField`, GPU views that report safe
   area and scroll under bars.
3. Native renderers for the prefabs the apps need first: toolbar and
   transport bar, sidebar and inspector, tables, sliders and knobs, menus,
   sheets and popovers.
4. Themed renderers for the same prefabs, then the remaining prefabs.
5. iOS and Android providers.
6. A seven-screen gallery checked with `btrc-ui-preview --audit` in both
   modes.
