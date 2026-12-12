/* The WinUI toolkit's controls (../../Shim/ShimControls.h): each a WinUI 3
 * element in a XAML island of its own, in a child window the Win32 window
 * system places, clips and destroys (btrcWinControlHost). A control's
 * setter never queues an event: programmatic changes are made quiet, and
 * text set by the program is not reported back. */
#include "../../Shim/ShimBuiltinNames.h"
#include "WinUIPrivate.h"
#include "WinUIControls.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { XAML_BUTTON, XAML_LABEL, XAML_SPINNER, XAML_LEVEL, XAML_SLIDER, XAML_SELECT, XAML_TEXT, XAML_PICTURE, XAML_FILL, XAML_SCROLLBAR };

typedef struct BtrcXamlControl {
	BtrcShimControl* control;
	int kind;
	/* The element the island shows, and the island. */
	void* element;
	void* island;
	/* Above zero while the program changes the element. */
	int quiet;
	/* The text the program last set on a text field: its change is not a
	 * person's edit. */
	char* programText;
	/* A button: its title, symbol and look. */
	char* title;
	void* stack;
	void* symbol;
	void* titleBlock;
	bool bordered;
	bool selected;
	bool transparent;
	int role;
	/* A select: whether the open list ended in a choice. */
	bool chose;
	int shown;
	/* A slider: a person is dragging it. */
	bool dragging;
	/* A level. */
	double warning;
	double critical;
	/* A scroll bar. */
	bool vertical;
} BtrcXamlControl;

#define XAML_HOST_CLASS L"BtrcXamlHost"

static BtrcXamlControl* xamlOf(BtrcShimControl* control) {
	if (control == NULL) { return NULL; }
	wchar_t name[32];
	if (GetClassNameW(btrcWinControlHandle(control), name, 32) == 0 || wcscmp(name, XAML_HOST_CLASS) != 0) { return NULL; }
	return btrcWinControlExtension(control);
}

static void push(BtrcXamlControl* xaml, unsigned int type, int data, double value, const char* text) {
	if (xaml->quiet == 0) { btrcWinControlPushEvent(xaml->control, type, data, value, text); }
}

/* The text colour of the appearance now, for symbols and labels. */
static void* textBrush(void) { return btrcWinIsDark() ? btrcXamlBrush(255, 255, 255, 255) : btrcXamlBrush(0, 0, 0, 228); }

static void setBrush(void* element, int method, void* brush) {
	void* plain = btrcRtAs(brush, BTRC_RT_Brush);
	(void)btrcRtSetObject(element, method, plain);
	btrcRtRelease(plain);
	btrcRtRelease(brush);
}

typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlThicknessFn)(void* self, BtrcRtThickness value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlCornersFn)(void* self, BtrcRtCornerRadius value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlWeightFn)(void* self, BtrcRtFontWeight value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlMeasureFn)(void* self, BtrcRtSize available);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlSizeFn)(void* self, BtrcRtSize* size);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlFocusFn)(void* self, INT32 state, boolean* focused);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlAttachFn)(void* self, void* element, void* value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlAttachTextFn)(void* self, void* element, HSTRING value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlAttachIntFn)(void* self, void* element, INT32 value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlAttachDoubleFn)(void* self, void* element, double value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlPointFn)(void* self, BtrcRtPoint point);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlBitmapFn)(void* self, INT32 width, INT32 height, void** bitmap);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlBytesFn)(void* self, BYTE** bytes);

/* A call taking a struct, on the method's interface. */
#define XAML_STRUCT_CALL(Fn, object, method, value) \
	do { \
		void* self_ = btrcRtAs((object), btrcRtInterfaceOf(method)); \
		if (self_ != NULL) { \
			(void)((Fn)btrcRtMethod(self_, (method)))(self_, (value)); \
			btrcRtRelease(self_); \
		} \
	} while (0)

static void setThickness(void* element, int method, double width) { XAML_STRUCT_CALL(BtrcXamlThicknessFn, element, method, btrcXamlThickness(width)); }

/* A static of an attached property, set on an element as the interface the
 * static takes. */
static void attach(const wchar_t* className, int staticsIndex, int method, void* element, int elementIndex, void* value) {
	void* statics = btrcRtFactory(className, staticsIndex);
	void* target = btrcRtAs(element, elementIndex);
	if (statics != NULL && target != NULL) { (void)((BtrcXamlAttachFn)btrcRtMethod(statics, method))(statics, target, value); }
	btrcRtRelease(target);
	btrcRtRelease(statics);
}

static void attachDouble(const wchar_t* className, int staticsIndex, int method, void* element, int elementIndex, double value) {
	void* statics = btrcRtFactory(className, staticsIndex);
	void* target = btrcRtAs(element, elementIndex);
	if (statics != NULL && target != NULL) { (void)((BtrcXamlAttachDoubleFn)btrcRtMethod(statics, method))(statics, target, value); }
	btrcRtRelease(target);
	btrcRtRelease(statics);
}

static void attachInt(const wchar_t* className, int staticsIndex, int method, void* element, int elementIndex, INT32 value) {
	void* statics = btrcRtFactory(className, staticsIndex);
	void* target = btrcRtAs(element, elementIndex);
	if (statics != NULL && target != NULL) { (void)((BtrcXamlAttachIntFn)btrcRtMethod(statics, method))(statics, target, value); }
	btrcRtRelease(target);
	btrcRtRelease(statics);
}

/* Appends an element to a panel's children. */
static void adopt(void* panel, void* child) {
	void* children = NULL;
	void* element = btrcRtAs(child, BTRC_RT_UIElement);
	if (element != NULL && SUCCEEDED(btrcRtGetObject(panel, BTRC_RT_M_Panel_get_Children, &children))) { (void)btrcRtVectorAppend(children, element); }
	btrcRtRelease(children);
	btrcRtRelease(element);
}

static void clearChildren(void* panel) {
	void* children = NULL;
	if (SUCCEEDED(btrcRtGetObject(panel, BTRC_RT_M_Panel_get_Children, &children))) { (void)btrcRtVectorClear(children); }
	btrcRtRelease(children);
}

/* Events. */

static void onFocusGained(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	push(context, BTRC_SHIM_EVENT_CONTROL_FOCUS_GAINED, 0, 0.0, NULL);
}

static void onFocusLost(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	push(context, BTRC_SHIM_EVENT_CONTROL_FOCUS_LOST, 0, 0.0, NULL);
}

static void listen(BtrcXamlControl* xaml, int method, const IID* type, BtrcRtInvoke invoke) {
	void* handler = btrcRtDelegate(type, invoke, xaml);
	INT64 token = 0;
	if (handler != NULL) { (void)btrcRtListen(xaml->element, method, handler, &token); }
	btrcRtRelease(handler);
}

