/* The canvas control of the Qt toolkit (Canvas2D.h): a widget that keeps
 * the recorded drawing and replays it through QPainter whenever Qt paints
 * it, at the window's scale. Text is Qt's, in the desktop's font. */
#include "Qt.h"
#include <QtGui/QFontDatabase>
#include <QtGui/QFontMetricsF>
#include <QtGui/QLinearGradient>
#include <QtGui/QPainter>
#include <QtGui/QPainterPath>
#include <QtGui/QRadialGradient>
#include <math.h>
/* The list's own code, compiled here so that it stays inside the module:
 * the program may carry its own copy under the same names. */
#pragma GCC visibility push(hidden)
#include "../../Canvas2DList.c"
#pragma GCC visibility pop

namespace {

class Canvas;

struct Painter {
	Canvas* canvas;
	QPainter* painter;
	QBrush fill;
	QBrush stroke;
	double width;
};

class Canvas : public QWidget {
public:
	Canvas() {
		setAttribute(Qt::WA_TransparentForMouseEvents);
		setAttribute(Qt::WA_NoSystemBackground);
	}
	~Canvas() override { btrcCanvasListReset(&list); }
	BtrcCanvasList list = {};
	/* The images as Qt images, made the first time each is drawn. */
	QImage images[BTRC_CANVAS_IMAGE_LIMIT];

protected:
	void paintEvent(QPaintEvent* event) override;
};

void save(void* context) { static_cast<Painter*>(context)->painter->save(); }

void restore(void* context) { static_cast<Painter*>(context)->painter->restore(); }

void transform(void* context, const double m[6]) { static_cast<Painter*>(context)->painter->setTransform(QTransform(m[0], m[1], m[2], m[3], m[4], m[5]), true); }

/* The shape as a path. A quadratic step is Qt's own quadTo. */
QPainterPath pathOf(const BtrcCanvasShape* shape) {
	QPainterPath path;
	path.setFillRule(Qt::WindingFill);
	if (shape->kind == BTRC_CANVAS_RECT) {
		path.addRect(QRectF(shape->x, shape->y, shape->width, shape->height));
		return path;
	}
	if (shape->kind == BTRC_CANVAS_ROUNDED_RECT) {
		path.addRoundedRect(QRectF(shape->x, shape->y, shape->width, shape->height), shape->radius, shape->radius);
		return path;
	}
	const double* s = shape->steps;
	for (int at = 0; at < shape->stepCount;) {
		switch ((int)s[at]) {
		case BTRC_CANVAS_MOVE:
			path.moveTo(s[at + 1], s[at + 2]);
			at += 3;
			break;
		case BTRC_CANVAS_LINE:
			path.lineTo(s[at + 1], s[at + 2]);
			at += 3;
			break;
		case BTRC_CANVAS_QUAD:
			path.quadTo(s[at + 1], s[at + 2], s[at + 3], s[at + 4]);
			at += 5;
			break;
		case BTRC_CANVAS_CUBIC:
			path.cubicTo(s[at + 1], s[at + 2], s[at + 3], s[at + 4], s[at + 5], s[at + 6]);
			at += 7;
			break;
		default:
			path.closeSubpath();
			at += 1;
			break;
		}
	}
	return path;
}

void clip(void* context, const BtrcCanvasShape* shape) { static_cast<Painter*>(context)->painter->setClipPath(pathOf(shape), Qt::IntersectClip); }

QColor colorOf(const double rgba[4]) { return QColor((int)lround(rgba[0]), (int)lround(rgba[1]), (int)lround(rgba[2]), (int)lround(rgba[3])); }

void fillColor(void* context, const double rgba[4]) { static_cast<Painter*>(context)->fill = QBrush(colorOf(rgba)); }

/* A gradient carries on in its end colours beyond its ends. */
void addStops(QGradient& gradient, const BtrcCanvasStop* stops, int count) {
	for (int index = 0; index < count; index++) { gradient.setColorAt(stops[index].offset, QColor((int)lround(stops[index].red), (int)lround(stops[index].green), (int)lround(stops[index].blue), (int)lround(stops[index].alpha))); }
	gradient.setSpread(QGradient::PadSpread);
}

void fillLinear(void* context, const double line[4], const BtrcCanvasStop* stops, int count) {
	QLinearGradient gradient(line[0], line[1], line[2], line[3]);
	addStops(gradient, stops, count);
	static_cast<Painter*>(context)->fill = QBrush(gradient);
}

void fillRadial(void* context, const double circle[3], const BtrcCanvasStop* stops, int count) {
	QRadialGradient gradient(circle[0], circle[1], circle[2]);
	addStops(gradient, stops, count);
	static_cast<Painter*>(context)->fill = QBrush(gradient);
}

void strokeColor(void* context, const double rgba[4]) { static_cast<Painter*>(context)->stroke = QBrush(colorOf(rgba)); }

void strokeWidth(void* context, double width) { static_cast<Painter*>(context)->width = width; }

void fill(void* context, const BtrcCanvasShape* shape) {
	auto* painter = static_cast<Painter*>(context);
	painter->painter->fillPath(pathOf(shape), painter->fill);
}

void stroke(void* context, const BtrcCanvasShape* shape) {
	auto* painter = static_cast<Painter*>(context);
	painter->painter->strokePath(pathOf(shape), QPen(painter->stroke, painter->width, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
}

/* One line of text in the desktop's font, its top at y, in the fill. */
void text(void* context, const char* utf8, double x, double y, double size, int weight) {
	auto* painter = static_cast<Painter*>(context);
	QFont font = QFontDatabase::systemFont(QFontDatabase::GeneralFont);
	font.setPointSizeF(size * 72.0 / painter->canvas->logicalDpiY());
	font.setWeight((QFont::Weight)qBound(100, weight, 900));
	QString run = QString::fromUtf8(utf8);
	QPainterPath path;
	path.addText(QPointF(x, y + QFontMetricsF(font, painter->canvas).ascent()), font, run);
	painter->painter->fillPath(path, painter->fill);
}

void image(void* context, int index, const BtrcCanvasImage* picture, double x, double y, double width, double height) {
	auto* painter = static_cast<Painter*>(context);
	if (picture->width <= 0 || picture->height <= 0) { return; }
	QImage& converted = painter->canvas->images[index];
	if (converted.isNull()) { converted = btrcQtImage(picture->pixels, picture->width, picture->height); }
	painter->painter->drawImage(QRectF(x, y, width, height), converted);
}

void Canvas::paintEvent(QPaintEvent* event) {
	(void)event;
	if (!list.checked) { return; }
	QPainter painter(this);
	painter.setRenderHints(QPainter::Antialiasing | QPainter::SmoothPixmapTransform | QPainter::TextAntialiasing);
	Painter state = {this, &painter, QBrush(Qt::black), QBrush(Qt::black), 1.0};
	BtrcCanvasPainter calls = {&state, save, restore, transform, clip, fillColor, fillLinear, fillRadial, strokeColor, strokeWidth, fill, stroke, text, image};
	btrcCanvasListReplay(&list, &calls);
}

/* The canvas behind a control: the record keeps it as the control's state. */
Canvas* canvasOf(BtrcShimControl* control) { return static_cast<Canvas*>(btrcQtControlState(control)); }

void forgetImages(Canvas* canvas) {
	for (QImage& image : canvas->images) { image = QImage(); }
}

BtrcShimControl* canvasCreate(unsigned int id) {
	auto* canvas = new Canvas;
	BtrcShimControl* control = btrcQtControlNew(id, canvas);
	btrcQtControlOnDestroy(control, nullptr, canvas);
	return control;
}

void canvasBegin(BtrcShimControl* control) {
	Canvas* canvas = canvasOf(control);
	forgetImages(canvas);
	btrcCanvasListReset(&canvas->list);
}

void canvasNumber(BtrcShimControl* control, double value) { btrcCanvasListNumber(&canvasOf(control)->list, value); }

void canvasImage(BtrcShimControl* control, const unsigned char* rgba, int width, int height) { btrcCanvasListImage(&canvasOf(control)->list, rgba, width, height); }

bool canvasEnd(BtrcShimControl* control) {
	Canvas* canvas = canvasOf(control);
	bool accepted = btrcCanvasListCheck(&canvas->list);
	canvas->update();
	return accepted;
}

} // namespace

const BtrcShimCanvasFamily btrcQtCanvasFamily = {
	.size = sizeof(BtrcShimCanvasFamily),
	.canvasCreate = canvasCreate,
	.canvasBegin = canvasBegin,
	.canvasNumber = canvasNumber,
	.canvasImage = canvasImage,
	.canvasEnd = canvasEnd,
};
