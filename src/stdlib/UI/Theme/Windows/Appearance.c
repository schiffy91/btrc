#include "Appearance.h"

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

#include <stdlib.h>

#define BTRC_APPEARANCE_KEYS 3

static const wchar_t *const btrcAppearanceKeyPaths[BTRC_APPEARANCE_KEYS] = {
	L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
	L"Software\\Microsoft\\Windows\\DWM",
	L"Control Panel\\Accessibility\\HighContrast",
};

struct BtrcWindowsAppearanceWatchStorage {
	HKEY keys[BTRC_APPEARANCE_KEYS];
	HANDLE events[BTRC_APPEARANCE_KEYS];
};

static bool btrcAppearanceDword(const wchar_t *path, const wchar_t *name, DWORD *value) {
	DWORD size = sizeof(*value);
	return RegGetValueW(HKEY_CURRENT_USER, path, name, RRF_RT_REG_DWORD, NULL, value, &size) == ERROR_SUCCESS;
}

bool btrcWindowsAppearanceDark(void) {
	DWORD light = 1;
	return btrcAppearanceDword(btrcAppearanceKeyPaths[0], L"AppsUseLightTheme", &light) && light == 0;
}

uint32_t btrcWindowsAppearanceAccent(void) {
	/* DWM stores the accent as 0xAABBGGRR. */
	DWORD abgr = 0;
	if (!btrcAppearanceDword(btrcAppearanceKeyPaths[1], L"AccentColor", &abgr)) return 0u;
	uint32_t red = abgr & 0xFFu;
	uint32_t green = (abgr >> 8) & 0xFFu;
	uint32_t blue = (abgr >> 16) & 0xFFu;
	return (red << 24) | (green << 16) | (blue << 8) | 0xFFu;
}

bool btrcWindowsAppearanceHighContrast(void) {
	HIGHCONTRASTW contrast;
	ZeroMemory(&contrast, sizeof(contrast));
	contrast.cbSize = sizeof(contrast);
	if (!SystemParametersInfoW(SPI_GETHIGHCONTRAST, sizeof(contrast), &contrast, 0)) return false;
	return (contrast.dwFlags & HCF_HIGHCONTRASTON) != 0;
}

bool btrcWindowsAppearanceReducedTransparency(void) {
	DWORD enabled = 1;
	return btrcAppearanceDword(btrcAppearanceKeyPaths[0], L"EnableTransparency", &enabled) && enabled == 0;
}

static bool btrcAppearanceArm(BtrcWindowsAppearanceWatch watch, int index) {
	return RegNotifyChangeKeyValue(watch->keys[index], FALSE, REG_NOTIFY_CHANGE_LAST_SET, watch->events[index], TRUE) == ERROR_SUCCESS;
}

BtrcWindowsAppearanceWatch btrcWindowsAppearanceWatchOpen(void) {
	BtrcWindowsAppearanceWatch watch = (BtrcWindowsAppearanceWatch)calloc(1, sizeof(*watch));
	if (watch == NULL) return NULL;
	int armed = 0;
	for (int index = 0; index < BTRC_APPEARANCE_KEYS; index++) {
		if (RegOpenKeyExW(HKEY_CURRENT_USER, btrcAppearanceKeyPaths[index], 0, KEY_NOTIFY, &watch->keys[index]) != ERROR_SUCCESS) {
			watch->keys[index] = NULL;
			continue;
		}
		watch->events[index] = CreateEventW(NULL, FALSE, FALSE, NULL);
		if (watch->events[index] != NULL && btrcAppearanceArm(watch, index)) armed++;
	}
	if (armed == 0) {
		btrcWindowsAppearanceWatchClose(watch);
		return NULL;
	}
	return watch;
}

bool btrcWindowsAppearanceWatchChanged(BtrcWindowsAppearanceWatch watch) {
	if (watch == NULL) return false;
	bool changed = false;
	for (int index = 0; index < BTRC_APPEARANCE_KEYS; index++) {
		if (watch->keys[index] == NULL || watch->events[index] == NULL) continue;
		if (WaitForSingleObject(watch->events[index], 0) == WAIT_OBJECT_0) {
			changed = true;
			/* A notification fires once; ask for the next one. */
			btrcAppearanceArm(watch, index);
		}
	}
	return changed;
}

void btrcWindowsAppearanceWatchClose(BtrcWindowsAppearanceWatch watch) {
	if (watch == NULL) return;
	for (int index = 0; index < BTRC_APPEARANCE_KEYS; index++) {
		if (watch->keys[index] != NULL) RegCloseKey(watch->keys[index]);
		if (watch->events[index] != NULL) CloseHandle(watch->events[index]);
	}
	free(watch);
}
