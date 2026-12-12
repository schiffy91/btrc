#ifndef BTRC_TOOLKIT_GTK_H
#define BTRC_TOOLKIT_GTK_H
/* What the GTK toolkit module's sources share (docs/design/native-and-themed-ui.md,
 * section 8). The module is GTK 4 with libadwaita: each window is an
 * AdwWindow with an AdwHeaderBar over an AdwToastOverlay, and inside that a
 * canvas where BTRC places real GTK widgets at the frames its own layout
 * computed. A window's drawn content is a Wayland subsurface below it.
 *
 * The module defines the shim's functions under their own names with hidden
 * visibility, so they never meet the program's dispatcher of the same names;
 * only btrcShimToolkitEntry leaves the library. Every function belongs to
 * the thread that called btrcShimInit, except btrcShimPushWake. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
/* GTK's headers are not pedantic C11, and modules build with -pedantic-errors. */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wpedantic"
#include <adwaita.h>
#include <gdk/gdkkeysyms.h>
#ifdef GDK_WINDOWING_WAYLAND
#include <gdk/wayland/gdkwayland.h>
#include <wayland-client.h>
#endif
#ifdef GDK_WINDOWING_X11
#include <gdk/x11/gdkx.h>
#endif
#pragma GCC diagnostic pop
#include <math.h>
#include <stdlib.h>
#include <string.h>

#pragma GCC visibility push(hidden)
#include "../../Shim/ShimToolkit.h"

struct BtrcShimWindow {
	unsigned int id;
	GtkWidget* window;
	GtkWidget* header;
	/* The header bar's primary menu, when the application has a menu bar. */
	GtkWidget* primaryMenu;
	GtkWidget* toasts;
	/* The canvas: the window's content. */
	GtkWidget* content;
	GtkIMContext* input;
	GtkEventController* keys;
	/* The application menu's shortcuts, in this window. */
	GtkEventController* shortcuts;
	bool textInput;
	bool mapped;
	bool minimized;
	bool pointerInside;
	double pointerX;
	double pointerY;
	int width;
	int height;
	int minimumWidth;
	int minimumHeight;
	/* The display link: a tick callback while frames are wanted. */
	guint tick;
	unsigned long long frameSequence;
	/* Modes: on now, and asked for and not yet answered. */
	bool fullScreen;
	bool fullScreenAsked;
	bool keyboardGrab;
	bool keyboardGrabAsked;
	/* A picture cursor, kept while it is shown. */
	GdkTexture* cursorPicture;
	double cursorScale;
	int cursorHotX;
	int cursorHotY;
	/* A context menu being shown. */
	GtkWidget* popup;
	BtrcShimMenu* popupMenu;
	gulong popupClosed;
	/* The last picture BTRC showed under the controls, for captures. */
	unsigned char* picture;
	int pictureWidth;
	int pictureHeight;
#ifdef GDK_WINDOWING_WAYLAND
	struct wl_display* display;
	struct wl_surface* child;
	struct wl_subsurface* subsurface;
	struct wl_proxy* viewport;
#endif
};

/* Window.c: the event queue and the windows. A push may come from any
 * thread; false when the queue is full. */
bool btrcGtkPush(const BtrcShimEvent* event, const char* text);
void btrcGtkPushWindow(BtrcShimWindow* window, unsigned int type);
/* The module's last failure, for btrcShimError. */
void btrcGtkFail(const char* reason);
GList* btrcGtkWindowList(void);
BtrcShimWindow* btrcGtkWindowWithId(unsigned int id);
/* Turns the main context once without blocking, or sleeps a little. */
void btrcGtkTurn(void);

/* Controls.c: a control around a widget. */
BtrcShimControl* btrcGtkControlNew(unsigned int id, GtkWidget* widget);
GtkWidget* btrcGtkControlWidget(BtrcShimControl* control);
/* The window whose canvas shows the control, or NULL. */
BtrcShimWindow* btrcGtkControlWindow(BtrcShimControl* control);
bool btrcGtkControlClosed(BtrcShimControl* control);
void btrcGtkControlPushText(BtrcShimControl* control, unsigned int type, int data, const char* text);
/* What runs when BTRC destroys the control, before its widget leaves. */
void btrcGtkControlOnDestroy(BtrcShimControl* control, void (*release)(void* state), void* state);
void* btrcGtkControlState(BtrcShimControl* control);
/* Put another widget in the control's place; the control then holds it. */
void btrcGtkControlReplaceWidget(BtrcShimControl* control, GtkWidget* widget);

/* Canvas.c: the window's content, where each control sits in a slot at the
 * frame BTRC gave it, clipped to what its ancestors show. */
GtkWidget* btrcGtkCanvasNew(void);
GtkWidget* btrcGtkSlotNew(GtkWidget* control);
void btrcGtkSlotSetChild(GtkWidget* slot, GtkWidget* control);
void btrcGtkCanvasBegin(GtkWidget* canvas);
void btrcGtkCanvasPlace(GtkWidget* canvas, GtkWidget* slot, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight);
void btrcGtkCanvasPlaceHole(GtkWidget* canvas, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight);
void btrcGtkCanvasEnd(GtkWidget* canvas);
bool btrcGtkSlotPlaced(GtkWidget* slot);
void btrcGtkCanvasSettle(GtkWidget* canvas);
void btrcGtkCanvasSnapshotControls(GtkWidget* canvas, GtkSnapshot* snapshot);
void btrcGtkCanvasSetPicture(GtkWidget* canvas, const unsigned char* pixels, int width, int height);
void btrcGtkCanvasAwaitLayout(GtkWidget* canvas);

/* Surface.c: the GPU surface below the window. */
bool btrcGtkEnsureSurface(BtrcShimWindow* window);
void btrcGtkPlaceSurface(BtrcShimWindow* window);
void btrcGtkDestroySurface(BtrcShimWindow* window);

/* Menus.c. */
void btrcGtkAttachMenuBar(BtrcShimWindow* window);
void btrcGtkForgetWindowMenus(BtrcShimWindow* window);

/* External.c: runs the pollers other libraries registered. Returns how
 * long the loop may sleep for them in milliseconds, or -1 for as long as it
 * likes. */
int btrcGtkRunPollers(void);

/* The optional families. */
extern const BtrcShimCanvasFamily btrcGtkCanvasFamily;
extern const BtrcShimSharedFrameFamily btrcGtkSharedFrameFamily;
extern const BtrcShimExternalFamily btrcGtkExternalFamily;
extern const BtrcShimPortalFamily btrcGtkPortalFamily;
#pragma GCC visibility pop
#endif
