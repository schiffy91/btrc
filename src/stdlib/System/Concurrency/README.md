# `Library.BackgroundJobs`

`BackgroundJobExecutor` is the bounded worker-pool boundary for serialized
applications. It complements `spawn()`/`Thread.join()` when the owner loop must
remain responsive and poll completed work instead of blocking.

The executor owns 1–16 workers and 1–4096 fixed outstanding slots. Capacity
includes queued, running, and terminal-but-unpolled jobs. `poll()` is
owner-thread-only and strictly nonblocking: it returns `READY`, `EMPTY`, or
`BUSY` without waiting on a condition or worker.

Owners that schedule dependent work, such as a compiler waiting for the next
finished module, use `awaitCompletion()` instead. It is also owner-only. It
blocks on a condition until a completion is claimable and returns `READY`;
it returns `EMPTY` immediately when nothing is outstanding, so it cannot wait
forever on an idle executor, and `CLOSED` when a worker has failed or
synchronization fails. Each completion is handed over exactly once, whether
it is claimed by `poll()` or `awaitCompletion()`.

Each submission carries:

- a nonzero `BackgroundJobGeneration` and generated `BackgroundJobTicket`;
- a managed `BackgroundJobWork` subtype;
- an exact noncapturing `BackgroundJobAction` receiving that work and a typed
  `BackgroundJobCancellation` view.

The stdlib alone creates and destroys the native context envelope. Acceptance
retains the work for the executor; rejection retains nothing. The action runs
on a worker and checks cooperative cancellation with `cancellation.requested()`.
`poll()` moves the work into a typed `BackgroundJobCompletion`; product code
never handles a raw context or disposer. `close(DRAIN)` finishes admitted work;
`close(CANCEL_PENDING)` requests cancellation first. Both join every worker and
reclaim every unclaimed work item before returning. An action exception is
normalized to `BACKGROUND_JOB_FAILED` before it can cross the C ABI; actions
must eventually return after cancellation.

Queueing, cancellation and completion publication live in
`BackgroundJobExecutor.btrc`; `BackgroundJobs.btrc` is the group facade, which
also re-exports the worker-pool contracts. The package imports pthread
declarations through `BackgroundJobs/NativeThreads.h`; it does not link a
separate background-jobs C runtime.

`close()` currently blocks while joining workers. It is not a nonblocking UI
shutdown primitive: moving an uninterruptible native call onto a worker does
not make joining that worker safe on the UI executor. A failed join or
synchronization teardown retains the executor for an explicit same-mode retry;
do not drop its owner or report completion on failure. A worker-disposal error
is reported separately after resources have been reclaimed. Application owners
must preserve that error rather than treating a later `ALREADY_CLOSED` result
as successful shutdown.

## Native worker threads: `Library.BackgroundJobs.NativeWorker`

`NativeWorker` is the one owner of a joinable native thread that runs managed
code, shared by `BackgroundJobExecutor` (one per worker) and the Linux ALSA
stream. `start(body)` runs `body.workLoop()` (an `INativeWorkerBody`) on a new
pthread and returns a `NativeWorkerStartKind`: `STARTED`, `START_INVALID` for
a null body or a second start, `START_OUT_OF_MEMORY` or
`START_THREAD_FAILED`; only `STARTED` retains anything. While the thread lives, a calloc'd context retains the
worker and through it the body, so no thread outlives what it runs.
`join()` joins once, releases that context and drops the body; it returns
false only when the join itself failed, leaving everything live for a retry,
and an unstarted or joined worker joins trivially. `running()` is true between
a successful start and join, and `workerFailed()` reports a nonzero
`workLoop()` result or an exception. The thread enters BTRC only through the
runtime's foreign-thread boundary, so an exception or cleanup failure becomes
a failed worker instead of crossing the C ABI. That boundary has not yet
migrated to the checked callback-binding contract. A worker starts at most
once; its owner thread alone calls `start`, `join`, `running` and
`workerFailed` (a caller rule, not checked), and `runBody` is the thread
entry's internal hook, never called directly. One that is dropped unjoined
leaks its thread rather than freeing what the thread runs.

