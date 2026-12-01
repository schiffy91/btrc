#ifndef BTRC_FILESYSTEM_ANDROID_APP_DIRS_H
#define BTRC_FILESYSTEM_ANDROID_APP_DIRS_H
#include <stddef.h>

/* Resolves Android app directories (filesDir, cacheDir, noBackupFilesDir) via JNI Context.
 * Returns 1 on success, 0 when no Android Context is bound, -1 when a path exceeds buffer capacity. */
int btrcAndroidResolveAppDirs(char* stateOut, size_t stateCap, char* cacheOut, size_t cacheCap, char* configOut, size_t configCap);

#endif
