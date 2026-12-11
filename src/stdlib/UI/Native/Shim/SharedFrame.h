#ifndef BTRC_SHIM_SHARED_FRAME_H
#define BTRC_SHIM_SHARED_FRAME_H
#include "ShimControls.h"

const char* btrcShimFrameTransport(void);
BtrcShimControl* btrcShimFrameCreate(unsigned int id);
const char* btrcShimFrameListen(BtrcShimControl* control, int producerPid);
void btrcShimFrameDisconnect(BtrcShimControl* control);
bool btrcShimFramePresent(BtrcShimControl* control);
/* While announcing, the view counts each frame the producer publishes to the
 * current endpoint and holds it for btrcShimFramePresent. With a window (its
 * btrcShimWindowId, zero for none) each count also queues one
 * BTRC_SHIM_EVENT_CONTROL_ACTIVATED for the control in that window. The count
 * outlives a change of window. Turning announcing off returns the view to
 * being asked: nothing watches the transport between calls. */
void btrcShimFrameAnnounce(BtrcShimControl* control, bool announcing, unsigned int window);
/* True once for each frame counted since the last call that returned false. */
bool btrcShimFrameTakeAnnouncement(BtrcShimControl* control);
int btrcShimFrameWidth(BtrcShimControl* control);
int btrcShimFrameHeight(BtrcShimControl* control);
#endif
