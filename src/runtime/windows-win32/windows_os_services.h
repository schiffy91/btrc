/* Windows OS service entry points compiled into windows_os.c.
 *
 * FileSystem/FileIdentity wrappers forward to windows_filesystem.h and
 * windows_file_identity.h; Platform, Locale, PipeProcess and BackgroundProcess
 * live here so every Win32 SDK include stays inside windows_os.c and emitted
 * user C remains SDK-free (docs/design/windows-os-services.md). */
#ifndef BTRC_WINDOWS_OS_SERVICES_H
#define BTRC_WINDOWS_OS_SERVICES_H

#if defined(_WIN32)
#include <ctype.h>
#include <direct.h>
#include <errno.h>
#include <sys/stat.h>
#include <wctype.h>
#include <winnls.h>

/* --- FileSystem and FileIdentity --- */

static int btrc_wos_errno_from_win32(DWORD error) {
    switch (error) {
        case ERROR_FILE_NOT_FOUND:
        case ERROR_PATH_NOT_FOUND:
        case ERROR_INVALID_DRIVE:
            return ENOENT;
        case ERROR_ACCESS_DENIED:
        case ERROR_SHARING_VIOLATION:
        case ERROR_LOCK_VIOLATION:
        case ERROR_WRITE_PROTECT:
            return EACCES;
        case ERROR_ALREADY_EXISTS:
        case ERROR_FILE_EXISTS:
            return EEXIST;
        case ERROR_DIRECTORY:
            return ENOTDIR;
        case ERROR_DIR_NOT_EMPTY:
            return ENOTEMPTY;
        case ERROR_NOT_ENOUGH_MEMORY:
        case ERROR_OUTOFMEMORY:
            return ENOMEM;
        default:
            return EINVAL;
    }
}

int __btrc_win_path_exists(const char *path) {
    if (path == NULL) return 0;
    wchar_t *wide = NULL;
    if (btrcWinLongPath(path, &wide) != 0 && btrcWinWide(path, &wide) != 0) return 0;
    DWORD attrs = GetFileAttributesW(wide);
    free(wide);
    return attrs != INVALID_FILE_ATTRIBUTES ? 1 : 0;
}

int __btrc_win_describe_stream(FILE *handle, long long *fields) {
    return btrcWinDescribeStream(handle, fields);
}

int __btrc_win_fs_check_private(void *handle, int require_protected) {
    return btrcWinCheckPrivate(handle, require_protected);
}

int __btrc_win_fs_chmod_path(const char *path, int mode) {
    if (path == NULL) {
        errno = EINVAL;
        return -1;
    }
    wchar_t *wide = NULL;
    int status = btrcWinLongPath(path, &wide);
    if (status != 0) {
        errno = status > 0 ? btrc_wos_errno_from_win32((DWORD)status) : EINVAL;
        return -1;
    }
    DWORD attrs = GetFileAttributesW(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        errno = btrc_wos_errno_from_win32(GetLastError());
        free(wide);
        return -1;
    }
    DWORD next = (mode & 0200) != 0
        ? (attrs & ~((DWORD)FILE_ATTRIBUTE_READONLY))
        : (attrs | (DWORD)FILE_ATTRIBUTE_READONLY);
    if (next != attrs && !SetFileAttributesW(wide, next)) {
        errno = btrc_wos_errno_from_win32(GetLastError());
        free(wide);
        return -1;
    }
    free(wide);
    return 0;
}

int __btrc_win_fs_close(void *handle) {
    return btrcWinClose(handle);
}

int __btrc_win_fs_create_symlink(const char *target, const char *link) {
    return btrcWinCreateSymlink(target, link);
}

int __btrc_win_fs_delete(void *handle, int ignore_read_only) {
    return btrcWinDelete(handle, ignore_read_only);
}

int __btrc_win_fs_describe_handle(void *handle, long long *fields) {
    return btrcWinDescribeHandle(handle, fields);
}

void __btrc_win_fs_directory_close(void *cursor) {
    btrcWinDirectoryClose(cursor);
}

int __btrc_win_fs_directory_next(void *cursor, char **name) {
    return btrcWinDirectoryNext(cursor, name);
}

void *__btrc_win_fs_directory_open(void *directory) {
    return btrcWinDirectoryOpen(directory);
}

int __btrc_win_fs_duplicate(void *handle, void **copy) {
    return btrcWinDuplicate(handle, copy);
}

int __btrc_win_fs_flush(void *handle) {
    return btrcWinFlush(handle);
}

/* MS-FSA 2.1.5.7, product note 80: on non-NTFS Windows file systems a
 * directory flush can return success without persisting the directory. */
int __btrc_win_fs_flush_directory(void *handle) {
    wchar_t filesystem[MAX_PATH + 1];
    if (!GetVolumeInformationByHandleW(handle, NULL, 0, NULL, NULL, NULL, filesystem, MAX_PATH + 1))
        return (int)GetLastError();
    if (CompareStringOrdinal(filesystem, -1, L"NTFS", -1, TRUE) != CSTR_EQUAL)
        return BTRC_WIN_STATUS_UNSUPPORTED;
    return btrcWinFlush(handle);
}

void __btrc_win_fs_free(void *pointer) {
    btrcWinFree(pointer);
}

int __btrc_win_fs_full_path(const char *path, char **full) {
    return btrcWinFullPath(path, full);
}

int __btrc_win_fs_known_folder(int which, char **path) {
    return btrcWinKnownFolder(which, path);
}

int __btrc_win_fs_lock(void *handle, int wait) {
    return btrcWinLock(handle, wait);
}

char *__btrc_win_fs_message(int code) {
    return btrcWinMessage(code);
}

int __btrc_win_fs_mkdir_path(const char *path, int mode) {
    (void)mode;
    if (path == NULL) {
        errno = EINVAL;
        return -1;
    }
    wchar_t *wide = NULL;
    int status = btrcWinLongPath(path, &wide);
    if (status != 0) {
        errno = status > 0 ? btrc_wos_errno_from_win32((DWORD)status) : EINVAL;
        return -1;
    }
    int ok = CreateDirectoryW(wide, NULL) ? 0 : -1;
    if (ok != 0) errno = btrc_wos_errno_from_win32(GetLastError());
    free(wide);
    return ok;
}

int __btrc_win_fs_open_at(void *parent, const char *name, int purpose, int disposition,
        int shape, void *descriptor, void **handle) {
    return btrcWinOpenAt(parent, name, purpose, disposition, shape, descriptor, handle);
}

int __btrc_win_fs_open_barrier(const char *path, void **handle) {
    BtrcWinFileOpen options = {
        FILE_WRITE_DATA | FILE_READ_ATTRIBUTES | READ_CONTROL | SYNCHRONIZE,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
        FILE_OPEN,
        BTRC_WIN_SHAPE_ANY,
        NULL
    };
    return btrcWinOpenPathOptions(path, &options, handle);
}

int __btrc_win_fs_open_path(const char *path, int purpose, int disposition,
        void *descriptor, void **handle) {
    return btrcWinOpenPath(path, purpose, disposition, descriptor, handle);
}

int __btrc_win_fs_open_root(const char *path, void **handle, int *consumed) {
    return btrcWinOpenRoot(path, handle, consumed);
}

int __btrc_win_fs_open_stage_at(void *parent, const char *name, int create,
        void *descriptor, void **handle) {
    ACCESS_MASK access = DELETE | FILE_READ_ATTRIBUTES | FILE_WRITE_ATTRIBUTES | READ_CONTROL | SYNCHRONIZE;
    if (create) access |= FILE_WRITE_DATA;
    BtrcWinFileOpen options = {
        access,
        FILE_SHARE_READ,
        create ? FILE_CREATE : FILE_OPEN,
        BTRC_WIN_SHAPE_FILE,
        descriptor
    };
    return btrcWinOpenAtOptions(parent, name, &options, handle, NULL);
}

int __btrc_win_fs_private_descriptor(int container, void **descriptor) {
    return btrcWinPrivateDescriptor(container, descriptor);
}

int __btrc_win_fs_process_id(void) {
    return btrcWinProcessId();
}

int __btrc_win_fs_read_at(void *handle, long long offset, char *buffer, int count, int *received) {
    return btrcWinReadAt(handle, offset, buffer, count, received);
}

int __btrc_win_fs_read_link(const char *path, char **target) {
    return btrcWinReadLink(path, target);
}

char *__btrc_win_fs_real_path_dup(const char *path) {
    if (path == NULL || path[0] == '\0') return NULL;
    void *handle = NULL;
    if (btrcWinOpenPath(path, BTRC_WIN_PURPOSE_INSPECT, 0, NULL, &handle) == 0) {
        char *final_path = NULL;
        int status = btrcWinFinalPath(handle, &final_path);
        btrcWinClose(handle);
        if (status == 0 && final_path != NULL) return final_path;
    }
    char *full = NULL;
    if (btrcWinFullPath(path, &full) == 0 && full != NULL) {
        wchar_t *wide = NULL;
        if (btrcWinLongPath(full, &wide) == 0) {
            DWORD attrs = GetFileAttributesW(wide);
            free(wide);
            if (attrs != INVALID_FILE_ATTRIBUTES) return full;
        }
        btrcWinFree(full);
    }
    return NULL;
}

static int btrc_wos_remove_recursive_at(void *parent_handle, const char *name) {
    void *child = NULL;
    int status = btrcWinOpenAt(parent_handle, name, BTRC_WIN_PURPOSE_REMOVE, 0, BTRC_WIN_SHAPE_ANY, NULL, &child);
    if (status == ERROR_FILE_NOT_FOUND || status == ERROR_PATH_NOT_FOUND) return 0;
    if (status != 0) return -1;
    long long fields[BTRC_WIN_FIELD_COUNT];
    memset(fields, 0, sizeof(fields));
    if (btrcWinDescribeHandle(child, fields) != 0) {
        btrcWinClose(child);
        return -1;
    }
    int result = 0;
    if (fields[BTRC_WIN_FIELD_KIND] == BTRC_WIN_KIND_DIRECTORY) {
        void *cursor = btrcWinDirectoryOpen(child);
        if (cursor == NULL) {
            btrcWinClose(child);
            return -1;
        }
        for (;;) {
            char *entry_name = NULL;
            int next_status = btrcWinDirectoryNext(cursor, &entry_name);
            if (next_status != 0) { result = -1; break; }
            if (entry_name == NULL) break;
            result = btrc_wos_remove_recursive_at(child, entry_name);
            btrcWinFree(entry_name);
            if (result != 0) break;
        }
        btrcWinDirectoryClose(cursor);
    }
    if (result == 0 && btrcWinDelete(child, 1) != 0) result = -1;
    btrcWinClose(child);
    return result;
}

