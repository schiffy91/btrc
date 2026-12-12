#ifndef BTRC_WAYLAND_SHARED_FRAME_GLES_H
#define BTRC_WAYLAND_SHARED_FRAME_GLES_H
#include "../DmaBufReceiver.h"

/* Reads a frame through the system's EGL and OpenGL ES, for the frames a
 * Vulkan device will not import: compressed vendor layouts, 10-bit RGB and
 * YUV. Returns malloc'd, tightly packed rows of R, G, B, A bytes from the
 * top of the image, or NULL when no EGL device imports the frame. YUV is
 * converted with the frame's encoding and range; `planes` says whether the
 * reader converted it from the planes' samples itself, rather than leaving
 * the conversion to the driver. Application thread. */
unsigned char *btrcLinuxFrameReadGles(const BtrcDmaBufFrame *frame, bool *planes);
#endif
