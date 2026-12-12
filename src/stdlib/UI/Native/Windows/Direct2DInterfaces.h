/* The Direct2D and DirectWrite COM ABI of the canvas control and of what
 * the Win32 toolkit draws itself (Win32Paint.c). Microsoft's own
 * d2d1.h and dwrite.h declare these interfaces for C++ only in current
 * SDKs, so the subset the canvas calls is declared here once for every
 * Windows toolchain. Methods outside the subset occupy function-pointer
 * slots. The canvas ABI test checks every position, size and constant
 * against the cross-toolchain's d2d1.h and dwrite.h on x64 and ARM64. */
#ifndef BTRC_DIRECT2D_INTERFACES_H
#define BTRC_DIRECT2D_INTERFACES_H

#include <windows.h>
#include <objidl.h>

typedef void (STDMETHODCALLTYPE* BtrcD2DUnusedMethod)(void);

typedef struct BtrcD2DPoint { FLOAT x, y; } BtrcD2DPoint;
typedef struct BtrcD2DRect { FLOAT left, top, right, bottom; } BtrcD2DRect;
typedef struct BtrcD2DColor { FLOAT r, g, b, a; } BtrcD2DColor;
typedef struct BtrcD2DSize { UINT32 width, height; } BtrcD2DSize;
/* A point (x, y) goes to (x m11 + y m21 + dx, x m12 + y m22 + dy). */
typedef struct BtrcD2DMatrix { FLOAT m11, m12, m21, m22, dx, dy; } BtrcD2DMatrix;
typedef struct BtrcD2DRoundedRect { BtrcD2DRect rect; FLOAT radiusX, radiusY; } BtrcD2DRoundedRect;
typedef struct BtrcD2DEllipse { BtrcD2DPoint point; FLOAT radiusX, radiusY; } BtrcD2DEllipse;
typedef struct BtrcD2DBezier { BtrcD2DPoint point1, point2, point3; } BtrcD2DBezier;
typedef struct BtrcD2DQuadratic { BtrcD2DPoint point1, point2; } BtrcD2DQuadratic;
typedef struct BtrcD2DGradientStop { FLOAT position; BtrcD2DColor color; } BtrcD2DGradientStop;
typedef struct BtrcD2DPixelFormat { int format; int alphaMode; } BtrcD2DPixelFormat;
typedef struct BtrcD2DBitmapProperties { BtrcD2DPixelFormat pixelFormat; FLOAT dpiX, dpiY; } BtrcD2DBitmapProperties;
typedef struct BtrcD2DTargetProperties { int type; BtrcD2DPixelFormat pixelFormat; FLOAT dpiX, dpiY; int usage; int minLevel; } BtrcD2DTargetProperties;
typedef struct BtrcD2DWindowProperties { HWND hwnd; BtrcD2DSize pixelSize; int presentOptions; } BtrcD2DWindowProperties;
typedef struct BtrcD2DLinearProperties { BtrcD2DPoint startPoint, endPoint; } BtrcD2DLinearProperties;
typedef struct BtrcD2DRadialProperties { BtrcD2DPoint center, gradientOriginOffset; FLOAT radiusX, radiusY; } BtrcD2DRadialProperties;
typedef struct BtrcD2DStrokeProperties { int startCap, endCap, dashCap, lineJoin; FLOAT miterLimit; int dashStyle; FLOAT dashOffset; } BtrcD2DStrokeProperties;

enum {
	BTRC_DXGI_FORMAT_B8G8R8A8_UNORM = 87,
	BTRC_D2D_ALPHA_PREMULTIPLIED = 1,
	BTRC_D2D_ALPHA_IGNORE = 3,
	BTRC_D2D_FACTORY_SINGLE_THREADED = 0,
	BTRC_D2D_TARGET_DEFAULT = 0,
	BTRC_D2D_TARGET_USAGE_NONE = 0,
	BTRC_D2D_FEATURE_LEVEL_DEFAULT = 0,
	BTRC_D2D_PRESENT_NONE = 0,
	BTRC_D2D_ANTIALIAS_PER_PRIMITIVE = 0,
	BTRC_D2D_FILL_WINDING = 1,
	BTRC_D2D_FIGURE_BEGIN_FILLED = 0,
	BTRC_D2D_FIGURE_END_OPEN = 0,
	BTRC_D2D_FIGURE_END_CLOSED = 1,
	BTRC_D2D_CAP_ROUND = 2,
	BTRC_D2D_JOIN_ROUND = 2,
	BTRC_D2D_DASH_SOLID = 0,
	BTRC_D2D_GAMMA_2_2 = 0,
	BTRC_D2D_EXTEND_CLAMP = 0,
	BTRC_D2D_BITMAP_LINEAR = 1,
	BTRC_D2D_DRAW_TEXT_NONE = 0,
	BTRC_D2D_LAYER_NONE = 0,
	BTRC_DWRITE_FACTORY_SHARED = 0,
	BTRC_DWRITE_STYLE_NORMAL = 0,
	BTRC_DWRITE_STRETCH_NORMAL = 5,
	BTRC_DWRITE_NO_WRAP = 1
};

