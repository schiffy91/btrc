/* XAML on the toolkit's thread (WinUIPrivate.h): the dispatcher queue, the
 * XAML manager, the application that carries the WinUI control styles, and
 * the islands controls are shown in. */
#include "../../Shim/ShimBuiltinNames.h"
#include "WinUIPrivate.h"
#include <stdint.h>
#include <stdio.h>

/* The application object XAML asks for type information: an outer object
 * over Microsoft.UI.Xaml.Application whose IXamlMetadataProvider forwards
 * to the WinUI controls' own provider. Its methods sit in the slots the
 * metadata gives them, so its table is filled when XAML starts. */
typedef struct BtrcXamlOuter {
	BtrcRtSlot const* table;
	LONG references;
	/* The application's non-delegating inner object, and the controls'
	 * metadata provider as IXamlMetadataProvider. */
	IInspectable* inner;
	void* provider;
} BtrcXamlOuter;

static BtrcRtSlot outerTable[9];
static BtrcXamlOuter outer;
static void* dispatcherQueue;
static void* xamlManager;
static void* application;
/* The WinUI control styles, XamlControlsResources as IMap<Object, Object>. */
static void* styleMap;

static const IID btrcXamlIUnknown = {0x00000000, 0x0000, 0x0000, {0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46}};
static const IID btrcXamlIInspectable = {0xaf86e2e0, 0xb12d, 0x4c6a, {0x9c, 0x5a, 0xd7, 0xaa, 0x65, 0x10, 0x1e, 0x90}};

static HRESULT STDMETHODCALLTYPE outerQuery(BtrcXamlOuter* self, REFIID iid, void** object) {
	if (object == NULL) { return E_POINTER; }
	*object = NULL;
	const IID* provider = btrcRtIid(BTRC_RT_XamlMetadataProvider);
	if (IsEqualIID(iid, &btrcXamlIUnknown) || IsEqualIID(iid, &btrcXamlIInspectable) || (provider != NULL && IsEqualIID(iid, provider))) {
		*object = self;
		InterlockedIncrement(&self->references);
		return S_OK;
	}
	if (self->inner == NULL) { return E_NOINTERFACE; }
	return self->inner->lpVtbl->QueryInterface(self->inner, iid, object);
}

/* The outer object lives as long as the process. */
static ULONG STDMETHODCALLTYPE outerRetain(BtrcXamlOuter* self) { return (ULONG)InterlockedIncrement(&self->references); }
static ULONG STDMETHODCALLTYPE outerRelease(BtrcXamlOuter* self) { return (ULONG)InterlockedDecrement(&self->references); }

static HRESULT STDMETHODCALLTYPE outerIids(BtrcXamlOuter* self, ULONG* count, IID** iids) {
	(void)self;
	*count = 0u;
	*iids = NULL;
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE outerClassName(BtrcXamlOuter* self, HSTRING* name) {
	(void)self;
	*name = btrcRtWide(L"Btrc.WinUI.Application");
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE outerTrust(BtrcXamlOuter* self, INT32* level) {
	(void)self;
	*level = 0;
	return S_OK;
}

typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlTypeFn)(void* self, BtrcRtTypeName type, void** result);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlTypeByNameFn)(void* self, HSTRING name, void** result);
typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlXmlnsFn)(void* self, UINT32* count, void** definitions);

static HRESULT STDMETHODCALLTYPE outerType(BtrcXamlOuter* self, BtrcRtTypeName type, void** result) {
	return ((BtrcXamlTypeFn)btrcRtMethod(self->provider, BTRC_RT_M_XamlMetadataProvider_GetXamlType))(self->provider, type, result);
}

static HRESULT STDMETHODCALLTYPE outerTypeByName(BtrcXamlOuter* self, HSTRING name, void** result) {
	return ((BtrcXamlTypeByNameFn)btrcRtMethod(self->provider, BTRC_RT_M_XamlMetadataProvider_GetXamlTypeByFullName))(self->provider, name, result);
}

