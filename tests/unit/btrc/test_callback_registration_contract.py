"""Stored C callback activation, barrier, and terminal-state parity."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.harness.toolchains import HOST_C_COMPILERS
from tests.unit.btrc.runtime_ownership_harness import SANITIZER_FLAGS, require_sanitizers, sanitizer_environment
from tests.unit.btrc.selfhost_snippet_harness import REPO, compile_reference_source, compile_source

pytestmark = pytest.mark.skipif(not HOST_C_COMPILERS, reason="requires GCC or Clang")


_FAKE_STORED_CALLBACK = r"""
#define _POSIX_C_SOURCE 200809L

#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <time.h>

typedef void (*fake_callback_t)(void *);

fake_callback_t fake_null_callback(void) { return NULL; }

static pthread_mutex_t fake_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t fake_changed = PTHREAD_COND_INITIALIZER;
static pthread_t fake_worker;
static fake_callback_t fake_callback = NULL;
static void *fake_context = NULL;
static _Atomic(unsigned int) *fake_gate = NULL;
static _Atomic(unsigned int) *fake_entered = NULL;
static bool fake_joinable = false;
static bool fake_snapshot_taken = false;
static bool fake_pause_after_snapshot = false;
static bool fake_cancel_snapshot = false;
static bool fake_invocation_started = false;
static bool fake_worker_finished = false;
static int fake_invocations = 0;
static int fake_registrations = 0;
static int fake_unregister_attempts = 0;
static int fake_unregisters = 0;
static int fake_unregister_failures = 0;

static void fake_finish_worker(void) {
    fake_worker_finished = true;
    (void)pthread_cond_broadcast(&fake_changed);
}

static void *fake_worker_main(void *unused) {
    (void)unused;
    (void)pthread_mutex_lock(&fake_lock);
    fake_callback_t callback = fake_callback;
    void *context = fake_context;
    fake_snapshot_taken = true;
    (void)pthread_cond_broadcast(&fake_changed);
    while (fake_pause_after_snapshot && !fake_cancel_snapshot) {
        (void)pthread_cond_wait(&fake_changed, &fake_lock);
    }
    if (fake_cancel_snapshot) {
        fake_finish_worker();
        (void)pthread_mutex_unlock(&fake_lock);
        return NULL;
    }
    fake_invocation_started = true;
    fake_invocations += 1;
    (void)pthread_cond_broadcast(&fake_changed);
    (void)pthread_mutex_unlock(&fake_lock);

    callback(context);

    (void)pthread_mutex_lock(&fake_lock);
    fake_finish_worker();
    (void)pthread_mutex_unlock(&fake_lock);
    return NULL;
}

void fake_register(fake_callback_t callback, void *context,
        _Atomic(unsigned int) *gate, _Atomic(unsigned int) *entered) {
    (void)pthread_mutex_lock(&fake_lock);
    fake_callback = callback;
    fake_context = context;
    fake_gate = gate;
    fake_entered = entered;
    fake_registrations += 1;
    (void)pthread_mutex_unlock(&fake_lock);
}

void fake_start(int pause_after_snapshot) {
    (void)pthread_mutex_lock(&fake_lock);
    fake_pause_after_snapshot = pause_after_snapshot != 0;
    fake_cancel_snapshot = false;
    fake_snapshot_taken = false;
    fake_invocation_started = false;
    fake_worker_finished = false;
    fake_joinable = true;
    (void)pthread_mutex_unlock(&fake_lock);
    if (pthread_create(&fake_worker, NULL, fake_worker_main, NULL) != 0) {
        __builtin_abort();
    }
    (void)pthread_mutex_lock(&fake_lock);
    while (!fake_snapshot_taken) {
        (void)pthread_cond_wait(&fake_changed, &fake_lock);
    }
    (void)pthread_mutex_unlock(&fake_lock);
}

bool fake_unregister(void *unused) {
    (void)unused;
    bool cancel_snapshot = false;
    (void)pthread_mutex_lock(&fake_lock);
    fake_unregister_attempts += 1;
    if (fake_unregister_failures > 0) {
        fake_unregister_failures -= 1;
        (void)pthread_mutex_unlock(&fake_lock);
        return false;
    }
    fake_callback = NULL;
    fake_context = NULL;
    if (fake_snapshot_taken && !fake_invocation_started
            && !fake_worker_finished) {
        fake_cancel_snapshot = true;
        cancel_snapshot = true;
        (void)pthread_cond_broadcast(&fake_changed);
    }
    (void)pthread_mutex_unlock(&fake_lock);

    if (cancel_snapshot) {
        (void)pthread_join(fake_worker, NULL);
        (void)pthread_mutex_lock(&fake_lock);
        fake_joinable = false;
        (void)pthread_mutex_unlock(&fake_lock);
    } else {
        for (;;) {
            (void)pthread_mutex_lock(&fake_lock);
            bool started = fake_invocation_started;
            bool finished = fake_worker_finished;
            _Atomic(unsigned int) *entered = fake_entered;
            (void)pthread_mutex_unlock(&fake_lock);
            if (!started || finished || entered == NULL
                    || atomic_load_explicit(entered, memory_order_acquire) != 0u) {
                break;
            }
            (void)sched_yield();
        }
    }

    (void)pthread_mutex_lock(&fake_lock);
    fake_unregisters += 1;
    (void)pthread_cond_broadcast(&fake_changed);
    (void)pthread_mutex_unlock(&fake_lock);
    return true;
}

bool fake_invoke_now(void) {
    (void)pthread_mutex_lock(&fake_lock);
    fake_callback_t callback = fake_callback;
    void *context = fake_context;
    if (callback != NULL) fake_invocations += 1;
    (void)pthread_mutex_unlock(&fake_lock);
    if (callback == NULL) return false;
    callback(context);
    return true;
}

void fake_set_unregister_failures(int count) {
    (void)pthread_mutex_lock(&fake_lock);
    fake_unregister_failures = count;
    (void)pthread_mutex_unlock(&fake_lock);
}

int fake_registration_count(void) {
    (void)pthread_mutex_lock(&fake_lock);
    int count = fake_registrations;
    (void)pthread_mutex_unlock(&fake_lock);
    return count;
}

int fake_invocation_count(void) {
    (void)pthread_mutex_lock(&fake_lock);
    int count = fake_invocations;
    (void)pthread_mutex_unlock(&fake_lock);
    return count;
}

int fake_unregister_attempt_count(void) {
    (void)pthread_mutex_lock(&fake_lock);
    int count = fake_unregister_attempts;
    (void)pthread_mutex_unlock(&fake_lock);
    return count;
}

int fake_unregister_count(void) {
    (void)pthread_mutex_lock(&fake_lock);
    int count = fake_unregisters;
    (void)pthread_mutex_unlock(&fake_lock);
    return count;
}

void fake_join(void) {
    (void)pthread_mutex_lock(&fake_lock);
    bool join = fake_joinable;
    fake_joinable = false;
    (void)pthread_mutex_unlock(&fake_lock);
    if (join) (void)pthread_join(fake_worker, NULL);
}

void fake_wait_millis(int milliseconds) {
    struct timespec delay;
    delay.tv_sec = milliseconds / 1000;
    delay.tv_nsec = (long)(milliseconds % 1000) * 1000000L;
    (void)nanosleep(&delay, NULL);
}

void fake_reset(void) {
    fake_join();
    (void)pthread_mutex_lock(&fake_lock);
    fake_callback = NULL;
    fake_context = NULL;
    fake_gate = NULL;
    fake_entered = NULL;
    fake_snapshot_taken = false;
    fake_pause_after_snapshot = false;
    fake_cancel_snapshot = false;
    fake_invocation_started = false;
    fake_worker_finished = false;
    fake_invocations = 0;
    fake_registrations = 0;
    fake_unregister_attempts = 0;
    fake_unregisters = 0;
    fake_unregister_failures = 0;
    (void)pthread_mutex_unlock(&fake_lock);
}
"""


_POSITIVE_PROGRAM = r"""
import Library.Interop.Callback;

extern void fake_register(CFunction<void, void*> callback, void* context,
    Atomic<uint>* gate, Atomic<uint>* entered);
extern void fake_start(int pauseAfterSnapshot);
extern bool fake_unregister(void* unused);
extern bool fake_invoke_now();
extern void fake_set_unregister_failures(int count);
extern int fake_registration_count();
extern int fake_invocation_count();
extern int fake_unregister_attempt_count();
extern int fake_unregister_count();
extern void fake_join();
extern void fake_wait_millis(int milliseconds);
extern void fake_reset();

struct StoredContext {
    Atomic<uint>* gate;
    float* samples;
    size_t sampleCount;
    float gain;
    Atomic<uint>* entered;
    Atomic<uint>* releaseCallback;
    Atomic<uint>* calls;
    uint maxSpins;
};

Atomic<uint> entered;
Atomic<uint> releaseCallback;
Atomic<uint> calls;
Atomic<uint> destroyed;
Atomic<uint> activationCalls;
Atomic<uint> secondCloseStarted;
Atomic<uint> secondCloseReturned;
Atomic<uint> ownedDestroyStarted;
Atomic<uint> ownedReleaseDestroy;
Atomic<uint> ownedDestroyCalls;
Atomic<uint> ownedSecondCloseReturned;
bool throwUnregisterOnce = false;
int throwingUnregisterAttempts = 0;
float activeSamples[4];
float snapshotSamples[1];
float retrySamples[1];
float throwingSamples[1];
float activationThrowSamples[1];

class CancellationHolder {
    public CallbackRegistration<CFunction<void, void*>> registration;

    public CancellationHolder(CallbackRegistration<CFunction<void, void*>> registration) { self.registration = registration; }
}

class CancellationGlobals {
    class CancellationHolder? holder = null;
}

