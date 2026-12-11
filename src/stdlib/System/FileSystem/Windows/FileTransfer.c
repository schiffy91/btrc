/* FileSystem.cloneFile and FileSystem.renameNoReplace for Windows: ReFS block
 * cloning with a streamed copy behind it, and MoveFileExW without
 * MOVEFILE_REPLACE_EXISTING. */
#include <windows.h>
#include <winioctl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../FileTransfer.h"

#ifndef FILE_SUPPORTS_BLOCK_REFCOUNTING
#define FILE_SUPPORTS_BLOCK_REFCOUNTING 0x08000000u
#endif
#ifndef FSCTL_DUPLICATE_EXTENTS_TO_FILE
#define FSCTL_DUPLICATE_EXTENTS_TO_FILE CTL_CODE(FILE_DEVICE_FILE_SYSTEM, 209, METHOD_BUFFERED, FILE_WRITE_DATA)
#endif
#ifndef FSCTL_GET_INTEGRITY_INFORMATION
#define FSCTL_GET_INTEGRITY_INFORMATION CTL_CODE(FILE_DEVICE_FILE_SYSTEM, 159, METHOD_BUFFERED, FILE_ANY_ACCESS)
#endif
#ifndef FSCTL_SET_INTEGRITY_INFORMATION
#define FSCTL_SET_INTEGRITY_INFORMATION CTL_CODE(FILE_DEVICE_FILE_SYSTEM, 160, METHOD_BUFFERED, FILE_READ_DATA | FILE_WRITE_DATA)
#endif

/* The layouts of DUPLICATE_EXTENTS_DATA and the integrity buffers, spelled
 * out because older MinGW headers lack them. */
typedef struct {
    HANDLE fileHandle;
    LARGE_INTEGER sourceFileOffset;
    LARGE_INTEGER targetFileOffset;
    LARGE_INTEGER byteCount;
} BtrcDuplicateExtents;

typedef struct {
    WORD checksumAlgorithm;
    WORD reserved;
    DWORD flags;
    DWORD checksumChunkSizeInBytes;
    DWORD clusterSizeInBytes;
} BtrcIntegrityGet;

typedef struct {
    WORD checksumAlgorithm;
    WORD reserved;
    DWORD flags;
} BtrcIntegritySet;

enum { BTRC_FILE_TRANSFER_CHUNK = 1048576, BTRC_FILE_TRANSFER_NAMES = 128 };

static void transferFail(char **message, const char *format, ...) {
    if (message == NULL) return;
    char text[1024];
    va_list arguments;
    va_start(arguments, format);
    int written = vsnprintf(text, sizeof(text), format, arguments);
    va_end(arguments);
    if (written < 0) text[0] = 0;
    size_t length = strlen(text);
    char *copy = (char *)malloc(length + 1u);
    if (copy != NULL) memcpy(copy, text, length + 1u);
    *message = copy;
}

static wchar_t *transferWide(const char *utf8) {
    int count = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, NULL, 0);
    if (count <= 0) return NULL;
    wchar_t *wide = (wchar_t *)malloc((size_t)count * sizeof(wchar_t));
    if (wide == NULL) return NULL;
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, wide, count) <= 0) {
        free(wide);
        return NULL;
    }
    for (int index = 0; index < count; index++) {
        if (wide[index] == L'/') wide[index] = L'\\';
    }
    return wide;
}

/* "<directory of destination>\.<leaf>.clone.<pid>.<attempt>", malloc'd. */
static wchar_t *transferCandidate(const wchar_t *destination, int attempt) {
    const wchar_t *leaf = destination;
    for (const wchar_t *cursor = destination; *cursor != 0; cursor++) {
        if (*cursor == L'\\' || *cursor == L':') leaf = cursor + 1;
    }
    size_t directory = (size_t)(leaf - destination);
    size_t capacity = wcslen(destination) + 64u;
    wchar_t *candidate = (wchar_t *)malloc(capacity * sizeof(wchar_t));
    if (candidate == NULL) return NULL;
    int written = _snwprintf(candidate, capacity, L"%.*ls.%ls.clone.%lu.%d", (int)directory, destination, leaf, (unsigned long)GetCurrentProcessId(), attempt);
    if (written < 0 || (size_t)written >= capacity) {
        free(candidate);
        return NULL;
    }
    return candidate;
}

/* Shares the source's clusters with the target. Both files must be on one
 * ReFS volume and agree on integrity streams; any refusal is a plain 0 and
 * the caller copies instead. */
