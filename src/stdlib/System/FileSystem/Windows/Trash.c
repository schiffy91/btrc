#define COBJMACROS
#include <windows.h>
#include <shobjidl.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../Trash.h"

#ifndef LOAD_LIBRARY_SEARCH_SYSTEM32
#define LOAD_LIBRARY_SEARCH_SYSTEM32 0x00000800u
#endif

static const GUID btrcClsidFileOperation = {
    0x3ad05575u, 0x8857u, 0x4850u, { 0x92u, 0x77u, 0x11u, 0xb8u, 0x5bu, 0xdbu, 0x8eu, 0x09u }
};
static const GUID btrcIidIFileOperation = {
    0x947aab5fu, 0x0a5cu, 0x4c13u, { 0xb4u, 0xd6u, 0x4bu, 0xf7u, 0x83u, 0x6fu, 0xc9u, 0xf8u }
};
static const GUID btrcIidIShellItem = {
    0x43826d1eu, 0xe718u, 0x42eeu, { 0xbcu, 0x55u, 0xa1u, 0xe2u, 0x61u, 0xc3u, 0x7bu, 0xfeu }
};
static const GUID btrcIidIFileOperationProgressSink = {
    0x04b0f1a7u, 0x9490u, 0x44bcu, { 0x96u, 0xe1u, 0x42u, 0x96u, 0xa3u, 0x12u, 0x52u, 0xe2u }
};
static const GUID btrcIidIUnknown = {
    0x00000000u, 0x0000u, 0x0000u, { 0xc0u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x00u, 0x46u }
};

typedef HRESULT (WINAPI *BtrcCoInitializeExFn)(LPVOID, DWORD);
typedef HRESULT (WINAPI *BtrcCoCreateInstanceFn)(REFCLSID, LPUNKNOWN, DWORD, REFIID, LPVOID *);
typedef void (WINAPI *BtrcCoUninitializeFn)(void);
typedef void (WINAPI *BtrcCoTaskMemFreeFn)(LPVOID);
typedef HRESULT (WINAPI *BtrcSHCreateItemFromParsingNameFn)(PCWSTR, IBindCtx *, REFIID, void **);

typedef struct {
    IFileOperationProgressSink api;
    LONG references;
    HRESULT status;
    BtrcTrashResult result;
    BtrcCoTaskMemFreeFn coTaskMemFree;
} TrashSink;

static int btrcGuidEqual(REFIID a, const GUID *b) {
    return a != NULL && memcmp(a, b, sizeof(GUID)) == 0;
}

static HRESULT STDMETHODCALLTYPE query(IFileOperationProgressSink *s, REFIID id, void **out) {
    if (!out) return E_POINTER;
    *out = NULL;
    if (!btrcGuidEqual(id, &btrcIidIUnknown) && !btrcGuidEqual(id, &btrcIidIFileOperationProgressSink)) {
        return E_NOINTERFACE;
    }
    *out = s;
    IFileOperationProgressSink_AddRef(s);
    return S_OK;
}

static ULONG STDMETHODCALLTYPE addRef(IFileOperationProgressSink *s) {
    return (ULONG)InterlockedIncrement(&((TrashSink *)s)->references);
}

static ULONG STDMETHODCALLTYPE release(IFileOperationProgressSink *s) {
    return (ULONG)InterlockedDecrement(&((TrashSink *)s)->references);
}

