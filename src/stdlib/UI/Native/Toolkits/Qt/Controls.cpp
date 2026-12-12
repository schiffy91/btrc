/* The Qt toolkit's native controls (ShimControls.h) and where they sit.
 *
 * Each control is a Qt widget inside a slot: the slot is a child of the
 * window's canvas with the visible part of the control's frame, so Qt clips
 * the control to what its ancestors show, and the control keeps its whole
 * frame inside it. A hole placed after a slot is cut out of the slot's
 * mask, so the drawn content below the window shows through. Qt's style
 * draws every control; only colours BTRC chooses reach a palette. */
#include "Qt.h"
#include <QtCore/QTimer>
#include <QtGui/QFontMetrics>
#include <QtGui/QKeyEvent>
#include <QtGui/QPainter>
#include <QtGui/QPainterPath>
#include <QtGui/QStandardItemModel>
#include <QtWidgets/QAbstractItemView>
#include <QtWidgets/QApplication>
#include <QtWidgets/QComboBox>
#include <QtWidgets/QLabel>
#include <QtWidgets/QLineEdit>
#include <QtWidgets/QProgressBar>
#include <QtWidgets/QPushButton>
#include <QtWidgets/QScrollBar>
#include <QtWidgets/QSlider>
#include <QtWidgets/QStyleOption>
#include <QtWidgets/QStylePainter>
#include <QtWidgets/QVBoxLayout>
#include <math.h>

namespace {

enum Shape { SHAPE_LINE, SHAPE_TRIANGLE, SHAPE_RECTANGLE, SHAPE_CIRCLE };

struct SymbolShape {
	int kind;
	double a, b, c, d, e, f, width;
};

/* A slider's and a scroll bar's values are whole numbers to Qt: a slider
 * spans this many steps, and a scroll bar counts hundredths of a point. */
constexpr int sliderSpan = 10000;
constexpr double scrollScale = 100.0;

} // namespace

struct BtrcShimControl {
	unsigned int id = 0;
	QWidget* widget = nullptr;
	QWidget* slot = nullptr;
	/* Where BTRC put the widget in its slot. */
	QRect frame;
	BtrcShimWindow* window = nullptr;
	void (*release)(void* state) = nullptr;
	void* state = nullptr;
	bool enabled = true;
	bool wantsFocus = false;
	/* A button. */
	bool selected = false;
	bool transparent = false;
	double symbolSize = 0.0;
	QList<SymbolShape> shapes;
	/* A select. */
	QString shown;
	int marked = -1;
	bool available = true;
	bool open = false;
	bool chose = false;
	bool escaped = false;
	/* A slider. */
	double minimum = 0.0;
	double maximum = 1.0;
	double value = 0.0;
	/* A level. */
	double warning = 1.0;
	double critical = 1.0;
	/* A picture and a fill. */
	QImage picture;
	QColor fill;
	QColor border;
	double radius = 0.0;
	double borderWidth = 0.0;
	/* A scroll bar. */
	bool vertical = false;
};

namespace {

class Slot : public QWidget {
public:
	explicit Slot(BtrcShimControl* owner) : control(owner) { setAttribute(Qt::WA_NoSystemBackground); }
	BtrcShimControl* control;
};

/* Some widgets size themselves when their content changes (a combo box
 * that fits its items): BTRC's frame wins. */
class Keeper : public QObject {
public:
	explicit Keeper(BtrcShimControl* owner) : QObject(owner->widget), control(owner) {}
	BtrcShimControl* control;

protected:
	bool eventFilter(QObject* object, QEvent* event) override {
		if ((event->type() == QEvent::Resize || event->type() == QEvent::Move) && control->frame.isValid()) {
			auto* widget = static_cast<QWidget*>(object);
			if (widget->geometry() != control->frame) { widget->setGeometry(control->frame); }
		}
		return false;
	}
};

void push(BtrcShimControl* control, unsigned int type, int data = 0) { btrcQtControlPush(control, type, data); }

/* Reports a control gaining and losing the keyboard, and Escape. */
class Watcher : public QObject {
public:
	Watcher(BtrcShimControl* owner, QObject* parent, bool reportsFocus = true) : QObject(parent), control(owner), focus(reportsFocus) {}
	BtrcShimControl* control;
	bool focus;
	/* What was last reported. */
	bool focused = false;
	void (*escape)(BtrcShimControl* control) = nullptr;

protected:
	bool eventFilter(QObject* object, QEvent* event) override {
		(void)object;
		/* A popup (a select's list, a menu) takes the keyboard for a while
		 * without the control losing it: it has it again when the popup goes. */
		if (focus && event->type() == QEvent::FocusIn && !focused) {
			focused = true;
			push(control, BTRC_SHIM_EVENT_CONTROL_FOCUS_GAINED);
		} else if (focus && event->type() == QEvent::FocusOut && focused && QApplication::activePopupWidget() == nullptr) {
			focused = false;
			push(control, BTRC_SHIM_EVENT_CONTROL_FOCUS_LOST);
		}
		else if (event->type() == QEvent::KeyPress && escape != nullptr && static_cast<QKeyEvent*>(event)->key() == Qt::Key_Escape) {
			escape(control);
			return true;
		}
		return false;
	}
};

Watcher* watch(BtrcShimControl* control) {
	auto* watcher = new Watcher(control, control->widget);
	control->widget->installEventFilter(watcher);
	return watcher;
}

QColor colorOf(int red, int green, int blue, int alpha) { return QColor(qBound(0, red, 255), qBound(0, green, 255), qBound(0, blue, 255), qBound(0, alpha, 255)); }

/* Recolour one role of a widget's palette, or give the role back to the style. */
void recolor(QWidget* widget, QPalette::ColorRole role, bool custom, QColor color) {
	QPalette palette = widget->palette();
	if (custom) { palette.setColor(role, color); }
	else { palette.setColor(role, QApplication::palette(widget).color(role)); }
	widget->setPalette(palette);
}

QRect rounded(QRectF rect) { return QRect(QPoint((int)lround(rect.left()), (int)lround(rect.top())), QPoint((int)lround(rect.right()) - 1, (int)lround(rect.bottom()) - 1)); }

/* A button that draws nothing while it is transparent, and keeps the state
 * BTRC gives it however it is clicked. */
class Button : public QPushButton {
public:
	explicit Button(BtrcShimControl* owner) : control(owner) {}
	BtrcShimControl* control;

