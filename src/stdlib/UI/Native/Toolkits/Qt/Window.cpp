/* The Qt toolkit's windows and its event queue.
 *
 * Qt's events are flattened into one queue of plain events. BTRC polls it
 * each turn, so its own dispatch runs between Qt's event handlers and never
 * inside one. */
#include "Qt.h"
#include "../../Shim/ShimInjectUtil.h"
#include <QtCore/QAbstractEventDispatcher>
#include <QtCore/QCoreApplication>
#include <QtCore/QDeadlineTimer>
#include <QtCore/QElapsedTimer>
#include <QtCore/QMutex>
#include <QtCore/QThread>
#include <QtCore/QTimer>
#include <QtGui/QClipboard>
#include <QtGui/QCursor>
#include <QtGui/QFontDatabase>
#include <QtGui/QFontMetricsF>
#include <QtGui/QGuiApplication>
#include <QtGui/QInputMethod>
#include <QtGui/QKeyEvent>
#include <QtGui/QPainter>
#include <QtGui/QPixmap>
#include <QtGui/QScreen>
#include <QtGui/QStyleHints>
#include <QtGui/QWindow>
#include <QtWidgets/QAbstractButton>
#include <QtWidgets/QAbstractSpinBox>
#include <QtWidgets/QApplication>
#include <QtWidgets/QLineEdit>
#include <QtWidgets/QMenuBar>
#include <QtWidgets/QPlainTextEdit>
#include <QtWidgets/QTextEdit>
#include <atomic>
#include <math.h>

namespace {

constexpr unsigned int queueCapacity = 16384;

QApplication* application;
QThread* mainThread;
std::atomic<QAbstractEventDispatcher*> dispatcher{nullptr};
char failure[256];
QMutex queueLock;
BtrcShimEvent queue[queueCapacity];
char* queueText[queueCapacity];
unsigned int queueHead;
unsigned int queueCount;
char* takenText;
unsigned int modifiers;
unsigned int nextWindowId = 1;
QList<BtrcShimWindow*> windows;
/* Counts what the display server delivered: input, focus and close requests. */
unsigned long arrivals;
BtrcShimLiveResizeFn liveResize;
/* Qt keeps the arguments it was started with for the life of the application. */
int argumentCount = 1;
char programName[] = "btrc";
char* arguments[] = {programName, nullptr};

int pop(BtrcShimEvent* out) {
	free(takenText);
	takenText = nullptr;
	QMutexLocker locker(&queueLock);
	if (queueCount == 0) { return 0; }
	*out = queue[queueHead];
	takenText = queueText[queueHead];
	queueText[queueHead] = nullptr;
	queueHead = (queueHead + 1) % queueCapacity;
	queueCount--;
	out->text = takenText;
	return 1;
}

void pushPointer(BtrcShimWindow* window, unsigned int type, QPointF at, unsigned int button, int down, unsigned int clicks) {
	BtrcShimEvent event = {};
	event.type = type;
	event.window = window->id;
	event.x = (float)at.x();
	event.y = (float)at.y();
	event.button = button;
	event.down = down;
	event.clicks = clicks;
	event.modifiers = modifiers;
	event.timestampNs = btrcShimTicksNS();
	btrcQtPush(event);
}

/* Qt's buttons as the shim numbers them: X11's and GDK's numbers. */
unsigned int buttonOf(Qt::MouseButton button) {
	switch (button) {
	case Qt::LeftButton: return 1;
	case Qt::MiddleButton: return 2;
	case Qt::RightButton: return 3;
	case Qt::BackButton: return 8;
	case Qt::ForwardButton: return 9;
	default: return 0;
	}
}

void pushMode(BtrcShimWindow* window, int mode, bool on, int reason) {
	BtrcShimEvent event = {};
	event.type = BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED;
	event.window = window->id;
	event.data1 = mode;
	event.data2 = reason;
	event.down = on ? 1 : 0;
	btrcQtPush(event);
}

/* Letters and brackets name the key a person pressed, whatever the shift
 * level made of it. */
void pushKey(BtrcShimWindow* window, QKeyEvent* key, int down) {
	BtrcShimEvent event = {};
	modifiers = btrcQtModifiers(key->modifiers());
	event.type = down ? BTRC_SHIM_EVENT_KEY_DOWN : BTRC_SHIM_EVENT_KEY_UP;
	event.window = window->id;
	event.key = btrcQtKey(key->key());
	event.scancode = btrcQtScancode(key->key());
	if (key->nativeScanCode() != 0) {
		event.physicalSet = BTRC_SHIM_PHYSICAL_XKB;
		event.physicalCode = key->nativeScanCode();
	}
	event.modifiers = modifiers;
	event.down = down;
	event.repeat = key->isAutoRepeat() ? 1 : 0;
	event.timestampNs = btrcShimTicksNS();
	btrcQtPush(event);
}

BtrcShimWindow* ownerOf(QWidget* widget) {
	auto* window = widget == nullptr ? nullptr : dynamic_cast<BtrcQtWindow*>(widget->window());
	return window == nullptr ? nullptr : window->owner;
}

/* Everything the application is sent, seen before any widget handles it.
 * This only observes: it counts arrivals and remembers where the pointer is
 * over each window's content, for the automation hooks. */
class Observer : public QObject {
protected:
	bool eventFilter(QObject* object, QEvent* event) override {
		switch (event->type()) {
		case QEvent::MouseMove:
		case QEvent::MouseButtonPress:
		case QEvent::MouseButtonRelease:
		case QEvent::MouseButtonDblClick:
		case QEvent::Enter: {
			arrivals++;
			auto* widget = qobject_cast<QWidget*>(object);
			BtrcShimWindow* window = ownerOf(widget);
			if (window == nullptr) { break; }
			QPointF at = event->type() == QEvent::Enter ? static_cast<QEnterEvent*>(event)->position() : static_cast<QMouseEvent*>(event)->position();
			QPointF local = window->content->mapFrom(widget->window(), widget->mapTo(widget->window(), at));
			window->pointerX = local.x();
			window->pointerY = local.y();
			window->pointerInside = QRectF(window->content->rect()).contains(local);
			break;
		}
		case QEvent::Leave: {
			arrivals++;
			auto* widget = qobject_cast<QWidget*>(object);
			BtrcShimWindow* window = ownerOf(widget);
			if (window != nullptr && widget == widget->window()) { window->pointerInside = false; }
			break;
		}
		case QEvent::Wheel:
		case QEvent::KeyPress:
		case QEvent::KeyRelease:
		case QEvent::InputMethod:
		case QEvent::FocusIn:
		case QEvent::FocusOut:
		case QEvent::WindowActivate:
		case QEvent::WindowDeactivate:
		case QEvent::Close: arrivals++; break;
		default: break;
		}
		return false;
	}
};

Observer* observer;

/* The display link: while frames are wanted a precise timer ticks at the
 * screen's rate and each tick queues one frame event. */
void tick(BtrcShimWindow* window) {
	unsigned long long now = btrcShimTicksNS();
	int rate = btrcShimWindowRefreshRateMillihertz(window);
	BtrcShimEvent event = {};
	event.type = BTRC_SHIM_EVENT_DISPLAY_FRAME;
	event.window = window->id;
	event.frameTimestampNs = now;
	event.frameTargetTimestampNs = now + (unsigned long long)(1e12 / (double)rate);
	event.frameRefreshRateMillihertz = rate;
	event.frameDisplayScale = btrcShimWindowPixelDensity(window);
	event.frameSequence = ++window->frameSequence;
	event.timestampNs = now;
	btrcQtPush(event);
}

/* Click counting: Qt reports a second press as a double click and none
 * after it. */
struct Clicks {
	unsigned int count = 0;
	unsigned int button = 0;
	QPointF at;
	QElapsedTimer since;
};

Clicks clicks;

unsigned int countClick(unsigned int button, QPointF at) {
	int distance = QGuiApplication::styleHints()->startDragDistance();
	bool again = clicks.count > 0 && clicks.button == button && clicks.since.isValid() && clicks.since.elapsed() <= QGuiApplication::styleHints()->mouseDoubleClickInterval() && (at - clicks.at).manhattanLength() <= distance;
	clicks.count = again ? clicks.count + 1 : 1;
	clicks.button = button;
	clicks.at = at;
	clicks.since.start();
	return clicks.count;
}

} // namespace