/* Hosts. */

static LRESULT CALLBACK hostProcedure(HWND handle, UINT message, WPARAM wide, LPARAM value) {
	if (message == WM_THEMECHANGED) {
		BtrcShimControl* control = GetPropW(handle, L"BtrcShimControl");
		BtrcXamlControl* xaml = control == NULL ? NULL : btrcWinControlExtension(control);
		if (xaml != NULL) { btrcXamlApplyTheme(xaml->element); }
		return 0;
	}
	return DefWindowProcW(handle, message, wide, value);
}

static void forget(void* extension) {
	BtrcXamlControl* xaml = extension;
	btrcXamlIslandClose(xaml->island);
	btrcRtRelease(xaml->titleBlock);
	btrcRtRelease(xaml->symbol);
	btrcRtRelease(xaml->stack);
	btrcRtRelease(xaml->element);
	free(xaml->programText);
	free(xaml->title);
	free(xaml);
}

static bool registerHost(void) {
	static bool registered;
	if (registered) { return true; }
	WNDCLASSEXW host;
	memset(&host, 0, sizeof host);
	host.cbSize = sizeof host;
	host.lpfnWndProc = hostProcedure;
	host.hInstance = btrcWinModule();
	host.lpszClassName = XAML_HOST_CLASS;
	registered = RegisterClassExW(&host) != 0;
	return registered;
}

/* A control showing `element` (retained here), or null. */
static BtrcShimControl* make(unsigned int id, int kind, void* element) {
	BtrcXamlControl* xaml = element == NULL || !registerHost() ? NULL : calloc(1u, sizeof *xaml);
	if (xaml == NULL) { btrcRtRelease(element); return NULL; }
	static const char* const styles[] = {
		[XAML_BUTTON] = "DefaultButtonStyle",
		[XAML_LEVEL] = "DefaultProgressBarStyle",
		[XAML_SLIDER] = "DefaultSliderStyle",
		[XAML_SELECT] = "DefaultComboBoxStyle",
		[XAML_TEXT] = "DefaultTextBoxStyle",
		[XAML_SCROLLBAR] = "DefaultScrollBarStyle",
	};
	if (kind >= 0 && (size_t)kind < sizeof styles / sizeof styles[0] && styles[kind] != NULL) { btrcXamlSetStyle(element, styles[kind]); }
	xaml->kind = kind;
	xaml->element = element;
	xaml->bordered = true;
	xaml->shown = -1;
	xaml->control = btrcWinControlHost(id, XAML_HOST_CLASS, xaml, forget);
	if (xaml->control == NULL) { forget(xaml); return NULL; }
	(void)btrcRtSetInt(element, BTRC_RT_M_FrameworkElement_put_HorizontalAlignment, BTRC_XAML_ALIGN_STRETCH);
	(void)btrcRtSetInt(element, BTRC_RT_M_FrameworkElement_put_VerticalAlignment, BTRC_XAML_ALIGN_STRETCH);
	btrcXamlApplyTheme(element);
	void* root = btrcRtAs(element, BTRC_RT_UIElement);
	xaml->island = root == NULL ? NULL : btrcXamlIsland(btrcWinControlHandle(xaml->control), root);
	btrcRtRelease(root);
	if (xaml->island == NULL) {
		btrcShimControlDestroy(xaml->control);
		return NULL;
	}
	if (kind == XAML_BUTTON || kind == XAML_SLIDER || kind == XAML_SELECT || kind == XAML_TEXT || kind == XAML_SCROLLBAR) {
		listen(xaml, BTRC_RT_M_UIElement_add_GotFocus, btrcRtIid(BTRC_RT_RoutedEventHandler), onFocusGained);
		listen(xaml, BTRC_RT_M_UIElement_add_LostFocus, btrcRtIid(BTRC_RT_RoutedEventHandler), onFocusLost);
	} else {
		(void)btrcRtSetBool(element, BTRC_RT_M_UIElement_put_IsHitTestVisible, false);
	}
	return xaml->control;
}

/* What every control does. */

void btrcXamlControlSetEnabled(BtrcShimControl* control, bool enabled) {
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml != NULL) { (void)btrcRtSetBool(xaml->element, BTRC_RT_M_Control_put_IsEnabled, enabled); }
	btrcShimControlSetEnabled(control, enabled);
}

void btrcXamlControlSetToolTip(BtrcShimControl* control, const char* text) {
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { btrcShimControlSetToolTip(control, text); return; }
	void* boxed = text == NULL || text[0] == '\0' ? NULL : btrcRtBoxText(text);
	attach(L"Microsoft.UI.Xaml.Controls.ToolTipService", BTRC_RT_ToolTipServiceStatics, BTRC_RT_M_ToolTipServiceStatics_SetToolTip, xaml->element, BTRC_RT_DependencyObject, boxed);
	btrcRtRelease(boxed);
}

void btrcXamlControlSetAccessibilityLabel(BtrcShimControl* control, const char* label) {
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { btrcShimControlSetAccessibilityLabel(control, label); return; }
	void* statics = btrcRtFactory(L"Microsoft.UI.Xaml.Automation.AutomationProperties", BTRC_RT_AutomationPropertiesStatics);
	void* target = btrcRtAs(xaml->element, BTRC_RT_DependencyObject);
	HSTRING name = btrcRtString(label);
	if (statics != NULL && target != NULL) { (void)((BtrcXamlAttachTextFn)btrcRtMethod(statics, BTRC_RT_M_AutomationPropertiesStatics_SetName))(statics, target, name); }
	btrcRtDrop(name);
	btrcRtRelease(target);
	btrcRtRelease(statics);
}

void btrcXamlControlFocus(BtrcShimControl* control) {
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { btrcShimControlFocus(control); return; }
	SetFocus(btrcWinControlHandle(control));
	void* element = btrcRtAs(xaml->element, BTRC_RT_UIElement);
	boolean focused = 0;
	if (element != NULL) { (void)((BtrcXamlFocusFn)btrcRtMethod(element, BTRC_RT_M_UIElement_Focus))(element, BTRC_XAML_FOCUS_PROGRAMMATIC, &focused); }
	btrcRtRelease(element);
}

void btrcXamlControlSetFont(BtrcShimControl* control, double size, bool bold) {
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { btrcShimControlSetFont(control, size, bold); return; }
	double points = size > 0.0 ? size : 14.0;
	BtrcRtFontWeight weight = {bold ? (UINT16)600u : (UINT16)400u};
	if (xaml->kind == XAML_LABEL) {
		(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_TextBlock_put_FontSize, points);
		XAML_STRUCT_CALL(BtrcXamlWeightFn, xaml->element, BTRC_RT_M_TextBlock_put_FontWeight, weight);
	} else {
		(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_Control_put_FontSize, points);
		XAML_STRUCT_CALL(BtrcXamlWeightFn, xaml->element, BTRC_RT_M_Control_put_FontWeight, weight);
	}
}

