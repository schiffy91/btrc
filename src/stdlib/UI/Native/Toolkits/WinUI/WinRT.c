/* The Windows Runtime calls of the WinUI toolkit (WinRT.h): combase loaded
 * at run time, interface identifiers and vtable slots read from the
 * installed metadata, strings, boxing, collections and delegates. */
#include "WinRT.h"
#include <cor.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* combase and the type resolver, loaded by btrcRtStart. */
typedef HRESULT(WINAPI* BtrcRoInitializeFn)(int type);
typedef HRESULT(WINAPI* BtrcRoActivateInstanceFn)(HSTRING name, IInspectable** instance);
typedef HRESULT(WINAPI* BtrcRoGetActivationFactoryFn)(HSTRING name, REFIID iid, void** factory);
typedef HRESULT(WINAPI* BtrcWindowsCreateStringFn)(const wchar_t* text, UINT32 length, HSTRING* string);
typedef HRESULT(WINAPI* BtrcWindowsDeleteStringFn)(HSTRING string);
typedef const wchar_t*(WINAPI* BtrcWindowsGetStringRawBufferFn)(HSTRING string, UINT32* length);
typedef HRESULT(WINAPI* BtrcRoGetMetaDataFileFn)(HSTRING name, void* dispenser, HSTRING* path, IMetaDataImport** import, mdTypeDef* type);
typedef HRESULT(WINAPI* BtrcMetaDataGetDispenserFn)(REFCLSID clsid, REFIID iid, void** dispenser);

/* IRestrictedErrorInfo, the Windows Runtime's description of the last
 * failure on this thread. */
typedef struct BtrcRtErrorInfo BtrcRtErrorInfo;
typedef struct BtrcRtErrorInfoTable {
	HRESULT(STDMETHODCALLTYPE* QueryInterface)(BtrcRtErrorInfo* self, REFIID iid, void** object);
	ULONG(STDMETHODCALLTYPE* AddRef)(BtrcRtErrorInfo* self);
	ULONG(STDMETHODCALLTYPE* Release)(BtrcRtErrorInfo* self);
	HRESULT(STDMETHODCALLTYPE* GetErrorDetails)(BtrcRtErrorInfo* self, BSTR* description, HRESULT* error, BSTR* restricted, BSTR* capability);
} BtrcRtErrorInfoTable;
struct BtrcRtErrorInfo {
	const BtrcRtErrorInfoTable* lpVtbl;
};
typedef HRESULT(WINAPI* BtrcGetRestrictedErrorInfoFn)(BtrcRtErrorInfo** info);

static struct {
	bool started;
	BtrcGetRestrictedErrorInfoFn errorInfo;
	BtrcRoActivateInstanceFn activate;
	BtrcRoGetActivationFactoryFn factory;
	BtrcWindowsCreateStringFn create;
	BtrcWindowsDeleteStringFn drop;
	BtrcWindowsGetStringRawBufferFn raw;
	BtrcRoGetMetaDataFileFn metadataFile;
	BtrcMetaDataGetDispenserFn dispenser;
} rt;

/* What XamlInterfaces.h names, and what the metadata said of it. */
#define BTRC_RT_INTERFACE_NAME(name, full) full,
static const char* const interfaceNames[BTRC_RT_INTERFACE_COUNT] = {BTRC_XAML_INTERFACES(BTRC_RT_INTERFACE_NAME)};
#undef BTRC_RT_INTERFACE_NAME
#define BTRC_RT_METHOD_NAME(interface, method) #method,
static const char* const methodNames[BTRC_RT_METHOD_COUNT] = {BTRC_XAML_METHODS(BTRC_RT_METHOD_NAME)};
#undef BTRC_RT_METHOD_NAME
#define BTRC_RT_METHOD_OWNER(interface, method) BTRC_RT_##interface,
static const int methodOwners[BTRC_RT_METHOD_COUNT] = {BTRC_XAML_METHODS(BTRC_RT_METHOD_OWNER)};
#undef BTRC_RT_METHOD_OWNER

static IID iids[BTRC_RT_INTERFACE_COUNT];
static bool resolved[BTRC_RT_INTERFACE_COUNT];
/* Each method's slot; 0 is unresolved, since slots 0 to 5 are IInspectable's. */
static int slots[BTRC_RT_METHOD_COUNT];

/* Metadata files opened from the runtime's own directory, for runtimes
 * whose types RoGetMetaDataFile does not find. */
#define BTRC_RT_SCOPES 16
static IMetaDataImport* scopes[BTRC_RT_SCOPES];
static int scopeCount;

