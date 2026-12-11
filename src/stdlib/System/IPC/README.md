# `Library.System.IPC`

Data planes between processes: memory that several processes map and pass
messages through without a system call per message.

| Module | Owns |
|--------|------|
| `Library.System.IPC.ShmRingBuffer` | `ShmRingBuffer`, one endpoint of a shared-memory ring; `ShmRingMode`, `ShmRingRole`, `ShmRingStatus`, `ShmRingPeerState`; `ShmRingMessage`, what a waiting read returns; `ShmRingCapabilities`. |

`import Library.System.IPC;` brings it in.

`Library.Net.IPC` is the other half of local IPC. It holds the request channel
over a Unix socket and the check of who the peer is. This package holds the
shared-memory data planes. A ring does not authenticate anyone, so a pair of
processes that do not already trust each other first meet over
`Library.Net.IPC`, agree on a ring there, and then stream through it.

## The ring

```btrc
ShmRingBuffer.remove("semu-actions");
ShmRingBuffer producer = ShmRingBuffer.create("semu-actions", 65536, SHM_RING_SINGLE_PRODUCER, SHM_RING_PRODUCER);
producer.tryWrite(record);                       // false when the ring is full; never waits

// In the other process:
ShmRingBuffer? opened = ShmRingBuffer.open("semu-actions", SHM_RING_CONSUMER);
if (opened == null) { return; }                  // not created yet; try again later
ShmRingBuffer consumer = opened;
Bytes? next = consumer.tryRead();                // null when nothing is ready
ShmRingMessage got = consumer.read(250);         // waits up to 250 ms
```

A ring has one consumer and either one producer (`SHM_RING_SINGLE_PRODUCER`)
or up to 64 (`SHM_RING_MULTI_PRODUCER`). A message is a `Bytes` of any length
up to `maxMessageBytes()`, which is half the capacity less 8 bytes. It arrives
whole and once, in the order it was written; with several producers each
producer's messages keep their order.

`tryWrite` and `tryRead` never wait. With one producer a write is a fixed
number of steps. With several, a producer repeats one compare-and-swap only
when another producer claimed the same place first. `write` and `read` take a
timeout and return a `ShmRingStatus`:

| Status | Meaning |
|--------|---------|
| `SHM_RING_OK` | The message was written, or one was read. |
| `SHM_RING_TIMEOUT` | The time ran out. |
| `SHM_RING_PEER_CLOSED` | The other side closed its endpoint. |
| `SHM_RING_PEER_GONE` | The other side's process ended without closing. |

A reader gets the two peer statuses only when the ring is empty, so what the
producers wrote before they left is still delivered. A writer gets them only
when the ring is full: with room in the ring a write succeeds whatever the
consumer does, and `tryWrite` on a full ring returns false at once. A read on
a ring no producer has ever attached to waits for the first one.

`peerState()` gives the same information without reading or writing:
`SHM_PEER_NEVER_ATTACHED`, `SHM_PEER_ALIVE`, `SHM_PEER_CLOSED`, `SHM_PEER_GONE`.
A consumer sees its producers as one peer: alive while any of them runs, gone
when none runs and at least one left without closing.

## A process that dies

Each endpoint records its process id and the process's start time in the
ring. A waiter wakes at least every 50 ms and checks them.

- A producer that dies between two messages: the consumer reads what it wrote
  and then gets `SHM_RING_PEER_GONE`.
- A producer that dies in the middle of a write leaves a claim. The consumer
  waits behind a claim while its owner runs, since the message may still be
  committed. Once the owner is dead the consumer turns the claim into padding
  and reads on. The message being written is lost; nothing after it is.
- A consumer that dies leaves the unread messages for the next consumer. A
  message it had taken but not finished releasing is delivered again or
  dropped, depending on where it stopped; none is delivered damaged.
- A new process takes the place of a dead one by opening the ring with the
  same role. A live endpoint's role is refused to anyone else.

`abandonClaim` leaves a claim on purpose so that a test can exercise the
second case.

The endpoints must see the same process ids: a ring does not work across PID
namespaces, where a live peer would look dead. An endpoint belongs to one
thread at a time and does not survive `fork`.

## Platforms

`ShmRingBuffer.capabilities()` reports what the running system offers.