/* The element's desired size in points for an available width (0 for any). */
static BtrcRtSize measure(BtrcXamlControl* xaml, int width) {
	BtrcRtSize available = {width > 0 ? (float)width : INFINITY, INFINITY};
	BtrcRtSize desired = {0.0f, 0.0f};
	void* element = btrcRtAs(xaml->element, BTRC_RT_UIElement);
	if (element != NULL) {
		(void)((BtrcXamlMeasureFn)btrcRtMethod(element, BTRC_RT_M_UIElement_Measure))(element, available);
		(void)((BtrcXamlSizeFn)btrcRtMethod(element, BTRC_RT_M_UIElement_get_DesiredSize))(element, &desired);
	}
	btrcRtRelease(element);
	return desired;
}

int btrcXamlControlNaturalWidth(BtrcShimControl* control) {
	BtrcXamlControl* xaml = xamlOf(control);
	return xaml == NULL ? btrcShimControlNaturalWidth(control) : (int)ceilf(measure(xaml, 0).width);
}

int btrcXamlControlNaturalHeight(BtrcShimControl* control) {
	BtrcXamlControl* xaml = xamlOf(control);
	return xaml == NULL ? btrcShimControlNaturalHeight(control) : (int)ceilf(measure(xaml, 0).height);
}

int btrcXamlControlNaturalHeightFor(BtrcShimControl* control, int width) {
	BtrcXamlControl* xaml = xamlOf(control);
	return xaml == NULL ? btrcShimControlNaturalHeightFor(control, width) : (int)ceilf(measure(xaml, width).height);
}

/* Buttons. */

static void onClick(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	push(context, BTRC_SHIM_EVENT_CONTROL_ACTIVATED, 0, 0.0, NULL);
}

/* The button's background, border and text for its look and role. */
static void restyleButton(BtrcXamlControl* xaml) {
	bool plain = !xaml->bordered || xaml->role == 3;
	void* background = NULL;
	if (xaml->role == 1) {
		background = btrcXamlBrush(0, 120, 212, 255);
	} else if (xaml->selected) {
		background = btrcXamlBrush(0, 120, 212, 64);
	} else if (plain) {
		background = btrcXamlBrush(0, 0, 0, 0);
	}
	if (background != NULL) { setBrush(xaml->element, BTRC_RT_M_Control_put_Background, background); }
	setThickness(xaml->element, BTRC_RT_M_Control_put_BorderThickness, plain || xaml->role == 1 ? 0.0 : 1.0);
	if (xaml->role == 1) {
		setBrush(xaml->element, BTRC_RT_M_Control_put_Foreground, btrcXamlBrush(255, 255, 255, 255));
	} else if (xaml->role == 2) {
		setBrush(xaml->element, BTRC_RT_M_Control_put_Foreground, btrcXamlBrush(196, 43, 28, 255));
	}
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_UIElement_put_Opacity, xaml->transparent ? 0.0 : 1.0);
}

BtrcShimControl* btrcXamlButtonCreate(unsigned int id, const char* title) {
	void* button = btrcRtCompose(L"Microsoft.UI.Xaml.Controls.Button", BTRC_RT_ButtonFactory, BTRC_RT_M_ButtonFactory_CreateInstance);
	BtrcShimControl* control = make(id, XAML_BUTTON, button);
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { return control; }
	listen(xaml, BTRC_RT_M_ButtonBase_add_Click, btrcRtIid(BTRC_RT_RoutedEventHandler), onClick);
	btrcXamlButtonSetTitle(control, title);
	return control;
}

void btrcXamlButtonSetTitle(BtrcShimControl* button, const char* title) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml == NULL) { return; }
	free(xaml->title);
	xaml->title = _strdup(title == NULL ? "" : title);
	if (xaml->titleBlock != NULL) {
		(void)btrcRtSetText(xaml->titleBlock, BTRC_RT_M_TextBlock_put_Text, xaml->title);
		return;
	}
	/* A TextBlock as the content rather than the string: XAML makes a
	 * string's TextBlock in a layout pass, and a program measures a button
	 * it has just titled. */
	xaml->titleBlock = btrcRtActivate(L"Microsoft.UI.Xaml.Controls.TextBlock");
	if (xaml->titleBlock == NULL) { return; }
	(void)btrcRtSetText(xaml->titleBlock, BTRC_RT_M_TextBlock_put_Text, xaml->title);
	(void)btrcRtSetObject(xaml->element, BTRC_RT_M_ContentControl_put_Content, xaml->titleBlock);
}

void btrcXamlButtonSetCentered(BtrcShimControl* button, bool centered) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { (void)btrcRtSetInt(xaml->element, BTRC_RT_M_Control_put_HorizontalContentAlignment, centered ? BTRC_XAML_ALIGN_CENTER : BTRC_XAML_ALIGN_LEFT); }
}

void btrcXamlButtonBeginSymbol(BtrcShimControl* button, double size) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml == NULL) { return; }
	if (xaml->stack == NULL) {
		xaml->stack = btrcRtCompose(L"Microsoft.UI.Xaml.Controls.StackPanel", BTRC_RT_StackPanelFactory, BTRC_RT_M_StackPanelFactory_CreateInstance);
		xaml->symbol = btrcRtCompose(L"Microsoft.UI.Xaml.Controls.Canvas", BTRC_RT_CanvasFactory, BTRC_RT_M_CanvasFactory_CreateInstance);
		if (xaml->titleBlock == NULL) {
			xaml->titleBlock = btrcRtActivate(L"Microsoft.UI.Xaml.Controls.TextBlock");
			(void)btrcRtSetText(xaml->titleBlock, BTRC_RT_M_TextBlock_put_Text, xaml->title);
		}
		if (xaml->stack == NULL || xaml->symbol == NULL || xaml->titleBlock == NULL) { return; }
		(void)btrcRtSetInt(xaml->stack, BTRC_RT_M_StackPanel_put_Orientation, BTRC_XAML_ORIENTATION_HORIZONTAL);
		(void)btrcRtSetDouble(xaml->stack, BTRC_RT_M_StackPanel_put_Spacing, 8.0);
		(void)btrcRtSetInt(xaml->titleBlock, BTRC_RT_M_FrameworkElement_put_VerticalAlignment, BTRC_XAML_ALIGN_CENTER);
		/* The title leaves the button before it joins the stack: an element
		 * has one parent. */
		(void)btrcRtSetObject(xaml->element, BTRC_RT_M_ContentControl_put_Content, NULL);
		adopt(xaml->stack, xaml->symbol);
		adopt(xaml->stack, xaml->titleBlock);
		(void)btrcRtSetObject(xaml->element, BTRC_RT_M_ContentControl_put_Content, xaml->stack);
	}
	clearChildren(xaml->symbol);
	(void)btrcRtSetDouble(xaml->symbol, BTRC_RT_M_FrameworkElement_put_Width, size);
	(void)btrcRtSetDouble(xaml->symbol, BTRC_RT_M_FrameworkElement_put_Height, size);
}