static const IID btrcRtIInspectable = {0xaf86e2e0, 0xb12d, 0x4c6a, {0x9c, 0x5a, 0xd7, 0xaa, 0x65, 0x10, 0x1e, 0x90}};
static const IID btrcRtIAgileObject = {0x94ea2b94, 0xe9cc, 0x49e0, {0xc0, 0xff, 0xee, 0x64, 0xca, 0x8f, 0x5b, 0x90}};
static const IID btrcRtIMetaDataImport = {0x7dac8207, 0xd3ae, 0x4c75, {0x9b, 0x67, 0x92, 0x80, 0x1a, 0x49, 0x7d, 0x44}};
static const IID btrcRtIMetaDataDispenser = {0x809c652e, 0x7396, 0x11d2, {0x97, 0x71, 0x00, 0xa0, 0xc9, 0xb4, 0xd5, 0x0c}};
static const CLSID btrcRtCorMetaDataDispenser = {0xe5cb7a31, 0x7512, 0x11d2, {0x89, 0xce, 0x00, 0x80, 0xc7, 0x92, 0xe5, 0xd8}};

static void say(char* reason, size_t size, const char* text, const char* detail, long code) {
	if (reason == NULL || size == 0u) { return; }
	if (code != 0) {
		(void)snprintf(reason, size, "%s%s (0x%08lx)", text, detail, (unsigned long)code);
	} else {
		(void)snprintf(reason, size, "%s%s", text, detail);
	}
}

/* A function of a loaded module, through a union rather than a cast between
 * object and function pointers, which ISO C leaves undefined. */
#define BTRC_RT_LOAD(module, name, type, target) \
	do { \
		union { FARPROC procedure; type function; } entry_; \
		entry_.procedure = GetProcAddress((module), (name)); \
		(target) = entry_.function; \
	} while (0)

