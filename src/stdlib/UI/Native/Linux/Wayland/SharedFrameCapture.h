#ifndef BTRC_WAYLAND_SHARED_FRAME_CAPTURE_H
#define BTRC_WAYLAND_SHARED_FRAME_CAPTURE_H
#include "Platform.h"
#include "../SharedFrame.h"
#include "../DmaBufReceiver.h"

/* Reads a frame the compositor shows directly into the rows a capture
 * draws: malloc'd DRM XRGB8888 or ARGB8888 texels. False when it cannot.
 * Application thread. */
typedef bool (*BtrcLinuxFrameReader)(const BtrcDmaBufFrame *frame, BtrcWaylandCapturedPicture *picture);

/* Gives the view its reader. Until it has one, a capture of a direct frame
 * fails instead of leaving the frame out. */
void btrcLinuxFrameSetReader(BtrcLinuxFrameView *view, BtrcLinuxFrameReader reader);
#endif
