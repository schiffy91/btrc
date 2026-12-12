#ifndef BTRC_WINUI_WINRT_H
#define BTRC_WINUI_WINRT_H
/* The Windows Runtime as the WinUI toolkit calls it, in C against the ABI.
 *
 * combase's functions are loaded when the toolkit is probed, not imported,
 * so the module loads on any Windows. Interfaces are named once, in
 * XamlInterfaces.h, by their full metadata names and the methods the
 * toolkit calls; their identifiers and vtable slots are read from the
 * installed runtime's own metadata (RoGetMetaDataFile) when the toolkit is
 * probed. Nothing of the Windows App SDK's headers is copied in, and a
 * runtime that lacks an interface or method the toolkit names refuses at the
 * probe, so the program falls back to Win32 instead of calling a wrong
 * slot.
 *
 * Everything here runs on the thread that probed and initialized the
 * toolkit. */
#ifndef UNICODE
#define UNICODE
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#define COBJMACROS
#include <windows.h>
#include <inspectable.h>
#include <stdbool.h>
#include <stddef.h>
#include "XamlInterfaces.h"

/* The interfaces and methods of XamlInterfaces.h, as indices. */
#define BTRC_RT_INTERFACE_INDEX(name, full) BTRC_RT_##name,
enum { BTRC_XAML_INTERFACES(BTRC_RT_INTERFACE_INDEX) BTRC_RT_INTERFACE_COUNT };
#undef BTRC_RT_INTERFACE_INDEX
#define BTRC_RT_METHOD_INDEX(interface, method) BTRC_RT_M_##interface##_##method,
enum { BTRC_XAML_METHODS(BTRC_RT_METHOD_INDEX) BTRC_RT_METHOD_COUNT };
#undef BTRC_RT_METHOD_INDEX

/* Loads combase and the metadata resolver and initializes the thread as a
 * single-threaded apartment. False with the reason otherwise. */
bool btrcRtStart(char* reason, size_t size);

/* Checks the whole calling path on interfaces every Windows has: resolves
 * Windows.Foundation's property value interfaces from the system's
 * metadata, boxes a string through the resolved slot and reads it back.
 * False with the reason when the metadata reader or the call path is wrong. */
bool btrcRtSelfTest(char* reason, size_t size);

/* Resolves every interface and method XamlInterfaces.h names whose
 * namespace starts with `prefix` ("" for all). False with the first one
 * missing. */
bool btrcRtResolve(const char* prefix, char* reason, size_t size);

/* Strings. A created HSTRING is the caller's to drop. */
HSTRING btrcRtString(const char* utf8);
HSTRING btrcRtWide(const wchar_t* text);
void btrcRtDrop(HSTRING string);
/* A malloc'd UTF-8 copy; "" for null. */
char* btrcRtNarrow(HSTRING string);

/* Reference counting and interface queries on any WinRT or COM object. */
void btrcRtRelease(void* object);
void btrcRtRetain(void* object);
/* The object as the interface, retained; null when it is not one. */
void* btrcRtAs(void* object, int interfaceIndex);

/* Activation. `Activate` makes an instance of a class with a default
 * constructor; `Compose` one of a composable class through its factory
 * interface (CreateInstance with no outer object); `Factory` gets a class's
 * factory or statics as the interface. Each returns a retained object or
 * null. */
void* btrcRtActivate(const wchar_t* className);
/* Why the last btrcRtActivate failed, or S_OK. */
HRESULT btrcRtLastActivation(void);
/* The Windows Runtime's description of the thread's last failure, in UTF-8,
 * when that failure was `failure`; empty otherwise. */
void btrcRtLastError(HRESULT failure, char* text, size_t size);
void* btrcRtCompose(const wchar_t* className, int factoryIndex, int createMethod);
void* btrcRtFactory(const wchar_t* className, int interfaceIndex);
/* A composable class's instance with `outer` as its controlling object;
 * `inner` receives the non-delegating inner object. */
void* btrcRtComposeWith(const wchar_t* className, int factoryIndex, int createMethod, void* outer, void** inner);

/* A method's slot in its interface's table, as a function pointer to cast
 * to the method's signature. `object` must be that interface. */
typedef void(STDMETHODCALLTYPE* BtrcRtSlot)(void);
BtrcRtSlot btrcRtMethod(void* object, int method);
/* The interface a method belongs to. */
int btrcRtInterfaceOf(int method);
/* The interface's identifier, once resolved. */
const IID* btrcRtIid(int interfaceIndex);
/* Whether the installed runtime has the method, and its slot (0 if not). */
bool btrcRtHas(int method);
int btrcRtSlotOf(int method);

