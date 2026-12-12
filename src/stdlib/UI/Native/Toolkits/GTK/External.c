/* External controls of the GTK toolkit (ShimExternal.h). A library that
 * makes its own GTK widget, as WebKitGTK does, hands it over and it is
 * placed like any control: the web view is a real WebKitWebView in the
 * window, with GTK's input, focus, accessibility and input methods. Any
 * other library paints into a drawing area, which forwards it the input. */
#include "Gtk.h"

typedef struct External {
	void* state;
	const BtrcShimExternalMethods* methods;
	BtrcShimControl* control;
	bool adopted;
	unsigned char* pixels;
	size_t capacity;
} External;

typedef struct Poller {
	int (*poll)(void* context);
	void* context;
} Poller;

static GArray* pollers;

int btrcGtkRunPollers(void) {
	int wait = -1;
	for (guint index = 0; pollers != NULL && index < pollers->len; index++) {
		Poller poller = g_array_index(pollers, Poller, index);
		int asked = poller.poll(poller.context);
		if (asked >= 0 && (wait < 0 || asked < wait)) { wait = asked; }
	}
	return wait;
}

static void externalRegisterPoller(int (*poll)(void* context), void* context) {
	if (poll == NULL) { return; }
	if (pollers == NULL) { pollers = g_array_new(FALSE, FALSE, sizeof(Poller)); }
	for (guint index = 0; index < pollers->len; index++) {
		Poller known = g_array_index(pollers, Poller, index);
		if (known.poll == poll && known.context == context) { return; }
	}
	Poller poller = {poll, context};
	g_array_append_val(pollers, poller);
}

static void release(void* data) {
	External* external = data;
	if (external->methods->destroy != NULL) { external->methods->destroy(external->state); }
	free(external->pixels);
	free(external);
}

/* The painted picture: straight RGBA from the library, premultiplied for
 * cairo, at the window's pixels. */
static void onDraw(GtkDrawingArea* area, cairo_t* cairo, int width, int height, gpointer data) {
	External* external = data;
	if (external->adopted || external->methods->paint == NULL || width <= 0 || height <= 0) { return; }
	double scale = (double)gtk_widget_get_scale_factor(GTK_WIDGET(area));
	int pixelWidth = (int)ceil(width * scale);
	int pixelHeight = (int)ceil(height * scale);
	size_t stride = (size_t)pixelWidth * 4u;
	size_t length = stride * (size_t)pixelHeight;
	if (length > external->capacity) {
		unsigned char* grown = realloc(external->pixels, length);
		if (grown == NULL) { return; }
		external->pixels = grown;
		external->capacity = length;
	}
	memset(external->pixels, 0, length);
	if (!external->methods->paint(external->state, external->pixels, stride, pixelWidth, pixelHeight)) { return; }
	cairo_surface_t* surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, pixelWidth, pixelHeight);
	if (cairo_surface_status(surface) != CAIRO_STATUS_SUCCESS) {
		cairo_surface_destroy(surface);
		return;
	}
	cairo_surface_flush(surface);
	unsigned char* data32 = cairo_image_surface_get_data(surface);
	int surfaceStride = cairo_image_surface_get_stride(surface);
	for (int row = 0; row < pixelHeight; row++) {
		uint32_t* to = (uint32_t*)(void*)(data32 + (size_t)row * (size_t)surfaceStride);
		const unsigned char* from = external->pixels + (size_t)row * stride;
		for (int column = 0; column < pixelWidth; column++, from += 4) {
			unsigned int alpha = from[3];
			to[column] = (alpha << 24) | (((from[0] * alpha + 127u) / 255u) << 16) | (((from[1] * alpha + 127u) / 255u) << 8) | ((from[2] * alpha + 127u) / 255u);
		}
	}
	cairo_surface_mark_dirty(surface);
	cairo_surface_set_device_scale(surface, scale, scale);
	cairo_set_source_surface(cairo, surface, 0.0, 0.0);
	cairo_paint(cairo);
	cairo_surface_destroy(surface);
}

