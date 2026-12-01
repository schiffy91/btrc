#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <stdlib.h>

char *btrcWinHostname(void) {
	DWORD wideLen = 0;
	COMPUTER_NAME_FORMAT fmt = ComputerNameDnsHostname;
	(void)GetComputerNameExW(fmt, NULL, &wideLen);
	if (wideLen == 0) {
		fmt = ComputerNamePhysicalNetBIOS;
		(void)GetComputerNameExW(fmt, NULL, &wideLen);
		if (wideLen == 0) { return NULL; }
	}
	wchar_t *wide = (wchar_t *)malloc(((size_t)wideLen + 1u) * sizeof(wchar_t));
	if (!wide) { return NULL; }
	DWORD cap = wideLen + 1u;
	if (!GetComputerNameExW(fmt, wide, &cap)) {
		if (fmt == ComputerNameDnsHostname) {
			fmt = ComputerNamePhysicalNetBIOS;
			wideLen = 0;
			(void)GetComputerNameExW(fmt, NULL, &wideLen);
			if (wideLen == 0) { free(wide); return NULL; }
			wchar_t *grown = (wchar_t *)realloc(wide, ((size_t)wideLen + 1u) * sizeof(wchar_t));
			if (!grown) { free(wide); return NULL; }
			wide = grown;
			cap = wideLen + 1u;
			if (!GetComputerNameExW(fmt, wide, &cap)) { free(wide); return NULL; }
		} else {
			free(wide);
			return NULL;
		}
	}
	wide[cap] = L'\0';
	int utf8Len = WideCharToMultiByte(CP_UTF8, 0, wide, -1, NULL, 0, NULL, NULL);
	if (utf8Len <= 1) { free(wide); return NULL; }
	char *utf8 = (char *)malloc((size_t)utf8Len);
	if (!utf8) { free(wide); return NULL; }
	if (WideCharToMultiByte(CP_UTF8, 0, wide, -1, utf8, utf8Len, NULL, NULL) != utf8Len) {
		free(utf8);
		free(wide);
		return NULL;
	}
	free(wide);
	return utf8;
}