void btrcQtFail(const char* reason) { qstrncpy(failure, reason == nullptr ? "" : reason, sizeof failure); }

const QList<BtrcShimWindow*>& btrcQtWindows() { return windows; }

BtrcShimWindow* btrcQtWindowWithId(unsigned int id) {
	for (BtrcShimWindow* window : windows) {
		if (window->id == id) { return window; }
	}
	return nullptr;
}

/* When the queue is full the newest event is refused, never an older one
 * dropped. */
bool btrcQtPush(const BtrcShimEvent& event, const char* text) {
	char* copy = text == nullptr ? nullptr : strdup(text);
	bool accepted = false;
	{
		QMutexLocker locker(&queueLock);
		accepted = queueCount < queueCapacity;
		if (accepted) {
			unsigned int slot = (queueHead + queueCount) % queueCapacity;
			queue[slot] = event;
			queue[slot].text = nullptr;
			queueText[slot] = copy;
			queueCount++;
		}
	}
	if (!accepted) { free(copy); }
	if (QAbstractEventDispatcher* waiting = dispatcher.load()) { waiting->wakeUp(); }
	return accepted;
}

void btrcQtPushWindow(BtrcShimWindow* window, unsigned int type) {
	BtrcShimEvent event = {};
	event.type = type;
	event.window = window->id;
	event.timestampNs = btrcShimTicksNS();
	btrcQtPush(event);
}

unsigned int btrcQtModifiers(Qt::KeyboardModifiers state) {
	unsigned int mask = 0;
	if (state & Qt::ShiftModifier) { mask |= BTRC_SHIM_MOD_SHIFT; }
	if (state & Qt::ControlModifier) { mask |= BTRC_SHIM_MOD_CTRL; }
	if (state & Qt::AltModifier) { mask |= BTRC_SHIM_MOD_ALT; }
	if (state & Qt::MetaModifier) { mask |= BTRC_SHIM_MOD_GUI; }
	return mask;
}

unsigned int btrcQtKey(int key) {
	switch (key) {
	case Qt::Key_Escape: return BTRC_SHIM_KEY_ESCAPE;
	case Qt::Key_Return: return BTRC_SHIM_KEY_RETURN;
	case Qt::Key_Enter: return BTRC_SHIM_KEY_KP_ENTER;
	case Qt::Key_Space: return BTRC_SHIM_KEY_SPACE;
	case Qt::Key_Left: return BTRC_SHIM_KEY_LEFT;
	case Qt::Key_Right: return BTRC_SHIM_KEY_RIGHT;
	case Qt::Key_Up: return BTRC_SHIM_KEY_UP;
	case Qt::Key_Down: return BTRC_SHIM_KEY_DOWN;
	case Qt::Key_Tab:
	case Qt::Key_Backtab: return BTRC_SHIM_KEY_TAB;
	case Qt::Key_Backspace: return BTRC_SHIM_KEY_BACKSPACE;
	case Qt::Key_Delete: return BTRC_SHIM_KEY_DELETE;
	case Qt::Key_Home: return BTRC_SHIM_KEY_HOME;
	case Qt::Key_End: return BTRC_SHIM_KEY_END;
	case Qt::Key_Shift: return BTRC_SHIM_KEY_LSHIFT;
	case Qt::Key_Alt: return BTRC_SHIM_KEY_LALT;
	case Qt::Key_AltGr: return BTRC_SHIM_KEY_RALT;
	case Qt::Key_PageUp: return BTRC_SHIM_KEY_PAGE_UP;
	case Qt::Key_PageDown: return BTRC_SHIM_KEY_PAGE_DOWN;
	case Qt::Key_F10: return BTRC_SHIM_KEY_F10;
	case Qt::Key_Menu: return BTRC_SHIM_KEY_MENU;
	case Qt::Key_A: return BTRC_SHIM_KEY_A;
	case Qt::Key_C: return BTRC_SHIM_KEY_C;
	case Qt::Key_V: return BTRC_SHIM_KEY_V;
	default: return BTRC_SHIM_KEY_UNKNOWN;
	}
}