bool btrcRtStart(char* reason, size_t size) {
	if (rt.started) { return true; }
	HMODULE combase = LoadLibraryExW(L"combase.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
	if (combase == NULL) { say(reason, size, "combase.dll does not load", "", (long)GetLastError()); return false; }
	BtrcRoInitializeFn initialize = NULL;
	BTRC_RT_LOAD(combase, "RoInitialize", BtrcRoInitializeFn, initialize);
	BTRC_RT_LOAD(combase, "RoActivateInstance", BtrcRoActivateInstanceFn, rt.activate);
	BTRC_RT_LOAD(combase, "GetRestrictedErrorInfo", BtrcGetRestrictedErrorInfoFn, rt.errorInfo);
	BTRC_RT_LOAD(combase, "RoGetActivationFactory", BtrcRoGetActivationFactoryFn, rt.factory);
	BTRC_RT_LOAD(combase, "WindowsCreateString", BtrcWindowsCreateStringFn, rt.create);
	BTRC_RT_LOAD(combase, "WindowsDeleteString", BtrcWindowsDeleteStringFn, rt.drop);
	BTRC_RT_LOAD(combase, "WindowsGetStringRawBuffer", BtrcWindowsGetStringRawBufferFn, rt.raw);
	if (initialize == NULL || rt.activate == NULL || rt.factory == NULL || rt.create == NULL || rt.drop == NULL || rt.raw == NULL) {
		say(reason, size, "combase.dll lacks the Windows Runtime's functions", "", 0);
		return false;
	}
	HMODULE types = LoadLibraryExW(L"api-ms-win-ro-typeresolution-l1-1-0.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
	if (types == NULL) { types = LoadLibraryExW(L"wintypes.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32); }
	if (types != NULL) { BTRC_RT_LOAD(types, "RoGetMetaDataFile", BtrcRoGetMetaDataFileFn, rt.metadataFile); }
	HMODULE metadata = LoadLibraryExW(L"rometadata.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
	if (metadata != NULL) { BTRC_RT_LOAD(metadata, "MetaDataGetDispenser", BtrcMetaDataGetDispenserFn, rt.dispenser); }
	if (rt.metadataFile == NULL) { say(reason, size, "this Windows has no RoGetMetaDataFile to read Windows Runtime metadata", "", 0); return false; }
	/* RPC_E_CHANGED_MODE: the thread is already a multithreaded apartment,
	 * where XAML cannot run. */
	HRESULT apartment = initialize(0);
	if (FAILED(apartment)) { say(reason, size, "the thread cannot be a single-threaded apartment", "", (long)apartment); return false; }
	rt.started = true;
	return true;
}

/* Strings. */

HSTRING btrcRtWide(const wchar_t* text) {
	HSTRING string = NULL;
	if (text == NULL || !rt.started) { return NULL; }
	if (FAILED(rt.create(text, (UINT32)wcslen(text), &string))) { return NULL; }
	return string;
}

HSTRING btrcRtString(const char* utf8) {
	if (utf8 == NULL) { utf8 = ""; }
	int length = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, NULL, 0);
	if (length <= 0) { return NULL; }
	wchar_t* wide = malloc((size_t)length * sizeof *wide);
	if (wide == NULL) { return NULL; }
	(void)MultiByteToWideChar(CP_UTF8, 0, utf8, -1, wide, length);
	HSTRING string = btrcRtWide(wide);
	free(wide);
	return string;
}

void btrcRtDrop(HSTRING string) {
	if (string != NULL && rt.started) { (void)rt.drop(string); }
}

char* btrcRtNarrow(HSTRING string) {
	UINT32 length = 0u;
	const wchar_t* wide = string == NULL || !rt.started ? NULL : rt.raw(string, &length);
	int bytes = wide == NULL || length == 0u ? 0 : WideCharToMultiByte(CP_UTF8, 0, wide, (int)length, NULL, 0, NULL, NULL);
	char* text = malloc((size_t)bytes + 1u);
	if (text == NULL) { return NULL; }
	if (bytes > 0) { (void)WideCharToMultiByte(CP_UTF8, 0, wide, (int)length, text, bytes, NULL, NULL); }
	text[bytes] = '\0';
	return text;
}

/* Metadata. */

static bool parseGuid(const void* blob, ULONG size, IID* iid) {
	const BYTE* data = blob;
	/* Prolog 0x0001, Data1 to Data4, no named arguments. */
	if (data == NULL || size < 20u || data[0] != 1u || data[1] != 0u) { return false; }
	memcpy(&iid->Data1, data + 2, 4u);
	memcpy(&iid->Data2, data + 6, 2u);
	memcpy(&iid->Data3, data + 8, 2u);
	memcpy(iid->Data4, data + 10, 8u);
	return true;
}

/* The ABI name of a method: its Overload attribute's, else its own. */
static void methodName(IMetaDataImport* import, mdMethodDef method, char* name, size_t size) {
	name[0] = '\0';
	const void* blob = NULL;
	ULONG blobSize = 0u;
	if (import->lpVtbl->GetCustomAttributeByName(import, method, L"Windows.Foundation.Metadata.OverloadAttribute", &blob, &blobSize) == S_OK && blob != NULL && blobSize > 3u) {
		const BYTE* data = blob;
		/* Prolog, then a SerString whose length fits one byte for any name. */
		ULONG length = data[2];
		if (data[0] == 1u && (length & 0x80u) == 0u && 3u + length <= blobSize && length < size) {
			memcpy(name, data + 3, length);
			name[length] = '\0';
			return;
		}
	}
	wchar_t wide[256];
	ULONG length = 0u;
	if (FAILED(import->lpVtbl->GetMethodProps(import, method, NULL, wide, 256u, &length, NULL, NULL, NULL, NULL, NULL))) { return; }
	(void)WideCharToMultiByte(CP_UTF8, 0, wide, -1, name, (int)size, NULL, NULL);
	name[size - 1u] = '\0';
}

/* Opens every metadata file in the directory of a module the runtime
 * loaded, once. */
static void openScopesBeside(HMODULE module) {
	if (module == NULL || rt.dispenser == NULL || scopeCount > 0) { return; }
	wchar_t directory[MAX_PATH];
	DWORD length = GetModuleFileNameW(module, directory, MAX_PATH);
	if (length == 0u || length >= MAX_PATH) { return; }
	wchar_t* slash = wcsrchr(directory, L'\\');
	if (slash == NULL) { return; }
	slash[1] = L'\0';
	wchar_t pattern[MAX_PATH];
	if (_snwprintf(pattern, MAX_PATH, L"%ls*.winmd", directory) < 0) { return; }
	IMetaDataDispenser* dispenser = NULL;
	if (FAILED(rt.dispenser(&btrcRtCorMetaDataDispenser, &btrcRtIMetaDataDispenser, (void**)&dispenser)) || dispenser == NULL) { return; }
	WIN32_FIND_DATAW found;
	HANDLE search = FindFirstFileW(pattern, &found);
	if (search != INVALID_HANDLE_VALUE) {
		do {
			wchar_t path[MAX_PATH];
			IUnknown* scope = NULL;
			if (scopeCount < BTRC_RT_SCOPES && _snwprintf(path, MAX_PATH, L"%ls%ls", directory, found.cFileName) >= 0 &&
			    SUCCEEDED(dispenser->lpVtbl->OpenScope(dispenser, path, 0u, &btrcRtIMetaDataImport, &scope)) && scope != NULL) {
				scopes[scopeCount++] = (IMetaDataImport*)scope;
			}
		} while (FindNextFileW(search, &found));
		FindClose(search);
	}
	dispenser->lpVtbl->Release(dispenser);
}

/* The metadata that defines a type, retained, and its token. */
static IMetaDataImport* findType(const char* full, mdTypeDef* type) {
	wchar_t wide[256];
	if (MultiByteToWideChar(CP_UTF8, 0, full, -1, wide, 256) <= 0) { return NULL; }
	HSTRING name = btrcRtWide(wide);
	IMetaDataImport* import = NULL;
	HRESULT found = name == NULL ? E_OUTOFMEMORY : rt.metadataFile(name, NULL, NULL, &import, type);
	btrcRtDrop(name);
	if (SUCCEEDED(found) && import != NULL) { return import; }
	for (int index = 0; index < scopeCount; index++) {
		if (scopes[index]->lpVtbl->FindTypeDefByName(scopes[index], wide, 0u, type) == S_OK) {
			scopes[index]->lpVtbl->AddRef(scopes[index]);
			return scopes[index];
		}
	}
	return NULL;
}

static bool resolveInterface(int index, char* reason, size_t size) {
	if (resolved[index]) { return true; }
	mdTypeDef type = 0u;
	IMetaDataImport* import = findType(interfaceNames[index], &type);
	if (import == NULL) { say(reason, size, "no installed metadata defines ", interfaceNames[index], 0); return false; }
	const void* blob = NULL;
	ULONG blobSize = 0u;
	bool ok = import->lpVtbl->GetCustomAttributeByName(import, type, L"Windows.Foundation.Metadata.GuidAttribute", &blob, &blobSize) == S_OK && parseGuid(blob, blobSize, &iids[index]);
	if (!ok) { say(reason, size, "the metadata gives no interface identifier for ", interfaceNames[index], 0); }
	HCORENUM cursor = NULL;
	mdMethodDef methods[64];
	ULONG count = 0u;
	int position = 0;
	while (ok && SUCCEEDED(import->lpVtbl->EnumMethods(import, &cursor, type, methods, 64u, &count)) && count > 0u) {
		for (ULONG at = 0u; at < count; at++, position++) {
			char name[128];
			methodName(import, methods[at], name, sizeof name);
			for (int method = 0; method < BTRC_RT_METHOD_COUNT; method++) {
				if (methodOwners[method] == index && strcmp(methodNames[method], name) == 0) { slots[method] = 6 + position; }
			}
		}
	}
	if (cursor != NULL) { import->lpVtbl->CloseEnum(import, cursor); }
	import->lpVtbl->Release(import);
	if (!ok) { return false; }
	for (int method = 0; method < BTRC_RT_METHOD_COUNT; method++) {
		if (methodOwners[method] == index && slots[method] == 0) {
			char detail[256];
			(void)snprintf(detail, sizeof detail, "%s has no method %s", interfaceNames[index], methodNames[method]);
			say(reason, size, "the installed ", detail, 0);
			return false;
		}
	}
	resolved[index] = true;
	return true;
}

bool btrcRtResolve(const char* prefix, char* reason, size_t size) {
	if (!rt.started) { say(reason, size, "the Windows Runtime is not started", "", 0); return false; }
	openScopesBeside(GetModuleHandleW(L"Microsoft.UI.Xaml.dll"));
	for (int index = 0; index < BTRC_RT_INTERFACE_COUNT; index++) {
		if (strncmp(interfaceNames[index], prefix, strlen(prefix)) != 0) { continue; }
		if (!resolveInterface(index, reason, size)) { return false; }
	}
	return true;
}

/* Objects. */

typedef struct BtrcRtUnknownVtbl {
	HRESULT(STDMETHODCALLTYPE* QueryInterface)(void* self, REFIID iid, void** object);
	ULONG(STDMETHODCALLTYPE* AddRef)(void* self);
	ULONG(STDMETHODCALLTYPE* Release)(void* self);
} BtrcRtUnknownVtbl;

static const BtrcRtUnknownVtbl* unknownOf(void* object) { return *(const BtrcRtUnknownVtbl* const*)object; }

void btrcRtRelease(void* object) {
	if (object != NULL) { (void)unknownOf(object)->Release(object); }
}

void btrcRtRetain(void* object) {
	if (object != NULL) { (void)unknownOf(object)->AddRef(object); }
}

void* btrcRtAs(void* object, int interfaceIndex) {
	void* result = NULL;
	if (object == NULL || interfaceIndex < 0 || interfaceIndex >= BTRC_RT_INTERFACE_COUNT || !resolved[interfaceIndex]) { return NULL; }
	if (FAILED(unknownOf(object)->QueryInterface(object, &iids[interfaceIndex], &result))) { return NULL; }
	return result;
}

const IID* btrcRtIid(int interfaceIndex) { return resolved[interfaceIndex] ? &iids[interfaceIndex] : NULL; }

int btrcRtInterfaceOf(int method) { return methodOwners[method]; }

bool btrcRtHas(int method) { return slots[method] != 0; }

int btrcRtSlotOf(int method) { return slots[method]; }

BtrcRtSlot btrcRtMethod(void* object, int method) {
	BtrcRtSlot const* const* table = (BtrcRtSlot const* const*)object;
	return (*table)[slots[method]];
}

void btrcRtLastError(HRESULT failure, char* text, size_t size) {
	if (size == 0u) { return; }
	text[0] = '\0';
	BtrcRtErrorInfo* info = NULL;
	if (rt.errorInfo == NULL || rt.errorInfo(&info) != S_OK || info == NULL) { return; }
	BSTR description = NULL;
	BSTR restricted = NULL;
	BSTR capability = NULL;
	HRESULT error = S_OK;
	if (SUCCEEDED(info->lpVtbl->GetErrorDetails(info, &description, &error, &restricted, &capability)) && error == failure) {
		const wchar_t* chosen = restricted != NULL && restricted[0] != L'\0' ? restricted : description;
		if (chosen != NULL) { (void)WideCharToMultiByte(CP_UTF8, 0, chosen, -1, text, (int)size, NULL, NULL); }
		text[size - 1u] = '\0';
	}
	SysFreeString(description);
	SysFreeString(restricted);
	SysFreeString(capability);
	info->lpVtbl->Release(info);
}

static HRESULT lastActivation;

void* btrcRtActivate(const wchar_t* className) {
	HSTRING name = btrcRtWide(className);
	IInspectable* instance = NULL;
	lastActivation = name == NULL ? E_OUTOFMEMORY : rt.activate(name, &instance);
	btrcRtDrop(name);
	return SUCCEEDED(lastActivation) ? instance : NULL;
}

HRESULT btrcRtLastActivation(void) { return lastActivation; }

void* btrcRtFactory(const wchar_t* className, int interfaceIndex) {
	if (!resolved[interfaceIndex]) { return NULL; }
	HSTRING name = btrcRtWide(className);
	void* factory = NULL;
	HRESULT got = name == NULL ? E_OUTOFMEMORY : rt.factory(name, &iids[interfaceIndex], &factory);
	btrcRtDrop(name);
	return SUCCEEDED(got) ? factory : NULL;
}

typedef HRESULT(STDMETHODCALLTYPE* BtrcRtComposeFn)(void* self, void* outer, void** inner, void** instance);

void* btrcRtComposeWith(const wchar_t* className, int factoryIndex, int createMethod, void* outer, void** inner) {
	void* factory = btrcRtFactory(className, factoryIndex);
	if (factory == NULL || !btrcRtHas(createMethod)) { btrcRtRelease(factory); return NULL; }
	void* instance = NULL;
	void* innerObject = NULL;
	HRESULT made = ((BtrcRtComposeFn)btrcRtMethod(factory, createMethod))(factory, outer, &innerObject, &instance);
	btrcRtRelease(factory);
	if (FAILED(made)) { return NULL; }
	if (inner != NULL) {
		*inner = innerObject;
	} else {
		btrcRtRelease(innerObject);
	}
	return instance;
}

void* btrcRtCompose(const wchar_t* className, int factoryIndex, int createMethod) { return btrcRtComposeWith(className, factoryIndex, createMethod, NULL, NULL); }

/* Calls of the common shapes. */

typedef HRESULT(STDMETHODCALLTYPE* BtrcRtNoneFn)(void* self);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtObjectFn)(void* self, void* value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtStringFn)(void* self, HSTRING value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtDoubleFn)(void* self, double value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtIntFn)(void* self, INT32 value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtBoolFn)(void* self, boolean value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtOutObjectFn)(void* self, void** value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtOutDoubleFn)(void* self, double* value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtOutIntFn)(void* self, INT32* value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtOutBoolFn)(void* self, boolean* value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtOutStringFn)(void* self, HSTRING* value);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtListenFn)(void* self, void* handler, INT64* token);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtUnlistenFn)(void* self, INT64 token);

/* The object as the method's interface, or null. */
static void* owner(void* object, int method) {
	if (object == NULL || !btrcRtHas(method)) { return NULL; }
	return btrcRtAs(object, methodOwners[method]);
}

#define BTRC_RT_CALL(Fn, ...) \
	void* self = owner(object, method); \
	if (self == NULL) { return E_NOINTERFACE; } \
	HRESULT result = ((Fn)btrcRtMethod(self, method))(self, __VA_ARGS__); \
	btrcRtRelease(self); \
	return result

HRESULT btrcRtCall(void* object, int method) {
	void* self = owner(object, method);
	if (self == NULL) { return E_NOINTERFACE; }
	HRESULT result = ((BtrcRtNoneFn)btrcRtMethod(self, method))(self);
	btrcRtRelease(self);
	return result;
}

HRESULT btrcRtSetObject(void* object, int method, void* value) { BTRC_RT_CALL(BtrcRtObjectFn, value); }
HRESULT btrcRtSetDouble(void* object, int method, double value) { BTRC_RT_CALL(BtrcRtDoubleFn, value); }
HRESULT btrcRtSetInt(void* object, int method, INT32 value) { BTRC_RT_CALL(BtrcRtIntFn, value); }
HRESULT btrcRtSetBool(void* object, int method, bool value) { BTRC_RT_CALL(BtrcRtBoolFn, value ? (boolean)1 : (boolean)0); }
HRESULT btrcRtGetObject(void* object, int method, void** value) { BTRC_RT_CALL(BtrcRtOutObjectFn, value); }
HRESULT btrcRtGetDouble(void* object, int method, double* value) { BTRC_RT_CALL(BtrcRtOutDoubleFn, value); }
HRESULT btrcRtGetInt(void* object, int method, INT32* value) { BTRC_RT_CALL(BtrcRtOutIntFn, value); }
HRESULT btrcRtListen(void* object, int method, void* handler, INT64* token) { BTRC_RT_CALL(BtrcRtListenFn, handler, token); }
HRESULT btrcRtUnlisten(void* object, int method, INT64 token) { BTRC_RT_CALL(BtrcRtUnlistenFn, token); }

HRESULT btrcRtSetText(void* object, int method, const char* utf8) {
	HSTRING text = btrcRtString(utf8);
	HRESULT result = E_OUTOFMEMORY;
	if (text != NULL || utf8 == NULL || utf8[0] == '\0') {
		void* self = owner(object, method);
		if (self == NULL) {
			result = E_NOINTERFACE;
		} else {
			result = ((BtrcRtStringFn)btrcRtMethod(self, method))(self, text);
			btrcRtRelease(self);
		}
	}
	btrcRtDrop(text);
	return result;
}

HRESULT btrcRtGetBool(void* object, int method, bool* value) {
	boolean raw = 0;
	void* self = owner(object, method);
	if (self == NULL) { return E_NOINTERFACE; }
	HRESULT result = ((BtrcRtOutBoolFn)btrcRtMethod(self, method))(self, &raw);
	btrcRtRelease(self);
	*value = raw != 0;
	return result;
}

HRESULT btrcRtGetText(void* object, int method, char** value) {
	HSTRING text = NULL;
	*value = NULL;
	void* self = owner(object, method);
	if (self == NULL) { return E_NOINTERFACE; }
	HRESULT result = ((BtrcRtOutStringFn)btrcRtMethod(self, method))(self, &text);
	btrcRtRelease(self);
	if (SUCCEEDED(result)) { *value = btrcRtNarrow(text); }
	btrcRtDrop(text);
	return result;
}

/* Boxing. */

typedef HRESULT(STDMETHODCALLTYPE* BtrcRtBoxStringFn)(void* self, HSTRING value, void** boxed);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtBoxDoubleFn)(void* self, double value, void** boxed);