bool cancelFromUnregister(void* raw) {
    var holder = CancellationGlobals.holder;
    assert(holder != null);
    if (holder != null) {
        assert(holder.registration.cancel() == CALLBACK_CANCELLATION_PENDING);
        assert(holder.registration.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
    }
    return fake_unregister(raw);
}

void cancelFromDestroy(void* raw) {
    var holder = CancellationGlobals.holder;
    assert(holder != null);
    if (holder != null) {
        assert(holder.registration.cancel() == CALLBACK_CANCELLATION_PENDING);
        assert(holder.registration.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
    }
    destroyContext(raw);
}

void cancellationDoesNotWaitForItsOwnExecutor() {
    resetScenario();
    StoredContext* context = makeStoredContext(null, 0u);
    var registration = new CallbackRegistration<CFunction<void, void*>>(storedTrampoline, context, cancelFromDestroy, activateStored, null, cancelFromUnregister, null);
    CancellationGlobals.holder = new CancellationHolder(registration);
    assert(registration.pollCompletion() == CALLBACK_CANCELLATION_NOT_REQUESTED);
    assert(callbackGateTryEnter(context->gate));
    assert(registration.cancel() == CALLBACK_CANCELLATION_PENDING);
    assert(!registration.isOpen());
    assert(!callbackGateTryEnter(context->gate));
    assert(registration.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    callbackGateLeave(context->gate);
    assert(registration.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
    assert(registration.cancel() == CALLBACK_CANCELLATION_COMPLETE);
    assert(registration.close());
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_attempt_count() == 1);
    CancellationGlobals.holder = null;
}

void cancellationFailureKeepsContextUntilExplicitRetry() {
    resetScenario();
    var registration = makeRegistration(null, 0u, fake_unregister);
    fake_set_unregister_failures(1);
    assert(registration.cancel() == CALLBACK_CANCELLATION_RETRYABLE_FAILURE);
    assert(registration.pollCompletion() == CALLBACK_CANCELLATION_RETRYABLE_FAILURE);
    assert(fake_unregister_attempt_count() == 1);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    assert(registration.cancel() == CALLBACK_CANCELLATION_COMPLETE);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
}

void concurrentCancellationClosesAdmissionForEveryCaller() {
    resetScenario();
    StoredContext* context = makeStoredContext(null, 0u);
    var registration = new CallbackRegistration<CFunction<void, void*>>(storedTrampoline, context, destroyContext, activateStored, null, fake_unregister, null);
    assert(callbackGateTryEnter(context->gate));
    Thread<int> first = spawn(() => {
        assert(registration.cancel() == CALLBACK_CANCELLATION_PENDING);
        assert(!callbackGateTryEnter(context->gate));
        return 1;
    });
    Thread<int> second = spawn(() => {
        assert(registration.cancel() == CALLBACK_CANCELLATION_PENDING);
        assert(!callbackGateTryEnter(context->gate));
        return 1;
    });
    assert(first.join() == 1);
    assert(second.join() == 1);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    callbackGateLeave(context->gate);
    assert(registration.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_attempt_count() == 1);
}

void cancellationOfRunningCallbackHasOneFinalizer() {
    resetScenario();
    var registration = makeRegistration(null, 0u, fake_unregister);
    fake_start(0);
    while (entered.load(MemoryOrder.ACQUIRE) == 0u) {}
    assert(registration.cancel() == CALLBACK_CANCELLATION_PENDING);
    assert(registration.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    releaseCallback.store(1u, MemoryOrder.RELEASE);
    fake_join();
    Thread<int> first = spawn(() => {
        CallbackCancellation result = registration.pollCompletion();
        while (result == CALLBACK_CANCELLATION_PENDING) { result = registration.pollCompletion(); }
        return result == CALLBACK_CANCELLATION_COMPLETE ? 1 : 0;
    });
    Thread<int> second = spawn(() => {
        CallbackCancellation result = registration.pollCompletion();
        while (result == CALLBACK_CANCELLATION_PENDING) { result = registration.pollCompletion(); }
        return result == CALLBACK_CANCELLATION_COMPLETE ? 1 : 0;
    });
    assert(first.join() == 1);
    assert(second.join() == 1);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_attempt_count() == 1);
}

static void ownedNoop(void* raw) {
    (void*)raw;
}

void blockingOwnedDestroy(void* raw) {
    ownedDestroyStarted.store(1u, MemoryOrder.RELEASE);
    while (ownedReleaseDestroy.load(MemoryOrder.ACQUIRE) == 0u) {}
    ownedDestroyCalls.fetchAdd(1u, MemoryOrder.RELAXED);
    free(raw);
}

@realtime static void storedTrampoline(void* raw) {
    StoredContext* context = (StoredContext*)raw;
    if (!callbackGateTryEnter(context->gate)) { return; }
    Span<float> samples = Span(
        context->samples, context->sampleCount);
    size_t count = samples.length();
    for (size_t index = 0u; index < count; index++) {
        float sample = 0.0;
        if (samples.tryGet(index, &sample)) {
            samples.trySet(index, sample * context->gain);
        }
    }
    context->calls->fetchAdd(1u, MemoryOrder.RELAXED);
    context->entered->store(1u, MemoryOrder.RELEASE);
    uint maxSpins = context->maxSpins;
    for (uint spin = 0u; spin < maxSpins; spin++) {
        if (context->releaseCallback->load(MemoryOrder.ACQUIRE) != 0u) {
            break;
        }
    }
    callbackGateLeave(context->gate);
}

void destroyContext(void* raw) {
    destroyed.fetchAdd(1u, MemoryOrder.RELAXED);
    free(raw);
}

bool activateStored(CFunction<void, void*> invoke, void* raw,
        Atomic<uint>* gate, void* unused) {
    (void*)unused;
    activationCalls.fetchAdd(1u, MemoryOrder.RELAXED);
    StoredContext* context = (StoredContext*)raw;
    context->gate = gate;
    fake_register(invoke, raw, gate, context->entered);
    return true;
}

bool throwingActivate(CFunction<void, void*> invoke, void* raw,
        Atomic<uint>* gate, void* unused) {
    (void*)raw;
    (void*)unused;
    assert(invoke != null && gate != null);
    activationCalls.fetchAdd(1u, MemoryOrder.RELAXED);
    throw "activation failed";
}

bool throwingUnregister(void* raw) {
    throwingUnregisterAttempts++;
    if (throwUnregisterOnce) {
        throwUnregisterOnce = false;
        throw "unregister failed";
    }
    return fake_unregister(raw);
}

StoredContext* makeStoredContext(float* samples, size_t count) {
    StoredContext* context =
        (StoredContext*)malloc(sizeof(StoredContext));
    context->gate = null;
    context->samples = samples;
    context->sampleCount = count;
    context->gain = 2.0;
    context->entered = &entered;
    context->releaseCallback = &releaseCallback;
    context->calls = &calls;
    context->maxSpins = 4294967295u;
    return context;
}

CallbackRegistration<CFunction<void, void*>> makeRegistration(
        float* samples, size_t count,
        CFunction<bool, void*> unregisterCallback) {
    return new CallbackRegistration<CFunction<void, void*>>(
        storedTrampoline, makeStoredContext(samples, count), destroyContext,
        activateStored, null, unregisterCallback, null);
}

void resetScenario() {
    fake_reset();
    entered.store(0u, MemoryOrder.RELAXED);
    releaseCallback.store(0u, MemoryOrder.RELAXED);
    calls.store(0u, MemoryOrder.RELAXED);
    destroyed.store(0u, MemoryOrder.RELAXED);
    activationCalls.store(0u, MemoryOrder.RELAXED);
    secondCloseStarted.store(0u, MemoryOrder.RELAXED);
    secondCloseReturned.store(0u, MemoryOrder.RELAXED);
}

void activeCallbackDrainsBeforeDestroy() {
    resetScenario();
    activeSamples[0] = 1.0;
    activeSamples[1] = 2.0;
    activeSamples[2] = 3.0;
    activeSamples[3] = 4.0;
    CallbackRegistration<CFunction<void, void*>> registration =
        makeRegistration(activeSamples, 4u, fake_unregister);
    assert(activationCalls.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_registration_count() == 1);
    fake_start(0);
    while (entered.load(MemoryOrder.ACQUIRE) == 0u) {}

    Thread<int> firstClose = spawn(() => {
        return registration.close() ? 1 : 0;
    });
    while (fake_unregister_count() == 0) {}
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    Thread<int> secondClose = spawn(() => {
        secondCloseStarted.store(1u, MemoryOrder.RELEASE);
        int result = registration.close() ? 1 : 0;
        secondCloseReturned.store(1u, MemoryOrder.RELEASE);
        return result;
    });
    while (secondCloseStarted.load(MemoryOrder.ACQUIRE) == 0u) {}
    fake_wait_millis(20);
    assert(secondCloseReturned.load(MemoryOrder.ACQUIRE) == 0u);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);

    releaseCallback.store(1u, MemoryOrder.RELEASE);
    fake_join();
    assert(firstClose.join() == 1);
    assert(secondClose.join() == 1);
    assert(secondCloseReturned.load(MemoryOrder.ACQUIRE) == 1u);
    assert(calls.load(MemoryOrder.ACQUIRE) == 1u);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_count() == 1);
    assert(activeSamples[0] == 2.0 && activeSamples[3] == 8.0);
    assert(!registration.isOpen());
    assert(registration.close());
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_attempt_count() == 1);
}

void snapshottedCallbackIsCancelledBeforeItsFirstGateAtomic() {
    resetScenario();
    releaseCallback.store(1u, MemoryOrder.RELAXED);
    snapshotSamples[0] = 3.0;
    CallbackRegistration<CFunction<void, void*>> registration =
        makeRegistration(snapshotSamples, 1u, fake_unregister);
    fake_start(1);
    assert(registration.close());
    fake_join();
    assert(fake_invocation_count() == 0);
    assert(calls.load(MemoryOrder.ACQUIRE) == 0u);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_count() == 1);
    assert(snapshotSamples[0] == 3.0);
}

