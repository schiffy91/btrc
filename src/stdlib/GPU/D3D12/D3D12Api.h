/* The Windows side of the btrc Direct3D 12 backend: headers, interface
 * identifiers, and the run-time loader of d3d12.dll and dxgi.dll.
 *
 * Private to D3D12Driver.c, which includes it first. Nothing here is linked
 * against Direct3D: `bdx_ready` loads both libraries once per process with
 * LoadLibraryW and resolves D3D12CreateDevice, D3D12SerializeRootSignature,
 * D3D12GetDebugInterface (optional) and CreateDXGIFactory2. The interface
 * identifiers are defined here instead of coming from dxguid or uuid, so
 * the backend links kernel32 and nothing else: the two user32 functions
 * surfaces use come from user32.dll the same way.
 *
 * The loader is the only process-wide state of the backend; every device
 * owns its own factory, adapter, queue and fence.
 */
#ifndef BTRC_GPU_D3D12_API_H
#define BTRC_GPU_D3D12_API_H

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef COBJMACROS
#define COBJMACROS
#endif
/* Struct-returning methods (GetCPUDescriptorHandleForHeapStart and the
 * like) take the result through an out parameter in the C vtables; this
 * file calls them through lpVtbl directly. */
#ifndef WIDL_EXPLICIT_AGGREGATE_RETURNS
#define WIDL_EXPLICIT_AGGREGATE_RETURNS
#endif

#include <windows.h>
#include <d3d12.h>
#include <dxgi1_6.h>

#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ------------------------------------------------------------------ */
/* Interface identifiers                                               */
/* ------------------------------------------------------------------ */

static const GUID bdx_IID_ID3D12Device = {0x189819f1, 0x1db6, 0x4b57, {0xbe, 0x54, 0x18, 0x21, 0x33, 0x9b, 0x85, 0xf7}};
static const GUID bdx_IID_ID3D12CommandQueue = {0x0ec870a6, 0x5d7e, 0x4c22, {0x8c, 0xfc, 0x5b, 0xaa, 0xe0, 0x76, 0x16, 0xed}};
static const GUID bdx_IID_ID3D12CommandAllocator = {0x6102dee4, 0xaf59, 0x4b09, {0xb9, 0x99, 0xb4, 0x4d, 0x73, 0xf0, 0x9b, 0x24}};
static const GUID bdx_IID_ID3D12GraphicsCommandList = {0x5b160d0f, 0xac1b, 0x4185, {0x8b, 0xa8, 0xb3, 0xae, 0x42, 0xa5, 0xa4, 0x55}};
static const GUID bdx_IID_ID3D12Fence = {0x0a753dcf, 0xc4d8, 0x4b91, {0xad, 0xf6, 0xbe, 0x5a, 0x60, 0xd9, 0x5a, 0x76}};
static const GUID bdx_IID_ID3D12Resource = {0x696442be, 0xa72e, 0x4059, {0xbc, 0x79, 0x5b, 0x5c, 0x98, 0x04, 0x0f, 0xad}};
static const GUID bdx_IID_ID3D12DescriptorHeap = {0x8efb471d, 0x616c, 0x4f49, {0x90, 0xf7, 0x12, 0x7b, 0xb7, 0x63, 0xfa, 0x51}};
static const GUID bdx_IID_ID3D12RootSignature = {0xc54a6b66, 0x72df, 0x4ee8, {0x8b, 0xe5, 0xa9, 0x46, 0xa1, 0x42, 0x92, 0x14}};
static const GUID bdx_IID_ID3D12PipelineState = {0x765a30f3, 0xf624, 0x4c6f, {0xa8, 0x28, 0xac, 0xe9, 0x48, 0x62, 0x24, 0x45}};
static const GUID bdx_IID_ID3D12CommandSignature = {0xc36a797c, 0xec80, 0x4f0a, {0x89, 0x85, 0xa7, 0xb2, 0x47, 0x50, 0x82, 0xd1}};
static const GUID bdx_IID_ID3D12Debug = {0x344488b7, 0x6846, 0x474b, {0xb9, 0x89, 0xf0, 0x27, 0x44, 0x82, 0x45, 0xe0}};
static const GUID bdx_IID_IDXGIFactory4 = {0x1bc6ea02, 0xef36, 0x464f, {0xbf, 0x0c, 0x21, 0xca, 0x39, 0xe5, 0x16, 0x8a}};
static const GUID bdx_IID_IDXGIFactory5 = {0x7632e1f5, 0xee65, 0x4dca, {0x87, 0xfd, 0x84, 0xcd, 0x75, 0xf8, 0x83, 0x8d}};
static const GUID bdx_IID_IDXGIFactory6 = {0xc1b6694f, 0xff09, 0x44a9, {0xb0, 0x3c, 0x77, 0x90, 0x0a, 0x0a, 0x1d, 0x17}};
static const GUID bdx_IID_IDXGIAdapter1 = {0x29038f61, 0x3839, 0x4626, {0x91, 0xfd, 0x08, 0x68, 0x79, 0x01, 0x1a, 0x05}};
static const GUID bdx_IID_IDXGISwapChain3 = {0x94d99bdb, 0xf1f8, 0x4ab0, {0xb2, 0x36, 0x7d, 0xa0, 0x17, 0x0e, 0xda, 0xb1}};
static const GUID bdx_IID_IDXGIOutput6 = {0x068346e8, 0xaaec, 0x4b84, {0xad, 0xd7, 0x13, 0x7f, 0x51, 0x3f, 0x77, 0xa1}};

