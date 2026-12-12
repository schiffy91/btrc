/* The Win32 shim's canvas control; ../Shim/Canvas2D.h is the contract.
 *
 * The control keeps one checked drawing and replays it with Direct2D and
 * DirectWrite whenever Windows asks for its pixels: after a new drawing, a
 * resize, a change of DPI or the loss of the graphics device. On screen it
 * draws into a window render target; for a print into another device
 * context (a capture) it draws the same list into that context.
 *
 * Drawing units are points: the render target's DPI is 96 times the
 * window's scale. A child window cannot show what lies behind it, so the
 * control starts each paint from the window's background colour, as the
 * picture control does. */
#include "../Shim/ShimBuiltinNames.h"
#include "Win32ShimPrivate.h"
#include "../Shim/Canvas2D.h"
#include "../Canvas2DList.h"
#include "Direct2DInterfaces.h"

#include <float.h>

#ifndef WM_DPICHANGED_AFTERPARENT
#define WM_DPICHANGED_AFTERPARENT 0x02E3
#endif

/* The interface identifiers, held here so nothing depends on which import
 * library carries them. */
static const GUID btrcWinCanvasDrawingId = {0x06152247, 0x6f50, 0x465a, {0x92, 0x45, 0x11, 0x8b, 0xfd, 0x3b, 0x60, 0x07}};
static const GUID btrcWinCanvasWritingId = {0xb859ee5a, 0xd838, 0x4b5b, {0xa2, 0xe8, 0x1a, 0xdc, 0x7d, 0x93, 0xdb, 0x48}};

static BtrcD2DFactory* btrcWinCanvasDrawing;
static BtrcDWriteFactory* btrcWinCanvasWriting;
static BtrcD2DStrokeStyle* btrcWinCanvasRound;
static wchar_t btrcWinCanvasFace[LF_FACESIZE];
static wchar_t btrcWinCanvasLocale[LOCALE_NAME_MAX_LENGTH];

static const BtrcD2DMatrix btrcWinCanvasIdentity = {.m11 = 1.0f, .m12 = 0.0f, .m21 = 0.0f, .m22 = 1.0f, .dx = 0.0f, .dy = 0.0f};

/* Somewhere to draw, and the list's images as that place holds them. A
 * bitmap belongs to the render target that made it. */
typedef struct BtrcWinCanvasTarget {
	BtrcD2DRenderTarget* target;
	BtrcD2DBitmap* bitmaps[BTRC_CANVAS_IMAGE_LIMIT];
} BtrcWinCanvasTarget;

typedef struct BtrcWinCanvas {
	HWND handle;
	BtrcCanvasList list;
	/* The window's render target, made at the first paint and again after
	 * the device is lost, with the size and scale it was last given. */
	BtrcD2DWindowTarget* window;
	BtrcWinCanvasTarget screen;
	UINT width;
	UINT height;
	double scale;
} BtrcWinCanvas;

typedef struct BtrcWinCanvasSaved {
	BtrcD2DMatrix matrix;
	int clips;
} BtrcWinCanvasSaved;

/* One replay. A clip is a layer masked by its outline, or an axis-aligned
 * clip (a null layer) for a rectangle under a transform that keeps it one.
 * A clip that cannot be made, and a clip to nothing, hide everything until
 * the restore that drops them: `hidden` counts them and what follows. */
typedef struct BtrcWinCanvasPainting {
	BtrcWinCanvasTarget* place;
	BtrcD2DRenderTarget* target;
	BtrcD2DMatrix matrix;
	BtrcWinCanvasSaved saved[BTRC_CANVAS_SAVE_LIMIT];
	int savedCount;
	BtrcD2DLayer** clips;
	int clipCount;
	int clipCapacity;
	int hidden;
	BtrcD2DBrush* fill;
	BtrcD2DBrush* stroke;
	FLOAT strokeWidth;
} BtrcWinCanvasPainting;

static void btrcWinCanvasDrop(void* object) {
	if (object != NULL) { ((IUnknown*)object)->lpVtbl->Release((IUnknown*)object); }
}

static BtrcD2DPoint btrcWinCanvasPoint(double x, double y) {
	BtrcD2DPoint point = {(FLOAT)x, (FLOAT)y};
	return point;
}

static BtrcD2DColor btrcWinCanvasColour(double red, double green, double blue, double alpha) {
	BtrcD2DColor colour = {(FLOAT)(red / 255.0), (FLOAT)(green / 255.0), (FLOAT)(blue / 255.0), (FLOAT)(alpha / 255.0)};
	return colour;
}

