/* External controls of the Qt toolkit (ShimExternal.h): a control another
 * library draws, such as the embedded web engine. Qt cannot show a GTK
 * widget, so the library paints the control's pixels on request, and the
 * widget forwards it the input Qt gives the control: the pointer, the
 * wheel, keys, text the input method commits, and focus. */
#include "Qt.h"
#include <QtGui/QKeyEvent>
#include <QtGui/QPainter>
#include <math.h>

namespace {

struct Poller {
	int (*poll)(void* context);
	void* context;
};

QList<Poller> pollers;

class External : public QWidget {
public:
	External(void* library, const BtrcShimExternalMethods* calls) : state(library), methods(calls) {
		setFocusPolicy(Qt::StrongFocus);
		setMouseTracking(true);
		setAttribute(Qt::WA_InputMethodEnabled);
		setAttribute(Qt::WA_NoSystemBackground);
	}
	~External() override {
		if (methods->destroy != nullptr) { methods->destroy(state); }
	}
	void* state;
	const BtrcShimExternalMethods* methods;

	/* The control's frame in its window's content, as the library is told it. */
	void tellPlace(bool visible) {
		if (methods->place == nullptr) { return; }
		auto* window = dynamic_cast<BtrcQtWindow*>(this->window());
		bool placed = window != nullptr && window->owner != nullptr;
		QPoint origin = placed ? mapTo(window->owner->content, QPoint(0, 0)) : QPoint();
		methods->place(state, origin.x(), origin.y(), width(), height(), visible && placed, devicePixelRatioF());
	}

protected:
	/* The library's straight RGBA, at the window's pixels. */
	void paintEvent(QPaintEvent* event) override {
		(void)event;
		if (methods->paint == nullptr || width() <= 0 || height() <= 0) { return; }
		double scale = devicePixelRatioF();
		int pixelWidth = (int)ceil(width() * scale);
		int pixelHeight = (int)ceil(height() * scale);
		QImage image(pixelWidth, pixelHeight, QImage::Format_RGBA8888);
		image.fill(Qt::transparent);
		if (!methods->paint(state, image.bits(), (size_t)image.bytesPerLine(), pixelWidth, pixelHeight)) { return; }
		image.setDevicePixelRatio(scale);
		QPainter painter(this);
		painter.drawImage(QPointF(0.0, 0.0), image);
	}
	void resizeEvent(QResizeEvent* event) override {
		QWidget::resizeEvent(event);
		tellPlace(isVisible());
	}
	void moveEvent(QMoveEvent* event) override {
		QWidget::moveEvent(event);
		tellPlace(isVisible());
	}
	void showEvent(QShowEvent* event) override {
		QWidget::showEvent(event);
		tellPlace(true);
	}
	void hideEvent(QHideEvent* event) override {
		QWidget::hideEvent(event);
		tellPlace(false);
	}
	void pointer(unsigned int type, QMouseEvent* event, unsigned int button) {
		if (methods->pointer != nullptr) { methods->pointer(state, type, event->position().x(), event->position().y(), button, btrcQtModifiers(event->modifiers())); }
	}
	static unsigned int buttonOf(Qt::MouseButton button) { return button == Qt::LeftButton ? 1u : button == Qt::MiddleButton ? 2u : button == Qt::RightButton ? 3u : 0u; }
	void mouseMoveEvent(QMouseEvent* event) override { pointer(BTRC_SHIM_EVENT_MOUSE_MOTION, event, 0); }
	void mousePressEvent(QMouseEvent* event) override {
		setFocus(Qt::MouseFocusReason);
		pointer(BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, event, buttonOf(event->button()));
	}
	void mouseDoubleClickEvent(QMouseEvent* event) override { mousePressEvent(event); }
	void mouseReleaseEvent(QMouseEvent* event) override { pointer(BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, event, buttonOf(event->button())); }
	void wheelEvent(QWheelEvent* event) override {
		if (methods->scroll == nullptr) { return; }
		bool precise = !event->pixelDelta().isNull();
		double dx = precise ? -event->pixelDelta().x() : -event->angleDelta().x() / 120.0;
		double dy = precise ? event->pixelDelta().y() : event->angleDelta().y() / 120.0;
		methods->scroll(state, event->position().x(), event->position().y(), dx, dy, precise, btrcQtModifiers(event->modifiers()));
		event->accept();
	}
	void keyPressEvent(QKeyEvent* event) override {
		if (methods->key != nullptr) { methods->key(state, BTRC_SHIM_EVENT_KEY_DOWN, btrcQtKey(event->key()), btrcQtScancode(event->key()), btrcQtModifiers(event->modifiers()), event->isAutoRepeat()); }
		QString text = event->text();
		if (methods->text != nullptr && !text.isEmpty() && text.at(0).unicode() >= 0x20u && text.at(0).unicode() != 0x7fu) { methods->text(state, text.toUtf8().constData()); }
		event->accept();
	}
	void keyReleaseEvent(QKeyEvent* event) override {
		if (methods->key != nullptr) { methods->key(state, BTRC_SHIM_EVENT_KEY_UP, btrcQtKey(event->key()), btrcQtScancode(event->key()), btrcQtModifiers(event->modifiers()), event->isAutoRepeat()); }
		event->accept();
	}
	void inputMethodEvent(QInputMethodEvent* event) override {
		if (methods->text != nullptr && !event->commitString().isEmpty()) { methods->text(state, event->commitString().toUtf8().constData()); }
		event->accept();
	}
	void focusInEvent(QFocusEvent* event) override {
		QWidget::focusInEvent(event);
		if (methods->focus != nullptr) { methods->focus(state, true); }
	}
	void focusOutEvent(QFocusEvent* event) override {
		QWidget::focusOutEvent(event);
		if (methods->focus != nullptr) { methods->focus(state, false); }
	}
};

External* externalOf(BtrcShimControl* control) { return control == nullptr ? nullptr : static_cast<External*>(btrcQtControlState(control)); }

BtrcShimControl* externalCreate(unsigned int id, void* state, const BtrcShimExternalMethods* methods) {
	if (methods == nullptr) { return nullptr; }
	auto* external = new External(state, methods);
	BtrcShimControl* control = btrcQtControlNew(id, external);
	btrcQtControlOnDestroy(control, nullptr, external);
	return control;
}

void* externalState(BtrcShimControl* control) {
	External* external = externalOf(control);
	return external == nullptr ? nullptr : external->state;
}

void externalMarkDirty(BtrcShimControl* control) {
	if (External* external = externalOf(control)) { external->update(); }
}

void externalPushText(BtrcShimControl* control, unsigned int type, int data, const char* text) {
	if (!btrcQtControlClosed(control)) { btrcQtControlPush(control, type, data, text); }
}

/* GLib's sources run inside Qt's own loop, which is GLib's on Linux; a
 * poller runs every turn as well. */
void externalRegisterPoller(int (*poll)(void* context), void* context) {
	if (poll == nullptr) { return; }
	for (const Poller& known : pollers) {
		if (known.poll == poll && known.context == context) { return; }
	}
	pollers.append({poll, context});
}

/* Qt cannot show a GTK widget: the library paints instead. */
bool externalAdoptWidget(BtrcShimControl* control, void* widget) {
	(void)control;
	(void)widget;
	return false;
}

} // namespace

int btrcQtRunPollers() {
	int wait = -1;
	for (const Poller& poller : pollers) {
		int asked = poller.poll(poller.context);
		if (asked >= 0 && (wait < 0 || asked < wait)) { wait = asked; }
	}
	return wait;
}

const BtrcShimExternalFamily btrcQtExternalFamily = {
	.size = sizeof(BtrcShimExternalFamily),
	.externalCreate = externalCreate,
	.externalState = externalState,
	.externalMarkDirty = externalMarkDirty,
	.externalPushText = externalPushText,
	.externalRegisterPoller = externalRegisterPoller,
	.externalAdoptWidget = externalAdoptWidget,
};
