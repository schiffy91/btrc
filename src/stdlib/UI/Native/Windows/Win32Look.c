/* How the Win32 toolkit's windows and controls look on the Windows they run
 * on: the system's UI font for each monitor's DPI (Segoe UI Variable on
 * Windows 11), the dark theme of the common controls, the title bar's dark
 * mode and the Mica backdrop, and the wheel's lines per notch. */
#include "../Shim/ShimBuiltinNames.h"
#include "Win32ShimPrivate.h"

#include <dwmapi.h>

/* The values the Windows SDK names in dwmapi.h, spelled out here for SDKs
 * that predate them. */
enum {
	BTRC_WIN_DWM_DARK_MODE = 20,      /* DWMWA_USE_IMMERSIVE_DARK_MODE, build 18985 */
	BTRC_WIN_DWM_BACKDROP_TYPE = 38,  /* DWMWA_SYSTEMBACKDROP_TYPE, build 22621 */
	BTRC_WIN_DWM_BACKDROP_MICA = 2    /* DWMSBT_MAINWINDOW */
};

typedef LONG(WINAPI* BtrcRtlGetVersionFn)(OSVERSIONINFOW*);
typedef HRESULT(WINAPI* BtrcSetThemeFn)(HWND, LPCWSTR, LPCWSTR);

/* GetVersionEx answers what the program's manifest claims; ntdll answers
 * what is installed. */
DWORD btrcWinBuild(void) {
	static DWORD build;
	if (build != 0u) { return build; }
	HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
	FARPROC proc = ntdll == NULL ? NULL : GetProcAddress(ntdll, "RtlGetVersion");
	if (proc != NULL) {
		BtrcRtlGetVersionFn query;
		memcpy(&query, &proc, sizeof query);
		OSVERSIONINFOW version;
		memset(&version, 0, sizeof version);
		version.dwOSVersionInfoSize = sizeof version;
		if (query(&version) == 0) { build = version.dwBuildNumber; }
	}
	if (build == 0u) { build = 1u; }
	return build;
}

static int CALLBACK btrcWinFoundFace(const LOGFONTW* font, const TEXTMETRICW* metrics, DWORD type, LPARAM found) {
	(void)font;
	(void)metrics;
	(void)type;
	*(bool*)found = true;
	return 0;
}

/* Whether a font family is installed. */
static bool btrcWinHasFace(const wchar_t* face) {
	LOGFONTW query;
	memset(&query, 0, sizeof query);
	query.lfCharSet = DEFAULT_CHARSET;
	lstrcpynW(query.lfFaceName, face, LF_FACESIZE);
	bool found = false;
	HDC screen = GetDC(NULL);
	if (screen != NULL) {
		EnumFontFamiliesExW(screen, &query, btrcWinFoundFace, (LPARAM)&found, 0u);
		ReleaseDC(NULL, screen);
	}
	return found;
}

/* Windows 11's UI font comes in optical sizes: Small below 12 pixels, Display
 * from 20, Text between. Earlier Windows has the message font's face. */
static const wchar_t* btrcWinVariableFace(double pixels) {
	static int variable = -1;
	if (variable < 0) { variable = btrcWinHasFace(L"Segoe UI Variable Text") ? 1 : 0; }
	if (variable == 0) { return NULL; }
	if (pixels < 12.0) { return L"Segoe UI Variable Small"; }
	if (pixels >= 20.0) { return L"Segoe UI Variable Display"; }
	return L"Segoe UI Variable Text";
}

HFONT btrcWinLookFont(double size, bool bold, UINT dpi) {
	if (dpi == 0u) { dpi = 96u; }
	NONCLIENTMETRICSW metrics;
	memset(&metrics, 0, sizeof metrics);
	metrics.cbSize = sizeof metrics;
	LOGFONTW font;
	if (SystemParametersInfoForDpi(SPI_GETNONCLIENTMETRICS, sizeof metrics, &metrics, 0u, dpi)) { font = metrics.lfMessageFont; }
	else {
		memset(&font, 0, sizeof font);
		lstrcpynW(font.lfFaceName, L"Segoe UI", LF_FACESIZE);
		font.lfHeight = -MulDiv(12, (int)dpi, 96);
	}
	if (size > 0.0) { font.lfHeight = -(LONG)(size * (double)dpi / 96.0 + 0.5); }
	double logical = (double)(font.lfHeight < 0 ? -font.lfHeight : font.lfHeight) * 96.0 / (double)dpi;
	const wchar_t* face = btrcWinVariableFace(logical);
	if (face != NULL) { lstrcpynW(font.lfFaceName, face, LF_FACESIZE); }
	font.lfWeight = bold ? FW_SEMIBOLD : FW_NORMAL;
	font.lfQuality = CLEARTYPE_NATURAL_QUALITY;
	return CreateFontIndirectW(&font);
}

