/* What the Qt toolkit does on Wayland itself: the GPU surface below a
 * window, and a window's handle for the desktop portal's dialogs.
 *
 * Qt's Wayland platform shares its connection (QWaylandApplication) and
 * names a window's own surface by its window id. The GPU surface is a
 * subsurface of that one, placed below it under the content and taking no
 * input, so the pointer reaches Qt. A window Qt hides loses its surface,
 * and the subsurface follows the new one when it shows again.
 *
 * wp_viewporter and zxdg_exporter_v2 are not in wayland-client: their
 * interfaces are written out here from viewporter.xml and
 * xdg-foreign-unstable-v2.xml, requests and events in opcode order. */
#include "Qt.h"
#include <QtGui/QGuiApplication>
#include <QtGui/QWindow>
#include <wayland-client.h>

namespace {

enum { VIEWPORT_DESTROY, VIEWPORT_SET_SOURCE, VIEWPORT_SET_DESTINATION };
enum { VIEWPORTER_DESTROY, VIEWPORTER_GET_VIEWPORT };
enum { EXPORTER_DESTROY, EXPORTER_EXPORT_TOPLEVEL };
enum { EXPORTED_DESTROY };

const wl_interface* scalarArguments[4];
const wl_message viewportRequests[] = {
	{"destroy", "", nullptr},
	{"set_source", "ffff", scalarArguments},
	{"set_destination", "ii", scalarArguments},
};
const wl_interface viewportInterface = {"wp_viewport", 1, 3, viewportRequests, 0, nullptr};
const wl_interface* viewportCreation[] = {&viewportInterface, &wl_surface_interface};
const wl_message viewporterRequests[] = {
	{"destroy", "", nullptr},
	{"get_viewport", "no", viewportCreation},
};
const wl_interface viewporterInterface = {"wp_viewporter", 1, 2, viewporterRequests, 0, nullptr};

const wl_message exportedRequests[] = {{"destroy", "", nullptr}};
const wl_message exportedEvents[] = {{"handle", "s", scalarArguments}};
const wl_interface exportedInterface = {"zxdg_exported_v2", 1, 1, exportedRequests, 1, exportedEvents};
const wl_interface* exportCreation[] = {&exportedInterface, &wl_surface_interface};
const wl_message exporterRequests[] = {
	{"destroy", "", nullptr},
	{"export_toplevel", "no", exportCreation},
};
const wl_interface exporterInterface = {"zxdg_exporter_v2", 1, 2, exporterRequests, 0, nullptr};

struct Globals {
	wl_display* display = nullptr;
	wl_compositor* compositor = nullptr;
	wl_subcompositor* subcompositor = nullptr;
	wl_proxy* viewporter = nullptr;
	wl_proxy* exporter = nullptr;
};

Globals globals;

void onGlobal(void* data, wl_registry* registry, uint32_t name, const char* interface, uint32_t version) {
	auto* found = static_cast<Globals*>(data);
	(void)version;
	if (strcmp(interface, wl_compositor_interface.name) == 0) { found->compositor = static_cast<wl_compositor*>(wl_registry_bind(registry, name, &wl_compositor_interface, 4)); }
	else if (strcmp(interface, wl_subcompositor_interface.name) == 0) { found->subcompositor = static_cast<wl_subcompositor*>(wl_registry_bind(registry, name, &wl_subcompositor_interface, 1)); }
	else if (strcmp(interface, viewporterInterface.name) == 0) { found->viewporter = static_cast<wl_proxy*>(wl_registry_bind(registry, name, &viewporterInterface, 1)); }
	else if (strcmp(interface, exporterInterface.name) == 0) { found->exporter = static_cast<wl_proxy*>(wl_registry_bind(registry, name, &exporterInterface, 1)); }
}

void onGlobalRemoved(void* data, wl_registry* registry, uint32_t name) {
	(void)data;
	(void)registry;
	(void)name;
}

const wl_registry_listener registryListener = {onGlobal, onGlobalRemoved};

/* Qt's connection, when Qt runs on Wayland. */
wl_display* displayOfQt() {
	auto* wayland = qApp == nullptr ? nullptr : qApp->nativeInterface<QNativeInterface::QWaylandApplication>();
	return wayland == nullptr ? nullptr : wayland->display();
}

/* The globals, bound on a queue of their own so that nothing of Qt's is
 * dispatched while they arrive. The objects are then moved to the default
 * queue, which Qt dispatches; none of them has events. */
bool bindGlobals(wl_display* display) {
	if (globals.display == display) { return true; }
	globals = Globals();
	globals.display = display;
	wl_event_queue* queue = wl_display_create_queue(display);
	auto* wrapped = static_cast<wl_display*>(wl_proxy_create_wrapper(display));
	wl_proxy_set_queue(reinterpret_cast<wl_proxy*>(wrapped), queue);
	wl_registry* registry = wl_display_get_registry(wrapped);
	wl_proxy_wrapper_destroy(wrapped);
	wl_registry_add_listener(registry, &registryListener, &globals);
	wl_display_roundtrip_queue(display, queue);
	for (wl_proxy* proxy : {reinterpret_cast<wl_proxy*>(globals.compositor), reinterpret_cast<wl_proxy*>(globals.subcompositor), globals.viewporter, globals.exporter}) {
		if (proxy != nullptr) { wl_proxy_set_queue(proxy, nullptr); }
	}
	wl_registry_destroy(registry);
	wl_event_queue_destroy(queue);
	return true;
}

/* The window's own surface, which Qt names by its id on Wayland: none until
 * the window first shows. */
wl_surface* surfaceOf(BtrcShimWindow* window) {
	QWindow* native = window->window->windowHandle();
	return native == nullptr || !window->window->isVisible() ? nullptr : reinterpret_cast<wl_surface*>(native->winId());
}

/* Where the content sits on that surface: below the menu bar, and inside
 * the frame where Qt draws the decorations itself. */
QPoint contentOrigin(BtrcShimWindow* window) {
	QPoint origin = window->content->mapTo(window->window, QPoint(0, 0));
	QWindow* native = window->window->windowHandle();
	if (native != nullptr) { origin += QPoint(native->frameMargins().left(), native->frameMargins().top()); }
	return origin;
}

/* The parent the subsurface hangs from. */
QHash<BtrcShimWindow*, wl_surface*> parents;

void unlink(BtrcShimWindow* window) {
	if (window->subsurface != nullptr) {
		wl_subsurface_destroy(window->subsurface);
		window->subsurface = nullptr;
	}
	parents.remove(window);
}

} // namespace