static void* propertyValues(void) {
	static void* statics;
	if (statics == NULL) { statics = btrcRtFactory(L"Windows.Foundation.PropertyValue", BTRC_RT_PropertyValueStatics); }
	return statics;
}

void* btrcRtBoxText(const char* utf8) {
	void* statics = propertyValues();
	HSTRING text = btrcRtString(utf8);
	void* boxed = NULL;
	if (statics != NULL) { (void)((BtrcRtBoxStringFn)btrcRtMethod(statics, BTRC_RT_M_PropertyValueStatics_CreateString))(statics, text, &boxed); }
	btrcRtDrop(text);
	return boxed;
}

void* btrcRtBoxDouble(double value) {
	void* statics = propertyValues();
	void* boxed = NULL;
	if (statics != NULL) { (void)((BtrcRtBoxDoubleFn)btrcRtMethod(statics, BTRC_RT_M_PropertyValueStatics_CreateDouble))(statics, value, &boxed); }
	return boxed;
}

bool btrcRtSelfTest(char* reason, size_t size) {
	if (!btrcRtResolve("Windows.Foundation.", reason, size)) { return false; }
	void* boxed = btrcRtBoxText("btrc");
	if (boxed == NULL) { say(reason, size, "Windows.Foundation.PropertyValue does not box a string through its resolved slot", "", 0); return false; }
	char* back = NULL;
	HRESULT read = btrcRtGetText(boxed, BTRC_RT_M_PropertyValue_GetString, &back);
	btrcRtRelease(boxed);
	bool same = SUCCEEDED(read) && back != NULL && strcmp(back, "btrc") == 0;
	free(back);
	if (!same) { say(reason, size, "a string boxed by Windows.Foundation.PropertyValue does not read back", "", (long)read); }
	return same;
}

