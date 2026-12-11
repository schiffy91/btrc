# Realtime primitive contracts

This document specifies the minimum BTRC value primitives used to build
bounded realtime code.  They are deliberately small: fixed arrays remain the
inline fixed-size primitive; `OwnedBuffer<T>` owns fallible fixed heap storage;
`Span<T>` is a lexical borrowed view; `Atomic<T>` exposes typed C11 atomics;
and `SPSCQueue<T>` is the one canonical preallocated
single-producer/single-consumer queue composition.

## Fixed arrays

`T values[N]` owns exactly `N` inline elements.  Its extent is part of the
declaration and is preserved by fixed-array `for-in` lowering.  A fixed array
does not resize, allocate, or carry a hidden length field.  Parameters continue
to use C array/pointer semantics; use `Span<T>` when a callee needs an explicit
borrowed extent.

## Fixed owned buffers

`Library.Media.Realtime.OwnedBuffer` provides fixed, zero-initialized heap storage whose capacity
never changes. `OwnedBuffer<T>` accepts realtime-POD values. It exposes
`status()`, `opened()`, `length`, checked value-level `get`/`set`, a stable
`T* borrow()`, pointer-form `tryPointerAt`/`tryGet`/`trySet`, checked raw and
buffer-to-buffer copy, and idempotent `close()`. The raw borrow remains valid
only while the owner is open; destruction must run off native/realtime callback
paths after all borrowers stop.

The managed wrapper reports backing failures as `OWNED_BUFFER_OUT_OF_MEMORY`,
but allocation of the wrapper object itself follows BTRC's normal fail-fast
managed-allocation rule. Boundaries requiring completely fallible setup use
`OwnedBuffers.tryOpen(count, sizeof(T), &owner)`. It returns
`OWNED_BUFFER_OPENED`, `OWNED_BUFFER_INVALID_ARGUMENT`,
`OWNED_BUFFER_COUNT_OUT_OF_RANGE`, `OWNED_BUFFER_SIZE_OVERFLOW`, or
`OWNED_BUFFER_OUT_OF_MEMORY`, leaving the owner null on failure. The caller
borrows storage with `OwnedBuffers.borrow(owner, sizeof(T))` and consumes the
owner with `OwnedBuffers.close(&owner)` after borrowers stop. The byte-erased
raw boundary exists for stored native callback contexts; product code must use
one concrete type and matching `sizeof(T)` for the owner's whole lifetime.

`AtomicBuffer<T>` is the distinct fixed owner for atomic payloads. It exposes
only `status()`, `opened()`, `length`, stable `Atomic<T>* borrow()`, and
`close()`: get, set, and copy operations are deliberately unrepresentable.
Initialize each borrowed element once off-callback and use only atomic
operations afterward. `OwnedBuffer<Atomic<T>>`, `Array<Atomic<T>>`, aggregate
atomic fields, managed buffer payloads, and unsupported atomic payloads remain
rejected.

## Division

A `/` whose operands include a `float`, `double` or `long double` is plain C
division in every function: division by zero gives an infinity or a NaN as
IEEE 754 defines, with no check, so realtime code may use it.  Integer `/` and
every `%` (integer or floating) keep their runtime check, which prints a
message and exits on a zero divisor, so realtime code rejects them as a
`checked '/' operator` or `checked '%' operator`.  For an integer quotient on
a realtime path, divide as floats or compute it off that path.

## Borrowed spans

`Span<T>` has the value representation `{ T* data; size_t length; }`.  It does
not allocate, retain, release, or own its backing storage.  Construction is
contextual:

```btrc
int samples[64];
Span<int> whole = Span(samples);       // extent derived before array decay
Span<int> part = Span(samples, 32);    // explicit pointer and extent
Array<float> buffer = Array(256);
Span<float> slots = Span(buffer);      // the array's slots and length
```

