"""Verification suite for Wave F1 P0 safety, durability, process, tray, and media transport fixes."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.harness.runner import BTRC_TRANSPILE_TIMEOUT
from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.python.native_import_fixtures import apple_environment

ROOT = Path(__file__).resolve().parents[3]


def _host_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    base = apple_environment() if sys.platform == "darwin" else dict(os.environ)
    if extra:
        base.update(extra)
    return base


def _sanitizer_cc() -> str:
    if sys.platform == "darwin":
        return "/usr/bin/clang"
    for cc in HOST_C_COMPILERS:
        if "clang" in Path(cc).name:
            return cc
    return HOST_C_COMPILERS[0]


def _transpile(
    source_path: Path,
    out_c: Path,
    *,
    strict_imports: bool = True,
    target: str | None = None,
    no_stdlib: bool = False,
    extra_env: dict[str, str] | None = None,
    plan_path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-m", "src.compiler.python.main", str(source_path), "--no-cache", "-o", str(out_c)]
    if strict_imports:
        cmd.append("--strict-imports")
    if target is not None:
        cmd.extend(["--target", target])
    if no_stdlib:
        cmd.append("--no-stdlib")
    if plan_path is not None:
        cmd.extend(["--emit-link-plan", str(plan_path)])
    run_env = {**os.environ, **extra_env} if extra_env else None
    return subprocess.run(cmd, cwd=ROOT, env=run_env, capture_output=True, text=True, timeout=BTRC_TRANSPILE_TIMEOUT)


def _compile_and_run_btrc(
    tmp_path: Path,
    name: str,
    btrc_source: str,
    *,
    cc_flags: list[str] | None = None,
    strict_imports: bool = True,
    no_stdlib: bool = False,
    env: dict[str, str] | None = None,
    timeout: int = 60,
) -> subprocess.CompletedProcess[str]:
    src = tmp_path / f"{name}.btrc"
    out_c = tmp_path / f"{name}.c"
    exe = tmp_path / name
    src.write_text(btrc_source, encoding="utf-8")

    transpiled = _transpile(src, out_c, strict_imports=strict_imports, no_stdlib=no_stdlib)
    assert transpiled.returncode == 0, f"transpile failed:\n{transpiled.stderr}"

    flags = cc_flags if cc_flags is not None else ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
    cc = _sanitizer_cc()
    cc_env = _host_env() if cc == "/usr/bin/clang" else None
    built = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            *flags,
            str(out_c),
            "-lm",
            "-pthread",
            "-o",
            str(exe),
        ],
        cwd=ROOT,
        env=cc_env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert built.returncode == 0, f"C compile failed:\n{built.stderr}"
    run_env = _host_env(env)
    return subprocess.run([str(exe)], cwd=ROOT, env=run_env, capture_output=True, text=True, timeout=timeout)


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_cycles_adaptive_backoff_multithreaded_stress_asan(tmp_path: Path) -> None:
    """ARC cycle collector uses adaptive spin-then-park backoff and stays race/UB-free under contention."""
    cycles_src = (ROOT / "src/runtime/core/cycles.c").read_text(encoding="utf-8")
    assert "__btrc_arc_lock_backoff" in cycles_src
    assert "sched_yield" in cycles_src
    assert "nanosleep" in cycles_src

    btrc_code = """
class CycleNode {
    public CycleNode? next;
    public int value;
    public CycleNode(int value) {
        self.value = value;
        self.next = null;
    }
}

int cycleWorker(int tid) {
    int total = 0;
    for (int round = 0; round < 400; round++) {
        CycleNode a = CycleNode(tid + round);
        CycleNode b = CycleNode(tid + round + 1);
        a.next = b;
        b.next = a;
        total = total + a.value;
    }
    return total > 0 ? 1 : 0;
}

int main() {
    Thread<int> t0 = spawn(() => cycleWorker(0));
    Thread<int> t1 = spawn(() => cycleWorker(1));
    Thread<int> t2 = spawn(() => cycleWorker(2));
    Thread<int> t3 = spawn(() => cycleWorker(3));
    Thread<int> t4 = spawn(() => cycleWorker(4));
    Thread<int> t5 = spawn(() => cycleWorker(5));
    int ok = t0.join() + t1.join() + t2.join() + t3.join() + t4.join() + t5.join();
    if (ok != 6) { return 1; }
    print("PASS_CYCLES_BACKOFF");
    return 0;
}
"""
    run = _compile_and_run_btrc(tmp_path, "CyclesBackoffStress", btrc_code)
    assert run.returncode == 0, run.stderr
    assert "PASS_CYCLES_BACKOFF" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_cycles_deferred_drain_gates_on_suspect_threshold_and_collects_real_cycles(tmp_path: Path) -> None:
    """Temporary cyclic-typed drops must not trigger stop-the-world walks on every drop while real cycles still collect."""
    from src.compiler.python.runtime.catalog import RuntimeHelperCatalog

    roots = {
        "__btrc_safe_calloc",
        "__btrc_arc_retain",
        "__btrc_arc_release",
        "__btrc_arc_replace_edge",
        "__btrc_suspect",
        "__btrc_arc_topology_begin",
        "__btrc_arc_topology_complete",
        "__btrc_collect_cycles",
        "__btrc_flush_cycles",
        "__btrc_poll_cycles",
        "__btrc_arc_thread_state_cleanup",
        "__btrc_cycle_state_cleanup",
    }
    runtime_prefix = (
        "#define _DEFAULT_SOURCE\n"
        "#define _DARWIN_C_SOURCE\n"
        "#include <assert.h>\n"
        "#include <limits.h>\n"
        "#include <stdatomic.h>\n"
        "#include <stddef.h>\n"
        "#include <stdint.h>\n"
        "#include <stdio.h>\n"
        "#include <stdlib.h>\n"
        "#include <string.h>\n"
        "#include <time.h>\n\n"
        + "\n\n".join(helper.c_source for helper in RuntimeHelperCatalog().definitions_for(roots))
        + "\n"
    )

    probe_c = tmp_path / "CyclesThresholdProbe.c"
    probe_c.write_text(
        runtime_prefix
        + """
typedef struct ProbeNode {
    __btrc_arc_header arc;
    struct ProbeNode* next;
    int id;
} ProbeNode;

static int probe_alive = 0;
static int probe_hooks = 0;

static void* probe_slot_access(volatile void* slot, void* expected, void* replacement, int write) {
    ProbeNode* volatile* ptr = (ProbeNode* volatile*)slot;
    if (!write) return (void*)(*ptr);
    if ((void*)(*ptr) != expected) return (void*)(*ptr);
    *ptr = (ProbeNode*)replacement;
    return expected;
}