typedef struct BtrcD2DFactory BtrcD2DFactory;
typedef struct BtrcD2DGeometry BtrcD2DGeometry;
typedef struct BtrcD2DPathGeometry BtrcD2DPathGeometry;
typedef struct BtrcD2DGeometrySink BtrcD2DGeometrySink;
typedef struct BtrcD2DStrokeStyle BtrcD2DStrokeStyle;
typedef struct BtrcD2DRenderTarget BtrcD2DRenderTarget;
typedef struct BtrcD2DWindowTarget BtrcD2DWindowTarget;
typedef struct BtrcD2DContextTarget BtrcD2DContextTarget;
typedef struct BtrcD2DBrush BtrcD2DBrush;
typedef struct BtrcD2DStops BtrcD2DStops;
typedef struct BtrcD2DBitmap BtrcD2DBitmap;
typedef struct BtrcD2DLayer BtrcD2DLayer;
typedef struct BtrcDWriteFactory BtrcDWriteFactory;
typedef struct BtrcDWriteTextFormat BtrcDWriteTextFormat;
typedef struct BtrcDWriteTextLayout BtrcDWriteTextLayout;

/* The geometries, brushes, stroke style, stops, bitmaps, layers and text
 * layouts are only made, handed back and released: IUnknown is all the
 * canvas calls on them. */
typedef struct BtrcD2DLayerParameters {
	BtrcD2DRect contentBounds;
	BtrcD2DGeometry* geometricMask;
	int maskAntialiasMode;
	BtrcD2DMatrix maskTransform;
	FLOAT opacity;
	BtrcD2DBrush* opacityBrush;
	int layerOptions;
} BtrcD2DLayerParameters;

#define BTRC_D2D_UNKNOWN(Type) \
	HRESULT (STDMETHODCALLTYPE* QueryInterface)(Type*, REFIID, void**); \
	ULONG (STDMETHODCALLTYPE* AddRef)(Type*); \
	ULONG (STDMETHODCALLTYPE* Release)(Type*)

typedef struct {
	BTRC_D2D_UNKNOWN(BtrcD2DFactory);
	BtrcD2DUnusedMethod slot3[2];
	HRESULT (STDMETHODCALLTYPE* CreateRectangleGeometry)(BtrcD2DFactory*, const BtrcD2DRect*, BtrcD2DGeometry**);
	HRESULT (STDMETHODCALLTYPE* CreateRoundedRectangleGeometry)(BtrcD2DFactory*, const BtrcD2DRoundedRect*, BtrcD2DGeometry**);
	BtrcD2DUnusedMethod slot7[2];
	HRESULT (STDMETHODCALLTYPE* CreateTransformedGeometry)(BtrcD2DFactory*, BtrcD2DGeometry*, const BtrcD2DMatrix*, BtrcD2DGeometry**);
	HRESULT (STDMETHODCALLTYPE* CreatePathGeometry)(BtrcD2DFactory*, BtrcD2DPathGeometry**);
	HRESULT (STDMETHODCALLTYPE* CreateStrokeStyle)(BtrcD2DFactory*, const BtrcD2DStrokeProperties*, const FLOAT*, UINT, BtrcD2DStrokeStyle**);
	BtrcD2DUnusedMethod slot12[2];
	HRESULT (STDMETHODCALLTYPE* CreateHwndRenderTarget)(BtrcD2DFactory*, const BtrcD2DTargetProperties*, const BtrcD2DWindowProperties*, BtrcD2DWindowTarget**);
	BtrcD2DUnusedMethod slot15[1];
	HRESULT (STDMETHODCALLTYPE* CreateDCRenderTarget)(BtrcD2DFactory*, const BtrcD2DTargetProperties*, BtrcD2DContextTarget**);
} BtrcD2DFactoryVtbl;
struct BtrcD2DFactory { const BtrcD2DFactoryVtbl* lpVtbl; };