/* Values newer than some SDK headers, spelled out. */
#define BDX_D3D12_ERROR_ADAPTER_NOT_FOUND ((HRESULT)0x887E0001L)
#define BDX_D3D12_ERROR_DRIVER_VERSION_MISMATCH ((HRESULT)0x887E0002L)

typedef HRESULT(WINAPI* BdxCreateFactory2)(UINT flags, REFIID riid, void** factory);
typedef BOOL(WINAPI* BdxIsWindow)(HWND window);
typedef HMONITOR(WINAPI* BdxMonitorFromWindow)(HWND window, DWORD flags);

/* ------------------------------------------------------------------ */
/* The loader                                                          */
/* ------------------------------------------------------------------ */

typedef struct BdxLoader {
    INIT_ONCE once;
    HMODULE d3d12;
    HMODULE dxgi;
    HMODULE user32;
    PFN_D3D12_CREATE_DEVICE CreateDevice;
    PFN_D3D12_SERIALIZE_ROOT_SIGNATURE SerializeRootSignature;
    PFN_D3D12_GET_DEBUG_INTERFACE GetDebugInterface; /* optional */
    BdxCreateFactory2 CreateFactory2;
    BdxIsWindow IsWindow;                 /* optional */
    BdxMonitorFromWindow MonitorFromWindow; /* optional */
    bool loaded;    /* both libraries and every required entry point */
    bool available; /* some adapter, or WARP, creates a feature level 11.0 device */
    bool debug;     /* the debug layer was enabled (BTRC_GPU_D3D12_DEBUG=1) */
    char failure[200];
} BdxLoader;

static BdxLoader bdx = {INIT_ONCE_STATIC_INIT, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, false, false, false, {0}};

/* Whether the environment variable `name` is set to "1". */
static bool bdx_env_enabled(const char* name) {
    const char* value = getenv(name);
    return value != NULL && strcmp(value, "1") == 0;
}

/* GetProcAddress returns FARPROC; C converts between function pointer types
 * through a cast, which is how every Windows loader binds an entry point. */
#define BDX_PROC(module, type, name) ((type)(void (*)(void))GetProcAddress((module), (name)))

/* Whether `adapter` creates a feature level 11.0 device. Creates nothing:
 * D3D12CreateDevice only tests support when the out pointer is NULL. */
static bool bdx_adapter_works(IUnknown* adapter) {
    HRESULT result = bdx.CreateDevice(adapter, D3D_FEATURE_LEVEL_11_0, &bdx_IID_ID3D12Device, NULL);
    return SUCCEEDED(result);
}

