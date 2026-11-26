#ifndef BTRC_WIN32_DAEMON_H
#define BTRC_WIN32_DAEMON_H

/* SDK declarations only; control-file and process ownership stays in the runtime. */
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <windows.h>
#include <bcrypt.h>

static inline int btrcWinDaemonStoreReady(void) { return 1; }

#endif