/* Adds a shape to the button's symbol, filled or stroked in the text colour,
 * with its top left at (x, y). */
static void addShape(BtrcXamlControl* xaml, void* shape, double x, double y, double stroke) {
	if (xaml->symbol == NULL || shape == NULL) { btrcRtRelease(shape); return; }
	if (stroke > 0.0) {
		setBrush(shape, BTRC_RT_M_Shape_put_Stroke, textBrush());
		(void)btrcRtSetDouble(shape, BTRC_RT_M_Shape_put_StrokeThickness, stroke);
		(void)btrcRtSetInt(shape, BTRC_RT_M_Shape_put_StrokeStartLineCap, BTRC_XAML_CAP_ROUND);
		(void)btrcRtSetInt(shape, BTRC_RT_M_Shape_put_StrokeEndLineCap, BTRC_XAML_CAP_ROUND);
	} else {
		setBrush(shape, BTRC_RT_M_Shape_put_Fill, textBrush());
	}
	attachDouble(L"Microsoft.UI.Xaml.Controls.Canvas", BTRC_RT_CanvasStatics, BTRC_RT_M_CanvasStatics_SetLeft, shape, BTRC_RT_UIElement, x);
	attachDouble(L"Microsoft.UI.Xaml.Controls.Canvas", BTRC_RT_CanvasStatics, BTRC_RT_M_CanvasStatics_SetTop, shape, BTRC_RT_UIElement, y);
	adopt(xaml->symbol, shape);
	btrcRtRelease(shape);
}

void btrcXamlButtonSymbolLine(BtrcShimControl* button, double x0, double y0, double x1, double y1, double width) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml == NULL) { return; }
	void* line = btrcRtActivate(L"Microsoft.UI.Xaml.Shapes.Line");
	(void)btrcRtSetDouble(line, BTRC_RT_M_Line_put_X1, x0);
	(void)btrcRtSetDouble(line, BTRC_RT_M_Line_put_Y1, y0);
	(void)btrcRtSetDouble(line, BTRC_RT_M_Line_put_X2, x1);
	(void)btrcRtSetDouble(line, BTRC_RT_M_Line_put_Y2, y1);
	addShape(xaml, line, 0.0, 0.0, width > 0.0 ? width : 1.0);
}

void btrcXamlButtonSymbolTriangle(BtrcShimControl* button, double x0, double y0, double x1, double y1, double x2, double y2) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml == NULL) { return; }
	void* polygon = btrcRtActivate(L"Microsoft.UI.Xaml.Shapes.Polygon");
	void* points = NULL;
	if (polygon != NULL && SUCCEEDED(btrcRtGetObject(polygon, BTRC_RT_M_Polygon_get_Points, &points)) && points != NULL) {
		/* IVector<Point>::Append, in the slot every IVector<T> has it. */
		BtrcRtPoint corners[3] = {{(float)x0, (float)y0}, {(float)x1, (float)y1}, {(float)x2, (float)y2}};
		BtrcRtSlot const* const* table = (BtrcRtSlot const* const*)points;
		for (int index = 0; index < 3; index++) { (void)((BtrcXamlPointFn)(*table)[13])(points, corners[index]); }
	}
	btrcRtRelease(points);
	addShape(xaml, polygon, 0.0, 0.0, 0.0);
}

static void addRectangle(BtrcXamlControl* xaml, double x, double y, double width, double height, double radius, double stroke) {
	void* rectangle = btrcRtActivate(L"Microsoft.UI.Xaml.Shapes.Rectangle");
	(void)btrcRtSetDouble(rectangle, BTRC_RT_M_FrameworkElement_put_Width, width);
	(void)btrcRtSetDouble(rectangle, BTRC_RT_M_FrameworkElement_put_Height, height);
	(void)btrcRtSetDouble(rectangle, BTRC_RT_M_Rectangle_put_RadiusX, radius);
	(void)btrcRtSetDouble(rectangle, BTRC_RT_M_Rectangle_put_RadiusY, radius);
	addShape(xaml, rectangle, x, y, stroke);
}

void btrcXamlButtonSymbolRectangle(BtrcShimControl* button, double x, double y, double width, double height, double radius, double stroke) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { addRectangle(xaml, x, y, width, height, radius, stroke); }
}

void btrcXamlButtonSymbolCircle(BtrcShimControl* button, double centerX, double centerY, double radius, double stroke) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { addRectangle(xaml, centerX - radius, centerY - radius, radius * 2.0, radius * 2.0, radius, stroke); }
}

void btrcXamlButtonSetBordered(BtrcShimControl* button, bool bordered) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { xaml->bordered = bordered; restyleButton(xaml); }
}

void btrcXamlButtonSetSelected(BtrcShimControl* button, bool selected) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { xaml->selected = selected; restyleButton(xaml); }
}

void btrcXamlButtonSetTransparent(BtrcShimControl* button, bool transparent) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { xaml->transparent = transparent; restyleButton(xaml); }
}

void btrcXamlButtonSetRole(BtrcShimControl* button, int role) {
	BtrcXamlControl* xaml = xamlOf(button);
	if (xaml != NULL) { xaml->role = role; restyleButton(xaml); }
}

/* Labels. */

BtrcShimControl* btrcXamlLabelCreate(unsigned int id, const char* text) {
	BtrcShimControl* control = make(id, XAML_LABEL, btrcRtActivate(L"Microsoft.UI.Xaml.Controls.TextBlock"));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml != NULL) {
		(void)btrcRtSetInt(xaml->element, BTRC_RT_M_TextBlock_put_TextWrapping, BTRC_XAML_NO_WRAP);
		(void)btrcRtSetInt(xaml->element, BTRC_RT_M_FrameworkElement_put_VerticalAlignment, BTRC_XAML_ALIGN_CENTER);
		btrcXamlLabelSetText(control, text);
	}
	return control;
}

void btrcXamlLabelSetText(BtrcShimControl* label, const char* text) {
	BtrcXamlControl* xaml = xamlOf(label);
	if (xaml != NULL) { (void)btrcRtSetText(xaml->element, BTRC_RT_M_TextBlock_put_Text, text); }
}

