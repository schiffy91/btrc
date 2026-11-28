#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <setupapi.h>
#include <objbase.h>
#include <winusb.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <wchar.h>
#include "../Host.h"

typedef struct {
    HANDLE file;
    WINUSB_INTERFACE_HANDLE primary;
    WINUSB_INTERFACE_HANDLE claimed[256];
} Host;

int btrcUSBHostAvailable(void) { return 1; }

static wchar_t *property(HDEVINFO devices, SP_DEVINFO_DATA *device, DWORD key, DWORD expected) {
    DWORD size = 0, type = 0;
    SetupDiGetDeviceRegistryPropertyW(devices, device, key, &type, NULL, 0, &size);
    if (!size) return NULL;
    wchar_t *value = calloc(1, (size_t)size + 2 * sizeof(wchar_t));
    if (value && SetupDiGetDeviceRegistryPropertyW(devices, device, key, &type, (BYTE *)value, size, NULL)
        && type == expected) return value;
    free(value);
    return NULL;
}

static int matches(HDEVINFO devices, SP_DEVINFO_DATA *device, const wchar_t *prefix) {
    wchar_t *service = property(devices, device, SPDRP_SERVICE, REG_SZ);
    int winusb = service && !_wcsicmp(service, L"WinUSB");
    free(service);
    if (!winusb) return 0;
    size_t length = wcslen(prefix);
    wchar_t *ids = property(devices, device, SPDRP_HARDWAREID, REG_MULTI_SZ);
    int found = 0;
    for (wchar_t *id = ids; id && *id; id += wcslen(id) + 1) {
        if (!_wcsnicmp(id, prefix, length) && (!id[length] || id[length] == L'&')) { found = 1; break; }
    }
    free(ids);
    return found;
}

static wchar_t *registeredGuids(HKEY device) {
    const wchar_t *names[] = { L"DeviceInterfaceGUIDs", L"DeviceInterfaceGUID" };
    for (size_t i = 0; i < sizeof(names) / sizeof(*names); ++i) {
        DWORD size = 0, type = 0;
        if (RegQueryValueExW(device, names[i], NULL, &type, NULL, &size) != ERROR_SUCCESS
            || (type != REG_MULTI_SZ && type != REG_SZ)) continue;
        wchar_t *value = calloc(1, (size_t)size + 2 * sizeof(wchar_t));
        if (value && RegQueryValueExW(device, names[i], NULL, &type, (BYTE *)value, &size) == ERROR_SUCCESS) return value;
        free(value);
    }
    return NULL;
}

static void findPath(GUID *guid, DWORD instance, wchar_t **first) {
    HDEVINFO list = SetupDiGetClassDevsW(guid, NULL, NULL, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
    if (list == INVALID_HANDLE_VALUE) return;
    SP_DEVICE_INTERFACE_DATA item = {.cbSize = sizeof(item)};
    for (DWORD i = 0; SetupDiEnumDeviceInterfaces(list, NULL, guid, i, &item); ++i) {
        DWORD size = 0;
        SetupDiGetDeviceInterfaceDetailW(list, &item, NULL, 0, &size, NULL);
        if (size < sizeof(SP_DEVICE_INTERFACE_DETAIL_DATA_W)) continue;
        SP_DEVICE_INTERFACE_DETAIL_DATA_W *detail = malloc(size);
        if (!detail) break;
        detail->cbSize = sizeof(*detail);
        SP_DEVINFO_DATA node = {.cbSize = sizeof(node)};
        if (SetupDiGetDeviceInterfaceDetailW(list, &item, detail, size, NULL, &node) && node.DevInst == instance
            && (!*first || wcscmp(detail->DevicePath, *first) < 0)) {
            wchar_t *path = _wcsdup(detail->DevicePath);
            if (path) { free(*first); *first = path; }
        }
        free(detail);
    }
    SetupDiDestroyDeviceInfoList(list);
}

char *btrcUSBHostFind(int vendor, int product) {
    if ((unsigned)vendor > 65535 || (unsigned)product > 65535) return NULL;
    wchar_t prefix[32];
    swprintf(prefix, 32, L"USB\\VID_%04X&PID_%04X", (unsigned)vendor, (unsigned)product);
    HDEVINFO list = SetupDiGetClassDevsW(NULL, L"USB", NULL, DIGCF_ALLCLASSES | DIGCF_PRESENT);
    if (list == INVALID_HANDLE_VALUE) return NULL;
    wchar_t *path = NULL;
    SP_DEVINFO_DATA device = {.cbSize = sizeof(device)};
    for (DWORD i = 0; SetupDiEnumDeviceInfo(list, i, &device); ++i) {
        if (!matches(list, &device, prefix)) continue;
        HKEY key = SetupDiOpenDevRegKey(list, &device, DICS_FLAG_GLOBAL, 0, DIREG_DEV, KEY_READ);
        if (key == INVALID_HANDLE_VALUE) continue;
        wchar_t *guids = registeredGuids(key);
        RegCloseKey(key);
        for (wchar_t *p = guids; p && *p; p += wcslen(p) + 1) {
            GUID guid;
            if (SUCCEEDED(CLSIDFromString(p, &guid))) findPath(&guid, device.DevInst, &path);
        }
        free(guids);
    }
    SetupDiDestroyDeviceInfoList(list);
    if (!path) return NULL;
    int bytes = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1, NULL, 0, NULL, NULL);
    char *utf8 = bytes ? malloc((size_t)bytes) : NULL;
    if (utf8 && !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, path, -1, utf8, bytes, NULL, NULL)) {
        free(utf8);
        utf8 = NULL;
    }
    free(path);
    return utf8;
}