	/* Qt's styles give a titled button a least width, and a symbol beside a
	 * short title would fit inside it: the symbol's room comes on top of the
	 * title's, so a symbol always widens the button. */
	QSize sizeHint() const override {
		QSize hint = QPushButton::sizeHint();
		if (icon().isNull() || text().isEmpty()) { return hint; }
		QStyleOptionButton option;
		initStyleOption(&option);
		option.icon = QIcon();
		option.iconSize = QSize();
		QSize title = style()->sizeFromContents(QStyle::CT_PushButton, &option, fontMetrics().size(Qt::TextShowMnemonic, text()), this);
		return QSize(qMax(hint.width(), title.width() + iconSize().width() + 4), hint.height());
	}

protected:
	void paintEvent(QPaintEvent* event) override {
		if (!control->transparent) { QPushButton::paintEvent(event); }
	}
	void changeEvent(QEvent* event) override {
		QPushButton::changeEvent(event);
		if (event->type() == QEvent::PaletteChange || event->type() == QEvent::StyleChange) { refreshSymbol(); }
	}

public:
	/* The symbol is drawn in the text's colour at the screen's pixels. */
	void refreshSymbol() {
		if (control == nullptr) { return; }
		if (control->symbolSize <= 0.0) {
			setIcon(QIcon());
			return;
		}
		double scale = devicePixelRatioF();
		int side = (int)ceil(control->symbolSize * scale);
		QPixmap pixmap(side, side);
		pixmap.fill(Qt::transparent);
		{
			QPainter painter(&pixmap);
			painter.setRenderHint(QPainter::Antialiasing);
			painter.scale(scale, scale);
			QColor ink = palette().color(QPalette::ButtonText);
			for (const SymbolShape& shape : control->shapes) {
				QPainterPath path;
				if (shape.kind == SHAPE_LINE) {
					path.moveTo(shape.a, shape.b);
					path.lineTo(shape.c, shape.d);
				} else if (shape.kind == SHAPE_TRIANGLE) {
					path.moveTo(shape.a, shape.b);
					path.lineTo(shape.c, shape.d);
					path.lineTo(shape.e, shape.f);
					path.closeSubpath();
				} else if (shape.kind == SHAPE_RECTANGLE) {
					path.addRoundedRect(QRectF(shape.a, shape.b, shape.c, shape.d), shape.e, shape.e);
				} else {
					path.addEllipse(QPointF(shape.a, shape.b), shape.c, shape.c);
				}
				if (shape.width > 0.0) { painter.strokePath(path, QPen(ink, shape.width, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin)); }
				else { painter.fillPath(path, ink); }
			}
		}
		pixmap.setDevicePixelRatio(scale);
		setIcon(QIcon(pixmap));
		setIconSize(QSize((int)ceil(control->symbolSize), (int)ceil(control->symbolSize)));
	}
};

/* A select shows the text BTRC gives it, which need not be one of its
 * items, and never changes what it shows itself. */
class Select : public QComboBox {
public:
	explicit Select(BtrcShimControl* owner) : control(owner) {}
	BtrcShimControl* control;
	bool pressed = false;

	void showPopup() override {
		control->open = true;
		control->chose = false;
		control->escaped = false;
		push(control, BTRC_SHIM_EVENT_CONTROL_SELECT_OPENED);
		QComboBox::showPopup();
	}