/* One default font per DPI the program has met; they live as long as it. */
HFONT btrcWinLookDefaultFont(UINT dpi) {
	static struct { UINT dpi; HFONT font; } fonts[16];
	static int count;
	if (dpi == 0u) { dpi = 96u; }
	for (int index = 0; index < count; index++) {
		if (fonts[index].dpi == dpi) { return fonts[index].font; }
	}
	HFONT font = btrcWinLookFont(0.0, false, dpi);
	if (font != NULL && count < (int)(sizeof fonts / sizeof fonts[0])) {
		fonts[count].dpi = dpi;
		fonts[count].font = font;
		count++;
	}
	return font;
}

static void btrcWinTheme(HWND handle, LPCWSTR name) {
	static bool lookedUp;
	static BtrcSetThemeFn setTheme;
	if (!lookedUp) {
		lookedUp = true;
		HMODULE uxtheme = LoadLibraryW(L"uxtheme.dll");
		FARPROC proc = uxtheme == NULL ? NULL : GetProcAddress(uxtheme, "SetWindowTheme");
		if (proc != NULL) { memcpy(&setTheme, &proc, sizeof setTheme); }
	}
	if (setTheme != NULL) { setTheme(handle, name, NULL); }
}

void btrcWinLookWindow(HWND handle, bool dark) {
	if (handle == NULL) { return; }
	DWORD build = btrcWinBuild();
	/* Builds 17763 to 18984 read the same request under attribute 19. */
	BOOL value = dark ? TRUE : FALSE;
	if (build >= 18985u) { DwmSetWindowAttribute(handle, BTRC_WIN_DWM_DARK_MODE, &value, sizeof value); }
	else if (build >= 17763u) { DwmSetWindowAttribute(handle, BTRC_WIN_DWM_DARK_MODE - 1, &value, sizeof value); }
	/* Mica behind the title bar: the client area is the program's. */
	if (build >= 22621u) {
		int backdrop = BTRC_WIN_DWM_BACKDROP_MICA;
		DwmSetWindowAttribute(handle, BTRC_WIN_DWM_BACKDROP_TYPE, &backdrop, sizeof backdrop);
	}
}

void btrcWinLookControl(HWND handle, int theme, bool dark) {
	if (handle == NULL || theme == BTRC_WIN_THEME_NONE) { return; }
	/* Windows 10 1809 added dark variants of the Explorer and common file
	 * dialog themes; earlier builds keep the light ones. */
	if (btrcWinBuild() < 17763u) { return; }
	if (theme == BTRC_WIN_THEME_FIELD) { btrcWinTheme(handle, dark ? L"DarkMode_CFD" : L"CFD"); }
	else { btrcWinTheme(handle, dark ? L"DarkMode_Explorer" : L"Explorer"); }
}

COLORREF btrcWinLookFieldColour(bool dark) { return dark ? RGB(45, 45, 48) : GetSysColor(COLOR_WINDOW); }

HBRUSH btrcWinLookFieldBrush(bool dark) {
	static HBRUSH brushes[2];
	int index = dark ? 1 : 0;
	if (brushes[index] == NULL) { brushes[index] = CreateSolidBrush(btrcWinLookFieldColour(dark)); }
	return brushes[index];
}

double btrcWinWheelNotch(bool horizontal) {
	UINT lines = 3u;
	if (!SystemParametersInfoW(horizontal ? SPI_GETWHEELSCROLLCHARS : SPI_GETWHEELSCROLLLINES, 0u, &lines, 0u)) { lines = 3u; }
	/* "One screen at a time" scrolls as ten notches do. */
	if (lines == WHEEL_PAGESCROLL) { lines = 30u; }
	return (double)lines / 3.0;
}
