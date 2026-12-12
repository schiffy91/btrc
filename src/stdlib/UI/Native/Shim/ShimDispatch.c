/* The shim's functions on a platform with more than one toolkit: each one
 * forwards to the chosen toolkit's table (ShimToolkit.h). The choice is made
 * once, by btrcShimToolkitUse or, failing that, by btrcShimInit taking the
 * linked-in toolkit. Before then every call reaches the linked-in toolkit
 * without choosing it, as it did when it was the only one. */
#if defined(_WIN32)
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#else
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include <dlfcn.h>
#include <limits.h>
#include <unistd.h>
#endif
#include <stdatomic.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ShimToolkit.h"
#include "ShimSelection.h"

/* The linked-in toolkit (Linux/Wayland/Toolkit.c, Windows/Win32Toolkit.c). */
extern const BtrcShimToolkit btrcShimBuiltinToolkit;

static _Atomic(const BtrcShimToolkit*) chosenToolkit;
/* Big enough for any module path the loader builds, plus the reason. */
static char lastError[8192];

static const BtrcShimToolkit* btrcShimActive(void) {
	const BtrcShimToolkit* toolkit = atomic_load(&chosenToolkit);
	return toolkit != NULL ? toolkit : &btrcShimBuiltinToolkit;
}

/* Records why a choice failed; false, for returning. */
#define fail(format, first, second) ((void)snprintf(lastError, sizeof lastError, format, first, second), false)