/* Qt names a letter's key by its capital whatever the shift level, and a
 * shifted bracket by the brace it types. */
unsigned int btrcQtScancode(int key) {
	if (key >= Qt::Key_A && key <= Qt::Key_Z) { return (unsigned int)(key - Qt::Key_A + 'a'); }
	if (key == Qt::Key_BracketLeft || key == Qt::Key_BraceLeft) { return '['; }
	if (key == Qt::Key_BracketRight || key == Qt::Key_BraceRight) { return ']'; }
	if (key == Qt::Key_Backspace) { return BTRC_SHIM_SCANCODE_BACKSPACE; }
	if (key == Qt::Key_Left) { return BTRC_SHIM_SCANCODE_LEFT; }
	if (key == Qt::Key_End) { return BTRC_SHIM_SCANCODE_END; }
	return 0;
}

void btrcQtTurn() {
	QCoreApplication::sendPostedEvents();
	QCoreApplication::processEvents(QEventLoop::AllEvents);
	QThread::usleep(500);
}

/* The canvas: pointer input over the drawn content, and the input method
 * while BTRC's own editor has text input. */

BtrcQtCanvas::BtrcQtCanvas(BtrcShimWindow* window) : owner(window) {
	setMouseTracking(true);
	setFocusPolicy(Qt::ClickFocus);
	setAttribute(Qt::WA_InputMethodEnabled, false);
	setAutoFillBackground(false);
}

void BtrcQtCanvas::paintEvent(QPaintEvent* event) {
	(void)event;
	if (owner->picture.isNull()) { return; }
	QPainter painter(this);
	painter.setCompositionMode(QPainter::CompositionMode_Source);
	painter.drawImage(rect(), owner->picture);
}

void BtrcQtCanvas::resizeEvent(QResizeEvent* event) {
	QWidget::resizeEvent(event);
	int width = this->width();
	int height = this->height();
	btrcQtPlaceSurface(owner);
	if (width <= 0 || height <= 0 || (width == owner->width && height == owner->height)) { return; }
	owner->width = width;
	owner->height = height;
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_RESIZED);
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED);
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_EXPOSED);
	if (liveResize != nullptr) { liveResize(owner->id, width, height); }
}

void BtrcQtCanvas::moveEvent(QMoveEvent* event) {
	QWidget::moveEvent(event);
	btrcQtPlaceSurface(owner);
}

void BtrcQtCanvas::mouseMoveEvent(QMouseEvent* event) {
	modifiers = btrcQtModifiers(event->modifiers());
	pushPointer(owner, BTRC_SHIM_EVENT_MOUSE_MOTION, event->position(), 0, 0, 0);
}

void BtrcQtCanvas::mousePressEvent(QMouseEvent* event) {
	modifiers = btrcQtModifiers(event->modifiers());
	setFocus(Qt::MouseFocusReason);
	unsigned int button = buttonOf(event->button());
	pushPointer(owner, BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, event->position(), button, 1, countClick(button, event->position()));
}

void BtrcQtCanvas::mouseDoubleClickEvent(QMouseEvent* event) { mousePressEvent(event); }

void BtrcQtCanvas::mouseReleaseEvent(QMouseEvent* event) {
	modifiers = btrcQtModifiers(event->modifiers());
	pushPointer(owner, BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, event->position(), buttonOf(event->button()), 0, clicks.count);
}

/* A wheel turns in eighths of a degree, 120 to a notch; a touchpad's own
 * scrolling arrives in points. Qt's deltas are positive up and left, the
 * shim's wheel away from the user and right. */
void BtrcQtCanvas::wheelEvent(QWheelEvent* event) {
	BtrcShimEvent wheel = {};
	modifiers = btrcQtModifiers(event->modifiers());
	wheel.type = BTRC_SHIM_EVENT_MOUSE_WHEEL;
	wheel.window = owner->id;
	wheel.x = (float)event->position().x();
	wheel.y = (float)event->position().y();
	if (!event->pixelDelta().isNull()) {
		wheel.wheelX = (float)-event->pixelDelta().x();
		wheel.wheelY = (float)event->pixelDelta().y();
		wheel.data1 = 1;
	} else {
		wheel.wheelX = (float)(-event->angleDelta().x() / 120.0);
		wheel.wheelY = (float)(event->angleDelta().y() / 120.0);
	}
	wheel.modifiers = modifiers;
	wheel.timestampNs = btrcShimTicksNS();
	btrcQtPush(wheel);
	event->accept();
}

void BtrcQtCanvas::enterEvent(QEnterEvent* event) {
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER);
	pushPointer(owner, BTRC_SHIM_EVENT_MOUSE_MOTION, event->position(), 0, 0, 0);
}

void BtrcQtCanvas::leaveEvent(QEvent* event) {
	(void)event;
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE);
}

/* What the input method composes arrives as editing, and what it commits
 * as text. */
void BtrcQtCanvas::inputMethodEvent(QInputMethodEvent* event) {
	BtrcShimEvent text = {};
	text.window = owner->id;
	if (!event->commitString().isEmpty()) {
		text.type = BTRC_SHIM_EVENT_TEXT_INPUT;
		btrcQtPush(text, event->commitString().toUtf8().constData());
	}
	int cursor = (int)event->preeditString().size();
	for (const QInputMethodEvent::Attribute& attribute : event->attributes()) {
		if (attribute.type == QInputMethodEvent::Cursor) { cursor = attribute.start; }
	}
	text.type = BTRC_SHIM_EVENT_TEXT_EDITING;
	text.data1 = (int)event->preeditString().left(cursor).toUtf8().size();
	btrcQtPush(text, event->preeditString().toUtf8().constData());
	event->accept();
}

