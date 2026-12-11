#ifndef BTRC_WEB_DOM_FRAME_H
#define BTRC_WEB_DOM_FRAME_H
/* Shared frames on the web: a <canvas> that shows frames another browsing
 * context of the same origin hands over.
 *
 * The producer is an iframe, a window this page opened or was opened by, or
 * a script on the page itself (which may relay what a worker posts to it).
 * It posts one message for each frame to the window that hosts the view:
 *
 *     target.postMessage({ btrcFrame: address, frame: frame }, origin, [frame]);
 *
 * `address` is the string btrcWebDomFrameListen returned and `frame` is a
 * VideoFrame or an ImageBitmap, transferred, so nothing is copied. The view
 * takes a message only when the event's origin is the page's own origin, the
 * address names its current session and the frame is no larger than 16,384
 * pixels on a side and 35,389,440 pixels in all. A browser has no process
 * identifiers to check: the origin and the unguessable address are the check.
 *
 * postMessage cannot refuse a sender, so the view answers each message from
 * its own origin on the event's source:
 *
 *     { btrcFrameReply: address, accepted: true | false }
 *
 * `accepted` is false when two frames already wait, the address is not
 * current or the frame is not one the view takes. A refused frame is closed.
 * The producer sends its next frame after the reply and sends a refused one
 * again later; that is how it learns the consumer is behind.
 *
 * While announcing, each accepted frame is counted once and wakes the
 * application with BTRC_WEB_DOM_EVENT_FRAME_AVAILABLE for the view's element;
 * btrcWebDomFrameTakeAnnouncement hands the count over one frame at a time.
 *
 * Built for a host, the same bookkeeping runs with no browser: a test stands
 * in for the message event with btrcWebDomFrameTestDeliver, and a presented
 * frame becomes the element's pixels. */

#include <stdbool.h>

enum { BTRC_WEB_DOM_FRAME_HELD_LIMIT = 2, BTRC_WEB_DOM_FRAME_VIEW_LIMIT = 64 };

/* A new <canvas> element for one frame view, or 0 when the page already has
 * BTRC_WEB_DOM_FRAME_VIEW_LIMIT of them or the element cannot be made. */
int btrcWebDomFrameCreate(void);

/* Drop the session and every waiting frame, then forget the view. Call it
 * before the element is destroyed. */
void btrcWebDomFrameRelease(int elementId);

/* Start a new session and return its address, valid until the next listen,
 * disconnect or release. Waiting frames of the last session are closed.
 * NULL when the browser has no secure random numbers to make an address of. */
const char* btrcWebDomFrameListen(int elementId);

/* End the session: close the waiting frames and clear the picture. */
void btrcWebDomFrameDisconnect(int elementId);

/* Draw the oldest waiting frame, aspect-fit, and close it. False when no
 * frame waits or the browser could not draw the one that did. */
bool btrcWebDomFramePresent(int elementId);

/* Turn announcements on or off. Turning them off forgets the ones not taken. */
void btrcWebDomFrameAnnounce(int elementId, bool announcing);

/* True once for each frame accepted while announcing. */
bool btrcWebDomFrameTakeAnnouncement(int elementId);

/* Size in pixels of the frame last presented; 0 before the first. */
int btrcWebDomFrameWidth(int elementId);
int btrcWebDomFrameHeight(int elementId);

/* Host builds only. One message event: a frame of one colour for `address`.
 * Returns what the reply's `accepted` would say. */
bool btrcWebDomFrameTestDeliver(const char* address, bool sameOrigin, int width, int height, unsigned int rgba);

/* Host builds only. Frames delivered and not yet closed, across all views. */
int btrcWebDomFrameTestOpenFrames(void);

#endif
