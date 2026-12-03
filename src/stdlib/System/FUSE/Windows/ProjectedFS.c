#include "../Native/Host.h"
#include "ProjectedFS.h"
#include <aclapi.h>
#include <objbase.h>
#include <stdio.h>
#include <wchar.h>
typedef PRJ_NAMESPACE_VIRTUALIZATION_CONTEXT Context;
typedef PRJ_DIR_ENTRY_BUFFER_HANDLE DirectoryBuffer;
static struct {
    HRESULT(WINAPI *mark)(PCWSTR, PCWSTR, const PRJ_PLACEHOLDER_VERSION_INFO *, const GUID *);
    HRESULT(WINAPI *start)(PCWSTR, const PRJ_CALLBACKS *, const void *, const PRJ_STARTVIRTUALIZING_OPTIONS *,
                           Context *);
    void(WINAPI *stop)(Context);
    HRESULT(WINAPI *info)(Context, PRJ_VIRTUALIZATION_INSTANCE_INFO *);
    HRESULT(WINAPI *fill)(PCWSTR, PRJ_FILE_BASIC_INFO *, DirectoryBuffer);
    BOOLEAN(WINAPI *match)(PCWSTR, PCWSTR);
    int(WINAPI *compare)(PCWSTR, PCWSTR);
    HRESULT(WINAPI *placeholder)(Context, PCWSTR, const PRJ_PLACEHOLDER_INFO *, UINT32);
    HRESULT(WINAPI *write)(Context, const GUID *, void *, UINT64, UINT32);
    void *(WINAPI *alloc)(Context, size_t);
    void(WINAPI *release)(void *);
    HRESULT(WINAPI *remove)(Context, PCWSTR, PRJ_UPDATE_TYPES, PRJ_UPDATE_FAILURE_CAUSES *);
    HRESULT(WINAPI *state)(PCWSTR, PRJ_FILE_STATE *);
} api;
static INIT_ONCE loadOnce = INIT_ONCE_STATIC_INIT;
static BOOL CALLBACK loadAPI(PINIT_ONCE once, PVOID param, PVOID *context) {
    (void)once;
    (void)param;
    (void)context;
    HMODULE lib = LoadLibraryExW(L"ProjectedFSLib.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!lib)
        return FALSE;
#define LOAD(field, symbol)                                                                                            \
    do {                                                                                                               \
        FARPROC entry = GetProcAddress(lib, symbol);                                                                   \
        if (!entry) {                                                                                                  \
            FreeLibrary(lib);                                                                                          \
            return FALSE;                                                                                              \
        }                                                                                                              \
        memcpy(&api.field, &entry, sizeof(entry));                                                                     \
    } while (0)
    LOAD(mark, "PrjMarkDirectoryAsPlaceholder");
    LOAD(start, "PrjStartVirtualizing");
    LOAD(stop, "PrjStopVirtualizing");
    LOAD(info, "PrjGetVirtualizationInstanceInfo");
    LOAD(fill, "PrjFillDirEntryBuffer");
    LOAD(match, "PrjFileNameMatch");
    LOAD(compare, "PrjFileNameCompare");
    LOAD(placeholder, "PrjWritePlaceholderInfo");
    LOAD(write, "PrjWriteFileData");
    LOAD(alloc, "PrjAllocateAlignedBuffer");
    LOAD(release, "PrjFreeAlignedBuffer");
    LOAD(remove, "PrjDeleteFile");
#undef LOAD
    FARPROC stateEntry = GetProcAddress(lib, "PrjGetOnDiskFileState");
    if (stateEntry)
        memcpy(&api.state, &stateEntry, sizeof(stateEntry));
    return TRUE;
}
int btrcFSSupported(void) { return InitOnceExecuteOnce(&loadOnce, loadAPI, NULL, NULL) != 0; }
struct Entry {
    WCHAR *name;
    PRJ_FILE_BASIC_INFO info;
};
struct Enumeration {
    GUID id;
    struct Entry *entries;
    size_t count, capacity, position;
    WCHAR *pattern;
    struct Enumeration *next;
};
struct Remembered {
    long node;
    WCHAR *path;
    struct Remembered *next;
};
struct BtrcFSPlatform {
    Context context;
    DWORD alignment;
    SRWLOCK enumerations, paths;
    struct Enumeration *first;
    struct Remembered *known;
};
static WCHAR *wide(const char *text) {
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, NULL, 0);
    WCHAR *out = n ? calloc(n, sizeof(*out)) : NULL;
    if (out && !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, out, n)) {
        free(out);
        out = NULL;
    }
    return out;
}
static char *utf8(PCWSTR text) {
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text, -1, NULL, 0, NULL, NULL);
    char *out = n ? malloc(n) : NULL;
    if (out && !WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, text, -1, out, n, NULL, NULL)) {
        free(out);
        out = NULL;
    }
    return out;
}
static HRESULT status(int e) {
    switch (e) {
    case 0:
        return S_OK;
    case ENOENT:
        return HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND);
    case ENOTDIR:
        return HRESULT_FROM_WIN32(ERROR_DIRECTORY);
    case EACCES:
    case EPERM:
        return E_ACCESSDENIED;
    case ENOMEM:
        return E_OUTOFMEMORY;
    case EINVAL:
        return E_INVALIDARG;
    case ENOTSUP:
        return HRESULT_FROM_WIN32(ERROR_NOT_SUPPORTED);
    case EOVERFLOW:
        return HRESULT_FROM_WIN32(ERROR_ARITHMETIC_OVERFLOW);
    case ENOTCONN:
        return HRESULT_FROM_WIN32(ERROR_OPERATION_ABORTED);
    default:
        return HRESULT_FROM_WIN32(ERROR_GEN_FAILURE);
    }
}
static int nativeError(HRESULT hr) {
    if (SUCCEEDED(hr))
        return 0;
    switch (HRESULT_CODE(hr)) {
    case ERROR_ACCESS_DENIED:
        return EACCES;
    case ERROR_ALREADY_EXISTS:
    case ERROR_FILE_EXISTS:
        return EEXIST;
    case ERROR_FILE_NOT_FOUND:
    case ERROR_PATH_NOT_FOUND:
        return ENOENT;
    case ERROR_SHARING_VIOLATION:
    case ERROR_BUSY:
        return EBUSY;
    case ERROR_NOT_SUPPORTED:
    case ERROR_INVALID_FUNCTION:
        return ENOTSUP;
    case ERROR_INVALID_PARAMETER:
        return EINVAL;
    case ERROR_DISK_FULL:
        return ENOSPC;
    default:
        return EIO;
    }
}
static int request(const PRJ_CALLBACK_DATA *d, BtrcFSRequest q, BtrcFSResult *result) {
    q.process = (int)d->TriggeringProcessId;
    q.user = q.group = -1;
    BtrcFSResult ignored;
    int e = btrcFSDispatch(d->InstanceContext, &q, result ? result : &ignored);
    if (!result)
        free(ignored.data);
    return e;
}
static void forget(const PRJ_CALLBACK_DATA *d, long node) {
    if (node != 1)
        request(d, (BtrcFSRequest){.operation = BTRC_FS_FORGET, .node = node, .count = 1}, NULL);
}
static int remember(struct BtrcFSPlatform *p, long node, PCWSTR path) {
    AcquireSRWLockExclusive(&p->paths);
    for (struct Remembered *row = p->known; row; row = row->next)
        if (!api.compare(row->path, path)) {
            row->node = node;
            ReleaseSRWLockExclusive(&p->paths);
            return 0;
        }
    struct Remembered *row = malloc(sizeof(*row));
    if (!row || !(row->path = _wcsdup(path))) {
        free(row);
        ReleaseSRWLockExclusive(&p->paths);
        return ENOMEM;
    }
    row->node = node;
    row->next = p->known;
    p->known = row;
    ReleaseSRWLockExclusive(&p->paths);
    return 0;
}
static int resolve(const PRJ_CALLBACK_DATA *d, long *node, BtrcFSAttributes *attr) {
    *node = 1;
    char *path = utf8(d->FilePathName);
    if (!path)
        return EINVAL;
    int error = 0;
    BtrcFSResult res;
    if (!*path) {
        error = request(d, (BtrcFSRequest){.operation = BTRC_FS_ATTRIBUTES, .node = 1}, &res);
        if (!error)
            *attr = res.reply.attributes;
        free(res.data);
    }
    for (char *part = path; *part && !error;) {
        char *end = strchr(part, '\\');
        if (end)
            *end = 0;
        if (!*part || !strcmp(part, "..") || !strcmp(part, ".") || strpbrk(part, "/:")) {
            error = EINVAL;
            break;
        }
        error = request(d, (BtrcFSRequest){.operation = BTRC_FS_LOOKUP, .node = *node, .name = part}, &res);
        if (!error) {
            forget(d, *node);
            *node = res.reply.node;
            *attr = res.reply.attributes;
            if (!*node)
                error = EIO;
        }
        free(res.data);
        if (!end)
            break;
        part = end + 1;
    }
    if (!error)
        error = remember(((BtrcFSHost)d->InstanceContext)->platform, *node, d->FilePathName);
    free(path);
    if (error)
        forget(d, *node);
    return error;
}
static LARGE_INTEGER timestamp(long seconds, long ns) {
    LARGE_INTEGER result;
    result.QuadPart = ((LONGLONG)seconds + 11644473600LL) * 10000000LL + ns / 100;
    return result;
}
static int basic(BtrcFSAttributes a, PRJ_FILE_BASIC_INFO *out) {
    if (a.kind != 8 && a.kind != 4)
        return ENOTSUP;
    if (a.size < 0)
        return EINVAL;
    *out = (PRJ_FILE_BASIC_INFO){0};
    out->IsDirectory = a.kind == 4;
    out->FileSize = out->IsDirectory ? 0 : a.size;
    out->FileAttributes = out->IsDirectory ? FILE_ATTRIBUTE_DIRECTORY : FILE_ATTRIBUTE_READONLY;
    out->CreationTime = out->ChangeTime = timestamp(a.changed, a.changedNanos);
    out->LastAccessTime = timestamp(a.accessed, a.accessedNanos);
    out->LastWriteTime = timestamp(a.modified, a.modifiedNanos);
    return 0;
}
static HRESULT CALLBACK placeholder(const PRJ_CALLBACK_DATA *d) {
    long node;
    BtrcFSAttributes a;
    int e = resolve(d, &node, &a);
    if (e)
        return status(e);
    PRJ_PLACEHOLDER_INFO info = {0};
    e = basic(a, &info.FileBasicInfo);
    memcpy(info.VersionInfo.ContentID, &node, sizeof(node));
    memcpy(info.VersionInfo.ContentID + sizeof(node), &a.modified, sizeof(a.modified));
    HRESULT hr =
        e ? status(e) : api.placeholder(d->NamespaceVirtualizationContext, d->FilePathName, &info, sizeof(info));
    forget(d, node);
    return hr;
}
static HRESULT CALLBACK hydrate(const PRJ_CALLBACK_DATA *d, UINT64 off, UINT32 len) {
    if (off > (UINT64)LONG_MAX || len > (UINT64)LONG_MAX - off)
        return status(EOVERFLOW);
    long node;
    BtrcFSAttributes a;
    int e = resolve(d, &node, &a);
    if (e)
        return status(e);
    BtrcFSResult res;
    e = request(d, (BtrcFSRequest){.operation = BTRC_FS_OPEN, .node = node}, &res);
    long handle = res.reply.handle;
    free(res.data);
    if (e) {
        forget(d, node);
        return status(e);
    }
    struct BtrcFSPlatform *p = ((BtrcFSHost)d->InstanceContext)->platform;
    DWORD align = p->alignment ? p->alignment : 1;
    DWORD piece = (BtrcFSMaxData / align) * align;
    HRESULT hr = piece ? S_OK : E_INVALIDARG;
    void *buffer = SUCCEEDED(hr) && len ? api.alloc(d->NamespaceVirtualizationContext, piece) : NULL;
    if (len && !buffer && SUCCEEDED(hr))
        hr = E_OUTOFMEMORY;
    while (len && SUCCEEDED(hr)) {
        DWORD n = len < piece ? len : piece;
        e = request(
            d,
            (BtrcFSRequest){
                .operation = BTRC_FS_READ, .node = node, .handle = handle, .offset = (long)off, .amount = (int)n},
            &res);
        if (e || res.size != (int)n)
            hr = status(e ? e : EIO);
        else {
            memcpy(buffer, res.data, n);
            hr = api.write(d->NamespaceVirtualizationContext, &d->DataStreamId, buffer, off, n);
        }
        free(res.data);
        off += n;
        len -= n;
    }
    if (buffer)
        api.release(buffer);
    e = request(d, (BtrcFSRequest){.operation = BTRC_FS_CLOSE, .node = node, .handle = handle}, NULL);
    forget(d, node);
    return FAILED(hr) ? hr : status(e);
}
static void clear(struct Enumeration *s) {
    for (size_t i = 0; i < s->count; i++)
        free(s->entries[i].name);
    free(s->entries);
    free(s->pattern);
    s->entries = NULL;
    s->pattern = NULL;
    s->count = s->capacity = s->position = 0;
}
static int compareEntries(const void *lhs, const void *rhs) {
    return api.compare(((const struct Entry *)lhs)->name, ((const struct Entry *)rhs)->name);
}
static int append(struct Enumeration *s, const PRJ_CALLBACK_DATA *d, long parent, const BtrcFSDirEntry *row) {
    if (!strcmp(row->name, ".") || !strcmp(row->name, ".."))
        return 0;
    if (strpbrk(row->name, "/\\:"))
        return EINVAL;
    BtrcFSResult res;
    int e = request(d, (BtrcFSRequest){.operation = BTRC_FS_LOOKUP, .node = parent, .name = row->name}, &res);
    if (e == ENOENT)
        return 0;
    if (e)
        return e;
    struct Entry entry = {0};
    e = basic(res.reply.attributes, &entry.info);
    forget(d, res.reply.node);
    free(res.data);
    if (e == ENOTSUP)
        return 0;
    if (e)
        return e;
    if (!(entry.name = wide(row->name)))
        return EINVAL;
    if (s->count == s->capacity) {
        size_t capacity = s->capacity ? s->capacity * 2 : 16;
        if (capacity < s->capacity || capacity > SIZE_MAX / sizeof(entry)) {
            free(entry.name);
            return ENOMEM;
        }
        void *entries = realloc(s->entries, capacity * sizeof(entry));
        if (!entries) {
            free(entry.name);
            return ENOMEM;
        }
        s->entries = entries;
        s->capacity = capacity;
    }
    s->entries[s->count++] = entry;
    return 0;
}
static int snapshot(struct Enumeration *s, const PRJ_CALLBACK_DATA *d, PCWSTR pattern) {
    clear(s);
    long node;
    BtrcFSAttributes a;
    int e = resolve(d, &node, &a);
    if (e)
        return e;
    BtrcFSResult res;
    e = request(d, (BtrcFSRequest){.operation = BTRC_FS_OPEN_DIR, .node = node}, &res);
    long handle = res.reply.handle;
    free(res.data);
    if (!e) {
        long offset = 0;
        for (;;) {
            e = request(d, (BtrcFSRequest){.operation = BTRC_FS_LIST, .node = node, .handle = handle, .offset = offset},
                        &res);
            if (e || !res.size) {
                free(res.data);
                break;
            }
            BtrcFSDirEntry *rows = (BtrcFSDirEntry *)res.data;
            int n = res.size / (int)sizeof(*rows);
            long previous = offset;
            for (int i = 0; i < n && !e; i++) {
                e = append(s, d, node, &rows[i]);
                offset = rows[i].next;
            }
            free(res.data);
            if (offset == previous && !e)
                e = EIO;
            if (e)
                break;
        }
        int closed = request(d, (BtrcFSRequest){.operation = BTRC_FS_CLOSE_DIR, .node = node, .handle = handle}, NULL);
        if (!e)
            e = closed;
    }
    forget(d, node);
    if (!e) {
        if (s->count > 1)
            qsort(s->entries, s->count, sizeof(*s->entries), compareEntries);
        for (size_t i = 1; i < s->count; i++)
            if (!api.compare(s->entries[i - 1].name, s->entries[i].name)) {
                e = EEXIST;
                break;
            }
        if (!e && !(s->pattern = _wcsdup(pattern ? pattern : L"*")))
            e = ENOMEM;
    }
    if (e)
        clear(s);
    return e;
}
static HRESULT CALLBACK begin(const PRJ_CALLBACK_DATA *d, const GUID *id) {
    struct BtrcFSPlatform *p = ((BtrcFSHost)d->InstanceContext)->platform;
    struct Enumeration *s = calloc(1, sizeof(*s));
    if (!s)
        return E_OUTOFMEMORY;
    s->id = *id;
    AcquireSRWLockExclusive(&p->enumerations);
    s->next = p->first;
    p->first = s;
    ReleaseSRWLockExclusive(&p->enumerations);
    return S_OK;
}
static HRESULT CALLBACK end(const PRJ_CALLBACK_DATA *d, const GUID *id) {
    struct BtrcFSPlatform *p = ((BtrcFSHost)d->InstanceContext)->platform;
    AcquireSRWLockExclusive(&p->enumerations);
    struct Enumeration **link = &p->first;
    while (*link && memcmp(&(*link)->id, id, sizeof(*id)))
        link = &(*link)->next;
    if (*link) {
        struct Enumeration *s = *link;
        *link = s->next;
        clear(s);
        free(s);
    }
    ReleaseSRWLockExclusive(&p->enumerations);
    return S_OK;
}
static HRESULT CALLBACK enumerate(const PRJ_CALLBACK_DATA *d, const GUID *id, PCWSTR pattern, DirectoryBuffer buffer) {
    struct BtrcFSPlatform *p = ((BtrcFSHost)d->InstanceContext)->platform;
    AcquireSRWLockExclusive(&p->enumerations);
    struct Enumeration *s = p->first;
    while (s && memcmp(&s->id, id, sizeof(*id)))
        s = s->next;
    HRESULT hr = s ? S_OK : E_INVALIDARG;
    if (s && (!s->pattern || (d->Flags & PRJ_CB_DATA_FLAG_ENUM_RESTART_SCAN)))
        hr = status(snapshot(s, d, pattern));
    int added = 0;
    while (SUCCEEDED(hr) && s->position < s->count) {
        struct Entry *entry = &s->entries[s->position];
        if (api.match(entry->name, s->pattern)) {
            hr = api.fill(entry->name, &entry->info, buffer);
            if (FAILED(hr)) {
                if (added && hr == HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER))
                    hr = S_OK;
                break;
            }
            added++;
        }
        s->position++;
        if (added && (d->Flags & PRJ_CB_DATA_FLAG_ENUM_RETURN_SINGLE_ENTRY))
            break;
    }
    ReleaseSRWLockExclusive(&p->enumerations);
    return hr;
}
static HRESULT CALLBACK protect(const PRJ_CALLBACK_DATA *d, BOOLEAN dir, PRJ_NOTIFICATION op, PCWSTR dest,
                                PRJ_NOTIFICATION_PARAMETERS *params) {
    (void)d;
    (void)dir;
    (void)op;
    (void)dest;
    (void)params;
    return E_ACCESSDENIED;
}
/* Hydrated bytes can be read without another callback. For owner-only mounts
 * verify the directory ACL first, including inheritable grants to its children. */