/* The control's frame in its window's content, as the library is told it. */
static void tellPlace(External* external, bool visible) {
	if (external->adopted || external->methods->place == NULL) { return; }
	GtkWidget* widget = btrcGtkControlWidget(external->control);
	BtrcShimWindow* window = btrcGtkControlWindow(external->control);
	graphene_rect_t bounds = GRAPHENE_RECT_INIT(0.0f, 0.0f, 0.0f, 0.0f);
	if (window != NULL && !gtk_widget_compute_bounds(widget, window->content, &bounds)) { visible = false; }
	double scale = window == NULL ? 1.0 : btrcShimWindowPixelDensity(window);
	external->methods->place(external->state, (int)bounds.origin.x, (int)bounds.origin.y, gtk_widget_get_width(widget), gtk_widget_get_height(widget), visible && window != NULL, scale);
}

static void onResize(GtkDrawingArea* area, int width, int height, gpointer data) {
	(void)area;
	(void)width;
	(void)height;
	tellPlace(data, true);
}

static void onMap(GtkWidget* widget, gpointer data) {
	(void)widget;
	tellPlace(data, true);
}

static void onUnmap(GtkWidget* widget, gpointer data) {
	(void)widget;
	tellPlace(data, false);
}

static unsigned int modifiersOf(GtkEventController* controller) {
	GdkModifierType state = gtk_event_controller_get_current_event_state(controller);
	unsigned int mask = 0;
	if (state & GDK_SHIFT_MASK) { mask |= BTRC_SHIM_MOD_SHIFT; }
	if (state & GDK_CONTROL_MASK) { mask |= BTRC_SHIM_MOD_CTRL; }
	if (state & GDK_ALT_MASK) { mask |= BTRC_SHIM_MOD_ALT; }
	if (state & (GDK_SUPER_MASK | GDK_META_MASK)) { mask |= BTRC_SHIM_MOD_GUI; }
	return mask;
}

static void onMotion(GtkEventControllerMotion* controller, double x, double y, gpointer data) {
	External* external = data;
	if (external->methods->pointer != NULL) { external->methods->pointer(external->state, BTRC_SHIM_EVENT_MOUSE_MOTION, x, y, 0, modifiersOf(GTK_EVENT_CONTROLLER(controller))); }
}

static void onPressed(GtkGestureClick* gesture, int presses, double x, double y, gpointer data) {
	External* external = data;
	(void)presses;
	gtk_widget_grab_focus(btrcGtkControlWidget(external->control));
	if (external->methods->pointer != NULL) { external->methods->pointer(external->state, BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, x, y, gtk_gesture_single_get_current_button(GTK_GESTURE_SINGLE(gesture)), modifiersOf(GTK_EVENT_CONTROLLER(gesture))); }
}

static void onReleased(GtkGestureClick* gesture, int presses, double x, double y, gpointer data) {
	External* external = data;
	(void)presses;
	if (external->methods->pointer != NULL) { external->methods->pointer(external->state, BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, x, y, gtk_gesture_single_get_current_button(GTK_GESTURE_SINGLE(gesture)), modifiersOf(GTK_EVENT_CONTROLLER(gesture))); }
}

static gboolean onScroll(GtkEventControllerScroll* controller, double dx, double dy, gpointer data) {
	External* external = data;
	if (external->methods->scroll == NULL) { return FALSE; }
	bool precise = gtk_event_controller_scroll_get_unit(controller) == GDK_SCROLL_UNIT_SURFACE;
	external->methods->scroll(external->state, 0.0, 0.0, dx, -dy, precise, modifiersOf(GTK_EVENT_CONTROLLER(controller)));
	return TRUE;
}

static gboolean onKeyPressed(GtkEventControllerKey* controller, guint keyval, guint keycode, GdkModifierType state, gpointer data) {
	External* external = data;
	(void)keycode;
	(void)state;
	if (external->methods->key != NULL) { external->methods->key(external->state, BTRC_SHIM_EVENT_KEY_DOWN, 0, 0, modifiersOf(GTK_EVENT_CONTROLLER(controller)), false); }
	gunichar character = gdk_keyval_to_unicode(keyval);
	if (external->methods->text != NULL && character >= 0x20u && character != 0x7fu) {
		char text[8] = {0};
		g_unichar_to_utf8(character, text);
		external->methods->text(external->state, text);
	}
	return TRUE;
}