static int transferDuplicateExtents(HANDLE source, HANDLE target, LONGLONG size) {
    DWORD flags = 0u;
    DWORD sourceSerial = 0u;
    DWORD targetSerial = 0u;
    if (!GetVolumeInformationByHandleW(source, NULL, 0u, &sourceSerial, NULL, &flags, NULL, 0u)) return 0;
    if ((flags & FILE_SUPPORTS_BLOCK_REFCOUNTING) == 0u) return 0;
    if (!GetVolumeInformationByHandleW(target, NULL, 0u, &targetSerial, NULL, NULL, NULL, 0u) || targetSerial != sourceSerial) return 0;

    DWORD returned = 0u;
    BtrcIntegrityGet integrity;
    memset(&integrity, 0, sizeof(integrity));
    if (!DeviceIoControl(source, FSCTL_GET_INTEGRITY_INFORMATION, NULL, 0u, &integrity, sizeof(integrity), &returned, NULL)) return 0;
    if (integrity.clusterSizeInBytes == 0u) return 0;
    BtrcIntegritySet wanted;
    wanted.checksumAlgorithm = integrity.checksumAlgorithm;
    wanted.reserved = 0;
    wanted.flags = integrity.flags;
    if (!DeviceIoControl(target, FSCTL_SET_INTEGRITY_INFORMATION, &wanted, sizeof(wanted), NULL, 0u, &returned, NULL)) return 0;

    BY_HANDLE_FILE_INFORMATION information;
    if (GetFileInformationByHandle(source, &information) && (information.dwFileAttributes & FILE_ATTRIBUTE_SPARSE_FILE) != 0u) {
        if (!DeviceIoControl(target, FSCTL_SET_SPARSE, NULL, 0u, NULL, 0u, &returned, NULL)) return 0;
    }
    LARGE_INTEGER end;
    end.QuadPart = size;
    if (!SetFilePointerEx(target, end, NULL, FILE_BEGIN) || !SetEndOfFile(target)) return 0;

    /* Each request covers whole clusters and stays under 4 GiB; the last one
     * is rounded up to a cluster, which the file system accepts at end of file. */
    LONGLONG cluster = (LONGLONG)integrity.clusterSizeInBytes;
    LONGLONG step = ((LONGLONG)1 << 30) - (((LONGLONG)1 << 30) % cluster);
    if (step <= 0) step = cluster;
    for (LONGLONG offset = 0; offset < size; offset += step) {
        LONGLONG count = size - offset < step ? size - offset : step;
        count = ((count + cluster - 1) / cluster) * cluster;
        BtrcDuplicateExtents request;
        request.fileHandle = source;
        request.sourceFileOffset.QuadPart = offset;
        request.targetFileOffset.QuadPart = offset;
        request.byteCount.QuadPart = count;
        if (!DeviceIoControl(target, FSCTL_DUPLICATE_EXTENTS_TO_FILE, &request, sizeof(request), NULL, 0u, &returned, NULL)) return 0;
    }
    return 1;
}

static int transferCopyBytes(HANDLE source, HANDLE target) {
    LARGE_INTEGER start;
    start.QuadPart = 0;
    if (!SetFilePointerEx(source, start, NULL, FILE_BEGIN) || !SetFilePointerEx(target, start, NULL, FILE_BEGIN) || !SetEndOfFile(target)) return 0;
    char *buffer = (char *)malloc((size_t)BTRC_FILE_TRANSFER_CHUNK);
    if (buffer == NULL) {
        SetLastError(ERROR_NOT_ENOUGH_MEMORY);
        return 0;
    }
    int ok = 1;
    for (;;) {
        DWORD got = 0u;
        if (!ReadFile(source, buffer, (DWORD)BTRC_FILE_TRANSFER_CHUNK, &got, NULL)) {
            ok = 0;
            break;
        }
        if (got == 0u) break;
        DWORD done = 0u;
        while (done < got) {
            DWORD put = 0u;
            if (!WriteFile(target, buffer + done, got - done, &put, NULL) || put == 0u) {
                ok = 0;
                break;
            }
            done += put;
        }
        if (!ok) break;
    }
    DWORD saved = GetLastError();
    free(buffer);
    SetLastError(saved);
    return ok;
}