void failedUnregisterIsRetryableAndNeverDestroysEarly() {
    resetScenario();
    releaseCallback.store(1u, MemoryOrder.RELAXED);
    retrySamples[0] = 5.0;
    CallbackRegistration<CFunction<void, void*>> registration =
        makeRegistration(retrySamples, 1u, fake_unregister);
    fake_set_unregister_failures(1);
    assert(!registration.close());
    assert(!registration.isOpen());
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    assert(fake_unregister_attempt_count() == 1);
    assert(fake_unregister_count() == 0);
    assert(fake_invoke_now());
    assert(calls.load(MemoryOrder.ACQUIRE) == 0u);
    assert(retrySamples[0] == 5.0);

    assert(registration.close());
    assert(registration.close());
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_unregister_attempt_count() == 2);
    assert(fake_unregister_count() == 1);
}

void throwingUnregisterLeavesACompletedRetryState() {
    resetScenario();
    releaseCallback.store(1u, MemoryOrder.RELAXED);
    throwingUnregisterAttempts = 0;
    throwUnregisterOnce = true;
    throwingSamples[0] = 7.0;
    CallbackRegistration<CFunction<void, void*>> registration =
        makeRegistration(throwingSamples, 1u, throwingUnregister);
    bool caught = false;
    try {
        registration.close();
    } catch (string error) {
        caught = error == "unregister failed";
    }
    assert(caught);
    assert(throwingUnregisterAttempts == 1);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
    assert(!registration.isOpen());
    assert(fake_invoke_now());
    assert(calls.load(MemoryOrder.ACQUIRE) == 0u);

    assert(registration.close());
    assert(throwingUnregisterAttempts == 2);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
}

void throwingActivationRollsBackBeforeConstructionEscapes() {
    resetScenario();
    activationThrowSamples[0] = 11.0;
    bool caught = false;
    try {
        new CallbackRegistration<CFunction<void, void*>>(
            storedTrampoline,
            makeStoredContext(activationThrowSamples, 1u),
            destroyContext, throwingActivate, null,
            fake_unregister, null);
    } catch (string error) {
        caught = error == "activation failed";
    }
    assert(caught);
    assert(activationCalls.load(MemoryOrder.ACQUIRE) == 1u);
    assert(fake_registration_count() == 0);
    assert(fake_unregister_attempt_count() == 0);
    assert(destroyed.load(MemoryOrder.ACQUIRE) == 1u);
}

void saturatedAndClosedGatesFailClosed() {
    Atomic<uint> saturated = Atomic(4294967294u);
    assert(!callbackGateTryEnter(&saturated));
    assert(saturated.load(MemoryOrder.ACQUIRE) == 4294967294u);
    Atomic<uint> closed = Atomic(1u);
    assert(!callbackGateTryEnter(&closed));
    assert(closed.load(MemoryOrder.ACQUIRE) == 1u);
}

void drainClosesAdmissionAndToleratesNull() {
    callbackGateDrain(null);
    callbackGateCloseAdmission(null);
    Atomic<uint> idle = Atomic(0u);
    callbackGateDrain(&idle);
    assert(idle.load(MemoryOrder.ACQUIRE) == 1u);
    assert(!callbackGateTryEnter(&idle));
}

void ownedClosureCloseIsACompletionBarrier() {
    ownedDestroyStarted.store(0u, MemoryOrder.RELAXED);
    ownedReleaseDestroy.store(0u, MemoryOrder.RELAXED);
    ownedDestroyCalls.store(0u, MemoryOrder.RELAXED);
    ownedSecondCloseReturned.store(0u, MemoryOrder.RELAXED);
    int* context = (int*)malloc(sizeof(int));
    *context = 42;
    OwnedClosure<CFunction<void, void*>> closure =
        new OwnedClosure<CFunction<void, void*>>(
            ownedNoop, context, blockingOwnedDestroy);
    assert(closure.isOpen());
    Thread<int> first = spawn(() => {
        return closure.close() ? 1 : 0;
    });
    while (ownedDestroyStarted.load(MemoryOrder.ACQUIRE) == 0u) {}
    assert(!closure.isOpen());
    Thread<int> second = spawn(() => {
        int result = closure.close() ? 1 : 0;
        ownedSecondCloseReturned.store(1u, MemoryOrder.RELEASE);
        return result;
    });
    fake_wait_millis(20);
    assert(ownedSecondCloseReturned.load(MemoryOrder.ACQUIRE) == 0u);
    assert(ownedDestroyCalls.load(MemoryOrder.ACQUIRE) == 0u);
    ownedReleaseDestroy.store(1u, MemoryOrder.RELEASE);
    assert(first.join() == 1);
    assert(second.join() == 1);
    assert(ownedDestroyCalls.load(MemoryOrder.ACQUIRE) == 1u);
    assert(closure.close());
}

int main() {
    entered.init(0u);
    releaseCallback.init(0u);
    calls.init(0u);
    destroyed.init(0u);
    activationCalls.init(0u);
    secondCloseStarted.init(0u);
    secondCloseReturned.init(0u);
    ownedDestroyStarted.init(0u);
    ownedReleaseDestroy.init(0u);
    ownedDestroyCalls.init(0u);
    ownedSecondCloseReturned.init(0u);
    activeCallbackDrainsBeforeDestroy();
    snapshottedCallbackIsCancelledBeforeItsFirstGateAtomic();
    failedUnregisterIsRetryableAndNeverDestroysEarly();
    throwingUnregisterLeavesACompletedRetryState();
    throwingActivationRollsBackBeforeConstructionEscapes();
    saturatedAndClosedGatesFailClosed();
    drainClosesAdmissionAndToleratesNull();
    ownedClosureCloseIsACompletionBarrier();
    cancellationDoesNotWaitForItsOwnExecutor();
    cancellationFailureKeepsContextUntilExplicitRetry();
    for (int attempt = 0; attempt < 20; attempt++) {
        concurrentCancellationClosesAdmissionForEveryCaller();
        cancellationOfRunningCallbackHasOneFinalizer();
    }
    fake_reset();
    return 0;
}
"""


_FAILURE_PROGRAM = r"""
import Library.Interop.Callback;

extern void fake_wait_millis(int milliseconds);
extern CFunction<void, void*> fake_null_callback();

struct FailureContext {
    Atomic<uint>* gate;
};

class FailureRegistrationHolder {
    public CallbackRegistration<CFunction<void, void*>> registration;

    public FailureRegistrationHolder(
            CallbackRegistration<CFunction<void, void*>> registration) {
        self.registration = registration;
    }
}

class FailureGlobals {
    class FailureRegistrationHolder? holder = null;
}
Atomic<uint> barrierEstablished;
Atomic<uint> destroyStarted;
Atomic<uint> releaseDestroy;
Atomic<uint> destroyCount;
Atomic<uint> secondCloserStarted;
Atomic<uint> secondCloserReturned;

@realtime static void inertTrampoline(void* raw) {
    FailureContext* context = (FailureContext*)raw;
    if (callbackGateTryEnter(context->gate)) {
        callbackGateLeave(context->gate);
    }
}

void normalDestroy(void* raw) {
    destroyCount.fetchAdd(1u, MemoryOrder.RELAXED);
    fprintf(stderr, "failure context destroyed\n");
    free(raw);
}

void reenteringDestroy(void* raw) {
    (void*)raw;
    var holder = FailureGlobals.holder;
    if (holder != null) { holder.registration.close(); }
}

void throwingDestroy(void* raw) {
    assert(barrierEstablished.load(MemoryOrder.ACQUIRE) == 1u);
    destroyStarted.store(1u, MemoryOrder.RELEASE);
    while (releaseDestroy.load(MemoryOrder.ACQUIRE) == 0u) {}
    destroyCount.fetchAdd(1u, MemoryOrder.RELAXED);
    free(raw);
    throw "destroy failed";
}

bool activateSuccess(CFunction<void, void*> invoke, void* raw,
        Atomic<uint>* gate, void* unused) {
    (void*)unused;
    if (invoke == null || gate == null) { return false; }
    ((FailureContext*)raw)->gate = gate;
    return true;
}

bool activateFalse(CFunction<void, void*> invoke, void* raw,
        Atomic<uint>* gate, void* unused) {
    (void*)raw;
    (void*)gate;
    (void*)unused;
    if (invoke == null) { return false; }
    fprintf(stderr, "activation returned false without publication\n");
    return false;
}

bool unregisterSuccess(void* unused) {
    (void*)unused;
    barrierEstablished.store(1u, MemoryOrder.RELEASE);
    return true;
}

bool reenteringUnregister(void* unused) {
    (void*)unused;
    var holder = FailureGlobals.holder;
    if (holder != null) { holder.registration.close(); }
    return true;
}

FailureContext* makeFailureContext() {
    FailureContext* context =
        (FailureContext*)malloc(sizeof(FailureContext));
    context->gate = null;
    return context;
}

CallbackRegistration<CFunction<void, void*>> makeFailureRegistration(
        CFunction<void, void*> destroy,
        CFunction<bool, void*> unregisterCallback) {
    return new CallbackRegistration<CFunction<void, void*>>(
        inertTrampoline, makeFailureContext(), destroy,
        activateSuccess, null, unregisterCallback, null);
}

void activationFalseCase() {
    new CallbackRegistration<CFunction<void, void*>>(
        inertTrampoline, makeFailureContext(), normalDestroy,
        activateFalse, null, unregisterSuccess, null);
}

void nullInvokeCase() {
    CFunction<void, void*> invoke = fake_null_callback();
    new OwnedClosure<CFunction<void, void*>>(
        invoke, makeFailureContext(), normalDestroy);
}

void unregisterReentryCase() {
    CallbackRegistration<CFunction<void, void*>> registration =
        makeFailureRegistration(normalDestroy, reenteringUnregister);
    FailureGlobals.holder = new FailureRegistrationHolder(registration);
    registration.close();
}