/* IVector<T>: GetAt, get_Size, GetView, IndexOf, SetAt, InsertAt, RemoveAt,
 * Append, RemoveAtEnd, Clear, after IInspectable's six. */
enum { BTRC_RT_VECTOR_SIZE = 7, BTRC_RT_VECTOR_INDEX_OF = 9, BTRC_RT_VECTOR_REMOVE_AT = 12, BTRC_RT_VECTOR_APPEND = 13, BTRC_RT_VECTOR_CLEAR = 15 };

typedef HRESULT(STDMETHODCALLTYPE* BtrcRtVectorIndexOfFn)(void* self, void* item, UINT32* index, boolean* found);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtVectorSizeFn)(void* self, UINT32* size);
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtVectorAtFn)(void* self, UINT32 index);

/* IVector<Object>: the version 5 UUID of
 * "pinterface({913337e9-11a1-4345-a3a2-4e7f956e222d};cinterface(IInspectable))"
 * in the namespace 11f47ad5-7b73-42c0-abae-878b1e16adee. */
static const IID btrcRtVectorOfObject = {0xb32bdca4, 0x5e52, 0x5b27, {0xbc, 0x5d, 0xd6, 0x6a, 0x1a, 0x26, 0x8c, 0x2a}};

void* btrcRtObjectVector(void* collection) {
	void* vector = NULL;
	if (collection == NULL || FAILED(unknownOf(collection)->QueryInterface(collection, &btrcRtVectorOfObject, &vector))) { return NULL; }
	return vector;
}

