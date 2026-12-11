# Native tray

`import Library.UI.Native.Tray;` provides `SystemTray` and the portable model
(`Tray`, `TrayItem`, `TraySignal` in `TrayModel.btrc`). `SystemTray` holds an
`ITray` (`ITray.btrc`) that the package's `TrayProvider` factory creates for the
compilation target: `MacOS/MacOSTray` (AppKit) on macOS, `Linux/LinuxTray`
(StatusNotifierItem over D-Bus) on Linux and `Windows/WindowsTray`
(`Shell_NotifyIconW`) on Windows. iOS, Android and the browser get
`Unsupported/TrayProvider`, so `SystemTray.isAvailable()` is false there.

A program whose menu calls back into itself uses the typed tray item below
instead of shell commands.

```btrc
SystemTray("App").item("Open", "open https://example.com")
	.item("Quit", TraySignal.quit()).run();
```

`show()` creates the status item, menu, enabled states, checkmarks, tooltip and
optional icon once; native initialization failure throws. `run()` blocks until
a `TraySignal.quit()` item is activated or `quit()` is called;
`pump(timeoutMs)` remains available for an existing manual host. A terminal
native failure is thrown from `pump()` and `run()` on both platforms rather
than ending the loop normally. `close()` removes the item and is idempotent. Shell commands and check-item probes execute synchronously, so
callers must keep them bounded.

## Typed tray items

`GUI.createTrayItem()` (in `Library.UI.Native`) returns an `ITrayItem`
(`../ITrayItem.btrc`) owned by the initialized GUI application. Its menu is an
ordinary `Menu` (`../Menu.btrc`) of actions, separators and submenus with
enabled and checked states, and its choices reach an `IMenuHandler` on the UI
executor, after the system has closed the menu.

```btrc
GUI.initialize();
if (GUI.supportsTrayItems()) {
	var item = GUI.createTrayItem();
	item.setTitle("Sync");
	item.setIcon(picture, true);
	item.setMenu(Menu().add(1, "Paused", true, true).addSeparator()
		.addSubmenu(Menu("Folders").add(2, "Documents").add(3, "Photos", false))
		.add(9, "Quit"));
	item.onAction(handler, scope);
	item.setVisible(true);
}
GUI.run();
```

A new item is hidden and empty. `setMenu` validates the menu and copies it;
a standard edit item is refused. `onAction` takes one receiver at a time under
a `CallbackScope`; cancelling it drops choices that are still queued.
`nativeMenu()` reads the menu back from the native objects and
`performAction(id)` chooses an entry through the item's own native dispatch,
so tests never need global input. `close()` removes the item; `GUI.close()`,
and so the end of `GUI.run()`, closes every item still open.
`GUI.supportsTrayItems()` is false on iOS, Android and the browser, where
`createTrayItem()` throws.

`UI/Native` depends on this package, not the other way round, so the item is
split in two. `GUITrayItem.btrc` in `UI/Native` validates the `Menu`, keeps the
receiver and posts each choice to the application's executor.
`TrayItemPeer.btrc` here is the native side: `TrayItemPeers.create` picks the
`TrayItemPeerProvider` of the target, and a menu crosses as a stream of rows
(`ITrayMenuSink`: action, separator, open and close submenu) in both
directions.

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| Native object | `NSStatusItem` with an `NSMenu` | `Shell_NotifyIconW` icon, `TrackPopupMenuEx` popup | StatusNotifierItem with a `com.canonical.dbusmenu` menu |
| Title | shown in the bar with the icon | the tooltip while there is none | the host's name for the item and its tooltip title |
| Template icon | `NSImage.template` | drawn as given | drawn as given |
| Choices arrive | through the application's run loop | through the UI thread's message loop | by `service()` every 50 ms while shown |
| `performAction` | `performActionForItemAtIndex:` | the item's window procedure | the `Event` call a host sends, answered by the same code |

On macOS the provider is `MacOS/MacOSTrayItem.btrc`, built on the AppKit
bindings of this package, and an icon reaches AppKit as an uncompressed TIFF
of the RGBA pixels, 18 points high. On Windows it is
`Windows/WindowsTrayItem.btrc` over the `btrcWin32StatusItem*` functions of
`Windows/Win32Tray.c`. A menu command there is the entry's place in the menu
plus one, mapped back to the application's id when chosen, so ids need not fit
in 16 bits. The item's hidden top-level window hears `TaskbarCreated` and
adds the icon again after the shell restarts. On Linux it is
`Linux/LinuxTrayItem.btrc` (the session-bus connection) and
`Linux/LinuxTrayItemProtocol.btrc` (the two objects as messages in and
messages out). The item is on the bus only while it is visible: showing it
owns `org.kde.StatusNotifierItem-<pid>-<connection serial>` and registers with
the watcher, and showing it throws when there is no session bus or no watcher.
Showing it waits on the UI thread for those answers, at most 2 seconds for the
registration. A replaced watcher is registered with again, and that answer is
read in a later service turn. Losing the bus hides the item;
`isVisible()` then returns false and `setVisible(true)` connects again. The
GUI event loop has no hook for another descriptor, so the connection is read
by pull on the UI thread.

