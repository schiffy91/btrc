/* FileSystem.cloneFile and FileSystem.renameNoReplace for the POSIX targets:
 * macOS, iOS and iPadOS (clonefile, renamex_np), Linux and Android (FICLONE,
 * renameat2), and the Web, whose in-memory file system copies and renames
 * on the page's one thread. */
#if (defined(__linux__) || defined(__ANDROID__)) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1
#endif
#include "../FileTransfer.h"
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

#if defined(__APPLE__)
#include <sys/clonefile.h>
#elif !defined(__EMSCRIPTEN__)
#include <sys/ioctl.h>
#include <sys/syscall.h>
#ifndef FICLONE
#define FICLONE _IOW(0x94, 9, int)
#endif
#ifndef RENAME_NOREPLACE
#define RENAME_NOREPLACE (1u << 0)
#endif
#endif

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

/* "<directory of destination>/.<leaf>.clone.<pid>.<attempt>", malloc'd. */
static char *transferCandidate(const char *destination, int attempt) {
    const char *slash = strrchr(destination, '/');
    const char *leaf = slash != NULL ? slash + 1 : destination;
    size_t directory = (size_t)(leaf - destination);
    size_t capacity = strlen(destination) + 64u;
    char *candidate = (char *)malloc(capacity);
    if (candidate == NULL) return NULL;
    int written = snprintf(candidate, capacity, "%.*s.%s.clone.%ld.%d", (int)directory, destination, leaf, (long)getpid(), attempt);
    if (written < 0 || (size_t)written >= capacity) {
        free(candidate);
        return NULL;
    }
    return candidate;
}

static int transferCopyBytes(int sourceDescriptor, int destinationDescriptor) {
    size_t capacity = (size_t)BTRC_FILE_TRANSFER_CHUNK;
    char *buffer = (char *)malloc(capacity);
    if (buffer == NULL) {
        capacity = 65536u;
        buffer = (char *)malloc(capacity);
    }
    if (buffer == NULL) {
        errno = ENOMEM;
        return -1;
    }
    int status = 0;
    for (;;) {
        ssize_t got = read(sourceDescriptor, buffer, capacity);
        if (got < 0) {
            if (errno == EINTR) continue;
            status = -1;
            break;
        }
        if (got == 0) break;
        size_t done = 0;
        while (done < (size_t)got) {
            ssize_t put = write(destinationDescriptor, buffer + done, (size_t)got - done);
            if (put < 0) {
                if (errno == EINTR) continue;
                status = -1;
                break;
            }
            done += (size_t)put;
        }
        if (status != 0) break;
    }
    int saved = errno;
    free(buffer);
    errno = saved;
    return status;
}

