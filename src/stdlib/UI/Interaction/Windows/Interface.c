#include "Interface.h"

#define WIN32_LEAN_AND_MEAN
#include <windows.h>

bool btrcWindowsInterfaceReducedMotion(void) {
	BOOL animate = TRUE;
	if (!SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &animate, 0)) return false;
	return animate == FALSE;
}

double btrcWindowsInterfaceFontScale(void) {
	DWORD percent = 0;
	DWORD size = sizeof(percent);
	LSTATUS status = RegGetValueW(HKEY_CURRENT_USER, L"SOFTWARE\\Microsoft\\Accessibility", L"TextScaleFactor", RRF_RT_REG_DWORD, NULL, &percent, &size);
	if (status != ERROR_SUCCESS || percent < 100u || percent > 225u) return 1.0;
	return (double)percent / 100.0;
}

bool btrcWindowsInterfaceRightToLeft(void) {
	WCHAR name[LOCALE_NAME_MAX_LENGTH];
	if (LCIDToLocaleName(MAKELCID(GetUserDefaultUILanguage(), SORT_DEFAULT), name, LOCALE_NAME_MAX_LENGTH, 0) == 0) return false;
	DWORD layout = 0;
	if (GetLocaleInfoEx(name, LOCALE_IREADINGLAYOUT | LOCALE_RETURN_NUMBER, (LPWSTR)&layout, sizeof(layout) / sizeof(WCHAR)) == 0) return false;
	return layout == 1u;
}