/* Keep the GPU surface under the content. Its place applies with the
 * window's next commit, which the update brings. */
void btrcQtPlaceSurface(BtrcShimWindow* window) {
	if (window == nullptr || window->child == nullptr) { return; }
	wl_surface* parent = surfaceOf(window);
	if (parent != parents.value(window)) {
		unlink(window);
		if (parent != nullptr) {
			window->subsurface = wl_subcompositor_get_subsurface(globals.subcompositor, window->child, parent);
			wl_subsurface_place_below(window->subsurface, parent);
			wl_subsurface_set_desync(window->subsurface);
			parents.insert(window, parent);
		}
	}
	int width = window->content->width();
	int height = window->content->height();
	if (window->subsurface == nullptr || width <= 0 || height <= 0) { return; }
	QPoint origin = contentOrigin(window);
	wl_subsurface_set_position(window->subsurface, origin.x(), origin.y());
	wl_proxy_marshal_flags(window->viewport, VIEWPORT_SET_DESTINATION, nullptr, wl_proxy_get_version(window->viewport), 0, width, height);
	window->window->update();
}

bool btrcQtEnsureSurface(BtrcShimWindow* window) {
	if (window->child != nullptr) { return true; }
	wl_display* display = displayOfQt();
	if (display == nullptr) {
		btrcQtFail("the Qt toolkit presents GPU frames on Wayland only");
		return false;
	}
	bindGlobals(display);
	if (globals.compositor == nullptr || globals.subcompositor == nullptr || globals.viewporter == nullptr) {
		btrcQtFail("the compositor offers no subsurfaces or viewports");
		return false;
	}
	window->display = display;
	window->child = wl_compositor_create_surface(globals.compositor);
	window->viewport = wl_proxy_marshal_flags(globals.viewporter, VIEWPORTER_GET_VIEWPORT, &viewportInterface, wl_proxy_get_version(globals.viewporter), 0, nullptr, window->child);
	wl_proxy_marshal_flags(window->viewport, VIEWPORT_SET_DESTINATION, nullptr, wl_proxy_get_version(window->viewport), 0, qMax(1, window->width), qMax(1, window->height));
	wl_region* none = wl_compositor_create_region(globals.compositor);
	wl_surface_set_input_region(window->child, none);
	wl_region_destroy(none);
	btrcQtPlaceSurface(window);
	return true;
}