	/* Qt closes the list before it reports the choice: the dismissal waits
	 * for the loop's next turn, so a choice comes first. */
	void hidePopup() override {
		QComboBox::hidePopup();
		if (!control->open) { return; }
		control->open = false;
		QPointer<Select> self(this);
		QTimer::singleShot(0, this, [self] {
			if (self != nullptr) { push(self->control, BTRC_SHIM_EVENT_CONTROL_SELECT_DISMISSED, self->control->escaped ? 1 : 0); }
		});
	}

protected:
	/* The list opens on a click, as GTK's and the web's do: Qt's own opens
	 * on the press and closes again when a held button comes up outside the
	 * list, which a press that only lingers would do. */
	void mousePressEvent(QMouseEvent* event) override {
		if (event->button() != Qt::LeftButton) {
			QComboBox::mousePressEvent(event);
			return;
		}
		pressed = true;
		event->accept();
	}
	void mouseReleaseEvent(QMouseEvent* event) override {
		bool clicked = pressed && event->button() == Qt::LeftButton && rect().contains(event->position().toPoint());
		pressed = false;
		if (clicked) { showPopup(); }
		event->accept();
	}
	void paintEvent(QPaintEvent* event) override {
		(void)event;
		QStylePainter painter(this);
		QStyleOptionComboBox option;
		initStyleOption(&option);
		option.currentText = control->shown;
		option.currentIcon = QIcon();
		painter.drawComplexControl(QStyle::CC_ComboBox, option);
		painter.drawControl(QStyle::CE_ComboBoxLabel, option);
	}
};

/* A text field that reports what the input method is composing with the
 * text around it. */
class Field : public QLineEdit {
public:
	explicit Field(BtrcShimControl* owner) : control(owner) {}
	BtrcShimControl* control;

protected:
	void inputMethodEvent(QInputMethodEvent* event) override {
		QLineEdit::inputMethodEvent(event);
		if (event->preeditString().isEmpty()) { return; }
		QString composed = text();
		composed.insert(cursorPosition(), event->preeditString());
		btrcQtControlPush(control, BTRC_SHIM_EVENT_CONTROL_TEXT_CHANGED, 1, composed.toUtf8().constData());
	}
	void keyPressEvent(QKeyEvent* event) override {
		if (event->key() == Qt::Key_Escape) {
			push(control, BTRC_SHIM_EVENT_CONTROL_TEXT_ESCAPED);
			event->accept();
			return;
		}
		QLineEdit::keyPressEvent(event);
	}
};

/* A picture shown whole and undistorted in its frame. */
class Picture : public QWidget {
public:
	explicit Picture(BtrcShimControl* owner) : control(owner) {}
	BtrcShimControl* control;

protected:
	void paintEvent(QPaintEvent* event) override {
		(void)event;
		if (control->picture.isNull() || width() <= 0 || height() <= 0) { return; }
		QSizeF size = QSizeF(control->picture.size()).scaled(QSizeF(this->size()), Qt::KeepAspectRatio);
		QRectF target(QPointF((width() - size.width()) / 2.0, (height() - size.height()) / 2.0), size);
		QPainter painter(this);
		painter.setRenderHint(QPainter::SmoothPixmapTransform);
		painter.drawImage(target, control->picture);
	}
};

/* One colour with rounded corners and a border inside the frame. */
class Fill : public QWidget {
public:
	explicit Fill(BtrcShimControl* owner) : control(owner) {}
	BtrcShimControl* control;

protected:
	void paintEvent(QPaintEvent* event) override {
		(void)event;
		QPainter painter(this);
		painter.setRenderHint(QPainter::Antialiasing, control->radius > 0.0 || control->borderWidth > 0.0);
		QRectF frame(rect());
		double radius = qMin(control->radius, qMin(frame.width(), frame.height()) / 2.0);
		QPainterPath shape;
		shape.addRoundedRect(frame, radius, radius);
		painter.fillPath(shape, control->fill);
		if (control->borderWidth > 0.0 && control->border.alpha() > 0) {
			double inset = control->borderWidth / 2.0;
			QPainterPath edge;
			edge.addRoundedRect(frame.adjusted(inset, inset, -inset, -inset), qMax(0.0, radius - inset), qMax(0.0, radius - inset));
			painter.strokePath(edge, QPen(control->border, control->borderWidth));
		}
	}
};

int sliderPosition(BtrcShimControl* control, double value) {
	double range = control->maximum - control->minimum;
	if (!(range > 0.0)) { return 0; }
	return (int)lround(qBound(0.0, (value - control->minimum) / range, 1.0) * sliderSpan);
}

double sliderValue(BtrcShimControl* control, int position) { return control->minimum + (control->maximum - control->minimum) * (double)position / sliderSpan; }

void levelColor(BtrcShimControl* control, double value) {
	/* Breeze's positive, neutral and negative colours: what KDE's own
	 * capacity bars show. */
	QColor color = value >= control->critical ? QColor(0xda, 0x44, 0x53) : value >= control->warning ? QColor(0xf6, 0x74, 0x00) : QColor(0x27, 0xae, 0x60);
	recolor(control->widget, QPalette::Highlight, true, color);
}

void sliderEscape(BtrcShimControl* control) { push(control, BTRC_SHIM_EVENT_CONTROL_SLIDER_CANCELLED); }

} // namespace

/* Records. */

