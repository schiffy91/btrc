# Runtime and ARC

The runtime is a set of C helpers that generated programs include as needed.
This page covers how helpers reach a program, how reference counting and the
cycle collector work, and how `throw` is lowered.

## Runtime assets

The helpers are written ahead of time as C in `src/runtime/core/`:

| File | Holds |
| --- | --- |
| `core.c` | Allocation, checked integer division and modulo, and hashing helpers |
| `strings.c` | String operations and the managed-string registry |
| `cycles.c` | Reference counting and the cycle collector |
| `threads.c`, `mutex.c` | `spawn`, `Thread<T>`, `Mutex<T>` |
| `process.c` | Process helpers |
| `trycatch.c` | Exception support |
| `errors.c` | The error-return exception runtime, for compiles run with `BTRC_ERROR_RETURN=1` |
| `gpu.c` | The GPU compute helper |
| `btrc_rt.h` | The single header a `--freestanding` build retargets |

`manifest.toml` in the same directory is the one description of them: each
helper's name, category, asset, order, dependencies and realtime effect, and
the libc calls a freestanding build must supply. The generator turns it into a catalog for each
compiler.

A helper reaches a program in three steps. IR generation refers to helpers by
catalog row and never writes helper source. The optimizer drops helpers that
nothing reaches and adds the dependencies of those that remain. The emitter
copies the selected helpers' text into the output in manifest order. A
program that uses no runtime symbol gets no runtime text.

## Reference counting

Every class instance begins with a header:

```c
typedef struct __btrc_arc_header {
    __btrc_arc_count rc;        /* all owned references */
    __btrc_arc_count edge_rc;   /* references held by managed slots */
    _Atomic(void*) live_witness;
    const __btrc_arc_type* type;
    __btrc_arc_incoming* incoming;
    void* deferred_next;
    unsigned char suppress_hook;
    _Atomic unsigned char in_suspects;
    _Atomic unsigned short pin_lock;
    _Atomic int state;
} __btrc_arc_header;
```

The header is 48 bytes. `type` points to an immutable descriptor of the
object's concrete class, so destruction and cycle visiting are correct even
when the release site knows only a base type.

Two counters carry the model. `rc` counts every owned reference. `edge_rc`
counts the references held by fields and collection slots, which the collector
can see. Their difference is the number of roots outside the object graph:
locals, arguments and thread captures.

| Operation | `rc` | `edge_rc` |
| --- | ---: | ---: |
| Construct | 1 | 0 |
| Retain or release a local, argument or thread root | ±1 | unchanged |
| Store into a field or collection slot | +1 | +1 |
| Erase from a field or collection slot | −1 | −1 |
| Move a slot, or return an owned value | unchanged | unchanged |

IR generation emits these operations as structured IR at ownership
boundaries. Replacing a slot retains the new value before publishing it, then
releases the old one. Returning a fresh value or an owned local transfers its
reference; returning a parameter, `self` or a field retains first. Code that
handles only primitives contains no counting.

The analyzer's ownership owners (`analyzer/ownership.py`,
`analyzer/ownership/`) decide which values are managed, and the lowering
owners (`ir/lowering/ownership.py`, `ir/lowering/ownership/`) emit the
operations.

Tuples, C structs, fixed arrays and rich-enum payloads are shallow: a class
reference inside one is borrowed and not counted.

### Strings

A `string` is a `char*` at every C boundary. Literals and strings from C are
borrowed, and retain and release do nothing to them. A string that btrc
allocates is registered in a process-wide side table with a count, so no
metadata sits in front of the characters. The registry is sharded so threads
can retain and release different strings in parallel
([string lifetime](../design/string-lifetime.md)).

### Element access in loops

Stage 5 removes counting and bounds checks that a loop provably does not
need. Both compilers run the same two owners after ARC elision
(`ir/optimization/loops.py`, `ir/optimization/Loops.btrc`).

Checked element accessors. A collection method shaped like `Array.get`,
`Array.set`, `Vector.get` or `Vector.set` (test the index against a length
field, raise and jump to the error exit on failure, otherwise read or store
one element of a data field) is recognized by that shape and treated as
changing no field. The ARC pass can then keep a borrowed field such as
`ring.data` pinned across `ring.data[i] = v` without a retain and release,
also through a chain of field loads (`self.ring.data[i]`) when the base
variable is stable and no statement between the load and the release can
change any field of the chain.

Bounds-check versioning. A counted innermost loop
`for (I = ...; I < BOUND; I++)` whose accessor calls have a receiver that is
an invariant local or parameter followed by invariant field loads, and an
index `I + C` where `C` sums invariant `int` locals and literals, gets a copy
in which those calls are direct element accesses through data pointers
loaded once before the loop. One test selects the copy: every receiver on
the path is non-null, `I + C >= 0` at entry, and `BOUND + C <= length` for
every access, computed in `long long`. When the test fails the original loop
runs unchanged, so an index out of range raises the same error at the same
iteration, after the same side effects. The pass refuses a loop when any of
these holds:

- the induction variable is not an `int` local, is addressed, or is changed
  in the body;