QVariant BtrcQtCanvas::inputMethodQuery(Qt::InputMethodQuery query) const {
	switch (query) {
	case Qt::ImEnabled: return owner->textInput;
	case Qt::ImCursorRectangle: return QVariant(QRectF(owner->inputArea));
	case Qt::ImHints: return (int)Qt::ImhNone;
	default: return QWidget::inputMethodQuery(query);
	}
}

bool BtrcQtCanvas::event(QEvent* event) {
	if (event->type() == QEvent::DevicePixelRatioChange) {
		btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_DISPLAY_SCALE_CHANGED);
		btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED);
		btrcQtPlaceSurface(owner);
	}
	return QWidget::event(event);
}

/* The window. */

BtrcQtWindow::BtrcQtWindow(BtrcShimWindow* window) : owner(window) {
	/* Where no control covers it the window is clear: the drawn content lies
	 * on a surface below it. */
	setAttribute(Qt::WA_TranslucentBackground);
	setAutoFillBackground(false);
	window->content = new BtrcQtCanvas(window);
	setCentralWidget(window->content);
	window->frameClock = new QTimer(this);
	window->frameClock->setTimerType(Qt::PreciseTimer);
	QObject::connect(window->frameClock, &QTimer::timeout, this, [window] { tick(window); });
}

void BtrcQtWindow::closeEvent(QCloseEvent* event) {
	event->ignore();
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED);
}

/* Every key the controls leave is queued as a key and then, when it types
 * something and no input method took it, as text. */
void BtrcQtWindow::keyPressEvent(QKeyEvent* event) {
	pushKey(owner, event, 1);
	QString text = event->text();
	bool chord = (event->modifiers() & (Qt::ControlModifier | Qt::AltModifier | Qt::MetaModifier)) != 0;
	if (!text.isEmpty() && !chord && text.at(0).unicode() >= 0x20u && text.at(0).unicode() != 0x7fu) {
		BtrcShimEvent typed = {};
		typed.type = BTRC_SHIM_EVENT_TEXT_INPUT;
		typed.window = owner->id;
		btrcQtPush(typed, text.toUtf8().constData());
	}
	event->accept();
}

void BtrcQtWindow::keyReleaseEvent(QKeyEvent* event) {
	pushKey(owner, event, 0);
	event->accept();
}

void BtrcQtWindow::changeEvent(QEvent* event) {
	QMainWindow::changeEvent(event);
	if (event->type() == QEvent::ActivationChange) {
		bool active = isActiveWindow() && isVisible();
		if (active != owner->focused) {
			owner->focused = active;
			btrcQtPushWindow(owner, active ? BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED : BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST);
		}
	} else if (event->type() == QEvent::WindowStateChange) {
		bool minimized = (windowState() & Qt::WindowMinimized) != 0;
		if (minimized != owner->minimized) {
			owner->minimized = minimized;
			btrcQtPushWindow(owner, minimized ? BTRC_SHIM_EVENT_WINDOW_MINIMIZED : BTRC_SHIM_EVENT_WINDOW_RESTORED);
		}
		bool fullScreen = (windowState() & Qt::WindowFullScreen) != 0;
		if (fullScreen != owner->fullScreen) {
			owner->fullScreen = fullScreen;
			pushMode(owner, BTRC_SHIM_WINDOW_MODE_FULL_SCREEN, fullScreen, owner->fullScreenAsked ? BTRC_SHIM_WINDOW_MODE_REQUESTED : BTRC_SHIM_WINDOW_MODE_USER);
			owner->fullScreenAsked = false;
		}
	}
}

void BtrcQtWindow::showEvent(QShowEvent* event) {
	QMainWindow::showEvent(event);
	if (event->spontaneous() && owner->mapped) { return; }
	owner->mapped = true;
	btrcQtPlaceSurface(owner);
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_SHOWN);
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_EXPOSED);
}

void BtrcQtWindow::hideEvent(QHideEvent* event) {
	QMainWindow::hideEvent(event);
	if (event->spontaneous()) { return; }
	owner->mapped = false;
	/* Qt does not always hear that a window it hides loses the keyboard. */
	if (owner->focused) {
		owner->focused = false;
		btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST);
	}
	btrcQtPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_HIDDEN);
}

/* A window that comes back from hiding has a new surface of its own on
 * Wayland, which the GPU surface follows. */
bool BtrcQtWindow::event(QEvent* event) {
	bool handled = QMainWindow::event(event);
	if (event->type() == QEvent::Show || event->type() == QEvent::WinIdChange || event->type() == QEvent::UpdateRequest) { btrcQtPlaceSurface(owner); }
	return handled;
}

/* The shim's functions. */

bool btrcShimInit(void) {
	if (application != nullptr) { return true; }
	/* Qt reads the platform from the session type, which a compositor started
	 * for one program does not set: a compositor's socket names it. */
	const char* wayland = getenv("WAYLAND_DISPLAY");
	if (getenv("QT_QPA_PLATFORM") == nullptr && wayland != nullptr && wayland[0] != '\0') { setenv("QT_QPA_PLATFORM", "wayland;xcb", 0); }
	application = new QApplication(argumentCount, arguments);
	QGuiApplication::setQuitOnLastWindowClosed(false);
	mainThread = QThread::currentThread();
	dispatcher.store(QCoreApplication::eventDispatcher());
	observer = new Observer;
	application->installEventFilter(observer);
	return true;
}

const char* btrcShimError(void) { return failure; }

/* Qt follows the desktop's colour scheme; a program that asks for one sets
 * it for the whole application. */
