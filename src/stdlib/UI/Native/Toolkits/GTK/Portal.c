/* A GTK window named for the desktop portal's dialogs (ShimPortal.h): on
 * Wayland an xdg-foreign handle GDK exports for the toplevel, which comes
 * back asynchronously, and on X11 the window's id. */
#include "Gtk.h"

struct BtrcShimWindowExport {
	char* identifier;
	GWeakRef surface;
	unsigned int references;
	bool released;
};

static void unref(gpointer data) {
	BtrcShimWindowExport* exported = data;
	if (--exported->references > 0) { return; }
	g_weak_ref_clear(&exported->surface);
	g_free(exported->identifier);
	g_free(exported);
}

#ifdef GDK_WINDOWING_WAYLAND
static void onExported(GdkToplevel* toplevel, const char* handle, gpointer data) {
	BtrcShimWindowExport* exported = data;
	if (handle == NULL || handle[0] == '\0') { return; }
	if (exported->released) {
		gdk_wayland_toplevel_drop_exported_handle(toplevel, handle);
		return;
	}
	exported->identifier = g_strconcat("wayland:", handle, NULL);
}
#endif

static BtrcShimWindowExport* portalExport(BtrcShimWindow* window) {
	GdkSurface* surface = window == NULL ? NULL : gtk_native_get_surface(GTK_NATIVE(window->window));
	if (surface == NULL || !gdk_surface_get_mapped(surface)) { return NULL; }
	BtrcShimWindowExport* exported = g_new0(BtrcShimWindowExport, 1);
	exported->references = 1;
	g_weak_ref_init(&exported->surface, surface);
#ifdef GDK_WINDOWING_WAYLAND
	if (GDK_IS_WAYLAND_TOPLEVEL(surface) && gdk_wayland_toplevel_export_handle(GDK_TOPLEVEL(surface), onExported, exported, unref)) {
		exported->references++;
		return exported;
	}
#endif
#ifdef GDK_WINDOWING_X11
	if (GDK_IS_X11_SURFACE(surface)) {
		/* GTK 4 deprecates its X11 backend's API ahead of removing the
		 * backend; until then it is the only way to an X window's id. */
		G_GNUC_BEGIN_IGNORE_DEPRECATIONS
		exported->identifier = g_strdup_printf("x11:%lx", (unsigned long)gdk_x11_surface_get_xid(surface));
		G_GNUC_END_IGNORE_DEPRECATIONS
		return exported;
	}
#endif
	unref(exported);
	return NULL;
}

/* NULL until the compositor has answered. */
static const char* portalIdentifier(BtrcShimWindowExport* exported) { return exported == NULL ? NULL : exported->identifier; }

static void portalRelease(BtrcShimWindowExport* exported) {
	if (exported == NULL) { return; }
	exported->released = true;
#ifdef GDK_WINDOWING_WAYLAND
	GdkSurface* surface = g_weak_ref_get(&exported->surface);
	if (surface != NULL && GDK_IS_WAYLAND_TOPLEVEL(surface) && exported->identifier != NULL && !gdk_surface_is_destroyed(surface)) { gdk_wayland_toplevel_drop_exported_handle(GDK_TOPLEVEL(surface), exported->identifier + strlen("wayland:")); }
	if (surface != NULL) { g_object_unref(surface); }
#endif
	unref(exported);
}

const BtrcShimPortalFamily btrcGtkPortalFamily = {
	.size = sizeof(BtrcShimPortalFamily),
	.portalExport = portalExport,
	.portalIdentifier = portalIdentifier,
	.portalRelease = portalRelease,
};