BtrcShimControl* btrcQtControlNew(unsigned int id, QWidget* widget) {
	auto* control = new BtrcShimControl;
	control->id = id;
	control->widget = widget;
	control->slot = new Slot(control);
	control->slot->hide();
	widget->setParent(control->slot);
	widget->installEventFilter(new Keeper(control));
	return control;
}

QWidget* btrcQtControlWidget(BtrcShimControl* control) { return control->widget; }

BtrcShimWindow* btrcQtControlWindow(BtrcShimControl* control) { return control->window; }

bool btrcQtControlClosed(BtrcShimControl* control) { return control == nullptr || control->widget == nullptr; }

void btrcQtControlPush(BtrcShimControl* control, unsigned int type, int data, const char* text, double value) {
	BtrcShimEvent event = {};
	event.type = type;
	event.window = control->window == nullptr ? 0u : control->window->id;
	event.control = control->id;
	event.data1 = data;
	event.value = value;
	event.timestampNs = btrcShimTicksNS();
	btrcQtPush(event, text);
}

void btrcQtControlOnDestroy(BtrcShimControl* control, void (*release)(void* state), void* state) {
	control->release = release;
	control->state = state;
}

void* btrcQtControlState(BtrcShimControl* control) { return control == nullptr ? nullptr : control->state; }

QImage btrcQtImage(const unsigned char* rgba, int width, int height) {
	QImage straight(rgba, width, height, width * 4, QImage::Format_RGBA8888);
	return straight.convertToFormat(QImage::Format_RGBA8888_Premultiplied);
}

void btrcShimControlDestroy(BtrcShimControl* control) {
	if (control == nullptr) { return; }
	if (control->release != nullptr) { control->release(control->state); }
	QWidget* slot = control->slot;
	control->widget = nullptr;
	control->slot = nullptr;
	delete slot;
	delete control;
}

void btrcShimControlSetEnabled(BtrcShimControl* control, bool enabled) {
	control->enabled = enabled;
	control->widget->setEnabled(enabled && control->available);
}

void btrcShimControlSetToolTip(BtrcShimControl* control, const char* text) { control->widget->setToolTip(QString::fromUtf8(text == nullptr ? "" : text)); }

/* Qt's accessibility bridge speaks the accessible name over AT-SPI. */
void btrcShimControlSetAccessibilityLabel(BtrcShimControl* control, const char* label) { control->widget->setAccessibleName(QString::fromUtf8(label == nullptr ? "" : label)); }

void btrcShimControlFocus(BtrcShimControl* control) {
	if (control->window == nullptr || !control->widget->isVisible()) {
		control->wantsFocus = true;
		return;
	}
	control->widget->setFocus(Qt::OtherFocusReason);
}

/* A size in points, kept fractional: Qt's points are the screen's logical
 * dots per inch over 72. */
void btrcShimControlSetFont(BtrcShimControl* control, double size, bool bold) {
	QFont font = control->widget->font();
	if (size > 0.0) { font.setPointSizeF(size * 72.0 / control->widget->logicalDpiY()); }
	font.setBold(bold);
	control->widget->setFont(font);
}

int btrcShimControlNaturalWidth(BtrcShimControl* control) {
	control->widget->ensurePolished();
	return control->widget->sizeHint().width();
}

int btrcShimControlNaturalHeight(BtrcShimControl* control) {
	control->widget->ensurePolished();
	return control->widget->sizeHint().height();
}

int btrcShimControlNaturalHeightFor(BtrcShimControl* control, int width) {
	control->widget->ensurePolished();
	return control->widget->hasHeightForWidth() ? control->widget->heightForWidth(width) : control->widget->sizeHint().height();
}

/* Placement. */

void btrcShimWindowBeginPlacement(BtrcShimWindow* window) {
	window->content->placing.clear();
	window->content->holes.clear();
}

void btrcShimWindowPlace(BtrcShimWindow* window, BtrcShimControl* control, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight) {
	if (control == nullptr || control->slot == nullptr) { return; }
	QRectF frame(x, y, width, height);
	QRectF visible = frame.intersected(QRectF(clipX, clipY, clipWidth, clipHeight));
	QWidget* slot = control->slot;
	if (slot->parentWidget() != window->content) { slot->setParent(window->content); }
	control->window = window;
	QRect area = visible.isEmpty() ? QRect() : rounded(visible);
	slot->setGeometry(area);
	control->frame = rounded(frame.translated(-area.topLeft()));
	control->widget->setGeometry(control->frame);
	control->widget->show();
	slot->setVisible(!area.isEmpty());
	slot->raise();
	window->content->placing.append(slot);
	if (control->wantsFocus && slot->isVisible()) {
		control->wantsFocus = false;
		control->widget->setFocus(Qt::OtherFocusReason);
	}
}

void btrcShimWindowPlaceHole(BtrcShimWindow* window, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight) {
	QRectF hole = QRectF(x, y, width, height).intersected(QRectF(clipX, clipY, clipWidth, clipHeight));
	if (!hole.isEmpty()) { window->content->holes.append({(int)window->content->placing.size(), rounded(hole)}); }
}