/* The outline of a path's steps, or null for a path with no segments. A
 * figure begins at its first segment, so a move with nothing after it draws
 * nothing, and a segment after a close starts again from the figure's start. */
static BtrcD2DGeometry* btrcWinCanvasPath(const double* steps, int count) {
	BtrcD2DPathGeometry* path = NULL;
	BtrcD2DGeometrySink* sink = NULL;
	if (FAILED(btrcWinCanvasDrawing->lpVtbl->CreatePathGeometry(btrcWinCanvasDrawing, &path))) { return NULL; }
	if (FAILED(path->lpVtbl->Open(path, &sink))) { btrcWinCanvasDrop(path); return NULL; }
	sink->lpVtbl->SetFillMode(sink, BTRC_D2D_FILL_WINDING);
	BtrcD2DPoint start = {0.0f, 0.0f};
	BtrcD2DPoint current = start;
	bool open = false;
	bool drawn = false;
	for (int at = 0; at < count;) {
		int code = (int)steps[at];
		if (code == BTRC_CANVAS_MOVE) {
			if (open) { sink->lpVtbl->EndFigure(sink, BTRC_D2D_FIGURE_END_OPEN); open = false; }
			start = current = btrcWinCanvasPoint(steps[at + 1], steps[at + 2]);
			at += 3;
			continue;
		}
		if (code == BTRC_CANVAS_CLOSE) {
			if (open) { sink->lpVtbl->EndFigure(sink, BTRC_D2D_FIGURE_END_CLOSED); open = false; }
			current = start;
			at += 1;
			continue;
		}
		if (!open) { sink->lpVtbl->BeginFigure(sink, current, BTRC_D2D_FIGURE_BEGIN_FILLED); open = true; drawn = true; }
		if (code == BTRC_CANVAS_LINE) {
			current = btrcWinCanvasPoint(steps[at + 1], steps[at + 2]);
			sink->lpVtbl->AddLine(sink, current);
			at += 3;
		} else if (code == BTRC_CANVAS_QUAD) {
			BtrcD2DQuadratic curve = {btrcWinCanvasPoint(steps[at + 1], steps[at + 2]), btrcWinCanvasPoint(steps[at + 3], steps[at + 4])};
			sink->lpVtbl->AddQuadraticBezier(sink, &curve);
			current = curve.point2;
			at += 5;
		} else {
			BtrcD2DBezier curve = {btrcWinCanvasPoint(steps[at + 1], steps[at + 2]), btrcWinCanvasPoint(steps[at + 3], steps[at + 4]), btrcWinCanvasPoint(steps[at + 5], steps[at + 6])};
			sink->lpVtbl->AddBezier(sink, &curve);
			current = curve.point3;
			at += 7;
		}
	}
	if (open) { sink->lpVtbl->EndFigure(sink, BTRC_D2D_FIGURE_END_OPEN); }
	HRESULT closed = sink->lpVtbl->Close(sink);
	btrcWinCanvasDrop(sink);
	if (FAILED(closed) || !drawn) { btrcWinCanvasDrop(path); return NULL; }
	return (BtrcD2DGeometry*)path;
}

/* A shape's outline in the drawing's own coordinates, or null when it has none. */
static BtrcD2DGeometry* btrcWinCanvasOutline(const BtrcCanvasShape* shape) {
	if (shape->kind == BTRC_CANVAS_PATH) { return btrcWinCanvasPath(shape->steps, shape->stepCount); }
	BtrcD2DRect box = {(FLOAT)shape->x, (FLOAT)shape->y, (FLOAT)(shape->x + shape->width), (FLOAT)(shape->y + shape->height)};
	if (shape->kind == BTRC_CANVAS_ROUNDED_RECT) {
		BtrcD2DRoundedRect rounded = {box, (FLOAT)shape->radius, (FLOAT)shape->radius};
		BtrcD2DGeometry* outline = NULL;
		if (FAILED(btrcWinCanvasDrawing->lpVtbl->CreateRoundedRectangleGeometry(btrcWinCanvasDrawing, &rounded, &outline))) { return NULL; }
		return (BtrcD2DGeometry*)outline;
	}
	BtrcD2DGeometry* outline = NULL;
	if (FAILED(btrcWinCanvasDrawing->lpVtbl->CreateRectangleGeometry(btrcWinCanvasDrawing, &box, &outline))) { return NULL; }
	return (BtrcD2DGeometry*)outline;
}