int __btrc_win_fs_remove_recursive_path(const char *path) {
    if (path == NULL || path[0] == '\0') return -1;
    char *full = NULL;
    int status = btrcWinFullPath(path, &full);
    if (status != 0 || full == NULL) return -1;
    int root_len = btrcWinRootLength(full);
    if (root_len <= 0 || full[root_len] == '\0') {
        btrcWinFree(full);
        return -1;
    }
    void *current = NULL;
    int consumed = 0;
    status = btrcWinOpenRoot(full, &current, &consumed);
    if (status != 0) {
        btrcWinFree(full);
        return -1;
    }
    const char *cursor = full + consumed;
    while (*cursor != '\0') {
        while (*cursor == '\\' || *cursor == '/') cursor++;
        if (*cursor == '\0') break;
        const char *next = cursor;
        while (*next != '\0' && *next != '\\' && *next != '/') next++;
        const char *tail = next;
        while (*tail == '\\' || *tail == '/') tail++;
        size_t len = (size_t)(next - cursor);
        char *part = (char *)malloc(len + 1u);
        if (part == NULL) {
            btrcWinClose(current);
            btrcWinFree(full);
            return -1;
        }
        memcpy(part, cursor, len);
        part[len] = '\0';
        if (*tail == '\0') {
            int deleted = btrc_wos_remove_recursive_at(current, part);
            free(part);
            btrcWinClose(current);
            btrcWinFree(full);
            return deleted;
        }
        void *child = NULL;
        status = btrcWinOpenAt(current, part, BTRC_WIN_PURPOSE_LIST, 0, BTRC_WIN_SHAPE_DIRECTORY, NULL, &child);
        free(part);
        btrcWinClose(current);
        if (status != 0) {
            btrcWinFree(full);
            return (status == ERROR_FILE_NOT_FOUND || status == ERROR_PATH_NOT_FOUND) ? 0 : -1;
        }
        current = child;
        cursor = next;
    }
    btrcWinClose(current);
    btrcWinFree(full);
    return -1;
}

int __btrc_win_fs_rename_at(void *handle, void *directory, const char *name, int replace) {
    return btrcWinRenameAt(handle, directory, name, replace);
}

int __btrc_win_fs_rename_path(const char *source, const char *destination) {
    if (source == NULL || destination == NULL) return -1;
    wchar_t *wide_src = NULL;
    wchar_t *wide_dst = NULL;
    if (btrcWinLongPath(source, &wide_src) != 0) return -1;
    if (btrcWinLongPath(destination, &wide_dst) != 0) {
        free(wide_src);
        return -1;
    }
    int ok = MoveFileExW(wide_src, wide_dst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) ? 0 : -1;
    free(wide_src);
    free(wide_dst);
    return ok;
}

int __btrc_win_fs_reserve_temporary_directory(const char *template_path, char **path) {
    return btrcWinReserveTemporaryDirectory(template_path, path);
}

int __btrc_win_fs_root_length(const char *path) {
    return btrcWinRootLength(path);
}

int __btrc_win_fs_same_name(const char *left, const char *right) {
    return btrcWinSameName(left, right);
}

int __btrc_win_fs_stat_pair(const char *path, int *found_out, int *mode_out,
        long long *size_out, int *uid_out, int *gid_out, long long *mtime_out,
        int *err_out, int *link_found_out, int *link_mode_out, int *link_err_out) {
    int ok = 0;
    int stat_err = EINVAL;
    int stat_mode = 0;
    long long stat_size = 0LL;
    long long stat_mtime = 0LL;
    if (path != NULL) {
        wchar_t *wide = NULL;
        int path_status = btrcWinLongPath(path, &wide);
        if (path_status == 0 && wide != NULL) {
            HANDLE followed = CreateFileW(
                wide,
                FILE_READ_ATTRIBUTES,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                NULL,
                OPEN_EXISTING,
                FILE_FLAG_BACKUP_SEMANTICS,
                NULL);
            if (followed != INVALID_HANDLE_VALUE) {
                long long stat_fields[BTRC_WIN_FIELD_COUNT];
                memset(stat_fields, 0, sizeof(stat_fields));
                if (btrcWinDescribeHandle((void *)followed, stat_fields) == 0) {
                    ok = 1;
                    stat_err = 0;
                    stat_mode = (int)stat_fields[BTRC_WIN_FIELD_MODE];
                    stat_size = stat_fields[BTRC_WIN_FIELD_SIZE];
                    stat_mtime = stat_fields[BTRC_WIN_FIELD_MODIFIED_SECONDS];
                }
                CloseHandle(followed);
            } else {
                DWORD open_err = GetLastError();
                struct _stat64 st;
                errno = 0;
                if (_wstat64(wide, &st) == 0) {
                    ok = 1;
                    stat_err = 0;
                    stat_mode = (int)st.st_mode;
                    stat_size = (long long)st.st_size;
                    stat_mtime = (long long)st.st_mtime;
                } else {
                    stat_err = btrc_wos_errno_from_win32(open_err);
                }
            }
            free(wide);
        } else {
            struct _stat64 st;
            errno = 0;
            if (_stat64(path, &st) == 0) {
                ok = 1;
                stat_err = 0;
                stat_mode = (int)st.st_mode;
                stat_size = (long long)st.st_size;
                stat_mtime = (long long)st.st_mtime;
            } else {
                stat_err = path_status > 0
                    ? btrc_wos_errno_from_win32((DWORD)path_status)
                    : (errno != 0 ? errno : EINVAL);
            }
        }
    }
    *found_out = ok;
    *err_out = ok ? 0 : stat_err;
    *mode_out = ok ? stat_mode : 0;
    *size_out = ok ? stat_size : 0LL;
    *uid_out = 0;
    *gid_out = 0;
    *mtime_out = ok ? stat_mtime : 0LL;

    void *handle = NULL;
    int status = path == NULL ? BTRC_WIN_STATUS_INVALID
        : btrcWinOpenPath(path, BTRC_WIN_PURPOSE_INSPECT, 0, NULL, &handle);
    if (status != 0) {
        *link_found_out = 0;
        *link_mode_out = 0;
        *link_err_out = status > 0 ? btrc_wos_errno_from_win32((DWORD)status) : EINVAL;
        return ok;
    }
    long long fields[BTRC_WIN_FIELD_COUNT];
    memset(fields, 0, sizeof(fields));
    status = btrcWinDescribeHandle(handle, fields);
    btrcWinClose(handle);
    if (status != 0) {
        *link_found_out = 0;
        *link_mode_out = 0;
        *link_err_out = EINVAL;
        return ok;
    }
    *link_found_out = 1;
    *link_err_out = 0;
    *link_mode_out = (int)fields[BTRC_WIN_FIELD_MODE];
    if (fields[BTRC_WIN_FIELD_KIND] == BTRC_WIN_KIND_SYMLINK) {
        *mode_out = ok ? *mode_out : (int)fields[BTRC_WIN_FIELD_MODE];
    }
    return ok;
}

int __btrc_win_fs_temporary_root(char **path) {
    return btrcWinTemporaryRoot(path);
}

long long __btrc_win_fs_ticks(void) {
    return btrcWinTicks();
}