/* Controls the placement did not name leave the window; each one placed
 * before a hole has the hole cut out of it. */
void btrcShimWindowEndPlacement(BtrcShimWindow* window) {
	BtrcQtCanvas* canvas = window->content;
	for (const QPointer<QWidget>& was : canvas->placed) {
		if (was == nullptr || canvas->placing.contains(was.data())) { continue; }
		auto* slot = static_cast<Slot*>(was.data());
		slot->hide();
		slot->setParent(nullptr);
		if (slot->control->window == window) { slot->control->window = nullptr; }
	}
	canvas->placed.clear();
	for (qsizetype index = 0; index < canvas->placing.size(); index++) {
		QWidget* slot = canvas->placing[index];
		canvas->placed.append(slot);
		QRegion cut;
		for (const auto& hole : canvas->holes) {
			if (hole.first > index && hole.second.intersects(slot->geometry())) { cut += hole.second.translated(-slot->pos()); }
		}
		if (cut.isEmpty()) { slot->clearMask(); }
		else { slot->setMask(QRegion(slot->rect()).subtracted(cut)); }
	}
	canvas->placing.clear();
	btrcQtPlaceSurface(window);
}

/* The controls alone, as Qt draws them, each with the holes above it cut
 * out, over a picture of the content in straight RGBA. */
bool btrcShimWindowDrawControls(BtrcShimWindow* window, unsigned char* pixels, int pixelWidth, int pixelHeight) {
	if (pixels == nullptr || pixelWidth <= 0 || pixelHeight <= 0 || window->width <= 0) { return false; }
	QImage target(pixels, pixelWidth, pixelHeight, pixelWidth * 4, QImage::Format_RGBA8888);
	target.setDevicePixelRatio((double)pixelWidth / (double)window->width);
	QPainter painter(&target);
	for (QObject* child : window->content->children()) {
		auto* slot = qobject_cast<QWidget*>(child);
		if (slot == nullptr || slot->isHidden()) { continue; }
		QRegion region = slot->mask().isEmpty() ? QRegion(slot->rect()) : slot->mask();
		slot->render(&painter, slot->pos(), region, QWidget::DrawChildren);
	}
	return true;
}

/* A push button. */

BtrcShimControl* btrcShimButtonCreate(unsigned int id, const char* title) {
	auto* button = new Button(nullptr);
	button->setText(QString::fromUtf8(title == nullptr ? "" : title));
	button->setAutoDefault(false);
	BtrcShimControl* control = btrcQtControlNew(id, button);
	button->control = control;
	watch(control);
	QObject::connect(button, &QPushButton::clicked, button, [control] {
		if (control->widget == nullptr) { return; }
		auto* pressed = static_cast<QPushButton*>(control->widget);
		if (pressed->isCheckable()) { pressed->setChecked(control->selected); }
		push(control, BTRC_SHIM_EVENT_CONTROL_ACTIVATED);
	});
	return control;
}

void btrcShimButtonSetTitle(BtrcShimControl* button, const char* title) { static_cast<QPushButton*>(button->widget)->setText(QString::fromUtf8(title == nullptr ? "" : title)); }

/* Qt's styles centre a push button's title; one that leads is a style's
 * own choice, which the toolkit leaves to it. */
void btrcShimButtonSetCentered(BtrcShimControl* button, bool centered) {
	(void)button;
	(void)centered;
}

void btrcShimButtonBeginSymbol(BtrcShimControl* button, double size) {
	button->symbolSize = size;
	button->shapes.clear();
	static_cast<Button*>(button->widget)->refreshSymbol();
}

static void addShape(BtrcShimControl* button, int kind, double a, double b, double c, double d, double e, double f, double width) {
	button->shapes.append({kind, a, b, c, d, e, f, width});
	static_cast<Button*>(button->widget)->refreshSymbol();
}

void btrcShimButtonSymbolLine(BtrcShimControl* button, double x0, double y0, double x1, double y1, double width) { addShape(button, SHAPE_LINE, x0, y0, x1, y1, 0.0, 0.0, width); }

void btrcShimButtonSymbolTriangle(BtrcShimControl* button, double x0, double y0, double x1, double y1, double x2, double y2) { addShape(button, SHAPE_TRIANGLE, x0, y0, x1, y1, x2, y2, 0.0); }

void btrcShimButtonSymbolRectangle(BtrcShimControl* button, double x, double y, double width, double height, double radius, double stroke) { addShape(button, SHAPE_RECTANGLE, x, y, width, height, radius, 0.0, stroke); }

void btrcShimButtonSymbolCircle(BtrcShimControl* button, double centerX, double centerY, double radius, double stroke) { addShape(button, SHAPE_CIRCLE, centerX, centerY, radius, 0.0, 0.0, 0.0, stroke); }

void btrcShimButtonSetBordered(BtrcShimControl* button, bool bordered) { static_cast<QPushButton*>(button->widget)->setFlat(!bordered); }