void btrcXamlLabelSetSecondary(BtrcShimControl* label, bool secondary) {
	BtrcXamlControl* xaml = xamlOf(label);
	if (xaml != NULL) { (void)btrcRtSetDouble(xaml->element, BTRC_RT_M_UIElement_put_Opacity, secondary ? 0.62 : 1.0); }
}

void btrcXamlLabelSetAlignment(BtrcShimControl* label, int alignment) {
	BtrcXamlControl* xaml = xamlOf(label);
	static const INT32 aligned[3] = {BTRC_XAML_TEXT_LEFT, BTRC_XAML_TEXT_CENTER, BTRC_XAML_TEXT_RIGHT};
	if (xaml != NULL && alignment >= 0 && alignment <= 2) { (void)btrcRtSetInt(xaml->element, BTRC_RT_M_TextBlock_put_TextAlignment, aligned[alignment]); }
}

void btrcXamlLabelSetCentered(BtrcShimControl* label, bool centered) { btrcXamlLabelSetAlignment(label, centered ? 1 : 0); }

void btrcXamlLabelSetWrapping(BtrcShimControl* label, bool wrapping) {
	BtrcXamlControl* xaml = xamlOf(label);
	if (xaml != NULL) { (void)btrcRtSetInt(xaml->element, BTRC_RT_M_TextBlock_put_TextWrapping, wrapping ? BTRC_XAML_WRAP : BTRC_XAML_NO_WRAP); }
}

void btrcXamlLabelSetMonospacedDigits(BtrcShimControl* label, bool enabled) {
	BtrcXamlControl* xaml = xamlOf(label);
	if (xaml != NULL) {
		attachInt(L"Microsoft.UI.Xaml.Documents.Typography", BTRC_RT_TypographyStatics, BTRC_RT_M_TypographyStatics_SetNumeralAlignment, xaml->element, BTRC_RT_DependencyObject, enabled ? BTRC_XAML_NUMERALS_TABULAR : 0);
	}
}

void btrcXamlLabelSetColor(BtrcShimControl* label, bool custom, int red, int green, int blue, int alpha) {
	BtrcXamlControl* xaml = xamlOf(label);
	if (xaml != NULL) { setBrush(xaml->element, BTRC_RT_M_TextBlock_put_Foreground, custom ? btrcXamlBrush(red, green, blue, alpha) : textBrush()); }
}

/* Spinners and levels. */

/* A new ring or bar has no size of its own until XAML styles it in a live
 * tree: the ring's style has no name to set it by, and the bar's sizes are
 * theme resources, which resolve only there. Each is given a minimum, the
 * bar the size of the win32 level indicator. */
static void* sized(void* element, double width, double height) {
	(void)btrcRtSetDouble(element, BTRC_RT_M_FrameworkElement_put_MinWidth, width);
	(void)btrcRtSetDouble(element, BTRC_RT_M_FrameworkElement_put_MinHeight, height);
	return element;
}

BtrcShimControl* btrcXamlSpinnerCreate(unsigned int id) {
	return make(id, XAML_SPINNER, sized(btrcRtCompose(L"Microsoft.UI.Xaml.Controls.ProgressRing", BTRC_RT_ProgressRingFactory, BTRC_RT_M_ProgressRingFactory_CreateInstance), 32.0, 32.0));
}

void btrcXamlSpinnerSetRunning(BtrcShimControl* spinner, bool running) {
	BtrcXamlControl* xaml = xamlOf(spinner);
	if (xaml != NULL) { (void)btrcRtSetBool(xaml->element, BTRC_RT_M_ProgressRing_put_IsActive, running); }
}

void btrcXamlSpinnerSetColor(BtrcShimControl* spinner, bool custom, int red, int green, int blue, int alpha) {
	BtrcXamlControl* xaml = xamlOf(spinner);
	if (xaml != NULL && custom) { setBrush(xaml->element, BTRC_RT_M_Control_put_Foreground, btrcXamlBrush(red, green, blue, alpha)); }
}

BtrcShimControl* btrcXamlLevelCreate(unsigned int id, double warning, double critical) {
	BtrcShimControl* control = make(id, XAML_LEVEL, sized(btrcRtCompose(L"Microsoft.UI.Xaml.Controls.ProgressBar", BTRC_RT_ProgressBarFactory, BTRC_RT_M_ProgressBarFactory_CreateInstance), 100.0, 16.0));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml != NULL) {
		xaml->warning = warning;
		xaml->critical = critical;
		(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Minimum, 0.0);
		(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Maximum, 1.0);
		btrcXamlLevelSetValue(control, 0.0);
	}
	return control;
}

/* Green below the warning, the paused (amber) state from it, the error
 * (red) state from the critical level. */
void btrcXamlLevelSetValue(BtrcShimControl* level, double value) {
	BtrcXamlControl* xaml = xamlOf(level);
	if (xaml == NULL) { return; }
	bool critical = value >= xaml->critical;
	bool warning = !critical && value >= xaml->warning;
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Value, value);
	(void)btrcRtSetBool(xaml->element, BTRC_RT_M_ProgressBar_put_ShowError, critical);
	(void)btrcRtSetBool(xaml->element, BTRC_RT_M_ProgressBar_put_ShowPaused, warning);
	if (!critical && !warning) { setBrush(xaml->element, BTRC_RT_M_Control_put_Foreground, btrcXamlBrush(16, 124, 16, 255)); }
}

/* Sliders. */

typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlAddHandlerFn)(void* self, void* event, void* handler, boolean handledToo);

/* IReference<PointerEventHandler>, the boxed handler AddHandler takes: the
 * version 5 UUID of
 * "pinterface({61c17706-2d65-11e0-9ae8-d48564015472};delegate({a48a71e1-8bb4-5597-9e31-903a3f6a04fb}))",
 * the second identifier being PointerEventHandler's, in the namespace
 * 11f47ad5-7b73-42c0-abae-878b1e16adee. */
static const IID btrcXamlPointerHandlerReference = {0xa136a7c3, 0xb398, 0x5438, {0x95, 0xce, 0x2b, 0x47, 0xb9, 0x05, 0x2d, 0xb6}};

/* Routes the pointer event UIElement's `getter` names to `invoke`, even when
 * the element handled it: a slider's thumb handles the presses that drag
 * it. */
