#ifndef BTRC_STDLIB_HTTP_WINHTTP_NOTICE_H
#define BTRC_STDLIB_HTTP_WINHTTP_NOTICE_H

#include <stdio.h>

static inline void btrcWinHttpBindAnyNotice(void) {
    fprintf(stderr, "HTTPServer.start reaches other machines on Windows only after Windows Firewall consent; use the loopback default or an install-time inbound rule\n");
}

#endif