/* Every member of a present family is set. */
#define BTRC_SHIM_CHECK(type, function, member, parameters, arguments) \
	if (family->member == NULL) { return fail("%s.%s is not set", familyName, #member); }
#define BTRC_SHIM_CHECK_VOID(function, member, parameters, arguments) \
	if (family->member == NULL) { return fail("%s.%s is not set", familyName, #member); }
#define BTRC_SHIM_FAMILY_CHECKER(Type, LIST) \
	static bool check##Type(const Btrc##Type* family, const char* familyName) { \
		if (family->size < sizeof(Btrc##Type)) { return fail("%s is older than this program's ABI%s", familyName, ""); } \
		LIST(BTRC_SHIM_CHECK, BTRC_SHIM_CHECK_VOID) \
		return true; \
	}
BTRC_SHIM_FAMILY_CHECKER(ShimCoreFamily, BTRC_SHIM_CORE)
BTRC_SHIM_FAMILY_CHECKER(ShimControlsFamily, BTRC_SHIM_CONTROLS)
BTRC_SHIM_FAMILY_CHECKER(ShimSurfaceFamily, BTRC_SHIM_SURFACE)
BTRC_SHIM_FAMILY_CHECKER(ShimCanvasFamily, BTRC_SHIM_CANVAS)
BTRC_SHIM_FAMILY_CHECKER(ShimMaterialFamily, BTRC_SHIM_MATERIAL)
BTRC_SHIM_FAMILY_CHECKER(ShimSharedFrameFamily, BTRC_SHIM_SHARED_FRAME)
BTRC_SHIM_FAMILY_CHECKER(ShimExternalFamily, BTRC_SHIM_EXTERNAL)
BTRC_SHIM_FAMILY_CHECKER(ShimPortalFamily, BTRC_SHIM_PORTAL)

/* A member appended after version 1's first layout, or null when the
 * table was built before it. */
#define BTRC_SHIM_APPENDED(toolkit, member) \
	((toolkit)->size >= offsetof(BtrcShimToolkit, member) + sizeof((toolkit)->member) ? (toolkit)->member : NULL)

static bool validTable(const BtrcShimToolkit* toolkit, const char* name) {
	if (toolkit->size < BTRC_SHIM_TOOLKIT_V1_SIZE) { return fail("the %s table is older than this program's ABI%s", name, ""); }
	if (toolkit->abiVersion != BTRC_SHIM_TOOLKIT_ABI) { return fail("the %s table has another ABI version%s", name, ""); }
	if (toolkit->name == NULL || strcmp(toolkit->name, name) != 0) { return fail("the module for %s names itself %s", name, toolkit->name == NULL ? "nothing" : toolkit->name); }
	if (toolkit->core == NULL || toolkit->controls == NULL || toolkit->surface == NULL) { return fail("the %s table lacks a required family%s", name, ""); }
	if (!checkShimCoreFamily(toolkit->core, "core") || !checkShimControlsFamily(toolkit->controls, "controls") || !checkShimSurfaceFamily(toolkit->surface, "surface")) { return false; }
	if (toolkit->canvas != NULL && !checkShimCanvasFamily(toolkit->canvas, "canvas")) { return false; }
	if (toolkit->material != NULL && !checkShimMaterialFamily(toolkit->material, "material")) { return false; }
	if (toolkit->sharedFrame != NULL && !checkShimSharedFrameFamily(toolkit->sharedFrame, "sharedFrame")) { return false; }
	const BtrcShimExternalFamily* external = BTRC_SHIM_APPENDED(toolkit, external);
	if (external != NULL && !checkShimExternalFamily(external, "external")) { return false; }
	const BtrcShimPortalFamily* portal = BTRC_SHIM_APPENDED(toolkit, portal);
	if (portal != NULL && !checkShimPortalFamily(portal, "portal")) { return false; }
	return true;
}

static bool validName(const char* name) {
	if (name == NULL || name[0] == '\0' || strlen(name) > 32) { return false; }
	for (const char* c = name; *c != '\0'; c++) {
		if (!((*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9'))) { return false; }
	}
	return true;
}

#if defined(_WIN32)
#define BTRC_SHIM_SEPARATOR ';'
#define BTRC_SHIM_SLASH "\\"
#define BTRC_SHIM_MODULE_FORMAT "%s\\btrc-toolkit-%s.dll"

static bool executableDirectory(char* directory, size_t size) {
	wchar_t wide[MAX_PATH];
	DWORD length = GetModuleFileNameW(NULL, wide, MAX_PATH);
	if (length == 0 || length >= MAX_PATH) { return false; }
	while (length > 0 && wide[length - 1] != L'\\' && wide[length - 1] != L'/') { length--; }
	if (length == 0) { return false; }
	wide[length - 1] = L'\0';
	return WideCharToMultiByte(CP_UTF8, 0, wide, -1, directory, (int)size, NULL, NULL) > 0;
}

/* The entry of the module at `path`, or null with the reason recorded. */
static BtrcShimToolkitEntryFn openModule(const char* path) {
	wchar_t wide[MAX_PATH];
	if (MultiByteToWideChar(CP_UTF8, 0, path, -1, wide, MAX_PATH) <= 0) { (void)fail("cannot convert the path %s%s", path, ""); return NULL; }
	if (GetFileAttributesW(wide) == INVALID_FILE_ATTRIBUTES) { return NULL; }
	HMODULE module = LoadLibraryExW(wide, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
	if (module == NULL) {
		char code[32];
		snprintf(code, sizeof code, "%lu", (unsigned long)GetLastError());
		(void)fail("cannot load %s: error %s", path, code);
		return NULL;
	}
	FARPROC entry = GetProcAddress(module, "btrcShimToolkitEntry");
	if (entry == NULL) {
		FreeLibrary(module);
		(void)fail("%s does not export btrcShimToolkitEntry%s", path, "");
		return NULL;
	}
	BtrcShimToolkitEntryFn function;
	memcpy(&function, &entry, sizeof function);
	return function;
}
#else
#define BTRC_SHIM_SEPARATOR ':'
#define BTRC_SHIM_SLASH "/"
#define BTRC_SHIM_MODULE_FORMAT "%s/libbtrc-toolkit-%s.so"

static bool executableDirectory(char* directory, size_t size) {
	ssize_t length = readlink("/proc/self/exe", directory, size - 1);
	if (length <= 0 || (size_t)length >= size - 1) { return false; }
	directory[length] = '\0';
	char* slash = strrchr(directory, '/');
	if (slash == NULL || slash == directory) { return false; }
	*slash = '\0';
	return true;
}

static BtrcShimToolkitEntryFn openModule(const char* path) {
	if (access(path, F_OK) != 0) { return NULL; }
	void* module = dlopen(path, RTLD_NOW | RTLD_LOCAL);
	if (module == NULL) {
		const char* reason = dlerror();
		(void)fail("cannot load %s: %s", path, reason == NULL ? "unknown error" : reason);
		return NULL;
	}
	void* entry = dlsym(module, "btrcShimToolkitEntry");
	if (entry == NULL) {
		dlclose(module);
		(void)fail("%s does not export btrcShimToolkitEntry%s", path, "");
		return NULL;
	}
	BtrcShimToolkitEntryFn function;
	memcpy(&function, &entry, sizeof function);
	return function;
}
#endif

/* Tries the module for `name` in one directory. Returns its table, or null
 * with *tried set when a file was there but failed. */
static const BtrcShimToolkit* moduleIn(const char* directory, const char* name, bool* tried) {
	char path[4096];
	int count = snprintf(path, sizeof path, BTRC_SHIM_MODULE_FORMAT, directory, name);
	if (count < 0 || (size_t)count >= sizeof path) { return NULL; }
	lastError[0] = '\0';
	BtrcShimToolkitEntryFn entry = openModule(path);
	if (entry == NULL) {
		if (lastError[0] != '\0') { *tried = true; }
		return NULL;
	}
	*tried = true;
	const BtrcShimToolkit* toolkit = entry(BTRC_SHIM_TOOLKIT_ABI);
	if (toolkit == NULL) {
		(void)fail("%s cannot serve this program's ABI%s", path, "");
		return NULL;
	}
	return validTable(toolkit, name) ? toolkit : NULL;
}

static const BtrcShimToolkit* findModule(const char* name) {
	bool tried = false;
	const char* configured = getenv("BTRC_UI_TOOLKIT_PATH");
	if (configured != NULL && configured[0] != '\0') {
		const char* start = configured;
		while (*start != '\0') {
			const char* end = strchr(start, BTRC_SHIM_SEPARATOR);
			size_t length = end == NULL ? strlen(start) : (size_t)(end - start);
			if (length > 0 && length < 4000) {
				char directory[4000];
				memcpy(directory, start, length);
				directory[length] = '\0';
				const BtrcShimToolkit* toolkit = moduleIn(directory, name, &tried);
				if (toolkit != NULL || tried) { return toolkit; }
			}
			if (end == NULL) { break; }
			start = end + 1;
		}
	}
	char directory[4000];
	if (executableDirectory(directory, sizeof directory)) {
		const BtrcShimToolkit* toolkit = moduleIn(directory, name, &tried);
		if (toolkit != NULL || tried) { return toolkit; }
		size_t length = strlen(directory);
		const char* suffix = BTRC_SHIM_SLASH ".." BTRC_SHIM_SLASH "lib" BTRC_SHIM_SLASH "btrc";
		if (length + strlen(suffix) < sizeof directory) {
			memcpy(directory + length, suffix, strlen(suffix) + 1);
			toolkit = moduleIn(directory, name, &tried);
			if (toolkit != NULL || tried) { return toolkit; }
		}
	}
	(void)fail("no %s toolkit is linked in and no module for it was found%s", name, "");
	return NULL;
}

bool btrcShimToolkitUse(const char* name) {
	lastError[0] = '\0';
	const BtrcShimToolkit* chosen = atomic_load(&chosenToolkit);
	if (chosen != NULL) { return fail("the %s toolkit is already chosen%s", chosen->name, ""); }
	if (!validName(name)) { return fail("'%s' is not a toolkit name%s", name == NULL ? "" : name, ""); }
	const BtrcShimToolkit* toolkit = strcmp(name, btrcShimBuiltinToolkit.name) == 0 ? &btrcShimBuiltinToolkit : findModule(name);
	if (toolkit == NULL) { return false; }
	char reason[384] = "";
	if (toolkit->probe != NULL && !toolkit->probe(reason, (unsigned int)sizeof reason)) {
		reason[sizeof reason - 1] = '\0';
		return fail("%s cannot start here: %s", name, reason[0] == '\0' ? "no reason given" : reason);
	}
	atomic_store(&chosenToolkit, toolkit);
	return true;
}

const char* btrcShimToolkitName(void) {
	const BtrcShimToolkit* chosen = atomic_load(&chosenToolkit);
	return chosen == NULL ? "" : chosen->name;
}

const char* btrcShimToolkitBuiltin(void) { return btrcShimBuiltinToolkit.name; }

const char* btrcShimToolkitError(void) { return lastError; }

bool btrcShimToolkitHas(const char* family) {
	const BtrcShimToolkit* chosen = atomic_load(&chosenToolkit);
	if (chosen == NULL || family == NULL) { return false; }
	if (strcmp(family, "canvas") == 0) { return chosen->canvas != NULL; }
	if (strcmp(family, "material") == 0) { return chosen->material != NULL; }
	if (strcmp(family, "sharedFrame") == 0) { return chosen->sharedFrame != NULL; }
	if (strcmp(family, "external") == 0) { return BTRC_SHIM_APPENDED(chosen, external) != NULL; }
	if (strcmp(family, "portal") == 0) { return BTRC_SHIM_APPENDED(chosen, portal) != NULL; }
	return false;
}

/* The required families forward every function. btrcShimInit's forwarder
 * is generated under another name, because initializing also fixes the
 * choice: the linked-in toolkit when nothing was chosen before it. */
bool btrcShimForwardInit(void);
#define btrcShimInit btrcShimForwardInit
#define BTRC_SHIM_FORWARD_CORE(type, function, member, parameters, arguments) \
	type function parameters { return btrcShimActive()->core->member arguments; }
#define BTRC_SHIM_FORWARD_CORE_VOID(function, member, parameters, arguments) \
	void function parameters { btrcShimActive()->core->member arguments; }
BTRC_SHIM_CORE(BTRC_SHIM_FORWARD_CORE, BTRC_SHIM_FORWARD_CORE_VOID)
#undef btrcShimInit

bool btrcShimInit(void) {
	const BtrcShimToolkit* expected = NULL;
	atomic_compare_exchange_strong(&chosenToolkit, &expected, &btrcShimBuiltinToolkit);
	return btrcShimForwardInit();
}

#define BTRC_SHIM_FORWARD_CONTROLS(type, function, member, parameters, arguments) \
	type function parameters { return btrcShimActive()->controls->member arguments; }
#define BTRC_SHIM_FORWARD_CONTROLS_VOID(function, member, parameters, arguments) \
	void function parameters { btrcShimActive()->controls->member arguments; }
BTRC_SHIM_CONTROLS(BTRC_SHIM_FORWARD_CONTROLS, BTRC_SHIM_FORWARD_CONTROLS_VOID)

#define BTRC_SHIM_FORWARD_SURFACE(type, function, member, parameters, arguments) \
	type function parameters { return btrcShimActive()->surface->member arguments; }
#define BTRC_SHIM_FORWARD_SURFACE_VOID(function, member, parameters, arguments) \
	void function parameters { btrcShimActive()->surface->member arguments; }
BTRC_SHIM_SURFACE(BTRC_SHIM_FORWARD_SURFACE, BTRC_SHIM_FORWARD_SURFACE_VOID)

/* The optional families: without one, creators answer null, queries
 * answer false or zero, and a limitation says what is missing. */
static const char* absent(const char* family) {
	static char text[160];
	snprintf(text, sizeof text, "the %s toolkit has no %s views", btrcShimActive()->name, family);
	return text;
}

BtrcShimControl* btrcShimCanvasCreate(unsigned int id) {
	const BtrcShimCanvasFamily* family = btrcShimActive()->canvas;
	return family == NULL ? NULL : family->canvasCreate(id);
}
void btrcShimCanvasBegin(BtrcShimControl* canvas) {
	const BtrcShimCanvasFamily* family = btrcShimActive()->canvas;
	if (family != NULL) { family->canvasBegin(canvas); }
}
void btrcShimCanvasNumber(BtrcShimControl* canvas, double value) {
	const BtrcShimCanvasFamily* family = btrcShimActive()->canvas;
	if (family != NULL) { family->canvasNumber(canvas, value); }
}
void btrcShimCanvasImage(BtrcShimControl* canvas, const unsigned char* rgba, int width, int height) {
	const BtrcShimCanvasFamily* family = btrcShimActive()->canvas;
	if (family != NULL) { family->canvasImage(canvas, rgba, width, height); }
}
bool btrcShimCanvasEnd(BtrcShimControl* canvas) {
	const BtrcShimCanvasFamily* family = btrcShimActive()->canvas;
	return family != NULL && family->canvasEnd(canvas);
}

const char* btrcShimMaterialLimitation(void) {
	const BtrcShimMaterialFamily* family = btrcShimActive()->material;
	return family == NULL ? absent("material") : family->materialLimitation();
}
BtrcShimControl* btrcShimMaterialCreate(unsigned int id, int kind) {
	const BtrcShimMaterialFamily* family = btrcShimActive()->material;
	return family == NULL ? NULL : family->materialCreate(id, kind);
}
bool btrcShimMaterialIsGlass(BtrcShimControl* material) {
	const BtrcShimMaterialFamily* family = btrcShimActive()->material;
	return family != NULL && family->materialIsGlass(material);
}
bool btrcShimMaterialSetTint(BtrcShimControl* material, double red, double green, double blue, double alpha) {
	const BtrcShimMaterialFamily* family = btrcShimActive()->material;
	return family != NULL && family->materialSetTint(material, red, green, blue, alpha);
}
void btrcShimMaterialSetCornerRadius(BtrcShimControl* material, double radius) {
	const BtrcShimMaterialFamily* family = btrcShimActive()->material;
	if (family != NULL) { family->materialSetCornerRadius(material, radius); }
}

const char* btrcShimFrameTransport(void) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family == NULL ? "" : family->frameTransport();
}
BtrcShimControl* btrcShimFrameCreate(unsigned int id) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family == NULL ? NULL : family->frameCreate(id);
}
const char* btrcShimFrameListen(BtrcShimControl* control, int producerPid) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family == NULL ? NULL : family->frameListen(control, producerPid);
}
void btrcShimFrameDisconnect(BtrcShimControl* control) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	if (family != NULL) { family->frameDisconnect(control); }
}
bool btrcShimFramePresent(BtrcShimControl* control) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family != NULL && family->framePresent(control);
}
void btrcShimFrameAnnounce(BtrcShimControl* control, bool announcing, unsigned int window) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	if (family != NULL) { family->frameAnnounce(control, announcing, window); }
}
bool btrcShimFrameTakeAnnouncement(BtrcShimControl* control) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family != NULL && family->frameTakeAnnouncement(control);
}
int btrcShimFrameWidth(BtrcShimControl* control) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family == NULL ? 0 : family->frameWidth(control);
}
int btrcShimFrameHeight(BtrcShimControl* control) {
	const BtrcShimSharedFrameFamily* family = btrcShimActive()->sharedFrame;
	return family == NULL ? 0 : family->frameHeight(control);
}

/* External controls (ShimExternal.h). */
static const BtrcShimExternalFamily* externalFamily(void) { return BTRC_SHIM_APPENDED(btrcShimActive(), external); }

BtrcShimControl* btrcShimExternalCreate(unsigned int id, void* state, const BtrcShimExternalMethods* methods) {
	const BtrcShimExternalFamily* family = externalFamily();
	return family == NULL ? NULL : family->externalCreate(id, state, methods);
}
void* btrcShimExternalState(BtrcShimControl* control) {
	const BtrcShimExternalFamily* family = externalFamily();
	return family == NULL ? NULL : family->externalState(control);
}
void btrcShimExternalMarkDirty(BtrcShimControl* control) {
	const BtrcShimExternalFamily* family = externalFamily();
	if (family != NULL) { family->externalMarkDirty(control); }
}
void btrcShimExternalPushText(BtrcShimControl* control, unsigned int type, int data, const char* text) {
	const BtrcShimExternalFamily* family = externalFamily();
	if (family != NULL) { family->externalPushText(control, type, data, text); }
}
void btrcShimExternalRegisterPoller(int (*poll)(void* context), void* context) {
	const BtrcShimExternalFamily* family = externalFamily();
	if (family != NULL) { family->externalRegisterPoller(poll, context); }
}
bool btrcShimExternalAdoptWidget(BtrcShimControl* control, void* widget) {
	const BtrcShimExternalFamily* family = externalFamily();
	return family != NULL && family->externalAdoptWidget(control, widget);
}

/* The desktop portal's parent window (ShimPortal.h). */
static const BtrcShimPortalFamily* portalFamily(void) { return BTRC_SHIM_APPENDED(btrcShimActive(), portal); }

BtrcShimWindowExport* btrcShimPortalExport(BtrcShimWindow* window) {
	const BtrcShimPortalFamily* family = portalFamily();
	return family == NULL ? NULL : family->portalExport(window);
}
const char* btrcShimPortalIdentifier(BtrcShimWindowExport* exported) {
	const BtrcShimPortalFamily* family = portalFamily();
	return family == NULL ? NULL : family->portalIdentifier(exported);
}
void btrcShimPortalRelease(BtrcShimWindowExport* exported) {
	const BtrcShimPortalFamily* family = portalFamily();
	if (family != NULL) { family->portalRelease(exported); }
}
