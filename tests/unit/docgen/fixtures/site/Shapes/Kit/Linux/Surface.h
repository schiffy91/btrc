/* The native binding header the fixture manifest names for Linux. Only
 * package resolution reads it; no fixture program calls into it. */
#ifndef SAMPLE_SURFACE_H
#define SAMPLE_SURFACE_H

int sampleSurfaceOpen(int width, int height);

#endif
