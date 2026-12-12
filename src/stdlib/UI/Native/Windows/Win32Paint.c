/* What the Win32 toolkit draws itself (fills, pictures and the symbols on
 * buttons), antialiased through a Direct2D render target bound to the
 * device context of the paint, the custom draw or the print in progress.
 * One drawing at a time, on the UI thread. */
#include "../Shim/ShimBuiltinNames.h"
#include "Win32ShimPrivate.h"
#include "Direct2DInterfaces.h"

static const GUID btrcWinPaintFactoryId = {0x06152247, 0x6f50, 0x465a, {0x92, 0x45, 0x11, 0x8b, 0xfd, 0x3b, 0x60, 0x07}};

static BtrcD2DFactory* btrcWinPaintFactory;
static BtrcD2DContextTarget* btrcWinPaintTarget;
static BtrcD2DStrokeStyle* btrcWinPaintRound;
static RECT btrcWinPaintArea;
static bool btrcWinPainting;

static bool btrcWinPaintReady(void) {
	if (btrcWinPaintTarget != NULL) { return true; }
	if (btrcWinPaintFactory == NULL && FAILED(D2D1CreateFactory(BTRC_D2D_FACTORY_SINGLE_THREADED, &btrcWinPaintFactoryId, NULL, (void**)&btrcWinPaintFactory))) {
		btrcWinPaintFactory = NULL;
		return false;
	}
	/* Premultiplied: where nothing is drawn the device context keeps what it had. */
	BtrcD2DTargetProperties properties = {BTRC_D2D_TARGET_DEFAULT, {BTRC_DXGI_FORMAT_B8G8R8A8_UNORM, BTRC_D2D_ALPHA_PREMULTIPLIED}, 96.0f, 96.0f, BTRC_D2D_TARGET_USAGE_NONE, BTRC_D2D_FEATURE_LEVEL_DEFAULT};
	if (FAILED(btrcWinPaintFactory->lpVtbl->CreateDCRenderTarget(btrcWinPaintFactory, &properties, &btrcWinPaintTarget))) {
		btrcWinPaintTarget = NULL;
		return false;
	}
	BtrcD2DStrokeProperties round = {BTRC_D2D_CAP_ROUND, BTRC_D2D_CAP_ROUND, BTRC_D2D_CAP_ROUND, BTRC_D2D_JOIN_ROUND, 10.0f, BTRC_D2D_DASH_SOLID, 0.0f};
	if (FAILED(btrcWinPaintFactory->lpVtbl->CreateStrokeStyle(btrcWinPaintFactory, &round, NULL, 0u, &btrcWinPaintRound))) { btrcWinPaintRound = NULL; }
	return true;
}

static BtrcD2DColor btrcWinPaintColour(COLORREF colour, int alpha) {
	BtrcD2DColor result = {(FLOAT)GetRValue(colour) / 255.0f, (FLOAT)GetGValue(colour) / 255.0f, (FLOAT)GetBValue(colour) / 255.0f, (FLOAT)(alpha < 0 ? 0 : alpha > 255 ? 255 : alpha) / 255.0f};
	return result;
}

static BtrcD2DBrush* btrcWinPaintBrush(COLORREF colour, int alpha) {
	BtrcD2DColor value = btrcWinPaintColour(colour, alpha);
	BtrcD2DBrush* brush = NULL;
	if (FAILED(btrcWinPaintTarget->lpVtbl->CreateSolidColorBrush(btrcWinPaintTarget, &value, NULL, &brush))) { return NULL; }
	return brush;
}

static void btrcWinPaintRelease(BtrcD2DBrush* brush) {
	if (brush != NULL) { ((IUnknown*)(void*)brush)->lpVtbl->Release((IUnknown*)(void*)brush); }
}