static void onFocusEnter(GtkEventControllerFocus* controller, gpointer data) {
	External* external = data;
	(void)controller;
	if (external->methods->focus != NULL) { external->methods->focus(external->state, true); }
}

static void onFocusLeave(GtkEventControllerFocus* controller, gpointer data) {
	External* external = data;
	(void)controller;
	if (external->methods->focus != NULL) { external->methods->focus(external->state, false); }
}

static BtrcShimControl* externalCreate(unsigned int id, void* state, const BtrcShimExternalMethods* methods) {
	if (methods == NULL) { return NULL; }
	External* external = calloc(1, sizeof *external);
	if (external == NULL) {
		if (methods->destroy != NULL) { methods->destroy(state); }
		return NULL;
	}
	external->state = state;
	external->methods = methods;
	GtkWidget* area = gtk_drawing_area_new();
	gtk_widget_set_focusable(area, TRUE);
	gtk_drawing_area_set_draw_func(GTK_DRAWING_AREA(area), onDraw, external, NULL);
	g_signal_connect(area, "resize", G_CALLBACK(onResize), external);
	g_signal_connect(area, "map", G_CALLBACK(onMap), external);
	g_signal_connect(area, "unmap", G_CALLBACK(onUnmap), external);
	GtkEventController* motion = gtk_event_controller_motion_new();
	g_signal_connect(motion, "motion", G_CALLBACK(onMotion), external);
	gtk_widget_add_controller(area, motion);
	GtkGesture* click = gtk_gesture_click_new();
	gtk_gesture_single_set_button(GTK_GESTURE_SINGLE(click), 0);
	g_signal_connect(click, "pressed", G_CALLBACK(onPressed), external);
	g_signal_connect(click, "released", G_CALLBACK(onReleased), external);
	gtk_widget_add_controller(area, GTK_EVENT_CONTROLLER(click));
	GtkEventController* scroll = gtk_event_controller_scroll_new(GTK_EVENT_CONTROLLER_SCROLL_BOTH_AXES);
	g_signal_connect(scroll, "scroll", G_CALLBACK(onScroll), external);
	gtk_widget_add_controller(area, scroll);
	GtkEventController* keys = gtk_event_controller_key_new();
	g_signal_connect(keys, "key-pressed", G_CALLBACK(onKeyPressed), external);
	gtk_widget_add_controller(area, keys);
	GtkEventController* focus = gtk_event_controller_focus_new();
	g_signal_connect(focus, "enter", G_CALLBACK(onFocusEnter), external);
	g_signal_connect(focus, "leave", G_CALLBACK(onFocusLeave), external);
	gtk_widget_add_controller(area, focus);
	external->control = btrcGtkControlNew(id, area);
	if (external->control == NULL) {
		release(external);
		return NULL;
	}
	btrcGtkControlOnDestroy(external->control, release, external);
	return external->control;
}

static void* externalState(BtrcShimControl* control) {
	External* external = btrcGtkControlState(control);
	return external == NULL ? NULL : external->state;
}

static void externalMarkDirty(BtrcShimControl* control) {
	External* external = btrcGtkControlState(control);
	if (external != NULL && !external->adopted) { gtk_widget_queue_draw(btrcGtkControlWidget(control)); }
}

static void externalPushText(BtrcShimControl* control, unsigned int type, int data, const char* text) {
	if (!btrcGtkControlClosed(control)) { btrcGtkControlPushText(control, type, data, text); }
}

/* The library's widget takes the drawing area's place in the slot. */
static bool externalAdoptWidget(BtrcShimControl* control, void* widget) {
	External* external = btrcGtkControlState(control);
	if (external == NULL || widget == NULL || !GTK_IS_WIDGET(widget)) { return false; }
	external->adopted = true;
	btrcGtkControlReplaceWidget(control, GTK_WIDGET(widget));
	return true;
}

const BtrcShimExternalFamily btrcGtkExternalFamily = {
	.size = sizeof(BtrcShimExternalFamily),
	.externalCreate = externalCreate,
	.externalState = externalState,
	.externalMarkDirty = externalMarkDirty,
	.externalPushText = externalPushText,
	.externalRegisterPoller = externalRegisterPoller,
	.externalAdoptWidget = externalAdoptWidget,
};