`Span(array)` over an `Array<T>` takes the array's slots and length when the
span is built and does not retain the array.  The backing must be a local or
parameter name of a non-nullable `Array<T>`; a field, global or call result is
refused because nothing lexical would keep it alive.  While a local span
borrows the array, reassigning it, `free(values)`, `values.free()`, `delete`
and `release` are refused.  Writes through the span and through the array
reach the same slots.  `Bytes` has no span constructor: it reallocates as it
grows, so a span over it would dangle after an append.

`ReadOnlySpan<T>` is the spelling of `Span<const T>`.  Both parsers rewrite it,
so the two spellings are one type with one C representation, and every rule
below applies to both.  A read-only span is built the same way
(`ReadOnlySpan<int> view = Span(samples);`); it offers `tryGet` but not
`trySet`.  A `Span<T>` converts implicitly to `Span<const T>` wherever a
value of that type is expected (an initializer, an argument, or a conditional
whose branches are both `Span<T>`); the reverse is refused, and so is a
conditional with one branch of each type, which has no common C type.  A `Span<const T>` is a
structural component, so `Box<ReadOnlySpan<int>>` is refused by the span
storage rule below rather than by the rule against const generic arguments.

A span may be a lexical local or a function parameter.  It may not be stored in
global/static storage, fields, heap aggregates, closure captures, thread
captures, generic managed storage, or return values.  Aggregate and generic
containment is checked transitively, so wrapping a span does not make it
escapable.  These restrictions make the borrow nonescaping; the caller remains
responsible for keeping the backing storage alive for the whole call.

Both analyzers enforce the rule with the same diagnostics, for example:

| Position | Diagnostic |
| --- | --- |
| global | `Global 'escaped' cannot store nonescaping Span<T>` |
| return value | `Return type of function 'leak' cannot be nonescaping Span<T>` |
| lambda capture | `A lambda cannot capture nonescaping Span 'view'` |
| generic or managed storage | `Variable 'box' cannot contain nonescaping Span<T> in aggregate or managed storage` |
| callback signature | `Generic argument 1 of Typedef 'ReturningCallback' cannot be nonescaping Span<T>` |
| write through a read-only span | `Span<const T>.trySet is not available` |
| read-only span where a writable one is expected | `Argument 'values' to 'fill()' expects 'Span<int>' but got 'Span<const int>'` |
| array span, length given | `Span(Array<T>) takes its length from the array` |
| array span over a field, global or call | `Span(Array<T>) backing must be a local or parameter name` |
| array span over a nullable array | `Span(Array<T>) backing cannot be nullable` |
| freeing a borrowed array | `Cannot free borrowed owner 'values' while 'view' still borrows it` |
| other class objects, `Bytes` | `Span() backing must be a fixed array, a raw pointer, or an Array<T>` |
| conditional mixing the two | `Ternary branches have incompatible types 'Span<int>' and 'Span<const int>'` |

A class field of span type does not parse as a field declaration.

The intrinsic surface is bounded and checked:

- `length() -> size_t`
- `isEmpty() -> bool`
- `isValid() -> bool` (`null, 0` is valid; `null, nonzero` is invalid)
- `tryGet(size_t index, remove_cv(T)* output) -> bool`
- `trySet(size_t index, T value) -> bool`

Failed `tryGet`/`trySet` calls do not touch the output or backing storage.
Span construction and these operations introduce no allocation, lock, logging,
retry loop, or hidden ownership work.

## Typed atomics

`Atomic<T>` is direct, stable `_Atomic(T)` storage.  Phase 1 accepts `bool`,
`int`, `uint`, and raw pointer payloads.  Managed references, aggregates,
arrays, nested atomics, and qualified atomic owners are rejected.  Atomic
owners may be lexical variables, globals, or class fields, but may not be
copied, returned by value, passed by value, or embedded in a shallow-copyable
aggregate.  This stable-storage rule is checked transitively through aggregate
and generic shapes.  Pass `Atomic<T>*` when a helper needs access to an existing
owner.

