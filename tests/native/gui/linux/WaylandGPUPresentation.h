#ifndef BTRC_TEST_WAYLAND_GPU_PRESENTATION_H
#define BTRC_TEST_WAYLAND_GPU_PRESENTATION_H
#include <stdbool.h>
#include "../../../../src/runtime/gpu/btrc_gpu_driver.h"

bool openSoftwareWindow(void);
/* Attaches the window's GPU subsurface below its controls and fills `source` for the driver. */
bool attachGPUView(BtrcGpuSurfaceSource *source);
bool waitForInput(void);
void closeSoftwareWindow(void);
#endif