void btrcShimSetDarkAppearance(bool dark) {
	if (application != nullptr) { QGuiApplication::styleHints()->setColorScheme(dark ? Qt::ColorScheme::Dark : Qt::ColorScheme::Light); }
}

void btrcShimWindowSetDarkAppearance(BtrcShimWindow* window, bool dark) {
	(void)window;
	btrcShimSetDarkAppearance(dark);
}

void btrcShimWindowInheritAppearance(BtrcShimWindow* window) {
	(void)window;
	if (application != nullptr) { QGuiApplication::styleHints()->unsetColorScheme(); }
}

void btrcShimSetLiveResizeCallback(BtrcShimLiveResizeFn callback) { liveResize = callback; }

bool btrcShimIsMainThread(void) { return mainThread == nullptr || QThread::currentThread() == mainThread; }

unsigned long long btrcShimTicksNS(void) {
	struct timespec now;
	clock_gettime(CLOCK_MONOTONIC, &now);
	return (unsigned long long)now.tv_sec * 1000000000ULL + (unsigned long long)now.tv_nsec;
}

BtrcShimWindow* btrcShimWindowCreate(const char* title, int width, int height) {
	auto* window = new BtrcShimWindow;
	window->id = nextWindowId++;
	window->window = new BtrcQtWindow(window);
	window->window->setWindowTitle(QString::fromUtf8(title));
	windows.append(window);
	btrcQtAttachMenuBar(window);
	btrcShimWindowSetSize(window, width, height);
	window->width = width;
	window->height = height;
	return window;
}

void btrcShimWindowDestroy(BtrcShimWindow* window) {
	if (window == nullptr) { return; }
	windows.removeAll(window);
	btrcQtForgetWindowMenus(window);
	/* Controls still in the window leave it first: none keeps a pointer to it. */
	btrcShimWindowBeginPlacement(window);
	btrcShimWindowEndPlacement(window);
	btrcQtDestroySurface(window);
	delete window->window;
	delete window;
}

unsigned int btrcShimWindowId(BtrcShimWindow* window) { return window == nullptr ? 0u : window->id; }

bool btrcShimWindowShow(BtrcShimWindow* window) {
	window->window->show();
	window->window->raise();
	window->window->activateWindow();
	return true;
}

/* A sheet is a window-modal dialog of its parent, kept above it. */
bool btrcShimWindowPresentSheet(BtrcShimWindow* window, BtrcShimWindow* parent) {
	if (parent != nullptr && !window->window->isVisible()) {
		window->window->setParent(parent->window, Qt::Dialog);
		window->window->setWindowModality(Qt::WindowModal);
	}
	return btrcShimWindowShow(window);
}

bool btrcShimWindowHide(BtrcShimWindow* window) {
	window->window->hide();
	return true;
}

bool btrcShimWindowIsHidden(BtrcShimWindow* window) { return !window->window->isVisible(); }

bool btrcShimWindowIsMinimized(BtrcShimWindow* window) { return window->minimized; }

void btrcShimWindowSetTitle(BtrcShimWindow* window, const char* title) { window->window->setWindowTitle(QString::fromUtf8(title)); }

/* The size asked for is the content's; the window adds its menu bar. */
void btrcShimWindowSetSize(BtrcShimWindow* window, int width, int height) {
	QWidget* bar = window->window->menuWidget();
	int extra = bar == nullptr ? 0 : bar->sizeHint().height();
	window->width = width;
	window->height = height;
	window->content->resize(width, height);
	window->window->resize(width, height + extra);
}

void btrcShimWindowSetMinimumSize(BtrcShimWindow* window, int width, int height) { window->content->setMinimumSize(qMax(0, width), qMax(0, height)); }

int btrcShimWindowWidth(BtrcShimWindow* window) { return window->width; }

int btrcShimWindowHeight(BtrcShimWindow* window) { return window->height; }

double btrcShimWindowPixelDensity(BtrcShimWindow* window) { return window->window->devicePixelRatioF(); }

int btrcShimWindowPixelWidth(BtrcShimWindow* window) { return (int)lround((double)window->width * btrcShimWindowPixelDensity(window)); }

int btrcShimWindowPixelHeight(BtrcShimWindow* window) { return (int)lround((double)window->height * btrcShimWindowPixelDensity(window)); }

int btrcShimWindowRefreshRateMillihertz(BtrcShimWindow* window) {
	QScreen* screen = window->window->screen();
	double rate = screen == nullptr ? 0.0 : screen->refreshRate();
	return rate > 1.0 ? (int)lround(rate * 1000.0) : 60000;
}

/* The screen's place in the application's list, from one. */
long long btrcShimWindowDisplayId(BtrcShimWindow* window) {
	QScreen* screen = window->window->screen();
	qsizetype index = QGuiApplication::screens().indexOf(screen);
	return index < 0 ? 0 : (long long)index + 1;
}

void btrcShimWindowSafeAreaInsets(BtrcShimWindow* window, double* top, double* bottom, double* left, double* right) {
	(void)window;
	if (top != nullptr) { *top = 0.0; }
	if (bottom != nullptr) { *bottom = 0.0; }
	if (left != nullptr) { *left = 0.0; }
	if (right != nullptr) { *right = 0.0; }
}

int btrcShimInputModality(void) { return 0; }

void btrcShimWindowSetDisplayFrameActive(BtrcShimWindow* window, bool active) {
	if (window == nullptr || active == window->frames) { return; }
	window->frames = active;
	if (!active) {
		window->frameClock->stop();
		return;
	}
	window->frameClock->start(qMax(1, (int)lround(1000000.0 / (double)btrcShimWindowRefreshRateMillihertz(window))));
}