/* IMap<Object, Object>: the version 5 UUID of
 * "pinterface({3c2925fe-8519-45c1-aa79-197b6718c1c1};cinterface(IInspectable);cinterface(IInspectable))"
 * in the same namespace. Its Lookup is the first method after IInspectable's
 * six. */
static const IID btrcRtMapOfObjects = {0xf5f69427, 0x55ed, 0x5512, {0x84, 0x29, 0xd4, 0xf6, 0x62, 0x6d, 0xfc, 0xdd}};
enum { BTRC_RT_MAP_LOOKUP = 6 };
typedef HRESULT(STDMETHODCALLTYPE* BtrcRtMapLookupFn)(void* self, void* key, void** value);

void* btrcRtObjectMap(void* collection) {
	void* map = NULL;
	if (collection == NULL || FAILED(unknownOf(collection)->QueryInterface(collection, &btrcRtMapOfObjects, &map))) { return NULL; }
	return map;
}

static BtrcRtSlot vectorSlot(void* vector, int slot) {
	BtrcRtSlot const* const* table = (BtrcRtSlot const* const*)vector;
	return (*table)[slot];
}

HRESULT btrcRtMapLookup(void* map, void* key, void** value) { return map == NULL ? E_POINTER : ((BtrcRtMapLookupFn)vectorSlot(map, BTRC_RT_MAP_LOOKUP))(map, key, value); }
HRESULT btrcRtVectorAppend(void* vector, void* item) { return vector == NULL ? E_POINTER : ((BtrcRtObjectFn)vectorSlot(vector, BTRC_RT_VECTOR_APPEND))(vector, item); }
HRESULT btrcRtVectorClear(void* vector) { return vector == NULL ? E_POINTER : ((BtrcRtNoneFn)vectorSlot(vector, BTRC_RT_VECTOR_CLEAR))(vector); }
HRESULT btrcRtVectorSize(void* vector, UINT32* size) { return vector == NULL ? E_POINTER : ((BtrcRtVectorSizeFn)vectorSlot(vector, BTRC_RT_VECTOR_SIZE))(vector, size); }
HRESULT btrcRtVectorRemoveAt(void* vector, UINT32 index) { return vector == NULL ? E_POINTER : ((BtrcRtVectorAtFn)vectorSlot(vector, BTRC_RT_VECTOR_REMOVE_AT))(vector, index); }