int __btrc_win_fs_unlink_path(const char *path) {
    if (path == NULL) {
        errno = EINVAL;
        return -1;
    }
    wchar_t *wide = NULL;
    int status = btrcWinLongPath(path, &wide);
    if (status != 0) {
        errno = status > 0 ? btrc_wos_errno_from_win32((DWORD)status) : EINVAL;
        return -1;
    }
    DWORD attrs = GetFileAttributesW(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        errno = btrc_wos_errno_from_win32(GetLastError());
        free(wide);
        return -1;
    }
    if ((attrs & FILE_ATTRIBUTE_DIRECTORY) != 0 && (attrs & FILE_ATTRIBUTE_REPARSE_POINT) == 0) {
        errno = EISDIR;
        free(wide);
        return -1;
    }
    BOOL removed = (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0
        ? RemoveDirectoryW(wide)
        : DeleteFileW(wide);
    if (!removed) {
        DWORD error = GetLastError();
        if (error == ERROR_ACCESS_DENIED && (attrs & FILE_ATTRIBUTE_READONLY) != 0) {
            SetFileAttributesW(wide, attrs & ~((DWORD)FILE_ATTRIBUTE_READONLY));
            removed = (attrs & FILE_ATTRIBUTE_DIRECTORY) != 0
                ? RemoveDirectoryW(wide)
                : DeleteFileW(wide);
            if (!removed) error = GetLastError();
        }
        if (!removed) errno = btrc_wos_errno_from_win32(error);
    }
    free(wide);
    return removed ? 0 : -1;
}

int __btrc_win_fs_unlock(void *handle) {
    return btrcWinUnlock(handle);
}

int __btrc_win_fs_valid_component(const char *name) {
    return btrcWinValidComponent(name);
}

int __btrc_win_fs_write_all(void *handle, const char *data, int count) {
    return btrcWinWriteAll(handle, data, count);
}

int __btrc_win_fs_write_temp_and_replace(const char *path, const char *candidate,
        const char *data, int total) {
    wchar_t *wide = NULL;
    if (btrcWinLongPath(candidate, &wide) != 0) return 0;
    HANDLE file = CreateFileW(
        wide, GENERIC_WRITE, 0, NULL, CREATE_NEW,
        FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    free(wide);
    if (file == INVALID_HANDLE_VALUE) return 0;
    void *handle = (void *)file;
    if (total > 0 && btrcWinWriteAll(handle, data, total) != 0) {
        btrcWinDelete(handle, 1);
        btrcWinClose(handle);
        return 0;
    }
    if (btrcWinFlush(handle) != 0) {
        btrcWinDelete(handle, 1);
        btrcWinClose(handle);
        return 0;
    }
    btrcWinClose(handle);
    if (__btrc_win_fs_rename_path(candidate, path) != 0) {
        __btrc_win_fs_unlink_path(candidate);
        return 0;
    }
    return 1;
}

/* --- Platform and Locale --- */

char *__btrc_win_hostname(void) {
    DWORD wide_len = 0;
    COMPUTER_NAME_FORMAT fmt = ComputerNameDnsHostname;
    (void)GetComputerNameExW(fmt, NULL, &wide_len);
    if (wide_len == 0) {
        fmt = ComputerNamePhysicalNetBIOS;
        (void)GetComputerNameExW(fmt, NULL, &wide_len);
        if (wide_len == 0) return NULL;
    }
    wchar_t *wide = (wchar_t *)malloc(((size_t)wide_len + 1u) * sizeof(wchar_t));
    if (wide == NULL) return NULL;
    DWORD cap = wide_len + 1u;
    if (!GetComputerNameExW(fmt, wide, &cap)) {
        if (fmt == ComputerNameDnsHostname) {
            fmt = ComputerNamePhysicalNetBIOS;
            wide_len = 0;
            (void)GetComputerNameExW(fmt, NULL, &wide_len);
            if (wide_len == 0) { free(wide); return NULL; }
            wchar_t *grown = (wchar_t *)realloc(wide, ((size_t)wide_len + 1u) * sizeof(wchar_t));
            if (grown == NULL) { free(wide); return NULL; }
            wide = grown;
            cap = wide_len + 1u;
            if (!GetComputerNameExW(fmt, wide, &cap)) { free(wide); return NULL; }
        } else {
            free(wide);
            return NULL;
        }
    }
    wide[cap] = L'\0';
    int utf8_len = WideCharToMultiByte(CP_UTF8, 0, wide, -1, NULL, 0, NULL, NULL);
    if (utf8_len <= 1) { free(wide); return NULL; }
    char *utf8 = (char *)malloc((size_t)utf8_len);
    if (utf8 == NULL) { free(wide); return NULL; }
    if (WideCharToMultiByte(CP_UTF8, 0, wide, -1, utf8, utf8_len, NULL, NULL) != utf8_len) {
        free(utf8);
        free(wide);
        return NULL;
    }
    free(wide);
    return utf8;
}

static wchar_t *btrc_wos_platform_to_wide(const char *utf8) {
    if (utf8 == NULL || utf8[0] == '\0') return NULL;
    int needed = MultiByteToWideChar(CP_UTF8, 0, utf8, -1, NULL, 0);
    if (needed <= 0) return NULL;
    wchar_t *wide = (wchar_t *)malloc((size_t)needed * sizeof(wchar_t));
    if (wide == NULL) return NULL;
    if (MultiByteToWideChar(CP_UTF8, 0, utf8, -1, wide, needed) <= 0) {
        free(wide);
        return NULL;
    }
    return wide;
}

int __btrc_win_cpu_count(void) {
    SYSTEM_INFO info;
    memset(&info, 0, sizeof(info));
    GetSystemInfo(&info);
    if (info.dwNumberOfProcessors > 0u && info.dwNumberOfProcessors <= (DWORD)INT_MAX) {
        return (int)info.dwNumberOfProcessors;
    }
    return 1;
}

unsigned long long __btrc_win_total_memory_bytes(void) {
    MEMORYSTATUSEX status;
    memset(&status, 0, sizeof(status));
    status.dwLength = (DWORD)sizeof(status);
    if (GlobalMemoryStatusEx(&status) != 0) {
        return (unsigned long long)status.ullTotalPhys;
    }
    return 0ULL;
}

int __btrc_win_desktop_open(const char *path, int reveal) {
    typedef HINSTANCE (WINAPI *BtrcShellExecuteWFn)(HWND, LPCWSTR, LPCWSTR, LPCWSTR, LPCWSTR, INT);
    typedef HRESULT (WINAPI *BtrcSHParseDisplayNameFn)(LPCWSTR, void *, void **, ULONG, ULONG *);
    typedef HRESULT (WINAPI *BtrcSHOpenFolderAndSelectItemsFn)(const void *, UINT, const void *const *, DWORD);
    typedef HRESULT (WINAPI *BtrcCoInitializeExFn)(LPVOID, DWORD);
    typedef void (WINAPI *BtrcCoUninitializeFn)(void);
    typedef void (WINAPI *BtrcCoTaskMemFreeFn)(LPVOID);

    wchar_t *wide = btrc_wos_platform_to_wide(path);
    if (wide == NULL) return 0;
    if (!reveal) {
        if (GetFileAttributesW(wide) == INVALID_FILE_ATTRIBUTES) {
            free(wide);
            return 0;
        }
        HMODULE shell = LoadLibraryW(L"shell32.dll");
        if (shell == NULL) {
            free(wide);
            return 0;
        }
        FARPROC sym = GetProcAddress(shell, "ShellExecuteW");
        int ok = 0;
        if (sym != NULL) {
            BtrcShellExecuteWFn shell_exec = NULL;
            memcpy(&shell_exec, &sym, sizeof(shell_exec));
            HINSTANCE res = shell_exec(NULL, L"open", wide, NULL, NULL, SW_SHOWNORMAL);
            ok = ((INT_PTR)res) > 32 ? 1 : 0;
        }
        FreeLibrary(shell);
        free(wide);
        return ok;
    }

    DWORD full_len = GetFullPathNameW(wide, 0, NULL, NULL);
    if (full_len == 0u) {
        free(wide);
        return 0;
    }
    wchar_t *full = (wchar_t *)malloc(((size_t)full_len + 1u) * sizeof(wchar_t));
    if (full == NULL) {
        free(wide);
        return 0;
    }
    if (GetFullPathNameW(wide, full_len + 1u, full, NULL) == 0u
            || GetFileAttributesW(full) == INVALID_FILE_ATTRIBUTES) {
        free(full);
        free(wide);
        return 0;
    }
    free(wide);

    HMODULE ole = LoadLibraryW(L"ole32.dll");
    HMODULE shell = LoadLibraryW(L"shell32.dll");
    if (ole == NULL || shell == NULL) {
        if (shell != NULL) FreeLibrary(shell);
        if (ole != NULL) FreeLibrary(ole);
        free(full);
        return 0;
    }

    FARPROC co_init_sym = GetProcAddress(ole, "CoInitializeEx");
    FARPROC co_uninit_sym = GetProcAddress(ole, "CoUninitialize");
    FARPROC co_free_sym = GetProcAddress(ole, "CoTaskMemFree");
    FARPROC parse_sym = GetProcAddress(shell, "SHParseDisplayName");
    FARPROC select_sym = GetProcAddress(shell, "SHOpenFolderAndSelectItems");

    int ok = 0;
    if (co_init_sym != NULL && co_uninit_sym != NULL && co_free_sym != NULL
            && parse_sym != NULL && select_sym != NULL) {
        BtrcCoInitializeExFn co_init_fn = NULL;
        BtrcCoUninitializeFn co_uninit_fn = NULL;
        BtrcCoTaskMemFreeFn co_free_fn = NULL;
        BtrcSHParseDisplayNameFn parse_fn = NULL;
        BtrcSHOpenFolderAndSelectItemsFn select_fn = NULL;
        memcpy(&co_init_fn, &co_init_sym, sizeof(co_init_fn));
        memcpy(&co_uninit_fn, &co_uninit_sym, sizeof(co_uninit_fn));
        memcpy(&co_free_fn, &co_free_sym, sizeof(co_free_fn));
        memcpy(&parse_fn, &parse_sym, sizeof(parse_fn));
        memcpy(&select_fn, &select_sym, sizeof(select_fn));

        HRESULT com_hr = co_init_fn(NULL, 0x2u | 0x4u);
        int need_uninit = SUCCEEDED(com_hr) ? 1 : 0;
        void *pidl = NULL;
        if (SUCCEEDED(parse_fn(full, NULL, &pidl, 0ul, NULL)) && pidl != NULL) {
            ok = SUCCEEDED(select_fn(pidl, 0u, NULL, 0ul)) ? 1 : 0;
            co_free_fn(pidl);
        }
        if (need_uninit) co_uninit_fn();
    }

    FreeLibrary(shell);
    FreeLibrary(ole);
    free(full);
    return ok;
}

size_t __btrc_win_preferred_languages(char *buf, size_t cap) {
    if (buf == NULL || cap == 0u) return 0u;
    buf[0] = '\0';
    ULONG num_langs = 0;
    ULONG wlen = 0;
    if (GetUserPreferredUILanguages(MUI_LANGUAGE_NAME, &num_langs, NULL, &wlen) && wlen > 1 && wlen < 4096) {
        WCHAR wbuf[4096];
        if (GetUserPreferredUILanguages(MUI_LANGUAGE_NAME, &num_langs, wbuf, &wlen)) {
            size_t used = 0u;
            const WCHAR *p = wbuf;
            while (*p != 0) {
                char utf8[128];
                int conv = WideCharToMultiByte(CP_UTF8, 0, p, -1, utf8, (int)sizeof(utf8), NULL, NULL);
                if (conv > 1) {
                    size_t tlen = (size_t)(conv - 1);
                    size_t need = tlen + (used > 0u ? 1u : 0u);
                    if (used + need + 1u > cap) break;
                    if (used > 0u) buf[used++] = '\n';
                    memcpy(buf + used, utf8, tlen);
                    used += tlen;
                    buf[used] = '\0';
                }
                while (*p != 0) p++;
                p++;
            }
            if (used > 0u) return used;
        }
    }
    WCHAR def_name[LOCALE_NAME_MAX_LENGTH];
    if (GetUserDefaultLocaleName(def_name, LOCALE_NAME_MAX_LENGTH) > 0) {
        int conv = WideCharToMultiByte(CP_UTF8, 0, def_name, -1, buf, (int)cap, NULL, NULL);
        if (conv > 1) return (size_t)(conv - 1);
    }
    return 0u;
}

/* --- Executable resolution, PipeProcess, and BackgroundProcess --- */

static wchar_t *btrc_wos_proc_utf8_to_wide(const char *utf8) {
    if (utf8 == NULL) return NULL;
    int needed = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, NULL, 0);
    if (needed <= 0) return NULL;
    wchar_t *wide = (wchar_t *)malloc((size_t)needed * sizeof(wchar_t));
    if (wide == NULL) return NULL;
    if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, wide, needed) != needed) {
        free(wide);
        return NULL;
    }
    return wide;
}