static Qt::CursorShape cursorShape(int cursor) {
	switch (cursor) {
	case BTRC_SHIM_CURSOR_TEXT: return Qt::IBeamCursor;
	case BTRC_SHIM_CURSOR_POINTER: return Qt::PointingHandCursor;
	case BTRC_SHIM_CURSOR_CROSSHAIR: return Qt::CrossCursor;
	case BTRC_SHIM_CURSOR_RESIZE_EW: return Qt::SizeHorCursor;
	case BTRC_SHIM_CURSOR_RESIZE_NS: return Qt::SizeVerCursor;
	case BTRC_SHIM_CURSOR_OPEN_HAND: return Qt::OpenHandCursor;
	case BTRC_SHIM_CURSOR_CLOSED_HAND: return Qt::ClosedHandCursor;
	case BTRC_SHIM_CURSOR_RESIZE_NWSE: return Qt::SizeFDiagCursor;
	case BTRC_SHIM_CURSOR_RESIZE_NESW: return Qt::SizeBDiagCursor;
	case BTRC_SHIM_CURSOR_COPY: return Qt::DragCopyCursor;
	case BTRC_SHIM_CURSOR_MOVE: return Qt::SizeAllCursor;
	case BTRC_SHIM_CURSOR_NOT_ALLOWED: return Qt::ForbiddenCursor;
	case BTRC_SHIM_CURSOR_NONE: return Qt::BlankCursor;
	default: return Qt::ArrowCursor;
	}
}

void btrcShimWindowSetCursor(BtrcShimWindow* window, int cursor) { window->content->setCursor(cursorShape(cursor)); }

/* A picture cursor is drawn at its size in points: its pixmap carries the
 * image's pixels per point, and its hot spot is in points. */
bool btrcShimWindowSetPixelCursor(BtrcShimWindow* window, const unsigned char* rgba, int width, int height, int hotX, int hotY, double scale) {
	if (rgba == nullptr) {
		btrcShimWindowSetCursor(window, BTRC_SHIM_CURSOR_DEFAULT);
		return true;
	}
	if (width <= 0 || height <= 0 || width > 1024 || height > 1024) { return false; }
	double points = scale > 0.0 ? scale : 1.0;
	QPixmap pixmap = QPixmap::fromImage(btrcQtImage(rgba, width, height));
	pixmap.setDevicePixelRatio(points);
	window->content->setCursor(QCursor(pixmap, (int)(hotX / points), (int)(hotY / points)));
	return true;
}

/* Qt Widgets offers neither a pointer lock nor the Wayland keyboard
 * shortcuts inhibitor to its applications. */
bool btrcShimWindowSupportsMode(BtrcShimWindow* window, int mode) {
	(void)window;
	return mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN;
}

void btrcShimWindowRequestMode(BtrcShimWindow* window, int mode, bool on) {
	if (mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN) {
		if (on == window->fullScreen) { return; }
		window->fullScreenAsked = true;
		if (on) { window->window->setWindowState(window->window->windowState() | Qt::WindowFullScreen); }
		else { window->window->setWindowState(window->window->windowState() & ~Qt::WindowFullScreen); }
	} else if (on) {
		pushMode(window, mode, false, BTRC_SHIM_WINDOW_MODE_REFUSED);
	}
}

bool btrcShimWindowModeActive(BtrcShimWindow* window, int mode) { return mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN && window->fullScreen; }

/* Qt lays out and paints a window at its next update, whatever is batched. */
void btrcShimWindowBeginBatchUpdates(BtrcShimWindow* window) { (void)window; }

void btrcShimWindowEndBatchUpdates(BtrcShimWindow* window) { (void)window; }

/* Qt Widgets presents no wider range than sRGB. */
void btrcShimWindowSetExtendedDynamicRange(BtrcShimWindow* window, bool enabled) {
	(void)window;
	(void)enabled;
}

double btrcShimWindowCurrentEdrHeadroom(BtrcShimWindow* window) {
	(void)window;
	return 1.0;
}

double btrcShimWindowPotentialEdrHeadroom(BtrcShimWindow* window) {
	(void)window;
	return 1.0;
}

void btrcShimWindowSetColorSpace(BtrcShimWindow* window, int colorSpace) {
	(void)window;
	(void)colorSpace;
}

bool btrcShimWindowSupportsSoftware(BtrcShimWindow* window) {
	(void)window;
	return true;
}

/* Wayland places the GPU surface below the window. X11 cannot, so there the
 * GPU's frames reach the screen as pictures under the controls. */
bool btrcShimWindowShowsPictures(BtrcShimWindow* window) {
	(void)window;
	return QGuiApplication::platformName() != QLatin1String("wayland");
}

void btrcShimWindowShowPicture(BtrcShimWindow* window, const unsigned char* pixels, int pixelWidth, int pixelHeight) {
	if (pixels == nullptr || pixelWidth <= 0 || pixelHeight <= 0) { window->picture = QImage(); }
	else { window->picture = btrcQtImage(pixels, pixelWidth, pixelHeight); }
	window->content->update();
}

/* While text is being entered the input method is told so: it may then
 * compose, and show what it composes beside the text input area. */
void btrcShimWindowStartTextInput(BtrcShimWindow* window) {
	if (window->textInput) { return; }
	window->textInput = true;
	window->content->setAttribute(Qt::WA_InputMethodEnabled, true);
	if (window->content->hasFocus()) { QGuiApplication::inputMethod()->update(Qt::ImEnabled | Qt::ImCursorRectangle); }
}

void btrcShimWindowStopTextInput(BtrcShimWindow* window) {
	if (!window->textInput) { return; }
	window->textInput = false;
	window->content->setAttribute(Qt::WA_InputMethodEnabled, false);
	if (window->content->hasFocus()) { QGuiApplication::inputMethod()->update(Qt::ImEnabled); }
}

bool btrcShimWindowTextInputActive(BtrcShimWindow* window) { return window->textInput; }

void btrcShimWindowClearComposition(BtrcShimWindow* window) {
	if (window->content->hasFocus()) { QGuiApplication::inputMethod()->reset(); }
}

void btrcShimWindowSetTextInputArea(BtrcShimWindow* window, int x, int y, int width, int height) {
	window->inputArea = QRect(x, y, width, height);
	if (window->content->hasFocus()) { QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle); }
}