static void listenHandled(BtrcXamlControl* xaml, int getter, BtrcRtInvoke invoke) {
	void* statics = btrcRtFactory(L"Microsoft.UI.Xaml.UIElement", BTRC_RT_UIElementStatics);
	void* event = NULL;
	if (statics != NULL) { (void)btrcRtGetObject(statics, getter, &event); }
	btrcRtRelease(statics);
	void* handler = event == NULL ? NULL : btrcRtDelegate(btrcRtIid(BTRC_RT_PointerEventHandler), invoke, xaml);
	void* boxed = btrcRtBoxDelegate(&btrcXamlPointerHandlerReference, handler);
	btrcRtRelease(handler);
	void* element = boxed == NULL ? NULL : btrcRtAs(xaml->element, BTRC_RT_UIElement);
	if (element != NULL) { (void)((BtrcXamlAddHandlerFn)btrcRtMethod(element, BTRC_RT_M_UIElement_AddHandler))(element, event, boxed, 1); }
	btrcRtRelease(element);
	btrcRtRelease(boxed);
	btrcRtRelease(event);
}

/* A press on the slider starts a drag, and its release or the loss of the
 * pointer ends it. XAML's slider moves itself while it is dragged, and
 * reports each value through ValueChanged. */
static void onSliderPressed(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	BtrcXamlControl* xaml = context;
	if (xaml->dragging) { return; }
	xaml->dragging = true;
	push(xaml, BTRC_SHIM_EVENT_CONTROL_SLIDER_PRESSED, 0, 0.0, NULL);
}

static void onSliderReleased(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	BtrcXamlControl* xaml = context;
	if (!xaml->dragging) { return; }
	xaml->dragging = false;
	push(xaml, BTRC_SHIM_EVENT_CONTROL_SLIDER_RELEASED, 0, 0.0, NULL);
}

static void onSliderChanged(void* context, void* sender, void* args) {
	(void)sender;
	double value = 0.0;
	if (SUCCEEDED(btrcRtGetDouble(args, BTRC_RT_M_RangeBaseValueChangedEventArgs_get_NewValue, &value))) { push(context, BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED, BTRC_SHIM_SLIDER_JUMP, value, NULL); }
}

BtrcShimControl* btrcXamlSliderCreate(unsigned int id) {
	BtrcShimControl* control = make(id, XAML_SLIDER, btrcRtCompose(L"Microsoft.UI.Xaml.Controls.Slider", BTRC_RT_SliderFactory, BTRC_RT_M_SliderFactory_CreateInstance));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml != NULL) {
		listen(xaml, BTRC_RT_M_RangeBase_add_ValueChanged, btrcRtIid(BTRC_RT_RangeBaseValueChangedEventHandler), onSliderChanged);
		listenHandled(xaml, BTRC_RT_M_UIElementStatics_get_PointerPressedEvent, onSliderPressed);
		listenHandled(xaml, BTRC_RT_M_UIElementStatics_get_PointerReleasedEvent, onSliderReleased);
		listenHandled(xaml, BTRC_RT_M_UIElementStatics_get_PointerCaptureLostEvent, onSliderReleased);
	}
	return control;
}

void btrcXamlSliderSet(BtrcShimControl* slider, double minimum, double maximum, double step, double value) {
	BtrcXamlControl* xaml = xamlOf(slider);
	if (xaml == NULL) { return; }
	xaml->quiet++;
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Minimum, minimum);
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Maximum, maximum);
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_Slider_put_StepFrequency, step > 0.0 ? step : (maximum - minimum) / 100.0);
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Value, value);
	xaml->quiet--;
}

void btrcXamlSliderSetAccentColor(BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha) {
	BtrcXamlControl* xaml = xamlOf(slider);
	if (xaml != NULL && custom) { setBrush(xaml->element, BTRC_RT_M_Control_put_Foreground, btrcXamlBrush(red, green, blue, alpha)); }
}

void btrcXamlSliderSetTrackColor(BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha) {
	BtrcXamlControl* xaml = xamlOf(slider);
	if (xaml != NULL && custom) { setBrush(xaml->element, BTRC_RT_M_Control_put_Background, btrcXamlBrush(red, green, blue, alpha)); }
}

/* Selects. The list never keeps a person's choice: it reports it and shows
 * what the program says. */

static void onSelectOpened(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	BtrcXamlControl* xaml = context;
	xaml->chose = false;
	push(xaml, BTRC_SHIM_EVENT_CONTROL_SELECT_OPENED, 0, 0.0, NULL);
}

static void onSelectChanged(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	BtrcXamlControl* xaml = context;
	if (xaml->quiet > 0) { return; }
	INT32 index = -1;
	(void)btrcRtGetInt(xaml->element, BTRC_RT_M_Selector_get_SelectedIndex, &index);
	if (index < 0 || index == xaml->shown) { return; }
	xaml->chose = true;
	push(xaml, BTRC_SHIM_EVENT_CONTROL_SELECT_CHOSEN, index, 0.0, NULL);
	xaml->quiet++;
	(void)btrcRtSetInt(xaml->element, BTRC_RT_M_Selector_put_SelectedIndex, xaml->shown);
	xaml->quiet--;
}

static void onSelectClosed(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	BtrcXamlControl* xaml = context;
	if (!xaml->chose) { push(xaml, BTRC_SHIM_EVENT_CONTROL_SELECT_DISMISSED, GetKeyState(VK_ESCAPE) < 0 ? 1 : 0, 0.0, NULL); }
	xaml->chose = false;
}

BtrcShimControl* btrcXamlSelectCreate(unsigned int id) {
	BtrcShimControl* control = make(id, XAML_SELECT, btrcRtCompose(L"Microsoft.UI.Xaml.Controls.ComboBox", BTRC_RT_ComboBoxFactory, BTRC_RT_M_ComboBoxFactory_CreateInstance));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml != NULL) {
		listen(xaml, BTRC_RT_M_ComboBox_add_DropDownOpened, &btrcRtObjectEventHandler, onSelectOpened);
		listen(xaml, BTRC_RT_M_ComboBox_add_DropDownClosed, &btrcRtObjectEventHandler, onSelectClosed);
		listen(xaml, BTRC_RT_M_Selector_add_SelectionChanged, btrcRtIid(BTRC_RT_SelectionChangedEventHandler), onSelectChanged);
	}
	return control;
}

static void* selectItems(BtrcXamlControl* xaml) {
	void* collection = NULL;
	if (FAILED(btrcRtGetObject(xaml->element, BTRC_RT_M_ItemsControl_get_Items, &collection))) { return NULL; }
	void* items = btrcRtObjectVector(collection);
	btrcRtRelease(collection);
	return items;
}

void btrcXamlSelectClear(BtrcShimControl* select) {
	BtrcXamlControl* xaml = xamlOf(select);
	void* items = xaml == NULL ? NULL : selectItems(xaml);
	if (items == NULL) { return; }
	xaml->quiet++;
	(void)btrcRtVectorClear(items);
	xaml->shown = -1;
	xaml->quiet--;
	btrcRtRelease(items);
}