HRESULT btrcRtVectorIndexOf(void* vector, void* item, UINT32* index, bool* found) {
	boolean raw = 0;
	if (vector == NULL) { return E_POINTER; }
	HRESULT result = ((BtrcRtVectorIndexOfFn)vectorSlot(vector, BTRC_RT_VECTOR_INDEX_OF))(vector, item, index, &raw);
	*found = raw != 0;
	return result;
}

/* Delegates. Every handler the toolkit passes is IUnknown, then Invoke(sender,
 * args), and is called only on this thread. */

typedef struct BtrcRtDelegate BtrcRtDelegate;
typedef struct BtrcRtDelegateVtbl {
	HRESULT(STDMETHODCALLTYPE* QueryInterface)(BtrcRtDelegate* self, REFIID iid, void** object);
	ULONG(STDMETHODCALLTYPE* AddRef)(BtrcRtDelegate* self);
	ULONG(STDMETHODCALLTYPE* Release)(BtrcRtDelegate* self);
	HRESULT(STDMETHODCALLTYPE* Invoke)(BtrcRtDelegate* self, void* sender, void* args);
} BtrcRtDelegateVtbl;

struct BtrcRtDelegate {
	const BtrcRtDelegateVtbl* vtbl;
	LONG references;
	IID type;
	BtrcRtInvoke invoke;
	void* context;
};

/* Windows.Foundation.EventHandler<Object>: a parameterized type, whose
 * identifier is the version 5 UUID of its signature
 * "pinterface({9de1c535-6ae1-11e0-84e1-18a905bcc53f};cinterface(IInspectable))"
 * in the namespace 11f47ad5-7b73-42c0-abae-878b1e16adee. */
const IID btrcRtObjectEventHandler = {0xc50898f6, 0xc536, 0x5f47, {0x85, 0x83, 0x8b, 0x2c, 0x24, 0x38, 0xa1, 0x3b}};