static char *btrc_wos_proc_wide_to_utf8(const wchar_t *wide) {
    if (wide == NULL) return NULL;
    int needed = WideCharToMultiByte(CP_UTF8, 0, wide, -1, NULL, 0, NULL, NULL);
    if (needed <= 0) return NULL;
    char *utf8 = (char *)malloc((size_t)needed);
    if (utf8 == NULL) return NULL;
    if (WideCharToMultiByte(CP_UTF8, 0, wide, -1, utf8, needed, NULL, NULL) != needed) {
        free(utf8);
        return NULL;
    }
    return utf8;
}

static int btrc_wos_proc_wide_eq_i(const wchar_t *a, size_t a_len, const wchar_t *b, size_t b_len) {
    if (a_len != b_len) return 0;
    for (size_t i = 0; i < a_len; i++) {
        if (towlower((wint_t)a[i]) != towlower((wint_t)b[i])) return 0;
    }
    return 1;
}

static int btrc_wos_proc_wide_cmp_i(const wchar_t *a, const wchar_t *b) {
    while (*a != 0 && *b != 0) {
        wint_t ca = towlower((wint_t)*a);
        wint_t cb = towlower((wint_t)*b);
        if (ca != cb) return ca < cb ? -1 : 1;
        a++;
        b++;
    }
    return *a == *b ? 0 : (*a == 0 ? -1 : 1);
}

static int btrc_wos_proc_env_cmp(const void *lhs, const void *rhs) {
    const wchar_t *a = *(const wchar_t *const *)lhs;
    const wchar_t *b = *(const wchar_t *const *)rhs;
    return btrc_wos_proc_wide_cmp_i(a, b);
}

static size_t btrc_wos_proc_env_name_len(const wchar_t *entry) {
    const wchar_t *eq = wcschr(entry, L'=');
    if (eq == entry && entry[0] == L'=') eq = wcschr(entry + 1, L'=');
    return eq != NULL ? (size_t)(eq - entry) : wcslen(entry);
}