/* A selected button is a checked one, which Qt's accessibility reports. */
void btrcShimButtonSetSelected(BtrcShimControl* button, bool selected) {
	auto* widget = static_cast<QPushButton*>(button->widget);
	button->selected = selected;
	widget->setCheckable(true);
	widget->setChecked(selected);
}

void btrcShimButtonSetTransparent(BtrcShimControl* button, bool transparent) {
	button->transparent = transparent;
	button->widget->update();
}

/* The primary button is the default one, which Qt's styles draw with the
 * accent; a subtle one is flat. Qt has no destructive button. */
void btrcShimButtonSetRole(BtrcShimControl* button, int role) {
	auto* widget = static_cast<QPushButton*>(button->widget);
	widget->setDefault(role == 1);
	if (role == 3) { widget->setFlat(true); }
}

/* Text. */

BtrcShimControl* btrcShimLabelCreate(unsigned int id, const char* text) {
	auto* label = new QLabel(QString::fromUtf8(text == nullptr ? "" : text));
	label->setTextFormat(Qt::PlainText);
	label->setAlignment(Qt::AlignLeading | Qt::AlignVCenter);
	return btrcQtControlNew(id, label);
}

void btrcShimLabelSetText(BtrcShimControl* label, const char* text) { static_cast<QLabel*>(label->widget)->setText(QString::fromUtf8(text == nullptr ? "" : text)); }

/* Secondary text takes the palette's dimmer text. */
void btrcShimLabelSetSecondary(BtrcShimControl* label, bool secondary) { label->widget->setForegroundRole(secondary ? QPalette::PlaceholderText : QPalette::WindowText); }

void btrcShimLabelSetCentered(BtrcShimControl* label, bool centered) { btrcShimLabelSetAlignment(label, centered ? 1 : 0); }

void btrcShimLabelSetWrapping(BtrcShimControl* label, bool wrapping) { static_cast<QLabel*>(label->widget)->setWordWrap(wrapping); }

void btrcShimLabelSetMonospacedDigits(BtrcShimControl* label, bool enabled) {
	QFont font = label->widget->font();
	if (enabled) { font.setFeature(QFont::Tag("tnum"), 1); }
	else { font.unsetFeature(QFont::Tag("tnum")); }
	label->widget->setFont(font);
}

void btrcShimLabelSetColor(BtrcShimControl* label, bool custom, int red, int green, int blue, int alpha) {
	recolor(label->widget, QPalette::WindowText, custom, colorOf(red, green, blue, alpha));
	recolor(label->widget, QPalette::PlaceholderText, custom, colorOf(red, green, blue, alpha));
}

void btrcShimLabelSetAlignment(BtrcShimControl* label, int alignment) {
	Qt::Alignment horizontal = alignment == 1 ? Qt::AlignHCenter : alignment == 2 ? Qt::AlignTrailing : Qt::AlignLeading;
	static_cast<QLabel*>(label->widget)->setAlignment(horizontal | Qt::AlignVCenter);
}

/* A spinner: Qt Widgets' busy indicator is a progress bar with no range,
 * which the style animates. A stopped one shows nothing. */
BtrcShimControl* btrcShimSpinnerCreate(unsigned int id) {
	auto* box = new QWidget;
	auto* column = new QVBoxLayout(box);
	column->setContentsMargins(0, 0, 0, 0);
	auto* bar = new QProgressBar;
	bar->setRange(0, 0);
	bar->setTextVisible(false);
	/* A stopped spinner shows nothing but keeps its room. */
	QSizePolicy policy(QSizePolicy::Expanding, QSizePolicy::Fixed);
	policy.setRetainSizeWhenHidden(true);
	bar->setSizePolicy(policy);
	column->addWidget(bar, 0, Qt::AlignVCenter);
	bar->hide();
	return btrcQtControlNew(id, box);
}

void btrcShimSpinnerSetRunning(BtrcShimControl* spinner, bool running) {
	auto* bar = spinner->widget->findChild<QProgressBar*>();
	if (bar != nullptr) { bar->setVisible(running); }
}

void btrcShimSpinnerSetColor(BtrcShimControl* spinner, bool custom, int red, int green, int blue, int alpha) {
	auto* bar = spinner->widget->findChild<QProgressBar*>();
	if (bar != nullptr) { recolor(bar, QPalette::Highlight, custom, colorOf(red, green, blue, alpha)); }
}

/* A capacity bar. */

BtrcShimControl* btrcShimLevelCreate(unsigned int id, double warning, double critical) {
	auto* bar = new QProgressBar;
	bar->setRange(0, 1000);
	bar->setTextVisible(false);
	BtrcShimControl* control = btrcQtControlNew(id, bar);
	control->warning = warning;
	control->critical = critical;
	levelColor(control, 0.0);
	return control;
}

void btrcShimLevelSetValue(BtrcShimControl* level, double value) {
	double clamped = qBound(0.0, value, 1.0);
	static_cast<QProgressBar*>(level->widget)->setValue((int)lround(clamped * 1000.0));
	levelColor(level, clamped);
}

/* A horizontal slider that never moves itself: whatever a person asks for
 * is reported, and the slider stays where BTRC put it until BTRC moves it. */