- the bound is not an `int` literal, an invariant `int` local, or an `int`
  field of an invariant local that nothing in the loop can change;
- the body or header calls anything that may change the receiver path, the
  data field or the length field (field-change summaries over the call graph;
  a libm function or a scalar GPU builtin such as `floatBitsToUint` changes
  nothing, while any other call to code outside the program, a store through
  a pointer or index, or an indirect call may change anything);
- the body retains, releases a receiver, contains a `try` handler, a
  `finally`, a source label, a native block, a nested loop, or a label that
  code outside the body jumps to;
- the index is not the induction variable plus invariants (`xs[i * 2]`), or
  the receiver or bound is a global.

Proven `restrict`. The hoisted data pointers are declared `restrict` only
when the copy touches memory through nothing else (no call but a pure libm
function or scalar GPU builtin, no index or dereference but through those pointers, no field
access but on a managed object), when every receiver's class provably owns
its data buffer alone (every store to the field stores null, a fresh
allocation or a reallocation of the same object's field, nothing takes its
address or copies the object, and no code outside the program receives the
object), and when the selecting test also proves each written receiver is a
different object from every other receiver. Module units and archives never
get `restrict`, because they do not see every method of a receiver class.
No alignment hint is emitted: strict C11 has no way to state one.

## The cycle collector

Counting alone never frees a cycle. The collector uses the two counters to
find cycles cheaply and trial deletion to confirm them.

- If `rc > edge_rc`, something outside the object graph holds the object, and
  it cannot be cycle garbage. A queued candidate in that state is dropped
  without looking at the graph.
- If `rc == edge_rc`, the object is held only by other managed objects. The
  collector takes a snapshot of the subgraph reachable from it, counts for
  each object the incoming edges that originate inside the snapshot, and
  marks as live every object with a reference from outside. Liveness spreads
  along outgoing edges. Whatever remains unmarked is a dead cycle and is
  detached and destroyed.

A class whose fields cannot reach a managed object has no visit function. It
is never a candidate, and it takes lock-free paths for retain and release.

The collector is safe across threads. Mutators record themselves in striped
gates so that a snapshot sees a stable graph without one global lock, slot
updates take a striped lock, and destructors run with no lock held, from a
per-thread deferred queue. The runtime uses C11 `stdatomic.h` directly, so a
freestanding build needs no platform lock header.
[ARC runtime invariants](../design/arc-runtime.md) states the lock order and
the invariants tests assert.

The compilers install cycle boundaries, the points in a program where pending
candidates are processed.

## Errors

This section describes the design in
[error-return exceptions](../design/error-return-exceptions.md) until the
implementation lands. The tree today lowers `throw` to `longjmp`, registers
every managed local in a thread-local cleanup stack, and keeps the safety
planner for that in `ir/optimization/setjmp/`. The source syntax is the same
before and after. The new lowering is in progress behind the
`BTRC_ERROR_RETURN=1` environment switch, with its runtime in `errors.c`;
until it is complete, a compile under that switch refuses `try`.

An error is a string. Each thread has one pending flag and one message buffer
of 1,024 bytes.

`throw` calls `__btrc_error_raise`, which copies the message, sets the flag,
and returns. The throwing function then returns a zero value of its return
type. Every call that can leave the flag set is followed by a check:

```c
int middle(int n) {
    Token* held = Token_new((n + 10));
    int r = risky(n);
    if (__btrc_tls.error_pending) goto __btrc_unwind_1;
    /* ... normal exit ... */
__btrc_unwind_1: ;
    /* release held */
    return 0;
}
```

The stages split the work:

- IR generation lowers `throw`, `try`, `catch` and `finally`, gives every
  managed local a slot that is null or owned at every point, and emits the
  release code for each scope statically. It places a check after every call
  that is not known to be clean. Its output is correct without further
  analysis.
- The optimizer builds the may-throw facts over the call graph, solves them,
  and deletes checks, labels and unwind code that no error can reach. A
  function that cannot throw contains no check and touches no thread-local
  state.

Module units and archives record the constraints, and the facts are solved
again on every build, because a missing check would let a caller continue with
a zero value.

`catch (string e)` copies the message and clears the flag before user code
runs. An error raised while another is pending is dropped. An error that
reaches the end of `main` prints `Unhandled exception: <message>` and exits
with status 1.

Three behaviors are fixed by this design:

- An error that escapes a destructor is fatal. The runtime prints
  `Unhandled exception: <message>` and exits at the destructor hook. Releases
  therefore never raise.
- Retaining an object that is being destroyed is fatal, except inside the
  destructor's own body, where it raises an ordinary error.
- No generated code transfers control across a foreign frame. A btrc function
  whose address is passed to C gets a thunk that stops an error at the
  boundary, a thread reports its error at `join`, and native adapters handle
  an error according to their binding. `setjmp` and `longjmp` appear in
  generated C only where user source names them.

`@realtime` functions contain no raise and no check.

`errors.c` replaces `trycatch.c`. The `setjmp` planner, `__btrc_launder` and
the dynamic cleanup stack are deleted with it.