static int btrc_wos_proc_file_exists_not_dir(const wchar_t *path) {
    DWORD attr = GetFileAttributesW(path);
    return attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

static wchar_t *btrc_wos_proc_dup_wide(const wchar_t *s) {
    size_t n = wcslen(s);
    wchar_t *copy = (wchar_t *)malloc((n + 1u) * sizeof(wchar_t));
    if (copy != NULL) memcpy(copy, s, (n + 1u) * sizeof(wchar_t));
    return copy;
}

static wchar_t *btrc_wos_proc_build_env_block(
        char **env_overrides, int env_count, char **env_unsets, int unset_count,
        wchar_t **out_path, wchar_t **out_pathext) {
    if (out_path != NULL) *out_path = NULL;
    if (out_pathext != NULL) *out_pathext = NULL;

    wchar_t **unsets_w = NULL;
    if (unset_count > 0 && env_unsets != NULL) {
        unsets_w = (wchar_t **)calloc((size_t)unset_count, sizeof(wchar_t *));
        if (unsets_w == NULL) return NULL;
        for (int i = 0; i < unset_count; i++) {
            unsets_w[i] = btrc_wos_proc_utf8_to_wide(env_unsets[i]);
            if (unsets_w[i] == NULL) {
                for (int j = 0; j < i; j++) free(unsets_w[j]);
                free(unsets_w);
                return NULL;
            }
        }
    }

    wchar_t **overrides_w = NULL;
    if (env_count > 0 && env_overrides != NULL) {
        overrides_w = (wchar_t **)calloc((size_t)env_count, sizeof(wchar_t *));
        if (overrides_w == NULL) {
            for (int j = 0; j < unset_count; j++) free(unsets_w[j]);
            free(unsets_w);
            return NULL;
        }
        for (int i = 0; i < env_count; i++) {
            overrides_w[i] = btrc_wos_proc_utf8_to_wide(env_overrides[i]);
            if (overrides_w[i] == NULL) {
                for (int j = 0; j < i; j++) free(overrides_w[j]);
                free(overrides_w);
                for (int j = 0; j < unset_count; j++) free(unsets_w[j]);
                free(unsets_w);
                return NULL;
            }
        }
    }

    size_t cap = 64u;
    size_t count = 0u;
    wchar_t **entries = (wchar_t **)calloc(cap, sizeof(wchar_t *));
    if (entries == NULL) {
        for (int j = 0; j < env_count; j++) free(overrides_w[j]);
        free(overrides_w);
        for (int j = 0; j < unset_count; j++) free(unsets_w[j]);
        free(unsets_w);
        return NULL;
    }

    LPWCH raw_env = GetEnvironmentStringsW();
    if (raw_env != NULL) {
        const wchar_t *p = raw_env;
        while (*p != 0) {
            size_t len = wcslen(p);
            size_t name_len = btrc_wos_proc_env_name_len(p);
            int drop = 0;
            for (int i = 0; i < unset_count; i++) {
                if (btrc_wos_proc_wide_eq_i(p, name_len, unsets_w[i], wcslen(unsets_w[i]))) { drop = 1; break; }
            }
            if (!drop) {
                for (int i = 0; i < env_count; i++) {
                    if (btrc_wos_proc_wide_eq_i(p, name_len, overrides_w[i], btrc_wos_proc_env_name_len(overrides_w[i]))) { drop = 1; break; }
                }
            }
            if (!drop) {
                if (count == cap) {
                    cap *= 2u;
                    wchar_t **grown = (wchar_t **)realloc(entries, cap * sizeof(wchar_t *));
                    if (grown == NULL) break;
                    entries = grown;
                }
                wchar_t *dup = btrc_wos_proc_dup_wide(p);
                if (dup != NULL) entries[count++] = dup;
            }
            p += len + 1u;
        }
        FreeEnvironmentStringsW(raw_env);
    }

    for (int i = 0; i < env_count; i++) {
        if (count == cap) {
            cap *= 2u;
            wchar_t **grown = (wchar_t **)realloc(entries, cap * sizeof(wchar_t *));
            if (grown == NULL) break;
            entries = grown;
        }
        entries[count++] = overrides_w[i];
        overrides_w[i] = NULL;
    }
    free(overrides_w);
    for (int i = 0; i < unset_count; i++) free(unsets_w[i]);
    free(unsets_w);

    if (count > 1u) qsort(entries, count, sizeof(wchar_t *), btrc_wos_proc_env_cmp);

    size_t total_units = 2u;
    for (size_t i = 0; i < count; i++) {
        total_units += wcslen(entries[i]) + 1u;
        size_t name_len = btrc_wos_proc_env_name_len(entries[i]);
        if (out_path != NULL && *out_path == NULL && btrc_wos_proc_wide_eq_i(entries[i], name_len, L"PATH", 4u)) {
            const wchar_t *eq = wcschr(entries[i], L'=');
            if (eq != NULL) *out_path = btrc_wos_proc_dup_wide(eq + 1);
        }
        if (out_pathext != NULL && *out_pathext == NULL && btrc_wos_proc_wide_eq_i(entries[i], name_len, L"PATHEXT", 7u)) {
            const wchar_t *eq = wcschr(entries[i], L'=');
            if (eq != NULL) *out_pathext = btrc_wos_proc_dup_wide(eq + 1);
        }
    }

    wchar_t *block = (wchar_t *)calloc(total_units, sizeof(wchar_t));
    if (block != NULL) {
        size_t pos = 0u;
        for (size_t i = 0; i < count; i++) {
            size_t len = wcslen(entries[i]);
            memcpy(block + pos, entries[i], (len + 1u) * sizeof(wchar_t));
            pos += len + 1u;
        }
        block[pos] = 0;
    }
    for (size_t i = 0; i < count; i++) free(entries[i]);
    free(entries);
    return block;
}

static wchar_t *btrc_wos_proc_try_extensions(const wchar_t *candidate, const wchar_t *path_ext) {
    if (btrc_wos_proc_file_exists_not_dir(candidate)) {
        DWORD full_len = GetFullPathNameW(candidate, 0, NULL, NULL);
        if (full_len > 0) {
            wchar_t *full = (wchar_t *)malloc((size_t)full_len * sizeof(wchar_t));
            if (full != NULL && GetFullPathNameW(candidate, full_len, full, NULL) > 0) return full;
            free(full);
        }
        return btrc_wos_proc_dup_wide(candidate);
    }
    const wchar_t *exts = (path_ext != NULL && path_ext[0] != 0) ? path_ext : L".COM;.EXE;.BAT;.CMD";
    size_t base_len = wcslen(candidate);
    const wchar_t *p = exts;
    while (*p != 0) {
        while (*p == L';') p++;
        if (*p == 0) break;
        const wchar_t *end = wcschr(p, L';');
        size_t ext_len = end != NULL ? (size_t)(end - p) : wcslen(p);
        if (ext_len > 0) {
            wchar_t *joined = (wchar_t *)malloc((base_len + ext_len + 1u) * sizeof(wchar_t));
            if (joined != NULL) {
                memcpy(joined, candidate, base_len * sizeof(wchar_t));
                memcpy(joined + base_len, p, ext_len * sizeof(wchar_t));
                joined[base_len + ext_len] = 0;
                if (btrc_wos_proc_file_exists_not_dir(joined)) {
                    DWORD full_len = GetFullPathNameW(joined, 0, NULL, NULL);
                    if (full_len > 0) {
                        wchar_t *full = (wchar_t *)malloc((size_t)full_len * sizeof(wchar_t));
                        if (full != NULL && GetFullPathNameW(joined, full_len, full, NULL) > 0) {
                            free(joined);
                            return full;
                        }
                        free(full);
                    }
                    return joined;
                }
                free(joined);
            }
        }
        if (end == NULL) break;
        p = end + 1;
    }
    return NULL;
}

static wchar_t *btrc_wos_proc_find_executable_wide(
        const char *executable, const char *cwd,
        char **env_overrides, int env_count, char **env_unsets, int unset_count) {
    if (executable == NULL || executable[0] == '\0') return NULL;
    wchar_t *exe_w = btrc_wos_proc_utf8_to_wide(executable);
    if (exe_w == NULL) return NULL;

    wchar_t *path_w = NULL;
    wchar_t *pathext_w = NULL;
    wchar_t *block = btrc_wos_proc_build_env_block(env_overrides, env_count, env_unsets, unset_count, &path_w, &pathext_w);
    free(block);

    int has_sep = (wcschr(exe_w, L'/') != NULL || wcschr(exe_w, L'\\') != NULL || wcschr(exe_w, L':') != NULL);
    wchar_t *found = NULL;

    if (has_sep) {
        int is_abs = (exe_w[0] == L'\\' || exe_w[0] == L'/' || (exe_w[0] != 0 && exe_w[1] == L':'));
        if (!is_abs && cwd != NULL && cwd[0] != '\0') {
            wchar_t *cwd_w = btrc_wos_proc_utf8_to_wide(cwd);
            if (cwd_w != NULL) {
                size_t cl = wcslen(cwd_w);
                size_t el = wcslen(exe_w);
                wchar_t *joined = (wchar_t *)malloc((cl + 1u + el + 1u) * sizeof(wchar_t));
                if (joined != NULL) {
                    memcpy(joined, cwd_w, cl * sizeof(wchar_t));
                    size_t pos = cl;
                    if (pos > 0 && joined[pos - 1] != L'\\' && joined[pos - 1] != L'/') joined[pos++] = L'\\';
                    memcpy(joined + pos, exe_w, (el + 1u) * sizeof(wchar_t));
                    found = btrc_wos_proc_try_extensions(joined, pathext_w);
                    free(joined);
                }
                free(cwd_w);
            }
        } else {
            found = btrc_wos_proc_try_extensions(exe_w, pathext_w);
        }
    } else if (path_w != NULL && path_w[0] != 0) {
        size_t exe_len = wcslen(exe_w);
        const wchar_t *p = path_w;
        while (*p != 0 && found == NULL) {
            while (*p == L';') p++;
            if (*p == 0) break;
            const wchar_t *end = wcschr(p, L';');
            size_t dir_len = end != NULL ? (size_t)(end - p) : wcslen(p);
            if (dir_len > 0) {
                if (dir_len >= 2u && p[0] == L'"' && p[dir_len - 1] == L'"') {
                    p++;
                    dir_len -= 2u;
                }
                if (dir_len > 0) {
                    wchar_t *cand = (wchar_t *)malloc((dir_len + 1u + exe_len + 1u) * sizeof(wchar_t));
                    if (cand != NULL) {
                        memcpy(cand, p, dir_len * sizeof(wchar_t));
                        size_t pos = dir_len;
                        if (cand[pos - 1] != L'\\' && cand[pos - 1] != L'/') cand[pos++] = L'\\';
                        memcpy(cand + pos, exe_w, (exe_len + 1u) * sizeof(wchar_t));
                        found = btrc_wos_proc_try_extensions(cand, pathext_w);
                        free(cand);
                    }
                }
            }
            if (end == NULL) break;
            p = end + 1;
        }
    }

    free(exe_w);
    free(path_w);
    free(pathext_w);
    return found;
}

char *__btrc_win_find_executable(const char *executable, const char *cwd,
        char **env_overrides, int env_count, char **env_unsets, int unset_count) {
    wchar_t *found = btrc_wos_proc_find_executable_wide(
        executable, cwd, env_overrides, env_count, env_unsets, unset_count);
    if (found == NULL) return NULL;
    char *utf8 = btrc_wos_proc_wide_to_utf8(found);
    free(found);
    return utf8;
}

static int btrc_wos_proc_append_quoted_arg(wchar_t **buf, size_t *len, size_t *cap, const wchar_t *arg) {
    size_t arg_len = wcslen(arg);
    int needs_quotes = (arg_len == 0u);
    for (size_t i = 0; i < arg_len; i++) {
        if (arg[i] == L' ' || arg[i] == L'\t' || arg[i] == L'"') { needs_quotes = 1; break; }
    }
    size_t worst = *len + arg_len * 2u + 4u;
    if (worst > *cap) {
        size_t next_cap = (*cap > 0u ? *cap : 256u);
        while (next_cap < worst) next_cap *= 2u;
        wchar_t *grown = (wchar_t *)realloc(*buf, next_cap * sizeof(wchar_t));
        if (grown == NULL) return 0;
        *buf = grown;
        *cap = next_cap;
    }
    if (*len > 0u) (*buf)[(*len)++] = L' ';
    if (!needs_quotes) {
        memcpy(*buf + *len, arg, arg_len * sizeof(wchar_t));
        *len += arg_len;
        (*buf)[*len] = 0;
        return 1;
    }
    (*buf)[(*len)++] = L'"';
    size_t backslashes = 0u;
    for (size_t i = 0; i < arg_len; i++) {
        if (arg[i] == L'\\') {
            backslashes++;
        } else if (arg[i] == L'"') {
            for (size_t b = 0; b < backslashes * 2u + 1u; b++) (*buf)[(*len)++] = L'\\';
            (*buf)[(*len)++] = L'"';
            backslashes = 0u;
        } else {
            for (size_t b = 0; b < backslashes; b++) (*buf)[(*len)++] = L'\\';
            backslashes = 0u;
            (*buf)[(*len)++] = arg[i];
        }
    }
    for (size_t b = 0; b < backslashes * 2u; b++) (*buf)[(*len)++] = L'\\';
    (*buf)[(*len)++] = L'"';
    (*buf)[*len] = 0;
    return 1;
}

static wchar_t *btrc_wos_proc_build_cmdline(char **argv, int argc) {
    wchar_t *buf = NULL;
    size_t len = 0u;
    size_t cap = 0u;
    for (int i = 0; i < argc; i++) {
        wchar_t *arg_w = btrc_wos_proc_utf8_to_wide(argv[i] != NULL ? argv[i] : "");
        if (arg_w == NULL || !btrc_wos_proc_append_quoted_arg(&buf, &len, &cap, arg_w)) {
            free(arg_w);
            free(buf);
            return NULL;
        }
        free(arg_w);
    }
    return buf != NULL ? buf : btrc_wos_proc_dup_wide(L"");
}

static HANDLE btrc_wos_proc_create_kill_job(void) {
    HANDLE job = CreateJobObjectW(NULL, NULL);
    if (job == NULL) return NULL;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION info;
    memset(&info, 0, sizeof(info));
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!SetInformationJobObject(job, JobObjectExtendedLimitInformation, &info, sizeof(info))) {
        CloseHandle(job);
        return NULL;
    }
    return job;
}