void btrcQtDestroySurface(BtrcShimWindow* window) {
	unlink(window);
	if (window->viewport != nullptr) {
		wl_proxy_marshal_flags(window->viewport, VIEWPORT_DESTROY, nullptr, wl_proxy_get_version(window->viewport), WL_MARSHAL_FLAG_DESTROY);
		window->viewport = nullptr;
	}
	if (window->child != nullptr) {
		wl_surface_destroy(window->child);
		window->child = nullptr;
	}
}

bool btrcShimWindowSurfaceSource(BtrcShimWindow* window, BtrcGpuSurfaceSource* source) {
	if (window == nullptr || source == nullptr || !btrcQtEnsureSurface(window)) { return false; }
	*source = BtrcGpuSurfaceSource{};
	source->kind = BTRC_GPU_SURFACE_WAYLAND;
	source->first = window->display;
	source->second = window->child;
	return true;
}

/* A window named for the portal: on Wayland an xdg-foreign handle the
 * compositor gives for the window's surface, which comes back on a queue of
 * the export's own; on X11 the window's id. */
struct BtrcShimWindowExport {
	QByteArray identifier;
	wl_event_queue* queue = nullptr;
	wl_proxy* exported = nullptr;
};

namespace {

void onHandle(void* data, wl_proxy* exported, const char* handle) {
	auto* record = static_cast<BtrcShimWindowExport*>(data);
	(void)exported;
	if (handle != nullptr && handle[0] != '\0') { record->identifier = QByteArray("wayland:") + handle; }
}

/* A listener is an array of function pointers in event order. */
struct ExportedListener {
	void (*handle)(void* data, wl_proxy* exported, const char* handle);
};

const ExportedListener exportedListener = {onHandle};

BtrcShimWindowExport* portalExport(BtrcShimWindow* window) {
	if (window == nullptr || !window->window->isVisible()) { return nullptr; }
	QString platform = QGuiApplication::platformName();
	if (platform == QLatin1String("xcb")) {
		auto* record = new BtrcShimWindowExport;
		record->identifier = QByteArray("x11:") + QByteArray::number((qulonglong)window->window->winId(), 16);
		return record;
	}
	wl_display* display = displayOfQt();
	wl_surface* surface = display == nullptr ? nullptr : surfaceOf(window);
	if (surface == nullptr) { return nullptr; }
	bindGlobals(display);
	if (globals.exporter == nullptr) { return nullptr; }
	auto* record = new BtrcShimWindowExport;
	record->queue = wl_display_create_queue(display);
	auto* exporter = static_cast<wl_proxy*>(wl_proxy_create_wrapper(globals.exporter));
	wl_proxy_set_queue(exporter, record->queue);
	record->exported = wl_proxy_marshal_flags(exporter, EXPORTER_EXPORT_TOPLEVEL, &exportedInterface, wl_proxy_get_version(exporter), 0, nullptr, surface);
	wl_proxy_wrapper_destroy(exporter);
	wl_proxy_add_listener(record->exported, reinterpret_cast<void (**)(void)>(const_cast<ExportedListener*>(&exportedListener)), record);
	wl_display_flush(display);
	return record;
}

/* Empty until the compositor has answered: each call reads what has come. */
const char* portalIdentifier(BtrcShimWindowExport* record) {
	if (record == nullptr) { return nullptr; }
	if (record->identifier.isEmpty() && record->queue != nullptr) {
		wl_display* display = displayOfQt();
		if (display != nullptr) { wl_display_roundtrip_queue(display, record->queue); }
	}
	return record->identifier.isEmpty() ? nullptr : record->identifier.constData();
}

void portalRelease(BtrcShimWindowExport* record) {
	if (record == nullptr) { return; }
	if (record->exported != nullptr) { wl_proxy_marshal_flags(record->exported, EXPORTED_DESTROY, nullptr, wl_proxy_get_version(record->exported), WL_MARSHAL_FLAG_DESTROY); }
	if (record->queue != nullptr) { wl_event_queue_destroy(record->queue); }
	delete record;
}

} // namespace

const BtrcShimPortalFamily btrcQtPortalFamily = {
	.size = sizeof(BtrcShimPortalFamily),
	.portalExport = portalExport,
	.portalIdentifier = portalIdentifier,
	.portalRelease = portalRelease,
};