long long btrcUSBHostOpen(const char *location) {
    if (!location) return -1;
    int chars = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, location, -1, NULL, 0);
    wchar_t *path = chars ? calloc((size_t)chars, sizeof(*path)) : NULL;
    if (!path) return -1;
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, location, -1, path, chars)) { free(path); return -1; }
    HANDLE file = CreateFileW(path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                              NULL, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, NULL);
    free(path);
    if (file == INVALID_HANDLE_VALUE) return -1;
    Host *host = calloc(1, sizeof(*host));
    if (!host || !WinUsb_Initialize(file, &host->primary)) { CloseHandle(file); free(host); return -1; }
    host->file = file;
    return (long long)(intptr_t)host;
}

int btrcUSBHostClaim(long long handle, int number) {
    Host *host = (Host *)(intptr_t)handle;
    if ((unsigned)number > 255 || host->claimed[number]) return 0;
    WINUSB_INTERFACE_HANDLE current = host->primary;
    for (int index = 0;; ++index) {
        USB_INTERFACE_DESCRIPTOR descriptor;
        if (WinUsb_QueryInterfaceSettings(current, 0, &descriptor) && descriptor.bInterfaceNumber == number) {
            host->claimed[number] = current;
            return 1;
        }
        if (current != host->primary) WinUsb_Free(current);
        if (index >= 255 || !WinUsb_GetAssociatedInterface(host->primary, (UCHAR)index, &current)) return 0;
    }
}

int btrcUSBHostUnclaim(long long handle, int number) {
    Host *host = (Host *)(intptr_t)handle;
    if ((unsigned)number > 255 || !host->claimed[number]) return 0;
    if (host->claimed[number] != host->primary && !WinUsb_Free(host->claimed[number])) return 0;
    host->claimed[number] = NULL;
    return 1;
}

void btrcUSBHostClose(long long handle) {
    Host *host = (Host *)(intptr_t)handle;
    for (int n = 0; n < 256; ++n) if (host->claimed[n]) btrcUSBHostUnclaim(handle, n);
    WinUsb_Free(host->primary);
    CloseHandle(host->file);
    free(host);
}

static int failure(DWORD code) {
    switch (code) {
    case ERROR_SEM_TIMEOUT: case ERROR_TIMEOUT: return -ETIMEDOUT;
    case ERROR_DEVICE_NOT_CONNECTED: case ERROR_NO_SUCH_DEVICE: return -ENODEV;
    case ERROR_GEN_FAILURE: return -EPIPE;
    case ERROR_ACCESS_DENIED: return -EACCES;
    case ERROR_INVALID_PARAMETER: return -EINVAL;
    default: return -EIO;
    }
}

static int finish(Host *host, OVERLAPPED *ov, BOOL started, ULONG count, int timeout) {
    DWORD error = started ? ERROR_SUCCESS : GetLastError();
    if (error == ERROR_IO_PENDING) {
        DWORD wait = WaitForSingleObject(ov->hEvent, timeout ? (DWORD)timeout : INFINITE);
        if (wait != WAIT_OBJECT_0) {
            error = wait == WAIT_TIMEOUT ? ERROR_TIMEOUT : GetLastError();
            CancelIoEx(host->file, ov);
            /* Kernel I/O still owns ov and the caller's data until completion. */
            WinUsb_GetOverlappedResult(host->primary, ov, &count, TRUE);
        } else error = WinUsb_GetOverlappedResult(host->primary, ov, &count, TRUE) ? ERROR_SUCCESS : GetLastError();
    }
    CloseHandle(ov->hEvent);
    return error == ERROR_SUCCESS ? (int)count : failure(error);
}

int btrcUSBHostControl(long long handle, int type, int request, int value, int index, unsigned char *data, int length, int timeout) {
    Host *host = (Host *)(intptr_t)handle;
    WINUSB_INTERFACE_HANDLE target = host->primary;
    if ((type & 0x1f) == 1) {
        target = host->claimed[index & 255];
        if (!target) return -EACCES;
    }
    WINUSB_SETUP_PACKET setup = {.RequestType = type, .Request = request, .Value = value, .Index = index, .Length = length};
    OVERLAPPED ov = {.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL)};
    if (!ov.hEvent) return failure(GetLastError());
    ULONG count = 0;
    BOOL started = WinUsb_ControlTransfer(target, setup, data, (ULONG)length, &count, &ov);
    return finish(host, &ov, started, count, timeout);
}

int btrcUSBHostTransfer(long long handle, int endpoint, unsigned char *data, int length, int timeout) {
    Host *host = (Host *)(intptr_t)handle;
    for (int n = 0; n < 256; ++n) {
        WINUSB_INTERFACE_HANDLE target = host->claimed[n];
        USB_INTERFACE_DESCRIPTOR descriptor;
        if (!target || !WinUsb_QueryInterfaceSettings(target, 0, &descriptor)) continue;
        for (int i = 0; i < descriptor.bNumEndpoints; ++i) {
            WINUSB_PIPE_INFORMATION pipe;
            if (!WinUsb_QueryPipe(target, 0, (UCHAR)i, &pipe) || pipe.PipeId != endpoint) continue;
            if (pipe.PipeType != UsbdPipeTypeBulk && pipe.PipeType != UsbdPipeTypeInterrupt) return -EINVAL;
            ULONG count = 0;
            OVERLAPPED ov = {.hEvent = CreateEventW(NULL, TRUE, FALSE, NULL)};
            if (!ov.hEvent) return failure(GetLastError());
            BOOL started = endpoint & 0x80
                ? WinUsb_ReadPipe(target, pipe.PipeId, data, (ULONG)length, &count, &ov)
                : WinUsb_WritePipe(target, pipe.PipeId, data, (ULONG)length, &count, &ov);
            return finish(host, &ov, started, count, timeout);
        }
    }
    return -ENOENT;
}