static HANDLE btrc_wos_proc_open_nul(int for_write) {
    SECURITY_ATTRIBUTES sa;
    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;
    return CreateFileW(
        L"NUL",
        for_write ? GENERIC_WRITE : GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        &sa, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
}

typedef struct {
    HANDLE process;
    HANDLE job;
    HANDLE stdin_write;
    HANDLE stdout_read;
    DWORD pid;
    int waited;
    int exit_code;
    unsigned char read_buf[65536];
    int read_len;
} btrc_wos_pipe_session;

void *__btrc_win_pipe_open(const char *executable, char **argv, int argc,
        const char *error_log, const char *cwd, char **env_overrides, int env_count,
        char **env_unsets, int unset_count, int *error_code_out) {
    if (error_code_out != NULL) *error_code_out = 0;
    wchar_t *app_path = btrc_wos_proc_find_executable_wide(
        executable, cwd, env_overrides, env_count, env_unsets, unset_count);
    if (app_path == NULL) {
        if (error_code_out != NULL) *error_code_out = 1;
        return NULL;
    }
    wchar_t *cmd_line = btrc_wos_proc_build_cmdline(argv, argc);
    wchar_t *env_block = btrc_wos_proc_build_env_block(env_overrides, env_count, env_unsets, unset_count, NULL, NULL);
    wchar_t *cwd_w = (cwd != NULL && cwd[0] != '\0') ? btrc_wos_proc_utf8_to_wide(cwd) : NULL;
    if (cmd_line == NULL || env_block == NULL || (cwd != NULL && cwd[0] != '\0' && cwd_w == NULL)) {
        free(app_path); free(cmd_line); free(env_block); free(cwd_w);
        if (error_code_out != NULL) *error_code_out = 3;
        return NULL;
    }

    SECURITY_ATTRIBUTES sa;
    memset(&sa, 0, sizeof(sa));
    sa.nLength = sizeof(sa);
    sa.bInheritHandle = TRUE;

    HANDLE in_read = NULL, in_write = NULL, out_read = NULL, out_write = NULL, err_handle = NULL;
    int owns_err = 0;

    if (!CreatePipe(&in_read, &in_write, &sa, 0) || !SetHandleInformation(in_write, HANDLE_FLAG_INHERIT, 0)) {
        if (in_read) CloseHandle(in_read);
        if (in_write) CloseHandle(in_write);
        free(app_path); free(cmd_line); free(env_block); free(cwd_w);
        if (error_code_out != NULL) *error_code_out = 3;
        return NULL;
    }
    if (!CreatePipe(&out_read, &out_write, &sa, 0) || !SetHandleInformation(out_read, HANDLE_FLAG_INHERIT, 0)) {
        CloseHandle(in_read); CloseHandle(in_write);
        if (out_read) CloseHandle(out_read);
        if (out_write) CloseHandle(out_write);
        free(app_path); free(cmd_line); free(env_block); free(cwd_w);
        if (error_code_out != NULL) *error_code_out = 3;
        return NULL;
    }
    if (error_log != NULL && error_log[0] != '\0') {
        wchar_t *err_w = btrc_wos_proc_utf8_to_wide(error_log);
        if (err_w != NULL) {
            err_handle = CreateFileW(err_w, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, &sa, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
            free(err_w);
        }
        if (err_handle == NULL || err_handle == INVALID_HANDLE_VALUE) {
            CloseHandle(in_read); CloseHandle(in_write); CloseHandle(out_read); CloseHandle(out_write);
            free(app_path); free(cmd_line); free(env_block); free(cwd_w);
            if (error_code_out != NULL) *error_code_out = 2;
            return NULL;
        }
        owns_err = 1;
    } else {
        HANDLE std_err = GetStdHandle(STD_ERROR_HANDLE);
        if (std_err != NULL && std_err != INVALID_HANDLE_VALUE) {
            if (DuplicateHandle(GetCurrentProcess(), std_err, GetCurrentProcess(), &err_handle, 0, TRUE, DUPLICATE_SAME_ACCESS))
                owns_err = 1;
        }
        if (err_handle == NULL) {
            err_handle = btrc_wos_proc_open_nul(1);
            owns_err = (err_handle != NULL && err_handle != INVALID_HANDLE_VALUE);
        }
    }

    HANDLE inherit_list[3];
    DWORD inherit_count = 0;
    inherit_list[inherit_count++] = in_read;
    inherit_list[inherit_count++] = out_write;
    if (err_handle != NULL && err_handle != INVALID_HANDLE_VALUE) inherit_list[inherit_count++] = err_handle;

    SIZE_T attr_size = 0;
    InitializeProcThreadAttributeList(NULL, 1, 0, &attr_size);
    LPPROC_THREAD_ATTRIBUTE_LIST attr_list = (LPPROC_THREAD_ATTRIBUTE_LIST)malloc(attr_size);
    int attr_ready = attr_list != NULL
        && InitializeProcThreadAttributeList(attr_list, 1, 0, &attr_size)
        && UpdateProcThreadAttribute(attr_list, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, inherit_list, inherit_count * sizeof(HANDLE), NULL, NULL);

    STARTUPINFOEXW si;
    memset(&si, 0, sizeof(si));
    si.StartupInfo.cb = attr_ready ? (DWORD)sizeof(STARTUPINFOEXW) : (DWORD)sizeof(STARTUPINFOW);
    si.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    si.StartupInfo.hStdInput = in_read;
    si.StartupInfo.hStdOutput = out_write;
    si.StartupInfo.hStdError = err_handle;
    if (attr_ready) si.lpAttributeList = attr_list;

    PROCESS_INFORMATION pi;
    memset(&pi, 0, sizeof(pi));
    DWORD create_flags = CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP;
    if (attr_ready) create_flags |= EXTENDED_STARTUPINFO_PRESENT;

    BOOL ok = CreateProcessW(app_path, cmd_line, NULL, NULL, TRUE, create_flags, env_block, cwd_w, &si.StartupInfo, &pi);

    if (attr_ready) DeleteProcThreadAttributeList(attr_list);
    free(attr_list);
    CloseHandle(in_read);
    CloseHandle(out_write);
    if (owns_err && err_handle != NULL && err_handle != INVALID_HANDLE_VALUE) CloseHandle(err_handle);
    free(app_path); free(cmd_line); free(env_block); free(cwd_w);

    if (!ok) {
        CloseHandle(in_write);
        CloseHandle(out_read);
        if (error_code_out != NULL) *error_code_out = 4;
        return NULL;
    }

    HANDLE job = btrc_wos_proc_create_kill_job();
    if (job != NULL && !AssignProcessToJobObject(job, pi.hProcess)) {
        CloseHandle(job);
        job = NULL;
    }
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);

    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)calloc(1, sizeof(*session));
    if (session == NULL) {
        if (job != NULL) { TerminateJobObject(job, 137); CloseHandle(job); }
        TerminateProcess(pi.hProcess, 137);
        CloseHandle(pi.hProcess);
        CloseHandle(in_write);
        CloseHandle(out_read);
        if (error_code_out != NULL) *error_code_out = 3;
        return NULL;
    }
    session->process = pi.hProcess;
    session->job = job;
    session->stdin_write = in_write;
    session->stdout_read = out_read;
    session->pid = pi.dwProcessId;
    return session;
}

int __btrc_win_pipe_pid(void *raw) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session == NULL || session->process == NULL || session->waited) return -1;
    return (int)session->pid;
}

int __btrc_win_pipe_write(void *raw, const char *data, int length) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session == NULL || session->stdin_write == NULL) return -2;
    if (data == NULL || length <= 0) return 0;
    int offset = 0;
    while (offset < length) {
        DWORD written = 0;
        if (!WriteFile(session->stdin_write, data + offset, (DWORD)(length - offset), &written, NULL)) return -1;
        if (written == 0) return -1;
        offset += (int)written;
    }
    return offset;
}

int __btrc_win_pipe_read(void *raw, int timeout_ms) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session == NULL || session->stdout_read == NULL) return 0;
    session->read_len = 0;
    if (timeout_ms >= 0) {
        ULONGLONG deadline = GetTickCount64() + (ULONGLONG)timeout_ms;
        for (;;) {
            DWORD avail = 0;
            if (!PeekNamedPipe(session->stdout_read, NULL, 0, NULL, &avail, NULL)) {
                DWORD err = GetLastError();
                if (err == ERROR_BROKEN_PIPE || err == ERROR_PIPE_NOT_CONNECTED) return 0;
                return -2;
            }
            if (avail > 0) break;
            if (GetTickCount64() >= deadline) return -1;
            Sleep(5);
        }
    }
    DWORD got = 0;
    if (!ReadFile(session->stdout_read, session->read_buf, (DWORD)sizeof(session->read_buf), &got, NULL)) {
        DWORD err = GetLastError();
        if (err == ERROR_BROKEN_PIPE || err == ERROR_HANDLE_EOF) return 0;
        return -2;
    }
    session->read_len = (int)got;
    return (int)got;
}

char *__btrc_win_pipe_copy_read_bytes(void *raw, int *length_out) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    int n = (session != NULL && session->read_len > 0) ? session->read_len : 0;
    if (length_out != NULL) *length_out = n;
    if (n <= 0) return NULL;
    char *copy = (char *)malloc((size_t)n);
    if (copy == NULL) {
        if (length_out != NULL) *length_out = 0;
        return NULL;
    }
    memcpy(copy, session->read_buf, (size_t)n);
    return copy;
}

void __btrc_win_pipe_close_input(void *raw) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session != NULL && session->stdin_write != NULL) {
        CloseHandle(session->stdin_write);
        session->stdin_write = NULL;
    }
}

int __btrc_win_pipe_wait(void *raw, int timeout_ms) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session == NULL) return -1;
    if (session->waited) return session->exit_code;
    if (session->process == NULL) return 0;
    DWORD wait_ms = timeout_ms < 0 ? INFINITE : (DWORD)timeout_ms;
    DWORD res = WaitForSingleObject(session->process, wait_ms);
    if (res == WAIT_TIMEOUT) return -2;
    if (res != WAIT_OBJECT_0) return -1;
    DWORD code = 0;
    if (!GetExitCodeProcess(session->process, &code)) code = 1;
    CloseHandle(session->process);
    session->process = NULL;
    if (session->job != NULL) { CloseHandle(session->job); session->job = NULL; }
    session->waited = 1;
    session->exit_code = (int)code;
    return session->exit_code;
}

void __btrc_win_pipe_kill(void *raw) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session == NULL) return;
    if (session->job != NULL) (void)TerminateJobObject(session->job, 137);
    if (session->process != NULL) (void)TerminateProcess(session->process, 137);
}

static void btrc_wos_pipe_close(void *raw) {
    btrc_wos_pipe_session *session = (btrc_wos_pipe_session *)raw;
    if (session == NULL) return;
    __btrc_win_pipe_close_input(session);
    if (session->stdout_read != NULL) {
        CloseHandle(session->stdout_read);
        session->stdout_read = NULL;
    }
    if (!session->waited && session->process != NULL) {
        __btrc_win_pipe_kill(session);
        (void)WaitForSingleObject(session->process, 5000);
        CloseHandle(session->process);
        session->process = NULL;
        session->waited = 1;
    }
    if (session->job != NULL) {
        CloseHandle(session->job);
        session->job = NULL;
    }
}

void __btrc_win_pipe_release(void *raw) {
    if (raw == NULL) return;
    btrc_wos_pipe_close(raw);
    free(raw);
}

typedef struct {
    int used;
    DWORD pid;
    HANDLE process;
    HANDLE job;
} btrc_wos_bg_entry;

static SRWLOCK btrc_wos_bg_lock = SRWLOCK_INIT;
static btrc_wos_bg_entry btrc_wos_bg_table[256];

static void btrc_wos_bg_register(DWORD pid, HANDLE process, HANDLE job) {
    AcquireSRWLockExclusive(&btrc_wos_bg_lock);
    for (int i = 0; i < 256; i++) {
        if (!btrc_wos_bg_table[i].used) {
            btrc_wos_bg_table[i].used = 1;
            btrc_wos_bg_table[i].pid = pid;
            btrc_wos_bg_table[i].process = process;
            btrc_wos_bg_table[i].job = job;
            ReleaseSRWLockExclusive(&btrc_wos_bg_lock);
            return;
        }
    }
    ReleaseSRWLockExclusive(&btrc_wos_bg_lock);
    if (job != NULL) CloseHandle(job);
    CloseHandle(process);
}

