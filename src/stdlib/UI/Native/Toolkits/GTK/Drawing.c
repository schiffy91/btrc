/* The canvas control of the GTK toolkit (Canvas2D.h): a drawing area that
 * keeps the recorded drawing and replays it through cairo, with text
 * through Pango, whenever GTK draws it. GTK redraws it at the window's
 * scale itself. */
#include "Gtk.h"
/* The list's own code, compiled here so that it stays inside the module:
 * the program may carry its own copy under the same names. */
#pragma GCC visibility push(hidden)
#include "../../Canvas2DList.c"
#pragma GCC visibility pop

typedef struct Canvas {
	BtrcCanvasList list;
	/* The images as cairo surfaces, made the first time each is drawn. */
	cairo_surface_t* surfaces[BTRC_CANVAS_IMAGE_LIMIT];
	GtkWidget* area;
} Canvas;

typedef struct Painter {
	Canvas* canvas;
	cairo_t* cairo;
	cairo_pattern_t* fill;
	cairo_pattern_t* stroke;
	PangoContext* text;
} Painter;

static void forgetSurfaces(Canvas* canvas) {
	for (int index = 0; index < BTRC_CANVAS_IMAGE_LIMIT; index++) {
		if (canvas->surfaces[index] != NULL) {
			cairo_surface_destroy(canvas->surfaces[index]);
			canvas->surfaces[index] = NULL;
		}
	}
}

static void save(void* context) { cairo_save(((Painter*)context)->cairo); }

static void restore(void* context) { cairo_restore(((Painter*)context)->cairo); }

static void transform(void* context, const double m[6]) {
	cairo_matrix_t matrix;
	cairo_matrix_init(&matrix, m[0], m[1], m[2], m[3], m[4], m[5]);
	cairo_transform(((Painter*)context)->cairo, &matrix);
}

static void roundedRectangle(cairo_t* cairo, double x, double y, double width, double height, double radius) {
	if (radius <= 0.0) {
		cairo_rectangle(cairo, x, y, width, height);
		return;
	}
	cairo_new_sub_path(cairo);
	cairo_arc(cairo, x + width - radius, y + radius, radius, -G_PI_2, 0.0);
	cairo_arc(cairo, x + width - radius, y + height - radius, radius, 0.0, G_PI_2);
	cairo_arc(cairo, x + radius, y + height - radius, radius, G_PI_2, G_PI);
	cairo_arc(cairo, x + radius, y + radius, radius, G_PI, 3.0 * G_PI_2);
	cairo_close_path(cairo);
}

/* Replace the current path with the shape. A quadratic step becomes the
 * cubic that draws the same curve. */
static void trace(cairo_t* cairo, const BtrcCanvasShape* shape) {
	cairo_new_path(cairo);
	if (shape->kind == BTRC_CANVAS_RECT) {
		cairo_rectangle(cairo, shape->x, shape->y, shape->width, shape->height);
		return;
	}
	if (shape->kind == BTRC_CANVAS_ROUNDED_RECT) {
		roundedRectangle(cairo, shape->x, shape->y, shape->width, shape->height, shape->radius);
		return;
	}
	const double* s = shape->steps;
	for (int at = 0; at < shape->stepCount;) {
		switch ((int)s[at]) {
		case BTRC_CANVAS_MOVE:
			cairo_move_to(cairo, s[at + 1], s[at + 2]);
			at += 3;
			break;
		case BTRC_CANVAS_LINE:
			cairo_line_to(cairo, s[at + 1], s[at + 2]);
			at += 3;
			break;
		case BTRC_CANVAS_QUAD: {
			double x0 = 0.0;
			double y0 = 0.0;
			if (cairo_has_current_point(cairo)) { cairo_get_current_point(cairo, &x0, &y0); }
			double cx = s[at + 1];
			double cy = s[at + 2];
			double x = s[at + 3];
			double y = s[at + 4];
			cairo_curve_to(cairo, x0 + 2.0 / 3.0 * (cx - x0), y0 + 2.0 / 3.0 * (cy - y0), x + 2.0 / 3.0 * (cx - x), y + 2.0 / 3.0 * (cy - y), x, y);
			at += 5;
			break;
		}
		case BTRC_CANVAS_CUBIC:
			cairo_curve_to(cairo, s[at + 1], s[at + 2], s[at + 3], s[at + 4], s[at + 5], s[at + 6]);
			at += 7;
			break;
		default:
			cairo_close_path(cairo);
			at += 1;
			break;
		}
	}
}

static void clip(void* context, const BtrcCanvasShape* shape) {
	Painter* painter = context;
	trace(painter->cairo, shape);
	cairo_clip(painter->cairo);
}

