#ifndef BTRC_TOOLKIT_QT_H
#define BTRC_TOOLKIT_QT_H
/* What the Qt toolkit module's sources share (docs/design/native-and-themed-ui.md,
 * section 8). The module is Qt 6 Widgets: each window is a QMainWindow whose
 * menu bar is the application's, and whose central widget is a canvas where
 * BTRC places real Qt widgets at the frames its own layout computed. Qt's
 * platform style draws them: Breeze on Plasma, Fusion elsewhere. A window's
 * drawn content is a Wayland subsurface below it.
 *
 * The module is written without moc: widgets are subclasses that override
 * Qt's event handlers, and signals connect to lambdas. It defines the
 * shim's functions under their own names with hidden visibility, so they
 * never meet the program's dispatcher of the same names; only
 * btrcShimToolkitEntry leaves the library. Every function belongs to the
 * thread that called btrcShimInit, except btrcShimPushWake. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
/* Qt's emit, signals and slots macros would rewrite the shim's own names. */
#define QT_NO_KEYWORDS
#include <QtCore/QList>
#include <QtCore/QPointer>
#include <QtCore/QRect>
#include <QtGui/QImage>
#include <QtWidgets/QMainWindow>
#include <QtWidgets/QWidget>
#include <stdlib.h>
#include <string.h>

class QTimer;
struct wl_display;
struct wl_surface;
struct wl_subsurface;
struct wl_proxy;

#pragma GCC visibility push(hidden)
#include "../../Shim/ShimToolkit.h"

class BtrcQtCanvas;
class BtrcQtWindow;

struct BtrcShimWindow {
	unsigned int id = 0;
	BtrcQtWindow* window = nullptr;
	BtrcQtCanvas* content = nullptr;
	bool textInput = false;
	bool mapped = false;
	bool minimized = false;
	bool focused = false;
	bool fullScreen = false;
	bool fullScreenAsked = false;
	bool pointerInside = false;
	double pointerX = 0.0;
	double pointerY = 0.0;
	int width = 0;
	int height = 0;
	/* The display link: frames are wanted, and one has been asked of Qt. */
	bool frames = false;
	QTimer* frameClock = nullptr;
	unsigned long long frameSequence = 0;
	/* A context menu being shown. */
	BtrcShimMenu* popupMenu = nullptr;
	/* The last picture BTRC showed under the controls. */
	QImage picture;
	/* The text input area, for the input method. */
	QRect inputArea;
	/* The GPU surface below the window (Wayland.cpp). */
	wl_display* display = nullptr;
	wl_surface* child = nullptr;
	wl_subsurface* subsurface = nullptr;
	wl_proxy* viewport = nullptr;
};

/* Window.cpp: the event queue and the windows. A push may come from any
 * thread; false when the queue is full. */
bool btrcQtPush(const BtrcShimEvent& event, const char* text = nullptr);
void btrcQtPushWindow(BtrcShimWindow* window, unsigned int type);
void btrcQtFail(const char* reason);
const QList<BtrcShimWindow*>& btrcQtWindows();
BtrcShimWindow* btrcQtWindowWithId(unsigned int id);
/* The shim's modifier mask of a Qt one. */
unsigned int btrcQtModifiers(Qt::KeyboardModifiers modifiers);
/* The shim's key, and its scancode, of a Qt key. */
unsigned int btrcQtKey(int key);
unsigned int btrcQtScancode(int key);
/* Lets Qt run what is pending without waiting. */
void btrcQtTurn();

/* Controls.cpp: a control around a widget, and the window's canvas. */
BtrcShimControl* btrcQtControlNew(unsigned int id, QWidget* widget);
QWidget* btrcQtControlWidget(BtrcShimControl* control);
BtrcShimWindow* btrcQtControlWindow(BtrcShimControl* control);
bool btrcQtControlClosed(BtrcShimControl* control);
void btrcQtControlPush(BtrcShimControl* control, unsigned int type, int data = 0, const char* text = nullptr, double value = 0.0);
/* What runs when BTRC destroys the control, before its widget goes. */
void btrcQtControlOnDestroy(BtrcShimControl* control, void (*release)(void* state), void* state);
void* btrcQtControlState(BtrcShimControl* control);
/* Straight RGBA rows as a premultiplied image Qt draws fast. */
QImage btrcQtImage(const unsigned char* rgba, int width, int height);

/* The window's content: where each control sits in a slot at the frame
 * BTRC gave it, clipped to what its ancestors show, over the last picture
 * BTRC showed. */
class BtrcQtCanvas : public QWidget {
public:
	explicit BtrcQtCanvas(BtrcShimWindow* window);
	BtrcShimWindow* owner;
	/* The slots of the placement under way, back to front, and its holes. */
	QList<QWidget*> placing;
	QList<QPair<int, QRect>> holes;
	QList<QPointer<QWidget>> placed;

protected:
	void paintEvent(QPaintEvent* event) override;
	void resizeEvent(QResizeEvent* event) override;
	void moveEvent(QMoveEvent* event) override;
	void mouseMoveEvent(QMouseEvent* event) override;
	void mousePressEvent(QMouseEvent* event) override;
	void mouseReleaseEvent(QMouseEvent* event) override;
	void mouseDoubleClickEvent(QMouseEvent* event) override;
	void wheelEvent(QWheelEvent* event) override;
	void enterEvent(QEnterEvent* event) override;
	void leaveEvent(QEvent* event) override;
	void inputMethodEvent(QInputMethodEvent* event) override;
	QVariant inputMethodQuery(Qt::InputMethodQuery query) const override;
	bool event(QEvent* event) override;
};

/* A top-level window: closing it asks BTRC, and its keys reach BTRC after
 * the controls leave them. */
class BtrcQtWindow : public QMainWindow {
public:
	explicit BtrcQtWindow(BtrcShimWindow* window);
	BtrcShimWindow* owner;

protected:
	void closeEvent(QCloseEvent* event) override;
	void keyPressEvent(QKeyEvent* event) override;
	void keyReleaseEvent(QKeyEvent* event) override;
	void changeEvent(QEvent* event) override;
	void showEvent(QShowEvent* event) override;
	void hideEvent(QHideEvent* event) override;
	bool event(QEvent* event) override;
};

/* Wayland.cpp: the GPU surface below the window, and portal handles. */
bool btrcQtEnsureSurface(BtrcShimWindow* window);
void btrcQtPlaceSurface(BtrcShimWindow* window);
void btrcQtDestroySurface(BtrcShimWindow* window);

/* Menus.cpp. */
void btrcQtAttachMenuBar(BtrcShimWindow* window);
void btrcQtForgetWindowMenus(BtrcShimWindow* window);

/* External.cpp: runs the pollers other libraries registered. Returns how
 * long the loop may sleep for them in milliseconds, or -1. */
int btrcQtRunPollers();

/* The optional families. */
extern const BtrcShimCanvasFamily btrcQtCanvasFamily;
extern const BtrcShimSharedFrameFamily btrcQtSharedFrameFamily;
extern const BtrcShimExternalFamily btrcQtExternalFamily;
extern const BtrcShimPortalFamily btrcQtPortalFamily;
#pragma GCC visibility pop
#endif