BtrcShimControl* btrcShimSliderCreate(unsigned int id) {
	auto* slider = new QSlider(Qt::Horizontal);
	slider->setRange(0, sliderSpan);
	BtrcShimControl* control = btrcQtControlNew(id, slider);
	watch(control)->escape = sliderEscape;
	QObject::connect(slider, &QSlider::sliderPressed, slider, [control] { push(control, BTRC_SHIM_EVENT_CONTROL_SLIDER_PRESSED); });
	QObject::connect(slider, &QSlider::sliderReleased, slider, [control] { push(control, BTRC_SHIM_EVENT_CONTROL_SLIDER_RELEASED); });
	QObject::connect(slider, &QAbstractSlider::actionTriggered, slider, [control, slider](int action) {
		int change = BTRC_SHIM_SLIDER_JUMP;
		switch (action) {
		case QAbstractSlider::SliderSingleStepAdd: change = BTRC_SHIM_SLIDER_STEP_FORWARD; break;
		case QAbstractSlider::SliderSingleStepSub: change = BTRC_SHIM_SLIDER_STEP_BACKWARD; break;
		case QAbstractSlider::SliderPageStepAdd: change = BTRC_SHIM_SLIDER_PAGE_FORWARD; break;
		case QAbstractSlider::SliderPageStepSub: change = BTRC_SHIM_SLIDER_PAGE_BACKWARD; break;
		case QAbstractSlider::SliderToMinimum: change = BTRC_SHIM_SLIDER_START; break;
		case QAbstractSlider::SliderToMaximum: change = BTRC_SHIM_SLIDER_END; break;
		default: break;
		}
		double asked = sliderValue(control, slider->sliderPosition());
		slider->setSliderPosition(sliderPosition(control, control->value));
		btrcQtControlPush(control, BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED, change, nullptr, asked);
	});
	return control;
}

void btrcShimSliderSet(BtrcShimControl* slider, double minimum, double maximum, double step, double value) {
	auto* widget = static_cast<QSlider*>(slider->widget);
	slider->minimum = minimum;
	slider->maximum = maximum;
	slider->value = value;
	double range = maximum - minimum;
	int single = range > 0.0 && step > 0.0 ? qMax(1, (int)lround(step / range * sliderSpan)) : sliderSpan / 100;
	widget->setSingleStep(single);
	widget->setPageStep(qMax(single, sliderSpan / 10));
	QSignalBlocker quiet(widget);
	widget->setValue(sliderPosition(slider, value));
}

void btrcShimSliderSetAccentColor(BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha) { recolor(slider->widget, QPalette::Highlight, custom, colorOf(red, green, blue, alpha)); }

/* Qt's styles draw the groove from their own roles, which a colour for the
 * track would only fight. */
void btrcShimSliderSetTrackColor(BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha) {
	(void)slider;
	(void)custom;
	(void)red;
	(void)green;
	(void)blue;
	(void)alpha;
}

/* A select: Qt's combo box with the list it pops up. */

static void selectEscape(BtrcShimControl* control) {
	control->escaped = true;
	static_cast<QComboBox*>(control->widget)->hidePopup();
}

BtrcShimControl* btrcShimSelectCreate(unsigned int id) {
	auto* select = new Select(nullptr);
	select->setSizeAdjustPolicy(QComboBox::AdjustToContents);
	BtrcShimControl* control = btrcQtControlNew(id, select);
	select->control = control;
	watch(control);
	auto* escape = new Watcher(control, select->view(), false);
	escape->escape = selectEscape;
	select->view()->installEventFilter(escape);
	QObject::connect(select, &QComboBox::highlighted, select, [control](int index) { push(control, BTRC_SHIM_EVENT_CONTROL_SELECT_CANDIDATE, index); });
	QObject::connect(select, &QComboBox::activated, select, [control, select](int index) {
		control->chose = true;
		QSignalBlocker quiet(select);
		select->setCurrentIndex(control->marked);
		push(control, BTRC_SHIM_EVENT_CONTROL_SELECT_CHOSEN, index);
	});
	return control;
}

void btrcShimSelectClear(BtrcShimControl* select) {
	QSignalBlocker quiet(select->widget);
	static_cast<QComboBox*>(select->widget)->clear();
}

void btrcShimSelectAppend(BtrcShimControl* select, const char* title, bool enabled) {
	auto* combo = static_cast<QComboBox*>(select->widget);
	QSignalBlocker quiet(combo);
	combo->addItem(QString::fromUtf8(title == nullptr ? "" : title));
	if (auto* model = qobject_cast<QStandardItemModel*>(combo->model())) { model->item(combo->count() - 1)->setEnabled(enabled); }
}

void btrcShimSelectShow(BtrcShimControl* select, int selected, const char* shown, bool available) {
	auto* combo = static_cast<QComboBox*>(select->widget);
	select->marked = selected;
	select->shown = QString::fromUtf8(shown == nullptr ? "" : shown);
	select->available = available;
	QSignalBlocker quiet(combo);
	combo->setCurrentIndex(selected);
	combo->setEnabled(select->enabled && available);
	combo->update();
}