static void btrcWinCanvasPop(BtrcWinCanvasPainting* painting) {
	if (painting->hidden > 0) { painting->hidden--; return; }
	BtrcD2DLayer* layer = painting->clips[--painting->clipCount];
	if (layer == NULL) { painting->target->lpVtbl->PopAxisAlignedClip(painting->target); return; }
	painting->target->lpVtbl->PopLayer(painting->target);
	btrcWinCanvasDrop(layer);
}

static void btrcWinCanvasSave(void* context) {
	BtrcWinCanvasPainting* painting = context;
	/* The list is checked: it never nests more saves than there is room for. */
	BtrcWinCanvasSaved* saved = &painting->saved[painting->savedCount++];
	saved->matrix = painting->matrix;
	saved->clips = painting->clipCount + painting->hidden;
}

static void btrcWinCanvasRestore(void* context) {
	BtrcWinCanvasPainting* painting = context;
	BtrcWinCanvasSaved* saved = &painting->saved[--painting->savedCount];
	while (painting->clipCount + painting->hidden > saved->clips) { btrcWinCanvasPop(painting); }
	painting->matrix = saved->matrix;
	painting->target->lpVtbl->SetTransform(painting->target, &painting->matrix);
}

/* Direct2D multiplies a row vector: the new transform applies first, then the one in force. */
static void btrcWinCanvasTransform(void* context, const double m[6]) {
	BtrcWinCanvasPainting* painting = context;
	BtrcD2DMatrix now = painting->matrix;
	BtrcD2DMatrix next;
	next.m11 = (FLOAT)(m[0] * now.m11 + m[1] * now.m21);
	next.m12 = (FLOAT)(m[0] * now.m12 + m[1] * now.m22);
	next.m21 = (FLOAT)(m[2] * now.m11 + m[3] * now.m21);
	next.m22 = (FLOAT)(m[2] * now.m12 + m[3] * now.m22);
	next.dx = (FLOAT)(m[4] * now.m11 + m[5] * now.m21 + now.dx);
	next.dy = (FLOAT)(m[4] * now.m12 + m[5] * now.m22 + now.dy);
	painting->matrix = next;
	painting->target->lpVtbl->SetTransform(painting->target, &painting->matrix);
}

static bool btrcWinCanvasRoomForClip(BtrcWinCanvasPainting* painting) {
	if (painting->clipCount < painting->clipCapacity) { return true; }
	int capacity = painting->clipCapacity == 0 ? 16 : painting->clipCapacity * 2;
	BtrcD2DLayer** grown = realloc(painting->clips, (size_t)capacity * sizeof *grown);
	if (grown == NULL) { return false; }
	painting->clips = grown;
	painting->clipCapacity = capacity;
	return true;
}

static void btrcWinCanvasClip(void* context, const BtrcCanvasShape* shape) {
	BtrcWinCanvasPainting* painting = context;
	BtrcD2DRenderTarget* target = painting->target;
	if (painting->hidden > 0 || !btrcWinCanvasRoomForClip(painting)) { painting->hidden++; return; }
	if (shape->kind == BTRC_CANVAS_RECT && painting->matrix.m12 == 0.0f && painting->matrix.m21 == 0.0f) {
		BtrcD2DRect box = {(FLOAT)shape->x, (FLOAT)shape->y, (FLOAT)(shape->x + shape->width), (FLOAT)(shape->y + shape->height)};
		target->lpVtbl->PushAxisAlignedClip(target, &box, BTRC_D2D_ANTIALIAS_PER_PRIMITIVE);
		painting->clips[painting->clipCount++] = NULL;
		return;
	}
	/* The mask goes in already transformed, with no transform in force, so
	 * the layer does not depend on how Direct2D reads a mask under one. */
	BtrcD2DGeometry* outline = btrcWinCanvasOutline(shape);
	BtrcD2DGeometry* placed = NULL;
	BtrcD2DLayer* layer = NULL;
	if (outline != NULL
		&& SUCCEEDED(btrcWinCanvasDrawing->lpVtbl->CreateTransformedGeometry(btrcWinCanvasDrawing, outline, &painting->matrix, &placed))
		&& SUCCEEDED(target->lpVtbl->CreateLayer(target, NULL, &layer))) {
		BtrcD2DLayerParameters parameters;
		memset(&parameters, 0, sizeof parameters);
		parameters.contentBounds = (BtrcD2DRect){-FLT_MAX, -FLT_MAX, FLT_MAX, FLT_MAX};
		parameters.geometricMask = (BtrcD2DGeometry*)placed;
		parameters.maskAntialiasMode = BTRC_D2D_ANTIALIAS_PER_PRIMITIVE;
		parameters.maskTransform = btrcWinCanvasIdentity;
		parameters.opacity = 1.0f;
		parameters.layerOptions = BTRC_D2D_LAYER_NONE;
		target->lpVtbl->SetTransform(target, &btrcWinCanvasIdentity);
		target->lpVtbl->PushLayer(target, &parameters, layer);
		target->lpVtbl->SetTransform(target, &painting->matrix);
		painting->clips[painting->clipCount++] = layer;
	} else {
		painting->hidden++;
	}
	btrcWinCanvasDrop(placed);
	btrcWinCanvasDrop(outline);
}