void btrcXamlSelectAppend(BtrcShimControl* select, const char* title, bool enabled) {
	BtrcXamlControl* xaml = xamlOf(select);
	void* items = xaml == NULL ? NULL : selectItems(xaml);
	void* item = items == NULL ? NULL : btrcRtCompose(L"Microsoft.UI.Xaml.Controls.ComboBoxItem", BTRC_RT_ComboBoxItemFactory, BTRC_RT_M_ComboBoxItemFactory_CreateInstance);
	if (item != NULL) {
		void* boxed = btrcRtBoxText(title);
		(void)btrcRtSetObject(item, BTRC_RT_M_ContentControl_put_Content, boxed);
		(void)btrcRtSetBool(item, BTRC_RT_M_Control_put_IsEnabled, enabled);
		btrcRtRelease(boxed);
		xaml->quiet++;
		(void)btrcRtVectorAppend(items, item);
		xaml->quiet--;
	}
	btrcRtRelease(item);
	btrcRtRelease(items);
}

void btrcXamlSelectShow(BtrcShimControl* select, int selected, const char* shown, bool available) {
	BtrcXamlControl* xaml = xamlOf(select);
	if (xaml == NULL) { return; }
	xaml->quiet++;
	xaml->shown = selected;
	(void)btrcRtSetInt(xaml->element, BTRC_RT_M_Selector_put_SelectedIndex, selected);
	(void)btrcRtSetText(xaml->element, BTRC_RT_M_ComboBox_put_PlaceholderText, shown);
	(void)btrcRtSetBool(xaml->element, BTRC_RT_M_Control_put_IsEnabled, available);
	xaml->quiet--;
}

void btrcXamlSelectDismiss(BtrcShimControl* select) {
	BtrcXamlControl* xaml = xamlOf(select);
	if (xaml != NULL) { (void)btrcRtSetBool(xaml->element, BTRC_RT_M_ComboBox_put_IsDropDownOpen, false); }
}

int btrcXamlSelectNaturalWidth(BtrcShimControl* select) {
	BtrcXamlControl* xaml = xamlOf(select);
	return xaml == NULL ? 0 : (int)ceilf(measure(xaml, 0).width);
}

/* Text fields. */

static void onTextChanged(void* context, void* sender, void* args) {
	(void)sender;
	(void)args;
	BtrcXamlControl* xaml = context;
	char* text = NULL;
	if (FAILED(btrcRtGetText(xaml->element, BTRC_RT_M_TextBox_get_Text, &text)) || text == NULL) { return; }
	/* TextChanged comes after the change, even the program's own. */
	if (xaml->programText != NULL && strcmp(text, xaml->programText) == 0) {
		free(xaml->programText);
		xaml->programText = NULL;
	} else {
		push(xaml, BTRC_SHIM_EVENT_CONTROL_TEXT_CHANGED, 0, 0.0, text);
	}
	free(text);
}

static void onTextKey(void* context, void* sender, void* args) {
	(void)sender;
	INT32 key = 0;
	if (FAILED(btrcRtGetInt(args, BTRC_RT_M_KeyRoutedEventArgs_get_Key, &key))) { return; }
	if (key == BTRC_XAML_KEY_ENTER || key == BTRC_XAML_KEY_ESCAPE) {
		push(context, key == BTRC_XAML_KEY_ENTER ? BTRC_SHIM_EVENT_CONTROL_TEXT_ACTIVATED : BTRC_SHIM_EVENT_CONTROL_TEXT_ESCAPED, 0, 0.0, NULL);
		(void)btrcRtSetBool(args, BTRC_RT_M_KeyRoutedEventArgs_put_Handled, true);
	}
}

BtrcShimControl* btrcXamlTextCreate(unsigned int id, const char* text, const char* placeholder) {
	BtrcShimControl* control = make(id, XAML_TEXT, btrcRtCompose(L"Microsoft.UI.Xaml.Controls.TextBox", BTRC_RT_TextBoxFactory, BTRC_RT_M_TextBoxFactory_CreateInstance));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { return control; }
	btrcXamlTextSet(control, text);
	btrcXamlTextSetPlaceholder(control, placeholder);
	listen(xaml, BTRC_RT_M_TextBox_add_TextChanged, btrcRtIid(BTRC_RT_TextChangedEventHandler), onTextChanged);
	listen(xaml, BTRC_RT_M_UIElement_add_KeyDown, btrcRtIid(BTRC_RT_KeyEventHandler), onTextKey);
	return control;
}

void btrcXamlTextSet(BtrcShimControl* field, const char* text) {
	BtrcXamlControl* xaml = xamlOf(field);
	if (xaml == NULL) { return; }
	char* current = NULL;
	(void)btrcRtGetText(xaml->element, BTRC_RT_M_TextBox_get_Text, &current);
	bool same = current != NULL && strcmp(current, text == NULL ? "" : text) == 0;
	free(current);
	if (same) { return; }
	free(xaml->programText);
	xaml->programText = _strdup(text == NULL ? "" : text);
	(void)btrcRtSetText(xaml->element, BTRC_RT_M_TextBox_put_Text, text);
}

void btrcXamlTextSetPlaceholder(BtrcShimControl* field, const char* placeholder) {
	BtrcXamlControl* xaml = xamlOf(field);
	if (xaml != NULL) { (void)btrcRtSetText(xaml->element, BTRC_RT_M_TextBox_put_PlaceholderText, placeholder); }
}

void btrcXamlTextSetAlignment(BtrcShimControl* field, int alignment) {
	BtrcXamlControl* xaml = xamlOf(field);
	static const INT32 aligned[3] = {BTRC_XAML_TEXT_LEFT, BTRC_XAML_TEXT_CENTER, BTRC_XAML_TEXT_RIGHT};
	if (xaml != NULL && alignment >= 0 && alignment <= 2) { (void)btrcRtSetInt(xaml->element, BTRC_RT_M_TextBox_put_TextAlignment, aligned[alignment]); }
}

void btrcXamlTextSetBorderless(BtrcShimControl* field, bool borderless) {
	BtrcXamlControl* xaml = xamlOf(field);
	if (xaml == NULL) { return; }
	setThickness(xaml->element, BTRC_RT_M_Control_put_BorderThickness, borderless ? 0.0 : 1.0);
	if (borderless) { setBrush(xaml->element, BTRC_RT_M_Control_put_Background, btrcXamlBrush(0, 0, 0, 0)); }
}

/* Pictures and fills. */