/* Calls of the common shapes, each on the method's own interface (queried
 * from `object` and released). They return the method's HRESULT, or
 * E_NOINTERFACE when the object is not that interface. */
HRESULT btrcRtCall(void* object, int method);
HRESULT btrcRtSetObject(void* object, int method, void* value);
HRESULT btrcRtSetText(void* object, int method, const char* utf8);
HRESULT btrcRtSetDouble(void* object, int method, double value);
HRESULT btrcRtSetInt(void* object, int method, INT32 value);
HRESULT btrcRtSetBool(void* object, int method, bool value);
HRESULT btrcRtGetObject(void* object, int method, void** value);
HRESULT btrcRtGetDouble(void* object, int method, double* value);
HRESULT btrcRtGetInt(void* object, int method, INT32* value);
HRESULT btrcRtGetBool(void* object, int method, bool* value);
/* A malloc'd UTF-8 copy of a string property. */
HRESULT btrcRtGetText(void* object, int method, char** value);
/* add_X(handler, token) and remove_X(token). */
HRESULT btrcRtListen(void* object, int method, void* handler, INT64* token);
HRESULT btrcRtUnlisten(void* object, int method, INT64 token);

/* A boxed string, double or int32 (Windows.Foundation.PropertyValue). */
void* btrcRtBoxText(const char* utf8);
void* btrcRtBoxDouble(double value);

/* IVector<T>'s methods, in the same slots whatever T is. A getter that
 * returns IVector<T> as its type's default interface gives one directly;
 * ItemCollection's default interface is IObservableVector<Object>, whose own
 * table has only its events, and btrcRtObjectVector queries such a
 * collection for its IVector<Object>, retained, or NULL. */
void* btrcRtObjectVector(void* collection);
HRESULT btrcRtVectorAppend(void* vector, void* item);
/* IMap<Object, Object>, which a ResourceDictionary is: the collection's map,
 * retained, or NULL; and Lookup, which fails for a key it lacks. */
void* btrcRtObjectMap(void* collection);
HRESULT btrcRtMapLookup(void* map, void* key, void** value);
HRESULT btrcRtVectorClear(void* vector);
HRESULT btrcRtVectorSize(void* vector, UINT32* size);
HRESULT btrcRtVectorRemoveAt(void* vector, UINT32 index);
HRESULT btrcRtVectorIndexOf(void* vector, void* item, UINT32* index, bool* found);

/* A delegate of the type `type` identifies, whose Invoke calls
 * `invoke(context, sender, args)`. It answers that identifier, IUnknown and
 * IAgileObject only: XAML queries handlers for interfaces it then calls.
 * Retained once; NULL for a NULL type. A delegate type XamlInterfaces.h
 * declares gives its identifier through btrcRtIid; a parameterized one's is
 * below. */
typedef void (*BtrcRtInvoke)(void* context, void* sender, void* args);
void* btrcRtDelegate(const IID* type, BtrcRtInvoke invoke, void* context);
/* Windows.Foundation.EventHandler<Object>. */
extern const IID btrcRtObjectEventHandler;
/* A delegate boxed as an Object, for a parameter of that type such as
 * UIElement.AddHandler's: an IReference<T>, whose identifier is
 * `reference`, of a delegate of type T. Its Value is `delegate`. Retained
 * once; NULL for a NULL delegate. */
void* btrcRtBoxDelegate(const IID* reference, void* delegate);

/* The value structs the toolkit passes to XAML. */
typedef struct BtrcRtColor { BYTE a, r, g, b; } BtrcRtColor;
typedef struct BtrcRtThickness { double left, top, right, bottom; } BtrcRtThickness;
typedef struct BtrcRtCornerRadius { double topLeft, topRight, bottomRight, bottomLeft; } BtrcRtCornerRadius;
typedef struct BtrcRtSize { float width, height; } BtrcRtSize;
typedef struct BtrcRtPoint { float x, y; } BtrcRtPoint;
typedef struct BtrcRtWindowId { UINT64 value; } BtrcRtWindowId;
typedef struct BtrcRtFontWeight { UINT16 weight; } BtrcRtFontWeight;
typedef struct BtrcRtTypeName { HSTRING name; INT32 kind; } BtrcRtTypeName;
#endif