int btrcFileClone(const char *source, const char *destination, int mode, char **message) {
    if (message != NULL) *message = NULL;
    if (source == NULL || destination == NULL || source[0] == 0 || destination[0] == 0) {
        transferFail(message, "a source and a destination path are required");
        return BTRC_FILE_CLONE_FAILED;
    }
    size_t destinationLength = strlen(destination);
    if (destination[destinationLength - 1u] == '/') {
        transferFail(message, "%s names a directory", destination);
        return BTRC_FILE_CLONE_FAILED;
    }
    int sourceDescriptor = open(source, O_RDONLY | O_CLOEXEC);
    if (sourceDescriptor < 0) {
        transferFail(message, "cannot open %s: %s", source, strerror(errno));
        return BTRC_FILE_CLONE_FAILED;
    }
    struct stat sourceStatus;
    if (fstat(sourceDescriptor, &sourceStatus) != 0 || !S_ISREG(sourceStatus.st_mode)) {
        transferFail(message, "%s is not a regular file", source);
        (void)close(sourceDescriptor);
        return BTRC_FILE_CLONE_FAILED;
    }

    char *candidate = NULL;
    int destinationDescriptor = -1;
    int outcome = BTRC_FILE_CLONE_FAILED;
    int failure = 0;
    for (int attempt = 0; attempt < BTRC_FILE_TRANSFER_NAMES && destinationDescriptor < 0; attempt++) {
        free(candidate);
        candidate = transferCandidate(destination, attempt);
        if (candidate == NULL) {
            failure = ENOMEM;
            break;
        }
#if defined(__APPLE__)
        /* clonefile makes the destination itself, so it goes first. */
        if (fclonefileat(sourceDescriptor, AT_FDCWD, candidate, 0u) == 0) {
            destinationDescriptor = open(candidate, O_WRONLY | O_CLOEXEC | O_NOFOLLOW);
            if (destinationDescriptor < 0) {
                failure = errno;
                (void)unlink(candidate);
                break;
            }
            outcome = BTRC_FILE_CLONE_SHARED;
            break;
        }
        if (errno == EEXIST) continue;
#endif
        destinationDescriptor = open(candidate, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
        if (destinationDescriptor < 0) {
            if (errno == EEXIST) continue;
            failure = errno;
            break;
        }
    }
    if (destinationDescriptor < 0) {
        if (failure == 0) failure = EEXIST;
        transferFail(message, "cannot create a temporary file beside %s: %s", destination, strerror(failure));
        free(candidate);
        (void)close(sourceDescriptor);
        return BTRC_FILE_CLONE_FAILED;
    }

    int ok = 1;
    if (outcome != BTRC_FILE_CLONE_SHARED) {
#if !defined(__APPLE__) && !defined(__EMSCRIPTEN__)
        if (ioctl(destinationDescriptor, FICLONE, sourceDescriptor) == 0) outcome = BTRC_FILE_CLONE_SHARED;
#endif
        if (outcome != BTRC_FILE_CLONE_SHARED) {
            if (transferCopyBytes(sourceDescriptor, destinationDescriptor) == 0) {
                outcome = BTRC_FILE_CLONE_COPIED;
            } else {
                transferFail(message, "cannot copy %s to %s: %s", source, destination, strerror(errno));
                ok = 0;
            }
        }
    }
    if (ok && fchmod(destinationDescriptor, (mode_t)(mode & 07777)) != 0) {
        transferFail(message, "cannot set the mode of %s: %s", destination, strerror(errno));
        ok = 0;
    }
    if (ok && fsync(destinationDescriptor) != 0) {
        transferFail(message, "cannot flush %s: %s", destination, strerror(errno));
        ok = 0;
    }
    if (close(destinationDescriptor) != 0 && ok) {
        transferFail(message, "cannot close %s: %s", destination, strerror(errno));
        ok = 0;
    }
    (void)close(sourceDescriptor);
    if (ok && rename(candidate, destination) != 0) {
        transferFail(message, "cannot publish %s: %s", destination, strerror(errno));
        ok = 0;
    }
    if (!ok) {
        (void)unlink(candidate);
        outcome = BTRC_FILE_CLONE_FAILED;
    }
    free(candidate);
    return outcome;
}

int btrcFileRenameExclusive(const char *source, const char *destination, char **message) {
    if (message != NULL) *message = NULL;
    if (source == NULL || destination == NULL || source[0] == 0 || destination[0] == 0) {
        transferFail(message, "a source and a destination path are required");
        return BTRC_FILE_RENAME_FAILED;
    }
#if defined(__APPLE__)
    int status = renamex_np(source, destination, RENAME_EXCL);
#elif defined(__EMSCRIPTEN__) && !defined(__EMSCRIPTEN_PTHREADS__)
    /* The page's file system belongs to its one thread and no other process
     * shares it, so nothing can create the destination between the check and
     * the rename. A build with threads has no such guarantee and fails. */
    struct stat existing;
    int status = -1;
    if (lstat(destination, &existing) == 0) {
        errno = EEXIST;
    } else if (errno == ENOENT) {
        status = rename(source, destination);
    }
#elif defined(__EMSCRIPTEN__)
    int status = -1;
    errno = ENOTSUP;
#else
    int status = (int)syscall(SYS_renameat2, AT_FDCWD, source, AT_FDCWD, destination, RENAME_NOREPLACE);
#endif
    if (status == 0) return BTRC_FILE_RENAME_DONE;
    int failure = errno;
    if (failure == EEXIST) return BTRC_FILE_RENAME_EXISTS;
    if (failure == EXDEV) return BTRC_FILE_RENAME_CROSS_DEVICE;
    if (failure == ENOSYS || failure == ENOTSUP) {
        transferFail(message, "cannot rename %s to %s without replacing: this system or file system has no atomic exclusive rename", source, destination);
    } else {
        transferFail(message, "cannot rename %s to %s without replacing: %s", source, destination, strerror(failure));
    }
    return BTRC_FILE_RENAME_FAILED;
}