void destroyReentryCase() {
    CallbackRegistration<CFunction<void, void*>> registration =
        makeFailureRegistration(reenteringDestroy, unregisterSuccess);
    FailureGlobals.holder = new FailureRegistrationHolder(registration);
    registration.close();
}

void destroyFailureConcurrentCase() {
    releaseDestroy.store(0u, MemoryOrder.RELAXED);
    CallbackRegistration<CFunction<void, void*>> registration =
        makeFailureRegistration(throwingDestroy, unregisterSuccess);
    Thread<int> first = spawn(() => {
        try {
            registration.close();
        } catch (string error) {
            return error == "destroy failed" ? 1 : 2;
        }
        return 3;
    });
    while (destroyStarted.load(MemoryOrder.ACQUIRE) == 0u) {}
    Thread<int> second = spawn(() => {
        secondCloserStarted.store(1u, MemoryOrder.RELEASE);
        int result = registration.close() ? 4 : 0;
        secondCloserReturned.store(1u, MemoryOrder.RELEASE);
        return result;
    });
    while (secondCloserStarted.load(MemoryOrder.ACQUIRE) == 0u) {}
    fake_wait_millis(20);
    assert(secondCloserReturned.load(MemoryOrder.ACQUIRE) == 0u);
    assert(destroyCount.load(MemoryOrder.ACQUIRE) == 0u);
    releaseDestroy.store(1u, MemoryOrder.RELEASE);
    assert(first.join() == 1);
    assert(second.join() == 0);
    assert(destroyCount.load(MemoryOrder.ACQUIRE) == 1u);
    assert(!registration.close());
    exit(0);
}

void ownedClosureDestroyFailureCompletesForWaiters() {
    releaseDestroy.store(0u, MemoryOrder.RELAXED);
    secondCloserReturned.store(0u, MemoryOrder.RELAXED);
    barrierEstablished.store(1u, MemoryOrder.RELAXED);
    OwnedClosure<CFunction<void, void*>> closure =
        new OwnedClosure<CFunction<void, void*>>(
            inertTrampoline, makeFailureContext(), throwingDestroy);
    Thread<int> first = spawn(() => {
        try {
            closure.close();
        } catch (string error) {
            return error == "destroy failed" ? 1 : 2;
        }
        return 3;
    });
    while (destroyStarted.load(MemoryOrder.ACQUIRE) == 0u) {}
    Thread<int> second = spawn(() => {
        int result = closure.close() ? 4 : 0;
        secondCloserReturned.store(1u, MemoryOrder.RELEASE);
        return result;
    });
    fake_wait_millis(20);
    assert(secondCloserReturned.load(MemoryOrder.ACQUIRE) == 0u);
    assert(destroyCount.load(MemoryOrder.ACQUIRE) == 0u);
    releaseDestroy.store(1u, MemoryOrder.RELEASE);
    assert(first.join() == 1);
    assert(second.join() == 0);
    assert(destroyCount.load(MemoryOrder.ACQUIRE) == 1u);
    assert(!closure.close());
    exit(0);
}

void destroyFailureDestructorCase() {
    releaseDestroy.store(1u, MemoryOrder.RELAXED);
    {
        CallbackRegistration<CFunction<void, void*>> registration =
            makeFailureRegistration(throwingDestroy, unregisterSuccess);
        bool caught = false;
        try {
            registration.close();
        } catch (string error) {
            caught = error == "destroy failed";
        }
        assert(caught);
        assert(destroyCount.load(MemoryOrder.ACQUIRE) == 1u);
        assert(!registration.close());
    }
}

int main(int argc, char** argv) {
    barrierEstablished.init(0u);
    destroyStarted.init(0u);
    releaseDestroy.init(0u);
    destroyCount.init(0u);
    secondCloserStarted.init(0u);
    secondCloserReturned.init(0u);
    if (argc != 2) { return 64; }
    int mode = atoi(argv[1]);
    if (mode == 1) { activationFalseCase(); }
    if (mode == 2) { nullInvokeCase(); }
    if (mode == 3) { unregisterReentryCase(); }
    if (mode == 4) { destroyReentryCase(); }
    if (mode == 5) { destroyFailureConcurrentCase(); }
    if (mode == 6) { destroyFailureDestructorCase(); }
    if (mode == 7) { ownedClosureDestroyFailureCompletesForWaiters(); }
    return 65;
}
"""


def _compile_pair(semantic_btrcc: Path, tmp_path: Path, source: str, stem: str) -> dict[str, Path]:
    source_dir = tmp_path / stem
    source_dir.mkdir()
    selfhost, selfhost_c = compile_source(semantic_btrcc, source_dir, source)
    reference, reference_c = compile_reference_source(source_dir, source)
    assert selfhost.returncode == 0, selfhost.stderr
    assert reference.returncode == 0, reference.stderr
    return {"selfhost": selfhost_c, "reference": reference_c}


def _build(
    c_compiler: str | tuple[str, ...],
    generated: Path,
    fake: Path,
    output: Path,
    *,
    extra_flags: tuple[str, ...] = (),
    environment: dict[str, str] | None = None,
) -> None:
    build = subprocess.run(
        [
            *([c_compiler] if isinstance(c_compiler, str) else c_compiler),
            "-std=c11",
            "-pedantic-errors",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            *extra_flags,
            str(generated),
            str(fake),
            "-o",
            str(output),
            "-lm",
            "-lpthread",
        ],
        cwd=REPO,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert build.returncode == 0, build.stderr


def _runtime_matrix(
    generated: dict[str, Path],
    fake: Path,
    tmp_path: Path,
) -> dict[tuple[str, str], Path]:
    executables: dict[tuple[str, str], Path] = {}
    for frontend, c_source in generated.items():
        for c_compiler in HOST_C_COMPILERS:
            compiler_name = Path(c_compiler).name
            output = tmp_path / f"{frontend}-{compiler_name}"
            _build(c_compiler, c_source, fake, output)
            executables[(frontend, compiler_name)] = output
    return executables


def test_registration_runtime_matrix_covers_activation_barriers_and_retries(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    generated = _compile_pair(semantic_btrcc, tmp_path, _POSITIVE_PROGRAM, "positive")
    fake = tmp_path / "fake_stored_callback.c"
    fake.write_text(_FAKE_STORED_CALLBACK)

    for identity, executable in _runtime_matrix(generated, fake, tmp_path).items():
        run = subprocess.run(
            [str(executable)],
            cwd=REPO,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert run.returncode == 0, (identity, run.stderr)


def test_cancellation_lifetimes_under_sanitizers(semantic_btrcc: Path, tmp_path: Path) -> None:
    toolchain = require_sanitizers(tmp_path)
    generated = _compile_pair(semantic_btrcc, tmp_path, _POSITIVE_PROGRAM, "sanitized")
    fake = tmp_path / "fake_stored_callback.c"
    fake.write_text(_FAKE_STORED_CALLBACK)
    for frontend, source in generated.items():
        executable = tmp_path / f"{frontend}-sanitized"
        _build(
            toolchain.command,
            source,
            fake,
            executable,
            extra_flags=SANITIZER_FLAGS,
            environment=toolchain.environment,
        )
        run = subprocess.run(
            [str(executable)],
            cwd=REPO,
            env=sanitizer_environment(toolchain),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert run.returncode == 0, (frontend, run.stderr)


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["selfhost", "reference"])
@pytest.mark.parametrize("scenario", ["cancelInline", "drainAdmittedCallback", "abandonCycle", "abandonScopedCycle"])
def test_managed_registration_contexts_share_inline_cancel_and_cycle_cleanup(
    semantic_btrcc: Path, tmp_path: Path, sanitized: bool, frontend: str, scenario: str
) -> None:
    program = """import Library.Interop.Callback;
