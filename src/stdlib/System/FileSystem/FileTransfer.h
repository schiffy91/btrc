#ifndef BTRC_FILESYSTEM_FILE_TRANSFER_H
#define BTRC_FILESYSTEM_FILE_TRANSFER_H

/* What btrcFileClone did. */
enum BtrcFileCloneOutcome {
    BTRC_FILE_CLONE_FAILED = 0,
    /* The file system shares the source's blocks with the destination. */
    BTRC_FILE_CLONE_SHARED = 1,
    /* The bytes were read and written. */
    BTRC_FILE_CLONE_COPIED = 2
};

/* Makes `destination` a regular file with the bytes of the regular file
 * `source`, links followed. The file is built under a temporary name beside
 * `destination`, flushed, and renamed over it, so a reader sees the old file or
 * the whole new one. Its permission bits are exactly `mode` where the system
 * has permission bits.
 *
 * The file system is asked to share the blocks first (APFS clonefile, Linux
 * FICLONE, ReFS block cloning). When it cannot, the bytes are copied. On
 * failure the result is BTRC_FILE_CLONE_FAILED, `destination` is untouched and
 * `*message` is a malloc'd reason for the caller to free. */
int btrcFileClone(const char *source, const char *destination, int mode, char **message);

/* What btrcFileRenameExclusive did. */
enum BtrcFileRenameOutcome {
    BTRC_FILE_RENAME_DONE = 0,
    /* Something is already at `destination`. Nothing moved. */
    BTRC_FILE_RENAME_EXISTS = 1,
    /* The two paths are on different file systems. Nothing moved. */
    BTRC_FILE_RENAME_CROSS_DEVICE = 2,
    BTRC_FILE_RENAME_FAILED = 3
};

/* Renames `source` to `destination` only when nothing is at `destination`.
 * The check and the rename are one system call (renamex_np RENAME_EXCL,
 * renameat2 RENAME_NOREPLACE, MoveFileExW without replacement), so two callers
 * racing for one destination cannot both succeed. A system or file system
 * without that call fails; there is no check-then-rename fallback. On
 * BTRC_FILE_RENAME_FAILED `*message` is a malloc'd reason for the caller to
 * free. */
int btrcFileRenameExclusive(const char *source, const char *destination, char **message);

#endif
