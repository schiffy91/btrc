#ifndef BTRC_SHIM_EXTERNAL_H
#define BTRC_SHIM_EXTERNAL_H
/* External controls: a control whose content another library draws, such as
 * the embedded web engine (WebView/Linux/GtkWeb.c). The toolkit places it
 * like any control. By default the library paints the control's pixels on
 * request and takes the input the toolkit forwards to it; a toolkit that
 * can show the library's own widget adopts it instead
 * (btrcShimExternalAdoptWidget), and then neither paint nor input is asked
 * of the library.
 *
 * Every function belongs to the thread that called btrcShimInit. */
#include <stdbool.h>
#include <stddef.h>
#include "ShimControls.h"

typedef struct BtrcShimExternalMethods {
	void (*destroy)(void* state);
	/* Where the control is now: its frame in window points, whether it shows,
	 * and the window's pixels per point. */
	void (*place)(void* state, int x, int y, int width, int height, bool visible, double scale);
	/* Draw the control into straight-alpha RGBA rows; false when it has no
	 * picture yet. */
	bool (*paint)(void* state, unsigned char* rgba, size_t stride, int width, int height);
	/* Input over the control, in its own points: a BtrcShimEventType, the
	 * position, the button and the BtrcShimModifier mask. */
	void (*pointer)(void* state, unsigned int type, double x, double y, unsigned int button, unsigned int modifiers);
	void (*scroll)(void* state, double x, double y, double dx, double dy, bool precise, unsigned int modifiers);
	void (*key)(void* state, unsigned int type, unsigned int key, unsigned int scancode, unsigned int modifiers, bool repeat);
	void (*text)(void* state, const char* utf8);
	void (*focus)(void* state, bool focused);
} BtrcShimExternalMethods;

/* A control drawn by `methods`, which the control borrows for its lifetime;
 * NULL when the toolkit has none. Destroying the control calls destroy. */
BtrcShimControl* btrcShimExternalCreate(unsigned int id, void* state, const BtrcShimExternalMethods* methods);
/* The state the control was made with, or NULL once it is closed. */
void* btrcShimExternalState(BtrcShimControl* control);
/* The library has a new picture: paint will be asked for it. */
void btrcShimExternalMarkDirty(BtrcShimControl* control);
/* Queue a BTRC_SHIM_EVENT_CONTROL_* event of `type` for the control, with
 * data1 and a text copied for the event. */
void btrcShimExternalPushText(BtrcShimControl* control, unsigned int type, int data, const char* text);
/* Call `poll` on every turn of the toolkit's loop. It returns how many
 * milliseconds it may wait for (0 to be called again at once), or a
 * negative number when it has nothing to wait for. */
void btrcShimExternalRegisterPoller(int (*poll)(void* context), void* context);
/* Show `widget`, a GtkWidget* the library made, as the control: the
 * toolkit places, draws and gives input to it itself. False when the toolkit
 * cannot show a GTK widget; the library then paints. */
bool btrcShimExternalAdoptWidget(BtrcShimControl* control, void* widget);
#endif