static void probe_visit(void* raw, __btrc_field_visit_fn fn, void* ctx);
static void probe_destroy(void* raw);
static void probe_hook(void* raw);
static int probe_hook_guard(__btrc_hook_fn hook, void* object, char* err, size_t err_cap) {
    if (err && err_cap) err[0] = '\\0';
    hook(object);
    return 0;
}
static void probe_raise(const char* message) {
    fprintf(stderr, "probe_raise: %s\\n", message ? message : "");
    abort();
}

static const __btrc_arc_type probe_type = {
    .visit = probe_visit,
    .destroy = probe_destroy,
    .hook = probe_hook,
    .guard = probe_hook_guard,
    .raise = probe_raise,
};

static void probe_visit(void* raw, __btrc_field_visit_fn fn, void* ctx) {
    ProbeNode* node = (ProbeNode*)raw;
    if (node->next) fn((volatile void*)&node->next, probe_slot_access, &probe_type, ctx);
}

static void probe_hook(void* raw) {
    (void)raw;
    probe_hooks++;
}

static void probe_destroy(void* raw) {
    ProbeNode* node = (ProbeNode*)raw;
    __btrc_arc_replace_edge((volatile void*)&node->next, probe_slot_access, NULL, node, &probe_type, 0);
    probe_alive--;
    free(node);
}

static ProbeNode* probe_new(int id) {
    ProbeNode* node = (ProbeNode*)__btrc_safe_calloc(1, sizeof(ProbeNode));
    node->arc.rc = 1;
    node->arc.type = &probe_type;
    node->arc.state = __BTRC_ARC_LIVE;
    node->id = id;
    probe_alive++;
    return node;
}

int main(void) {
    /* 1. Rooted live cyclic pair (simulating AppKit view <-> state) plus 1 sub-threshold suspect. */
    ProbeNode* view = probe_new(1);
    ProbeNode* state = probe_new(2);
    __btrc_arc_replace_edge((volatile void*)&view->next, probe_slot_access, state, view, &probe_type, 1);
    __btrc_arc_replace_edge((volatile void*)&state->next, probe_slot_access, view, state, &probe_type, 0);
    /* state has rc == edge_rc == 1 (rooted via view): seed it into suspects directly. */
    __btrc_suspect(state, probe_visit, probe_destroy);
    assert(atomic_load_explicit(&__btrc_suspect_count_atomic, memory_order_acquire) == 1);

    unsigned long long walks_before = atomic_load_explicit(&__btrc_cycle_collections_atomic, memory_order_acquire);

    /* 2. Drop 2,000 temporary objects that have BOTH type->visit and type->hook.
     *    Before the threshold fix, EVERY SINGLE drop triggered __btrc_collect_cycles_once(). */
    for (int i = 0; i < 2000; i++) {
        ProbeNode* tmp = probe_new(100 + i);
        __btrc_arc_release(tmp, &probe_type);
    }
    unsigned long long walks_after_temps = atomic_load_explicit(&__btrc_cycle_collections_atomic, memory_order_acquire);
    assert(walks_after_temps == walks_before);
    assert(probe_alive == 2);

    /* 2b. A temporary wrapper holding a reference to the LIVE rooted view must NOT trigger a walk either. */
    for (int i = 0; i < 100; i++) {
        ProbeNode* wrapper = probe_new(5000 + i);
        __btrc_arc_replace_edge((volatile void*)&wrapper->next, probe_slot_access, view, wrapper, &probe_type, 0);
        __btrc_arc_release(wrapper, &probe_type);
    }
    assert(atomic_load_explicit(&__btrc_cycle_collections_atomic, memory_order_acquire) == walks_before);
    assert(probe_alive == 2);

    /* 3. A single-threaded topology mutation with a sub-threshold suspect must NOT force a walk either. */
    void* volatile topo = __btrc_arc_topology_begin();
    ProbeNode* tmp_in_topo = probe_new(9999);
    __btrc_arc_release(tmp_in_topo, &probe_type);
    __btrc_arc_topology_complete(&topo);
    assert(atomic_load_explicit(&__btrc_cycle_collections_atomic, memory_order_acquire) == walks_before);
    assert(probe_alive == 2);

    /* 4. Accumulating >= 128 new suspects crosses the growth watermark and triggers automatic collection. */
    for (int i = 0; i < 140; i++) {
        ProbeNode* a = probe_new(20000 + i * 2);
        ProbeNode* b = probe_new(20001 + i * 2);
        __btrc_arc_replace_edge((volatile void*)&a->next, probe_slot_access, b, a, &probe_type, 0);
        __btrc_arc_replace_edge((volatile void*)&b->next, probe_slot_access, a, b, &probe_type, 0);
        __btrc_arc_release(a, &probe_type);
        __btrc_arc_release(b, &probe_type);
        /* Drop a temporary cyclic-typed object so deferred drain evaluates the watermark. */
        ProbeNode* trigger = probe_new(40000 + i);
        __btrc_arc_release(trigger, &probe_type);
    }
    unsigned long long walks_after_burst = atomic_load_explicit(&__btrc_cycle_collections_atomic, memory_order_acquire);
    assert(walks_after_burst > walks_before);
    assert(walks_after_burst < 10ULL);

    /* 5. Explicit __btrc_collect_cycles() deterministically reclaims any remaining sub-threshold cycles. */
    ProbeNode* subA = probe_new(50000);
    ProbeNode* subB = probe_new(50001);
    __btrc_arc_replace_edge((volatile void*)&subA->next, probe_slot_access, subB, subA, &probe_type, 0);
    __btrc_arc_replace_edge((volatile void*)&subB->next, probe_slot_access, subA, subB, &probe_type, 0);
    __btrc_arc_release(subA, &probe_type);
    __btrc_arc_release(subB, &probe_type);
    __btrc_collect_cycles();
    assert(probe_alive == 2);

    /* 6. Release the rooted view <-> state cycle and verify shutdown teardown collects it cleanly. */
    __btrc_arc_release(view, &probe_type);
    __btrc_cycle_state_cleanup();
    assert(probe_alive == 0);
    printf("PASS_CYCLES_THRESHOLD\\n");
    return 0;
}
""",
        encoding="utf-8",
    )
    exe = tmp_path / "CyclesThresholdProbe"
    cc = _sanitizer_cc()
    built = subprocess.run(
        [
            cc,
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wno-unused-function",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-O2",
            str(probe_c),
            "-pthread",
            "-o",
            str(exe),
        ],
        cwd=ROOT,
        env=_host_env() if cc == "/usr/bin/clang" else None,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert built.returncode == 0, built.stderr
    run = subprocess.run([str(exe)], cwd=ROOT, env=_host_env(), capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, run.stderr
    assert "PASS_CYCLES_THRESHOLD" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_ui_watchdog_atomic_race_free_under_tsan(tmp_path: Path) -> None:
    """UIWatchdog uses atomic state and short-circuits non-UI threads cleanly under ThreadSanitizer."""
    btrc_code = """