static void replace(cairo_pattern_t** slot, cairo_pattern_t* pattern) {
	if (*slot != NULL) { cairo_pattern_destroy(*slot); }
	*slot = pattern;
}

static cairo_pattern_t* solid(const double rgba[4]) { return cairo_pattern_create_rgba(rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, rgba[3] / 255.0); }

static void fillColor(void* context, const double rgba[4]) { replace(&((Painter*)context)->fill, solid(rgba)); }

/* A gradient carries on in its end colours beyond its ends. */
static void addStops(cairo_pattern_t* pattern, const BtrcCanvasStop* stops, int count) {
	for (int index = 0; index < count; index++) { cairo_pattern_add_color_stop_rgba(pattern, stops[index].offset, stops[index].red / 255.0, stops[index].green / 255.0, stops[index].blue / 255.0, stops[index].alpha / 255.0); }
	cairo_pattern_set_extend(pattern, CAIRO_EXTEND_PAD);
}

static void fillLinear(void* context, const double line[4], const BtrcCanvasStop* stops, int count) {
	cairo_pattern_t* pattern = cairo_pattern_create_linear(line[0], line[1], line[2], line[3]);
	addStops(pattern, stops, count);
	replace(&((Painter*)context)->fill, pattern);
}

static void fillRadial(void* context, const double circle[3], const BtrcCanvasStop* stops, int count) {
	cairo_pattern_t* pattern = cairo_pattern_create_radial(circle[0], circle[1], 0.0, circle[0], circle[1], circle[2]);
	addStops(pattern, stops, count);
	replace(&((Painter*)context)->fill, pattern);
}

static void strokeColor(void* context, const double rgba[4]) { replace(&((Painter*)context)->stroke, solid(rgba)); }

static void strokeWidth(void* context, double width) { cairo_set_line_width(((Painter*)context)->cairo, width); }

static void fill(void* context, const BtrcCanvasShape* shape) {
	Painter* painter = context;
	trace(painter->cairo, shape);
	cairo_set_source(painter->cairo, painter->fill);
	cairo_fill(painter->cairo);
}

static void stroke(void* context, const BtrcCanvasShape* shape) {
	Painter* painter = context;
	trace(painter->cairo, shape);
	cairo_set_source(painter->cairo, painter->stroke);
	cairo_stroke(painter->cairo);
}

/* One line of text in the desktop's sans face, its top at y, in the fill. */
static void text(void* context, const char* utf8, double x, double y, double size, int weight) {
	Painter* painter = context;
	if (!(size > 0.0)) { return; }
	PangoFontDescription* font = pango_font_description_from_string("Sans");
	pango_font_description_set_absolute_size(font, size * PANGO_SCALE);
	pango_font_description_set_weight(font, (PangoWeight)CLAMP(weight, 100, 1000));
	PangoLayout* layout = pango_layout_new(painter->text);
	pango_layout_set_font_description(layout, font);
	pango_layout_set_text(layout, utf8, -1);
	PangoFontMetrics* metrics = pango_context_get_metrics(painter->text, font, NULL);
	double ascent = (double)pango_font_metrics_get_ascent(metrics) / PANGO_SCALE;
	pango_font_metrics_unref(metrics);
	cairo_move_to(painter->cairo, x, y + ascent);
	cairo_set_source(painter->cairo, painter->fill);
	pango_cairo_show_layout_line(painter->cairo, pango_layout_get_line_readonly(layout, 0));
	cairo_new_path(painter->cairo);
	g_object_unref(layout);
	pango_font_description_free(font);
}

/* cairo's images are premultiplied native-endian ARGB words. */
static cairo_surface_t* surfaceOf(const BtrcCanvasImage* image) {
	cairo_surface_t* surface = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, image->width, image->height);
	if (cairo_surface_status(surface) != CAIRO_STATUS_SUCCESS) { return surface; }
	cairo_surface_flush(surface);
	unsigned char* data = cairo_image_surface_get_data(surface);
	int stride = cairo_image_surface_get_stride(surface);
	for (int row = 0; row < image->height; row++) {
		uint32_t* to = (uint32_t*)(void*)(data + (size_t)row * (size_t)stride);
		const unsigned char* from = image->pixels + (size_t)row * (size_t)image->width * 4u;
		for (int column = 0; column < image->width; column++) {
			unsigned int alpha = from[3];
			unsigned int red = (from[0] * alpha + 127u) / 255u;
			unsigned int green = (from[1] * alpha + 127u) / 255u;
			unsigned int blue = (from[2] * alpha + 127u) / 255u;
			to[column] = (alpha << 24) | (red << 16) | (green << 8) | blue;
			from += 4;
		}
	}
	cairo_surface_mark_dirty(surface);
	return surface;
}