## Worker pools: `Library.BackgroundJobs.WorkerPools` and `HostWorkerPools`

Thread workers share the process-wide ARC lock, so ARC-heavy work does not
scale on them. Measured on macOS arm64, each thread building the same managed
object graphs took 0.73 s alone, 3.37 s as one of two, 17.2 s as one of four
and 69.0 s as one of eight. Work of that kind runs on worker processes.

`WorkerPools` holds the portable contracts. An `IWorkerRequestHandler`
answers one string request with one string reply; an `IWorkerPool` delivers
requests to idle workers, returns each reply exactly once through
`awaitReply()` (`READY`, `RAISED` with exactly what the handler threw, `EMPTY`
when nothing is outstanding, `FAILED` once any worker has failed, `TIMEOUT`
when a nonnegative timeout passes with no reply) and owns the workers'
lifetimes (`close()` lets them finish and reaps them, `terminate()` kills and
reaps them). After a `RAISED` reply the worker is idle again and the pool stays
open; the owner decides whether to raise it. `usage(worker)` is a reaped
worker's own `WorkerUsage`: user and system CPU time in microseconds and peak
resident memory in KiB on every host, or null before reaping, for the owner
itself and where the host reports none. `InlineWorkerPool` is a pool whose
single worker is the owner itself; it runs the same schedule, a handler that
throws reaches `awaitReply()` as `RAISED` exactly as a forked worker's does,
and it reports no usage.

`ProcessThreads.count()` is the process's live thread count, or -1 where the
host cannot tell: one `/proc/self/task` entry per thread on linux
(`Linux/ProcessThreadsProvider`), and on Apple's systems
(`Apple/ProcessThreadsProvider`) `proc_pidinfo` task info on macOS and the
threads Mach lists for the task on iOS and iPadOS, whose SDK has no libproc
(`Apple/ProcessThreads.c`, a C file the provider imports there). The macOS
half uses system headers alone and has no native binding: the portable
compiler imports the module, and its cross-release C must stand without a
macOS SDK or a file of this tree.

`HostWorkerPools` is the factory a host entry point hands to its owners. The
`[[package.providers]]` entries in `btrc.toml` select its `WorkerPoolProvider`
for the target: `Unix/WorkerPoolProvider` forks workers on linux and macOS,
and the root `WorkerPoolProvider` opens a single `InlineWorkerPool` on
windows, and on iOS and iPadOS, where an app may not start another process.
Consumers never name a provider.

One documented exception: the self-hosted compiler's `cli/WindowsMain.btrc`
passes no factory. Its C (`dist/btrcc-windows.c`) used to be transpiled for
the build host, where provider selection would have chosen the host's fork
provider, whose POSIX calls the Windows cross build cannot link. Since Stage
24 commit 1c it is transpiled with `--target windows-x86_64`, so selection
would choose the windows provider; the entry still passes no factory, and
`ModuleUnitCompiler` uses `InlineWorkerPool` directly, which is what the
windows provider would open. The Unix entries (`BtrccMain`, `MacOSMain`) pass
`HostWorkerPools`.

The Unix provider starts each worker as a copy of the owner at `open()`, so
it shares everything the owner had built copy-on-write and keeps what it
builds itself between requests. Owner and worker share one `AF_UNIX` socket
pair; frames are 16 lowercase hex digits of payload length and the payload,
and a reply's payload starts with one kind byte, `=` before an answer and `!`
before what the handler threw. A pool does not start while another thread
runs, since a lock that thread held at the fork would stay held forever in the
worker: `open()` returns null and the owner can answer inline. The owner reaps
each worker with `wait4`, which reports that worker's own usage.
The owner sends only to idle workers and reads every reply whole, so neither
side blocks the other on a full socket. A worker that exits, is killed or
writes a malformed frame fails the pool: every worker is terminated and
reaped, and no further request is accepted. Frames are written with
`send(MSG_NOSIGNAL)`, so a dead peer surfaces as a failed write or end of
input on either side; the pool never changes the process's `SIGPIPE`
disposition, and concurrent pools cannot undo each other's. Workers leave
through `_exit`, never running the owner's exit path or flushing its stdio
buffers twice. `suggestedWorkers()` is one per online CPU, at most four.

