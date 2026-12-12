/* btrc-runtime-helper:begin __btrc_fopen_utf8 */
#if defined(_WIN32)
static wchar_t* __btrc_utf8_to_wide_strict(const char* text) {
    if (text == NULL) return NULL;
    size_t units = 0;
    const unsigned char* cursor = (const unsigned char*)text;
    while (*cursor != 0) {
        unsigned int c0 = *cursor;
        if (c0 < 0x80u) {
            units += 1;
            cursor += 1;
        } else if ((c0 & 0xE0u) == 0xC0u) {
            unsigned int c1 = cursor[1];
            if ((c1 & 0xC0u) != 0x80u) return NULL;
            unsigned int cp = ((c0 & 0x1Fu) << 6) | (c1 & 0x3Fu);
            if (cp < 0x80u) return NULL;
            units += 1;
            cursor += 2;
        } else if ((c0 & 0xF0u) == 0xE0u) {
            unsigned int c1 = cursor[1];
            if ((c1 & 0xC0u) != 0x80u) return NULL;
            unsigned int c2 = cursor[2];
            if ((c2 & 0xC0u) != 0x80u) return NULL;
            unsigned int cp = ((c0 & 0x0Fu) << 12) | ((c1 & 0x3Fu) << 6) | (c2 & 0x3Fu);
            if (cp < 0x800u || (cp >= 0xD800u && cp <= 0xDFFFu)) return NULL;
            units += 1;
            cursor += 3;
        } else if ((c0 & 0xF8u) == 0xF0u) {
            unsigned int c1 = cursor[1];
            if ((c1 & 0xC0u) != 0x80u) return NULL;
            unsigned int c2 = cursor[2];
            if ((c2 & 0xC0u) != 0x80u) return NULL;
            unsigned int c3 = cursor[3];
            if ((c3 & 0xC0u) != 0x80u) return NULL;
            unsigned int cp = ((c0 & 0x07u) << 18) | ((c1 & 0x3Fu) << 12) | ((c2 & 0x3Fu) << 6) | (c3 & 0x3Fu);
            if (cp < 0x10000u || cp > 0x10FFFFu) return NULL;
            units += 2;
            cursor += 4;
        } else {
            return NULL;
        }
    }
    wchar_t* out = (wchar_t*)malloc((units + 1u) * sizeof(wchar_t));
    if (out == NULL) return NULL;
    size_t pos = 0;
    cursor = (const unsigned char*)text;
    while (*cursor != 0) {
        unsigned int c0 = *cursor;
        if (c0 < 0x80u) {
            out[pos++] = (wchar_t)c0;
            cursor += 1;
        } else if ((c0 & 0xE0u) == 0xC0u) {
            unsigned int cp = ((c0 & 0x1Fu) << 6) | ((unsigned int)cursor[1] & 0x3Fu);
            out[pos++] = (wchar_t)cp;
            cursor += 2;
        } else if ((c0 & 0xF0u) == 0xE0u) {
            unsigned int cp = ((c0 & 0x0Fu) << 12) | (((unsigned int)cursor[1] & 0x3Fu) << 6) | ((unsigned int)cursor[2] & 0x3Fu);
            out[pos++] = (wchar_t)cp;
            cursor += 3;
        } else {
            unsigned int cp = ((c0 & 0x07u) << 18) | (((unsigned int)cursor[1] & 0x3Fu) << 12)
                | (((unsigned int)cursor[2] & 0x3Fu) << 6) | ((unsigned int)cursor[3] & 0x3Fu);
            cp -= 0x10000u;
            out[pos++] = (wchar_t)(0xD800u + (cp >> 10));
            out[pos++] = (wchar_t)(0xDC00u + (cp & 0x3FFu));
            cursor += 4;
        }
    }
    out[pos] = 0;
    return out;
}
#endif
static FILE* __btrc_fopen_utf8(const char* path, const char* mode) {
    if (path == NULL || mode == NULL) return NULL;
#if defined(_WIN32)
    wchar_t* wpath = __btrc_utf8_to_wide_strict(path);
    wchar_t* wmode = __btrc_utf8_to_wide_strict(mode);
    FILE* handle = NULL;
    if (wpath != NULL && wmode != NULL) handle = _wfopen(wpath, wmode);
    free(wpath);
    free(wmode);
    return handle;
#else
    return fopen(path, mode);
#endif
}
/* btrc-runtime-helper:end __btrc_fopen_utf8 */
/* btrc-runtime-helper:begin __btrc_trash_move */
struct BtrcTrashResultStorage {
    char* destination;
    char* message;
    const char* fallback;
};
extern struct BtrcTrashResultStorage* btrcMoveToTrash(const char* path);
static int __btrc_trash_move(const char* path, char** destination_out, char** error_out) {
    if (destination_out != NULL) *destination_out = NULL;
    if (error_out != NULL) *error_out = NULL;
    struct BtrcTrashResultStorage* result = btrcMoveToTrash(path);
    if (result == NULL) return -1;
    const char* error = result->message != NULL ? result->message : result->fallback;
    if (error != NULL) {
        if (error_out != NULL) {
            size_t len = strlen(error);
            char* copy = (char*)malloc(len + 1u);
            if (copy != NULL) memcpy(copy, error, len + 1u);
            *error_out = copy;
        }
        free(result->destination);
        free(result->message);
        free(result);
        return 1;
    }
    if (destination_out != NULL) {
        *destination_out = result->destination;
    } else {
        free(result->destination);
    }
    free(result->message);
    free(result);
    return 0;
}
/* btrc-runtime-helper:end __btrc_trash_move */
/* btrc-runtime-helper:begin __btrc_posix_descriptor_cloexec */
static int __btrc_posix_descriptor_cloexec(int descriptor) {
#if defined(_WIN32)
    (void)descriptor;
    return 0;
#else
    int flags = fcntl(descriptor, F_GETFD, 0);
    return (flags >= 0 && fcntl(descriptor, F_SETFD, flags | FD_CLOEXEC) == 0) ? 1 : 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_descriptor_cloexec */
/* btrc-runtime-helper:begin __btrc_posix_descriptor_nonblocking */
static int __btrc_posix_descriptor_nonblocking(int descriptor) {
#if defined(_WIN32)
    (void)descriptor;
    return 0;
#else
    int flags = fcntl(descriptor, F_GETFL, 0);
    return (flags >= 0 && fcntl(descriptor, F_SETFL, flags | O_NONBLOCK) == 0) ? 1 : 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_descriptor_nonblocking */
/* btrc-runtime-helper:begin __btrc_posix_path_exists */
static int __btrc_posix_path_exists(const char* path) {
    if (path == NULL) return 0;
    struct stat st;
    return stat(path, &st) == 0 ? 1 : 0;
}
/* btrc-runtime-helper:end __btrc_posix_path_exists */
/* btrc-runtime-helper:begin __btrc_posix_fill_snapshot_fields */
static void __btrc_posix_fill_snapshot_fields(
        const struct stat* status,
        int* kind_out,
        long long* size_out,
        unsigned long long* dev_out,
        unsigned long long* ino_out,
        unsigned long long* mode_out,
        unsigned long long* mtime_sec_out,
        unsigned long long* mtime_nsec_out,
        unsigned long long* ctime_sec_out,
        unsigned long long* ctime_nsec_out) {
#if defined(_WIN32)
    (void)status;
    *kind_out = 3;
    *size_out = 0LL;
    *dev_out = 0ULL;
    *ino_out = 0ULL;
    *mode_out = 0ULL;
    *mtime_sec_out = 0ULL;
    *mtime_nsec_out = 0ULL;
    *ctime_sec_out = 0ULL;
    *ctime_nsec_out = 0ULL;
#else
    int kind = 3;
    if (S_ISREG(status->st_mode)) kind = 0;
    else if (S_ISDIR(status->st_mode)) kind = 1;
    else if (S_ISLNK(status->st_mode)) kind = 2;
    const struct timespec* modified = (const struct timespec*)&status->st_mtime;
    const struct timespec* changed = (const struct timespec*)&status->st_ctime;
    *kind_out = kind;
    *size_out = (long long)status->st_size;
    *dev_out = (unsigned long long)status->st_dev;
    *ino_out = (unsigned long long)status->st_ino;
    *mode_out = (unsigned long long)status->st_mode;
    *mtime_sec_out = (unsigned long long)modified->tv_sec;
    *mtime_nsec_out = (unsigned long long)modified->tv_nsec;
    *ctime_sec_out = (unsigned long long)changed->tv_sec;
    *ctime_nsec_out = (unsigned long long)changed->tv_nsec;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_fill_snapshot_fields */
/* btrc-runtime-helper:begin __btrc_posix_describe_stream */
static int __btrc_posix_describe_stream(
        FILE* stream,
        int* native_err,
        int* kind_out,
        long long* size_out,
        unsigned long long* dev_out,
        unsigned long long* ino_out,
        unsigned long long* mode_out,
        unsigned long long* mtime_sec_out,
        unsigned long long* mtime_nsec_out,
        unsigned long long* ctime_sec_out,
        unsigned long long* ctime_nsec_out) {
#if defined(_WIN32)
    (void)stream; (void)kind_out; (void)size_out; (void)dev_out; (void)ino_out;
    (void)mode_out; (void)mtime_sec_out; (void)mtime_nsec_out; (void)ctime_sec_out; (void)ctime_nsec_out;
    *native_err = ENOSYS;
    return 1;
#else
    struct stat status;
    errno = 0;
    if (fstat(fileno(stream), &status) != 0) {
        *native_err = errno;
        return 1;
    }
    __btrc_posix_fill_snapshot_fields(
        &status, kind_out, size_out, dev_out, ino_out, mode_out,
        mtime_sec_out, mtime_nsec_out, ctime_sec_out, ctime_nsec_out);
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_describe_stream */
/* btrc-runtime-helper:begin __btrc_posix_protected_stage_source */
#if defined(__APPLE__)
#include <sys/acl.h>
static int __btrc_posix_stage_acl_protected(int descriptor) {
    filesec_t security = filesec_init();
    if (security == NULL) return 0;
    struct stat status;
    int present = 0;
    acl_t acl = NULL;
    int ok = fstatx_np(descriptor, &status, security) == 0
        && filesec_query_property(security, FILESEC_ACL, &present) == 0;
    if (ok && present) {
        ok = filesec_get_property(security, FILESEC_ACL, &acl) == 0 && acl != NULL;
        if (ok) {
            acl_entry_t entry;
            int index = ACL_FIRST_ENTRY;
            while (acl_get_entry(acl, index, &entry) == 0) {
                acl_tag_t tag;
                if (acl_get_tag_type(entry, &tag) != 0 || tag != ACL_EXTENDED_DENY) {
                    ok = 0;
                    break;
                }
                index = ACL_NEXT_ENTRY;
            }
        }
    }
    if (acl != NULL) acl_free(acl);
    filesec_free(security);
    return ok;
}
#endif
static int __btrc_posix_protected_stage_source(int descriptor, int private_area) {
#if defined(_WIN32)
    (void)descriptor; (void)private_area;
    return 0;
#else
    struct stat status;
    if (fstat(descriptor, &status) != 0 || !S_ISDIR(status.st_mode)) return 0;
    if (private_area) {
        if (status.st_uid != geteuid() || (status.st_mode & 0777) != 0700) return 0;
    } else if ((status.st_uid != geteuid() && status.st_uid != 0) || (status.st_mode & 0022) != 0) {
        return 0;
    }
#if defined(__APPLE__)
    return __btrc_posix_stage_acl_protected(descriptor);
#else
    return 1;
#endif
#endif
}
/* btrc-runtime-helper:end __btrc_posix_protected_stage_source */
/* btrc-runtime-helper:begin __btrc_posix_monotonic_seed */
static int __btrc_posix_monotonic_seed(void) {
#if defined(_WIN32)
    return 0;
#else
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) == 0) return (int)now.tv_nsec;
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_monotonic_seed */
/* btrc-runtime-helper:begin __btrc_posix_search_access_flag */
static int __btrc_posix_search_access_flag(void) {
#if defined(__linux__) || defined(__ANDROID__)
#ifdef O_PATH
    return (int)O_PATH;
#else
    return (int)O_RDONLY;
#endif
#elif defined(__APPLE__)
    return (int)O_SEARCH;
#else
    return (int)O_RDONLY;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_search_access_flag */
/* btrc-runtime-helper:begin __btrc_posix_snapshot_from_stat */
static void __btrc_posix_snapshot_from_stat(const struct stat* status, long long* fields) {
    int kind = 3;
    long long size = 0LL;
    unsigned long long dev = 0ULL;
    unsigned long long ino = 0ULL;
    unsigned long long mode = 0ULL;
    unsigned long long mtime_sec = 0ULL;
    unsigned long long mtime_nsec = 0ULL;
    unsigned long long ctime_sec = 0ULL;
    unsigned long long ctime_nsec = 0ULL;
    __btrc_posix_fill_snapshot_fields(
        status, &kind, &size, &dev, &ino, &mode,
        &mtime_sec, &mtime_nsec, &ctime_sec, &ctime_nsec);
    fields[0] = (long long)kind;
    fields[1] = size;
    fields[2] = (long long)dev;
    fields[3] = (long long)ino;
    fields[4] = (long long)mode;
    fields[5] = (long long)mtime_sec;
    fields[6] = (long long)mtime_nsec;
    fields[7] = (long long)ctime_sec;
    fields[8] = (long long)ctime_nsec;
    fields[12] = 0LL;
}
/* btrc-runtime-helper:end __btrc_posix_snapshot_from_stat */
/* btrc-runtime-helper:begin __btrc_posix_stat_pair */
static int __btrc_posix_stat_pair(
        const char* path,
        int* found_out,
        int* mode_out,
        long long* size_out,
        int* uid_out,
        int* gid_out,
        long long* mtime_out,
        int* err_out,
        int* link_found_out,
        int* link_mode_out,
        int* link_err_out) {
#if defined(_WIN32)
    (void)path;
    *found_out = 0; *mode_out = 0; *size_out = 0LL; *uid_out = 0; *gid_out = 0;
    *mtime_out = 0LL; *err_out = ENOSYS; *link_found_out = 0; *link_mode_out = 0; *link_err_out = ENOSYS;
    return 0;
#else
    struct stat st;
    errno = 0;
    int ok = stat(path, &st) == 0 ? 1 : 0;
    *found_out = ok;
    *err_out = ok ? 0 : errno;
    *mode_out = ok ? (int)st.st_mode : 0;
    *size_out = ok ? (long long)st.st_size : 0LL;
    *uid_out = ok ? (int)st.st_uid : 0;
    *gid_out = ok ? (int)st.st_gid : 0;
    *mtime_out = ok ? (long long)st.st_mtime : 0LL;
    struct stat lst;
    errno = 0;
    int lok = lstat(path, &lst) == 0 ? 1 : 0;
    *link_found_out = lok;
    *link_err_out = lok ? 0 : errno;
    *link_mode_out = lok ? (int)lst.st_mode : 0;
    return ok;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_stat_pair */
/* btrc-runtime-helper:begin __btrc_posix_stat_is_link */
static int __btrc_posix_stat_is_link(const struct stat* status) {
#if defined(_WIN32)
    (void)status;
    return 0;
#else
    return S_ISLNK(status->st_mode) ? 1 : 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_stat_is_link */
/* btrc-runtime-helper:begin __btrc_posix_stat_is_reg */
static int __btrc_posix_stat_is_reg(const struct stat* status) {
    return S_ISREG(status->st_mode) ? 1 : 0;
}
/* btrc-runtime-helper:end __btrc_posix_stat_is_reg */
/* btrc-runtime-helper:begin __btrc_posix_stat_is_dir */
static int __btrc_posix_stat_is_dir(const struct stat* status) {
    return S_ISDIR(status->st_mode) ? 1 : 0;
}
/* btrc-runtime-helper:end __btrc_posix_stat_is_dir */
/* btrc-runtime-helper:begin __btrc_posix_stat_mode_perm */
static int __btrc_posix_stat_mode_perm(const struct stat* status) {
    return (int)(status->st_mode & (mode_t)0777);
}
/* btrc-runtime-helper:end __btrc_posix_stat_mode_perm */
/* btrc-runtime-helper:begin __btrc_posix_stat_mode */
static unsigned long long __btrc_posix_stat_mode(const struct stat* status) {
    return (unsigned long long)status->st_mode;
}
/* btrc-runtime-helper:end __btrc_posix_stat_mode */
/* btrc-runtime-helper:begin __btrc_posix_stat_uid */
static unsigned long long __btrc_posix_stat_uid(const struct stat* status) {
    return (unsigned long long)status->st_uid;
}
/* btrc-runtime-helper:end __btrc_posix_stat_uid */
/* btrc-runtime-helper:begin __btrc_posix_stat_size */
static long long __btrc_posix_stat_size(const struct stat* status) {
    return (long long)status->st_size;
}
/* btrc-runtime-helper:end __btrc_posix_stat_size */
/* btrc-runtime-helper:begin __btrc_posix_stat_nlink */
static long long __btrc_posix_stat_nlink(const struct stat* status) {
    return (long long)status->st_nlink;
}
/* btrc-runtime-helper:end __btrc_posix_stat_nlink */
/* btrc-runtime-helper:begin __btrc_posix_stat_same_identity */
static int __btrc_posix_stat_same_identity(const struct stat* left, const struct stat* right) {
    return (left->st_dev == right->st_dev && left->st_ino == right->st_ino) ? 1 : 0;
}
/* btrc-runtime-helper:end __btrc_posix_stat_same_identity */
/* btrc-runtime-helper:begin __btrc_posix_remove_empty_dir_at */
static int __btrc_posix_remove_empty_dir_at(int directory, const char* name) {
#if defined(_WIN32)
    (void)directory; (void)name;
    errno = ENOSYS;
    return -1;
#else
    return unlinkat(directory, name, AT_REMOVEDIR);
#endif
}
/* btrc-runtime-helper:end __btrc_posix_remove_empty_dir_at */
/* btrc-runtime-helper:begin __btrc_os_pid */
static int __btrc_os_pid(void) {
    return (int)getpid();
}
/* btrc-runtime-helper:end __btrc_os_pid */
/* btrc-runtime-helper:begin __btrc_posix_uid */
static int __btrc_posix_uid(void) {
#if defined(_WIN32)
    return 0;
#else
    return (int)getuid();
#endif
}
/* btrc-runtime-helper:end __btrc_posix_uid */
/* btrc-runtime-helper:begin __btrc_posix_euid */
static int __btrc_posix_euid(void) {
#if defined(_WIN32)
    return 0;
#else
    return (int)geteuid();
#endif
}
/* btrc-runtime-helper:end __btrc_posix_euid */
/* btrc-runtime-helper:begin __btrc_os_set_umask */
static int __btrc_os_set_umask(int mask) {
    return (int)umask((mode_t)mask);
}
/* btrc-runtime-helper:end __btrc_os_set_umask */
/* btrc-runtime-helper:begin __btrc_posix_disable_core_dumps */
static int __btrc_posix_disable_core_dumps(void) {
#if defined(_WIN32)
    return 1;
#else
    struct rlimit limit;
    limit.rlim_cur = 0;
    limit.rlim_max = 0;
    return setrlimit(RLIMIT_CORE, &limit) == 0 ? 1 : 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_disable_core_dumps */
/* btrc-runtime-helper:begin __btrc_posix_hostname */
static int __btrc_posix_hostname(char* buffer, int capacity) {
#if defined(_WIN32)
    (void)buffer; (void)capacity;
    return -1;
#else
    if (buffer == NULL || capacity <= 1) return -1;
    if (gethostname(buffer, (size_t)(capacity - 1)) != 0) return -1;
    buffer[capacity - 1] = '\0';
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_hostname */
/* btrc-runtime-helper:begin __btrc_os_current_directory */
static char* __btrc_os_current_directory(void) {
    int capacity = 256;
    char* buffer = (char*)malloc((size_t)capacity);
    if (buffer == NULL) return NULL;
    while (getcwd(buffer, (size_t)capacity) == NULL) {
        if (errno != ERANGE || capacity > 1073741823) {
            free(buffer);
            return NULL;
        }
        capacity *= 2;
        char* grown = (char*)realloc(buffer, (size_t)capacity);
        if (grown == NULL) {
            free(buffer);
            return NULL;
        }
        buffer = grown;
    }
    return buffer;
}
/* btrc-runtime-helper:end __btrc_os_current_directory */
/* btrc-runtime-helper:begin __btrc_os_program_name */
#if defined(__APPLE__)
#include <crt_externs.h>
#include <mach-o/dyld.h>
#endif
static char* __btrc_os_program_name(void) {
#if defined(_WIN32)
    return btrcWinProgramName();
#elif defined(__linux__)
    int open_flags = O_RDONLY;
#ifdef O_CLOEXEC
    open_flags |= O_CLOEXEC;
#endif
    int fd = open("/proc/self/cmdline", open_flags);
#ifndef O_CLOEXEC
    if (fd >= 0) (void)fcntl(fd, F_SETFD, FD_CLOEXEC);
#endif
    if (fd >= 0) {
        int capacity = 256;
        int length = 0;
        char* buffer = (char*)malloc((size_t)capacity);
        if (buffer == NULL) {
            close(fd);
            return NULL;
        }
        int saw_nul = 0;
        while (!saw_nul && capacity <= 1048576) {
            ssize_t got = read(fd, buffer + length, (size_t)(capacity - 1 - length));
            if (got < 0) {
                if (errno == EINTR) continue;
                break;
            }
            if (got == 0) break;
            int limit = length + (int)got;
            while (length < limit) {
                if (buffer[length] == '\0') {
                    saw_nul = 1;
                    break;
                }
                length++;
            }
            if (!saw_nul && length >= capacity - 1) {
                capacity *= 2;
                char* grown = (char*)realloc(buffer, (size_t)capacity);
                if (grown == NULL) {
                    free(buffer);
                    close(fd);
                    return NULL;
                }
                buffer = grown;
            }
        }
        close(fd);
        if (length > 0) {
            buffer[length] = '\0';
            return buffer;
        }
        free(buffer);
    }
    int exe_cap = 256;
    while (exe_cap >= 2 && exe_cap <= 1048576) {
        char* exe_buf = (char*)malloc((size_t)exe_cap);
        if (exe_buf == NULL) return NULL;
        ssize_t exe_len = readlink("/proc/self/exe", exe_buf, (size_t)(exe_cap - 1));
        if (exe_len < 0) {
            free(exe_buf);
            return NULL;
        }
        if (exe_len < (ssize_t)(exe_cap - 1)) {
            exe_buf[(int)exe_len] = '\0';
            return exe_buf;
        }
        free(exe_buf);
        exe_cap *= 2;
    }
    return NULL;
#elif defined(__APPLE__)
    char** arguments = *_NSGetArgv();
    if (arguments != NULL && arguments[0] != NULL) {
        size_t size = strlen(arguments[0]) + 1u;
        char* name = (char*)malloc(size);
        if (name != NULL) memcpy(name, arguments[0], size);
        return name;
    }
    uint32_t size = 0;
    (void)_NSGetExecutablePath(NULL, &size);
    if (size == 0 || size > 1048576u) return NULL;
    char* buffer = (char*)malloc((size_t)size);
    if (buffer == NULL) return NULL;
    if (_NSGetExecutablePath(buffer, &size) != 0) {
        free(buffer);
        return NULL;
    }
    return buffer;
#else
    return NULL;
#endif
}
/* btrc-runtime-helper:end __btrc_os_program_name */
/* btrc-runtime-helper:begin __btrc_os_set_env */
static int __btrc_os_set_env(const char* name, const char* value, int overwrite) {
    return setenv(name, value, overwrite) == 0 ? 1 : 0;
}
/* btrc-runtime-helper:end __btrc_os_set_env */
/* btrc-runtime-helper:begin __btrc_os_unset_env */
static int __btrc_os_unset_env(const char* name) {
    return unsetenv(name) == 0 ? 1 : 0;
}
/* btrc-runtime-helper:end __btrc_os_unset_env */
/* btrc-runtime-helper:begin __btrc_apple_preferred_languages */
#if defined(__APPLE__)
#include <dlfcn.h>
#endif
static size_t __btrc_apple_preferred_languages(char* buf, size_t cap) {
    if (buf == NULL || cap == 0u) return 0u;
    buf[0] = '\0';
#if defined(__APPLE__)
    void* cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_LAZY | RTLD_LOCAL);
    if (cf == NULL) return 0u;

    typedef const void* (*__btrc_cf_copy_preferred_fn)(void);
    typedef long (*__btrc_cf_array_count_fn)(const void*);
    typedef const void* (*__btrc_cf_array_value_fn)(const void*, long);
    typedef unsigned char (*__btrc_cf_string_cstr_fn)(const void*, char*, long, uint32_t);
    typedef void (*__btrc_cf_release_fn)(const void*);

    __btrc_cf_copy_preferred_fn copy_preferred = NULL;
    __btrc_cf_array_count_fn array_count = NULL;
    __btrc_cf_array_value_fn array_value = NULL;
    __btrc_cf_string_cstr_fn string_cstr = NULL;
    __btrc_cf_release_fn cf_release = NULL;

    void* sym_copy = dlsym(cf, "CFLocaleCopyPreferredLanguages");
    void* sym_count = dlsym(cf, "CFArrayGetCount");
    void* sym_value = dlsym(cf, "CFArrayGetValueAtIndex");
    void* sym_cstr = dlsym(cf, "CFStringGetCString");
    void* sym_release = dlsym(cf, "CFRelease");
    if (sym_copy == NULL || sym_count == NULL || sym_value == NULL || sym_cstr == NULL || sym_release == NULL)
        return 0u;
    memcpy(&copy_preferred, &sym_copy, sizeof(copy_preferred));
    memcpy(&array_count, &sym_count, sizeof(array_count));
    memcpy(&array_value, &sym_value, sizeof(array_value));
    memcpy(&string_cstr, &sym_cstr, sizeof(string_cstr));
    memcpy(&cf_release, &sym_release, sizeof(cf_release));

    const void* langs = copy_preferred();
    if (langs == NULL) return 0u;
    long count = array_count(langs);
    size_t used = 0u;
    for (long i = 0; i < count; i++) {
        const void* item = array_value(langs, i);
        if (item == NULL) continue;
        char tag[128];
        if (!string_cstr(item, tag, (long)sizeof(tag), 0x08000100u)) continue;
        size_t tlen = strlen(tag);
        if (tlen == 0u) continue;
        size_t need = tlen + (used > 0u ? 1u : 0u);
        if (used + need + 1u > cap) break;
        if (used > 0u) buf[used++] = '\n';
        memcpy(buf + used, tag, tlen);
        used += tlen;
        buf[used] = '\0';
    }
    cf_release(langs);
    return used;
#else
    return 0u;
#endif
}
/* btrc-runtime-helper:end __btrc_apple_preferred_languages */
/* btrc-runtime-helper:begin __btrc_posix_dir_open */
static DIR* __btrc_posix_dir_open(const char* path) {
#if defined(_WIN32)
    (void)path;
    return NULL;
#else
    return path == NULL ? NULL : opendir(path);
#endif
}
/* btrc-runtime-helper:end __btrc_posix_dir_open */
/* btrc-runtime-helper:begin __btrc_posix_dir_fdopen */
static DIR* __btrc_posix_dir_fdopen(int descriptor) {
#if defined(_WIN32)
    (void)descriptor;
    return NULL;
#else
    return fdopendir(descriptor);
#endif
}
/* btrc-runtime-helper:end __btrc_posix_dir_fdopen */
/* btrc-runtime-helper:begin __btrc_posix_flock */
static int __btrc_posix_flock(int descriptor, int operation) {
#if defined(_WIN32) || defined(__EMSCRIPTEN__)
    /* Emscripten's flock succeeds without locking anything; a page has no
     * other process to exclude, so it says the call is not there. */
    (void)descriptor; (void)operation;
    errno = ENOSYS;
    return -1;
#else
    return flock(descriptor, operation);
#endif
}
/* btrc-runtime-helper:end __btrc_posix_flock */
/* btrc-runtime-helper:begin __btrc_posix_total_memory_bytes */
#if defined(__APPLE__)
#include <sys/sysctl.h>
#endif
static unsigned long long __btrc_posix_total_memory_bytes(void) {
#if defined(_WIN32)
    return 0ULL;
#elif defined(__APPLE__)
    uint64_t memsize = 0ULL;
    size_t size = sizeof(memsize);
    if (sysctlbyname("hw.memsize", &memsize, &size, NULL, (size_t)0) == 0 && memsize > 0ULL) {
        return (unsigned long long)memsize;
    }
    return 0ULL;
#elif defined(_SC_PHYS_PAGES) && defined(_SC_PAGE_SIZE)
    long pages = sysconf(_SC_PHYS_PAGES);
    long page_size = sysconf(_SC_PAGE_SIZE);
    if (pages > 0L && page_size > 0L) {
        return (unsigned long long)pages * (unsigned long long)page_size;
    }
    return 0ULL;
#else
    return 0ULL;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_total_memory_bytes */
/* btrc-runtime-helper:begin __btrc_posix_desktop_open */
#if defined(__APPLE__)
#include <TargetConditionals.h>
#include <dlfcn.h>
#endif
#if defined(__linux__) && !defined(__ANDROID__)
typedef struct __BtrcDesktopDbusBuf {
    uint8_t data[4096];
    size_t len;
} __BtrcDesktopDbusBuf;

static void __btrc_dbus_align(__BtrcDesktopDbusBuf* b, size_t align) {
    while ((b->len % align) != 0u && b->len < sizeof(b->data)) {
        b->data[b->len++] = 0u;
    }
}

static void __btrc_dbus_u32(__BtrcDesktopDbusBuf* b, uint32_t v) {
    __btrc_dbus_align(b, 4u);
    if (b->len + 4u > sizeof(b->data)) return;
    b->data[b->len++] = (uint8_t)(v & 0xFFu);
    b->data[b->len++] = (uint8_t)((v >> 8) & 0xFFu);
    b->data[b->len++] = (uint8_t)((v >> 16) & 0xFFu);
    b->data[b->len++] = (uint8_t)((v >> 24) & 0xFFu);
}

static void __btrc_dbus_str(__BtrcDesktopDbusBuf* b, const char* s) {
    size_t n = strlen(s);
    __btrc_dbus_u32(b, (uint32_t)n);
    if (b->len + n + 1u > sizeof(b->data)) return;
    memcpy(b->data + b->len, s, n);
    b->len += n;
    b->data[b->len++] = 0u;
}

static void __btrc_dbus_sig(__BtrcDesktopDbusBuf* b, const char* s) {
    size_t n = strlen(s);
    if (b->len + n + 2u > sizeof(b->data)) return;
    b->data[b->len++] = (uint8_t)n;
    memcpy(b->data + b->len, s, n);
    b->len += n;
    b->data[b->len++] = 0u;
}

/* `len < sizeof` rather than `len + 1 > sizeof`: GCC 16 at -O3 lets len be
 * SIZE_MAX in the wrapped sum and reports the write at offset -1
 * (-Wstringop-overflow). align() never leaves len past the buffer. */
static void __btrc_dbus_hdr_str(__BtrcDesktopDbusBuf* b, uint8_t code, const char* sig, const char* val) {
    __btrc_dbus_align(b, 8u);
    if (b->len >= sizeof(b->data)) return;
    b->data[b->len++] = code;
    __btrc_dbus_sig(b, sig);
    if (sig[0] == 'g') __btrc_dbus_sig(b, val);
    else __btrc_dbus_str(b, val);
}

static void __btrc_dbus_hdr_u32(__BtrcDesktopDbusBuf* b, uint8_t code, uint32_t val) {
    __btrc_dbus_align(b, 8u);
    if (b->len >= sizeof(b->data)) return;
    b->data[b->len++] = code;
    __btrc_dbus_sig(b, "u");
    __btrc_dbus_u32(b, val);
}

static int __btrc_dbus_send_all(int fd, const void* buf, size_t len, int attach_fd) {
    const uint8_t* ptr = (const uint8_t*)buf;
    size_t sent = 0u;
    int fd_sent = (attach_fd < 0) ? 1 : 0;
    int send_flags = 0;
#ifdef MSG_NOSIGNAL
    send_flags = MSG_NOSIGNAL;
#endif
    while (sent < len) {
        struct pollfd pfd;
        pfd.fd = fd;
        pfd.events = POLLOUT;
        pfd.revents = 0;
        if (poll(&pfd, 1, 2000) <= 0) return 0;
        struct msghdr msg;
        memset(&msg, 0, sizeof(msg));
        struct iovec iov;
        iov.iov_base = (void*)(ptr + sent);
        iov.iov_len = len - sent;
        msg.msg_iov = &iov;
        msg.msg_iovlen = 1;
        union {
            char buf[CMSG_SPACE(sizeof(int))];
            struct cmsghdr align;
        } ctrl;
        if (!fd_sent) {
            memset(&ctrl, 0, sizeof(ctrl));
            msg.msg_control = ctrl.buf;
            msg.msg_controllen = sizeof(ctrl.buf);
            struct cmsghdr* cmsg = CMSG_FIRSTHDR(&msg);
            cmsg->cmsg_level = SOL_SOCKET;
            cmsg->cmsg_type = SCM_RIGHTS;
            cmsg->cmsg_len = CMSG_LEN(sizeof(int));
            memcpy(CMSG_DATA(cmsg), &attach_fd, sizeof(int));
        }
        ssize_t n = sendmsg(fd, &msg, send_flags);
        if (n < 0) {
            if (errno == EINTR) continue;
            return 0;
        }
        if (n == 0) return 0;
        fd_sent = 1;
        sent += (size_t)n;
    }
    return 1;
}

static int __btrc_dbus_read_line(int fd, char* out, size_t cap) {
    size_t used = 0u;
    while (used + 1u < cap) {
        struct pollfd pfd;
        pfd.fd = fd;
        pfd.events = POLLIN;
        pfd.revents = 0;
        if (poll(&pfd, 1, 2000) <= 0) return 0;
        char ch = 0;
        ssize_t n = recv(fd, &ch, 1u, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return 0;
        out[used++] = ch;
        if (ch == '\n') {
            out[used] = '\0';
            return 1;
        }
    }
    return 0;
}

static int __btrc_dbus_read_reply(int fd, uint32_t expected_serial) {
    for (int attempt = 0; attempt < 8; attempt++) {
        uint8_t hdr[16];
        size_t got = 0u;
        while (got < 16u) {
            struct pollfd pfd;
            pfd.fd = fd;
            pfd.events = POLLIN;
            pfd.revents = 0;
            if (poll(&pfd, 1, 2000) <= 0) return 0;
            ssize_t n = recv(fd, hdr + got, 16u - got, 0);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) return 0;
            got += (size_t)n;
        }
        uint8_t msg_type = hdr[1];
        uint32_t body_len = (uint32_t)hdr[4] | ((uint32_t)hdr[5] << 8)
            | ((uint32_t)hdr[6] << 16) | ((uint32_t)hdr[7] << 24);
        uint32_t fields_len = (uint32_t)hdr[12] | ((uint32_t)hdr[13] << 8)
            | ((uint32_t)hdr[14] << 16) | ((uint32_t)hdr[15] << 24);
        size_t padded_fields = (fields_len + 7u) & ~(size_t)7u;
        size_t remain = padded_fields + (size_t)body_len;
        if (remain > 65536u) return 0;
        uint8_t* payload = remain > 0u ? (uint8_t*)malloc(remain) : NULL;
        if (remain > 0u && payload == NULL) return 0;
        size_t r = 0u;
        while (r < remain) {
            struct pollfd pfd;
            pfd.fd = fd;
            pfd.events = POLLIN;
            pfd.revents = 0;
            if (poll(&pfd, 1, 2000) <= 0) { free(payload); return 0; }
            ssize_t n = recv(fd, payload + r, remain - r, 0);
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) { free(payload); return 0; }
            r += (size_t)n;
        }
        uint32_t reply_serial = 0u;
        size_t off = 0u;
        while (off + 4u <= fields_len && payload != NULL) {
            off = (off + 7u) & ~(size_t)7u;
            if (off + 3u > fields_len) break;
            uint8_t code = payload[off++];
            uint8_t slen = payload[off++];
            if (off + slen + 1u > fields_len) break;
            char sig0 = (char)payload[off];
            off += (size_t)slen + 1u;
            if (sig0 == 'u') {
                off = (off + 3u) & ~(size_t)3u;
                if (off + 4u > fields_len) break;
                uint32_t v = (uint32_t)payload[off] | ((uint32_t)payload[off + 1u] << 8)
                    | ((uint32_t)payload[off + 2u] << 16) | ((uint32_t)payload[off + 3u] << 24);
                if (code == 5u) reply_serial = v;
                off += 4u;
            } else if (sig0 == 's' || sig0 == 'o') {
                off = (off + 3u) & ~(size_t)3u;
                if (off + 4u > fields_len) break;
                uint32_t nlen = (uint32_t)payload[off] | ((uint32_t)payload[off + 1u] << 8)
                    | ((uint32_t)payload[off + 2u] << 16) | ((uint32_t)payload[off + 3u] << 24);
                off += 4u + (size_t)nlen + 1u;
            } else if (sig0 == 'g') {
                uint8_t glen = payload[off++];
                off += (size_t)glen + 1u;
            } else {
                break;
            }
        }
        free(payload);
        if (reply_serial == expected_serial) return msg_type == 2u ? 1 : 0;
    }
    return 0;
}

static int __btrc_dbus_build_and_send(
        int fd, uint32_t serial, const char* dest, const char* path,
        const char* iface, const char* member, const char* sig,
        const __BtrcDesktopDbusBuf* body, int attach_fd) {
    __BtrcDesktopDbusBuf fields;
    fields.len = 0u;
    __btrc_dbus_hdr_str(&fields, 1u, "o", path);
    __btrc_dbus_hdr_str(&fields, 2u, "s", iface);
    __btrc_dbus_hdr_str(&fields, 3u, "s", member);
    __btrc_dbus_hdr_str(&fields, 6u, "s", dest);
    if (sig != NULL && sig[0] != '\0') __btrc_dbus_hdr_str(&fields, 8u, "g", sig);
    if (attach_fd >= 0) __btrc_dbus_hdr_u32(&fields, 9u, 1u);
    __BtrcDesktopDbusBuf msg;
    msg.len = 0u;
    msg.data[msg.len++] = 'l';
    msg.data[msg.len++] = 1u;
    msg.data[msg.len++] = 0u;
    msg.data[msg.len++] = 1u;
    uint32_t body_len = body != NULL ? (uint32_t)body->len : 0u;
    __btrc_dbus_u32(&msg, body_len);
    __btrc_dbus_u32(&msg, serial);
    __btrc_dbus_u32(&msg, (uint32_t)fields.len);
    if (msg.len + fields.len + 8u + body_len > sizeof(msg.data)) return 0;
    memcpy(msg.data + msg.len, fields.data, fields.len);
    msg.len += fields.len;
    __btrc_dbus_align(&msg, 8u);
    if (body_len > 0u) {
        memcpy(msg.data + msg.len, body->data, body_len);
        msg.len += body_len;
    }
    return __btrc_dbus_send_all(fd, msg.data, msg.len, attach_fd);
}

static int __btrc_dbus_connect_session(int want_unix_fds) {
    char sock_path[4096];
    sock_path[0] = '\0';
    const char* addr = getenv("DBUS_SESSION_BUS_ADDRESS");
    if (addr != NULL) {
        const char* p = strstr(addr, "unix:path=");
        if (p != NULL) {
            p += 10;
            size_t i = 0u;
            while (p[i] != '\0' && p[i] != ',' && p[i] != ';' && i + 1u < sizeof(sock_path)) {
                sock_path[i] = p[i];
                i++;
            }
            sock_path[i] = '\0';
        }
    }
    if (sock_path[0] == '\0') {
        const char* xdg = getenv("XDG_RUNTIME_DIR");
        if (xdg == NULL || xdg[0] == '\0') return -1;
        snprintf(sock_path, sizeof(sock_path), "%s/bus", xdg);
    }
    int sock_type = SOCK_STREAM;
#ifdef SOCK_CLOEXEC
    sock_type |= SOCK_CLOEXEC;
#endif
    int fd = socket(AF_UNIX, sock_type, 0);
    if (fd < 0) return -1;
#ifndef SOCK_CLOEXEC
    (void)fcntl(fd, F_SETFD, FD_CLOEXEC);
#endif
    struct sockaddr_un sa;
    memset(&sa, 0, sizeof(sa));
    sa.sun_family = AF_UNIX;
    if (strlen(sock_path) >= sizeof(sa.sun_path)) { close(fd); return -1; }
    strcpy(sa.sun_path, sock_path);
    if (connect(fd, (struct sockaddr*)&sa, sizeof(sa)) != 0) { close(fd); return -1; }
    char uid_dec[32];
    snprintf(uid_dec, sizeof(uid_dec), "%lu", (unsigned long)geteuid());
    char uid_hex[65];
    size_t uid_len = strlen(uid_dec);
    for (size_t i = 0u; i < uid_len; i++) {
        snprintf(uid_hex + i * 2u, 3u, "%02x", (unsigned int)(unsigned char)uid_dec[i]);
    }
    char auth_buf[128];
    auth_buf[0] = '\0';
    int auth_n = snprintf(auth_buf + 1, sizeof(auth_buf) - 1u, "AUTH EXTERNAL %s\r\n", uid_hex);
    if (auth_n <= 0 || !__btrc_dbus_send_all(fd, auth_buf, (size_t)auth_n + 1u, -1)) {
        close(fd); return -1;
    }
    char line[256];
    if (!__btrc_dbus_read_line(fd, line, sizeof(line)) || strncmp(line, "OK ", 3u) != 0) {
        close(fd); return -1;
    }
    if (want_unix_fds) {
        const char* neg = "NEGOTIATE_UNIX_FD\r\n";
        if (!__btrc_dbus_send_all(fd, neg, strlen(neg), -1)
                || !__btrc_dbus_read_line(fd, line, sizeof(line))
                || strncmp(line, "AGREE_UNIX_FD", 13u) != 0) {
            close(fd); return -1;
        }
    }
    const char* begin = "BEGIN\r\n";
    if (!__btrc_dbus_send_all(fd, begin, strlen(begin), -1)) { close(fd); return -1; }
    if (!__btrc_dbus_build_and_send(fd, 1u, "org.freedesktop.DBus", "/org/freedesktop/DBus",
            "org.freedesktop.DBus", "Hello", NULL, NULL, -1)
            || !__btrc_dbus_read_reply(fd, 1u)) {
        close(fd); return -1;
    }
    return fd;
}

static int __btrc_encode_file_uri(const char* path, char* out, size_t cap) {
    static const char hex[] = "0123456789ABCDEF";
    const char* prefix = "file://";
    size_t plen = strlen(prefix);
    if (plen + 1u >= cap) return 0;
    memcpy(out, prefix, plen);
    size_t used = plen;
    for (const unsigned char* p = (const unsigned char*)path; *p != '\0'; p++) {
        unsigned char c = *p;
        int safe = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')
            || c == '/' || c == '-' || c == '_' || c == '.' || c == '~';
        if (safe) {
            if (used + 2u > cap) return 0;
            out[used++] = (char)c;
        } else {
            if (used + 4u > cap) return 0;
            out[used++] = '%';
            out[used++] = hex[(c >> 4) & 0x0Fu];
            out[used++] = hex[c & 0x0Fu];
        }
    }
    out[used] = '\0';
    return 1;
}
#endif
static int __btrc_posix_desktop_open(const char* path, int reveal) {
    if (path == NULL || path[0] == '\0') return 0;
#if defined(__APPLE__) && !TARGET_OS_IPHONE
    char resolved[4096];
    if (realpath(path, resolved) == NULL) return 0;
    struct stat st;
    if (stat(resolved, &st) != 0) return 0;
    void* objc_lib = dlopen("/usr/lib/libobjc.A.dylib", RTLD_LAZY | RTLD_LOCAL);
    void* foundation_lib = dlopen("/System/Library/Frameworks/Foundation.framework/Foundation", RTLD_LAZY | RTLD_LOCAL);
    if (objc_lib == NULL || foundation_lib == NULL) return 0;
    void* get_class_sym = dlsym(objc_lib, "objc_getClass");
    void* sel_reg_sym = dlsym(objc_lib, "sel_registerName");
    void* msg_send_sym = dlsym(objc_lib, "objc_msgSend");
    if (get_class_sym == NULL || sel_reg_sym == NULL || msg_send_sym == NULL) return 0;
    typedef void* (*__btrc_objc_get_class_fn)(const char*);
    typedef void* (*__btrc_sel_reg_fn)(const char*);
    typedef void* (*__btrc_msg_id0_fn)(void*, void*);
    typedef void* (*__btrc_msg_id1_fn)(void*, void*, void*);
    typedef void* (*__btrc_msg_idcstr_fn)(void*, void*, const char*);
    typedef signed char (*__btrc_msg_bool0_fn)(void*, void*);
    typedef signed char (*__btrc_msg_bool1_fn)(void*, void*, void*);
    typedef void (*__btrc_msg_void0_fn)(void*, void*);
    typedef void (*__btrc_msg_void1_fn)(void*, void*, void*);
    __btrc_objc_get_class_fn get_class_fn = NULL;
    __btrc_sel_reg_fn sel_reg_fn = NULL;
    __btrc_msg_id0_fn msg_id0 = NULL;
    __btrc_msg_id1_fn msg_id1 = NULL;
    __btrc_msg_idcstr_fn msg_idcstr = NULL;
    __btrc_msg_bool0_fn msg_bool0 = NULL;
    __btrc_msg_bool1_fn msg_bool1 = NULL;
    __btrc_msg_void0_fn msg_void0 = NULL;
    __btrc_msg_void1_fn msg_void1 = NULL;
    memcpy(&get_class_fn, &get_class_sym, sizeof(get_class_fn));
    memcpy(&sel_reg_fn, &sel_reg_sym, sizeof(sel_reg_fn));
    memcpy(&msg_id0, &msg_send_sym, sizeof(msg_id0));
    memcpy(&msg_id1, &msg_send_sym, sizeof(msg_id1));
    memcpy(&msg_idcstr, &msg_send_sym, sizeof(msg_idcstr));
    memcpy(&msg_bool0, &msg_send_sym, sizeof(msg_bool0));
    memcpy(&msg_bool1, &msg_send_sym, sizeof(msg_bool1));
    memcpy(&msg_void0, &msg_send_sym, sizeof(msg_void0));
    memcpy(&msg_void1, &msg_send_sym, sizeof(msg_void1));
    void* pool_cls = get_class_fn("NSAutoreleasePool");
    void* str_cls = get_class_fn("NSString");
    void* url_cls = get_class_fn("NSURL");
    void* arr_cls = get_class_fn("NSArray");
    void* bundle_cls = get_class_fn("NSBundle");
    if (pool_cls == NULL || str_cls == NULL || url_cls == NULL || arr_cls == NULL || bundle_cls == NULL) return 0;
    void* pool = msg_id0(msg_id0(pool_cls, sel_reg_fn("alloc")), sel_reg_fn("init"));
    int ok = 0;
    void* ws_cls = get_class_fn("NSWorkspace");
    if (ws_cls == NULL) {
        void* appkit_path = msg_idcstr(str_cls, sel_reg_fn("stringWithUTF8String:"), "/System/Library/Frameworks/AppKit.framework");
        void* bundle = appkit_path != NULL ? msg_id1(bundle_cls, sel_reg_fn("bundleWithPath:"), appkit_path) : NULL;
        if (bundle != NULL && msg_bool0(bundle, sel_reg_fn("load")) != 0) ws_cls = get_class_fn("NSWorkspace");
    }
    if (ws_cls != NULL) {
        void* workspace = msg_id0(ws_cls, sel_reg_fn("sharedWorkspace"));
        void* path_str = msg_idcstr(str_cls, sel_reg_fn("stringWithUTF8String:"), resolved);
        void* file_url = path_str != NULL ? msg_id1(url_cls, sel_reg_fn("fileURLWithPath:"), path_str) : NULL;
        if (workspace != NULL && file_url != NULL) {
            if (reveal) {
                void* urls = msg_id1(arr_cls, sel_reg_fn("arrayWithObject:"), file_url);
                if (urls != NULL) {
                    msg_void1(workspace, sel_reg_fn("activateFileViewerSelectingURLs:"), urls);
                    ok = 1;
                }
            } else {
                ok = msg_bool1(workspace, sel_reg_fn("openURL:"), file_url) != 0 ? 1 : 0;
            }
        }
    }
    if (pool != NULL) msg_void0(pool, sel_reg_fn("drain"));
    return ok;
#elif defined(__linux__) && !defined(__ANDROID__)
    char resolved[4096];
    if (realpath(path, resolved) == NULL) return 0;
    if (!reveal) {
        int open_flags = O_RDONLY;
#ifdef O_CLOEXEC
        open_flags |= O_CLOEXEC;
#endif
        int file_fd = open(resolved, open_flags);
        if (file_fd < 0) return 0;
#ifndef O_CLOEXEC
        (void)fcntl(file_fd, F_SETFD, FD_CLOEXEC);
#endif
        int bus_fd = __btrc_dbus_connect_session(1);
        if (bus_fd < 0) { close(file_fd); return 0; }
        __BtrcDesktopDbusBuf body;
        body.len = 0u;
        __btrc_dbus_str(&body, "");
        __btrc_dbus_u32(&body, 0u);
        __btrc_dbus_u32(&body, 0u);
        int ok = __btrc_dbus_build_and_send(bus_fd, 2u, "org.freedesktop.portal.Desktop",
            "/org/freedesktop/portal/desktop", "org.freedesktop.portal.OpenURI",
            "OpenFile", "sha{sv}", &body, file_fd) && __btrc_dbus_read_reply(bus_fd, 2u);
        close(file_fd);
        close(bus_fd);
        return ok;
    } else {
        char uri[4096 * 3];
        if (!__btrc_encode_file_uri(resolved, uri, sizeof(uri))) return 0;
        int bus_fd = __btrc_dbus_connect_session(0);
        if (bus_fd < 0) return 0;
        __BtrcDesktopDbusBuf arr;
        arr.len = 0u;
        __btrc_dbus_str(&arr, uri);
        __BtrcDesktopDbusBuf body;
        body.len = 0u;
        __btrc_dbus_u32(&body, (uint32_t)arr.len);
        if (body.len + arr.len < sizeof(body.data)) {
            memcpy(body.data + body.len, arr.data, arr.len);
            body.len += arr.len;
        }
        __btrc_dbus_str(&body, "");
        int ok = __btrc_dbus_build_and_send(bus_fd, 2u, "org.freedesktop.FileManager1",
            "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1",
            "ShowItems", "ass", &body, -1) && __btrc_dbus_read_reply(bus_fd, 2u);
        close(bus_fd);
        return ok;
    }
#else
    (void)reveal;
    return 0;
#endif
}
/* btrc-runtime-helper:end __btrc_posix_desktop_open */