BtrcShimControl* btrcXamlPictureCreate(unsigned int id) {
	BtrcShimControl* control = make(id, XAML_PICTURE, btrcRtActivate(L"Microsoft.UI.Xaml.Controls.Image"));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml != NULL) { (void)btrcRtSetInt(xaml->element, BTRC_RT_M_Image_put_Stretch, BTRC_XAML_STRETCH_UNIFORM); }
	return control;
}

/* IBufferByteAccess, the raw bytes of a Windows.Storage.Streams.IBuffer. */
static const IID btrcXamlIBufferByteAccess = {0x905a0fef, 0xbc53, 0x11df, {0x8c, 0x49, 0x00, 0x1e, 0x4f, 0xc6, 0x86, 0xda}};

void btrcXamlPictureSet(BtrcShimControl* picture, const unsigned char* pixels, int width, int height) {
	BtrcXamlControl* xaml = xamlOf(picture);
	if (xaml == NULL) { return; }
	if (pixels == NULL || width <= 0 || height <= 0) { (void)btrcRtSetObject(xaml->element, BTRC_RT_M_Image_put_Source, NULL); return; }
	void* bitmaps = btrcRtFactory(L"Microsoft.UI.Xaml.Media.Imaging.WriteableBitmap", BTRC_RT_WriteableBitmapFactory);
	void* bitmap = NULL;
	if (bitmaps != NULL) { (void)((BtrcXamlBitmapFn)btrcRtMethod(bitmaps, BTRC_RT_M_WriteableBitmapFactory_CreateInstanceWithDimensions))(bitmaps, width, height, &bitmap); }
	btrcRtRelease(bitmaps);
	void* buffer = NULL;
	void* access = NULL;
	BYTE* bytes = NULL;
	if (bitmap != NULL && SUCCEEDED(btrcRtGetObject(bitmap, BTRC_RT_M_WriteableBitmap_get_PixelBuffer, &buffer)) && buffer != NULL) {
		IUnknown* unknown = buffer;
		if (SUCCEEDED(unknown->lpVtbl->QueryInterface(unknown, &btrcXamlIBufferByteAccess, &access)) && access != NULL) {
			BtrcRtSlot const* const* table = (BtrcRtSlot const* const*)access;
			(void)((BtrcXamlBytesFn)(*table)[3])(access, &bytes);
		}
	}
	if (bytes != NULL) {
		/* Premultiplied BGRA, as the bitmap stores it. */
		size_t count = (size_t)width * (size_t)height;
		for (size_t index = 0u; index < count; index++) {
			const unsigned char* from = pixels + index * 4u;
			unsigned int alpha = from[3];
			bytes[index * 4u + 0u] = (BYTE)((from[2] * alpha + 127u) / 255u);
			bytes[index * 4u + 1u] = (BYTE)((from[1] * alpha + 127u) / 255u);
			bytes[index * 4u + 2u] = (BYTE)((from[0] * alpha + 127u) / 255u);
			bytes[index * 4u + 3u] = (BYTE)alpha;
		}
		(void)btrcRtCall(bitmap, BTRC_RT_M_WriteableBitmap_Invalidate);
		void* source = btrcRtAs(bitmap, BTRC_RT_ImageSource);
		(void)btrcRtSetObject(xaml->element, BTRC_RT_M_Image_put_Source, source);
		btrcRtRelease(source);
	}
	btrcRtRelease(access);
	btrcRtRelease(buffer);
	btrcRtRelease(bitmap);
}

BtrcShimControl* btrcXamlFillCreate(unsigned int id) { return make(id, XAML_FILL, btrcRtActivate(L"Microsoft.UI.Xaml.Controls.Border")); }

void btrcXamlFillSet(BtrcShimControl* fill, int red, int green, int blue, int alpha, double radius) {
	BtrcXamlControl* xaml = xamlOf(fill);
	if (xaml == NULL) { return; }
	setBrush(xaml->element, BTRC_RT_M_Border_put_Background, btrcXamlBrush(red, green, blue, alpha));
	BtrcRtCornerRadius corners = {radius, radius, radius, radius};
	XAML_STRUCT_CALL(BtrcXamlCornersFn, xaml->element, BTRC_RT_M_Border_put_CornerRadius, corners);
}

void btrcXamlFillSetBorder(BtrcShimControl* fill, int red, int green, int blue, int alpha, double width) {
	BtrcXamlControl* xaml = xamlOf(fill);
	if (xaml == NULL) { return; }
	setBrush(xaml->element, BTRC_RT_M_Border_put_BorderBrush, btrcXamlBrush(red, green, blue, alpha));
	setThickness(xaml->element, BTRC_RT_M_Border_put_BorderThickness, width);
}

/* Scroll bars. */

static void onScroll(void* context, void* sender, void* args) {
	(void)sender;
	BtrcXamlControl* xaml = context;
	double value = 0.0;
	if (SUCCEEDED(btrcRtGetDouble(args, BTRC_RT_M_ScrollEventArgs_get_NewValue, &value))) { push(xaml, BTRC_SHIM_EVENT_CONTROL_SCROLLBAR_CHANGED, xaml->vertical ? 1 : 0, value, NULL); }
}

BtrcShimControl* btrcXamlScrollbarCreate(unsigned int id, bool vertical) {
	BtrcShimControl* control = make(id, XAML_SCROLLBAR, btrcRtActivate(L"Microsoft.UI.Xaml.Controls.Primitives.ScrollBar"));
	BtrcXamlControl* xaml = xamlOf(control);
	if (xaml == NULL) { return control; }
	xaml->vertical = vertical;
	(void)btrcRtSetInt(xaml->element, BTRC_RT_M_ScrollBar_put_Orientation, vertical ? BTRC_XAML_ORIENTATION_VERTICAL : BTRC_XAML_ORIENTATION_HORIZONTAL);
	(void)btrcRtSetInt(xaml->element, BTRC_RT_M_ScrollBar_put_IndicatorMode, BTRC_XAML_SCROLL_MOUSE_INDICATOR);
	listen(xaml, BTRC_RT_M_ScrollBar_add_Scroll, btrcRtIid(BTRC_RT_ScrollEventHandler), onScroll);
	return control;
}

void btrcXamlScrollbarSet(BtrcShimControl* bar, double offset, double viewport, double content) {
	BtrcXamlControl* xaml = xamlOf(bar);
	if (xaml == NULL) { return; }
	double range = content > viewport ? content - viewport : 0.0;
	xaml->quiet++;
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Minimum, 0.0);
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Maximum, range);
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_ScrollBar_put_ViewportSize, viewport);
	(void)btrcRtSetDouble(xaml->element, BTRC_RT_M_RangeBase_put_Value, offset < 0.0 ? 0.0 : (offset > range ? range : offset));
	xaml->quiet--;
}