int unregistered = 0;
int closed = 0;
int destroyed = 0;
class Receiver { public void __del__() { destroyed++; } }
class Context implements ICallbackContext {
	public Receiver? receiver = Receiver();
	public CallbackState? registration;
	public bool unregister() {
		unregistered++;
		assert(self.registration?.cancel() == CALLBACK_CANCELLATION_PENDING);
		return true;
	}
	public bool close() {
		closed++;
		assert(self.registration?.cancel() == CALLBACK_CANCELLATION_PENDING);
		self.receiver = null;
		self.registration = null;
		return true;
	}
}
void cancelInline() {
	var context = Context();
	var state = CallbackState(context);
	context.registration = state;
	assert(callbackGateTryEnter(state.activationGate()));
	assert(state.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(unregistered == 0 && closed == 0 && destroyed == 0);
	assert(!callbackGateTryEnter(state.activationGate()));
	callbackGateLeave(state.activationGate());
	state.finishActivation(true);
	assert(state.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(state.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
void drainAdmittedCallback() {
	var context = Context();
	var state = CallbackState(context);
	context.registration = state;
	state.finishActivation(true);
	ICallbackRegistration subscription = state;
	assert(subscription.isOpen());
	assert(callbackGateTryEnter(state.activationGate()));
	assert(subscription.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(unregistered == 1 && closed == 0 && destroyed == 0);
	callbackGateLeave(state.activationGate());
	assert(subscription.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
}
void abandonCycle() {
	var context = Context();
	var state = CallbackState(context);
	context.registration = state;
	state.finishActivation(true);
}
class ComponentScope {
	private CallbackState state;
	public ComponentScope(CallbackState state) { self.state = state; }
	public void __del__() { assert(self.state.close()); }
}
void abandonScopedCycle() {
	var context = Context();
	var state = CallbackState(context);
	context.registration = state;
	state.finishActivation(true);
	var scope = ComponentScope(state);
}
"""
    program += f"int main() {{ {scenario}(); assert(unregistered == 1 && closed == 1 && destroyed == 1); return 0; }}\n"
    compile_result, source = (
        compile_source(semantic_btrcc, tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-managed"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if scenario == "abandonCycle":
        # The collector detaches every edge of a dead cycle before it runs a
        # finalizer, so an activated registration abandoned inside a bare
        # context/state cycle can no longer reach its context to cancel it.
        # The runtime fails loudly instead of leaking the native publication;
        # `abandonScopedCycle` is the supported shape, where an owner outside
        # the cycle closes the registration first.
        assert run.returncode != 0, (frontend, scenario, run.stdout)
        assert "CallbackRegistration collected before its owning scope cancelled it" in run.stderr, (
            frontend,
            scenario,
            run.stderr,
        )
        return
    assert run.returncode == 0, (frontend, scenario, run.stderr)


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_managed_callback_context_owns_receiver_token_and_inline_cancellation(
    request, tmp_path: Path, sanitized: bool, frontend: str
) -> None:
    program = """import Library.Interop.Callback;
int receiversDestroyed = 0;
int tokensDestroyed = 0;
int unregisters = 0;
bool refuse = false;
bool raiseError = false;
interface IReceiver { int invoke(); }
class Receiver implements IReceiver {
	public ICallbackRegistration? registration;
	public int invoke() { return 42; }
	public void __del__() { receiversDestroyed++; }
}
class Token {
	public int identity = 7;
	public void __del__() { tokensDestroyed++; }
}
bool unregisterToken(Token token) {
	assert(token.identity == 7);
	unregisters++;
	if (raiseError) { throw "unregister probe"; }
	return !refuse;
}
void inlineCancel() {
	var scope = CallbackScope();
	var context = new CallbackContext<IReceiver, Token>(Receiver(), unregisterToken);
	context.activate(scope);
	IReceiver? receiver = context.enter();
	assert(receiver != null && receiver.invoke() == 42);
	assert(context.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(context.enter() == null);
	assert(unregisters == 0);
	context.leave(); receiver = null;
	context.publish(Token());
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_NOT_REQUESTED);
	assert(scope.pendingCount() == 0);
	assert(receiversDestroyed == 1 && tokensDestroyed == 1 && unregisters == 1);
}
void draining() {
	var scope = CallbackScope();
	var context = new CallbackContext<IReceiver, Token>(Receiver(), unregisterToken);
	context.activate(scope); context.publish(Token());
	bool rejected = false;
	try { context.close(); } catch (string error) { rejected = error == "Callback context must unregister and drain before closing"; }
	assert(rejected);
	IReceiver? receiver = context.enter();
	assert(receiver != null);
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
	assert(receiversDestroyed == 1 && tokensDestroyed == 1);
	context.leave(); receiver = null;
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(context.enter() == null);
	assert(receiversDestroyed == 2 && tokensDestroyed == 2);
}
void retry(bool raises) {
	var scope = CallbackScope();
	var context = new CallbackContext<IReceiver, Token>(Receiver(), unregisterToken);
	context.activate(scope); context.publish(Token());
	refuse = true; raiseError = raises;
	int before = unregisters;
	bool caught = false;
	try { assert(context.cancel() == CALLBACK_CANCELLATION_RETRYABLE_FAILURE); }
	catch (string error) { caught = error == "unregister probe"; }
	assert(caught == raises);
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_RETRYABLE_FAILURE);
	assert(unregisters == before + 1);
	assert(context.enter() == null);
	refuse = false; raiseError = false;
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	assert(unregisters == before + 2);
}
void unpublished() {
	var scope = CallbackScope();
	var context = new CallbackContext<IReceiver, Token>(Receiver(), unregisterToken);
	context.activate(scope);
	IReceiver? receiver = context.enter();
	assert(receiver != null);
	bool rejected = false;
	try { context.abortActivation(); } catch (string error) { rejected = error == "Unpublished callback activation still has admitted calls"; }
	assert(rejected);
	assert(context.enter() == null);
	context.leave(); receiver = null;
	context.abortActivation();
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
void wrongExecutor() {
	var scope = CallbackScope();
	var context = new CallbackContext<IReceiver, Token>(Receiver(), unregisterToken);
	context.activate(scope); context.publish(Token());
	Thread<int> worker = spawn(() => {
		int rejected = 0;
		try { context.cancel(); } catch (string error) { if (error == "Callback context requires its creating thread") { rejected++; } }
		try { context.enter(); } catch (string error) { if (error == "Callback context requires its creating thread") { rejected++; } }
		try { context.close(); } catch (string error) { if (error == "Callback context requires its creating thread") { rejected++; } }
		try { context.leave(); } catch (string error) { if (error == "Callback context requires its creating thread") { rejected++; } }
		return rejected;
	});
	assert(worker.join() == 4);
	assert(context.isOpen());
	assert(context.enter() != null); context.leave();
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
void abandonScopedReceiverCycle() {
	var scope = CallbackScope();
	var receiver = Receiver();
	var context = new CallbackContext<IReceiver, Token>(receiver, unregisterToken);
	receiver.registration = context;
	context.activate(scope); context.publish(Token());
}
int main() {
	inlineCancel(); draining(); retry(false); retry(true); unpublished(); wrongExecutor(); abandonScopedReceiverCycle();
	assert(receiversDestroyed == 7 && tokensDestroyed == 6 && unregisters == 8);
	return 0;
}
"""
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-managed-context"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, (frontend, run.stderr)


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_one_shot_request_retains_context_until_native_completion(
    request, tmp_path: Path, sanitized: bool, frontend: str
) -> None:
    program = """import Library.Interop.Callback;
int destroyed = 0;
interface IReceiver { int invoke(); }
class Receiver implements IReceiver {
	public ICallbackRegistration? registration;
	public int invoke() { return 42; }
	public void __del__() { destroyed++; }
}
void delayed(bool cancelled) {
	int before = destroyed;
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope); context.publish();
	if (cancelled) {
		assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
		assert(context.enter() == null);
		assert(context.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
		assert(destroyed == before && scope.pendingCount() == 1);
	} else {
		IReceiver? receiver = context.enter();
		assert(receiver != null && receiver.invoke() == 42);
		context.leave(); receiver = null;
	}
	assert(context.complete() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pendingCount() == 0 && destroyed == before + 1);
	bool rejected = false;
	try { context.complete(); } catch (string error) { rejected = true; }
	assert(rejected);
}
void inlineCompletion(bool selfCancel) {
	int before = destroyed;
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope);
	IReceiver? receiver = context.enter();
	assert(receiver != null);
	if (selfCancel) { assert(context.cancel() == CALLBACK_CANCELLATION_PENDING); }
	assert(context.complete() == CALLBACK_CANCELLATION_PENDING);
	context.leave(); receiver = null;
	assert(destroyed == before);
	context.publish();
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	assert(destroyed == before + 1);
}
void admittedCall() {
	int before = destroyed;
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope); context.publish();
	IReceiver? receiver = context.enter();
	assert(receiver != null);
	assert(context.complete() == CALLBACK_CANCELLATION_PENDING);
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(destroyed == before);
	context.leave(); receiver = null;
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(destroyed == before + 1);
}
void unpublished() {
	int before = destroyed;
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope);
	context.abortActivation();
	assert(context.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	assert(destroyed == before + 1);
}
void abortWhileAdmitted() {
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope);
	IReceiver? receiver = context.enter();
	assert(receiver != null);
	bool rejected = false;
	try { context.abortActivation(); } catch (string error) { rejected = error == "Unpublished callback activation still has admitted calls"; }
	assert(rejected);
	context.leave(); receiver = null;
	context.abortActivation();
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
void guards() {
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope); context.publish();
	int rejected = 0;
	try { context.leave(); } catch (string error) { rejected++; }
	try { context.publish(); } catch (string error) { rejected++; }
	try { context.abortActivation(); } catch (string error) { rejected++; }
	try { context.close(); } catch (string error) { rejected++; }
	assert(rejected == 4);
	Thread<int> worker = spawn(() => {
		int failures = 0;
		try { context.enter(); } catch (string error) { failures++; }
		try { context.complete(); } catch (string error) { failures++; }
		try { context.cancel(); } catch (string error) { failures++; }
		try { context.close(); } catch (string error) { failures++; }
		return failures;
	});
	assert(worker.join() == 4);
	IReceiver? receiver = context.enter();
	assert(receiver != null); context.leave(); receiver = null;
	bool duplicate = false;
	try { context.enter(); } catch (string error) { duplicate = true; }
	assert(duplicate);
	assert(context.complete() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
void receiverCycle() {
	var scope = CallbackScope();
	var receiver = Receiver();
	var context = new CallbackRequest<IReceiver>(receiver);
	receiver.registration = context;
	context.activate(scope); context.publish();
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(context.complete() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
}
class TerminalContext implements ICallbackContext {
	public CallbackState? registration;
	private pthread_t _executor = pthread_self();
	public bool unregister() { return true; }
	public bool close() { return true; }
	public void __del__() { assert(pthread_equal(self._executor, pthread_self()) != 0); destroyed++; }
}
void terminalContext(bool published) {
	int before = destroyed;
	var scope = CallbackScope();
	TerminalContext? context = TerminalContext();
	var state = scope.create(context);
	context.registration = state;
	context = null;
	state.finishActivation(published);
	assert(state.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	// Keep both cancellation aliases alive: terminal state must no longer own
	// the context, or cycle collection may later destroy it on a worker.
	assert(destroyed == before + 1);
	Thread<int> worker = spawn(() => { return 7; });
	assert(worker.join() == 7);
	assert(state.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
int main() {
	delayed(false); delayed(true); inlineCompletion(false); inlineCompletion(true);
	admittedCall(); unpublished(); abortWhileAdmitted(); guards(); receiverCycle();
	assert(destroyed == 9);
	terminalContext(true); terminalContext(false);
	assert(destroyed == 11);
	return 0;
}
"""
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-one-shot"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, (frontend, run.stderr)


@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
@pytest.mark.parametrize("scenario", ["pending", "wrongExecutor"])
def test_one_shot_request_rejects_unsafe_destruction(request, tmp_path: Path, frontend: str, scenario: str) -> None:
    program = (
        """import Library.Interop.Callback;
interface IReceiver { void invoke(); }
class Receiver implements IReceiver {
	public void invoke() {}
	public void __del__() { fprintf(stderr, "receiver destroyed\\n"); }
}
void pending() {
	var scope = CallbackScope();
	var context = new CallbackRequest<IReceiver>(Receiver());
	context.activate(scope); context.publish();
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
}
void wrongExecutor() {
	Thread<CallbackRequest<IReceiver>> worker = spawn(() => {
		return new CallbackRequest<IReceiver>(Receiver());
	});
	var context = worker.join();
}
"""
        + f"int main() {{ {scenario}(); return 0; }}\n"
    )
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    executable = tmp_path / f"{frontend}-request-misuse"
    _build(HOST_C_COMPILERS[0], source, fake, executable)
    run = subprocess.run([str(executable)], cwd=REPO, capture_output=True, text=True, timeout=30)
    assert run.returncode != 0, (frontend, run.stderr)
    diagnostic = (
        "Callback scope released before cancellation completed"
        if scenario == "pending"
        else "Callback request destruction requires its creating thread"
    )
    assert diagnostic in run.stderr
    assert "receiver destroyed" not in run.stderr


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_callback_scope_owns_activation_cancellation_and_drain(
    request, tmp_path: Path, sanitized: bool, frontend: str
) -> None:
    program = """import Library.Interop.Callback;
int unregistered = 0;
int closed = 0;
int destroyed = 0;
class Receiver { public void __del__() { destroyed++; } }
class Context implements ICallbackContext {
	public Receiver? receiver = Receiver();
	public CallbackState? registration;
	public CallbackScope? scope;
	public bool fail = false;
	public bool raiseError = false;
	public bool unregister() {
		unregistered++;
		if (self.scope != null) { assert(self.scope.cancel() == CALLBACK_CANCELLATION_PENDING); }
		if (self.raiseError) { throw "unregister probe"; }
		return !self.fail;
	}
	public bool close() {
		closed++;
		if (self.scope != null) { assert(self.scope.cancel() == CALLBACK_CANCELLATION_PENDING); }
		self.receiver = null; self.registration = null; self.scope = null;
		return true;
	}
}
void scopedCycle() {
	var scope = CallbackScope();
	var context = Context();
	var state = scope.create(context);
	context.registration = state;
	state.finishActivation(true);
	assert(scope.pendingCount() == 1);
}
void inlineCancel() {
	var scope = CallbackScope();
	var context = Context();
	context.scope = scope;
	var state = scope.create(context);
	context.registration = state;
	assert(callbackGateTryEnter(state.activationGate()));
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(!callbackGateTryEnter(state.activationGate()));
	callbackGateLeave(state.activationGate());
	state.finishActivation(true);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pendingCount() == 0);
	bool rejected = false;
	try { scope.create(context); } catch (string error) { rejected = error == "Callback scope is closing"; }
	assert(rejected);
}
void drain() {
	var scope = CallbackScope();
	var context = Context();
	var state = scope.create(context);
	state.finishActivation(true);
	assert(callbackGateTryEnter(state.activationGate()));
	int before = closed;
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
	assert(scope.pendingCount() == 1 && closed == before);
	callbackGateLeave(state.activationGate());
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pendingCount() == 0 && closed == before + 1);
}
void failure(bool raises) {
	var scope = CallbackScope();
	var first = Context(); first.fail = true; first.raiseError = raises;
	var second = Context();
	scope.create(first).finishActivation(true); scope.create(second).finishActivation(true);
	int before = closed;
	bool caught = false;
	try { assert(scope.cancel() == CALLBACK_CANCELLATION_RETRYABLE_FAILURE); }
	catch (string error) { caught = error == "unregister probe"; }
	assert(caught == raises);
	assert(scope.pendingCount() == 1 && closed == before + 1);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_RETRYABLE_FAILURE);
	first.fail = false; first.raiseError = false;
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pendingCount() == 0 && closed == before + 2);
}
void neverPublished() {
	var scope = CallbackScope();
	var context = Context();
	var state = scope.create(context);
	int before = unregistered;
	state.finishActivation(false);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_NOT_REQUESTED);
	assert(scope.pendingCount() == 0 && unregistered == before);
}
void cancelWhilePolling() {
	var scope = CallbackScope();
	var first = Context(); first.scope = scope;
	var second = Context();
	var state = scope.create(first);
	scope.create(second).finishActivation(true); state.finishActivation(true);
	assert(callbackGateTryEnter(state.activationGate()));
	/* Avoid cancelling the whole scope until the first context's close runs. */
	first.scope = null;
	assert(state.cancel() == CALLBACK_CANCELLATION_PENDING);
	first.scope = scope;
	callbackGateLeave(state.activationGate());
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pendingCount() == 0);
}
void wrongExecutor() {
	var scope = CallbackScope();
	var context = Context();
	scope.create(context).finishActivation(true);
	Thread<int> worker = spawn(() => {
		try { scope.cancel(); } catch (string error) { return error == "Callback scope requires its creating thread" ? 1 : 0; }
		return 0;
	});
	assert(worker.join() == 1);
	assert(scope.isOpen());
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
}
int main() {
	scopedCycle(); inlineCancel(); drain(); failure(false); failure(true); neverPublished(); cancelWhilePolling(); wrongExecutor();
	assert(unregistered == 12 && closed == 11 && destroyed == 11);
	return 0;
}
"""
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-scope"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, (frontend, run.stderr)


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_callback_scope_tracks_pending_owners_and_preserves_sibling_cleanup(
    request, tmp_path: Path, sanitized: bool, frontend: str
) -> None:
    program = """import Library.Interop.Callback;
int destroyed = 0;
bool completed = false;
class Work implements ICallbackRegistration {
	public bool closing = false;
	public bool failCancel = false;
	public bool failPoll = false;
	public bool immediate = false;
	public CallbackScope? reentrant;
	public bool isOpen() { return !self.closing; }
	public CallbackCancellation cancel() {
		self.closing = true;
		if (self.failCancel) { throw "cancel failed"; }
		return self.pollCompletion();
	}
	public CallbackCancellation pollCompletion() {
		if (self.failPoll) { throw "poll failed"; }
		if (self.reentrant != null) { assert(self.reentrant.cancel() == CALLBACK_CANCELLATION_PENDING); self.reentrant = null; }
		return self.closing ? (completed || self.immediate ? CALLBACK_CANCELLATION_COMPLETE : CALLBACK_CANCELLATION_PENDING) : CALLBACK_CANCELLATION_NOT_REQUESTED;
	}
	public void __del__() { destroyed++; }
}
void retainUntilComplete() {
	var scope = CallbackScope();
	Work? work = Work();
	scope.track(work);
	bool rejected = false;
	try { scope.track(work); } catch (string error) { rejected = true; }
	assert(rejected && scope.pendingCount() == 1);
	rejected = false;
	try { scope.track(scope); } catch (string error) { rejected = true; }
	assert(rejected && scope.pendingCount() == 1);
	work = null;
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_NOT_REQUESTED && destroyed == 0);
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING && destroyed == 0);
	rejected = false;
	try { scope.track(Work()); } catch (string error) { rejected = true; }
	assert(rejected && destroyed == 1 && scope.pendingCount() == 1);
	completed = true;
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE && destroyed == 2);
	assert(scope.pendingCount() == 0);
	completed = false;
}
void failuresAndReentrancy() {
	var scope = CallbackScope();
	var first = Work(); first.failCancel = true; first.failPoll = true;
	var second = Work(); second.immediate = true; second.reentrant = scope;
	scope.track(first); scope.track(second);
	bool rejected = false;
	try { scope.cancel(); } catch (string error) { rejected = error == "cancel failed"; }
	assert(rejected && first.closing && second.closing && scope.pendingCount() == 1);
	rejected = false;
	try { scope.pollCompletion(); } catch (string error) { rejected = error == "poll failed"; }
	assert(rejected && scope.pendingCount() == 1);
	first.failPoll = false; first.failCancel = false; first.immediate = true;
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
}
class Construction implements ICallbackRegistration {
	private bool closing = false;
	private Construction() {}
	class Construction create(CallbackScope owner) {
		var value = Construction();
		owner.track(value);
		try { throw "construction failed after registration"; }
		catch (string error) { value.cancel(); throw error; }
		return value;
	}
	public bool isOpen() { return !self.closing; }
	public CallbackCancellation cancel() { self.closing = true; return CALLBACK_CANCELLATION_COMPLETE; }
	public CallbackCancellation pollCompletion() { return self.closing ? CALLBACK_CANCELLATION_COMPLETE : CALLBACK_CANCELLATION_NOT_REQUESTED; }
	public void __del__() { destroyed++; }
}
void failedConstruction() {
	var scope = CallbackScope();
	int before = destroyed;
	bool rejected = false;
	try { Construction.create(scope); } catch (string error) { rejected = error == "construction failed after registration"; }
	assert(rejected && scope.pendingCount() == 1 && destroyed == before);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_NOT_REQUESTED);
	assert(scope.pendingCount() == 0 && destroyed == before + 1);
}
int main() {
	retainUntilComplete(); failuresAndReentrancy(); failedConstruction();
	assert(destroyed == 5);
	return 0;
}
"""
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-scope-owners"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, (frontend, run.stderr)


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_callback_scope_retains_a_real_native_worker_until_drain(
    request, tmp_path: Path, sanitized: bool, frontend: str
) -> None:
    program = (
        _POSITIVE_PROGRAM.replace("int main() {", "int existingRegistrationChecks() {", 1)
        + r"""
