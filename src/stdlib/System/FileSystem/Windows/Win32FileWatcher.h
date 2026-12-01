#ifndef BTRC_WIN32_FILE_WATCHER_H
#define BTRC_WIN32_FILE_WATCHER_H
#include <stddef.h>

typedef struct BtrcWin32FileWatcherImpl* BtrcWin32FileWatcher;

BtrcWin32FileWatcher btrcWin32WatcherOpen(const char* rootPath);
void btrcWin32WatcherClose(BtrcWin32FileWatcher watcher);
int btrcWin32WatcherWaitCount(BtrcWin32FileWatcher watcher, int timeoutMs);
int btrcWin32WatcherPop(BtrcWin32FileWatcher watcher, int* kindOut, int* isDirOut, char* pathOut, size_t pathCap, size_t* lenOut);

#endif