static HRESULT STDMETHODCALLTYPE outerXmlns(BtrcXamlOuter* self, UINT32* count, void** definitions) {
	return ((BtrcXamlXmlnsFn)btrcRtMethod(self->provider, BTRC_RT_M_XamlMetadataProvider_GetXmlnsDefinitions))(self->provider, count, definitions);
}

typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlOutFn)(void* self, void** result);

/* Fills the outer object's table: IInspectable's six, then the provider's
 * three where the metadata puts them. */
static bool buildOuter(void) {
	int typeSlot = 0;
	int byNameSlot = 0;
	int xmlnsSlot = 0;
	for (int slot = 6; slot < 9; slot++) {
		if (btrcRtSlotOf(BTRC_RT_M_XamlMetadataProvider_GetXamlType) == slot) { typeSlot = slot; }
		if (btrcRtSlotOf(BTRC_RT_M_XamlMetadataProvider_GetXamlTypeByFullName) == slot) { byNameSlot = slot; }
		if (btrcRtSlotOf(BTRC_RT_M_XamlMetadataProvider_GetXmlnsDefinitions) == slot) { xmlnsSlot = slot; }
	}
	if (typeSlot == 0 || byNameSlot == 0 || xmlnsSlot == 0) { return false; }
	outerTable[0] = (BtrcRtSlot)outerQuery;
	outerTable[1] = (BtrcRtSlot)outerRetain;
	outerTable[2] = (BtrcRtSlot)outerRelease;
	outerTable[3] = (BtrcRtSlot)outerIids;
	outerTable[4] = (BtrcRtSlot)outerClassName;
	outerTable[5] = (BtrcRtSlot)outerTrust;
	outerTable[typeSlot] = (BtrcRtSlot)outerType;
	outerTable[byNameSlot] = (BtrcRtSlot)outerTypeByName;
	outerTable[xmlnsSlot] = (BtrcRtSlot)outerXmlns;
	outer.table = outerTable;
	outer.references = 1;
	return true;
}

static bool fail(char* reason, size_t size, const char* step, HRESULT result) {
	char detail[384];
	btrcRtLastError(result, detail, sizeof detail);
	(void)snprintf(reason, size, "%s (0x%08lx)%s%s", step, (unsigned long)result, detail[0] != '\0' ? ": " : "", detail);
	return false;
}

/* A window's WindowId. The runtime has no Windows Runtime class for it: the
 * SDK's Microsoft.UI.Interop.h calls Windowing_GetWindowIdFromWindow, which
 * the runtime's Microsoft.Internal.FrameworkUdk.dll exports, and so does
 * this toolkit. The runtime is in the process's package graph by now, so the
 * library resolves to the runtime's copy. */
typedef HRESULT(WINAPI* BtrcXamlWindowIdFn)(HWND window, BtrcRtWindowId* id);
static BtrcXamlWindowIdFn windowIdOf;

static bool findWindowId(void) {
	if (windowIdOf != NULL) { return true; }
	HMODULE framework = NULL;
	/* The guard tells the stdlib dependency audit this load is Windows'
	 * (tests/stdlib-dependencies.toml, feature-loads). */
#if defined(_WIN32)
	framework = LoadLibraryExW(L"Microsoft.Internal.FrameworkUdk.dll", NULL, 0u);
#endif
	if (framework == NULL) { return false; }
	union { FARPROC procedure; BtrcXamlWindowIdFn function; } entry;
	entry.procedure = GetProcAddress(framework, "Windowing_GetWindowIdFromWindow");
	windowIdOf = entry.function;
	return windowIdOf != NULL;
}

static HRESULT windowId(HWND window, BtrcRtWindowId* id) { return windowIdOf == NULL ? E_NOTIMPL : windowIdOf(window, id); }