bool btrcWinPaintBegin(HDC drawing, const RECT* area, bool opaque, COLORREF background) {
	if (btrcWinPainting || drawing == NULL || area == NULL || area->right <= area->left || area->bottom <= area->top || !btrcWinPaintReady()) { return false; }
	if (FAILED(btrcWinPaintTarget->lpVtbl->BindDC(btrcWinPaintTarget, drawing, area))) { return false; }
	btrcWinPaintArea = *area;
	btrcWinPainting = true;
	btrcWinPaintTarget->lpVtbl->BeginDraw(btrcWinPaintTarget);
	BtrcD2DColor clear = opaque ? btrcWinPaintColour(background, 255) : btrcWinPaintColour(RGB(0, 0, 0), 0);
	btrcWinPaintTarget->lpVtbl->Clear(btrcWinPaintTarget, &clear);
	return true;
}

/* Device pixels of the context to the target's, which starts at the area. */
static BtrcD2DPoint btrcWinPaintAt(double x, double y) {
	BtrcD2DPoint point = {(FLOAT)(x - (double)btrcWinPaintArea.left), (FLOAT)(y - (double)btrcWinPaintArea.top)};
	return point;
}

void btrcWinPaintRectangle(double x, double y, double width, double height, double radius, COLORREF colour, int alpha, double stroke) {
	if (!btrcWinPainting || width <= 0.0 || height <= 0.0) { return; }
	BtrcD2DBrush* brush = btrcWinPaintBrush(colour, alpha);
	if (brush == NULL) { return; }
	BtrcD2DPoint origin = btrcWinPaintAt(x, y);
	/* A stroke is centred on the edge: inset by half so it stays inside. */
	FLOAT inset = stroke > 0.0 ? (FLOAT)(stroke / 2.0) : 0.0f;
	BtrcD2DRoundedRect shape = {{origin.x + inset, origin.y + inset, origin.x + (FLOAT)width - inset, origin.y + (FLOAT)height - inset}, (FLOAT)radius, (FLOAT)radius};
	if (stroke > 0.0) { btrcWinPaintTarget->lpVtbl->DrawRoundedRectangle(btrcWinPaintTarget, &shape, brush, (FLOAT)stroke, NULL); }
	else if (radius > 0.0) { btrcWinPaintTarget->lpVtbl->FillRoundedRectangle(btrcWinPaintTarget, &shape, brush); }
	else { btrcWinPaintTarget->lpVtbl->FillRectangle(btrcWinPaintTarget, &shape.rect, brush); }
	btrcWinPaintRelease(brush);
}

void btrcWinPaintLine(double x0, double y0, double x1, double y1, double width, COLORREF colour) {
	if (!btrcWinPainting) { return; }
	BtrcD2DBrush* brush = btrcWinPaintBrush(colour, 255);
	if (brush == NULL) { return; }
	btrcWinPaintTarget->lpVtbl->DrawLine(btrcWinPaintTarget, btrcWinPaintAt(x0, y0), btrcWinPaintAt(x1, y1), brush, (FLOAT)(width < 1.0 ? 1.0 : width), btrcWinPaintRound);
	btrcWinPaintRelease(brush);
}

void btrcWinPaintTriangle(double x0, double y0, double x1, double y1, double x2, double y2, COLORREF colour) {
	if (!btrcWinPainting) { return; }
	BtrcD2DPathGeometry* path = NULL;
	BtrcD2DGeometrySink* sink = NULL;
	if (FAILED(btrcWinPaintFactory->lpVtbl->CreatePathGeometry(btrcWinPaintFactory, &path))) { return; }
	if (SUCCEEDED(path->lpVtbl->Open(path, &sink))) {
		sink->lpVtbl->SetFillMode(sink, BTRC_D2D_FILL_WINDING);
		sink->lpVtbl->BeginFigure(sink, btrcWinPaintAt(x0, y0), BTRC_D2D_FIGURE_BEGIN_FILLED);
		sink->lpVtbl->AddLine(sink, btrcWinPaintAt(x1, y1));
		sink->lpVtbl->AddLine(sink, btrcWinPaintAt(x2, y2));
		sink->lpVtbl->EndFigure(sink, BTRC_D2D_FIGURE_END_CLOSED);
		HRESULT closed = sink->lpVtbl->Close(sink);
		sink->lpVtbl->Release(sink);
		BtrcD2DBrush* brush = SUCCEEDED(closed) ? btrcWinPaintBrush(colour, 255) : NULL;
		if (brush != NULL) {
			btrcWinPaintTarget->lpVtbl->FillGeometry(btrcWinPaintTarget, (BtrcD2DGeometry*)(void*)path, brush, NULL);
			btrcWinPaintRelease(brush);
		}
	}
	path->lpVtbl->Release(path);
}