## Status lines and attention

```btrc
SystemTray("Machine")
	.status("Games drive", "storage status games", "storage status games | grep -q locked")
	.status("Pad", "pad status")
	.attentionIcon(warning)
	.item("Quit", TraySignal.quit()).run();
```

`status(label, command)` adds a line that reads `label: ` and the first line
`command` prints, or the label alone when it prints nothing. The command runs
when the tray is shown and again each time the menu that holds the line opens,
so the line is current when it is read and costs nothing while the menu is
shut. Choosing the line does nothing. A third argument, or `attention(command)`
on its own, names a command the icon follows: the tray asks for attention while
any such command exits 0 and stops when none does. The commands are asked when
the tray is shown, every `attentionSeconds` (5) while it runs, when a menu
opens and after an item is chosen. `attentionIcon(path)` is what the icon shows
meanwhile; without one the icon stays and the host marks it.

A caller that keeps its entries as data needs three strings per line: the
label, the command, and the attention command or none.

On Linux the line is the item's `label` in the menu's layout, changed in place
with `ItemsPropertiesUpdated`; attention is the item's `Status`
(`NeedsAttention` or `Active`), announced with `NewStatus`, and
`AttentionIconName`. On macOS a status line shows its label only and the icon
does not change: neither is implemented there.

## A tray that reports a state

```btrc
var tray = SystemTray("Sync").icon(idle).onClick("sync-status").item("Quit", TraySignal.quit());
tray.show();
while (tray.pump(1000)) {
	tray.setIcon(busy() ? working : idle);
	tray.setTip(summary());
}
```

`setIcon(path)` and `setTip(text)` change a tray that is already shown; saying
the same value again does nothing, so a loop may call them on every turn.
`onClick(command)` names what a click on the icon itself runs. On Linux the
host then opens the menu on the secondary click only (`ItemIsMenu` is false and
`Activate` queues the command like a menu activation); without a click command
every click opens the menu, as before. macOS opens a status item's menu on every
click, so the click command is not used there: give it a menu item as well.

## macOS provider

`MacOS/MacOSTray.btrc` imports AppKit SDK declarations. Generated adapters
own native ARC and target/action subscriptions through `CallbackScope`; no
handwritten tray bridge or manual native handle is linked. Build with the
compiler's native link plan. Native objects and their destruction require the
main thread. `run()` uses the AppKit application loop; an initialized
application's activation policy is preserved, and `quit()` stops a standalone
tray loop without stopping an existing GUI loop, through the same
`MacOSRunLoopSignal.stopApplication` stop-and-wake that `MacOSApplication` uses.

Menu actions queue up to 256 ordered commands. A shared native run-loop signal
delivers them on a later run-loop turn; overflow is an explicit terminal error.
Check-item probes refresh after command execution.

## Linux provider

`Linux/LinuxTray.btrc` speaks the KDE StatusNotifierItem spec
(`org.kde.StatusNotifierItem`) plus Canonical's `com.canonical.dbusmenu`, which
Plasma, GNOME's AppIndicator extension and the wlroots bars consume. It
reaches the bus through `Library.Interop.DBus`, the stdlib's own D-Bus client
(`../../../Interop/DBus/README.md`): the provider is BTRC from the menu model down to the
socket, the manifest names no pkg-config package for it, and a tray program
links no D-Bus library. A message that is malformed, or text that is not
UTF-8, cannot be sent: the writer throws, where a bus would have dropped the
connection.

The provider owns a private session-bus connection named
`org.kde.StatusNotifierItem-<pid>-<connection serial>` and pumps it by pull:
`pump()` reads the socket, pops every queued method call and answers it itself,
so no callback or object-path table is involved and activations run on
the caller's thread after their reply has left. Every unhandled method call
gets an `UnknownMethod` error reply rather than a silent timeout. Clicks arrive
through `Event` or libdbusmenu's `EventGroup` (answered with the unknown ids
as `idErrors`); `GetProperty` returns the same typed value `GetLayout`
reports, or `UnknownProperty`. Check items
are probed when the menu is realized, on every `AboutToShow`, and after each
activation; a changed mark bumps the dbusmenu revision and emits
`LayoutUpdated`. The item re-registers when `org.kde.StatusNotifierWatcher`
changes owner, so a restarted host (kded/plasmashell crash recovery) shows it
again; a failed re-registration, like losing the session bus, is terminal and
thrown from `pump()`/`run()`. It listens for the
change before it registers, so a host that is replaced while the registration
is on its way is not missed. `IconName` is the icon path resolved to an
existing absolute file, else the theme icon `application-x-executable` (the
macOS tray likewise falls back to its title). `show()` throws when there is no
session bus or no watcher. `setIcon` and `setTip` emit `NewIcon` and
`NewToolTip`, which is when a host reads those properties again.