typedef struct {
	BTRC_D2D_UNKNOWN(BtrcD2DPathGeometry);
	BtrcD2DUnusedMethod slot3[14];
	HRESULT (STDMETHODCALLTYPE* Open)(BtrcD2DPathGeometry*, BtrcD2DGeometrySink**);
} BtrcD2DPathGeometryVtbl;
struct BtrcD2DPathGeometry { const BtrcD2DPathGeometryVtbl* lpVtbl; };

typedef struct {
	BTRC_D2D_UNKNOWN(BtrcD2DGeometrySink);
	void (STDMETHODCALLTYPE* SetFillMode)(BtrcD2DGeometrySink*, int);
	BtrcD2DUnusedMethod slot4[1];
	void (STDMETHODCALLTYPE* BeginFigure)(BtrcD2DGeometrySink*, BtrcD2DPoint, int);
	BtrcD2DUnusedMethod slot6[2];
	void (STDMETHODCALLTYPE* EndFigure)(BtrcD2DGeometrySink*, int);
	HRESULT (STDMETHODCALLTYPE* Close)(BtrcD2DGeometrySink*);
	void (STDMETHODCALLTYPE* AddLine)(BtrcD2DGeometrySink*, BtrcD2DPoint);
	void (STDMETHODCALLTYPE* AddBezier)(BtrcD2DGeometrySink*, const BtrcD2DBezier*);
	void (STDMETHODCALLTYPE* AddQuadraticBezier)(BtrcD2DGeometrySink*, const BtrcD2DQuadratic*);
} BtrcD2DGeometrySinkVtbl;
struct BtrcD2DGeometrySink { const BtrcD2DGeometrySinkVtbl* lpVtbl; };

/* The window's target and the device context's begin with the same table;
 * each adds its own methods after it. */
#define BTRC_D2D_RENDER_TARGET(Type) \
	BTRC_D2D_UNKNOWN(Type); \
	BtrcD2DUnusedMethod slot3[1]; \
	HRESULT (STDMETHODCALLTYPE* CreateBitmap)(Type*, BtrcD2DSize, const void*, UINT32, const BtrcD2DBitmapProperties*, BtrcD2DBitmap**); \
	BtrcD2DUnusedMethod slot5[3]; \
	HRESULT (STDMETHODCALLTYPE* CreateSolidColorBrush)(Type*, const BtrcD2DColor*, const void*, BtrcD2DBrush**); \
	HRESULT (STDMETHODCALLTYPE* CreateGradientStopCollection)(Type*, const BtrcD2DGradientStop*, UINT, int, int, BtrcD2DStops**); \
	HRESULT (STDMETHODCALLTYPE* CreateLinearGradientBrush)(Type*, const BtrcD2DLinearProperties*, const void*, BtrcD2DStops*, BtrcD2DBrush**); \
	HRESULT (STDMETHODCALLTYPE* CreateRadialGradientBrush)(Type*, const BtrcD2DRadialProperties*, const void*, BtrcD2DStops*, BtrcD2DBrush**); \
	BtrcD2DUnusedMethod slot12[1]; \
	HRESULT (STDMETHODCALLTYPE* CreateLayer)(Type*, const void*, BtrcD2DLayer**); \
	BtrcD2DUnusedMethod slot14[1]; \
	void (STDMETHODCALLTYPE* DrawLine)(Type*, BtrcD2DPoint, BtrcD2DPoint, BtrcD2DBrush*, FLOAT, BtrcD2DStrokeStyle*); \
	void (STDMETHODCALLTYPE* DrawRectangle)(Type*, const BtrcD2DRect*, BtrcD2DBrush*, FLOAT, BtrcD2DStrokeStyle*); \
	void (STDMETHODCALLTYPE* FillRectangle)(Type*, const BtrcD2DRect*, BtrcD2DBrush*); \
	void (STDMETHODCALLTYPE* DrawRoundedRectangle)(Type*, const BtrcD2DRoundedRect*, BtrcD2DBrush*, FLOAT, BtrcD2DStrokeStyle*); \
	void (STDMETHODCALLTYPE* FillRoundedRectangle)(Type*, const BtrcD2DRoundedRect*, BtrcD2DBrush*); \
	void (STDMETHODCALLTYPE* DrawEllipse)(Type*, const BtrcD2DEllipse*, BtrcD2DBrush*, FLOAT, BtrcD2DStrokeStyle*); \
	void (STDMETHODCALLTYPE* FillEllipse)(Type*, const BtrcD2DEllipse*, BtrcD2DBrush*); \
	void (STDMETHODCALLTYPE* DrawGeometry)(Type*, BtrcD2DGeometry*, BtrcD2DBrush*, FLOAT, BtrcD2DStrokeStyle*); \
	void (STDMETHODCALLTYPE* FillGeometry)(Type*, BtrcD2DGeometry*, BtrcD2DBrush*, BtrcD2DBrush*); \
	BtrcD2DUnusedMethod slot24[2]; \
	void (STDMETHODCALLTYPE* DrawBitmap)(Type*, BtrcD2DBitmap*, const BtrcD2DRect*, FLOAT, int, const BtrcD2DRect*); \
	BtrcD2DUnusedMethod slot27[1]; \
	void (STDMETHODCALLTYPE* DrawTextLayout)(Type*, BtrcD2DPoint, BtrcDWriteTextLayout*, BtrcD2DBrush*, int); \
	BtrcD2DUnusedMethod slot29[1]; \
	void (STDMETHODCALLTYPE* SetTransform)(Type*, const BtrcD2DMatrix*); \
	BtrcD2DUnusedMethod slot31[9]; \
	void (STDMETHODCALLTYPE* PushLayer)(Type*, const BtrcD2DLayerParameters*, BtrcD2DLayer*); \
	void (STDMETHODCALLTYPE* PopLayer)(Type*); \
	BtrcD2DUnusedMethod slot42[3]; \
	void (STDMETHODCALLTYPE* PushAxisAlignedClip)(Type*, const BtrcD2DRect*, int); \
	void (STDMETHODCALLTYPE* PopAxisAlignedClip)(Type*); \
	void (STDMETHODCALLTYPE* Clear)(Type*, const BtrcD2DColor*); \
	void (STDMETHODCALLTYPE* BeginDraw)(Type*); \
	HRESULT (STDMETHODCALLTYPE* EndDraw)(Type*, UINT64*, UINT64*); \
	BtrcD2DUnusedMethod slot50[1]; \
	void (STDMETHODCALLTYPE* SetDpi)(Type*, FLOAT, FLOAT); \
	BtrcD2DUnusedMethod slot52[5]