void btrcWinPaintCircle(double centerX, double centerY, double radius, COLORREF colour, double stroke) {
	if (!btrcWinPainting || radius <= 0.0) { return; }
	BtrcD2DBrush* brush = btrcWinPaintBrush(colour, 255);
	if (brush == NULL) { return; }
	BtrcD2DEllipse shape = {btrcWinPaintAt(centerX, centerY), (FLOAT)radius, (FLOAT)radius};
	if (stroke > 0.0) { btrcWinPaintTarget->lpVtbl->DrawEllipse(btrcWinPaintTarget, &shape, brush, (FLOAT)stroke, NULL); }
	else { btrcWinPaintTarget->lpVtbl->FillEllipse(btrcWinPaintTarget, &shape, brush); }
	btrcWinPaintRelease(brush);
}

void btrcWinPaintPicture(const unsigned char* rgba, int width, int height, const RECT* into) {
	if (!btrcWinPainting || rgba == NULL || width <= 0 || height <= 0 || into == NULL || into->right <= into->left) { return; }
	size_t count = (size_t)width * (size_t)height;
	unsigned char* rows = malloc(count * 4u);
	if (rows == NULL) { return; }
	/* Direct2D takes premultiplied BGRA. */
	for (size_t index = 0; index < count; index++) {
		const unsigned char* pixel = rgba + index * 4u;
		unsigned int alpha = pixel[3];
		rows[index * 4u] = (unsigned char)((pixel[2] * alpha + 127u) / 255u);
		rows[index * 4u + 1u] = (unsigned char)((pixel[1] * alpha + 127u) / 255u);
		rows[index * 4u + 2u] = (unsigned char)((pixel[0] * alpha + 127u) / 255u);
		rows[index * 4u + 3u] = (unsigned char)alpha;
	}
	BtrcD2DSize size = {(UINT32)width, (UINT32)height};
	BtrcD2DBitmapProperties properties = {{BTRC_DXGI_FORMAT_B8G8R8A8_UNORM, BTRC_D2D_ALPHA_PREMULTIPLIED}, 96.0f, 96.0f};
	BtrcD2DBitmap* bitmap = NULL;
	if (SUCCEEDED(btrcWinPaintTarget->lpVtbl->CreateBitmap(btrcWinPaintTarget, size, rows, (UINT32)width * 4u, &properties, &bitmap))) {
		BtrcD2DPoint corner = btrcWinPaintAt((double)into->left, (double)into->top);
		BtrcD2DRect target = {corner.x, corner.y, corner.x + (FLOAT)(into->right - into->left), corner.y + (FLOAT)(into->bottom - into->top)};
		btrcWinPaintTarget->lpVtbl->DrawBitmap(btrcWinPaintTarget, bitmap, &target, 1.0f, BTRC_D2D_BITMAP_LINEAR, NULL);
		((IUnknown*)(void*)bitmap)->lpVtbl->Release((IUnknown*)(void*)bitmap);
	}
	free(rows);
}

void btrcWinPaintEnd(void) {
	if (!btrcWinPainting) { return; }
	btrcWinPainting = false;
	/* A lost target is made again for the next drawing. */
	if (FAILED(btrcWinPaintTarget->lpVtbl->EndDraw(btrcWinPaintTarget, NULL, NULL))) {
		btrcWinPaintTarget->lpVtbl->Release(btrcWinPaintTarget);
		btrcWinPaintTarget = NULL;
	}
}
