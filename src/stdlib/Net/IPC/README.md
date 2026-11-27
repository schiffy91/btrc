# `Library.Net.IPC`

A bounded same-user request channel for a native application loop. The server
polls without blocking, delivers one request at a time and queues one response
per peer. The synchronous client uses one monotonic deadline for connection,
request and response.

BTRC owns the listener, endpoint identity, client descriptors, partial frames,
response buffers, byte budgets and idle expiration. A managed identity token
rejects requests from another or reopened server without retaining the server.
Endpoint cleanup checks its recorded user/device/inode; a failed bind cannot
delete a colliding file. Interrupted nonblocking I/O yields to the event loop.

The wire format is a four-byte big-endian length followed by bounded payload
bytes; empty and binary messages are valid. macOS, iOS, iPadOS and Linux use
private-directory Unix sockets and verify peer credentials through
`LocalPeerCredentials`, whose `[[package.providers]]` select
`Apple/LocalPeerCredentialsProvider` (`getpeereid`) or
`Linux/LocalPeerCredentialsProvider` (`SO_PEERCRED`).
`Socket.h` holds only SDK includes and the `LocalSocketAddress` typedef. The
typed binding imports every socket and poll declaration the channel uses:
`socket`, `connect`, `bind`, `listen`, `accept`, `getsockopt`, `recv`, `send`,
`shutdown`, `close`, `poll`, the `pollfd` record and the `AF_UNIX`,
`SOCK_STREAM`, `SOL_SOCKET`, `SO_ERROR`, `MSG_NOSIGNAL`, `SHUT_RDWR`, `POLLIN`
and `POLLOUT` constants. glibc declares the `connect`/`bind`/`accept` address
as a transparent union; the importer projects it as `const sockaddr*`, the type
macOS declares, so the channel passes `(struct sockaddr*)&address` on both. An
imported tagged record answers to its C spelling, so `struct sockaddr` and
`struct pollfd` are the imported records, not the hosted declarations they
once collided with. Descriptor flags (`fcntl`) belong
to `Library.System.FileSystem.IO`'s `DescriptorFlags`. Only `sys/stat.h` (for the `S_ISSOCK` and
`S_ISDIR` function-like macros), `errno.h`, `time.h` and `limits.h` remain
hosted includes; `geteuid` and `unlink` keep their hosted rows (the compiler
reserves those names) and are declared by `Socket.h`'s `unistd.h`, which the
binding includes for `close`. Linux's `_GNU_SOURCE` requirement belongs to the package build
plan. No handwritten C
implementation, hosted channel ABI, or channel archive remains. Windows has no
provider yet; its open and request outcomes are added with one.

An endpoint is a Unix socket's path, which the system limits to 103 bytes;
a longer one is refused as invalid. On iOS and iPadOS that is a real bound:
an app's own directories begin with its container's path, which leaves a few
dozen bytes for the rest, and a simulator's temporary directory is longer
than the limit already. The simulator rows
(`tests/unit/python/test_stdlib_ios_programs.py`) make their endpoint under
`/tmp`, and their program forks its client, which an app on a device may not:
they cover the channel on the system's sockets, not an app's use of it.

Both macOS frontends pass process exchange, partial/oversized/empty frames,
timeouts, stale requests, late responses, bind collisions, endpoint replacement
and descriptor cleanup, including ASan/UBSan (16 tests). Linux's reference path
passes nine channel/ABI checks with GCC, Clang and sanitizers. The naming, ABI,
build and package suite passes 117 tests. Reports are
`build/LocalChannelServerMigration.xml`, `build/LocalChannelServerLinux.xml` and
`build/LocalChannelServerFinalHygiene.xml`. Windows explicit-unsupported provider
selection and Linux self-hosted qualification remain open.