static int privateRoot(HANDLE directory) {
    PSID owner;
    PACL acl;
    PSECURITY_DESCRIPTOR descriptor;
    DWORD err = GetSecurityInfo(directory, SE_FILE_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
                                &owner, NULL, &acl, NULL, &descriptor);
    if (err != ERROR_SUCCESS)
        return EACCES;
    int e = EACCES;
    HANDLE token = NULL;
    DWORD bytes = 0;
    TOKEN_USER *user = NULL;
    if (!acl || !OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token))
        goto done;
    GetTokenInformation(token, TokenUser, NULL, 0, &bytes);
    if (!bytes || !(user = malloc(bytes)) || !GetTokenInformation(token, TokenUser, user, bytes, &bytes) ||
        !EqualSid(user->User.Sid, owner))
        goto done;
    for (WORD i = 0; i < acl->AceCount; i++) {
        void *raw;
        if (!GetAce(acl, i, &raw))
            goto done;
        ACE_HEADER *ace = raw;
        if (ace->AceType == ACCESS_DENIED_ACE_TYPE)
            continue;
        if (ace->AceType != ACCESS_ALLOWED_ACE_TYPE)
            goto done;
        PSID sid = &((ACCESS_ALLOWED_ACE *)raw)->SidStart;
        if (!EqualSid(sid, owner) && !IsWellKnownSid(sid, WinLocalSystemSid) &&
            !IsWellKnownSid(sid, WinBuiltinAdministratorsSid) && !IsWellKnownSid(sid, WinCreatorOwnerSid))
            goto done;
    }
    e = 0;