static BOOL CALLBACK bdx_load(PINIT_ONCE once, PVOID parameter, PVOID* context) {
    (void)once;
    (void)parameter;
    (void)context;
    bdx.d3d12 = LoadLibraryW(L"d3d12.dll");
    bdx.dxgi = LoadLibraryW(L"dxgi.dll");
    if (bdx.d3d12 == NULL || bdx.dxgi == NULL) {
        snprintf(bdx.failure, sizeof bdx.failure, "LoadLibraryW could not load %s (error %lu)", bdx.d3d12 == NULL ? "d3d12.dll" : "dxgi.dll", (unsigned long)GetLastError());
        return TRUE;
    }
    bdx.CreateDevice = BDX_PROC(bdx.d3d12, PFN_D3D12_CREATE_DEVICE, "D3D12CreateDevice");
    bdx.SerializeRootSignature = BDX_PROC(bdx.d3d12, PFN_D3D12_SERIALIZE_ROOT_SIGNATURE, "D3D12SerializeRootSignature");
    bdx.GetDebugInterface = BDX_PROC(bdx.d3d12, PFN_D3D12_GET_DEBUG_INTERFACE, "D3D12GetDebugInterface");
    bdx.CreateFactory2 = BDX_PROC(bdx.dxgi, BdxCreateFactory2, "CreateDXGIFactory2");
    bdx.user32 = LoadLibraryW(L"user32.dll");
    if (bdx.user32 != NULL) {
        bdx.IsWindow = BDX_PROC(bdx.user32, BdxIsWindow, "IsWindow");
        bdx.MonitorFromWindow = BDX_PROC(bdx.user32, BdxMonitorFromWindow, "MonitorFromWindow");
    }
    if (bdx.CreateDevice == NULL || bdx.SerializeRootSignature == NULL || bdx.CreateFactory2 == NULL) {
        snprintf(bdx.failure, sizeof bdx.failure, "d3d12.dll or dxgi.dll lacks D3D12CreateDevice, D3D12SerializeRootSignature or CreateDXGIFactory2");
        return TRUE;
    }
    bdx.loaded = true;
    /* The debug layer must be enabled before the first device exists. */
    if (bdx_env_enabled("BTRC_GPU_D3D12_DEBUG") && bdx.GetDebugInterface != NULL) {
        ID3D12Debug* debug = NULL;
        if (SUCCEEDED(bdx.GetDebugInterface(&bdx_IID_ID3D12Debug, (void**)&debug)) && debug != NULL) {
            ID3D12Debug_EnableDebugLayer(debug);
            ID3D12Debug_Release(debug);
            bdx.debug = true;
        }
    }
    IDXGIFactory4* factory = NULL;
    HRESULT result = bdx.CreateFactory2(0, &bdx_IID_IDXGIFactory4, (void**)&factory);
    if (FAILED(result) || factory == NULL) {
        snprintf(bdx.failure, sizeof bdx.failure, "CreateDXGIFactory2 failed: HRESULT 0x%08X", (unsigned)result);
        return TRUE;
    }
    for (UINT index = 0; !bdx.available; index++) {
        IDXGIAdapter1* adapter = NULL;
        if (IDXGIFactory4_EnumAdapters1(factory, index, &adapter) != S_OK || adapter == NULL) { break; }
        DXGI_ADAPTER_DESC1 description;
        if (SUCCEEDED(IDXGIAdapter1_GetDesc1(adapter, &description)) && (description.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) == 0) {
            bdx.available = bdx_adapter_works((IUnknown*)(void*)adapter);
        }
        IDXGIAdapter1_Release(adapter);
    }
    if (!bdx.available) {
        IDXGIAdapter1* warp = NULL;
        if (SUCCEEDED(IDXGIFactory4_EnumWarpAdapter(factory, &bdx_IID_IDXGIAdapter1, (void**)&warp)) && warp != NULL) {
            bdx.available = bdx_adapter_works((IUnknown*)(void*)warp);
            IDXGIAdapter1_Release(warp);
        }
    }
    IDXGIFactory4_Release(factory);
    if (!bdx.available) { snprintf(bdx.failure, sizeof bdx.failure, "no hardware adapter and no WARP adapter creates a feature level 11.0 device"); }
    return TRUE;
}

/* Loads the libraries on first use. True when a device can be opened. */
static bool bdx_ready(void) {
    InitOnceExecuteOnce(&bdx.once, bdx_load, NULL, NULL);
    return bdx.loaded && bdx.available;
}

/* Whether `window` names a live window; true when user32 is missing. */
static bool bdx_is_window(HWND window) { return window != NULL && (bdx.IsWindow == NULL || bdx.IsWindow(window)); }

/* ------------------------------------------------------------------ */
/* HRESULTs                                                            */
/* ------------------------------------------------------------------ */

static const char* bdx_result_name(HRESULT result) {
    switch ((uint32_t)result) {
        case 0x80070057u: return "E_INVALIDARG";
        case 0x8007000Eu: return "E_OUTOFMEMORY";
        case 0x80004005u: return "E_FAIL";
        case 0x80004001u: return "E_NOTIMPL";
        case 0x80004002u: return "E_NOINTERFACE";
        case 0x887A0001u: return "DXGI_ERROR_INVALID_CALL";
        case 0x887A0002u: return "DXGI_ERROR_NOT_FOUND";
        case 0x887A0004u: return "DXGI_ERROR_UNSUPPORTED";
        case 0x887A0005u: return "DXGI_ERROR_DEVICE_REMOVED";
        case 0x887A0006u: return "DXGI_ERROR_DEVICE_HUNG";
        case 0x887A0007u: return "DXGI_ERROR_DEVICE_RESET";
        case 0x887A000Au: return "DXGI_ERROR_WAS_STILL_DRAWING";
        case 0x887A0020u: return "DXGI_ERROR_DRIVER_INTERNAL_ERROR";
        case 0x887E0001u: return "D3D12_ERROR_ADAPTER_NOT_FOUND";
        case 0x887E0002u: return "D3D12_ERROR_DRIVER_VERSION_MISMATCH";
        default: return "an unnamed HRESULT";
    }
}

static bool bdx_removed(HRESULT result) {
    return result == DXGI_ERROR_DEVICE_REMOVED || result == DXGI_ERROR_DEVICE_HUNG || result == DXGI_ERROR_DEVICE_RESET || result == DXGI_ERROR_DRIVER_INTERNAL_ERROR;
}

#endif /* BTRC_GPU_D3D12_API_H */