int btrcFileClone(const char *source, const char *destination, int mode, char **message) {
    (void)mode;
    if (message != NULL) *message = NULL;
    if (source == NULL || destination == NULL || source[0] == 0 || destination[0] == 0) {
        transferFail(message, "a source and a destination path are required");
        return BTRC_FILE_CLONE_FAILED;
    }
    wchar_t *wideSource = transferWide(source);
    wchar_t *wideDestination = transferWide(destination);
    if (wideSource == NULL || wideDestination == NULL) {
        transferFail(message, "a path is not valid UTF-8");
        free(wideSource);
        free(wideDestination);
        return BTRC_FILE_CLONE_FAILED;
    }
    HANDLE sourceHandle = CreateFileW(wideSource, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_SEQUENTIAL_SCAN, NULL);
    free(wideSource);
    if (sourceHandle == INVALID_HANDLE_VALUE) {
        transferFail(message, "cannot open %s: Windows error %lu", source, (unsigned long)GetLastError());
        free(wideDestination);
        return BTRC_FILE_CLONE_FAILED;
    }
    BY_HANDLE_FILE_INFORMATION information;
    LARGE_INTEGER size;
    if (!GetFileInformationByHandle(sourceHandle, &information) || (information.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0u || GetFileType(sourceHandle) != FILE_TYPE_DISK || !GetFileSizeEx(sourceHandle, &size)) {
        transferFail(message, "%s is not a regular file", source);
        CloseHandle(sourceHandle);
        free(wideDestination);
        return BTRC_FILE_CLONE_FAILED;
    }

    wchar_t *candidate = NULL;
    HANDLE targetHandle = INVALID_HANDLE_VALUE;
    DWORD failure = ERROR_FILE_EXISTS;
    for (int attempt = 0; attempt < BTRC_FILE_TRANSFER_NAMES && targetHandle == INVALID_HANDLE_VALUE; attempt++) {
        free(candidate);
        candidate = transferCandidate(wideDestination, attempt);
        if (candidate == NULL) {
            failure = ERROR_NOT_ENOUGH_MEMORY;
            break;
        }
        targetHandle = CreateFileW(candidate, GENERIC_READ | GENERIC_WRITE | DELETE, 0u, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
        if (targetHandle == INVALID_HANDLE_VALUE) {
            failure = GetLastError();
            if (failure != ERROR_FILE_EXISTS && failure != ERROR_ALREADY_EXISTS) break;
        }
    }
    if (targetHandle == INVALID_HANDLE_VALUE) {
        transferFail(message, "cannot create a temporary file beside %s: Windows error %lu", destination, (unsigned long)failure);
        free(candidate);
        free(wideDestination);
        CloseHandle(sourceHandle);
        return BTRC_FILE_CLONE_FAILED;
    }

    int outcome = BTRC_FILE_CLONE_FAILED;
    int ok = 1;
    if (size.QuadPart > 0 && transferDuplicateExtents(sourceHandle, targetHandle, size.QuadPart)) {
        outcome = BTRC_FILE_CLONE_SHARED;
    } else if (transferCopyBytes(sourceHandle, targetHandle)) {
        outcome = BTRC_FILE_CLONE_COPIED;
    } else {
        transferFail(message, "cannot copy %s to %s: Windows error %lu", source, destination, (unsigned long)GetLastError());
        ok = 0;
    }
    if (ok && !FlushFileBuffers(targetHandle)) {
        transferFail(message, "cannot flush %s: Windows error %lu", destination, (unsigned long)GetLastError());
        ok = 0;
    }
    CloseHandle(targetHandle);
    CloseHandle(sourceHandle);
    if (ok && !MoveFileExW(candidate, wideDestination, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        transferFail(message, "cannot publish %s: Windows error %lu", destination, (unsigned long)GetLastError());
        ok = 0;
    }
    if (!ok) {
        (void)DeleteFileW(candidate);
        outcome = BTRC_FILE_CLONE_FAILED;
    }
    free(candidate);
    free(wideDestination);
    return outcome;
}

int btrcFileRenameExclusive(const char *source, const char *destination, char **message) {
    if (message != NULL) *message = NULL;
    if (source == NULL || destination == NULL || source[0] == 0 || destination[0] == 0) {
        transferFail(message, "a source and a destination path are required");
        return BTRC_FILE_RENAME_FAILED;
    }
    wchar_t *wideSource = transferWide(source);
    wchar_t *wideDestination = transferWide(destination);
    if (wideSource == NULL || wideDestination == NULL) {
        transferFail(message, "a path is not valid UTF-8");
        free(wideSource);
        free(wideDestination);
        return BTRC_FILE_RENAME_FAILED;
    }
    /* No MOVEFILE_REPLACE_EXISTING and no MOVEFILE_COPY_ALLOWED: the move is
     * one rename inside a volume, and it fails when the name is taken. */
    BOOL moved = MoveFileExW(wideSource, wideDestination, MOVEFILE_WRITE_THROUGH);
    DWORD failure = moved ? 0u : GetLastError();
    free(wideSource);
    free(wideDestination);
    if (moved) return BTRC_FILE_RENAME_DONE;
    if (failure == ERROR_ALREADY_EXISTS || failure == ERROR_FILE_EXISTS) return BTRC_FILE_RENAME_EXISTS;
    if (failure == ERROR_NOT_SAME_DEVICE) return BTRC_FILE_RENAME_CROSS_DEVICE;
    transferFail(message, "cannot rename %s to %s without replacing: Windows error %lu", source, destination, (unsigned long)failure);
    return BTRC_FILE_RENAME_FAILED;
}