bool btrcXamlStart(char* reason, size_t size) {
	if (!findWindowId()) { return fail(reason, size, "the Windows App Runtime has no Windowing_GetWindowIdFromWindow in Microsoft.Internal.FrameworkUdk.dll", E_NOTIMPL); }
	if (application != NULL) { return true; }
	void* queues = btrcRtFactory(L"Microsoft.UI.Dispatching.DispatcherQueueController", BTRC_RT_DispatcherQueueControllerStatics);
	HRESULT result = queues == NULL ? E_NOINTERFACE : ((BtrcXamlOutFn)btrcRtMethod(queues, BTRC_RT_M_DispatcherQueueControllerStatics_CreateOnCurrentThread))(queues, &dispatcherQueue);
	btrcRtRelease(queues);
	if (FAILED(result)) { return fail(reason, size, "a dispatcher queue cannot be made on this thread", result); }

	IInspectable* controlsProvider = btrcRtActivate(L"Microsoft.UI.Xaml.XamlTypeInfo.XamlControlsXamlMetaDataProvider");
	outer.provider = btrcRtAs(controlsProvider, BTRC_RT_XamlMetadataProvider);
	btrcRtRelease(controlsProvider);
	if (outer.provider == NULL) { return fail(reason, size, "the WinUI controls' metadata provider cannot be made", E_NOINTERFACE); }
	if (!buildOuter()) { return fail(reason, size, "IXamlMetadataProvider has methods this toolkit does not know", E_NOTIMPL); }
	void* inner = NULL;
	application = btrcRtComposeWith(L"Microsoft.UI.Xaml.Application", BTRC_RT_ApplicationFactory, BTRC_RT_M_ApplicationFactory_CreateInstance, &outer, &inner);
	outer.inner = inner;
	if (application == NULL) { return fail(reason, size, "the XAML application cannot be made", E_FAIL); }

	void* managers = btrcRtFactory(L"Microsoft.UI.Xaml.Hosting.WindowsXamlManager", BTRC_RT_WindowsXamlManagerStatics);
	result = managers == NULL ? E_NOINTERFACE : ((BtrcXamlOutFn)btrcRtMethod(managers, BTRC_RT_M_WindowsXamlManagerStatics_InitializeForCurrentThread))(managers, &xamlManager);
	btrcRtRelease(managers);
	if (FAILED(result)) { return fail(reason, size, "XAML cannot start on this thread", result); }

	/* The runtime's metadata gives XamlControlsResources no composing
	 * factory, only a default constructor. */
	void* styles = btrcRtActivate(L"Microsoft.UI.Xaml.Controls.XamlControlsResources");
	if (styles == NULL) { return fail(reason, size, "the WinUI control styles (XamlControlsResources) cannot be made", btrcRtLastActivation()); }
	void* dictionary = btrcRtAs(styles, BTRC_RT_ResourceDictionary);
	btrcRtRelease(styles);
	if (dictionary == NULL) { return fail(reason, size, "XamlControlsResources is not a ResourceDictionary", E_NOINTERFACE); }
	void* resources = NULL;
	void* merged = NULL;
	result = btrcRtGetObject(application, BTRC_RT_M_Application_get_Resources, &resources);
	if (FAILED(result) || resources == NULL) {
		btrcRtRelease(dictionary);
		return fail(reason, size, "the XAML application has no resources", FAILED(result) ? result : E_POINTER);
	}
	result = btrcRtGetObject(resources, BTRC_RT_M_ResourceDictionary_get_MergedDictionaries, &merged);
	if (SUCCEEDED(result)) { result = btrcRtVectorAppend(merged, dictionary); }
	btrcRtRelease(merged);
	btrcRtRelease(resources);
	if (SUCCEEDED(result)) { styleMap = btrcRtObjectMap(dictionary); }
	btrcRtRelease(dictionary);
	if (FAILED(result)) { return fail(reason, size, "the WinUI control styles cannot be merged into the application's resources", result); }
	return true;
}