import Library.UI.Native.UIWatchdog;

static Atomic<bool> gStopWatchdogWorkers;
static Atomic<int> gWatchdogWorkerChecks;

int watchdogWorker() {
    int local = 0;
    for (int iter = 0; iter < 25000; iter++) {
        UIWatchdog.checkBlocking("worker-io");
        local++;
        if (gStopWatchdogWorkers.load(MemoryOrder.ACQUIRE) && iter > 2000) { break; }
    }
    gWatchdogWorkerChecks.fetchAdd(local, MemoryOrder.RELAXED);
    return 0;
}

int main() {
    UIWatchdog.resetMetrics();
    UIWatchdog.setFailOnBlocking(true);

    // Confirm UI thread catches blocking calls inside an active dispatch without allow scope.
    long long t0 = UIWatchdog.enter("main-turn");
    bool uiCaught = false;
    try {
        UIWatchdog.checkBlocking("main-thread-blocking-op");
    } catch (string e) {
        uiCaught = e.contains("blocking call");
    }
    if (!uiCaught) {
        UIWatchdog.leave("main-turn", t0);
        return 1;
    }
    UIWatchdog.enterBlocking();
    UIWatchdog.checkBlocking("allowed-blocking-op");
    UIWatchdog.leaveBlocking();
    UIWatchdog.leave("main-turn", t0);

    // Hammer checkBlocking from 4 worker threads while UI thread mutates state concurrently.
    gStopWatchdogWorkers.store(false, MemoryOrder.RELEASE);
    gWatchdogWorkerChecks.store(0, MemoryOrder.RELEASE);

    Thread<int> w0 = spawn(() => watchdogWorker());
    Thread<int> w1 = spawn(() => watchdogWorker());
    Thread<int> w2 = spawn(() => watchdogWorker());
    Thread<int> w3 = spawn(() => watchdogWorker());

    for (int round = 0; round < 3000; round++) {
        long long started = UIWatchdog.enter("ui-loop");
        UIWatchdog.enterBlocking();
        UIWatchdog.checkBlocking("ui-allowed");
        UIWatchdog.leaveBlocking();
        UIWatchdog.leave("ui-loop", started);
    }
    gStopWatchdogWorkers.store(true, MemoryOrder.RELEASE);

    if (w0.join() + w1.join() + w2.join() + w3.join() != 0) { return 2; }
    UIWatchdog.setFailOnBlocking(false);
    if (gWatchdogWorkerChecks.load(MemoryOrder.ACQUIRE) < 8000) { return 3; }
    if (UIWatchdog.blockingViolationCount() != 1) { return 4; }
    print("PASS_UI_WATCHDOG_TSAN");
    return 0;
}
"""
    run = _compile_and_run_btrc(
        tmp_path,
        "UIWatchdogTsan",
        btrc_code,
        cc_flags=["-fsanitize=thread", "-fno-omit-frame-pointer", "-g"],
    )
    assert run.returncode == 0, run.stderr
    assert "PASS_UI_WATCHDOG_TSAN" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_background_dispatch_never_drops_ui_completion_off_thread_asan(tmp_path: Path) -> None:
    """BackgroundDispatch keeps UI completions strictly on the UI thread across cancel/error/complete storms."""
    btrc_code = """
import Library.Core.Time.Timer;
import Library.Interop.Callback;
import Library.Media.Image;
import Library.System.Concurrency.ConcurrentQueue;
import Library.UI.Native.App;
import Library.UI.Native.BackgroundDispatch;
import Library.UI.Native.IApplication;
import Library.UI.Native.IButton;
import Library.UI.Native.IClipboard;
import Library.UI.Native.IContainer;
import Library.UI.Native.IDirectoryPicker;
import Library.UI.Native.IFilePicker;
import Library.UI.Native.IGPUView;
import Library.UI.Native.IGrid;
import Library.UI.Native.IImageView;
import Library.UI.Native.ILabel;
import Library.UI.Native.ILevelIndicator;
import Library.UI.Native.IPanel;
import Library.UI.Native.IProgressIndicator;
import Library.UI.Native.IScrollView;
import Library.UI.Native.ISelect;
import Library.UI.Native.ISlider;
import Library.UI.Native.IStack;
import Library.UI.Native.ITextField;
import Library.UI.Native.IView;
import Library.UI.Native.IWindow;
import Library.UI.Native.Menu;
import Library.UI.Native.UIWatchdog;

#include <stdlib.h>

static unsigned long long gUiThreadToken = 0ULL;
static int gCompleted = 0;
static int gErrored = 0;
static int gDestroyed = 0;

void assertOnUiThread() {
    if (btrcUiCurrentThreadToken() != gUiThreadToken) {
        abort();
    }
}

class HeadlessPublisher implements IApplicationPublisher {
    private Atomic<int> _lastSeq;
    public ConcurrentQueue<long long> wakeups;

    public HeadlessPublisher() {
        self._lastSeq.init(0);
        self.wakeups = new ConcurrentQueue<long long>(4096);
    }

    public PublishOutcome tryPublish(long long generation, long long sequence, WorkSuspensionPolicy suspension, long long replacementKey, long long payload) {
        (void)generation;
        (void)suspension;
        (void)replacementKey;
        (void)payload;
        int seq32 = (int)sequence;
        int prev = self._lastSeq.load(MemoryOrder.ACQUIRE);
        if (seq32 <= prev) { return PUBLISH_STALE; }
        while (!self._lastSeq.compareExchangeStrong(&prev, seq32, MemoryOrder.ACQ_REL, MemoryOrder.ACQUIRE)) {
            if (seq32 <= prev) { return PUBLISH_STALE; }
        }
        self.wakeups.push(sequence);
        return PUBLISH_ACCEPTED;
    }

    public PublishCancelOutcome requestCancel(long long generation, long long sequence) {
        (void)generation;
        (void)sequence;
        return PUBLISH_CANCEL_REQUESTED;
    }

    public bool isOpen() { return true; }
    public CallbackCancellation cancel() { return CALLBACK_CANCELLATION_COMPLETE; }
    public CallbackCancellation pollCompletion() { return CALLBACK_CANCELLATION_COMPLETE; }
}

class HeadlessApp implements IApplication {
    public HeadlessPublisher? publisher;
    public IApplicationPublicationHandler? handler;

    public HeadlessApp() {
        self.publisher = null;
        self.handler = null;
    }

    public IApplicationPublisher createPublisher(int capacity, IApplicationPublicationHandler handler, CallbackScope owner) {
        (void)capacity;
        (void)owner;
        var pub = HeadlessPublisher();
        self.publisher = pub;
        self.handler = handler;
        return pub;
    }