static void btrcWinCanvasFillColor(void* context, const double rgba[4]) {
	BtrcWinCanvasPainting* painting = context;
	btrcWinCanvasDrop(painting->fill);
	painting->fill = NULL;
	BtrcD2DColor colour = btrcWinCanvasColour(rgba[0], rgba[1], rgba[2], rgba[3]);
	BtrcD2DBrush* brush = NULL;
	if (SUCCEEDED(painting->target->lpVtbl->CreateSolidColorBrush(painting->target, &colour, NULL, &brush))) { painting->fill = (BtrcD2DBrush*)brush; }
}

/* The stops as Direct2D holds them: blended in sRGB, the end colours carried on past the ends. */
static BtrcD2DStops* btrcWinCanvasStops(BtrcWinCanvasPainting* painting, const BtrcCanvasStop* stops, int count) {
	BtrcD2DGradientStop converted[BTRC_CANVAS_STOP_LIMIT];
	for (int index = 0; index < count; index++) {
		converted[index].position = (FLOAT)stops[index].offset;
		converted[index].color = btrcWinCanvasColour(stops[index].red, stops[index].green, stops[index].blue, stops[index].alpha);
	}
	BtrcD2DStops* collection = NULL;
	if (FAILED(painting->target->lpVtbl->CreateGradientStopCollection(painting->target, converted, (UINT)count, BTRC_D2D_GAMMA_2_2, BTRC_D2D_EXTEND_CLAMP, &collection))) { return NULL; }
	return collection;
}

static void btrcWinCanvasFillLinear(void* context, const double line[4], const BtrcCanvasStop* stops, int count) {
	BtrcWinCanvasPainting* painting = context;
	btrcWinCanvasDrop(painting->fill);
	painting->fill = NULL;
	BtrcD2DStops* collection = btrcWinCanvasStops(painting, stops, count);
	if (collection == NULL) { return; }
	BtrcD2DLinearProperties along = {btrcWinCanvasPoint(line[0], line[1]), btrcWinCanvasPoint(line[2], line[3])};
	BtrcD2DBrush* brush = NULL;
	if (SUCCEEDED(painting->target->lpVtbl->CreateLinearGradientBrush(painting->target, &along, NULL, collection, &brush))) { painting->fill = (BtrcD2DBrush*)brush; }
	btrcWinCanvasDrop(collection);
}

static void btrcWinCanvasFillRadial(void* context, const double circle[3], const BtrcCanvasStop* stops, int count) {
	BtrcWinCanvasPainting* painting = context;
	btrcWinCanvasDrop(painting->fill);
	painting->fill = NULL;
	BtrcD2DStops* collection = btrcWinCanvasStops(painting, stops, count);
	if (collection == NULL) { return; }
	BtrcD2DRadialProperties around = {btrcWinCanvasPoint(circle[0], circle[1]), btrcWinCanvasPoint(0.0, 0.0), (FLOAT)circle[2], (FLOAT)circle[2]};
	BtrcD2DBrush* brush = NULL;
	if (SUCCEEDED(painting->target->lpVtbl->CreateRadialGradientBrush(painting->target, &around, NULL, collection, &brush))) { painting->fill = (BtrcD2DBrush*)brush; }
	btrcWinCanvasDrop(collection);
}

static void btrcWinCanvasStrokeColor(void* context, const double rgba[4]) {
	BtrcWinCanvasPainting* painting = context;
	btrcWinCanvasDrop(painting->stroke);
	painting->stroke = NULL;
	BtrcD2DColor colour = btrcWinCanvasColour(rgba[0], rgba[1], rgba[2], rgba[3]);
	if (FAILED(painting->target->lpVtbl->CreateSolidColorBrush(painting->target, &colour, NULL, &painting->stroke))) { painting->stroke = NULL; }
}