/* Islands. */

typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlInitializeFn)(void* self, BtrcRtWindowId parent);

void* btrcXamlIsland(HWND host, void* content) {
	BtrcRtWindowId parent = {0u};
	HRESULT result = windowId(host, &parent);
	if (FAILED(result)) { return NULL; }
	void* island = btrcRtCompose(L"Microsoft.UI.Xaml.Hosting.DesktopWindowXamlSource", BTRC_RT_DesktopWindowXamlSourceFactory, BTRC_RT_M_DesktopWindowXamlSourceFactory_CreateInstance);
	void* source = btrcRtAs(island, BTRC_RT_DesktopWindowXamlSource);
	btrcRtRelease(island);
	if (source == NULL) { return NULL; }
	result = ((BtrcXamlInitializeFn)btrcRtMethod(source, BTRC_RT_M_DesktopWindowXamlSource_Initialize))(source, parent);
	void* bridge = NULL;
	if (SUCCEEDED(result)) { result = btrcRtGetObject(source, BTRC_RT_M_DesktopWindowXamlSource_get_SiteBridge, &bridge); }
	if (SUCCEEDED(result)) { result = btrcRtSetInt(bridge, BTRC_RT_M_DesktopChildSiteBridge_put_ResizePolicy, BTRC_XAML_RESIZE_CONTENT_TO_PARENT); }
	if (SUCCEEDED(result)) { result = btrcRtCall(bridge, BTRC_RT_M_DesktopSiteBridge_Show); }
	if (SUCCEEDED(result)) { result = btrcRtSetObject(source, BTRC_RT_M_DesktopWindowXamlSource_put_Content, content); }
	btrcRtRelease(bridge);
	if (FAILED(result)) { btrcXamlIslandClose(source); return NULL; }
	return source;
}

void btrcXamlSetStyle(void* element, const char* key) {
	void* name = styleMap == NULL ? NULL : btrcRtBoxText(key);
	void* found = NULL;
	if (name != NULL && SUCCEEDED(btrcRtMapLookup(styleMap, name, &found))) {
		void* style = btrcRtAs(found, BTRC_RT_Style);
		if (style != NULL) { (void)btrcRtSetObject(element, BTRC_RT_M_FrameworkElement_put_Style, style); }
		btrcRtRelease(style);
	}
	btrcRtRelease(found);
	btrcRtRelease(name);
}

void btrcXamlIslandClose(void* island) {
	if (island == NULL) { return; }
	(void)btrcRtCall(island, BTRC_RT_M_Closable_Close);
	btrcRtRelease(island);
}

void btrcXamlApplyTheme(void* element) { (void)btrcRtSetInt(element, BTRC_RT_M_FrameworkElement_put_RequestedTheme, btrcWinIsDark() ? BTRC_XAML_THEME_DARK : BTRC_XAML_THEME_LIGHT); }

typedef HRESULT(STDMETHODCALLTYPE* BtrcXamlBrushFn)(void* self, BtrcRtColor color, void** brush);

void* btrcXamlBrush(int red, int green, int blue, int alpha) {
	static void* brushes;
	if (brushes == NULL) { brushes = btrcRtFactory(L"Microsoft.UI.Xaml.Media.SolidColorBrush", BTRC_RT_SolidColorBrushFactory); }
	if (brushes == NULL) { return NULL; }
	BtrcRtColor color = {(BYTE)alpha, (BYTE)red, (BYTE)green, (BYTE)blue};
	void* brush = NULL;
	if (FAILED(((BtrcXamlBrushFn)btrcRtMethod(brushes, BTRC_RT_M_SolidColorBrushFactory_CreateInstanceWithColor))(brushes, color, &brush))) { return NULL; }
	return brush;
}

BtrcRtThickness btrcXamlThickness(double width) { return (BtrcRtThickness){width, width, width, width}; }