    public void pumpOnce() {
        HeadlessPublisher? pub = self.publisher;
        IApplicationPublicationHandler? h = self.handler;
        if (pub == null || h == null) { return; }
        while (true) {
            var next = pub.wakeups.tryPop();
            if (next.kind != CONCURRENT_QUEUE_READY) { break; }
            var ap = ApplicationPublication();
            ap.generation = 1LL;
            ap.sequence = next.value();
            ap.replacementKey = 1LL;
            ap.payload = 1LL;
            h.deliver(ap);
        }
    }

    public ICallbackRegistration? schedule(IApplicationWork work, double delaySeconds, WorkSuspensionPolicy policy, long long replacementKey) { throw "unused"; }
    public IApplicationHostAttachment attachHost(IApplicationHost host, CallbackScope owner) { throw "unused"; }
    public IWindow createWindow(string title, double width, double height) { throw "unused"; }
    public IButton createButton(string title) { throw "unused"; }
    public ITextField createTextField(string text, string placeholder) { throw "unused"; }
    public IContainer createContainer() { throw "unused"; }
    public IStack createRow(double spacing) { throw "unused"; }
    public IStack createColumn(double spacing) { throw "unused"; }
    public IGPUView createGPUView(bool capture) { throw "unused"; }
    public ILabel createLabel(string text) { throw "unused"; }
    public IImageView createImageView() { throw "unused"; }
    public IPanel createPanel(RGBA fill, double radius) { throw "unused"; }
    public IProgressIndicator createProgressIndicator() { throw "unused"; }
    public ILevelIndicator createLevelIndicator(double warning, double critical) { throw "unused"; }
    public ISlider createSlider(double minimum, double maximum, int intervals) { throw "unused"; }
    public ISelect createSelect() { throw "unused"; }
    public IScrollView createScrollView() { throw "unused"; }
    public IGrid createGrid(int columns, int rows, double columnSpacing, double rowSpacing) { throw "unused"; }
    public AppKeyModifiers modifierState() { throw "unused"; }
    public bool hasSystemMenuBar() { return false; }
    public bool hasNativeContextMenus() { return false; }
    public ICallbackRegistration setMenuBar(MenuBar bar, IMenuHandler handler, CallbackScope owner) { throw "unused"; }
    public void setAppName(string name) { (void)name; }
    public ICallbackRegistration showContextMenu(IView view, double x, double y, Menu menu, IMenuHandler handler, CallbackScope owner) { throw "unused"; }
    public ICallbackRegistration chooseFileAsync(FilePickerRequest request, IFilePickerHandler handler, CallbackScope owner) { throw "unused"; }
    public ICallbackRegistration chooseDirectoryAsync(DirectoryPickerRequest request, IDirectoryPickerHandler handler, CallbackScope owner) { throw "unused"; }
    public void post(IApplicationWork work) { throw "unused"; }
    public ICallbackRegistration postAfter(double delaySeconds, IApplicationWork work) { throw "unused"; }
    public void retireScope(CallbackScope scope) { scope.cancel(); }
    public IClipboard clipboard() { throw "unused"; }
    public bool isRunning() { return true; }
    public void run() {}
    public void requestQuit() {}
    public CallbackCancellation close() {
        HeadlessPublisher? pub = self.publisher;
        self.publisher = null;
        self.handler = null;
        if (pub != null) { pub.wakeups.close(); }
        return CALLBACK_CANCELLATION_COMPLETE;
    }
    public CallbackCancellation pollClose() { return CALLBACK_CANCELLATION_COMPLETE; }
}

class SampleWork implements IBackgroundWork {
    private int _id;
    private bool _shouldThrow;

    public SampleWork(int id, bool shouldThrow) {
        self._id = id;
        self._shouldThrow = shouldThrow;
    }

    public void run() {
        if ((self._id % 7) == 0) { Timer.sleepMillis(1); }
        if (self._shouldThrow) { throw "boom"; }
    }
}

class UIAffinedCompletion implements IBackgroundCompletion {
    private int _id;

    public UIAffinedCompletion(int id) {
        assertOnUiThread();
        self._id = id;
    }

    @ui public void onComplete() {
        assertOnUiThread();
        gCompleted++;
    }

    @ui public void onError(string error) {
        assertOnUiThread();
        if (error == "boom") { gErrored++; }
    }

    public void __del__() {
        assertOnUiThread();
        gDestroyed++;
    }
}

int main() {
    gUiThreadToken = btrcUiCurrentThreadToken();
    HeadlessApp app1 = HeadlessApp();
    GUIBackgroundDispatcher dispatcher = GUIBackgroundDispatcher.require(app1);
    if (dispatcher.workerCount() < 4) { return 1; }

    int totalJobs = 300;
    Vector<BackgroundDispatchHandle> handles = [];
    for (int i = 0; i < totalJobs; i++) {
        bool fail = (i % 5) == 0;
        var handle = BackgroundDispatchHandle();
        var action = GUIBackgroundWorkAction(SampleWork(i, fail), UIAffinedCompletion(i), handle);
        var job = BackgroundDispatchJob(action, handle, dispatcher.readyQueue(), dispatcher.publisher(), dispatcher.nextSequence());
        dispatcher.submit(job);
        handles.push(handle);
        if ((i % 3) == 0) {
            handle.cancel();
        }
        if ((i % 10) == 0) {
            app1.pumpOnce();
        }
    }

    // Drain until all jobs settle on the UI thread.
    for (int waitRound = 0; waitRound < 400; waitRound++) {
        app1.pumpOnce();
        if (dispatcher.pendingCompletionCount() == 0) { break; }
        Timer.sleepMillis(5);
    }
    app1.pumpOnce();
    if (dispatcher.pendingCompletionCount() != 0) { return 2; }
    if (dispatcher.publishFailureCount() != 0) { return 3; }
    if (gCompleted == 0 || gErrored == 0) { return 4; }
    if (gDestroyed != totalJobs) { return 5; }

    // Switching application via require() must cleanly shut down prior dispatcher without leaking.
    HeadlessApp app2 = HeadlessApp();
    GUIBackgroundDispatcher dispatcher2 = GUIBackgroundDispatcher.require(app2);
    if (dispatcher2.workerCount() < 4) { return 6; }
    GUIBackgroundSlot.shutdown();
    app1.close();
    app2.close();

    print("PASS_BG_DISPATCH_STRESS");
    return 0;
}
"""
    run = _compile_and_run_btrc(tmp_path, "BackgroundDispatchStress", btrc_code)
    assert run.returncode == 0, run.stderr
    assert "PASS_BG_DISPATCH_STRESS" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS or os.name == "nt", reason="POSIX filesystem test")
def test_filesystem_atomic_durability_umask_and_streaming_copy(tmp_path: Path) -> None:
    """FileSystem.writeAtomicBytes respects umask, uses F_FULLFSYNC on Darwin + parent dir sync, and copyFile streams."""
    work_dir = tmp_path / "fs_work"
    work_dir.mkdir()

    btrc_code = f"""