unsigned int btrcShimModState(void) { return modifiers; }

/* Touchscreens reach Qt's widgets as Qt's own gestures; BTRC's drawn views
 * get a touch as the pointer events Qt makes of it. */
int btrcShimTouchCapability(void) { return 0; }

const char* btrcShimTouchLimitation(void) { return "the Qt toolkit gives drawn views a touchscreen's touches as pointer events"; }

/* Text is laid out by Qt in the desktop's font and drawn as coverage; the
 * picture is that coverage as white's alpha. A 72 dpi image makes a point
 * one pixel. */
unsigned char* btrcShimRasterizeText(const char* text, double pixelSize, bool bold, int lineHeight, int* width, int* height) {
	if (text == nullptr || width == nullptr || height == nullptr || !(pixelSize > 0.0)) {
		btrcQtFail("invalid text run");
		return nullptr;
	}
	QImage probe(1, 1, QImage::Format_ARGB32_Premultiplied);
	probe.setDotsPerMeterX(2835);
	probe.setDotsPerMeterY(2835);
	QFont font = QFontDatabase::systemFont(QFontDatabase::GeneralFont);
	font.setPointSizeF(pixelSize);
	font.setBold(bold);
	QString run = QString::fromUtf8(text);
	QFontMetricsF metrics(font, &probe);
	QRectF ink = metrics.boundingRect(run);
	double advance = metrics.horizontalAdvance(run);
	double left = qMin(0.0, ink.left());
	double right = qMax(advance, ink.right());
	double top = qMin(-metrics.ascent(), ink.top());
	double bottom = qMax(metrics.descent(), ink.bottom());
	int drawnWidth = qMax(1, (int)ceil(right - left));
	int drawnHeight = qMax(lineHeight, (int)ceil(bottom - top));
	if (drawnWidth > 8192 || drawnHeight > 8192) {
		btrcQtFail("the text run cannot be drawn");
		return nullptr;
	}
	QImage image(drawnWidth, drawnHeight, QImage::Format_ARGB32_Premultiplied);
	image.setDotsPerMeterX(2835);
	image.setDotsPerMeterY(2835);
	image.fill(Qt::transparent);
	{
		QPainter painter(&image);
		painter.setFont(font);
		painter.setPen(Qt::white);
		double baseline = (drawnHeight - (bottom - top)) / 2.0 - top;
		painter.drawText(QPointF(-left, baseline), run);
	}
	auto* pixels = (unsigned char*)malloc((size_t)drawnWidth * (size_t)drawnHeight * 4u);
	if (pixels == nullptr) { return nullptr; }
	for (int row = 0; row < drawnHeight; row++) {
		const QRgb* line = reinterpret_cast<const QRgb*>(image.constScanLine(row));
		for (int column = 0; column < drawnWidth; column++) {
			unsigned char* pixel = pixels + ((size_t)row * (size_t)drawnWidth + (size_t)column) * 4u;
			pixel[0] = 255u;
			pixel[1] = 255u;
			pixel[2] = 255u;
			pixel[3] = (unsigned char)qAlpha(line[column]);
		}
	}
	*width = drawnWidth;
	*height = drawnHeight;
	return pixels;
}

void btrcShimFreePixels(unsigned char* pixels) { free(pixels); }

bool btrcShimSetClipboardText(const char* text) {
	if (application == nullptr || text == nullptr) { return false; }
	QGuiApplication::clipboard()->setText(QString::fromUtf8(text));
	return true;
}

bool btrcShimHasClipboardText(void) { return application != nullptr && !QGuiApplication::clipboard()->text().isNull() && !QGuiApplication::clipboard()->text().isEmpty(); }

char* btrcShimGetClipboardText(void) {
	if (application == nullptr) { return nullptr; }
	QString text = QGuiApplication::clipboard()->text();
	return text.isNull() ? nullptr : strdup(text.toUtf8().constData());
}

void btrcShimFree(char* text) { free(text); }

int btrcShimPollEvent(BtrcShimEvent* out) {
	QCoreApplication::sendPostedEvents();
	QCoreApplication::processEvents(QEventLoop::AllEvents);
	(void)btrcQtRunPollers();
	return pop(out);
}

int btrcShimWaitEvent(BtrcShimEvent* out, int timeoutMilliseconds) {
	if (btrcShimPollEvent(out)) { return 1; }
	if (timeoutMilliseconds == 0) { return 0; }
	QDeadlineTimer deadline = timeoutMilliseconds < 0 ? QDeadlineTimer(QDeadlineTimer::Forever) : QDeadlineTimer(timeoutMilliseconds);
	static QTimer* waking;
	if (waking == nullptr) {
		waking = new QTimer;
		waking->setSingleShot(true);
		waking->setTimerType(Qt::PreciseTimer);
	}
	for (;;) {
		int wait = btrcQtRunPollers();
		long long left = deadline.isForever() ? -1 : deadline.remainingTime();
		if (!deadline.isForever() && left <= 0) { return pop(out); }
		if (wait >= 0 && (left < 0 || wait < left)) { left = wait; }
		if (left >= 0) { waking->start((int)left); }
		QCoreApplication::processEvents(QEventLoop::WaitForMoreEvents);
		waking->stop();
		QCoreApplication::sendPostedEvents();
		if (pop(out)) { return 1; }
	}
}

bool btrcShimPushWake(void) {
	BtrcShimEvent event = {};
	event.type = BTRC_SHIM_EVENT_USER;
	return btrcQtPush(event);
}

unsigned int btrcShimWindowNamed(const char* title) {
	if (title == nullptr) { return 0; }
	QString wanted = QString::fromUtf8(title);
	for (BtrcShimWindow* window : windows) {
		if (window->window->windowTitle() == wanted) { return window->id; }
	}
	return 0;
}

