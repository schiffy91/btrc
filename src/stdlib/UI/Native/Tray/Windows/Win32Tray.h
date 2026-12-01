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

#endif