import Library.System.FileSystem;

#include <sys/stat.h>

int fileMode(string path) {{
    struct stat st;
    if (stat(path, &st) != 0) {{ return -1; }}
    return (int)(st.st_mode & 0o777);
}}

int main() {{
    string root = "{work_dir}";

    // 1. writeAtomicBytes respects process umask instead of forcing 0o644.
    mode_t oldMask = umask(0o077);
    string maskedPath = root + "/masked.bin";
    Bytes payload = Bytes.fromString("durable-masked-data");
    if (!FileSystem.writeAtomicBytes(maskedPath, payload)) {{
        umask(oldMask);
        return 1;
    }}
    int maskedMode = fileMode(maskedPath);
    if (maskedMode != 0o600) {{
        umask(oldMask);
        return 2;
    }}

    // 2. With permissive umask 0o022, writeAtomicBytes gets 0o644 while Private helpers enforce 0o600.
    umask(0o022);
    string publicPath = root + "/public.bin";
    if (!FileSystem.writeAtomicBytes(publicPath, payload)) {{
        umask(oldMask);
        return 3;
    }}
    if (fileMode(publicPath) != 0o644) {{
        umask(oldMask);
        return 4;
    }}
    string privBytesPath = root + "/priv_bytes.bin";
    if (!FileSystem.writeAtomicBytesPrivate(privBytesPath, payload)) {{
        umask(oldMask);
        return 5;
    }}
    if (fileMode(privBytesPath) != 0o600) {{
        umask(oldMask);
        return 6;
    }}
    string privTextPath = root + "/priv_text.txt";
    if (!FileSystem.writeAtomicPrivate(privTextPath, "secret-token")) {{
        umask(oldMask);
        return 7;
    }}
    if (fileMode(privTextPath) != 0o600) {{
        umask(oldMask);
        return 8;
    }}

    // 3. Streaming copyFile across > 5 MiB (> 5 chunks of 1 MiB) and atomic replace of existing file.
    string srcPath = root + "/large_src.bin";
    string dstPath = root + "/large_dst.bin";
    if (!FileSystem.writeAtomic(dstPath, "stale-content")) {{
        umask(oldMask);
        return 9;
    }}
    int totalLen = 5 * 1024 * 1024 + 137;
    Bytes big = Bytes.zeros(totalLen);
    for (int i = 0; i < totalLen; i++) {{
        big.set(i, (i * 31 + 17) & 0xFF);
    }}
    if (!FileSystem.writeAtomicBytes(srcPath, big)) {{
        umask(oldMask);
        return 10;
    }}
    umask(0o077);
    if (!FileSystem.copyFile(srcPath, dstPath)) {{
        umask(oldMask);
        return 11;
    }}
    umask(oldMask);
    if (fileMode(dstPath) != 0o600) {{ return 12; }}
    Bytes copied = FileSystem.readBytes(dstPath);
    if (copied.length != totalLen) {{ return 13; }}
    for (int i = 0; i < totalLen; i += 97) {{
        if (copied.get(i) != big.get(i)) {{ return 14; }}
    }}
    if (copied.get(totalLen - 1) != big.get(totalLen - 1)) {{ return 15; }}

    print("PASS_FS_DURABILITY");
    return 0;
}}
"""
    run = _compile_and_run_btrc(tmp_path, "FsDurability", btrc_code)
    assert run.returncode == 0, run.stderr
    assert "PASS_FS_DURABILITY" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS or os.name == "nt", reason="POSIX filesystem test")
def test_filesystem_durability_syscalls_follow_the_target(tmp_path: Path) -> None:
    """The macOS row syncs through F_FULLFSYNC and Linux does not; both sync the parent directory."""
    from src.compiler.python.frontend.packages import PackageTarget
    from src.runtime.link_plan.native_plan import NativePlanError, TargetToolchain
    from tests.harness.runner import TargetEnvironment, TargetRows

    # FileSystem imports a native header, which the macOS row reads through its SDK.
    row = PackageTarget.parse("macos-aarch64").row
    try:
        toolchain = TargetToolchain(row)
        if not TargetRows.is_host(row):
            toolchain.sysroot()
    except NativePlanError as error:
        pytest.skip(f"requires target toolchain/sysroot for {row.label}: {error}")
    probe_src = tmp_path / "FsSyncProbe.btrc"
    probe_src.write_text(
        'import Library.System.FileSystem;\nint main() { return FileSystem.writeAtomic("/tmp/x", "a") ? 0 : 1; }\n',
        encoding="utf-8",
    )
    mac_c = tmp_path / "FsSyncProbe_mac.c"
    lin_c = tmp_path / "FsSyncProbe_lin.c"
    with TargetEnvironment(row, toolchain, tmp_path / f"env-{row.label}").applied():
        mac_res = _transpile(probe_src, mac_c, target="macos-aarch64")
    assert mac_res.returncode == 0, mac_res.stderr
    lin_res = _transpile(
        probe_src,
        lin_c,
        target="linux-x86_64",
        extra_env={"BTRC_NATIVE_TARGET": "x86_64-unknown-linux-gnu"},
    )
    assert lin_res.returncode == 0, lin_res.stderr
    mac_text = mac_c.read_text(encoding="utf-8")
    lin_text = lin_c.read_text(encoding="utf-8")
    assert "F_FULLFSYNC" in mac_text
    assert "syncParentDirectory" in mac_text
    assert "F_FULLFSYNC" not in lin_text
    assert "syncParentDirectory" in lin_text


@pytest.mark.skipif(not HOST_C_COMPILERS or os.name == "nt", reason="POSIX parent-death SIGKILL test")
def test_background_process_kill_on_drop_os_parent_death(tmp_path: Path) -> None:
    """When a parent started a child with killOnDrop=true and receives SIGKILL, the child exits promptly."""
    middleman_src = tmp_path / "Middleman.btrc"
    middleman_c = tmp_path / "Middleman.c"
    middleman_exe = tmp_path / "Middleman"
    # The child is the host's sleep wherever it lives: NixOS has no /bin/sleep.
    sleep = shutil.which("sleep")
    assert sleep is not None, "sleep is not on PATH"
    middleman_src.write_text(
        """
import Library.Core.Time.Timer;
import Library.System.Process.ChildProcess;
import Library.System.Process.Command;

#include <stdio.h>