static void btrcWinCanvasStrokeWidth(void* context, double width) { ((BtrcWinCanvasPainting*)context)->strokeWidth = (FLOAT)width; }

static void btrcWinCanvasFill(void* context, const BtrcCanvasShape* shape) {
	BtrcWinCanvasPainting* painting = context;
	if (painting->hidden > 0 || painting->fill == NULL) { return; }
	BtrcD2DGeometry* outline = btrcWinCanvasOutline(shape);
	if (outline == NULL) { return; }
	painting->target->lpVtbl->FillGeometry(painting->target, outline, painting->fill, NULL);
	btrcWinCanvasDrop(outline);
}

static void btrcWinCanvasStroke(void* context, const BtrcCanvasShape* shape) {
	BtrcWinCanvasPainting* painting = context;
	if (painting->hidden > 0 || painting->stroke == NULL) { return; }
	BtrcD2DGeometry* outline = btrcWinCanvasOutline(shape);
	if (outline == NULL) { return; }
	painting->target->lpVtbl->DrawGeometry(painting->target, outline, (BtrcD2DBrush*)painting->stroke, painting->strokeWidth, btrcWinCanvasRound);
	btrcWinCanvasDrop(outline);
}

/* One unwrapped line in the system's interface font. A layout's first line
 * starts at the layout's top, with its baseline one ascent below. */
static void btrcWinCanvasText(void* context, const char* utf8, double x, double y, double size, int weight) {
	BtrcWinCanvasPainting* painting = context;
	if (painting->hidden > 0 || painting->fill == NULL) { return; }
	wchar_t* wide = btrcWinWide(utf8);
	if (wide == NULL) { return; }
	BtrcDWriteTextFormat* format = NULL;
	BtrcDWriteTextLayout* layout = NULL;
	if (SUCCEEDED(btrcWinCanvasWriting->lpVtbl->CreateTextFormat(btrcWinCanvasWriting, btrcWinCanvasFace, NULL, weight, BTRC_DWRITE_STYLE_NORMAL, BTRC_DWRITE_STRETCH_NORMAL, (FLOAT)size, btrcWinCanvasLocale, &format))
		&& SUCCEEDED(format->lpVtbl->SetWordWrapping(format, BTRC_DWRITE_NO_WRAP))
		&& SUCCEEDED(btrcWinCanvasWriting->lpVtbl->CreateTextLayout(btrcWinCanvasWriting, wide, (UINT32)wcslen(wide), format, 1.0e6f, 1.0e6f, &layout))) {
		painting->target->lpVtbl->DrawTextLayout(painting->target, btrcWinCanvasPoint(x, y), layout, painting->fill, BTRC_D2D_DRAW_TEXT_NONE);
	}
	btrcWinCanvasDrop(layout);
	btrcWinCanvasDrop(format);
	free(wide);
}

/* Direct2D wants premultiplied BGRA rows. */
static BtrcD2DBitmap* btrcWinCanvasBitmap(BtrcD2DRenderTarget* target, const BtrcCanvasImage* image) {
	size_t count = (size_t)image->width * (size_t)image->height;
	unsigned char* rows = malloc(count * 4u);
	if (rows == NULL) { return NULL; }
	for (size_t index = 0; index < count; index++) {
		const unsigned char* pixel = image->pixels + index * 4u;
		unsigned int alpha = pixel[3];
		rows[index * 4u] = (unsigned char)((pixel[2] * alpha + 127u) / 255u);
		rows[index * 4u + 1u] = (unsigned char)((pixel[1] * alpha + 127u) / 255u);
		rows[index * 4u + 2u] = (unsigned char)((pixel[0] * alpha + 127u) / 255u);
		rows[index * 4u + 3u] = (unsigned char)alpha;
	}
	BtrcD2DSize size = {(UINT32)image->width, (UINT32)image->height};
	BtrcD2DBitmapProperties properties = {{BTRC_DXGI_FORMAT_B8G8R8A8_UNORM, BTRC_D2D_ALPHA_PREMULTIPLIED}, 96.0f, 96.0f};
	BtrcD2DBitmap* bitmap = NULL;
	if (FAILED(target->lpVtbl->CreateBitmap(target, size, rows, (UINT32)image->width * 4u, &properties, &bitmap))) { bitmap = NULL; }
	free(rows);
	return bitmap;
}

