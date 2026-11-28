#define _GNU_SOURCE 1
#include "../Trash.h"
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static char *pathJoin(const char *dir, const char *leaf) {
    char *joined = NULL;
    if (asprintf(&joined, "%s%s%s", dir, strcmp(dir, "/") ? "/" : "", leaf) < 0) return NULL;
    return joined;
}

static void popComponent(char *path) {
    char *slash = strrchr(path, '/');
    if (slash) slash[slash == path ? 1 : 0] = 0;
}

/* Resolve the parent only. A symlink itself belongs in the trash. */
static char *sourceName(const char *input) {
    char *copy = strdup(input);
    if (!copy) return NULL;
    size_t n = strlen(copy);
    while (n && copy[n - 1] == '/') copy[--n] = 0;
    char *slash = strrchr(copy, '/');
    const char *leaf = slash ? slash + 1 : copy;
    if (!*leaf || !strcmp(leaf, ".") || !strcmp(leaf, "..")) {
        free(copy);
        errno = EINVAL;
        return NULL;
    }
    if (slash) *slash = 0;
    char *parent = realpath(slash ? (*copy ? copy : "/") : ".", NULL);
    char *name = parent ? pathJoin(parent, leaf) : NULL;
    int error = errno;
    free(copy);
    free(parent);
    errno = error;
    return name;
}

static int ensureDataHome(char *path) {
    for (char *s = path + 1; ; s++) {
        if (*s && *s != '/') continue;
        char saved = *s;
        *s = 0;
        int ok = mkdir(path, 0700) == 0 || errno == EEXIST;
        *s = saved;
        if (!ok) return -1;
        if (!saved) return open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    }
}

static int privateDirectory(int parent, const char *name) {
    if (mkdirat(parent, name, 0700) < 0 && errno != EEXIST) return -1;
    int fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return -1;
    struct stat st;
    int error = fstat(fd, &st) < 0 ? errno : (st.st_uid != geteuid() || (st.st_mode & 0077) ? EACCES : 0);
    if (!error) return fd;
    close(fd);
    errno = error;
    return -1;
}

static int sameMount(int left, int right) {
#if defined(STATX_MNT_ID) && defined(SYS_statx)
    struct statx a, b;
    if (syscall(SYS_statx, left, "", AT_EMPTY_PATH, STATX_MNT_ID, &a) == 0 &&
        syscall(SYS_statx, right, "", AT_EMPTY_PATH, STATX_MNT_ID, &b) == 0 &&
        (a.stx_mask & b.stx_mask & STATX_MNT_ID))
        return a.stx_mnt_id == b.stx_mnt_id;
#endif
    struct stat l, r;
    if (fstat(left, &l) < 0 || fstat(right, &r) < 0) return -1;
    return l.st_dev == r.st_dev;
}

