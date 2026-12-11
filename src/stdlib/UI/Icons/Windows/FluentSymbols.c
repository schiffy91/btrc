#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <string.h>
#include <wchar.h>
#include "FluentSymbols.h"

/* GDI draws the glyph white on black with ANTIALIASED_QUALITY, which is
 * grey-scale (never ClearType's coloured fringes), so any one channel is
 * the coverage. A font GDI substituted for a missing face reports another
 * face name and is skipped; a glyph the font lacks maps to 0xFFFF. */
static bool btrcIconsDrawFace(HDC dc, const wchar_t *face, WCHAR glyph, int pixels) {
	HFONT font = CreateFontW(-pixels, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_TT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH, face);
	if (font == NULL) { return false; }
	HGDIOBJ previous = SelectObject(dc, font);
	bool drawn = false;
	WCHAR actual[LF_FACESIZE];
	WORD index = 0xFFFF;
	TEXTMETRICW metrics;
	SIZE extent;
	if (GetTextFaceW(dc, LF_FACESIZE, actual) > 0 && wcscmp(actual, face) == 0 && GetGlyphIndicesW(dc, &glyph, 1, &index, GGI_MARK_NONEXISTING_GLYPHS) != GDI_ERROR && index != 0xFFFF && GetTextMetricsW(dc, &metrics) && GetTextExtentPoint32W(dc, &glyph, 1, &extent)) {
		SetBkMode(dc, TRANSPARENT);
		SetTextColor(dc, RGB(255, 255, 255));
		SetTextAlign(dc, TA_LEFT | TA_TOP | TA_NOUPDATECP);
		int x = (pixels - (int)extent.cx) / 2;
		int y = (pixels - (int)metrics.tmHeight) / 2;
		drawn = ExtTextOutW(dc, x, y, 0, NULL, &glyph, 1, NULL) != 0;
		GdiFlush();
	}
	SelectObject(dc, previous);
	DeleteObject(font);
	return drawn;
}

bool btrcIconsRenderFluentGlyph(int codepoint, int pixels, unsigned char *rgba) {
	if (rgba == NULL || pixels <= 0 || pixels > 4096 || codepoint <= 0 || codepoint > 0xFFFF) { return false; }
	HDC screen = GetDC(NULL);
	if (screen == NULL) { return false; }
	HDC dc = CreateCompatibleDC(screen);
	ReleaseDC(NULL, screen);
	if (dc == NULL) { return false; }
	BITMAPINFO info;
	memset(&info, 0, sizeof info);
	info.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
	info.bmiHeader.biWidth = pixels;
	info.bmiHeader.biHeight = -pixels;
	info.bmiHeader.biPlanes = 1;
	info.bmiHeader.biBitCount = 32;
	info.bmiHeader.biCompression = BI_RGB;
	void *bits = NULL;
	HBITMAP bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &bits, NULL, 0);
	if (bitmap == NULL || bits == NULL) {
		if (bitmap != NULL) { DeleteObject(bitmap); }
		DeleteDC(dc);
		return false;
	}
	HGDIOBJ previous = SelectObject(dc, bitmap);
	size_t count = (size_t)pixels * (size_t)pixels;
	memset(bits, 0, count * 4);
	WCHAR glyph = (WCHAR)codepoint;
	bool drawn = btrcIconsDrawFace(dc, L"Segoe Fluent Icons", glyph, pixels) || btrcIconsDrawFace(dc, L"Segoe MDL2 Assets", glyph, pixels);
	if (drawn) {
		const unsigned char *source = (const unsigned char *)bits;
		for (size_t index = 0; index < count; index++) {
			rgba[index * 4] = 255;
			rgba[index * 4 + 1] = 255;
			rgba[index * 4 + 2] = 255;
			rgba[index * 4 + 3] = source[index * 4 + 1];
		}
	}
	SelectObject(dc, previous);
	DeleteObject(bitmap);
	DeleteDC(dc);
	return drawn;
}
