# Userspace filesystems

Serve an `IUserspaceFileSystem` with `Userspace.mount(files, directory, options)`. The thread that calls `step` owns the filesystem callbacks. It can retain a reply and answer a different request first. Linux uses `/dev/fuse` and requires `CAP_SYS_ADMIN`.

## Windows

Enable the Windows Projected File System optional feature on Windows 10 version 1809 or later. Mount on an empty NTFS directory. ProjFS stores its identity and clean placeholders there. Reopening the same directory resumes that projection. The directory and hydrated files persist when the provider stops.

The provider projects regular files and directories, sorts entries with the Windows filename comparison, and hydrates requested ranges from the BTRC reader. Windows cannot distinguish two names that compare equal. Symbolic links, device nodes, writable backing-store operations, extended attributes and POSIX mode enforcement are outside this projection. NTFS controls permissions and handles any local files created in the root. Pre-operation notifications protect projected files against deletion, rename, hard links and conversion to writable files. Invalidation drops clean placeholders and preserves local changes.

For an owner-only mount, use a directory owned by the calling user with an ACL granting access only to that user, Creator Owner, SYSTEM and administrators. With `allowOthers`, the ACL determines who can use the projection. Explicit POSIX ownership and disabling the native permissions check are unsupported. The BTRC Windows ABI uses a 32-bit `long`, which limits representable file offsets. Windows passes the requesting process ID. POSIX user and group IDs are unavailable.

[Windows Projected File System](https://learn.microsoft.com/en-us/windows/win32/projfs/projected-file-system)

iOS has no app API to mount a filesystem. Android's kernel mount interface requires `CAP_SYS_ADMIN`, which Android apps do not hold. Both platforms can use the request types and in-memory filesystem directly.

## macOS

Build the FSKit module with Xcode and a macOS 27 SDK. The resulting universal extension runs on macOS 15.4 and later.

```sh
src/stdlib/System/FUSE/MacOS/Extension/build.sh "$PWD/build/BtrcFSKit.appex"
```

Add the module to a containing macOS app under `Contents/Extensions/BtrcFSKit.appex`. Use the bundle ID `org.btrc.Userspace.FSKit` for the module and a containing app ID that prefixes it, such as `org.btrc.Userspace`. Sign the app and its extension with your team’s matching provisioning profiles. The extension’s entitlements enable the FSKit module, App Sandbox and outgoing connections. Enable it under File System Extensions in System Settings. `Userspace.supported()` checks the installed module’s identity and enabled state.

The host passes the requested directory to `/sbin/mount -t btrcfs`. On macOS 26 and later, the mount resource is a private directory containing a per-session capability. On macOS 15.4 through 15.x, the host uses a private raw disk image for FSKit’s block resource and detaches that image on close. The extension reads the session header and sends authenticated requests over loopback. Reads, writes, names, links, attributes and extended attributes go to the BTRC implementation. Open files use FSKit’s per-item access modes. FSKit aggregates writes for synchronization. A busy mount can require the caller to close its open files before retrying.

The older FSKit operation callbacks provide no caller credentials. Owner-only mounts report the configured owner and group. Shared mounts report unknown IDs as `-1`. FSKit provides no process ID. Before macOS 27, an owner-only mount needs kernel permission checks. FSKit exposes no per-name invalidation API. On macOS 27 the extension requests uncached file data and serves sparse-region seeks. Earlier releases leave file-data caching to the OS and report unsupported external invalidations. Kernel passthrough remains a Linux FUSE capability.

[Apple FSKit](https://developer.apple.com/documentation/fskit) and [Apple’s passthrough filesystem sample](https://developer.apple.com/documentation/fskit/building-a-passthrough-file-system)