Every operation requires a literal member of `MemoryOrder`; BTRC does not add a
hidden default order:

```btrc
Atomic<uint> cursor = Atomic(0u);
cursor.store(1u, MemoryOrder.RELEASE);
uint observed = cursor.load(MemoryOrder.ACQUIRE);
```

`MemoryOrder` contains `RELAXED`, `ACQUIRE`, `RELEASE`, `ACQ_REL`, and
`SEQ_CST`.  The legal C11 order domains are enforced exactly:

| operation | accepted orders |
| --- | --- |
| `load` | relaxed, acquire, seq_cst |
| `store` | relaxed, release, seq_cst |
| `exchange`, `fetchAdd`, `fetchSub`, `fetchAnd`, `fetchOr`, `fetchXor` | all five |
| compare-exchange success | all five |
| compare-exchange failure | relaxed, acquire, seq_cst, and not stronger than success |

`init`, `load`, `store`, `exchange`, the integral fetch operations, and
`compareExchangeStrong` lower directly to their C11 counterparts.  Each
translation unit also emits a compile-time proof that every instantiated atomic
payload is always lock-free (`ATOMIC_*_LOCK_FREE == 2`); a target that cannot
prove this fails to compile rather than silently introducing a lock.

## Canonical SPSC queue

`Library.Media.Realtime.SPSC` owns the sole fixed-capacity SPSC queue/ring implementation. Ordinary
managed code uses `SPSCQueue<T>`; `T` must be realtime POD. A stored raw callback
instead opens the same implementation explicitly and stores only its borrowed
storage pointer in the callback context:

```btrc
struct Command { int kind; unsigned long long token; };
struct AudioContext { struct SPSCQueueStorage* commands; };

struct SPSCQueueStorage* commands = null;
SPSCQueueOpenKind opened = SPSCQueues.tryOpen(
    64u, sizeof(struct Command), &commands);

@realtime bool nextCommand(
    struct AudioContext* context,
    struct Command* output
) {
    return SPSCQueues.tryPopBorrowed(context->commands, output);
}
```

`tryOpen` returns `SPSC_QUEUE_OPENED`, `SPSC_QUEUE_INVALID_ARGUMENT`,
`SPSC_QUEUE_CAPACITY_OUT_OF_RANGE`, `SPSC_QUEUE_SIZE_OVERFLOW`, or
`SPSC_QUEUE_OUT_OF_MEMORY`. On every failure it leaves the output null. On
success the caller owns the returned pointer and must call
`SPSCQueues.close(&queue)`, which nulls it, off the realtime path after both participating threads stop. A callback only
borrows the pointer; it may call `tryPushBorrowed` or `tryPopBorrowed` but may
not close it.

The raw boundary copies exactly the `valueSize` fixed at open. Callers must use
one concrete realtime-POD type and pass `sizeof(T)` plus `T*` values throughout
that storage's lifetime. The byte-erased representation is intentional at the
stored-C-callback boundary; the managed `SPSCQueue<T>` wrapper enforces the same
payload rule statically for ordinary code.

Construction allocates the payload buffer and cursors off the realtime path.
Borrowed push and pop are bounded operations with no allocation, destruction,
locks, logging, retry loops, or blocking. The implementation reserves one
sentinel slot and advances each cursor with a single branch at the end of the
buffer, so neither operation uses division or modulo. Copy cost is bounded by
the fixed element size supplied at open.

Exactly one producer may call `tryPush`, and exactly one consumer may call
`tryPop`.  The queue is FIFO.  A full push returns `false` without overwriting
unread data.  An empty pop returns `false` without changing its output.  Payload
publication is release/acquire ordered; producer- and consumer-owned cursors use
relaxed accesses.  Destruction is only valid after both participating threads
have stopped.

The queue intentionally composes `Atomic<uint>` and raw preallocated storage in
BTRC source. It is not a second compiler primitive, and product repositories
must not carry private substitutes for it.