static HRESULT STDMETHODCALLTYPE idle(IFileOperationProgressSink *s) { (void)s; return S_OK; }
static HRESULT STDMETHODCALLTYPE finish(IFileOperationProgressSink *s, HRESULT hr) { (void)s; return hr; }
static HRESULT STDMETHODCALLTYPE beforeName(IFileOperationProgressSink *s, DWORD flags, IShellItem *item, LPCWSTR name) {
    (void)s; (void)flags; (void)item; (void)name; return S_OK;
}
static HRESULT STDMETHODCALLTYPE afterName(IFileOperationProgressSink *s, DWORD flags, IShellItem *item, LPCWSTR name, HRESULT hr, IShellItem *newItem) {
    (void)newItem; (void)beforeName(s, flags, item, name); return hr;
}
static HRESULT STDMETHODCALLTYPE beforeTransfer(IFileOperationProgressSink *s, DWORD flags, IShellItem *item, IShellItem *to, LPCWSTR name) {
    (void)to; return beforeName(s, flags, item, name);
}
static HRESULT STDMETHODCALLTYPE afterTransfer(IFileOperationProgressSink *s, DWORD flags, IShellItem *item, IShellItem *to, LPCWSTR name, HRESULT hr, IShellItem *newItem) {
    (void)to; return afterName(s, flags, item, name, hr, newItem);
}
static HRESULT STDMETHODCALLTYPE afterNew(IFileOperationProgressSink *s, DWORD flags, IShellItem *to, LPCWSTR name, LPCWSTR templateName, DWORD attrs, HRESULT hr, IShellItem *item) {
    (void)templateName; (void)attrs; return afterName(s, flags, to, name, hr, item);
}
static HRESULT STDMETHODCALLTYPE progress(IFileOperationProgressSink *s, UINT total, UINT done) {
    (void)s; (void)total; (void)done; return S_OK;
}
static HRESULT STDMETHODCALLTYPE beforeDelete(IFileOperationProgressSink *s, DWORD flags, IShellItem *item) {
    (void)s; (void)item;
    return (flags & TSF_DELETE_RECYCLE_IF_POSSIBLE) ? S_OK : E_ABORT;
}

static char *utf8(LPCWSTR value) {
    int bytes = WideCharToMultiByte(CP_UTF8, 0, value, -1, NULL, 0, NULL, NULL);
    if (bytes <= 0) return NULL;
    char *text = malloc((size_t)bytes);
    if (text && !WideCharToMultiByte(CP_UTF8, 0, value, -1, text, bytes, NULL, NULL)) { free(text); return NULL; }
    return text;
}

static HRESULT STDMETHODCALLTYPE afterDelete(IFileOperationProgressSink *s, DWORD flags, IShellItem *item, HRESULT hr, IShellItem *newItem) {
    (void)flags; (void)item;
    TrashSink *sink = (TrashSink *)s;
    sink->status = hr;
    if (SUCCEEDED(hr) && newItem) {
        PWSTR path = NULL;
        if (SUCCEEDED(IShellItem_GetDisplayName(newItem, SIGDN_FILESYSPATH, &path))) {
            sink->result->destination = utf8(path);
            if (sink->coTaskMemFree) sink->coTaskMemFree(path);
        }
    }
    return hr;
}

static IFileOperationProgressSinkVtbl sinkMethods = {
    query, addRef, release, idle, finish, beforeName, afterName, beforeTransfer, afterTransfer,
    beforeTransfer, afterTransfer, beforeDelete, afterDelete, beforeName, afterNew, progress, idle, idle, idle
};

struct RecycleOperation {
    const wchar_t *path;
    BtrcTrashResult result;
};