int main() {
    BackgroundProcess child = BackgroundProcess.start(
        "SLEEP_PATH",
        ["60"],
        stdout=COMMAND_OUTPUT_SUPPRESS,
        stderr=COMMAND_OUTPUT_SUPPRESS,
        stdinMode=CHILD_STDIN_NULL,
        killOnDrop=true
    );
    printf("CHILD_PID=%d\\n", child.pid());
    fflush(stdout);
    // Stay alive until the test harness sends SIGKILL to this middleman.
    while (true) {
        Timer.sleepMillis(50);
    }
    return 0;
}
""".replace("SLEEP_PATH", sleep),
        encoding="utf-8",
    )
    transpiled = _transpile(middleman_src, middleman_c)
    assert transpiled.returncode == 0, transpiled.stderr
    built = subprocess.run(
        [
            _sanitizer_cc(),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            str(middleman_c),
            "-pthread",
            "-o",
            str(middleman_exe),
        ],
        cwd=ROOT,
        env=_host_env(),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert built.returncode == 0, built.stderr

    proc = subprocess.Popen(
        [str(middleman_exe)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    grandchild_pid: int | None = None
    try:
        assert proc.stdout is not None
        line = proc.stdout.readline().strip()
        assert line.startswith("CHILD_PID="), f"unexpected middleman output: {line!r}"
        grandchild_pid = int(line.split("=", 1)[1])
        assert grandchild_pid > 1

        # Confirm grandchild is genuinely running before killing middleman.
        os.kill(grandchild_pid, 0)

        # Hard-kill middleman with SIGKILL (bypassing __del__!).
        proc.kill()
        proc.wait(timeout=5)

        # OS parent-death cleanup (kqueue EVFILT_PROC on macOS, PR_SET_PDEATHSIG on Linux)
        # must terminate the grandchild promptly instead of leaving an orphan sleep 60.
        deadline = time.monotonic() + 4.0
        exited = False
        while time.monotonic() < deadline:
            try:
                os.kill(grandchild_pid, 0)
            except ProcessLookupError:
                exited = True
                break
            time.sleep(0.05)
        assert exited, f"grandchild PID {grandchild_pid} survived SIGKILL of parent (orphan leak)"
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        if grandchild_pid is not None:
            with contextlib.suppress(ProcessLookupError):
                os.kill(grandchild_pid, signal.SIGKILL)


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_tray_argv_commands_and_zero_windows_cmd_exe(tmp_path: Path) -> None:
    """TrayModel supports structured argv commands safely and WindowsTray has zero cmd.exe shell interpolation."""
    win_tray = (ROOT / "src/stdlib/UI/Native/Tray/Windows/WindowsTray.btrc").read_text(encoding="utf-8")
    assert "cmd.exe" not in win_tray.lower()
    assert '"/C"' not in win_tray
    assert "Process.run(" in win_tray

    btrc_code = """
import Library.UI.Native.Tray.TrayModel;

int main() {
    // Shell metacharacters must remain literal argv arguments, never split or shell-interpreted.
    TrayCommand? parsed = TrayCommand.parseArgv("mytool --arg \\"hello & calc.exe\\" 'a;b|c' $(id)");
    if (parsed == null) { return 1; }
    if (parsed.executable != "mytool") { return 2; }
    if (parsed.args.length != 4) { return 3; }
    if (parsed.args.get(0) != "--arg") { return 4; }
    if (parsed.args.get(1) != "hello & calc.exe") { return 5; }
    if (parsed.args.get(2) != "a;b|c") { return 6; }
    if (parsed.args.get(3) != "$(id)") { return 7; }

    Tray sub = Tray("Sub").itemArgv("Nested", "/usr/bin/env", ["FOO=bar & baz"]).attentionArgv("/bin/true", []);
    Tray tray = Tray("App")
        .onClickArgv("/usr/bin/true", ["--flag", "a&b"])
        .itemArgv("Run", "/bin/echo", ["literal;echo pwned"])
        .checkItemArgv("Toggle", "/bin/echo", ["toggle"], "/bin/true", [])
        .radioItemArgv("Mode", "/bin/echo", ["mode"], "/bin/false", [])
        .statusArgv("State", "/bin/echo", ["ready"])
        .attentionArgv("/bin/false", [])
        .submenu("More", sub);

    TrayCommand? clickCmd = tray.clickCommandArgv;
    if (clickCmd == null || clickCmd.executable != "/usr/bin/true") { return 8; }
    if (tray.items.length != 6) { return 9; }
    TrayCommand? runCmd = tray.items.get(0).commandArgv;
    if (runCmd == null || runCmd.args.get(0) != "literal;echo pwned") { return 10; }
    if (!tray.items.get(1).hasStateCommand() || !tray.items.get(3).hasTextCommand()) { return 11; }
    if (!tray.items.get(4).isSubmenu) { return 12; }
    TrayCommand? nestedCmd = tray.items.get(5).commandArgv;
    if (nestedCmd == null || nestedCmd.executable != "/usr/bin/env" || nestedCmd.args.get(0) != "FOO=bar & baz") { return 13; }
    if (tray.attentionCommandsArgv.length != 2) { return 14; }

    print("PASS_TRAY_ARGV");
    return 0;
}
"""
    run = _compile_and_run_btrc(tmp_path, "TrayArgvSafety", btrc_code)
    assert run.returncode == 0, run.stderr
    assert "PASS_TRAY_ARGV" in run.stdout


@pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")
def test_realtime_clip_transport_wsola_pitch_and_xruns_asan(tmp_path: Path) -> None:
    """WSOLA preserves 440 Hz pitch at 0.5x and 1.5x while scaling duration, keeps 1.0x bit-exact, and tracks xruns."""
    btrc_code = """
import Library.Media.Audio.RealtimeAudio;
import Library.Media.Realtime.RealtimeClock;
import Library.Media.Transport.RealtimeClipPractice;
import Library.Media.Transport.RealtimeClipTransport;

#include <math.h>
#include <stdio.h>
#include <stdlib.h>

double measurePeakFrequencyHz(const float* samples, int start, int count, int sampleRate) {
    double bestFreq = 0.0;
    double bestMagSq = -1.0;
    double twoPi = 6.28318530717958647692;
    for (int freq = 160; freq <= 800; freq += 2) {
        double re = 0.0;
        double im = 0.0;
        double omega = twoPi * (double)freq / (double)sampleRate;
        for (int i = 0; i < count; i++) {
            double s = (double)samples[start + i];
            double angle = omega * (double)i;
            re += s * cos(angle);
            im += s * sin(angle);
        }
        double magSq = re * re + im * im;
        if (magSq > bestMagSq) {
            bestMagSq = magSq;
            bestFreq = (double)freq;
        }
    }
    return bestFreq;
}