int main() {
	resetScenario();
	activeSamples[0] = 3.0;
	var scope = CallbackScope();
	StoredContext* context = makeStoredContext(activeSamples, 1u);
	var closure = new OwnedClosure<CFunction<void, void*>>(storedTrampoline, context, destroyContext, fake_unregister, null);
	var state = scope.create(closure);
	state.finishActivation(activateStored(closure.invokePointer(), closure.context(), state.activationGate(), null));
	fake_start(0);
	while (entered.load(MemoryOrder.ACQUIRE) == 0u) {}
	assert(scope.cancel() == CALLBACK_CANCELLATION_PENDING);
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_PENDING);
	assert(scope.pendingCount() == 1 && fake_unregister_count() == 1);
	assert(destroyed.load(MemoryOrder.ACQUIRE) == 0u);
	assert(!fake_invoke_now());
	releaseCallback.store(1u, MemoryOrder.RELEASE);
	fake_join();
	assert(scope.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE);
	assert(scope.pendingCount() == 0 && destroyed.load(MemoryOrder.ACQUIRE) == 1u);
	assert(calls.load(MemoryOrder.ACQUIRE) == 1u && activeSamples[0] == 6.0);
	assert(scope.cancel() == CALLBACK_CANCELLATION_COMPLETE);
	return 0;
}
"""
    )
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "StoredCallback.c"
    fake.write_text(_FAKE_STORED_CALLBACK)
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-scope-worker"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, (frontend, run.stderr)


@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
@pytest.mark.parametrize("scenario", ["pending", "wrongExecutor"])
def test_callback_scope_rejects_premature_or_wrong_executor_destruction(
    request, tmp_path: Path, frontend: str, scenario: str
) -> None:
    program = (
        """import Library.Interop.Callback;
