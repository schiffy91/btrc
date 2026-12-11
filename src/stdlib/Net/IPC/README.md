# `Library.Net.IPC`

A bounded same-user request channel for a native application loop. The server
polls without blocking, delivers one request at a time and queues one response
per peer. The synchronous client uses one monotonic deadline for connection,
request and response.

This package is the control side of local IPC: sockets, request channels and
the check of who the peer is. `Library.System.IPC` is the data side: its
`ShmRingBuffer` passes a stream of messages through shared memory, with no
system call per message and no check of the peer. Two processes that need
both meet here, agree on a ring's name or pass its descriptor, and stream
through the ring.

BTRC owns the listener, endpoint identity, client descriptors, partial frames,
response buffers, byte budgets and idle expiration. A managed identity token
rejects requests from another or reopened server without retaining the server.
Endpoint cleanup checks its recorded user/device/inode; a failed bind cannot
delete a colliding file. Interrupted nonblocking I/O yields to the event loop.

For a variable-length stream, call `LocalChannelSocket.readChunk(maximumBytes,
deadline)` with an absolute `MonotonicClock` deadline. Check the returned
`LocalChannelReadResult.kind`. `LOCAL_CHANNEL_READ_DATA` supplies owned
`bytes`, up to 16,384 per call. `LOCAL_CHANNEL_READ_EOF` follows the last
buffered byte. `LOCAL_CHANNEL_READ_TIMED_OUT` leaves unread bytes queued.
`LOCAL_CHANNEL_READ_FAILED` carries the system error in `nativeError`.
Use one reader per socket and wait for it to finish before closing.

The wire format is a four-byte big-endian payload length followed by the
payload. Empty and binary messages are valid. macOS and iOS use
`getpeereid`. Linux and Android use `getsockopt(SO_PEERCRED)`. The channel
checks both ends against the effective UID and opens its Unix socket in a
private directory. On Android, use an app-owned directory accessible to both
peers.

Windows exposes an account SID on a named pipe. After reading a client
message, pass the connected server HANDLE to
`LocalPeerCredentials.namedPipeClientSid`. It returns the full SID of the
message's token. It throws if Windows refuses the query. Winsock AF_UNIX
supplies no POSIX peer UID, so `peerUser` returns -1 and the private-directory
request channel remains available on Unix targets only.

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
`build/LocalChannelServerFinalHygiene.xml`.