void btrcShimSelectDismiss(BtrcShimControl* select) { static_cast<QComboBox*>(select->widget)->hidePopup(); }

int btrcShimSelectNaturalWidth(BtrcShimControl* select) { return btrcShimControlNaturalWidth(select); }

/* A one-line text field: Qt's line edit, which owns the editing. */

BtrcShimControl* btrcShimTextCreate(unsigned int id, const char* text, const char* placeholder) {
	auto* field = new Field(nullptr);
	field->setText(QString::fromUtf8(text == nullptr ? "" : text));
	field->setPlaceholderText(QString::fromUtf8(placeholder == nullptr ? "" : placeholder));
	BtrcShimControl* control = btrcQtControlNew(id, field);
	field->control = control;
	watch(control);
	QObject::connect(field, &QLineEdit::textEdited, field, [control](const QString& now) { btrcQtControlPush(control, BTRC_SHIM_EVENT_CONTROL_TEXT_CHANGED, 0, now.toUtf8().constData()); });
	QObject::connect(field, &QLineEdit::returnPressed, field, [control] { push(control, BTRC_SHIM_EVENT_CONTROL_TEXT_ACTIVATED); });
	return control;
}

void btrcShimTextSet(BtrcShimControl* field, const char* text) {
	auto* edit = static_cast<QLineEdit*>(field->widget);
	QString wanted = QString::fromUtf8(text == nullptr ? "" : text);
	if (edit->text() != wanted) { edit->setText(wanted); }
}

void btrcShimTextSetPlaceholder(BtrcShimControl* field, const char* placeholder) { static_cast<QLineEdit*>(field->widget)->setPlaceholderText(QString::fromUtf8(placeholder == nullptr ? "" : placeholder)); }

void btrcShimTextSetAlignment(BtrcShimControl* field, int alignment) {
	Qt::Alignment horizontal = alignment == 1 ? Qt::AlignHCenter : alignment == 2 ? Qt::AlignTrailing : Qt::AlignLeading;
	static_cast<QLineEdit*>(field->widget)->setAlignment(horizontal | Qt::AlignVCenter);
}

void btrcShimTextSetBorderless(BtrcShimControl* field, bool borderless) { static_cast<QLineEdit*>(field->widget)->setFrame(!borderless); }

/* A picture. */

BtrcShimControl* btrcShimPictureCreate(unsigned int id) {
	auto* picture = new Picture(nullptr);
	picture->setAttribute(Qt::WA_TransparentForMouseEvents);
	BtrcShimControl* control = btrcQtControlNew(id, picture);
	picture->control = control;
	return control;
}

void btrcShimPictureSet(BtrcShimControl* picture, const unsigned char* pixels, int width, int height) {
	picture->picture = pixels == nullptr || width <= 0 || height <= 0 ? QImage() : btrcQtImage(pixels, width, height);
	picture->widget->update();
}

/* A fill. */

BtrcShimControl* btrcShimFillCreate(unsigned int id) {
	auto* fill = new Fill(nullptr);
	fill->setAttribute(Qt::WA_TransparentForMouseEvents);
	BtrcShimControl* control = btrcQtControlNew(id, fill);
	fill->control = control;
	return control;
}

void btrcShimFillSet(BtrcShimControl* fill, int red, int green, int blue, int alpha, double radius) {
	fill->fill = colorOf(red, green, blue, alpha);
	fill->radius = qMax(0.0, radius);
	fill->widget->update();
}

void btrcShimFillSetBorder(BtrcShimControl* fill, int red, int green, int blue, int alpha, double width) {
	fill->border = colorOf(red, green, blue, alpha);
	fill->borderWidth = qMax(0.0, width);
	fill->widget->update();
}

/* A scroll bar for a view BTRC scrolls itself. */

BtrcShimControl* btrcShimScrollbarCreate(unsigned int id, bool vertical) {
	auto* bar = new QScrollBar(vertical ? Qt::Vertical : Qt::Horizontal);
	BtrcShimControl* control = btrcQtControlNew(id, bar);
	control->vertical = vertical;
	QObject::connect(bar, &QAbstractSlider::actionTriggered, bar, [control, bar](int action) {
		(void)action;
		btrcQtControlPush(control, BTRC_SHIM_EVENT_CONTROL_SCROLLBAR_CHANGED, control->vertical ? 1 : 0, nullptr, bar->sliderPosition() / scrollScale);
	});
	return control;
}

void btrcShimScrollbarSet(BtrcShimControl* bar, double offset, double viewport, double content) {
	auto* widget = static_cast<QScrollBar*>(bar->widget);
	QSignalBlocker quiet(widget);
	widget->setRange(0, (int)lround(qMax(0.0, content - viewport) * scrollScale));
	widget->setPageStep(qMax(1, (int)lround(viewport * scrollScale)));
	widget->setSingleStep(qMax(1, (int)lround(20.0 * scrollScale)));
	widget->setValue((int)lround(offset * scrollScale));
}