int btrcShimAutomationDisplay(void) {
	QString platform = QGuiApplication::platformName();
	if (platform == QLatin1String("wayland")) { return BTRC_SHIM_DISPLAY_WAYLAND; }
	if (platform == QLatin1String("xcb")) { return BTRC_SHIM_DISPLAY_X11; }
	return BTRC_SHIM_DISPLAY_NONE;
}

unsigned long btrcShimAutomationSerial(void) { return arrivals; }

int btrcShimAutomationAwait(unsigned long serial, int timeoutMilliseconds) {
	QDeadlineTimer deadline(timeoutMilliseconds);
	while (arrivals == serial && !deadline.hasExpired()) { btrcQtTurn(); }
	if (arrivals == serial) { return 0; }
	/* One act of input is several events: wait until they stop arriving. */
	unsigned long seen = arrivals;
	QDeadlineTimer quiet(20);
	while (!quiet.hasExpired()) {
		btrcQtTurn();
		if (arrivals != seen) {
			seen = arrivals;
			quiet = QDeadlineTimer(20);
		}
	}
	return 1;
}

int btrcShimAutomationPointer(unsigned int window, double* x, double* y) {
	BtrcShimWindow* candidate = btrcQtWindowWithId(window);
	if (candidate == nullptr || x == nullptr || y == nullptr) { return 0; }
	*x = candidate->pointerX;
	*y = candidate->pointerY;
	return candidate->pointerInside ? 1 : 0;
}

int btrcShimAutomationWindows(void) { return (int)windows.size(); }

int btrcShimAutomationTextFocused(unsigned int window) {
	BtrcShimWindow* candidate = btrcQtWindowWithId(window);
	QWidget* focus = QApplication::focusWidget();
	if (candidate == nullptr || focus == nullptr || focus->window() != candidate->window) { return 0; }
	return qobject_cast<QLineEdit*>(focus) != nullptr || qobject_cast<QTextEdit*>(focus) != nullptr || qobject_cast<QPlainTextEdit*>(focus) != nullptr || qobject_cast<QAbstractSpinBox*>(focus) != nullptr ? 1 : 0;
}

/* Queue input for the views BTRC draws. Native buttons handle their own
 * activation, just as they do when a user presses them. */
static bool injected(void* context, const BtrcShimEvent* event, const char* text) {
	(void)context;
	return btrcQtPush(*event, text);
}

bool btrcShimInjectClick(unsigned int windowId, double x, double y, int button, int clickCount) {
	BtrcShimWindow* window = btrcQtWindowWithId(windowId);
	if (window == nullptr) { return false; }
	if (btrcShimMapDriverButton(button) == 1u && QRectF(window->content->rect()).contains(x, y)) {
		QWidget* hit = window->content->childAt((int)x, (int)y);
		for (; hit != nullptr && hit != window->content; hit = hit->parentWidget()) {
			if (auto* target = qobject_cast<QAbstractButton*>(hit)) {
				target->click();
				return true;
			}
		}
	}
	return btrcShimEmitClickEvents(injected, nullptr, windowId, x, y, button, clickCount);
}

bool btrcShimInjectDrag(unsigned int windowId, double fromX, double fromY, double toX, double toY, int steps) {
	return btrcQtWindowWithId(windowId) != nullptr && btrcShimEmitDragEvents(injected, nullptr, windowId, fromX, fromY, toX, toY, steps);
}

bool btrcShimInjectScroll(unsigned int windowId, double x, double y, double dx, double dy, bool momentum) {
	return btrcQtWindowWithId(windowId) != nullptr && btrcShimEmitScrollEvents(injected, nullptr, windowId, x, y, dx, dy, momentum);
}

bool btrcShimInjectTwoFingerSwipe(unsigned int windowId, double x, double y, double dx, double dy, int steps) {
	return btrcQtWindowWithId(windowId) != nullptr && btrcShimEmitTwoFingerSwipeEvents(injected, nullptr, windowId, x, y, dx, dy, steps, (double)btrcShimTicksNS() / 1e9);
}

bool btrcShimInjectPinch(unsigned int windowId, double x, double y, double magnification, int steps) {
	return btrcQtWindowWithId(windowId) != nullptr && btrcShimEmitPinchEvents(injected, nullptr, windowId, x, y, magnification, steps, (double)btrcShimTicksNS() / 1e9);
}

bool btrcShimInjectKey(unsigned int windowId, const char* keyName, const char* text, unsigned int keyModifiers) {
	return btrcQtWindowWithId(windowId) != nullptr && btrcShimEmitKeyEvents(injected, nullptr, windowId, keyName, text, keyModifiers);
}

/* The last picture BTRC showed, or opaque black, with the controls over it. */
unsigned char* btrcShimCaptureWindowRgba(unsigned int windowId, int* outWidth, int* outHeight) {
	if (outWidth == nullptr || outHeight == nullptr) { return nullptr; }
	*outWidth = 0;
	*outHeight = 0;
	BtrcShimWindow* window = btrcQtWindowWithId(windowId);
	if (window == nullptr) { return nullptr; }
	int width = btrcShimWindowPixelWidth(window);
	int height = btrcShimWindowPixelHeight(window);
	if (width <= 0 || height <= 0 || (size_t)width > SIZE_MAX / 4u / (size_t)height) { return nullptr; }
	size_t length = (size_t)width * (size_t)height * 4u;
	auto* rgba = (unsigned char*)calloc(1, length);
	if (rgba == nullptr) { return nullptr; }
	QImage shown = window->picture.convertToFormat(QImage::Format_RGBA8888);
	if (!shown.isNull() && shown.width() == width && shown.height() == height) {
		for (int row = 0; row < height; row++) { memcpy(rgba + (size_t)row * (size_t)width * 4u, shown.constScanLine(row), (size_t)width * 4u); }
	} else {
		for (size_t index = 3; index < length; index += 4u) { rgba[index] = 255u; }
	}
	(void)btrcShimWindowDrawControls(window, rgba, width, height);
	*outWidth = width;
	*outHeight = height;
	return rgba;
}