class Context implements ICallbackContext {
	public bool unregister() { return true; }
	public bool close() { fprintf(stderr, "context closed\\n"); return true; }
}
void pending() {
	var scope = CallbackScope();
	var state = scope.create(Context()); state.finishActivation(true);
	assert(callbackGateTryEnter(state.activationGate()));
}
void wrongExecutor() {
	Thread<CallbackScope> worker = spawn(() => {
		var scope = CallbackScope(); scope.create(Context()).finishActivation(true); return scope;
	});
	var scope = worker.join();
}
"""
        + f"int main() {{ {scenario}(); return 0; }}\n"
    )
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    executable = tmp_path / f"{frontend}-scope-misuse"
    _build(HOST_C_COMPILERS[0], source, fake, executable)
    run = subprocess.run([str(executable)], cwd=REPO, capture_output=True, text=True, timeout=30)
    assert run.returncode != 0, (frontend, run.stderr)
    diagnostic = (
        "Callback scope released before cancellation completed"
        if scenario == "pending"
        else "Callback scope destruction requires its creating thread"
    )
    assert diagnostic in run.stderr
    assert "context closed" not in run.stderr


@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
def test_callback_scope_cannot_silently_collect_its_owning_cycle(
    request, tmp_path: Path, sanitized: bool, frontend: str
) -> None:
    program = """import Library.Interop.Callback;
class Context implements ICallbackContext {
	public CallbackScope? owner;
	public bool unregister() { fprintf(stderr, "unsafe unregister\\n"); return true; }
	public bool close() { fprintf(stderr, "unsafe close\\n"); return true; }
}
void abandon() {
	var scope = CallbackScope();
	var context = Context(); context.owner = scope;
	scope.create(context).finishActivation(true);
}
int main() { abandon(); return 0; }
"""
    compile_result, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compile_result.returncode == 0, (frontend, compile_result.stderr)
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / f"{frontend}-scope-cycle"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode != 0, (frontend, run.stderr)
    assert any(
        message in run.stderr
        for message in (
            "Callback scope collected before independent cancellation",
            "CallbackRegistration collected before its owning scope cancelled it",
        )
    )
    assert "unsafe unregister" not in run.stderr and "unsafe close" not in run.stderr


@pytest.mark.parametrize("frontend", ["reference", "selfhost"])
@pytest.mark.parametrize("sanitized", [False, True])
@pytest.mark.parametrize("throws", [False, True])
def test_indeterminate_unregister_preserves_context_without_retry(
    request, tmp_path: Path, frontend: str, sanitized: bool, throws: bool
) -> None:
    program = """import Library.Interop.Callback;
int attempts = 0;
int closes = 0;
int destroyed = 0;
class Context implements ICallbackContext {
    public bool unregister() { attempts++; FAILURE }
    public bool close() { closes++; return true; }
    public void __del__() { destroyed++; }
}
void terminal() {
    var scope = CallbackScope();
    var state = scope.create(Context(), false);
    state.finishActivation(true);
    Atomic<uint>* gate = state.activationGate();
    assert(callbackGateTryEnter(gate));
    bool caught = false;
    try { assert(state.cancel() == CALLBACK_CANCELLATION_FAILED); }
    catch (string error) { caught = error == "unknown cancellation"; }
    assert(caught == THROWS);
    assert(state.pollCompletion() == CALLBACK_CANCELLATION_FAILED);
    assert(state.cancel() == CALLBACK_CANCELLATION_FAILED);
    assert(scope.cancel() == CALLBACK_CANCELLATION_FAILED);
    callbackGateLeave(gate);
    assert(!callbackGateTryEnter(gate));
    assert(scope.pollCompletion() == CALLBACK_CANCELLATION_FAILED);
    assert(attempts == 1 && closes == 0 && destroyed == 0 && scope.pendingCount() == 1);
    fprintf(stderr, "retained indeterminate context without retry\\n");
}
int main() { terminal(); return 0; }
""".replace("FAILURE", 'throw "unknown cancellation";' if throws else "return false;").replace(
        "THROWS", "true" if throws else "false"
    )
    compiled, source = (
        compile_source(request.getfixturevalue("semantic_btrcc"), tmp_path, program)
        if frontend == "selfhost"
        else compile_reference_source(tmp_path, program)
    )
    assert compiled.returncode == 0, compiled.stderr
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    toolchain = require_sanitizers(tmp_path) if sanitized else None
    executable = tmp_path / "indeterminate"
    _build(
        toolchain.command if toolchain else HOST_C_COMPILERS[0],
        source,
        fake,
        executable,
        extra_flags=SANITIZER_FLAGS if toolchain else (),
        environment=toolchain.environment if toolchain else None,
    )
    run = subprocess.run(
        [str(executable)],
        cwd=REPO,
        env=sanitizer_environment(toolchain) if toolchain else None,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode != 0
    assert "retained indeterminate context without retry" in run.stderr
    assert "Callback scope released before cancellation completed" in run.stderr
    assert "Assertion" not in run.stderr and "ERROR: AddressSanitizer" not in run.stderr
    assert "runtime error:" not in run.stderr


def test_activation_failure_releases_native_operation_guard(semantic_btrcc: Path, tmp_path: Path) -> None:
    probe = tmp_path / "OperationGuard.h"
    probe.write_text(
        "#include <pthread.h>\n"
        "static int initialized = 0;\nstatic int disposed = 0;\n"
        "static inline int tracked_init(pthread_mutex_t *mutex, const pthread_mutexattr_t *attributes) {\n"
        " int result = pthread_mutex_init(mutex, attributes); if (!result) ++initialized; return result;\n}\n"
        "static inline int tracked_destroy(pthread_mutex_t *mutex) {\n"
        " int result = pthread_mutex_destroy(mutex); if (!result) ++disposed; return result;\n}\n"
        "int operationGuardCount(void) { return initialized - disposed; }\n"
        "#define pthread_mutex_init tracked_init\n#define pthread_mutex_destroy tracked_destroy\n"
    )
    program = (
        f'#include "{probe}"\n'
        + r"""
