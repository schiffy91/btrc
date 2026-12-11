#ifndef BTRC_WIN32_TRAY_H
#define BTRC_WIN32_TRAY_H
#include <stdbool.h>

typedef struct BtrcWin32Tray BtrcWin32Tray;

BtrcWin32Tray* btrcWin32TrayCreate(const char* title, const char* tooltip, const char* iconPath);
void btrcWin32TrayDestroy(BtrcWin32Tray* tray);
bool btrcWin32TraySetIcon(BtrcWin32Tray* tray, const char* iconPath);
bool btrcWin32TraySetTip(BtrcWin32Tray* tray, const char* tooltip);
void btrcWin32TrayClearMenu(BtrcWin32Tray* tray);
bool btrcWin32TrayAddMenuItem(BtrcWin32Tray* tray, int itemId, const char* label, bool enabled, bool checked);
int btrcWin32TrayPump(BtrcWin32Tray* tray, int timeoutMs);
void btrcWin32TrayQuit(BtrcWin32Tray* tray);
bool btrcWin32TrayIsRunning(const BtrcWin32Tray* tray);

/* A typed tray item: an icon in the notification area whose popup menu reports the chosen
 * entry to its owner. Every call belongs to the thread that created the item, and that
 * thread's message loop must dispatch messages: the item's hidden window receives the
 * icon's clicks there. A new item is hidden and has no tooltip, picture or menu. */
typedef struct BtrcWin32StatusItem BtrcWin32StatusItem;

/* Reports a chosen entry: `token` is the number given at creation, `id` the entry's. It is
 * called on the item's thread after the popup menu has closed, or inside
 * btrcWin32StatusItemPerform. */
typedef void (*BtrcWin32StatusItemChosenFn)(int token, int id);

BtrcWin32StatusItem* btrcWin32StatusItemCreate(int token, BtrcWin32StatusItemChosenFn chosen);
/* Removes the icon and frees the item. While the item's popup menu is open the menu is
 * cancelled first and the memory is freed once the menu has closed. */
void btrcWin32StatusItemDestroy(BtrcWin32StatusItem* item);
/* The title is the tooltip while no tooltip of its own is set. Both are UTF-8. */
bool btrcWin32StatusItemSetTitle(BtrcWin32StatusItem* item, const char* title);
bool btrcWin32StatusItemSetToolTip(BtrcWin32StatusItem* item, const char* toolTip);
/* `rgba` is width * height * 4 bytes with straight alpha and is copied; NULL puts the
 * generic application icon back. */
bool btrcWin32StatusItemSetIcon(BtrcWin32StatusItem* item, const unsigned char* rgba, int width, int height);
/* False when the shell refuses the icon, for example because no taskbar is running. */
bool btrcWin32StatusItemSetVisible(BtrcWin32StatusItem* item, bool visible);
bool btrcWin32StatusItemIsVisible(const BtrcWin32StatusItem* item);

/* A menu is written row by row between Begin and Commit, in display order. Commit installs
 * it in place of the one before; it fails, and installs nothing, when a submenu is still
 * open or a row could not be added. Discard drops the rows written since Begin and keeps
 * the installed menu. Clear removes the installed menu. */
void btrcWin32StatusItemMenuBegin(BtrcWin32StatusItem* item);
bool btrcWin32StatusItemMenuAction(BtrcWin32StatusItem* item, int id, const char* title, bool enabled, bool checked);
bool btrcWin32StatusItemMenuSeparator(BtrcWin32StatusItem* item);
bool btrcWin32StatusItemMenuOpenSubmenu(BtrcWin32StatusItem* item, const char* title, bool enabled);
bool btrcWin32StatusItemMenuCloseSubmenu(BtrcWin32StatusItem* item);
bool btrcWin32StatusItemMenuCommit(BtrcWin32StatusItem* item);
void btrcWin32StatusItemMenuDiscard(BtrcWin32StatusItem* item);
void btrcWin32StatusItemMenuClear(BtrcWin32StatusItem* item);

/* The installed menu, read back from its HMENU as rows in display order. RowCount takes the
 * reading; the other calls describe one row of it and stay valid until the next RowCount. */
enum BtrcWin32StatusItemRowKind {
	BTRC_WIN32_STATUS_ROW_ACTION = 0,
	BTRC_WIN32_STATUS_ROW_SEPARATOR = 1,
	BTRC_WIN32_STATUS_ROW_OPEN_SUBMENU = 2,
	BTRC_WIN32_STATUS_ROW_CLOSE_SUBMENU = 3
};
int btrcWin32StatusItemRowCount(BtrcWin32StatusItem* item);
int btrcWin32StatusItemRowKind(const BtrcWin32StatusItem* item, int row);
int btrcWin32StatusItemRowId(const BtrcWin32StatusItem* item, int row);
bool btrcWin32StatusItemRowEnabled(const BtrcWin32StatusItem* item, int row);
bool btrcWin32StatusItemRowChecked(const BtrcWin32StatusItem* item, int row);
const char* btrcWin32StatusItemRowTitle(const BtrcWin32StatusItem* item, int row);

/* Chooses the entry `id` through the item's window procedure, as the popup menu does when
 * it closes on an entry. False when the installed menu has no such entry, or it or a
 * submenu above it is grayed. */
bool btrcWin32StatusItemPerform(BtrcWin32StatusItem* item, int id);

#endif