| System | Region | Named | By descriptor | Wait | Crash detection |
|--------|--------|-------|---------------|------|-----------------|
| macOS, iOS | `shm_open` + `mmap` | yes, until `remove` | yes | `os_sync_wait_on_address`, looked up when first needed (macOS 14.4, iOS 17.4); a 1 ms poll where it is missing | `kill(pid, 0)` and the process table |
| Linux | `shm_open` + `mmap` | yes, until `remove` | yes | `futex` | `kill(pid, 0)` and `/proc/<pid>/stat` |
| Android | `ASharedMemory_create` | no | yes | `futex` | as Linux |
| Windows | `CreateFileMappingW` in `Local\` | yes, while an endpoint is open | no | two named events | `OpenProcess` and `WaitForSingleObject` |
| Web | a block of the page's shared memory | yes, within the page | no | `emscripten_futex_wait` | none |

- A name is 1 to 30 letters, digits, `.`, `_` or `-`. macOS limits a POSIX
  shared-memory name to 31 bytes including the leading slash, and the same
  limit is applied everywhere so that a name works on every system.
- macOS sizes a shared-memory object once, so a ring's capacity is fixed when
  it is created.
- Linux reserves the ring's pages when it is created, so a full `/dev/shm`
  fails `create` instead of killing a process that later touches the ring.
- On macOS, iOS and Linux a named ring stays until `ShmRingBuffer.remove`,
  also after its creator crashed. A creator that restarts removes the old
  ring before it creates the new one, or opens the old one and carries on.
- A sandboxed iOS app can name shared memory only inside one of its
  application groups. There the name is `<group id>/<name>`, at most 31
  bytes in all, and is passed to `shm_open` unchanged.
- Android has no named shared memory. `createAnonymous` makes the ring and
  `descriptor()` gives the file descriptor to send over Binder or a Unix
  socket; the other process calls `openDescriptor`. The same two calls work
  on macOS, iOS and Linux. `create`, `open` and `remove` throw on Android.
- On Windows a ring reaches the processes of one logon session. It ends when
  its last endpoint closes, so there is nothing to remove and a ring whose
  only endpoint closed is gone with its unread messages.
- On the web a page is one process. A ring joins the workers of a page built
  with threads; `crossProcess` is false. Every endpoint reports the same
  process id, so a worker terminated without closing is never reported gone.
  Waiting needs shared memory, which a browser gives only to a cross-origin
  isolated page, and is refused on the browser's main thread: there
  `blockingWait` is false, and `write` and `read` throw instead of waiting.
  `tryWrite`, `tryRead` and a timeout of 0 work everywhere.

## Layout

The region is a 4096-byte header followed by the data, whose size is the
capacity rounded up to a power of two. Positions count bytes since the ring
was created and never wrap.

| Offset | Field |
|--------|-------|
| 0 | magic `BTSHMRG1`, stored last by the creator |
| 8 | version, header size, capacity, mode, message limit, producer slots (32 bits each) |
| 64 | write position (64 bits) |
| 128 | read position (64 bits) |
| 192 | data sequence and waiters, space sequence and waiters (32 bits each) |
| 256 | consumer slot |
| 320 | 64 producer slots |

A slot is 32 bytes: state and process id, the process's start time, and the
position a producer is claiming. Each record in the data starts on an 8-byte
boundary with one 64-bit word: zero for free space, `pid << 32 | -length`
while claimed, `1 << 32 | length` for a message and `2 << 32 | length` for
padding. A record never crosses the end of the data; a producer that would
cross it claims the rest as padding and starts at the beginning. A message
costs its length plus 8 bytes, rounded up to 8.

`ShmRing.c` is the ring and is the same on every system. `Unix/ShmRegion.c`,
`Windows/ShmRegion.c` and `Web/ShmRegion.c` supply the region, the wait and
the process check.

## Tests

`tests/native/shm_ring/ShmRingProcesses.btrc` runs the ring between
processes: exact order through thousands of wraps, six producer processes at
once, producers killed between messages and in the middle of a claim, a
killed and a closed consumer, timeouts, wake-up latency and descriptor
attach. `tests/native/shm_ring/ShmRingThreads.c` drives the C core from four
producer threads under ThreadSanitizer.
`tests/unit/python/test_native_shm_ring.py` builds and runs both.

Both have run on macOS only. The Linux, Android, Windows and iOS backends
compile for their targets and have not been run. The web backend's C ran as
WebAssembly under Node with the thread test; the BTRC module has not been
built for the web.
