#ifndef BTRC_EMBEDDED_WEB_HOST_H
#define BTRC_EMBEDDED_WEB_HOST_H
/* The GUI owns control layout, lifetimes and event delivery. An optional
 * embedded engine creates one such control and serves the IWebView operations.
 * Install a process-lifetime table before creating a web view. The engine's
 * control is an external control (Shim/ShimExternal.h) of the chosen toolkit. */
#include "../Shim/ShimWeb.h"
#include "../Shim/ShimExternal.h"
#include <stddef.h>

typedef struct BtrcEmbeddedWebBackend {
	BtrcShimControl* (*create)(unsigned int id);
	void (*serveDirectory)(BtrcShimControl*, const char*);
	void (*serveFiles)(BtrcShimControl*);
	void (*serveFile)(BtrcShimControl*, const char*, const unsigned char*, unsigned long long);
	void (*allowOrigin)(BtrcShimControl*, const char*);
	void (*load)(BtrcShimControl*, const char*);
	void (*post)(BtrcShimControl*, const char*);
} BtrcEmbeddedWebBackend;

void btrcShimRegisterWebBackend(const BtrcEmbeddedWebBackend* backend);
#endif