static void btrcWinCanvasImage(void* context, int index, const BtrcCanvasImage* image, double x, double y, double width, double height) {
	BtrcWinCanvasPainting* painting = context;
	if (painting->hidden > 0) { return; }
	BtrcD2DBitmap* bitmap = painting->place->bitmaps[index];
	if (bitmap == NULL) {
		bitmap = btrcWinCanvasBitmap(painting->target, image);
		if (bitmap == NULL) { return; }
		painting->place->bitmaps[index] = bitmap;
	}
	BtrcD2DRect box = {(FLOAT)x, (FLOAT)y, (FLOAT)(x + width), (FLOAT)(y + height)};
	painting->target->lpVtbl->DrawBitmap(painting->target, bitmap, &box, 1.0f, BTRC_D2D_BITMAP_LINEAR, NULL);
}

static void btrcWinCanvasForgetBitmaps(BtrcWinCanvasTarget* place) {
	for (int index = 0; index < BTRC_CANVAS_IMAGE_LIMIT; index++) {
		btrcWinCanvasDrop(place->bitmaps[index]);
		place->bitmaps[index] = NULL;
	}
}

/* Draw the list from the window's background colour up. False when the
 * target did not take the frame: the device is gone and the target with it. */
static bool btrcWinCanvasPaint(BtrcWinCanvas* canvas, BtrcWinCanvasTarget* place) {
	BtrcD2DRenderTarget* target = place->target;
	BtrcWinCanvasPainting painting;
	memset(&painting, 0, sizeof painting);
	painting.place = place;
	painting.target = target;
	painting.matrix = btrcWinCanvasIdentity;
	painting.strokeWidth = 1.0f;
	target->lpVtbl->BeginDraw(target);
	target->lpVtbl->SetTransform(target, &btrcWinCanvasIdentity);
	BtrcD2DColor under = btrcWinIsDark() ? btrcWinCanvasColour(30.0, 30.0, 33.0, 255.0) : btrcWinCanvasColour(238.0, 238.0, 240.0, 255.0);
	target->lpVtbl->Clear(target, &under);
	const double black[4] = {0.0, 0.0, 0.0, 255.0};
	btrcWinCanvasFillColor(&painting, black);
	btrcWinCanvasStrokeColor(&painting, black);
	BtrcCanvasPainter painter = {
		&painting, btrcWinCanvasSave, btrcWinCanvasRestore, btrcWinCanvasTransform, btrcWinCanvasClip,
		btrcWinCanvasFillColor, btrcWinCanvasFillLinear, btrcWinCanvasFillRadial, btrcWinCanvasStrokeColor, btrcWinCanvasStrokeWidth,
		btrcWinCanvasFill, btrcWinCanvasStroke, btrcWinCanvasText, btrcWinCanvasImage
	};
	btrcCanvasListReplay(&canvas->list, &painter);
	/* Clips set outside any save are still in force: every one ends with the frame. */
	while (painting.clipCount + painting.hidden > 0) { btrcWinCanvasPop(&painting); }
	free(painting.clips);
	btrcWinCanvasDrop(painting.fill);
	btrcWinCanvasDrop(painting.stroke);
	return SUCCEEDED(target->lpVtbl->EndDraw(target, NULL, NULL));
}

static void btrcWinCanvasForgetScreen(BtrcWinCanvas* canvas) {
	btrcWinCanvasForgetBitmaps(&canvas->screen);
	btrcWinCanvasDrop(canvas->window);
	canvas->window = NULL;
	canvas->screen.target = NULL;
}

static BtrcD2DTargetProperties btrcWinCanvasProperties(double scale) {
	BtrcD2DTargetProperties properties;
	memset(&properties, 0, sizeof properties);
	properties.type = BTRC_D2D_TARGET_DEFAULT;
	properties.pixelFormat.format = BTRC_DXGI_FORMAT_B8G8R8A8_UNORM;
	properties.pixelFormat.alphaMode = BTRC_D2D_ALPHA_IGNORE;
	properties.dpiX = (FLOAT)(96.0 * scale);
	properties.dpiY = (FLOAT)(96.0 * scale);
	properties.usage = BTRC_D2D_TARGET_USAGE_NONE;
	properties.minLevel = BTRC_D2D_FEATURE_LEVEL_DEFAULT;
	return properties;
}