static HRESULT STDMETHODCALLTYPE delegateQuery(BtrcRtDelegate* self, REFIID iid, void** object) {
	if (object == NULL) { return E_POINTER; }
	*object = NULL;
	if (!IsEqualIID(iid, &self->type) && !IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &btrcRtIAgileObject)) { return E_NOINTERFACE; }
	*object = self;
	InterlockedIncrement(&self->references);
	return S_OK;
}

static ULONG STDMETHODCALLTYPE delegateRetain(BtrcRtDelegate* self) { return (ULONG)InterlockedIncrement(&self->references); }

static ULONG STDMETHODCALLTYPE delegateRelease(BtrcRtDelegate* self) {
	LONG left = InterlockedDecrement(&self->references);
	if (left == 0) { free(self); }
	return (ULONG)left;
}

static HRESULT STDMETHODCALLTYPE delegateInvoke(BtrcRtDelegate* self, void* sender, void* args) {
	self->invoke(self->context, sender, args);
	return S_OK;
}

static const BtrcRtDelegateVtbl delegateVtbl = {delegateQuery, delegateRetain, delegateRelease, delegateInvoke};

/* Boxes. IInspectable's six methods, then IReference<T>'s get_Value. */

typedef struct BtrcRtBox BtrcRtBox;
typedef struct BtrcRtBoxVtbl {
	HRESULT(STDMETHODCALLTYPE* QueryInterface)(BtrcRtBox* self, REFIID iid, void** object);
	ULONG(STDMETHODCALLTYPE* AddRef)(BtrcRtBox* self);
	ULONG(STDMETHODCALLTYPE* Release)(BtrcRtBox* self);
	HRESULT(STDMETHODCALLTYPE* GetIids)(BtrcRtBox* self, ULONG* count, IID** iids);
	HRESULT(STDMETHODCALLTYPE* GetRuntimeClassName)(BtrcRtBox* self, HSTRING* name);
	HRESULT(STDMETHODCALLTYPE* GetTrustLevel)(BtrcRtBox* self, TrustLevel* level);
	HRESULT(STDMETHODCALLTYPE* get_Value)(BtrcRtBox* self, void** value);
} BtrcRtBoxVtbl;

struct BtrcRtBox {
	const BtrcRtBoxVtbl* vtbl;
	LONG references;
	IID type;
	IUnknown* value;
};

static HRESULT STDMETHODCALLTYPE boxQuery(BtrcRtBox* self, REFIID iid, void** object) {
	if (object == NULL) { return E_POINTER; }
	*object = NULL;
	if (!IsEqualIID(iid, &self->type) && !IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &btrcRtIInspectable) && !IsEqualIID(iid, &btrcRtIAgileObject)) { return E_NOINTERFACE; }
	*object = self;
	InterlockedIncrement(&self->references);
	return S_OK;
}

static ULONG STDMETHODCALLTYPE boxRetain(BtrcRtBox* self) { return (ULONG)InterlockedIncrement(&self->references); }

static ULONG STDMETHODCALLTYPE boxRelease(BtrcRtBox* self) {
	LONG left = InterlockedDecrement(&self->references);
	if (left == 0) {
		self->value->lpVtbl->Release(self->value);
		free(self);
	}
	return (ULONG)left;
}

static HRESULT STDMETHODCALLTYPE boxIids(BtrcRtBox* self, ULONG* count, IID** iids) {
	*iids = CoTaskMemAlloc(sizeof(IID));
	if (*iids == NULL) { *count = 0u; return E_OUTOFMEMORY; }
	**iids = self->type;
	*count = 1u;
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE boxClassName(BtrcRtBox* self, HSTRING* name) {
	(void)self;
	*name = NULL;
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE boxTrust(BtrcRtBox* self, TrustLevel* level) {
	(void)self;
	*level = BaseTrust;
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE boxValue(BtrcRtBox* self, void** value) {
	self->value->lpVtbl->AddRef(self->value);
	*value = self->value;
	return S_OK;
}

static const BtrcRtBoxVtbl boxVtbl = {boxQuery, boxRetain, boxRelease, boxIids, boxClassName, boxTrust, boxValue};

void* btrcRtBoxDelegate(const IID* reference, void* delegate) {
	if (reference == NULL || delegate == NULL) { return NULL; }
	BtrcRtBox* box = calloc(1u, sizeof *box);
	if (box == NULL) { return NULL; }
	box->vtbl = &boxVtbl;
	box->references = 1;
	box->type = *reference;
	box->value = delegate;
	box->value->lpVtbl->AddRef(box->value);
	return box;
}

void* btrcRtDelegate(const IID* type, BtrcRtInvoke invoke, void* context) {
	if (type == NULL) { return NULL; }
	BtrcRtDelegate* handler = calloc(1u, sizeof *handler);
	if (handler == NULL) { return NULL; }
	handler->vtbl = &delegateVtbl;
	handler->references = 1;
	handler->type = *type;
	handler->invoke = invoke;
	handler->context = context;
	return handler;
}