## Data-parallel loops: `Library.System.Concurrency.Parallel`

`Parallel.forRange(count, budget, worker)` calls `worker.run(index)` once for
every index in `0..count-1` and returns when all of them have run. The worker
is an `IParallelWork` (`ParallelWork.btrc`); a capturing lambda cannot be
passed as an argument, so the object's fields carry what a lambda would have
captured. `ParallelBudget.cores(n)` caps the threads one call occupies, the
calling thread included, and `ParallelBudget.all()` allows every online CPU
(`Parallel.machineCores()`).

The calling thread works through the range itself while idle workers of one
process-wide pool join it, up to its budget. Indices come in chunks from one
atomic counter, about eight chunks per thread. Calls from several threads, or
nested inside a worker, share the pool under their own caps; a call never
waits for a worker that has not joined it, so nesting cannot deadlock. After
the first exception no further chunk starts, and `forRange` throws that error
on the caller once the units already running have finished. Thread safety of
whatever `run()` touches is the caller's job: each index should write only its
own part of the output, or guard shared state with `Atomic` or a mutex.

The pool lives in `Unix/ParallelPoolProvider` on Linux, macOS and iOS: one
`NativeWorker` per online CPU minus the caller, started by the first call that
can use it and kept until the process exits. It does not reuse
`BackgroundJobExecutor`, whose submissions, polls and close belong to the
thread that opened it and whose jobs complete through polled tickets, while a
`forRange` call may come from any thread and blocks until its range is done.
It does reuse `NativeWorker` for the thread envelope and the foreign-thread
boundary. A worker waiting for work touches only the pool's mutex, conditions
and slot integers, never a managed value, and it releases everything a job
gave it before telling the caller it has left, so a caller returning from
`main` never races a worker's release. Once the pool has started, the process
stays multithreaded, so `HostWorkerPools`' forked workers, which refuse to fork
beside other threads, are no longer available to it. On Windows and Android
(`ParallelPoolProvider`) there is no pool yet: `machineCores()` is 1 and every
call runs inline.

## Native completion-ready subscription

`BackgroundJobExecutor.subscribeCompletionReady(BackgroundJobCompletionWake wake,
void* context, CallbackScope owner) -> ICallbackRegistration` runs on the
executor's owner thread and the scope's creating thread. There is exactly one
live endpoint per executor. A second subscription, a closed executor, an invalid
scope or a null wake throws; cancellation must complete before replacement.
The subscription participates in the scope's existing cancellation protocol.

`BackgroundJobCompletionWake` is `CFunction<void, void*, bool>`. It is a native
wake endpoint, **not a managed UI receiver**. The bool is the current ready level:
true while any terminal slots remain, false when they are drained. Registration
immediately publishes that level, including an already-terminal result; an empty
executor therefore calls the endpoint with false on subscription. Partial drains
keep it true. Cancellation and executor close clear it. The endpoint stores the
level in native/atomic storage and signals a bounded native wake source. Its GUI
adapter uses the application publisher path to schedule owner-thread draining.
Queue saturation cannot replace or consume a job completion.

The endpoint can run on a worker or the owner thread, under the queue mutex.
It must be bounded and nonthrowing, must never call any job API or invoke a UI
receiver, and must not acquire a lock held by an owner waiting on this queue.
Its context is borrowed raw storage: retain it until cancellation reports
`CALLBACK_CANCELLATION_COMPLETE` or executor close succeeds. A pending cancellation
seals further ready publication but retains the context until in-flight native
wakes finish. `pollCompletion` is nonblocking and retries that retirement;
synchronization failure is retryable through `cancel`. Old registration aliases
cannot cancel a later subscription. Close joins existing workers using the
existing blocking close contract, retires the endpoint and releases no context
it does not own. This hook is not a nonblocking shutdown adapter.

Only owner-thread `poll()` or `awaitCompletion()` transfers a
`BackgroundJobCompletion`. Unsubscribing never changes its ticket, result or
work ownership. No managed result is handed to a worker-side UI callback.
The paired, sanitized regression is
`test_background_jobs_runtime.py::test_completion_ready_subscription`.