static int volumeTrash(char *top, int parent, char **path) {
    int mount = dup(parent);
    if (mount < 0) return -1;
    int trash = -1, error = 0;
    while (strcmp(top, "/")) {
        int up = openat(mount, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (up < 0) { error = errno; break; }
        int same = sameMount(mount, up);
        if (same <= 0) {
            if (same < 0) error = errno;
            close(up);
            break;
        }
        close(mount);
        mount = up;
        popComponent(top);
    }
    if (!error) {
        char leaf[64];
        snprintf(leaf, sizeof leaf, "%lu", (unsigned long)geteuid());
        int shared = openat(mount, ".Trash", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (shared >= 0) {
            struct stat st;
            if (fstat(shared, &st) == 0 && (st.st_mode & S_ISVTX)) {
                trash = privateDirectory(shared, leaf);
                if (trash >= 0) {
                    char subdir[80];
                    snprintf(subdir, sizeof subdir, ".Trash/%s", leaf);
                    *path = pathJoin(top, subdir);
                }
            }
            close(shared);
        }
        if (trash < 0) {
            snprintf(leaf, sizeof leaf, ".Trash-%lu", (unsigned long)geteuid());
            trash = privateDirectory(mount, leaf);
            if (trash >= 0) *path = pathJoin(top, leaf);
        }
        if (trash < 0 || !*path) error = errno ? errno : ENOMEM;
    }
    close(mount);
    if (!error) return trash;
    if (trash >= 0) close(trash);
    errno = error;
    return -1;
}

static int trashDirectory(int parent, char *top, char **path, int *homeTrash) {
    const char *xdg = getenv("XDG_DATA_HOME"), *home = getenv("HOME");
    char *data = xdg && *xdg == '/' ? strdup(xdg) : (home && *home == '/' ? pathJoin(home, ".local/share") : NULL);
    if (data) {
        int dir = ensureDataHome(data);
        if (dir >= 0) {
            int same = sameMount(parent, dir);
            if (same > 0) {
                *path = pathJoin(data, "Trash");
                int trash = *path ? privateDirectory(dir, "Trash") : -1;
                int error = errno;
                close(dir);
                free(data);
                errno = error;
                *homeTrash = 1;
                return trash;
            }
            close(dir);
        }
        free(data);
    }
    return volumeTrash(top, parent, path);
}

static int writeInfo(int fd, const char *original) {
    FILE *out = fdopen(fd, "w");
    if (!out) { int error = errno; close(fd); return error; }
    time_t now = time(NULL);
    struct tm local;
    char stamp[32];
    int error = 0;
    if (!localtime_r(&now, &local) || !strftime(stamp, sizeof stamp, "%Y-%m-%dT%H:%M:%S", &local)) error = EOVERFLOW;
    if (!error && fputs("[Trash Info]\nPath=", out) < 0) error = errno;
    for (const unsigned char *p = (const unsigned char *)original; !error && *p; p++) {
        int c = *p;
        int literal = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || strchr("-_.~/", c);
        if ((literal ? fputc(c, out) : fprintf(out, "%%%02X", (unsigned)*p)) < 0) error = errno;
    }
    if (!error && (fprintf(out, "\nDeletionDate=%s\n", stamp) < 0 || fflush(out) < 0 || fsync(fd) < 0)) error = errno;
    if (fclose(out) < 0 && !error) error = errno;
    return error;
}

static int transfer(int parent, const char *leaf, int files, int info, const char *trash,
                    const char *original, BtrcTrashResult result) {
    const char *stem = strlen(leaf) > NAME_MAX - 32 ? "item" : leaf;
    for (unsigned index = 0; index < 1000000; index++) {
        char name[NAME_MAX + 1], record[NAME_MAX + 1];
        int n = index ? snprintf(name, sizeof name, "%s.%u", stem, index) : snprintf(name, sizeof name, "%s", stem);
        if (n < 0 || (size_t)n + sizeof ".trashinfo" > sizeof record) return ENAMETOOLONG;
        memcpy(record, name, (size_t)n);
        memcpy(record + n, ".trashinfo", sizeof ".trashinfo");
        char *destination = NULL;
        if (asprintf(&destination, "%s/files/%s", trash, name) < 0) return ENOMEM;
        int fd = openat(info, record, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        if (fd < 0) {
            int error = errno;
            free(destination);
            if (error == EEXIST) continue;
            return error;
        }
        int error = writeInfo(fd, original);
        if (!error && syscall(SYS_renameat2, parent, leaf, files, name, RENAME_NOREPLACE) < 0) error = errno;
        if (!error) { result->destination = destination; return 0; }
        free(destination);
        if (unlinkat(info, record, 0) < 0) return errno;
        if (error != EEXIST) return error;
    }
    return EEXIST;
}

BtrcTrashResult btrcMoveToTrash(const char *input) {
    BtrcTrashResult result = calloc(1, sizeof *result);
    if (!result) return NULL;
    char *source = sourceName(input);
    char *top = source ? strdup(source) : NULL, *trash = NULL;
    int parent = -1, bin = -1, files = -1, info = -1, homeTrash = 0;
    int error = 0;
    if (!source || !top) { error = errno; goto done; }
    popComponent(top);
    parent = open(top, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (parent < 0) { error = errno; goto done; }
    const char *leaf = strrchr(source, '/') + 1;
    struct stat item;
    if (fstatat(parent, leaf, &item, AT_SYMLINK_NOFOLLOW) < 0) { error = errno; goto done; }
    bin = trashDirectory(parent, top, &trash, &homeTrash);
    if (bin < 0) { error = errno; goto done; }
    char *canonical = realpath(trash, NULL);
    if (!canonical) { error = errno; goto done; }
    free(trash);
    trash = canonical;
    size_t trashLength = strlen(trash);
    if (!strncmp(source, trash, trashLength) && (source[trashLength] == '/' || !source[trashLength])) {
        error = EINVAL;
        goto done;
    }
    files = privateDirectory(bin, "files");
    if (files < 0) { error = errno; goto done; }
    info = privateDirectory(bin, "info");
    if (info < 0) { error = errno; goto done; }
    const char *original = source;
    if (!homeTrash) {
        original += strlen(top);
        while (*original == '/') original++;
    }
    error = transfer(parent, leaf, files, info, trash, original, result);
done:
    if (error) {
        result->fallback = "Could not move item to the freedesktop trash";
        result->message = strdup(strerror(error));
    }
    if (info >= 0) close(info);
    if (files >= 0) close(files);
    if (bin >= 0) close(bin);
    if (parent >= 0) close(parent);
    free(trash);
    free(top);
    free(source);
    return result;
}