/* Shell operations run on an STA even when the caller uses a multithreaded COM apartment. */
static DWORD WINAPI recycle(void *context) {
    struct RecycleOperation *request = context;
    BtrcTrashResult result = request->result;
    HMODULE ole32 = LoadLibraryExW(L"ole32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    HMODULE shell32 = LoadLibraryExW(L"shell32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!ole32 || !shell32) {
        if (shell32) FreeLibrary(shell32);
        if (ole32) FreeLibrary(ole32);
        result->fallback = "The Windows shell libraries are unavailable";
        return 0;
    }

    BtrcCoInitializeExFn coInitializeEx = NULL;
    BtrcCoCreateInstanceFn coCreateInstance = NULL;
    BtrcCoUninitializeFn coUninitialize = NULL;
    BtrcCoTaskMemFreeFn coTaskMemFree = NULL;
    BtrcSHCreateItemFromParsingNameFn shCreateItem = NULL;

    FARPROC symInit = GetProcAddress(ole32, "CoInitializeEx");
    FARPROC symCreate = GetProcAddress(ole32, "CoCreateInstance");
    FARPROC symUninit = GetProcAddress(ole32, "CoUninitialize");
    FARPROC symFree = GetProcAddress(ole32, "CoTaskMemFree");
    FARPROC symItem = GetProcAddress(shell32, "SHCreateItemFromParsingName");
    if (!symInit || !symCreate || !symUninit || !symFree || !symItem) {
        FreeLibrary(shell32);
        FreeLibrary(ole32);
        result->fallback = "The Windows shell recycle APIs are unavailable";
        return 0;
    }
    memcpy(&coInitializeEx, &symInit, sizeof(coInitializeEx));
    memcpy(&coCreateInstance, &symCreate, sizeof(coCreateInstance));
    memcpy(&coUninitialize, &symUninit, sizeof(coUninitialize));
    memcpy(&coTaskMemFree, &symFree, sizeof(coTaskMemFree));
    memcpy(&shCreateItem, &symItem, sizeof(shCreateItem));

    HRESULT initialized = coInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    HRESULT hr = initialized;
    IFileOperation *op = NULL;
    IShellItem *item = NULL;
    TrashSink sink = {{&sinkMethods}, 1, E_ABORT, result, coTaskMemFree};
    if (SUCCEEDED(hr)) hr = coCreateInstance(&btrcClsidFileOperation, NULL, CLSCTX_INPROC_SERVER, &btrcIidIFileOperation, (void **)&op);
    if (SUCCEEDED(hr)) hr = shCreateItem(request->path, NULL, &btrcIidIShellItem, (void **)&item);
    if (SUCCEEDED(hr)) hr = IFileOperation_SetOperationFlags(op, FOFX_RECYCLEONDELETE | FOFX_ADDUNDORECORD |
            FOFX_EARLYFAILURE | FOF_NOERRORUI | FOF_SILENT | FOF_NOCONFIRMATION);
    if (SUCCEEDED(hr)) hr = IFileOperation_DeleteItem(op, item, &sink.api);
    if (SUCCEEDED(hr)) hr = IFileOperation_PerformOperations(op);
    if (SUCCEEDED(hr)) {
        BOOL stopped = FALSE;
        hr = IFileOperation_GetAnyOperationsAborted(op, &stopped);
        if (SUCCEEDED(hr)) hr = stopped || sink.status != S_OK ? (FAILED(sink.status) ? sink.status : E_ABORT) : S_OK;
    }
    if (FAILED(hr)) {
        result->fallback = "The shell could not recycle the item";
        result->message = malloc(64);
        if (result->message) snprintf(result->message, 64, "IFileOperation failed (HRESULT 0x%08lx)", (unsigned long)hr);
    }
    if (item) IShellItem_Release(item);
    if (op) IFileOperation_Release(op);
    if (SUCCEEDED(initialized)) coUninitialize();
    FreeLibrary(shell32);
    FreeLibrary(ole32);
    return 0;
}

BtrcTrashResult btrcMoveToTrash(const char *path) {
    BtrcTrashResult result = calloc(1, sizeof *result);
    if (!result) return NULL;
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, NULL, 0);
    wchar_t *wide = n > 0 ? calloc((size_t)n, sizeof *wide) : NULL;
    if (!wide || !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path, -1, wide, n)) {
        free(wide);
        result->fallback = "Invalid UTF-8 path or out of memory";
        return result;
    }
    DWORD size = GetFullPathNameW(wide, 0, NULL, NULL);
    wchar_t *full = size ? calloc((size_t)size, sizeof *full) : NULL;
    DWORD length = full ? GetFullPathNameW(wide, size, full, NULL) : 0;
    free(wide);
    if (!length || length >= size) { free(full); result->fallback = "Could not resolve the Windows path"; return result; }

    struct RecycleOperation request = {full, result};
    HANDLE worker = CreateThread(NULL, 0, recycle, &request, 0, NULL);
    if (worker) {
        WaitForSingleObject(worker, INFINITE);
        CloseHandle(worker);
    } else {
        result->fallback = "Could not start the shell recycle operation";
    }
    free(full);
    return result;
}