static void image(void* context, int index, const BtrcCanvasImage* picture, double x, double y, double width, double height) {
	Painter* painter = context;
	if (picture->width <= 0 || picture->height <= 0) { return; }
	cairo_surface_t* surface = painter->canvas->surfaces[index];
	if (surface == NULL) {
		surface = surfaceOf(picture);
		painter->canvas->surfaces[index] = surface;
	}
	if (cairo_surface_status(surface) != CAIRO_STATUS_SUCCESS) { return; }
	cairo_save(painter->cairo);
	cairo_translate(painter->cairo, x, y);
	cairo_scale(painter->cairo, width / picture->width, height / picture->height);
	cairo_set_source_surface(painter->cairo, surface, 0.0, 0.0);
	cairo_pattern_set_filter(cairo_get_source(painter->cairo), CAIRO_FILTER_GOOD);
	cairo_pattern_set_extend(cairo_get_source(painter->cairo), CAIRO_EXTEND_PAD);
	cairo_rectangle(painter->cairo, 0.0, 0.0, picture->width, picture->height);
	cairo_fill(painter->cairo);
	cairo_restore(painter->cairo);
}

static void onDraw(GtkDrawingArea* area, cairo_t* cairo, int width, int height, gpointer data) {
	Canvas* canvas = data;
	(void)width;
	(void)height;
	if (!canvas->list.checked) { return; }
	Painter painter = {
		.canvas = canvas,
		.cairo = cairo,
		.fill = cairo_pattern_create_rgba(0.0, 0.0, 0.0, 1.0),
		.stroke = cairo_pattern_create_rgba(0.0, 0.0, 0.0, 1.0),
		.text = gtk_widget_create_pango_context(GTK_WIDGET(area)),
	};
	cairo_save(cairo);
	cairo_set_line_join(cairo, CAIRO_LINE_JOIN_ROUND);
	cairo_set_line_cap(cairo, CAIRO_LINE_CAP_ROUND);
	cairo_set_line_width(cairo, 1.0);
	cairo_set_fill_rule(cairo, CAIRO_FILL_RULE_WINDING);
	BtrcCanvasPainter calls = {&painter, save, restore, transform, clip, fillColor, fillLinear, fillRadial, strokeColor, strokeWidth, fill, stroke, text, image};
	btrcCanvasListReplay(&canvas->list, &calls);
	cairo_restore(cairo);
	cairo_pattern_destroy(painter.fill);
	cairo_pattern_destroy(painter.stroke);
	g_object_unref(painter.text);
}

static void release(void* state) {
	Canvas* canvas = state;
	forgetSurfaces(canvas);
	btrcCanvasListReset(&canvas->list);
	free(canvas);
}

static BtrcShimControl* canvasCreate(unsigned int id) {
	Canvas* canvas = calloc(1, sizeof *canvas);
	if (canvas == NULL) { return NULL; }
	canvas->area = gtk_drawing_area_new();
	gtk_widget_set_can_target(canvas->area, FALSE);
	gtk_drawing_area_set_draw_func(GTK_DRAWING_AREA(canvas->area), onDraw, canvas, NULL);
	BtrcShimControl* control = btrcGtkControlNew(id, canvas->area);
	if (control == NULL) {
		free(canvas);
		return NULL;
	}
	btrcGtkControlOnDestroy(control, release, canvas);
	return control;
}

static void canvasBegin(BtrcShimControl* control) {
	Canvas* canvas = btrcGtkControlState(control);
	if (canvas == NULL) { return; }
	forgetSurfaces(canvas);
	btrcCanvasListReset(&canvas->list);
}

static void canvasNumber(BtrcShimControl* control, double value) {
	Canvas* canvas = btrcGtkControlState(control);
	if (canvas != NULL) { btrcCanvasListNumber(&canvas->list, value); }
}

static void canvasImage(BtrcShimControl* control, const unsigned char* rgba, int width, int height) {
	Canvas* canvas = btrcGtkControlState(control);
	if (canvas != NULL) { btrcCanvasListImage(&canvas->list, rgba, width, height); }
}

static bool canvasEnd(BtrcShimControl* control) {
	Canvas* canvas = btrcGtkControlState(control);
	if (canvas == NULL) { return false; }
	bool accepted = btrcCanvasListCheck(&canvas->list);
	gtk_widget_queue_draw(canvas->area);
	return accepted;
}

const BtrcShimCanvasFamily btrcGtkCanvasFamily = {
	.size = sizeof(BtrcShimCanvasFamily),
	.canvasCreate = canvasCreate,
	.canvasBegin = canvasBegin,
	.canvasNumber = canvasNumber,
	.canvasImage = canvasImage,
	.canvasEnd = canvasEnd,
};