double computeRms(const float* samples, int start, int count) {
    double sum = 0.0;
    for (int i = 0; i < count; i++) {
        double v = (double)samples[start + i];
        sum += v * v;
    }
    return sqrt(sum / (double)count);
}

int renderClipAtSpeed(double speed, int sampleRate, int clipFrames, float* outCh0, float* outCh1, int maxOutFrames) {
    RealtimeAudioFormat format = RealtimeAudioFormat(sampleRate, 2);
    RealtimeClip clip = RealtimeClip.open(format, (long long)clipFrames).clip();
    float* src0 = (float*)malloc((size_t)clipFrames * sizeof(float));
    float* src1 = (float*)malloc((size_t)clipFrames * sizeof(float));
    if (src0 == null || src1 == null) { abort(); }
    double twoPi = 6.28318530717958647692;
    for (int i = 0; i < clipFrames; i++) {
        double phase = twoPi * 440.0 * (double)i / (double)sampleRate;
        src0[i] = (float)(0.8 * sin(phase));
        src1[i] = (float)(0.8 * cos(phase));
    }
    if (!clip.tryWriteChannel(0, 0LL, Span((const float*)src0, (size_t)clipFrames))) { abort(); }
    if (!clip.tryWriteChannel(1, 0LL, Span((const float*)src1, (size_t)clipFrames))) { abort(); }

    RealtimeClipTransportLimits limits = RealtimeClipTransportLimits(256, 2, 16, 16, 2, 512, 16);
    RealtimeClipTransport transport = RealtimeClipTransport.open(
        RealtimeClipTransportConfiguration(format, limits, REALTIME_CLIP_RETAIN_AT_END)
    ).transport();
    RealtimeClipToken token = transport.stage(clip).token();
    clip.close();
    transport.activate(token);
    transport.setSpeed(token, RealtimePlaybackSpeed(speed));
    transport.play(token);

    struct RealtimeClipTransportRenderer renderer = transport.renderer();
    const float noInput[1] = {0.0f};
    float blockOut[512];
    int totalRendered = 0;
    unsigned long long deviceFrame = 0ULL;
    while (totalRendered < maxOutFrames) {
        int blockFrames = 256;
        struct AudioBlockView view = {0, 2, blockFrames, 0ULL, deviceFrame, 1ULL, 0ULL, 0u};
        struct RealtimeClipTransportBlockClock bclock = {0};
        if (!RealtimeClipTransport.renderWithClock(renderer, view, Span(noInput, (size_t)0), Span(blockOut, (size_t)(blockFrames * 2)), &bclock)) { abort(); }
        int copyFrames = blockFrames;
        if (totalRendered + copyFrames > maxOutFrames) { copyFrames = maxOutFrames - totalRendered; }
        for (int f = 0; f < copyFrames; f++) {
            outCh0[totalRendered + f] = blockOut[f * 2];
            outCh1[totalRendered + f] = blockOut[f * 2 + 1];
        }
        totalRendered += copyFrames;
        deviceFrame += (unsigned long long)blockFrames;
        if (bclock.endState == REALTIME_CLIP_ENDED) { break; }
    }

    int exactRendered = (int)transport.telemetry().telemetry().renderedFrames();
    if (speed == 1.0) {
        // Bit-exact check for 1.0x fast path.
        for (int i = 0; i < clipFrames; i++) {
            if (outCh0[i] != src0[i] || outCh1[i] != src1[i]) {
                fprintf(stderr, "1.0x mismatch at frame %d\\n", i);
                abort();
            }
        }
    }
    transport.suspend();
    transport.close();
    free(src0);
    free(src1);
    return exactRendered;
}