int __btrc_win_bg_start(const char *executable, char **argv, int argc, const char *cwd,
        char **env_overrides, int env_count, char **env_unsets, int unset_count,
        int stdout_mode, int stderr_mode, int stdin_mode, int *error_code_out) {
    if (error_code_out != NULL) *error_code_out = 0;
    wchar_t *app_path = btrc_wos_proc_find_executable_wide(
        executable, cwd, env_overrides, env_count, env_unsets, unset_count);
    if (app_path == NULL) {
        if (error_code_out != NULL) *error_code_out = 1;
        return -1;
    }
    wchar_t *cmd_line = btrc_wos_proc_build_cmdline(argv, argc);
    wchar_t *env_block = btrc_wos_proc_build_env_block(env_overrides, env_count, env_unsets, unset_count, NULL, NULL);
    wchar_t *cwd_w = (cwd != NULL && cwd[0] != '\0') ? btrc_wos_proc_utf8_to_wide(cwd) : NULL;
    if (cmd_line == NULL || env_block == NULL || (cwd != NULL && cwd[0] != '\0' && cwd_w == NULL)) {
        free(app_path); free(cmd_line); free(env_block); free(cwd_w);
        if (error_code_out != NULL) *error_code_out = 3;
        return -1;
    }

    int kill_on_drop = (stdin_mode & 256) != 0;
    int actual_stdin_mode = stdin_mode & 0xFF;
    HANDLE h_in = NULL, h_out = NULL, h_err = NULL;
    int own_in = 0, own_out = 0, own_err = 0;

    if (actual_stdin_mode == 0) {
        h_in = btrc_wos_proc_open_nul(0);
        own_in = (h_in != NULL && h_in != INVALID_HANDLE_VALUE);
    } else {
        HANDLE cur = GetStdHandle(STD_INPUT_HANDLE);
        if (cur != NULL && cur != INVALID_HANDLE_VALUE
                && DuplicateHandle(GetCurrentProcess(), cur, GetCurrentProcess(), &h_in, 0, TRUE, DUPLICATE_SAME_ACCESS))
            own_in = 1;
    }
    if (stdout_mode == 3) {
        h_out = btrc_wos_proc_open_nul(1);
        own_out = (h_out != NULL && h_out != INVALID_HANDLE_VALUE);
    } else {
        HANDLE cur = GetStdHandle(STD_OUTPUT_HANDLE);
        if (cur != NULL && cur != INVALID_HANDLE_VALUE
                && DuplicateHandle(GetCurrentProcess(), cur, GetCurrentProcess(), &h_out, 0, TRUE, DUPLICATE_SAME_ACCESS))
            own_out = 1;
    }
    if (stderr_mode == 2) {
        h_err = h_out;
    } else if (stderr_mode == 3) {
        h_err = btrc_wos_proc_open_nul(1);
        own_err = (h_err != NULL && h_err != INVALID_HANDLE_VALUE);
    } else {
        HANDLE cur = GetStdHandle(STD_ERROR_HANDLE);
        if (cur != NULL && cur != INVALID_HANDLE_VALUE
                && DuplicateHandle(GetCurrentProcess(), cur, GetCurrentProcess(), &h_err, 0, TRUE, DUPLICATE_SAME_ACCESS))
            own_err = 1;
    }

    STARTUPINFOW si;
    memset(&si, 0, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESTDHANDLES;
    si.hStdInput = h_in;
    si.hStdOutput = h_out;
    si.hStdError = h_err;

    PROCESS_INFORMATION pi;
    memset(&pi, 0, sizeof(pi));
    DWORD flags = CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NEW_PROCESS_GROUP;
    BOOL ok = CreateProcessW(app_path, cmd_line, NULL, NULL, TRUE, flags, env_block, cwd_w, &si, &pi);

    if (own_in && h_in != NULL && h_in != INVALID_HANDLE_VALUE) CloseHandle(h_in);
    if (own_out && h_out != NULL && h_out != INVALID_HANDLE_VALUE) CloseHandle(h_out);
    if (own_err && h_err != NULL && h_err != INVALID_HANDLE_VALUE) CloseHandle(h_err);
    free(app_path); free(cmd_line); free(env_block); free(cwd_w);

    if (!ok) {
        if (error_code_out != NULL) *error_code_out = 4;
        return -1;
    }

    HANDLE job = kill_on_drop ? btrc_wos_proc_create_kill_job() : CreateJobObjectW(NULL, NULL);
    if (job != NULL && !AssignProcessToJobObject(job, pi.hProcess)) {
        CloseHandle(job);
        job = NULL;
    }
    DWORD pid = pi.dwProcessId;
    btrc_wos_bg_register(pid, pi.hProcess, job);
    ResumeThread(pi.hThread);
    CloseHandle(pi.hThread);
    return (int)pid;
}

int __btrc_win_bg_reap(int child_pid, int blocking, int *raw_status_out) {
    if (child_pid <= 0) return -1;
    HANDLE process = NULL;
    int slot = -1;
    AcquireSRWLockExclusive(&btrc_wos_bg_lock);
    for (int i = 0; i < 256; i++) {
        if (btrc_wos_bg_table[i].used && btrc_wos_bg_table[i].pid == (DWORD)child_pid) {
            slot = i;
            process = btrc_wos_bg_table[i].process;
            break;
        }
    }
    ReleaseSRWLockExclusive(&btrc_wos_bg_lock);

    int opened_temp = 0;
    if (process == NULL) {
        process = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, FALSE, (DWORD)child_pid);
        if (process == NULL) {
            if (raw_status_out != NULL) *raw_status_out = 0;
            return 1;
        }
        opened_temp = 1;
    }
    DWORD res = WaitForSingleObject(process, blocking ? INFINITE : 0);
    if (res == WAIT_TIMEOUT) {
        if (opened_temp) CloseHandle(process);
        return 0;
    }
    if (res != WAIT_OBJECT_0) {
        if (opened_temp) CloseHandle(process);
        return -1;
    }
    DWORD code = 0;
    if (!GetExitCodeProcess(process, &code)) code = 0;
    if (raw_status_out != NULL) *raw_status_out = (int)code;
    if (opened_temp) {
        CloseHandle(process);
    } else {
        AcquireSRWLockExclusive(&btrc_wos_bg_lock);
        if (slot >= 0 && btrc_wos_bg_table[slot].used && btrc_wos_bg_table[slot].pid == (DWORD)child_pid) {
            CloseHandle(btrc_wos_bg_table[slot].process);
            if (btrc_wos_bg_table[slot].job != NULL) CloseHandle(btrc_wos_bg_table[slot].job);
            memset(&btrc_wos_bg_table[slot], 0, sizeof(btrc_wos_bg_table[slot]));
        }
        ReleaseSRWLockExclusive(&btrc_wos_bg_lock);
    }
    return 1;
}

/* The polite half of a graceful stop. Windows has no signal to send, so the
 * child is asked the two ways a Windows program can be asked: WM_CLOSE posted
 * to each of its top-level windows, and CTRL_BREAK_EVENT to its console
 * process group (children start with CREATE_NEW_PROCESS_GROUP, which rules
 * CTRL_C_EVENT out). The result is 1 when either request went out. */
typedef struct {
    DWORD pid;
    int posted;
    DWORD (WINAPI *thread_process)(HWND, LPDWORD);
    BOOL (WINAPI *post)(HWND, UINT, WPARAM, LPARAM);
} btrc_wos_close_request;

static BOOL CALLBACK btrc_wos_close_window(HWND window, LPARAM raw) {
    btrc_wos_close_request *request = (btrc_wos_close_request *)raw;
    DWORD owner = 0;
    (void)request->thread_process(window, &owner);
    if (owner == request->pid && request->post(window, 0x0010u /* WM_CLOSE */, 0, 0)) request->posted = 1;
    return TRUE;
}

static int btrc_wos_request_stop(DWORD pid) {
    int asked = 0;
    /* user32 is loaded on demand so a console program does not link it. */
    HMODULE user = LoadLibraryW(L"user32.dll");
    if (user != NULL) {
        typedef BOOL (WINAPI *enum_windows_fn)(WNDENUMPROC, LPARAM);
        enum_windows_fn enum_windows = (enum_windows_fn)(void (*)(void))GetProcAddress(user, "EnumWindows");
        btrc_wos_close_request request;
        memset(&request, 0, sizeof(request));
        request.pid = pid;
        request.thread_process = (DWORD (WINAPI *)(HWND, LPDWORD))(void (*)(void))GetProcAddress(user, "GetWindowThreadProcessId");
        request.post = (BOOL (WINAPI *)(HWND, UINT, WPARAM, LPARAM))(void (*)(void))GetProcAddress(user, "PostMessageW");
        if (enum_windows != NULL && request.thread_process != NULL && request.post != NULL) {
            (void)enum_windows(btrc_wos_close_window, (LPARAM)&request);
            asked = request.posted;
        }
        FreeLibrary(user);
    }
    if (GetConsoleWindow() != NULL && GenerateConsoleCtrlEvent(CTRL_BREAK_EVENT, pid)) asked = 1;
    return asked;
}

/* kind 0 ends the child with exit code 143, kind 1 ends its whole job with
 * 137, and kind 2 asks it to stop (btrc_wos_request_stop). */
int __btrc_win_bg_signal(int child_pid, int kind) {
    if (child_pid <= 0) return 0;
    if (kind == 2) return btrc_wos_request_stop((DWORD)child_pid);
    UINT exit_code = kind == 0 ? 143u : 137u;
    HANDLE process = NULL;
    HANDLE job = NULL;
    AcquireSRWLockExclusive(&btrc_wos_bg_lock);
    for (int i = 0; i < 256; i++) {
        if (btrc_wos_bg_table[i].used && btrc_wos_bg_table[i].pid == (DWORD)child_pid) {
            process = btrc_wos_bg_table[i].process;
            job = btrc_wos_bg_table[i].job;
            break;
        }
    }
    ReleaseSRWLockExclusive(&btrc_wos_bg_lock);
    if (process != NULL) {
        if (kind != 0 && job != NULL) (void)TerminateJobObject(job, exit_code);
        return TerminateProcess(process, exit_code) ? 1 : 0;
    }
    HANDLE temp = OpenProcess(PROCESS_TERMINATE, FALSE, (DWORD)child_pid);
    if (temp == NULL) return 0;
    BOOL ok = TerminateProcess(temp, exit_code);
    CloseHandle(temp);
    return ok ? 1 : 0;
}

