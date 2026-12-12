#ifndef BTRC_LINUX_SHARED_FRAME_H
#define BTRC_LINUX_SHARED_FRAME_H
#include "../Shim/ShimControls.h"

/* One shared frame view: its place in the window's scene, its endpoint, and
 * the frame it shows. A frame in system memory is sampled by the software
 * scene. Any other frame is handed to the compositor as it is, on a child
 * surface over the view's place, when the compositor imports its format. */
typedef struct BtrcLinuxFrameView BtrcLinuxFrameView;
bool btrcLinuxSupportsSharedFrames(void);
BtrcLinuxFrameView* btrcLinuxFrameCreate(unsigned int id);
void btrcLinuxFrameDestroy(BtrcLinuxFrameView* view);
/* What the scene places. The view keeps it. */
BtrcShimControl* btrcLinuxFramePicture(BtrcLinuxFrameView* view);
/* The endpoint's address, or NULL. It replaces the view's earlier endpoint. */
const char* btrcLinuxFrameListen(BtrcLinuxFrameView* view, int producerPid);
void btrcLinuxFrameDisconnect(BtrcLinuxFrameView* view);
bool btrcLinuxFramePresent(BtrcLinuxFrameView* view);
/* As btrcShimFrameAnnounce and btrcShimFrameTakeAnnouncement. */
void btrcLinuxFrameAnnounce(BtrcLinuxFrameView* view, bool announcing, unsigned int window);
bool btrcLinuxFrameTakeAnnouncement(BtrcLinuxFrameView* view);
int btrcLinuxFrameWidth(BtrcLinuxFrameView* view);
int btrcLinuxFrameHeight(BtrcLinuxFrameView* view);
/* True while the compositor reads the frame directly. */
bool btrcLinuxFrameDirect(BtrcLinuxFrameView* view);
/* Lets a capture of the window read a direct frame through a Vulkan device
 * (Linux/Wayland/SharedFrameCapture.c) instead of leaving it out. */
void btrcLinuxFrameCaptureWithGpu(BtrcLinuxFrameView* view);
/* The process's shared-frame telemetry as one JSON object: how acquire
 * points were waited for, release points signaled, whether the syncobj
 * render node is open, and the route each captured format and modifier was
 * read by. Valid until the next call; application thread. */
const char* btrcLinuxFrameTelemetry(void);
#endif
