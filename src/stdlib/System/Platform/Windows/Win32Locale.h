#ifndef BTRC_SYSTEM_PLATFORM_WIN32_LOCALE_H
#define BTRC_SYSTEM_PLATFORM_WIN32_LOCALE_H

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <winnls.h>
#include <stddef.h>
#include <string.h>

static inline size_t btrcWinPreferredLanguages(char *buf, size_t cap) {
	if (buf == NULL || cap == 0u) { return 0u; }
	buf[0] = '\0';
	ULONG numLangs = 0;
	ULONG wlen = 0;
	if (GetUserPreferredUILanguages(MUI_LANGUAGE_NAME, &numLangs, NULL, &wlen) && wlen > 1 && wlen < 4096) {
		WCHAR wbuf[4096];
		if (GetUserPreferredUILanguages(MUI_LANGUAGE_NAME, &numLangs, wbuf, &wlen)) {
			size_t used = 0u;
			const WCHAR *p = wbuf;
			while (*p != 0) {
				char utf8[128];
				int conv = WideCharToMultiByte(CP_UTF8, 0, p, -1, utf8, (int)sizeof(utf8), NULL, NULL);
				if (conv > 1) {
					size_t tlen = (size_t)(conv - 1);
					size_t need = tlen + (used > 0u ? 1u : 0u);
					if (used + need + 1u > cap) { break; }
					if (used > 0u) { buf[used++] = '\n'; }
					memcpy(buf + used, utf8, tlen);
					used += tlen;
					buf[used] = '\0';
				}
				while (*p != 0) { p++; }
				p++;
			}
			if (used > 0u) { return used; }
		}
	}
	WCHAR defName[LOCALE_NAME_MAX_LENGTH];
	if (GetUserDefaultLocaleName(defName, LOCALE_NAME_MAX_LENGTH) > 0) {
		int conv = WideCharToMultiByte(CP_UTF8, 0, defName, -1, buf, (int)cap, NULL, NULL);
		if (conv > 1) { return (size_t)(conv - 1); }
	}
	return 0u;
}

#endif