int testXruns() {
    RealtimeAudioFormat format = RealtimeAudioFormat(8000, 1);
    RealtimeClipTransportLimits limits = RealtimeClipTransportLimits(16, 2, 16, 16, 2, 64, 16);
    RealtimeClipTransport transport = RealtimeClipTransport.open(RealtimeClipTransportConfiguration(format, limits)).transport();
    struct RealtimeClipTransportRenderer renderer = transport.renderer();
    float inBuf[8] = {0.1f, 0.1f, 0.1f, 0.1f, 0.1f, 0.1f, 0.1f, 0.1f};
    float outBuf[8];

    // Block 1: initial start flags must NOT count as xruns, but xrunsKnown must become true.
    struct AudioBlockView b1 = {1, 1, 8, 0ULL, 0ULL, 1ULL, 0ULL, (uint)(AUDIO_BLOCK_INPUT_DISCONTINUITY | AUDIO_BLOCK_OUTPUT_DISCONTINUITY)};
    RealtimeClipTransport.render(renderer, b1, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t1 = transport.pollPracticeTelemetry().telemetry();
    if (!t1.xrunsKnown() || t1.xruns() != 0ULL) { return 101; }

    // Block 2: contiguous -> still 0 xruns.
    struct AudioBlockView b2 = {1, 1, 8, 8ULL, 8ULL, 1ULL, 0ULL, 0u};
    RealtimeClipTransport.render(renderer, b2, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t2 = transport.pollPracticeTelemetry().telemetry();
    if (!t2.xrunsKnown() || t2.xruns() != 0ULL) { return 102; }

    // Block 3: flagged output discontinuity -> 1 xrun.
    struct AudioBlockView b3 = {1, 1, 8, 16ULL, 16ULL, 1ULL, 0ULL, (uint)AUDIO_BLOCK_OUTPUT_DISCONTINUITY};
    RealtimeClipTransport.render(renderer, b3, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t3 = transport.pollPracticeTelemetry().telemetry();
    if (t3.xruns() != 1ULL) { return 103; }

    // Block 4: flagged input discontinuity -> 2 xruns.
    struct AudioBlockView b4 = {1, 1, 8, 24ULL, 24ULL, 1ULL, 0ULL, (uint)AUDIO_BLOCK_INPUT_DISCONTINUITY};
    RealtimeClipTransport.render(renderer, b4, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t4 = transport.pollPracticeTelemetry().telemetry();
    if (t4.xruns() != 2ULL) { return 104; }

    // Block 5: unflagged output frame gap (jumped from 32 to 64) -> 3 xruns.
    struct AudioBlockView b5 = {1, 1, 8, 32ULL, 64ULL, 1ULL, 0ULL, 0u};
    RealtimeClipTransport.render(renderer, b5, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t5 = transport.pollPracticeTelemetry().telemetry();
    if (t5.xruns() != 3ULL) { return 105; }

    // Block 6: stream epoch change -> 4 xruns.
    struct AudioBlockView b6 = {1, 1, 8, 0ULL, 0ULL, 2ULL, 0ULL, 0u};
    RealtimeClipTransport.render(renderer, b6, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t6 = transport.pollPracticeTelemetry().telemetry();
    if (t6.xruns() != 4ULL) { return 106; }

    // Block 7: unflagged input frame gap (expected 8, got 24) -> 5 xruns.
    struct AudioBlockView b7 = {1, 1, 8, 24ULL, 8ULL, 2ULL, 0ULL, 0u};
    RealtimeClipTransport.render(renderer, b7, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t7 = transport.pollPracticeTelemetry().telemetry();
    if (t7.xruns() != 5ULL) { return 107; }

    // Block 8: contiguous -> remains 5 xruns.
    struct AudioBlockView b8 = {1, 1, 8, 32ULL, 16ULL, 2ULL, 0ULL, 0u};
    RealtimeClipTransport.render(renderer, b8, Span((const float*)inBuf, (size_t)8), Span(outBuf, (size_t)8));
    var t8 = transport.pollPracticeTelemetry().telemetry();
    if (t8.xruns() != 5ULL) { return 108; }

    transport.suspend();
    transport.close();
    return 0;
}

int main() {
    const int sampleRate = 48000;
    const int clipFrames = 48000;
    const int maxOut = 100000;
    float* ch0 = (float*)malloc((size_t)maxOut * sizeof(float));
    float* ch1 = (float*)malloc((size_t)maxOut * sizeof(float));
    if (ch0 == null || ch1 == null) { return 1; }

    // 1.0x bit-exact check.
    int len1x = renderClipAtSpeed(1.0, sampleRate, clipFrames, ch0, ch1, maxOut);
    if (len1x != clipFrames) { return 2; }

    // 0.5x half-speed: duration doubles (~96000 frames), pitch stays ~440 Hz (NOT 220 Hz!).
    int lenHalf = renderClipAtSpeed(0.5, sampleRate, clipFrames, ch0, ch1, maxOut);
    if (lenHalf < 95900 || lenHalf > 96100) { return 3; }
    double rmsHalf0 = computeRms(ch0, 8000, 40000);
    double rmsHalf1 = computeRms(ch1, 8000, 40000);
    double freqHalf0 = measurePeakFrequencyHz(ch0, 8000, 24000, sampleRate);
    double freqHalf1 = measurePeakFrequencyHz(ch1, 8000, 24000, sampleRate);
    if (rmsHalf0 < 0.45 || rmsHalf1 < 0.45) { return 4; }
    if (fabs(freqHalf0 - 440.0) > 10.0 || fabs(freqHalf1 - 440.0) > 10.0) {
        fprintf(stderr, "0.5x pitch drift: ch0=%.1f Hz, ch1=%.1f Hz\\n", freqHalf0, freqHalf1);
        return 5;
    }

    // 1.5x faster playback: duration scales (~32000 frames), pitch stays ~440 Hz (NOT 660 Hz!).
    int lenFast = renderClipAtSpeed(1.5, sampleRate, clipFrames, ch0, ch1, maxOut);
    if (lenFast < 31900 || lenFast > 32100) { return 6; }
    double freqFast0 = measurePeakFrequencyHz(ch0, 4000, 16000, sampleRate);
    if (fabs(freqFast0 - 440.0) > 10.0) {
        fprintf(stderr, "1.5x pitch drift: ch0=%.1f Hz\\n", freqFast0);
        return 7;
    }

    free(ch0);
    free(ch1);

    int xrunRes = testXruns();
    if (xrunRes != 0) { return xrunRes; }

    print("PASS_WSOLA_AND_XRUNS");
    return 0;
}
"""
    run = _compile_and_run_btrc(tmp_path, "WsolaAndXruns", btrc_code, no_stdlib=True)
    assert run.returncode == 0, run.stderr
    assert "PASS_WSOLA_AND_XRUNS" in run.stdout


def test_qa_report_and_idle_check_respect_ui_watchdog(tmp_path: Path) -> None:
    """QAReport.writeJson and QASuite.idleCheck waive BlockingGuard so UI test drivers do not falsely trip BTRC_UI_WATCHDOG_FAIL=1."""
    report_path = (tmp_path / "qa_report.json").as_posix()
    btrc_code = f"""import Library.Core.Time.Timer;
import Library.System.FileSystem;
import Library.Testing.QA;
import Library.UI.Native.UIWatchdog;

int main() {{
    UIWatchdog.resetMetrics();
    UIWatchdog.setFailOnBlocking(true);
    long long start = UIWatchdog.enter("qa_driver_turn");
    bool unwaivedBlocked = false;
    try {{
        FileSystem.writeText("{report_path}.forbidden", "nope");
    }} catch (string err) {{
        unwaivedBlocked = err.contains("UI watchdog blocking call");
    }}
    if (!unwaivedBlocked) {{
        UIWatchdog.leave("qa_driver_turn", start);
        UIWatchdog.setFailOnBlocking(false);
        return 1;
    }}
    int violationsBefore = UIWatchdog.blockingViolationCount();

    @state int count = 0;
    var report = QASuite("WatchdogFriendly")
        .budget(QABudget().maxStallMs(500.0).maxP95Ms(500.0).maxIdleCpuPct(100.0).requireFullEdgeCoverage(false))
        .state("idle", () => count >= 0)
        .transition("idle", "idle", "bump", () => {{ count = count + 1; }})
        .idleCheck("brief_idle", 10)
        .run();
    report.writeJson("{report_path}");
    int violationsAfter = UIWatchdog.blockingViolationCount();

    UIWatchdog.leave("qa_driver_turn", start);
    UIWatchdog.setFailOnBlocking(false);
    if (violationsAfter != violationsBefore) {{ return 2; }}
    if (!report.idleChecked || !report.passed) {{ return 3; }}
    print("PASS_QA_WATCHDOG_FRIENDLY");
    return 0;
}}
"""
    from src.runtime.link_plan.native_plan import NativePlanBuilder

    src = tmp_path / "QaWatchdogFriendly.btrc"
    out_c = tmp_path / "QaWatchdogFriendly.c"
    plan_path = tmp_path / "QaWatchdogFriendly.link.json"
    exe = tmp_path / "QaWatchdogFriendly"
    src.write_text(btrc_code, encoding="utf-8")
    transpiled = _transpile(src, out_c, plan_path=plan_path)
    assert transpiled.returncode == 0, f"transpile failed:\n{transpiled.stderr}"
    cc = _sanitizer_cc()
    cc_env = _host_env() if cc == "/usr/bin/clang" else None

    def runner(command, **kwargs):
        return subprocess.run(command, env=cc_env, **kwargs)

    NativePlanBuilder(runner=runner).build(
        plan_path=plan_path,
        generated_c=out_c,
        output=exe,
        cc=cc,
    )
    run = subprocess.run([str(exe)], cwd=ROOT, env=_host_env(), capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "PASS_QA_WATCHDOG_FRIENDLY" in run.stdout
    assert (tmp_path / "qa_report.json").exists()
