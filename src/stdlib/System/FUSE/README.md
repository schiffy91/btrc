# Userspace filesystems

Serve an `IUserspaceFileSystem` with `Userspace.mount(files, directory, options)`. The thread that calls `step` owns the filesystem callbacks. It can retain a reply and answer a different request first. Linux uses `/dev/fuse` and requires `CAP_SYS_ADMIN`.

## Windows

Enable the Windows Projected File System optional feature on Windows 10 version 1809 or later. Mount on an empty NTFS directory. ProjFS stores its identity and clean placeholders there. Reopening the same directory resumes that projection. The directory and hydrated files persist when the provider stops.

The provider projects regular files and directories, sorts entries with the Windows filename comparison, and hydrates requested ranges from the BTRC reader. Windows cannot distinguish two names that compare equal. Symbolic links, device nodes, writable backing-store operations, extended attributes and POSIX mode enforcement are outside this projection. NTFS controls permissions and handles any local files created in the root. Pre-operation notifications protect projected files against deletion, rename, hard links and conversion to writable files. Invalidation drops clean placeholders and preserves local changes.

For an owner-only mount, use a directory owned by the calling user with an ACL granting access only to that user, Creator Owner, SYSTEM and administrators. With `allowOthers`, the ACL determines who can use the projection. Explicit POSIX ownership and disabling the native permissions check are unsupported. The BTRC Windows ABI uses a 32-bit `long`, which limits representable file offsets. Windows passes the requesting process ID. POSIX user and group IDs are unavailable.

[Windows Projected File System](https://learn.microsoft.com/en-us/windows/win32/projfs/projected-file-system)

iOS has no app API to mount a filesystem. Android's kernel mount interface requires `CAP_SYS_ADMIN`, which Android apps do not hold. Both platforms can use the request types and in-memory filesystem directly.