import Library.Interop.Callback;
extern int operationGuardCount();
int destroyed = 0;
@realtime void inert(void* context) { (void*)context; }
void destroy(void* context) { (void*)context; destroyed++; }
bool activate(CFunction<void, void*> invoke, void* context, Atomic<uint>* gate, void* state) {
    assert(invoke != null && context == null && gate != null && state == null);
    throw "activation failed before publication";
}
bool unregister(void* context) { (void*)context; assert(false); return true; }
int main() {
    for (int index = 0; index < 20; index++) {
        bool caught = false;
        try {
            var registration = new CallbackRegistration<CFunction<void, void*>>(inert, null, destroy, activate, null, unregister, null);
        } catch (string error) {
            caught = error == "activation failed before publication";
        }
        assert(caught);
        assert(destroyed == index + 1);
        assert(operationGuardCount() == 0);
    }
    return 0;
}
"""
    )
    generated = _compile_pair(semantic_btrcc, tmp_path, program, "operationGuard")
    fake = tmp_path / "empty.c"
    fake.write_text("typedef int EmptyNativeDriver;\n")
    for identity, executable in _runtime_matrix(generated, fake, tmp_path).items():
        run = subprocess.run([str(executable)], cwd=REPO, capture_output=True, text=True, timeout=30)
        assert run.returncode == 0, (identity, run.stderr)


def test_failure_reentrancy_and_completion_matrix(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    generated = _compile_pair(semantic_btrcc, tmp_path, _FAILURE_PROGRAM, "failure")
    fake = tmp_path / "fake_failure_support.c"
    fake.write_text(_FAKE_STORED_CALLBACK)
    expected = {
        "1": (
            "activation returned false without publication",
            "failure context destroyed",
            "CallbackRegistration activation failed before publication",
        ),
        "2": ("OwnedClosure requires a nonnull invoke callback",),
        "3": ("CallbackRegistration.close cannot re-enter unregister or destroy",),
        "4": ("CallbackRegistration.close cannot re-enter unregister or destroy",),
        "6": ("CallbackRegistration destruction did not complete",),
    }

    for identity, executable in _runtime_matrix(generated, fake, tmp_path).items():
        for mode in ("5", "7"):
            completed = subprocess.run(
                [str(executable), mode],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert completed.returncode == 0, (identity, mode, completed.stderr)
        for mode, diagnostics in expected.items():
            failed = subprocess.run(
                [str(executable), mode],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=30,
            )
            assert failed.returncode != 0, (identity, mode, failed.stderr)
            for diagnostic in diagnostics:
                assert diagnostic in failed.stderr, (identity, mode, failed.stderr)


@pytest.mark.parametrize(
    ("invoke", "diagnostic"),
    (
        ("ordinaryTrampoline", "direct named @realtime function"),
        # A plain CFunction parameter never takes null, so both compilers
        # first refuse the argument's type.
        ("null", "Argument 'invoke' to 'CallbackRegistration()' expects 'CFunction<void, void*>' but got 'null*'"),
        ("alias", "direct named @realtime function"),
    ),
)
def test_registration_rejects_unproven_or_null_invoke_values(
    semantic_btrcc: Path,
    tmp_path: Path,
    invoke: str,
    diagnostic: str,
) -> None:
    source = f"""
        import Library.Interop.Callback;
        void ordinaryTrampoline(void* raw) {{}}
        @realtime static void realtimeTrampoline(void* raw) {{}}
        void destroy(void* raw) {{}}
        bool activate(CFunction<void, void*> callback, void* raw,
                Atomic<uint>* gate, void* activationContext) {{ return true; }}
        bool unregister(void* raw) {{ return true; }}
        int main() {{
            CFunction<void, void*> alias = realtimeTrampoline;
            new CallbackRegistration<CFunction<void, void*>>(
                {invoke}, null, destroy, activate, null, unregister, null);
            return 0;
        }}
    """
    case = tmp_path / invoke
    case.mkdir()
    selfhost, _ = compile_source(semantic_btrcc, case, source)
    reference, _ = compile_reference_source(case, source)
    assert selfhost.returncode != 0
    assert reference.returncode != 0
    assert diagnostic in selfhost.stderr
    assert diagnostic in reference.stderr


@pytest.mark.parametrize("operation", ("close", "cancel", "pollCompletion"))
def test_realtime_invoke_cannot_change_registration_lifecycle(
    semantic_btrcc: Path,
    tmp_path: Path,
    operation: str,
) -> None:
    source = """
        import Library.Interop.Callback;
        class CurrentRegistration {
            public CallbackRegistration<CFunction<void, void*>> registration;
            public CurrentRegistration(
                    CallbackRegistration<CFunction<void, void*>> registration) {
                self.registration = registration;
            }
        }
        class CallbackGlobals {
            class CurrentRegistration? current = null;
        }
        @realtime static void closesRegistration(void* raw) {
            var current = CallbackGlobals.current;
            if (current != null) { current.registration.close(); }
        }
        void destroy(void* raw) {}
        bool activate(CFunction<void, void*> callback, void* raw,
                Atomic<uint>* gate, void* activationContext) { return true; }
        bool unregister(void* raw) { return true; }
        int main() {
            CallbackRegistration<CFunction<void, void*>> registration =
                new CallbackRegistration<CFunction<void, void*>>(
                    closesRegistration, null, destroy,
                    activate, null, unregister, null);
            CallbackGlobals.current = new CurrentRegistration(registration);
            return 0;
        }
    """
    source = source.replace("registration.close()", f"registration.{operation}()")
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    assert selfhost.returncode != 0
    assert reference.returncode != 0
    for diagnostic in (selfhost.stderr, reference.stderr):
        assert "@realtime" in diagnostic
        assert operation in diagnostic or "managed" in diagnostic


def test_raw_c_atomic_name_is_not_a_realtime_certificate(
    semantic_btrcc: Path,
    tmp_path: Path,
) -> None:
    source = """
        extern uint atomic_load_explicit(Atomic<uint>* state, int order);
        @realtime static uint spoofedAtomicLoad(Atomic<uint>* state) {
            return atomic_load_explicit(state, 2);
        }
        int main() { return 0; }
    """
    selfhost, _ = compile_source(semantic_btrcc, tmp_path, source)
    reference, _ = compile_reference_source(tmp_path, source)
    assert selfhost.returncode != 0
    assert reference.returncode != 0
    for diagnostic in (selfhost.stderr, reference.stderr):
        assert "atomic_load_explicit" in diagnostic
        assert (
            "@realtime" in diagnostic
            or "automatically included C macro" in diagnostic
            or "cannot be redeclared as a function" in diagnostic
        )


@pytest.mark.parametrize("getter", ("invokePointer", "callbackContext", "gateState"))
def test_registration_never_exposes_racy_raw_parts_after_activation(
    semantic_btrcc: Path,
    tmp_path: Path,
    getter: str,
) -> None:
    source = f"""
        import Library.Interop.Callback;
        @realtime static void trampoline(void* raw) {{}}
        void destroy(void* raw) {{}}
        bool activate(CFunction<void, void*> callback, void* raw,
                Atomic<uint>* gate, void* activationContext) {{ return true; }}
        bool unregister(void* raw) {{ return true; }}
        int main() {{
            CallbackRegistration<CFunction<void, void*>> registration =
                new CallbackRegistration<CFunction<void, void*>>(
                    trampoline, null, destroy,
                    activate, null, unregister, null);
            registration.{getter}();
            return 0;
        }}
    """
    case = tmp_path / getter
    case.mkdir()
    selfhost, _ = compile_source(semantic_btrcc, case, source)
    reference, _ = compile_reference_source(case, source)
    assert selfhost.returncode != 0
    assert reference.returncode != 0
    assert getter in selfhost.stderr
    assert getter in reference.stderr


# glibc's shapes, which macOS's headers do not have: pthread_mutex_t is a union, and time.h declares
# nanosleep only under a POSIX feature-test macro (strict C11 defines none).
_GLIBC_STUB_HEADERS = {
    "pthread.h": (
        "#include <sched.h>\n#include <time.h>\n"
        "typedef unsigned long int pthread_t;\n"
        "typedef union { char __size[4]; int __align; } pthread_mutexattr_t;\n"
        "typedef union { struct { int __lock; unsigned int __count; } __data; char __size[40]; long int __align; }"
        " pthread_mutex_t;\n"
        "pthread_t pthread_self(void);\nint pthread_equal(pthread_t left, pthread_t right);\n"
        "int pthread_mutex_init(pthread_mutex_t *mutex, const pthread_mutexattr_t *attributes);\n"
        "int pthread_mutex_destroy(pthread_mutex_t *mutex);\n"
        "int pthread_mutex_lock(pthread_mutex_t *mutex);\nint pthread_mutex_unlock(pthread_mutex_t *mutex);\n"
    ),
    "sched.h": "int sched_yield(void);\n",
    "stdint.h": "typedef unsigned long long uint64_t;\n",
    "stdlib.h": (
        "#include <stddef.h>\n"
        "void *malloc(size_t size);\n"
        "void *calloc(size_t nmemb, size_t size);\n"
        "void free(void *ptr);\n"
    ),
    "string.h": (
        "#include <stddef.h>\n"
        "void *memset(void *s, int c, size_t n);\n"
        "void *memcpy(void *dst, const void *src, size_t n);\n"
    ),
    "time.h": (
        "#include <stddef.h>\ntypedef long int time_t;\nstruct timespec { time_t tv_sec; long int tv_nsec; };\n"
        "#if defined(_GNU_SOURCE) || (defined(_POSIX_C_SOURCE) && _POSIX_C_SOURCE >= 199309L)\n"
        "int nanosleep(const struct timespec *requested, struct timespec *remaining);\n#endif\n"
    ),
}

_GLIBC_PROGRAM = r"""
import Library.Interop.Callback;

class Context implements ICallbackContext {
    public bool unregister() { return true; }
    public bool close() { return true; }
}

int main() {
    var state = CallbackState(Context());
    state.finishActivation(false);
    return state.pollCompletion() == CALLBACK_CANCELLATION_COMPLETE ? 0 : 1;
}
"""


@pytest.mark.parametrize("frontend", ("reference", "selfhost"))
def test_registration_reads_glibc_headers_for_linux(request, tmp_path: Path, frontend: str) -> None:
    """The registration's operation guard compiles against glibc's headers, not only Apple's.

    A binding may import a native union only as an opaque pointee, so the mutex lives behind a pointer
    and is never selected as a symbol ("native union values require native-type lowering"), and the
    package defines _GNU_SOURCE ahead of every include so nanosleep is declared. A stub sysroot with
    exactly those two glibc properties stands in for a Linux one on any host.
    """
    sysroot = tmp_path / "sysroot"
    include = sysroot / "usr" / "include"
    include.mkdir(parents=True)
    for name, text in _GLIBC_STUB_HEADERS.items():
        guard = "STUB_" + name.replace(".", "_").upper()
        (include / name).write_text(f"#ifndef {guard}\n#define {guard}\n{text}#endif\n", encoding="utf-8")
    program = tmp_path / "GlibcRegistration.btrc"
    program.write_text(_GLIBC_PROGRAM, encoding="utf-8")
    generated = tmp_path / "GlibcRegistration.c"
    environment = {
        **os.environ,
        "BTRC_CACHE_DIR": str(tmp_path / "cache"),
        "BTRC_HOME": str(REPO / "src"),
        "BTRC_NATIVE_TARGET": "aarch64-unknown-linux-gnu",
        "BTRC_NATIVE_SYSROOT": str(sysroot),
    }
    flags = ["--strict-imports", "--target", "linux-aarch64", str(program)]
    if frontend == "reference":
        command = [sys.executable, "-m", "src.compiler.python.main", *flags, "--no-cache", "-o", str(generated)]
    else:
        command = [str(request.getfixturevalue("semantic_btrcc")), *flags]
    done = subprocess.run(command, cwd=REPO, env=environment, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert "native union" not in done.stderr and "nanosleep" not in done.stderr
    text = done.stdout if frontend == "selfhost" else generated.read_text(encoding="utf-8")
    assert text.index("#define _GNU_SOURCE 1") < text.index("#include")