typedef struct {
	BTRC_D2D_RENDER_TARGET(BtrcD2DRenderTarget);
} BtrcD2DRenderTargetVtbl;
struct BtrcD2DRenderTarget { const BtrcD2DRenderTargetVtbl* lpVtbl; };

typedef struct {
	BTRC_D2D_RENDER_TARGET(BtrcD2DWindowTarget);
	BtrcD2DUnusedMethod slot57[1];
	HRESULT (STDMETHODCALLTYPE* Resize)(BtrcD2DWindowTarget*, const BtrcD2DSize*);
} BtrcD2DWindowTargetVtbl;
struct BtrcD2DWindowTarget { const BtrcD2DWindowTargetVtbl* lpVtbl; };

typedef struct {
	BTRC_D2D_RENDER_TARGET(BtrcD2DContextTarget);
	HRESULT (STDMETHODCALLTYPE* BindDC)(BtrcD2DContextTarget*, HDC, const RECT*);
} BtrcD2DContextTargetVtbl;
struct BtrcD2DContextTarget { const BtrcD2DContextTargetVtbl* lpVtbl; };

typedef struct {
	BTRC_D2D_UNKNOWN(BtrcDWriteFactory);
	BtrcD2DUnusedMethod slot3[12];
	HRESULT (STDMETHODCALLTYPE* CreateTextFormat)(BtrcDWriteFactory*, const WCHAR*, void*, int, int, int, FLOAT, const WCHAR*, BtrcDWriteTextFormat**);
	BtrcD2DUnusedMethod slot16[2];
	HRESULT (STDMETHODCALLTYPE* CreateTextLayout)(BtrcDWriteFactory*, const WCHAR*, UINT32, BtrcDWriteTextFormat*, FLOAT, FLOAT, BtrcDWriteTextLayout**);
} BtrcDWriteFactoryVtbl;
struct BtrcDWriteFactory { const BtrcDWriteFactoryVtbl* lpVtbl; };

typedef struct {
	BTRC_D2D_UNKNOWN(BtrcDWriteTextFormat);
	BtrcD2DUnusedMethod slot3[2];
	HRESULT (STDMETHODCALLTYPE* SetWordWrapping)(BtrcDWriteTextFormat*, int);
} BtrcDWriteTextFormatVtbl;
struct BtrcDWriteTextFormat { const BtrcDWriteTextFormatVtbl* lpVtbl; };

/* d2d1.dll and dwrite.dll export these; the interface is named by its identifier. */
HRESULT WINAPI D2D1CreateFactory(int factoryType, REFIID identifier, const void* options, void** factory);
HRESULT WINAPI DWriteCreateFactory(int factoryType, REFIID identifier, IUnknown** factory);

#endif