done:
    free(user);
    if (token)
        CloseHandle(token);
    LocalFree(descriptor);
    return e;
}
static int emptyRoot(PCWSTR root) {
    size_t n = wcslen(root);
    WCHAR *pattern = calloc(n + 3, sizeof(WCHAR));
    if (!pattern)
        return ENOMEM;
    wcscpy(pattern, root);
    wcscat(pattern, L"\\*");
    WIN32_FIND_DATAW data;
    HANDLE find = FindFirstFileW(pattern, &data);
    free(pattern);
    if (find == INVALID_HANDLE_VALUE)
        return GetLastError() == ERROR_FILE_NOT_FOUND ? 0 : EACCES;
    int error = 0;
    do {
        if (wcscmp(data.cFileName, L".") && wcscmp(data.cFileName, L"..")) {
            error = ENOTEMPTY;
            break;
        }
    } while (FindNextFileW(find, &data));
    if (!error && GetLastError() != ERROR_NO_MORE_FILES)
        error = EIO;
    FindClose(find);
    return error;
}
static int startRoot(BtrcFSHost host, PCWSTR root, int others) {
    HANDLE dir = CreateFileW(root, FILE_READ_ATTRIBUTES | READ_CONTROL, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                             OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (dir == INVALID_HANDLE_VALUE)
        return nativeError(HRESULT_FROM_WIN32(GetLastError()));
    FILE_ATTRIBUTE_TAG_INFO info;
    int e = 0;
    if (!GetFileInformationByHandleEx(dir, FileAttributeTagInfo, &info, sizeof(info)))
        e = EIO;
    else if (!(info.FileAttributes & FILE_ATTRIBUTE_DIRECTORY))
        e = ENOTDIR;
    else if ((info.FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) && info.ReparseTag != IO_REPARSE_TAG_PROJFS)
        e = EBUSY;
    else if (!others)
        e = privateRoot(dir);
    int marked = !e && (info.FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) != 0;
    if (!e && !marked && api.state) {
        PRJ_FILE_STATE onDisk = 0;
        if (SUCCEEDED(api.state(root, &onDisk)) &&
            (onDisk & (PRJ_FILE_STATE_PLACEHOLDER | PRJ_FILE_STATE_HYDRATED_PLACEHOLDER |
                       PRJ_FILE_STATE_DIRTY_PLACEHOLDER)))
            marked = 1;
    }
    if (e) {
        CloseHandle(dir);
        return e;
    }
    const WCHAR stream[] = L":BtrcProjectionId";
    WCHAR *path = calloc(wcslen(root) + sizeof(stream) / sizeof(WCHAR), sizeof(WCHAR));
    if (!path) {
        CloseHandle(dir);
        return ENOMEM;
    }
    wcscpy(path, root);
    wcscat(path, stream);
    /* PrjFlt can hide FILE_ATTRIBUTE_REPARSE_POINT on virtualization roots in
     * FileAttributeTagInfo queries, so probe our projection ID stream first.
     * Open existing streams read-only with FILE_FLAG_OPEN_REPARSE_POINT so
     * PrjFlt does not reject metadata reads when no provider is attached, and
     * close idFile before api.start so no handle stays open on the root. */
    int existing = 0;
    HANDLE idFile = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                                OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
    if (idFile != INVALID_HANDLE_VALUE) {
        existing = 1;
    } else {
        DWORD openErr = GetLastError();
        if (marked || openErr != ERROR_FILE_NOT_FOUND) {
            fprintf(stderr, "ProjectedFS startRoot: open existing id stream failed err=%lu marked=%d\n",
                    (unsigned long)openErr, marked);
            free(path);
            CloseHandle(dir);
            return nativeError(HRESULT_FROM_WIN32(openErr));
        }
        e = emptyRoot(root);
        if (e) {
            free(path);
            CloseHandle(dir);
            return e;
        }
        idFile = CreateFileW(path, GENERIC_READ | GENERIC_WRITE | DELETE, FILE_SHARE_READ, NULL, CREATE_NEW,
                             FILE_FLAG_BACKUP_SEMANTICS, NULL);
    }
    free(path);
    if (idFile == INVALID_HANDLE_VALUE) {
        DWORD createErr = GetLastError();
        fprintf(stderr, "ProjectedFS startRoot: create id stream failed err=%lu\n", (unsigned long)createErr);
        CloseHandle(dir);
        return nativeError(HRESULT_FROM_WIN32(createErr));
    }
    GUID id;
    DWORD size;
    HRESULT hr = S_OK;
    if (existing) {
        if (!ReadFile(idFile, &id, sizeof(id), &size, NULL) || size != sizeof(id))
            hr = E_INVALIDARG;
    } else {
        hr = CoCreateGuid(&id);
        if (SUCCEEDED(hr) &&
            (!WriteFile(idFile, &id, sizeof(id), &size, NULL) || size != sizeof(id) || !FlushFileBuffers(idFile)))
            hr = HRESULT_FROM_WIN32(ERROR_WRITE_FAULT);
        if (SUCCEEDED(hr))
            hr = api.mark(root, NULL, NULL, &id);
        if (FAILED(hr)) {
            fprintf(stderr, "ProjectedFS startRoot: mark root failed hr=0x%08lx\n", (unsigned long)hr);
            FILE_DISPOSITION_INFO disposition = {TRUE};
            SetFileInformationByHandle(idFile, FileDispositionInfo, &disposition, sizeof(disposition));
        }
    }
    CloseHandle(idFile);
    CloseHandle(dir);
    if (SUCCEEDED(hr)) {
        PRJ_CALLBACKS callbacks = {.StartDirectoryEnumerationCallback = begin,
                                   .EndDirectoryEnumerationCallback = end,
                                   .GetDirectoryEnumerationCallback = enumerate,
                                   .GetPlaceholderInfoCallback = placeholder,
                                   .GetFileDataCallback = hydrate,
                                   .NotificationCallback = protect};
        PRJ_NOTIFICATION_MAPPING map = {PRJ_NOTIFY_PRE_DELETE | PRJ_NOTIFY_PRE_RENAME | PRJ_NOTIFY_PRE_SET_HARDLINK |
                                            PRJ_NOTIFY_FILE_PRE_CONVERT_TO_FULL,
                                        L""};
        PRJ_STARTVIRTUALIZING_OPTIONS options = {.NotificationMappings = &map, .NotificationMappingsCount = 1};
        hr = api.start(root, &callbacks, host, &options, &host->platform->context);
        if (FAILED(hr)) {
            fprintf(stderr, "ProjectedFS startRoot: PrjStartVirtualizing failed hr=0x%08lx existing=%d marked=%d\n",
                    (unsigned long)hr, existing, marked);
        }
        if (SUCCEEDED(hr)) {
            PRJ_VIRTUALIZATION_INSTANCE_INFO instance;
            hr = api.info(host->platform->context, &instance);
            if (SUCCEEDED(hr) && memcmp(&id, &instance.InstanceID, sizeof(id)))
                hr = E_ACCESSDENIED;
            if (SUCCEEDED(hr))
                host->platform->alignment = instance.WriteAlignment;
        }
    }
    return nativeError(hr);
}
int btrcFSPlatformOpen(BtrcFSHost host, const char *directory, const char *name, int writable, int links, int xattrs,
                       int others, int permissions, int uid, int gid) {
    (void)name;
    (void)writable;
    (void)links;
    (void)xattrs;
    if (!btrcFSSupported() || !permissions || uid != -1 || gid != -1)
        return ENOTSUP;
    struct BtrcFSPlatform *p = calloc(1, sizeof(*p));
    if (!p)
        return ENOMEM;
    host->platform = p;
    WCHAR *root = wide(directory);
    if (!root)
        return EINVAL;
    DWORD n = GetFullPathNameW(root, 0, NULL, NULL);
    WCHAR *absolute = n ? calloc(n, sizeof(*absolute)) : NULL;
    int e = absolute && GetFullPathNameW(root, n, absolute, NULL) ? startRoot(host, absolute, others) : EINVAL;
    if (!e)
        e = remember(p, 1, L"");
    free(root);
    free(absolute);
    return e;
}
int btrcFSBeginUnmount(BtrcFSHost host) {
    btrcFSStarted(host, 0);
    return 0;
}
int btrcFSPlatformClose(BtrcFSHost host) {
    struct BtrcFSPlatform *p = host->platform;
    if (!p)
        return 0;
    if (p->context)
        api.stop(p->context);
    while (p->first) {
        struct Enumeration *s = p->first;
        p->first = s->next;
        clear(s);
        free(s);
    }
    while (p->known) {
        struct Remembered *row = p->known;
        p->known = row->next;
        free(row->path);
        free(row);
    }
    free(p);
    host->platform = NULL;
    return 0;
}
static int invalidate(BtrcFSHost host, long node, PCWSTR name) {
    struct BtrcFSPlatform *p = host->platform;
    if (!p || !p->context)
        return 0;
    struct PathToDrop {
        WCHAR *path;
        struct PathToDrop *next;
    } *first = NULL;
    AcquireSRWLockShared(&p->paths);
    int e = 0;
    for (struct Remembered *row = p->known; row; row = row->next) {
        if (row->node != node)
            continue;
        size_t n = wcslen(row->path), suffix = name ? wcslen(name) : 0;
        if (!n && !suffix)
            continue;
        struct PathToDrop *copy = malloc(sizeof(*copy));
        if (!copy || !(copy->path = calloc(n + suffix + 2, sizeof(WCHAR)))) {
            free(copy);
            e = ENOMEM;
            break;
        }
        wcscpy(copy->path, row->path);
        if (suffix) {
            if (n)
                wcscat(copy->path, L"\\");
            wcscat(copy->path, name);
        }
        copy->next = first;
        first = copy;
    }
    ReleaseSRWLockShared(&p->paths);
    while (first) {
        struct PathToDrop *row = first;
        first = row->next;
        if (!e) {
            PRJ_UPDATE_FAILURE_CAUSES cause;
            e = nativeError(api.remove(p->context, row->path, PRJ_UPDATE_ALLOW_READ_ONLY, &cause));
            if (e == ENOENT)
                e = 0;
        }
        free(row->path);
        free(row);
    }
    return e;
}
int btrcFSForgetName(BtrcFSHost host, long parent, const char *name) {
    if (!name || !*name || !strcmp(name, ".") || !strcmp(name, "..") || strpbrk(name, "/\\:"))
        return EINVAL;
    WCHAR *leaf = wide(name);
    if (!leaf)
        return EINVAL;
    int e = invalidate(host, parent, leaf);
    free(leaf);
    return e;
}
int btrcFSForgetContents(BtrcFSHost host, long node, long offset, long length) {
    (void)offset;
    (void)length;
    return invalidate(host, node, NULL);
}