/* The window's render target at the window's size and scale, made or resized as needed. */
static bool btrcWinCanvasScreen(BtrcWinCanvas* canvas) {
	RECT client;
	GetClientRect(canvas->handle, &client);
	BtrcD2DSize size = {client.right > 0 ? (UINT32)client.right : 1u, client.bottom > 0 ? (UINT32)client.bottom : 1u};
	double scale = btrcWinScale(canvas->handle);
	if (canvas->window == NULL) {
		BtrcD2DTargetProperties properties = btrcWinCanvasProperties(scale);
		BtrcD2DWindowProperties window = {canvas->handle, size, BTRC_D2D_PRESENT_NONE};
		if (FAILED(btrcWinCanvasDrawing->lpVtbl->CreateHwndRenderTarget(btrcWinCanvasDrawing, &properties, &window, &canvas->window))) { canvas->window = NULL; return false; }
		canvas->screen.target = (BtrcD2DRenderTarget*)canvas->window;
	} else if (size.width != canvas->width || size.height != canvas->height || scale != canvas->scale) {
		if (FAILED(canvas->window->lpVtbl->Resize(canvas->window, &size))) { btrcWinCanvasForgetScreen(canvas); return false; }
		canvas->screen.target->lpVtbl->SetDpi(canvas->screen.target, (FLOAT)(96.0 * scale), (FLOAT)(96.0 * scale));
	}
	canvas->width = size.width;
	canvas->height = size.height;
	canvas->scale = scale;
	return true;
}

/* A paint to the screen. A lost device takes the target with it: make it
 * again and draw once more, so one paint message is enough to recover. */
static bool btrcWinCanvasShow(BtrcWinCanvas* canvas) {
	for (int attempt = 0; attempt < 2; attempt++) {
		if (!btrcWinCanvasScreen(canvas)) { return false; }
		if (btrcWinCanvasPaint(canvas, &canvas->screen)) { return true; }
		btrcWinCanvasForgetScreen(canvas);
	}
	return false;
}

/* A paint into a device context that is not the window's: a print or a capture. */
static bool btrcWinCanvasPrint(BtrcWinCanvas* canvas, HDC drawing) {
	RECT client;
	GetClientRect(canvas->handle, &client);
	if (client.right <= 0 || client.bottom <= 0) { return true; }
	BtrcD2DTargetProperties properties = btrcWinCanvasProperties(btrcWinScale(canvas->handle));
	BtrcD2DContextTarget* context = NULL;
	if (FAILED(btrcWinCanvasDrawing->lpVtbl->CreateDCRenderTarget(btrcWinCanvasDrawing, &properties, &context))) { return false; }
	bool drawn = false;
	if (SUCCEEDED(context->lpVtbl->BindDC(context, drawing, &client))) {
		BtrcWinCanvasTarget place;
		memset(&place, 0, sizeof place);
		place.target = (BtrcD2DRenderTarget*)context;
		drawn = btrcWinCanvasPaint(canvas, &place);
		btrcWinCanvasForgetBitmaps(&place);
	}
	btrcWinCanvasDrop(context);
	return drawn;
}

/* The canvas takes no input: what falls on it falls on what is under it. */
static LRESULT CALLBACK btrcWinCanvasProcedure(HWND handle, UINT message, WPARAM wide, LPARAM value) {
	BtrcWinCanvas* canvas = (BtrcWinCanvas*)GetWindowLongPtrW(handle, GWLP_USERDATA);
	switch (message) {
	case WM_NCHITTEST: return HTTRANSPARENT;
	case WM_ERASEBKGND: return 1;
	case WM_SIZE:
	case WM_DPICHANGED_AFTERPARENT:
	case WM_DISPLAYCHANGE:
		InvalidateRect(handle, NULL, FALSE);
		return DefWindowProcW(handle, message, wide, value);
	case WM_PAINT: {
		PAINTSTRUCT paint;
		HDC drawing = BeginPaint(handle, &paint);
		if (canvas != NULL && !btrcWinCanvasShow(canvas)) {
			FillRect(drawing, &paint.rcPaint, btrcWinBackgroundBrush());
			btrcWinFail("the canvas cannot draw with Direct2D");
		}
		EndPaint(handle, &paint);
		return 0;
	}
	case WM_PRINTCLIENT:
		if (canvas != NULL && !btrcWinCanvasPrint(canvas, (HDC)wide)) { btrcWinFail("the canvas cannot draw with Direct2D"); }
		return 0;
	default: return DefWindowProcW(handle, message, wide, value);
	}
}