void __btrc_win_bg_kill_and_reap(int child_pid) {
    if (child_pid <= 0) return;
    (void)__btrc_win_bg_signal(child_pid, 1);
    int raw = 0;
    (void)__btrc_win_bg_reap(child_pid, 1, &raw);
}

#else

/* Off Windows these stubs satisfy the linker; none execute on POSIX hosts. */

int __btrc_win_path_exists(const char *path) { (void)path; return 0; }
int __btrc_win_describe_stream(FILE *handle, long long *fields) { (void)handle; (void)fields; return -2; }
int __btrc_win_fs_check_private(void *handle, int require_protected) { (void)handle; (void)require_protected; return -2; }
int __btrc_win_fs_chmod_path(const char *path, int mode) { (void)path; (void)mode; return -1; }
int __btrc_win_fs_close(void *handle) { (void)handle; return -2; }
int __btrc_win_fs_create_symlink(const char *target, const char *link) { (void)target; (void)link; return -2; }
int __btrc_win_fs_delete(void *handle, int ignore_read_only) { (void)handle; (void)ignore_read_only; return -2; }
int __btrc_win_fs_describe_handle(void *handle, long long *fields) { (void)handle; (void)fields; return -2; }
void __btrc_win_fs_directory_close(void *cursor) { (void)cursor; }
int __btrc_win_fs_directory_next(void *cursor, char **name) { (void)cursor; if (name != NULL) *name = NULL; return -2; }
void *__btrc_win_fs_directory_open(void *directory) { (void)directory; return NULL; }
int __btrc_win_fs_duplicate(void *handle, void **copy) { (void)handle; if (copy != NULL) *copy = NULL; return -2; }
int __btrc_win_fs_flush(void *handle) { (void)handle; return -2; }
int __btrc_win_fs_flush_directory(void *handle) { (void)handle; return -2; }
void __btrc_win_fs_free(void *pointer) { free(pointer); }
int __btrc_win_fs_full_path(const char *path, char **full) { (void)path; if (full != NULL) *full = NULL; return -2; }
int __btrc_win_fs_known_folder(int which, char **path) { (void)which; if (path != NULL) *path = NULL; return -2; }
int __btrc_win_fs_lock(void *handle, int wait) { (void)handle; (void)wait; return -2; }
char *__btrc_win_fs_message(int code) { (void)code; return NULL; }
int __btrc_win_fs_mkdir_path(const char *path, int mode) { (void)path; (void)mode; return -1; }
int __btrc_win_fs_open_at(void *parent, const char *name, int purpose, int disposition, int shape, void *descriptor, void **handle) {
    (void)parent; (void)name; (void)purpose; (void)disposition; (void)shape; (void)descriptor;
    if (handle != NULL) *handle = NULL;
    return -2;
}
int __btrc_win_fs_open_barrier(const char *path, void **handle) { (void)path; if (handle != NULL) *handle = NULL; return -2; }
int __btrc_win_fs_open_path(const char *path, int purpose, int disposition, void *descriptor, void **handle) {
    (void)path; (void)purpose; (void)disposition; (void)descriptor;
    if (handle != NULL) *handle = NULL;
    return -2;
}
int __btrc_win_fs_open_root(const char *path, void **handle, int *consumed) {
    (void)path; if (handle != NULL) *handle = NULL; if (consumed != NULL) *consumed = 0; return -2;
}
int __btrc_win_fs_open_stage_at(void *parent, const char *name, int create, void *descriptor, void **handle) {
    (void)parent; (void)name; (void)create; (void)descriptor; if (handle != NULL) *handle = NULL; return -2;
}
int __btrc_win_fs_private_descriptor(int container, void **descriptor) { (void)container; if (descriptor != NULL) *descriptor = NULL; return -2; }
int __btrc_win_fs_process_id(void) { return 0; }
int __btrc_win_fs_read_at(void *handle, long long offset, char *buffer, int count, int *received) {
    (void)handle; (void)offset; (void)buffer; (void)count; if (received != NULL) *received = 0; return -2;
}
int __btrc_win_fs_read_link(const char *path, char **target) { (void)path; if (target != NULL) *target = NULL; return -2; }
char *__btrc_win_fs_real_path_dup(const char *path) { (void)path; return NULL; }
int __btrc_win_fs_remove_recursive_path(const char *path) { (void)path; return -1; }
int __btrc_win_fs_rename_at(void *handle, void *directory, const char *name, int replace) {
    (void)handle; (void)directory; (void)name; (void)replace; return -2;
}
int __btrc_win_fs_rename_path(const char *source, const char *destination) { (void)source; (void)destination; return -1; }
int __btrc_win_fs_reserve_temporary_directory(const char *template_path, char **path) {
    (void)template_path; if (path != NULL) *path = NULL; return -2;
}
int __btrc_win_fs_root_length(const char *path) { (void)path; return 0; }
int __btrc_win_fs_same_name(const char *left, const char *right) { (void)left; (void)right; return 0; }
int __btrc_win_fs_stat_pair(const char *path, int *found_out, int *mode_out, long long *size_out,
        int *uid_out, int *gid_out, long long *mtime_out, int *err_out,
        int *link_found_out, int *link_mode_out, int *link_err_out) {
    (void)path;
    if (found_out != NULL) *found_out = 0;
    if (mode_out != NULL) *mode_out = 0;
    if (size_out != NULL) *size_out = 0LL;
    if (uid_out != NULL) *uid_out = 0;
    if (gid_out != NULL) *gid_out = 0;
    if (mtime_out != NULL) *mtime_out = 0LL;
    if (err_out != NULL) *err_out = 1;
    if (link_found_out != NULL) *link_found_out = 0;
    if (link_mode_out != NULL) *link_mode_out = 0;
    if (link_err_out != NULL) *link_err_out = 1;
    return 0;
}
int __btrc_win_fs_temporary_root(char **path) { if (path != NULL) *path = NULL; return -2; }
long long __btrc_win_fs_ticks(void) { return 0LL; }
int __btrc_win_fs_unlink_path(const char *path) { (void)path; return -1; }
int __btrc_win_fs_unlock(void *handle) { (void)handle; return -2; }
int __btrc_win_fs_valid_component(const char *name) { (void)name; return 0; }
int __btrc_win_fs_write_all(void *handle, const char *data, int count) { (void)handle; (void)data; (void)count; return -2; }
int __btrc_win_fs_write_temp_and_replace(const char *path, const char *candidate, const char *data, int total) {
    (void)path; (void)candidate; (void)data; (void)total; return 0;
}
char *__btrc_win_hostname(void) { return NULL; }
int __btrc_win_cpu_count(void) { return 1; }
unsigned long long __btrc_win_total_memory_bytes(void) { return 0ULL; }
int __btrc_win_desktop_open(const char *path, int reveal) { (void)path; (void)reveal; return 0; }
size_t __btrc_win_preferred_languages(char *buf, size_t cap) { if (buf != NULL && cap > 0u) buf[0] = '\0'; return 0u; }
char *__btrc_win_find_executable(const char *executable, const char *cwd,
        char **env_overrides, int env_count, char **env_unsets, int unset_count) {
    (void)executable; (void)cwd; (void)env_overrides; (void)env_count; (void)env_unsets; (void)unset_count;
    return NULL;
}
void *__btrc_win_pipe_open(const char *executable, char **argv, int argc, const char *error_log,
        const char *cwd, char **env_overrides, int env_count, char **env_unsets, int unset_count,
        int *error_code_out) {
    (void)executable; (void)argv; (void)argc; (void)error_log; (void)cwd;
    (void)env_overrides; (void)env_count; (void)env_unsets; (void)unset_count;
    if (error_code_out != NULL) *error_code_out = 4;
    return NULL;
}
int __btrc_win_pipe_pid(void *raw) { (void)raw; return -1; }
int __btrc_win_pipe_write(void *raw, const char *data, int length) { (void)raw; (void)data; (void)length; return -2; }
int __btrc_win_pipe_read(void *raw, int timeout_ms) { (void)raw; (void)timeout_ms; return -2; }
char *__btrc_win_pipe_copy_read_bytes(void *raw, int *length_out) { (void)raw; if (length_out != NULL) *length_out = 0; return NULL; }
void __btrc_win_pipe_close_input(void *raw) { (void)raw; }
int __btrc_win_pipe_wait(void *raw, int timeout_ms) { (void)raw; (void)timeout_ms; return -1; }
void __btrc_win_pipe_kill(void *raw) { (void)raw; }
void __btrc_win_pipe_release(void *raw) { (void)raw; }
int __btrc_win_bg_start(const char *executable, char **argv, int argc, const char *cwd,
        char **env_overrides, int env_count, char **env_unsets, int unset_count,
        int stdout_mode, int stderr_mode, int stdin_mode, int *error_code_out) {
    (void)executable; (void)argv; (void)argc; (void)cwd;
    (void)env_overrides; (void)env_count; (void)env_unsets; (void)unset_count;
    (void)stdout_mode; (void)stderr_mode; (void)stdin_mode;
    if (error_code_out != NULL) *error_code_out = 4;
    return -1;
}
int __btrc_win_bg_reap(int child_pid, int blocking, int *raw_status_out) {
    (void)child_pid; (void)blocking; if (raw_status_out != NULL) *raw_status_out = 0; return -1;
}
int __btrc_win_bg_signal(int child_pid, int kind) { (void)child_pid; (void)kind; return 0; }
void __btrc_win_bg_kill_and_reap(int child_pid) { (void)child_pid; }

#endif
#endif
