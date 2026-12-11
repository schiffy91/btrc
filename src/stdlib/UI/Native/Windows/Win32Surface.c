/* The driver surface of a Win32 window's drawn content; ../Shim/ShimSurface.h is the contract. */
#include "../Shim/ShimBuiltinNames.h"
#include "../Shim/ShimSurface.h"

/* The window's content window and its module, as Win32ShimPrivate.h has
 * them: this file names the driver's records and nothing of Win32. */
void* btrcWinContentWindow(BtrcShimWindow* window);
void* btrcWinContentModule(void);

bool btrcShimWindowSurfaceSource(BtrcShimWindow* window, BtrcGpuSurfaceSource* source) {
	if (window == NULL || source == NULL) { return false; }
	void* hwnd = btrcWinContentWindow(window);
	if (hwnd == NULL) { return false; }
	*source = (BtrcGpuSurfaceSource){.kind = BTRC_GPU_SURFACE_WIN32, .first = btrcWinContentModule(), .second = hwnd};
	return true;
}