/* The window class, the two factories and the round stroke style, made once. */
static bool btrcWinCanvasReady(void) {
	static bool registered;
	if (!registered) {
		WNDCLASSEXW class;
		memset(&class, 0, sizeof class);
		class.cbSize = sizeof class;
		class.style = CS_HREDRAW | CS_VREDRAW;
		class.lpfnWndProc = btrcWinCanvasProcedure;
		class.hInstance = btrcWinModule();
		class.lpszClassName = L"BtrcShimCanvas";
		if (!RegisterClassExW(&class)) { btrcWinFail("the canvas's window class cannot be registered"); return false; }
		registered = true;
	}
	if (btrcWinCanvasDrawing == NULL && FAILED(D2D1CreateFactory(BTRC_D2D_FACTORY_SINGLE_THREADED, &btrcWinCanvasDrawingId, NULL, (void**)&btrcWinCanvasDrawing))) {
		btrcWinCanvasDrawing = NULL;
		btrcWinFail("Direct2D is unavailable");
		return false;
	}
	if (btrcWinCanvasWriting == NULL && FAILED(DWriteCreateFactory(BTRC_DWRITE_FACTORY_SHARED, &btrcWinCanvasWritingId, (IUnknown**)&btrcWinCanvasWriting))) {
		btrcWinCanvasWriting = NULL;
		btrcWinFail("DirectWrite is unavailable");
		return false;
	}
	if (btrcWinCanvasRound == NULL) {
		BtrcD2DStrokeProperties round = {BTRC_D2D_CAP_ROUND, BTRC_D2D_CAP_ROUND, BTRC_D2D_CAP_ROUND, BTRC_D2D_JOIN_ROUND, 10.0f, BTRC_D2D_DASH_SOLID, 0.0f};
		if (FAILED(btrcWinCanvasDrawing->lpVtbl->CreateStrokeStyle(btrcWinCanvasDrawing, &round, NULL, 0u, &btrcWinCanvasRound))) {
			btrcWinCanvasRound = NULL;
			btrcWinFail("Direct2D cannot make a stroke style");
			return false;
		}
	}
	if (btrcWinCanvasFace[0] == L'\0') {
		NONCLIENTMETRICSW metrics;
		memset(&metrics, 0, sizeof metrics);
		metrics.cbSize = sizeof metrics;
		bool known = SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof metrics, &metrics, 0u) && metrics.lfMessageFont.lfFaceName[0] != L'\0';
		lstrcpynW(btrcWinCanvasFace, known ? metrics.lfMessageFont.lfFaceName : L"Segoe UI", LF_FACESIZE);
		if (GetUserDefaultLocaleName(btrcWinCanvasLocale, LOCALE_NAME_MAX_LENGTH) == 0) { lstrcpynW(btrcWinCanvasLocale, L"en-us", LOCALE_NAME_MAX_LENGTH); }
	}
	return true;
}

static void btrcWinCanvasFree(void* data) {
	BtrcWinCanvas* canvas = data;
	SetWindowLongPtrW(canvas->handle, GWLP_USERDATA, 0);
	btrcWinCanvasForgetScreen(canvas);
	btrcCanvasListReset(&canvas->list);
	free(canvas);
}

static BtrcWinCanvas* btrcWinCanvasOf(BtrcShimControl* control) { return btrcWinControlExtension(control); }

BtrcShimControl* btrcShimCanvasCreate(unsigned int id) {
	if (!btrcWinCanvasReady()) { return NULL; }
	BtrcWinCanvas* canvas = calloc(1, sizeof *canvas);
	if (canvas == NULL) { return NULL; }
	BtrcShimControl* control = btrcWinControlHost(id, L"BtrcShimCanvas", canvas, btrcWinCanvasFree);
	if (control == NULL) { free(canvas); return NULL; }
	canvas->handle = btrcWinControlHandle(control);
	SetWindowLongPtrW(canvas->handle, GWLP_USERDATA, (LONG_PTR)canvas);
	return control;
}

void btrcShimCanvasBegin(BtrcShimControl* control) {
	BtrcWinCanvas* canvas = btrcWinCanvasOf(control);
	/* The bitmaps were made from the last drawing's images, by index. */
	btrcWinCanvasForgetBitmaps(&canvas->screen);
	btrcCanvasListReset(&canvas->list);
}

void btrcShimCanvasNumber(BtrcShimControl* control, double value) { btrcCanvasListNumber(&btrcWinCanvasOf(control)->list, value); }

void btrcShimCanvasImage(BtrcShimControl* control, const unsigned char* rgba, int width, int height) { btrcCanvasListImage(&btrcWinCanvasOf(control)->list, rgba, width, height); }

bool btrcShimCanvasEnd(BtrcShimControl* control) {
	BtrcWinCanvas* canvas = btrcWinCanvasOf(control);
	bool accepted = btrcCanvasListCheck(&canvas->list);
	InvalidateRect(canvas->handle, NULL, FALSE);
	return accepted;
}
