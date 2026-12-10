#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE 1
#endif

#import "AppKitTelemetry.h"

#import <AppKit/AppKit.h>
#import <Carbon/Carbon.h>
#import <CoreGraphics/CoreGraphics.h>
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <dispatch/dispatch.h>
#import <objc/runtime.h>

#include <arpa/inet.h>
#include <ctype.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/mach_vm.h>
#include <math.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "../../../../runtime/gpu/gpu_telemetry_bridge.h"

#if __has_feature(objc_arc)
#define BTRC_TEL_RETAIN(obj) (obj)
#define BTRC_TEL_RELEASE(obj) ((void)(obj))
#define BTRC_TEL_AUTORELEASE(obj) (obj)
static void* btrcTelHold(id object) {
	return object != nil ? (void*)CFBridgingRetain(object) : NULL;
}
#else
#define BTRC_TEL_RETAIN(obj) [(obj) retain]
#define BTRC_TEL_RELEASE(obj) do { if ((obj) != nil) { [(obj) release]; } } while (0)
#define BTRC_TEL_AUTORELEASE(obj) [(obj) autorelease]
static void* btrcTelHold(id object) {
	return object != nil ? (void*)[object retain] : NULL;
}
#endif

static void btrcTelUnhold(void* object) {
	if (object != NULL) {
		CFRelease((CFTypeRef)object);
	}
}

#define BTRC_TEL_RING_CAP 2048u
#define BTRC_TEL_MAX_HITCH_SAMPLES 16u
#define BTRC_TEL_MAX_STACK_FRAMES 24u
#define BTRC_TEL_WATCHDOG_POLL_NS 5000000ULL

struct BtrcTelemetryBuffer {
	char* data;
	size_t length;
};

/* ------------------------------------------------------------------ */
/* Monotonic clock & growable JSON writer                              */
/* ------------------------------------------------------------------ */

static uint64_t btrcTelNowNs(void) {
#if defined(CLOCK_MONOTONIC_RAW)
	struct timespec ts;
	if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts) == 0) {
		return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
	}
#endif
	static mach_timebase_info_data_t info = {0, 0};
	if (info.denom == 0) {
		mach_timebase_info(&info);
	}
	uint64_t ticks = mach_absolute_time();
	if (info.denom == 0) {
		return ticks;
	}
	return (ticks / info.denom) * info.numer + ((ticks % info.denom) * info.numer) / info.denom;
}

typedef struct BtrcJsonBuf {
	char* data;
	size_t len;
	size_t cap;
	bool failed;
} BtrcJsonBuf;

static void btrcJsonInit(BtrcJsonBuf* buf, size_t initialCap) {
	buf->cap = initialCap > 64u ? initialCap : 64u;
	buf->data = (char*)malloc(buf->cap);
	buf->len = 0u;
	buf->failed = (buf->data == NULL);
	if (buf->data != NULL) {
		buf->data[0] = '\0';
	}
}

static bool btrcJsonReserve(BtrcJsonBuf* buf, size_t extra) {
	if (buf->failed) {
		return false;
	}
	if (buf->len + extra + 1u <= buf->cap) {
		return true;
	}
	size_t nextCap = buf->cap;
	while (nextCap < buf->len + extra + 1u) {
		if (nextCap > ((size_t)1u << 28)) {
			buf->failed = true;
			return false;
		}
		nextCap *= 2u;
	}
	char* grown = (char*)realloc(buf->data, nextCap);
	if (grown == NULL) {
		buf->failed = true;
		return false;
	}
	buf->data = grown;
	buf->cap = nextCap;
	return true;
}

static void btrcJsonAppendRaw(BtrcJsonBuf* buf, const char* text, size_t count) {
	if (!btrcJsonReserve(buf, count)) {
		return;
	}
	memcpy(buf->data + buf->len, text, count);
	buf->len += count;
	buf->data[buf->len] = '\0';
}

static void btrcJsonAppendStr(BtrcJsonBuf* buf, const char* text) {
	if (text == NULL) {
		return;
	}
	btrcJsonAppendRaw(buf, text, strlen(text));
}

static void btrcJsonAppendFmt(BtrcJsonBuf* buf, const char* fmt, ...) {
	va_list args;
	va_start(args, fmt);
	va_list copy;
	va_copy(copy, args);
	int needed = vsnprintf(NULL, 0, fmt, args);
	va_end(args);
	if (needed < 0) {
		va_end(copy);
		buf->failed = true;
		return;
	}
	if (!btrcJsonReserve(buf, (size_t)needed)) {
		va_end(copy);
		return;
	}
	vsnprintf(buf->data + buf->len, (size_t)needed + 1u, fmt, copy);
	va_end(copy);
	buf->len += (size_t)needed;
}

static void btrcJsonAppendEscaped(BtrcJsonBuf* buf, const char* text) {
	btrcJsonAppendRaw(buf, "\"", 1u);
	if (text != NULL) {
		for (const unsigned char* p = (const unsigned char*)text; *p != '\0'; p++) {
			unsigned char c = *p;
			if (c == '"') {
				btrcJsonAppendRaw(buf, "\\\"", 2u);
			} else if (c == '\\') {
				btrcJsonAppendRaw(buf, "\\\\", 2u);
			} else if (c == '\b') {
				btrcJsonAppendRaw(buf, "\\b", 2u);
			} else if (c == '\f') {
				btrcJsonAppendRaw(buf, "\\f", 2u);
			} else if (c == '\n') {
				btrcJsonAppendRaw(buf, "\\n", 2u);
			} else if (c == '\r') {
				btrcJsonAppendRaw(buf, "\\r", 2u);
			} else if (c == '\t') {
				btrcJsonAppendRaw(buf, "\\t", 2u);
			} else if (c < 0x20u) {
				btrcJsonAppendFmt(buf, "\\u%04x", (unsigned int)c);
			} else {
				char ch = (char)c;
				btrcJsonAppendRaw(buf, &ch, 1u);
			}
		}
	}
	btrcJsonAppendRaw(buf, "\"", 1u);
}

static void btrcJsonAppendDouble(BtrcJsonBuf* buf, double value) {
	if (!isfinite(value)) {
		value = 0.0;
	}
	btrcJsonAppendFmt(buf, "%.4f", value);
}

static BtrcTelemetryBuffer* btrcJsonIntoBuffer(BtrcJsonBuf* buf) {
	if (buf->failed || buf->data == NULL) {
		free(buf->data);
		buf->data = NULL;
		return NULL;
	}
	BtrcTelemetryBuffer* out = (BtrcTelemetryBuffer*)malloc(sizeof(BtrcTelemetryBuffer));
	if (out == NULL) {
		free(buf->data);
		buf->data = NULL;
		return NULL;
	}
	out->data = buf->data;
	out->length = buf->len;
	buf->data = NULL;
	buf->len = 0u;
	buf->cap = 0u;
	return out;
}

const char* btrcTelemetryBufferText(const BtrcTelemetryBuffer* buffer) {
	return (buffer != NULL && buffer->data != NULL) ? buffer->data : "";
}

void btrcTelemetryBufferRelease(BtrcTelemetryBuffer* buffer) {
	if (buffer == NULL) {
		return;
	}
	free(buffer->data);
	free(buffer);
}

/* ------------------------------------------------------------------ */
/* Shared Metal telemetry hook table (discovered via ObjC bridge)      */
/* ------------------------------------------------------------------ */

typedef struct BtrcMetalTelemetryHooks {
	const atomic_int* active;
	void (*recordNextDrawable)(uint64_t waitNs, int retried);
	void (*recordPresent)(double presentedTimeSec);
	void (*recordGpuExec)(double gpuExecMs, int hadError);
	void (*recordAllocatedBytes)(uint64_t bytes);
} BtrcMetalTelemetryHooks;

typedef struct BtrcHitchSample {
	double timestampMs;
	double durationMs;
	size_t frameCount;
	char frames[BTRC_TEL_MAX_STACK_FRAMES][160];
} BtrcHitchSample;

typedef struct BtrcTelemetryState {
	pthread_mutex_t lock;
	pthread_cond_t stopCond;
	pthread_cond_t sampleDoneCond;
	pthread_t watchdogThread;
	bool threadRunning;
	bool stopRequested;
	bool pingNowRequested;
	int hitchSamplesInFlight;
	atomic_int active;
	uint64_t startNs;

	/* Watchdog ping/ack state (protected by lock for buckets, atomics for ping) */
	thread_port_t mainMachThread;
	atomic_uint_fast64_t pingSeq;
	atomic_uint_fast64_t pingSentNs;
	atomic_int pingInFlight;
	atomic_int hitchSampled;

	/* Pre-captured frozen main-thread PCs taken at >= 50 ms so 100-135 ms freezes
	 * still retain the frozen stack if the main thread unfreezes before the next poll. */
	uint64_t earlySampleSeq;
	uint64_t earlySamplePcs[BTRC_TEL_MAX_STACK_FRAMES];
	size_t earlySampleCount;

	uint64_t hitches16Ms;
	uint64_t hitches33Ms;
	uint64_t hitches100Ms;
	uint64_t hitches500Ms;
	double maxHitchMs;
	BtrcHitchSample hitchSamples[BTRC_TEL_MAX_HITCH_SAMPLES];
	size_t hitchSampleCount;
	size_t hitchSampleWrite;

	/* Metal frame pacing & GPU execution ring buffers */
	double presentIntervalsMs[BTRC_TEL_RING_CAP];
	size_t presentCount;
	size_t presentWrite;
	double lastPresentedSec;
	uint64_t frameCount;
	uint64_t droppedVsyncs;

	double gpuExecMs[BTRC_TEL_RING_CAP];
	size_t gpuExecCount;
	size_t gpuExecWrite;
	uint64_t gpuErrorCount;

	double nextDrawableWaitMs[BTRC_TEL_RING_CAP];
	size_t nextDrawableWaitCount;
	size_t nextDrawableWaitWrite;
	uint64_t nextDrawableWaitMaxNs;
	uint64_t drawableRetries;
	atomic_uint_fast64_t gpuAllocatedBytes;
	atomic_uint_fast64_t inputEventsReceived;
	double displayRefreshHz;

	/* Passive input counter monitor (only active while telemetry runs) */
	void* inputMonitorToken;
} BtrcTelemetryState;

static BtrcTelemetryState gTel = {
	.lock = PTHREAD_MUTEX_INITIALIZER,
	.stopCond = PTHREAD_COND_INITIALIZER,
	.sampleDoneCond = PTHREAD_COND_INITIALIZER,
	.threadRunning = false,
	.stopRequested = false,
	.pingNowRequested = false,
	.hitchSamplesInFlight = 0,
	.active = 0,
	.startNs = 0ULL,
	.mainMachThread = MACH_PORT_NULL,
	.pingSeq = 0ULL,
	.pingSentNs = 0ULL,
	.pingInFlight = 0,
	.hitchSampled = 0,
	.earlySampleSeq = 0ULL,
	.earlySampleCount = 0u,
	.displayRefreshHz = 60.0,
	.inputMonitorToken = NULL,
};

static double btrcTelQueryDisplayRefreshHz(void) {
	double bestHz = 0.0;
	if ([NSThread isMainThread]) {
		@autoreleasepool {
			NSScreen* screen = nil;
			NSWindow* keyWin = [NSApp keyWindow];
			if (keyWin != nil && keyWin.screen != nil) {
				screen = keyWin.screen;
			}
			if (screen == nil) {
				for (NSWindow* win in [NSApp windows]) {
					if (win.screen != nil && win.contentView != nil) {
						screen = win.screen;
						break;
					}
				}
			}
			if (screen == nil) {
				screen = [NSScreen mainScreen];
			}
			if (screen != nil) {
				if (@available(macOS 12.0, *)) {
					NSInteger fps = [screen maximumFramesPerSecond];
					if (fps > 0) {
						bestHz = (double)fps;
					}
				}
				if (bestHz <= 0.0) {
					NSNumber* num = screen.deviceDescription[@"NSScreenNumber"];
					if (num != nil) {
						CGDirectDisplayID did = (CGDirectDisplayID)[num unsignedIntValue];
						CGDisplayModeRef mode = CGDisplayCopyDisplayMode(did);
						if (mode != NULL) {
							double hz = CGDisplayModeGetRefreshRate(mode);
							CGDisplayModeRelease(mode);
							if (hz > 0.0) {
								bestHz = hz;
							}
						}
					}
				}
			}
		}
	}
	if (bestHz <= 0.0) {
		CGDirectDisplayID mainDid = CGMainDisplayID();
		CGDisplayModeRef mode = CGDisplayCopyDisplayMode(mainDid);
		if (mode != NULL) {
			double hz = CGDisplayModeGetRefreshRate(mode);
			CGDisplayModeRelease(mode);
			if (hz > 0.0) {
				bestHz = hz;
			}
		}
	}
	return bestHz > 0.0 ? bestHz : 60.0;
}

static void btrcTelMetalRecordNextDrawable(uint64_t waitNs, int retried) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	pthread_mutex_lock(&gTel.lock);
	double waitMs = (double)waitNs / 1e6;
	if (isfinite(waitMs) && waitMs >= 0.0) {
		gTel.nextDrawableWaitMs[gTel.nextDrawableWaitWrite] = waitMs;
		gTel.nextDrawableWaitWrite = (gTel.nextDrawableWaitWrite + 1u) % BTRC_TEL_RING_CAP;
		if (gTel.nextDrawableWaitCount < BTRC_TEL_RING_CAP) {
			gTel.nextDrawableWaitCount++;
		}
	}
	if (waitNs > gTel.nextDrawableWaitMaxNs) {
		gTel.nextDrawableWaitMaxNs = waitNs;
	}
	if (retried != 0) {
		gTel.drawableRetries++;
	}
	pthread_mutex_unlock(&gTel.lock);
}

static void btrcTelRecordGpuPresentInternal(double tSec, double explicitIntervalMs) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	pthread_mutex_lock(&gTel.lock);
	gTel.frameCount++;
	double intervalMs = explicitIntervalMs;
	if (intervalMs < 0.0 && gTel.lastPresentedSec > 0.0 && tSec >= gTel.lastPresentedSec) {
		intervalMs = (tSec - gTel.lastPresentedSec) * 1000.0;
	}
	if (isfinite(intervalMs) && intervalMs >= 0.0 && intervalMs < 60000.0) {
		gTel.presentIntervalsMs[gTel.presentWrite] = intervalMs;
		gTel.presentWrite = (gTel.presentWrite + 1u) % BTRC_TEL_RING_CAP;
		if (gTel.presentCount < BTRC_TEL_RING_CAP) {
			gTel.presentCount++;
		}
		double hz = gTel.displayRefreshHz > 0.0 ? gTel.displayRefreshHz : 60.0;
		double vsyncBudgetMs = (1000.0 / hz) + 1.0;
		if (intervalMs > vsyncBudgetMs) {
			gTel.droppedVsyncs++;
		}
	}
	gTel.lastPresentedSec = tSec;
	pthread_mutex_unlock(&gTel.lock);
}

static void btrcTelMetalRecordPresent(double presentedTimeSec) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	double tSec = presentedTimeSec > 0.0 ? presentedTimeSec : ((double)btrcTelNowNs() / 1e9);
	btrcTelRecordGpuPresentInternal(tSec, -1.0);
}

static void btrcTelMetalRecordGpuExec(double gpuExecMs, int hadError) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	pthread_mutex_lock(&gTel.lock);
	if (hadError != 0) {
		gTel.gpuErrorCount++;
	}
	if (isfinite(gpuExecMs) && gpuExecMs >= 0.0) {
		gTel.gpuExecMs[gTel.gpuExecWrite] = gpuExecMs;
		gTel.gpuExecWrite = (gTel.gpuExecWrite + 1u) % BTRC_TEL_RING_CAP;
		if (gTel.gpuExecCount < BTRC_TEL_RING_CAP) {
			gTel.gpuExecCount++;
		}
	}
	pthread_mutex_unlock(&gTel.lock);
}

static void btrcTelMetalRecordAllocatedBytes(uint64_t bytes) {
	atomic_store_explicit(&gTel.gpuAllocatedBytes, bytes, memory_order_relaxed);
}

static const BtrcMetalTelemetryHooks kBtrcMetalTelemetryHooks = {
	.active = &gTel.active,
	.recordNextDrawable = btrcTelMetalRecordNextDrawable,
	.recordPresent = btrcTelMetalRecordPresent,
	.recordGpuExec = btrcTelMetalRecordGpuExec,
	.recordAllocatedBytes = btrcTelMetalRecordAllocatedBytes,
};

static void btrcTelGpuBridgeAcquire(uint64_t waitNs, bool retried) {
	btrcTelMetalRecordNextDrawable(waitNs, retried ? 1 : 0);
}

static void btrcTelGpuBridgePresent(uint64_t presentTimestampNs, uint64_t intervalNs) {
	double tSec = presentTimestampNs > 0ULL ? ((double)presentTimestampNs / 1e9) : ((double)btrcTelNowNs() / 1e9);
	double explicitIntervalMs = intervalNs > 0ULL ? ((double)intervalNs / 1e6) : -1.0;
	btrcTelRecordGpuPresentInternal(tSec, explicitIntervalMs);
}

static void btrcTelGpuBridgeExecution(uint64_t gpuExecNs, bool hadError) {
	btrcTelMetalRecordGpuExec((double)gpuExecNs / 1e6, hadError ? 1 : 0);
}

static void btrcTelGpuBridgeError(int32_t errorCode) {
	(void)errorCode;
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	pthread_mutex_lock(&gTel.lock);
	gTel.gpuErrorCount++;
	pthread_mutex_unlock(&gTel.lock);
}

static void btrcTelGpuBridgeMemory(uint64_t allocatedBytes) {
	btrcTelMetalRecordAllocatedBytes(allocatedBytes);
}

static const BtrcGpuTelemetryHooks kAppKitGpuTelemetryHooks = {
	.record_acquire = btrcTelGpuBridgeAcquire,
	.record_present = btrcTelGpuBridgePresent,
	.record_execution = btrcTelGpuBridgeExecution,
	.record_error = btrcTelGpuBridgeError,
	.record_memory = btrcTelGpuBridgeMemory,
};

@interface BtrcTelemetryMetalBridge : NSObject
+ (NSValue*)btrcMetalHookTableValue;
@end

@implementation BtrcTelemetryMetalBridge
+ (NSValue*)btrcMetalHookTableValue {
	return [NSValue valueWithPointer:&kBtrcMetalTelemetryHooks];
}
@end

/* ------------------------------------------------------------------ */
/* Main-thread stack sampler (Mach suspend -> frame walk -> resume)    */
/* ------------------------------------------------------------------ */

static uint64_t btrcTelStripPtrAuth(uint64_t addr) {
#if defined(__arm64__) || defined(__aarch64__)
	/* Strip arm64e PAC signature bits if present while keeping canonical VA. */
	if ((addr >> 48) != 0ULL) {
		return addr & 0x00007FFFFFFFFFFFULL;
	}
#endif
	return addr;
}

static size_t btrcTelSampleThreadPcs(thread_port_t thread, uint64_t* pcs, size_t maxFrames) {
	if (thread == MACH_PORT_NULL || pcs == NULL || maxFrames == 0u) {
		return 0u;
	}
	if (thread_suspend(thread) != KERN_SUCCESS) {
		return 0u;
	}
	size_t count = 0u;
	uint64_t pc = 0ULL;
	uint64_t fp = 0ULL;
	uint64_t lr = 0ULL;
	bool haveState = false;

#if defined(__arm64__) || defined(__aarch64__)
	arm_thread_state64_t state;
	mach_msg_type_number_t stateCount = ARM_THREAD_STATE64_COUNT;
	if (thread_get_state(thread, ARM_THREAD_STATE64, (thread_state_t)&state, &stateCount) == KERN_SUCCESS) {
		pc = btrcTelStripPtrAuth((uint64_t)arm_thread_state64_get_pc(state));
		fp = btrcTelStripPtrAuth((uint64_t)arm_thread_state64_get_fp(state));
		lr = btrcTelStripPtrAuth((uint64_t)arm_thread_state64_get_lr(state));
		haveState = true;
	}
#elif defined(__x86_64__)
	x86_thread_state64_t state;
	mach_msg_type_number_t stateCount = x86_THREAD_STATE64_COUNT;
	if (thread_get_state(thread, x86_THREAD_STATE64, (thread_state_t)&state, &stateCount) == KERN_SUCCESS) {
		pc = (uint64_t)state.__rip;
		fp = (uint64_t)state.__rbp;
		haveState = true;
	}
#endif

	if (haveState) {
		if (pc != 0ULL && count < maxFrames) {
			pcs[count++] = pc;
		}
		if (lr != 0ULL && lr != pc && count < maxFrames) {
			pcs[count++] = lr;
		}
		uint64_t curFp = fp;
		while (count < maxFrames && curFp != 0ULL && (curFp & 7ULL) == 0ULL) {
			uint64_t framePair[2] = {0ULL, 0ULL};
			mach_vm_size_t outSize = 0u;
			kern_return_t kr = mach_vm_read_overwrite(
				mach_task_self(),
				(mach_vm_address_t)curFp,
				(mach_vm_size_t)sizeof(framePair),
				(mach_vm_address_t)framePair,
				&outSize
			);
			if (kr != KERN_SUCCESS || outSize != sizeof(framePair)) {
				break;
			}
			uint64_t nextFp = btrcTelStripPtrAuth(framePair[0]);
			uint64_t retAddr = btrcTelStripPtrAuth(framePair[1]);
			if (retAddr == 0ULL) {
				break;
			}
			if (count == 0u || pcs[count - 1u] != retAddr) {
				pcs[count++] = retAddr;
			}
			if (nextFp <= curFp || (nextFp - curFp) > (8ULL * 1024ULL * 1024ULL)) {
				break;
			}
			curFp = nextFp;
		}
	}

	thread_resume(thread);
	return count;
}

static size_t btrcTelCaptureSelfPcs(uint64_t* pcs, size_t maxFrames) {
	if (pcs == NULL || maxFrames == 0u) {
		return 0u;
	}
	size_t limit = maxFrames < BTRC_TEL_MAX_STACK_FRAMES ? maxFrames : BTRC_TEL_MAX_STACK_FRAMES;
	size_t count = 0u;
	@autoreleasepool {
		NSArray<NSNumber*>* addrs = [NSThread callStackReturnAddresses];
		for (NSNumber* num in addrs) {
			if (count >= limit) {
				break;
			}
			uint64_t pc = btrcTelStripPtrAuth((uint64_t)[num unsignedLongLongValue]);
			if (pc != 0ULL) {
				pcs[count++] = pc;
			}
		}
	}
	if (count == 0u) {
		uint64_t ret = btrcTelStripPtrAuth((uint64_t)(uintptr_t)__builtin_return_address(0));
		if (ret != 0ULL) {
			pcs[count++] = ret;
		}
	}
	return count;
}

static void btrcTelCaptureEarlyPcs(uint64_t seq) {
	thread_port_t target = MACH_PORT_NULL;
	pthread_mutex_lock(&gTel.lock);
	if (gTel.earlySampleSeq == seq) {
		pthread_mutex_unlock(&gTel.lock);
		return;
	}
	target = gTel.mainMachThread;
	pthread_mutex_unlock(&gTel.lock);

	uint64_t pcs[BTRC_TEL_MAX_STACK_FRAMES];
	size_t n = btrcTelSampleThreadPcs(target, pcs, BTRC_TEL_MAX_STACK_FRAMES);
	if (n == 0u) {
		return;
	}

	pthread_mutex_lock(&gTel.lock);
	if (atomic_load_explicit(&gTel.pingSeq, memory_order_acquire) == seq) {
		gTel.earlySampleSeq = seq;
		gTel.earlySampleCount = n;
		memcpy(gTel.earlySamplePcs, pcs, n * sizeof(uint64_t));
	}
	pthread_mutex_unlock(&gTel.lock);
}

static void btrcTelCaptureHitchSample(double durationMs, uint64_t expectedSeq, bool onMainThread) {
	thread_port_t target = MACH_PORT_NULL;
	uint64_t startNs = 0ULL;
	uint64_t earlyPcs[BTRC_TEL_MAX_STACK_FRAMES];
	size_t earlyCount = 0u;

	pthread_mutex_lock(&gTel.lock);
	/* Claim hitchSampled and bump hitchSamplesInFlight atomically under gTel.lock
	 * so btrcTelemetrySnapshotJson can never observe hitchSampled == 1 with
	 * hitchSamplesInFlight == 0 before the sample is committed. */
	if (atomic_exchange_explicit(&gTel.hitchSampled, 1, memory_order_acq_rel) != 0) {
		pthread_mutex_unlock(&gTel.lock);
		return;
	}
	gTel.hitchSamplesInFlight++;
	target = gTel.mainMachThread;
	startNs = gTel.startNs;
	if (expectedSeq != 0ULL && gTel.earlySampleSeq == expectedSeq && gTel.earlySampleCount > 0u) {
		earlyCount = gTel.earlySampleCount;
		memcpy(earlyPcs, gTel.earlySamplePcs, earlyCount * sizeof(uint64_t));
	}
	pthread_mutex_unlock(&gTel.lock);

	uint64_t pcs[BTRC_TEL_MAX_STACK_FRAMES];
	size_t n = 0u;
	if (!onMainThread) {
		n = btrcTelSampleThreadPcs(target, pcs, BTRC_TEL_MAX_STACK_FRAMES);
	}
	if (n == 0u && earlyCount > 0u) {
		n = earlyCount;
		memcpy(pcs, earlyPcs, n * sizeof(uint64_t));
	}
	if (n == 0u) {
		n = btrcTelCaptureSelfPcs(pcs, BTRC_TEL_MAX_STACK_FRAMES);
	}

	BtrcHitchSample sample;
	memset(&sample, 0, sizeof(sample));
	uint64_t nowNs = btrcTelNowNs();
	sample.timestampMs = nowNs >= startNs ? (double)(nowNs - startNs) / 1e6 : 0.0;
	sample.durationMs = durationMs;
	sample.frameCount = n;

	/* Symbolicate AFTER thread_resume so dyld locks can never deadlock. */
	for (size_t i = 0u; i < n; i++) {
		Dl_info info;
		memset(&info, 0, sizeof(info));
		if (dladdr((const void*)(uintptr_t)pcs[i], &info) != 0) {
			const char* sym = info.dli_sname != NULL ? info.dli_sname : "<unknown>";
			const char* img = info.dli_fname != NULL ? strrchr(info.dli_fname, '/') : NULL;
			const char* mod = img != NULL ? (img + 1) : (info.dli_fname != NULL ? info.dli_fname : "?");
			uintptr_t symAddr = (uintptr_t)info.dli_saddr;
			uintptr_t offset = (symAddr != 0u && pcs[i] >= symAddr) ? (uintptr_t)(pcs[i] - symAddr) : 0u;
			snprintf(
				sample.frames[i],
				sizeof(sample.frames[i]),
				"%s + 0x%lx (%s)",
				sym,
				(unsigned long)offset,
				mod
			);
		} else {
			snprintf(sample.frames[i], sizeof(sample.frames[i]), "0x%llx", (unsigned long long)pcs[i]);
		}
	}

	pthread_mutex_lock(&gTel.lock);
	if (gTel.startNs == startNs) {
		gTel.hitchSamples[gTel.hitchSampleWrite] = sample;
		gTel.hitchSampleWrite = (gTel.hitchSampleWrite + 1u) % BTRC_TEL_MAX_HITCH_SAMPLES;
		if (gTel.hitchSampleCount < BTRC_TEL_MAX_HITCH_SAMPLES) {
			gTel.hitchSampleCount++;
		}
	}
	gTel.hitchSamplesInFlight--;
	if (gTel.hitchSamplesInFlight == 0) {
		pthread_cond_broadcast(&gTel.sampleDoneCond);
	}
	pthread_mutex_unlock(&gTel.lock);
}

static void btrcTelRecordCompletedHitchLocked(double delayMs) {
	if (!isfinite(delayMs) || delayMs < 0.0) {
		return;
	}
	if (delayMs > gTel.maxHitchMs) {
		gTel.maxHitchMs = delayMs;
	}
	if (delayMs >= 16.67) {
		gTel.hitches16Ms++;
	}
	if (delayMs >= 33.33) {
		gTel.hitches33Ms++;
	}
	if (delayMs >= 100.0) {
		gTel.hitches100Ms++;
	}
	if (delayMs >= 500.0) {
		gTel.hitches500Ms++;
	}
}

static void* btrcTelWatchdogMain(void* unused) {
	(void)unused;
	while (true) {
		struct timespec ts;
		clock_gettime(CLOCK_REALTIME, &ts);
		ts.tv_nsec += (long)BTRC_TEL_WATCHDOG_POLL_NS;
		if (ts.tv_nsec >= 1000000000L) {
			ts.tv_sec += 1;
			ts.tv_nsec -= 1000000000L;
		}

		pthread_mutex_lock(&gTel.lock);
		if (!gTel.stopRequested && !gTel.pingNowRequested) {
			pthread_cond_timedwait(&gTel.stopCond, &gTel.lock, &ts);
		}
		bool shouldStop = gTel.stopRequested;
		gTel.pingNowRequested = false;
		pthread_mutex_unlock(&gTel.lock);
		if (shouldStop) {
			break;
		}

		uint64_t nowNs = btrcTelNowNs();
		int inFlight = atomic_load_explicit(&gTel.pingInFlight, memory_order_acquire);
		if (inFlight == 0) {
			uint64_t seq = atomic_fetch_add_explicit(&gTel.pingSeq, 1ULL, memory_order_relaxed) + 1ULL;
			atomic_store_explicit(&gTel.pingSentNs, nowNs, memory_order_release);
			atomic_store_explicit(&gTel.hitchSampled, 0, memory_order_relaxed);
			atomic_store_explicit(&gTel.pingInFlight, 1, memory_order_release);

			dispatch_async(dispatch_get_main_queue(), ^{
				if (atomic_load_explicit(&gTel.active, memory_order_acquire) == 0) {
					atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
					return;
				}
				uint64_t curSeq = atomic_load_explicit(&gTel.pingSeq, memory_order_acquire);
				if (curSeq != seq) {
					return;
				}
				uint64_t ackNs = btrcTelNowNs();
				uint64_t sentNs = atomic_load_explicit(&gTel.pingSentNs, memory_order_acquire);
				double delayMs = ackNs >= sentNs ? (double)(ackNs - sentNs) / 1e6 : 0.0;
				pthread_mutex_lock(&gTel.lock);
				btrcTelRecordCompletedHitchLocked(delayMs);
				pthread_mutex_unlock(&gTel.lock);
				if (delayMs >= 100.0 && atomic_load_explicit(&gTel.hitchSampled, memory_order_acquire) == 0) {
					btrcTelCaptureHitchSample(delayMs, seq, true);
				}
				atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
			});
		} else {
			uint64_t curSeq = atomic_load_explicit(&gTel.pingSeq, memory_order_acquire);
			uint64_t sentNs = atomic_load_explicit(&gTel.pingSentNs, memory_order_acquire);
			double elapsedMs = nowNs >= sentNs ? (double)(nowNs - sentNs) / 1e6 : 0.0;
			pthread_mutex_lock(&gTel.lock);
			if (elapsedMs > gTel.maxHitchMs) {
				gTel.maxHitchMs = elapsedMs;
			}
			pthread_mutex_unlock(&gTel.lock);

			if (elapsedMs >= 50.0 && elapsedMs < 100.0) {
				btrcTelCaptureEarlyPcs(curSeq);
			}
			if (elapsedMs >= 100.0 && atomic_load_explicit(&gTel.hitchSampled, memory_order_acquire) == 0) {
				btrcTelCaptureHitchSample(elapsedMs, curSeq, false);
			}
		}
	}
	return NULL;
}

static void btrcTelInstallInputCounterOnMain(void) {
	if (![NSThread isMainThread]) {
		return;
	}
	if (gTel.inputMonitorToken != NULL) {
		return;
	}
	NSEventMask mask = NSEventMaskMouseMoved | NSEventMaskLeftMouseDown | NSEventMaskLeftMouseUp |
		NSEventMaskLeftMouseDragged | NSEventMaskRightMouseDown | NSEventMaskRightMouseUp |
		NSEventMaskRightMouseDragged | NSEventMaskOtherMouseDown | NSEventMaskOtherMouseUp |
		NSEventMaskOtherMouseDragged | NSEventMaskScrollWheel | NSEventMaskMagnify |
		NSEventMaskGesture | NSEventMaskKeyDown | NSEventMaskKeyUp;
	id token = [NSEvent addLocalMonitorForEventsMatchingMask:mask handler:^NSEvent*(NSEvent* event) {
		atomic_fetch_add_explicit(&gTel.inputEventsReceived, 1ULL, memory_order_relaxed);
		return event;
	}];
	gTel.inputMonitorToken = btrcTelHold(token);
}

static void btrcTelRemoveInputCounterOnMain(void) {
	if (![NSThread isMainThread]) {
		return;
	}
	if (gTel.inputMonitorToken != NULL) {
		id token = (__bridge id)gTel.inputMonitorToken;
		[NSEvent removeMonitor:token];
		btrcTelUnhold(gTel.inputMonitorToken);
		gTel.inputMonitorToken = NULL;
	}
}

bool btrcTelemetryStart(void) {
	/* Keep BtrcTelemetryMetalBridge live even under -dead_strip. */
	(void)[BtrcTelemetryMetalBridge btrcMetalHookTableValue];

	pthread_mutex_lock(&gTel.lock);
	if (gTel.threadRunning) {
		pthread_mutex_unlock(&gTel.lock);
		return true;
	}
	gTel.startNs = btrcTelNowNs();
	gTel.stopRequested = false;
	gTel.displayRefreshHz = btrcTelQueryDisplayRefreshHz();

	thread_port_t mainThread = MACH_PORT_NULL;
	if ([NSThread isMainThread]) {
		mainThread = mach_thread_self();
		btrcTelInstallInputCounterOnMain();
	}
	gTel.mainMachThread = mainThread;
	atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
	atomic_store_explicit(&gTel.hitchSampled, 0, memory_order_release);
	atomic_store_explicit(&gTel.active, 1, memory_order_release);

	int err = pthread_create(&gTel.watchdogThread, NULL, btrcTelWatchdogMain, NULL);
	if (err != 0) {
		atomic_store_explicit(&gTel.active, 0, memory_order_release);
		if (gTel.mainMachThread != MACH_PORT_NULL) {
			mach_port_deallocate(mach_task_self(), gTel.mainMachThread);
			gTel.mainMachThread = MACH_PORT_NULL;
		}
		pthread_mutex_unlock(&gTel.lock);
		return false;
	}
	gTel.threadRunning = true;
	btrcGpuTelemetryRegister(&kAppKitGpuTelemetryHooks);
	pthread_mutex_unlock(&gTel.lock);

	if (mainThread == MACH_PORT_NULL) {
		dispatch_async(dispatch_get_main_queue(), ^{
			thread_port_t captured = mach_thread_self();
			pthread_mutex_lock(&gTel.lock);
			if (gTel.threadRunning && gTel.mainMachThread == MACH_PORT_NULL) {
				gTel.mainMachThread = captured;
				gTel.displayRefreshHz = btrcTelQueryDisplayRefreshHz();
				btrcTelInstallInputCounterOnMain();
			} else {
				mach_port_deallocate(mach_task_self(), captured);
			}
			pthread_mutex_unlock(&gTel.lock);
		});
	}
	return true;
}

void btrcTelemetryStop(void) {
	pthread_mutex_lock(&gTel.lock);
	if (!gTel.threadRunning) {
		pthread_mutex_unlock(&gTel.lock);
		return;
	}
	btrcGpuTelemetryClear();
	atomic_store_explicit(&gTel.active, 0, memory_order_release);
	gTel.stopRequested = true;
	pthread_cond_broadcast(&gTel.stopCond);
	pthread_t tid = gTel.watchdogThread;
	gTel.threadRunning = false;
	pthread_mutex_unlock(&gTel.lock);

	pthread_join(tid, NULL);

	pthread_mutex_lock(&gTel.lock);
	if (gTel.mainMachThread != MACH_PORT_NULL) {
		mach_port_deallocate(mach_task_self(), gTel.mainMachThread);
		gTel.mainMachThread = MACH_PORT_NULL;
	}
	atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
	pthread_mutex_unlock(&gTel.lock);

	btrcTelRemoveInputCounterOnMain();
}

bool btrcTelemetryIsRunning(void) {
	return atomic_load_explicit(&gTel.active, memory_order_acquire) != 0;
}

void btrcTelemetryReset(void) {
	pthread_mutex_lock(&gTel.lock);
	gTel.startNs = btrcTelNowNs();
	gTel.hitches16Ms = 0ULL;
	gTel.hitches33Ms = 0ULL;
	gTel.hitches100Ms = 0ULL;
	gTel.hitches500Ms = 0ULL;
	gTel.maxHitchMs = 0.0;
	gTel.hitchSampleCount = 0u;
	gTel.hitchSampleWrite = 0u;
	gTel.earlySampleSeq = 0ULL;
	gTel.earlySampleCount = 0u;
	gTel.presentCount = 0u;
	gTel.presentWrite = 0u;
	gTel.lastPresentedSec = 0.0;
	gTel.frameCount = 0ULL;
	gTel.droppedVsyncs = 0ULL;
	gTel.gpuExecCount = 0u;
	gTel.gpuExecWrite = 0u;
	gTel.gpuErrorCount = 0ULL;
	gTel.nextDrawableWaitCount = 0u;
	gTel.nextDrawableWaitWrite = 0u;
	gTel.nextDrawableWaitMaxNs = 0ULL;
	gTel.drawableRetries = 0ULL;
	atomic_store_explicit(&gTel.inputEventsReceived, 0ULL, memory_order_relaxed);
	atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
	atomic_fetch_add_explicit(&gTel.pingSeq, 1ULL, memory_order_acq_rel);
	atomic_store_explicit(&gTel.hitchSampled, 0, memory_order_relaxed);
	gTel.displayRefreshHz = btrcTelQueryDisplayRefreshHz();
	gTel.pingNowRequested = true;
	pthread_cond_signal(&gTel.stopCond);
	pthread_mutex_unlock(&gTel.lock);
}

void btrcTelemetryRecordInputEvent(uint64_t count) {
	if (count == 0ULL) {
		return;
	}
	atomic_fetch_add_explicit(&gTel.inputEventsReceived, count, memory_order_relaxed);
}

void btrcTelemetryUpdateDisplayRefresh(double hz) {
	if (!isfinite(hz) || hz <= 0.0) {
		return;
	}
	pthread_mutex_lock(&gTel.lock);
	gTel.displayRefreshHz = hz;
	pthread_mutex_unlock(&gTel.lock);
}

static int btrcTelCompareDouble(const void* a, const void* b) {
	double da = *(const double*)a;
	double db = *(const double*)b;
	if (da < db) {
		return -1;
	}
	if (da > db) {
		return 1;
	}
	return 0;
}

static double btrcTelPercentile(const double* sorted, size_t n, double q) {
	if (n == 0u) {
		return 0.0;
	}
	if (q <= 0.0) {
		return sorted[0];
	}
	if (q >= 1.0) {
		return sorted[n - 1u];
	}
	double pos = ceil((double)n * q) - 1.0;
	size_t idx = pos < 0.0 ? 0u : (size_t)pos;
	if (idx >= n) {
		idx = n - 1u;
	}
	return sorted[idx];
}

static double btrcTelLowTailFps(const double* sorted, size_t n, double tailFraction) {
	if (n == 0u) {
		return 0.0;
	}
	size_t tailCount = (size_t)ceil((double)n * tailFraction);
	if (tailCount < 1u) {
		tailCount = 1u;
	}
	if (tailCount > n) {
		tailCount = n;
	}
	double sum = 0.0;
	for (size_t i = n - tailCount; i < n; i++) {
		sum += sorted[i];
	}
	double meanMs = sum / (double)tailCount;
	return meanMs > 1e-6 ? (1000.0 / meanMs) : 0.0;
}

static void btrcTelQueryVmAndCpu(
	double* outPhysMb,
	double* outInternalMb,
	double* outCompressedMb,
	double* outCpuUserMs,
	double* outCpuSysMs
) {
	*outPhysMb = 0.0;
	*outInternalMb = 0.0;
	*outCompressedMb = 0.0;
	*outCpuUserMs = 0.0;
	*outCpuSysMs = 0.0;

	task_vm_info_data_t vmInfo;
	mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
	memset(&vmInfo, 0, sizeof(vmInfo));
	if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vmInfo, &count) == KERN_SUCCESS) {
		*outPhysMb = (double)vmInfo.phys_footprint / (1024.0 * 1024.0);
		*outInternalMb = (double)vmInfo.internal / (1024.0 * 1024.0);
		*outCompressedMb = (double)vmInfo.compressed / (1024.0 * 1024.0);
	}

	struct rusage usage;
	memset(&usage, 0, sizeof(usage));
	if (getrusage(RUSAGE_SELF, &usage) == 0) {
		*outCpuUserMs = (double)usage.ru_utime.tv_sec * 1000.0 + (double)usage.ru_utime.tv_usec / 1000.0;
		*outCpuSysMs = (double)usage.ru_stime.tv_sec * 1000.0 + (double)usage.ru_stime.tv_usec / 1000.0;
	}
}

static double btrcTelLivePendingHitchMs(void) {
	if (atomic_load_explicit(&gTel.pingInFlight, memory_order_acquire) == 0) {
		return 0.0;
	}
	uint64_t nowNs = btrcTelNowNs();
	uint64_t sentNs = atomic_load_explicit(&gTel.pingSentNs, memory_order_acquire);
	return nowNs >= sentNs ? (double)(nowNs - sentNs) / 1e6 : 0.0;
}

BtrcTelemetryBuffer* btrcTelemetrySnapshotJson(void) {
	double presentCopy[BTRC_TEL_RING_CAP];
	double gpuExecCopy[BTRC_TEL_RING_CAP];
	double nextDrawableWaitCopy[BTRC_TEL_RING_CAP];
	BtrcHitchSample sampleCopy[BTRC_TEL_MAX_HITCH_SAMPLES];

	double refreshHz = btrcTelQueryDisplayRefreshHz();

	/* If a >= 100 ms freeze is already active when the snapshot runs, ensure a
	 * sample is captured before reading hitchSamples. */
	double prePendingMs = btrcTelLivePendingHitchMs();
	if (prePendingMs >= 100.0 && atomic_load_explicit(&gTel.hitchSampled, memory_order_acquire) == 0) {
		uint64_t curSeq = atomic_load_explicit(&gTel.pingSeq, memory_order_acquire);
		btrcTelCaptureHitchSample(prePendingMs, curSeq, [NSThread isMainThread] ? true : false);
	}

	pthread_mutex_lock(&gTel.lock);
	if (gTel.hitchSamplesInFlight > 0) {
		struct timespec waitTs;
		clock_gettime(CLOCK_REALTIME, &waitTs);
		waitTs.tv_nsec += 250000000L;
		if (waitTs.tv_nsec >= 1000000000L) {
			waitTs.tv_sec += 1;
			waitTs.tv_nsec -= 1000000000L;
		}
		while (gTel.hitchSamplesInFlight > 0) {
			if (pthread_cond_timedwait(&gTel.sampleDoneCond, &gTel.lock, &waitTs) == ETIMEDOUT) {
				break;
			}
		}
	}
	if (refreshHz > 0.0) {
		gTel.displayRefreshHz = refreshHz;
	}
	bool running = atomic_load_explicit(&gTel.active, memory_order_acquire) != 0;
	uint64_t startNs = gTel.startNs;
	uint64_t hitches16 = gTel.hitches16Ms;
	uint64_t hitches33 = gTel.hitches33Ms;
	uint64_t hitches100 = gTel.hitches100Ms;
	uint64_t hitches500 = gTel.hitches500Ms;
	double maxHitch = gTel.maxHitchMs;
	uint64_t frameCount = gTel.frameCount;
	uint64_t droppedVsyncs = gTel.droppedVsyncs;
	uint64_t gpuErrors = gTel.gpuErrorCount;
	uint64_t nextDrawableWaitMaxNs = gTel.nextDrawableWaitMaxNs;
	uint64_t drawableRetries = gTel.drawableRetries;
	double displayHz = gTel.displayRefreshHz > 0.0 ? gTel.displayRefreshHz : 60.0;

	size_t presentCount = gTel.presentCount;
	if (presentCount > 0u) {
		memcpy(presentCopy, gTel.presentIntervalsMs, presentCount * sizeof(double));
	}
	size_t gpuExecCount = gTel.gpuExecCount;
	if (gpuExecCount > 0u) {
		memcpy(gpuExecCopy, gTel.gpuExecMs, gpuExecCount * sizeof(double));
	}
	size_t nextDrawableWaitCount = gTel.nextDrawableWaitCount;
	if (nextDrawableWaitCount > 0u) {
		memcpy(nextDrawableWaitCopy, gTel.nextDrawableWaitMs, nextDrawableWaitCount * sizeof(double));
	}
	size_t sampleCount = gTel.hitchSampleCount;
	size_t sampleStart = (sampleCount < BTRC_TEL_MAX_HITCH_SAMPLES) ? 0u : gTel.hitchSampleWrite;
	for (size_t i = 0u; i < sampleCount; i++) {
		sampleCopy[i] = gTel.hitchSamples[(sampleStart + i) % BTRC_TEL_MAX_HITCH_SAMPLES];
	}
	pthread_mutex_unlock(&gTel.lock);

	/* Include any in-flight unacknowledged freeze if snapshot is taken mid-hitch. */
	double pendingMs = btrcTelLivePendingHitchMs();
	if (pendingMs > maxHitch) {
		maxHitch = pendingMs;
	}
	if (pendingMs >= 16.67) {
		hitches16++;
	}
	if (pendingMs >= 33.33) {
		hitches33++;
	}
	if (pendingMs >= 100.0) {
		hitches100++;
	}
	if (pendingMs >= 500.0) {
		hitches500++;
	}

	double presentP50 = 0.0;
	double presentP95 = 0.0;
	double presentP99 = 0.0;
	double presentMax = 0.0;
	double fpsAvg = 0.0;
	double fps1Low = 0.0;
	double fps01Low = 0.0;
	if (presentCount > 0u) {
		double sum = 0.0;
		for (size_t i = 0u; i < presentCount; i++) {
			sum += presentCopy[i];
		}
		qsort(presentCopy, presentCount, sizeof(double), btrcTelCompareDouble);
		presentP50 = btrcTelPercentile(presentCopy, presentCount, 0.50);
		presentP95 = btrcTelPercentile(presentCopy, presentCount, 0.95);
		presentP99 = btrcTelPercentile(presentCopy, presentCount, 0.99);
		presentMax = presentCopy[presentCount - 1u];
		double meanMs = sum / (double)presentCount;
		fpsAvg = meanMs > 1e-6 ? (1000.0 / meanMs) : 0.0;
		fps1Low = btrcTelLowTailFps(presentCopy, presentCount, 0.01);
		fps01Low = btrcTelLowTailFps(presentCopy, presentCount, 0.001);
	}

	double gpuExecP95 = 0.0;
	double gpuExecMax = 0.0;
	if (gpuExecCount > 0u) {
		qsort(gpuExecCopy, gpuExecCount, sizeof(double), btrcTelCompareDouble);
		gpuExecP95 = btrcTelPercentile(gpuExecCopy, gpuExecCount, 0.95);
		gpuExecMax = gpuExecCopy[gpuExecCount - 1u];
	}

	double nextDrawableWaitP95 = 0.0;
	if (nextDrawableWaitCount > 0u) {
		qsort(nextDrawableWaitCopy, nextDrawableWaitCount, sizeof(double), btrcTelCompareDouble);
		nextDrawableWaitP95 = btrcTelPercentile(nextDrawableWaitCopy, nextDrawableWaitCount, 0.95);
	}

	double physMb = 0.0;
	double internalMb = 0.0;
	double compressedMb = 0.0;
	double cpuUserMs = 0.0;
	double cpuSysMs = 0.0;
	btrcTelQueryVmAndCpu(&physMb, &internalMb, &compressedMb, &cpuUserMs, &cpuSysMs);

	uint64_t gpuBytes = atomic_load_explicit(&gTel.gpuAllocatedBytes, memory_order_relaxed);
	double gpuMb = (double)gpuBytes / (1024.0 * 1024.0);
	uint64_t inputEvents = atomic_load_explicit(&gTel.inputEventsReceived, memory_order_relaxed);
	double coalesceRatio = frameCount > 0ULL ? ((double)inputEvents / (double)frameCount) : 0.0;
	uint64_t nowNs = btrcTelNowNs();
	double uptimeMs = (startNs > 0ULL && nowNs >= startNs) ? (double)(nowNs - startNs) / 1e6 : 0.0;
	double vsyncBudgetMs = 1000.0 / displayHz;

	BtrcJsonBuf j;
	btrcJsonInit(&j, 2048u);
	btrcJsonAppendFmt(
		&j,
		"{\"running\":%s,\"pid\":%d,\"uptime_ms\":%.4f,\"display_refresh_hz\":%.4f,\"vsync_budget_ms\":%.4f,"
		"\"hitches_16ms\":%llu,\"hitches_33ms\":%llu,\"hitches_100ms\":%llu,\"hitches_500ms\":%llu,\"max_hitch_ms\":%.4f,"
		"\"frame_count\":%llu,\"frames_presented\":%llu,\"present_p50_ms\":%.4f,\"present_p95_ms\":%.4f,"
		"\"present_p99_ms\":%.4f,\"present_max_ms\":%.4f,\"fps_avg\":%.4f,\"fps_1pct_low\":%.4f,\"fps_0_1pct_low\":%.4f,"
		"\"dropped_vsyncs\":%llu,\"gpu_exec_p95_ms\":%.4f,\"gpu_exec_max_ms\":%.4f,"
		"\"next_drawable_wait_p95_ms\":%.4f,\"next_drawable_wait_max_ms\":%.4f,\"drawable_retries\":%llu,\"gpu_errors\":%llu,"
		"\"input_events_received\":%llu,\"coalesce_ratio\":%.4f,"
		"\"phys_footprint_mb\":%.4f,\"internal_mb\":%.4f,\"compressed_mb\":%.4f,\"gpu_allocated_mb\":%.4f,"
		"\"cpu_user_ms\":%.4f,\"cpu_sys_ms\":%.4f,\"hitch_samples\":[",
		running ? "true" : "false",
		(int)getpid(),
		uptimeMs,
		displayHz,
		vsyncBudgetMs,
		(unsigned long long)hitches16,
		(unsigned long long)hitches33,
		(unsigned long long)hitches100,
		(unsigned long long)hitches500,
		maxHitch,
		(unsigned long long)frameCount,
		(unsigned long long)frameCount,
		presentP50,
		presentP95,
		presentP99,
		presentMax,
		fpsAvg,
		fps1Low,
		fps01Low,
		(unsigned long long)droppedVsyncs,
		gpuExecP95,
		gpuExecMax,
		nextDrawableWaitP95,
		(double)nextDrawableWaitMaxNs / 1e6,
		(unsigned long long)drawableRetries,
		(unsigned long long)gpuErrors,
		(unsigned long long)inputEvents,
		coalesceRatio,
		physMb,
		internalMb,
		compressedMb,
		gpuMb,
		cpuUserMs,
		cpuSysMs
	);

	for (size_t i = 0u; i < sampleCount; i++) {
		if (i > 0u) {
			btrcJsonAppendRaw(&j, ",", 1u);
		}
		btrcJsonAppendFmt(
			&j,
			"{\"timestamp_ms\":%.4f,\"duration_ms\":%.4f,\"stack\":[",
			sampleCopy[i].timestampMs,
			sampleCopy[i].durationMs
		);
		for (size_t f = 0u; f < sampleCopy[i].frameCount; f++) {
			if (f > 0u) {
				btrcJsonAppendRaw(&j, ",", 1u);
			}
			btrcJsonAppendEscaped(&j, sampleCopy[i].frames[f]);
		}
		btrcJsonAppendStr(&j, "]}");
	}
	btrcJsonAppendStr(&j, "]}");
	return btrcJsonIntoBuffer(&j);
}

bool btrcTelemetryWriteSnapshot(const char* path) {
	if (path == NULL || path[0] == '\0') {
		return false;
	}
	BtrcTelemetryBuffer* snap = btrcTelemetrySnapshotJson();
	if (snap == NULL || snap->data == NULL) {
		btrcTelemetryBufferRelease(snap);
		return false;
	}
	FILE* fp = fopen(path, "wb");
	if (fp == NULL) {
		btrcTelemetryBufferRelease(snap);
		return false;
	}
	size_t written = fwrite(snap->data, 1u, snap->length, fp);
	int rc = fclose(fp);
	bool ok = (written == snap->length) && (rc == 0);
	btrcTelemetryBufferRelease(snap);
	return ok;
}

double btrcTelemetryMaxHitchMs(void) {
	pthread_mutex_lock(&gTel.lock);
	double v = gTel.maxHitchMs;
	pthread_mutex_unlock(&gTel.lock);
	double pending = btrcTelLivePendingHitchMs();
	return pending > v ? pending : v;
}

uint64_t btrcTelemetryHitches16Ms(void) {
	pthread_mutex_lock(&gTel.lock);
	uint64_t v = gTel.hitches16Ms;
	pthread_mutex_unlock(&gTel.lock);
	return v + (btrcTelLivePendingHitchMs() >= 16.67 ? 1ULL : 0ULL);
}

uint64_t btrcTelemetryHitches33Ms(void) {
	pthread_mutex_lock(&gTel.lock);
	uint64_t v = gTel.hitches33Ms;
	pthread_mutex_unlock(&gTel.lock);
	return v + (btrcTelLivePendingHitchMs() >= 33.33 ? 1ULL : 0ULL);
}

uint64_t btrcTelemetryHitches100Ms(void) {
	pthread_mutex_lock(&gTel.lock);
	uint64_t v = gTel.hitches100Ms;
	pthread_mutex_unlock(&gTel.lock);
	return v + (btrcTelLivePendingHitchMs() >= 100.0 ? 1ULL : 0ULL);
}

uint64_t btrcTelemetryHitches500Ms(void) {
	pthread_mutex_lock(&gTel.lock);
	uint64_t v = gTel.hitches500Ms;
	pthread_mutex_unlock(&gTel.lock);
	return v + (btrcTelLivePendingHitchMs() >= 500.0 ? 1ULL : 0ULL);
}

uint64_t btrcTelemetryFrameCount(void) {
	pthread_mutex_lock(&gTel.lock);
	uint64_t v = gTel.frameCount;
	pthread_mutex_unlock(&gTel.lock);
	return v;
}

uint64_t btrcTelemetryGpuErrorCount(void) {
	pthread_mutex_lock(&gTel.lock);
	uint64_t v = gTel.gpuErrorCount;
	pthread_mutex_unlock(&gTel.lock);
	return v;
}

uint64_t btrcTelemetryInputEventsReceived(void) {
	return atomic_load_explicit(&gTel.inputEventsReceived, memory_order_relaxed);
}

double btrcTelemetryDisplayRefreshHz(void) {
	double hz = btrcTelQueryDisplayRefreshHz();
	pthread_mutex_lock(&gTel.lock);
	if (hz > 0.0) {
		gTel.displayRefreshHz = hz;
	}
	double out = gTel.displayRefreshHz;
	pthread_mutex_unlock(&gTel.lock);
	return out > 0.0 ? out : 60.0;
}

double btrcTelemetryPhysFootprintMb(void) {
	double phys = 0.0, internal = 0.0, comp = 0.0, u = 0.0, s = 0.0;
	btrcTelQueryVmAndCpu(&phys, &internal, &comp, &u, &s);
	return phys;
}

double btrcTelemetryGpuAllocatedMb(void) {
	uint64_t bytes = atomic_load_explicit(&gTel.gpuAllocatedBytes, memory_order_relaxed);
	return (double)bytes / (1024.0 * 1024.0);
}

int btrcTelemetryProcessId(void) {
	return (int)getpid();
}

/* ------------------------------------------------------------------ */
/* Driver-only NSEvent local monitor registry & synthetic event types  */
/* ------------------------------------------------------------------ */

typedef NSEvent* (^BtrcMonitorBlock)(NSEvent*);

typedef struct BtrcMonitorEntry {
	void* token;
	NSEventMask mask;
	void* handler; /* retained BtrcMonitorBlock via btrcTelHold */
} BtrcMonitorEntry;

static BtrcMonitorEntry* gMonitors = NULL;
static size_t gMonitorCount = 0u;
static size_t gMonitorCap = 0u;
static bool gMonitorHookInstalled = false;

static id btrcOrigAddLocalMonitor(id self, SEL _cmd, NSEventMask mask, BtrcMonitorBlock block);
static void btrcOrigRemoveMonitor(id self, SEL _cmd, id monitor);

typedef id (*BtrcAddLocalMonitorImp)(id, SEL, NSEventMask, BtrcMonitorBlock);
typedef void (*BtrcRemoveMonitorImp)(id, SEL, id);

static BtrcAddLocalMonitorImp gOrigAddMonitor = NULL;
static BtrcRemoveMonitorImp gOrigRemoveMonitor = NULL;

static id btrcOrigAddLocalMonitor(id self, SEL _cmd, NSEventMask mask, BtrcMonitorBlock block) {
	id token = gOrigAddMonitor(self, _cmd, mask, block);
	if (token != nil && block != nil && [NSThread isMainThread]) {
		if (gMonitorCount >= gMonitorCap) {
			size_t nextCap = gMonitorCap == 0u ? 16u : gMonitorCap * 2u;
			BtrcMonitorEntry* grown = (BtrcMonitorEntry*)realloc(gMonitors, nextCap * sizeof(BtrcMonitorEntry));
			if (grown != NULL) {
				gMonitors = grown;
				gMonitorCap = nextCap;
			}
		}
		if (gMonitorCount < gMonitorCap) {
			BtrcMonitorBlock copied = [block copy];
			gMonitors[gMonitorCount].token = (__bridge void*)token;
			gMonitors[gMonitorCount].mask = mask;
			gMonitors[gMonitorCount].handler = btrcTelHold(copied);
			BTRC_TEL_RELEASE(copied);
			gMonitorCount++;
		}
	}
	return token;
}

static void btrcOrigRemoveMonitor(id self, SEL _cmd, id monitor) {
	if (monitor != nil && [NSThread isMainThread]) {
		void* target = (__bridge void*)monitor;
		for (size_t i = 0u; i < gMonitorCount; i++) {
			if (gMonitors[i].token == target) {
				btrcTelUnhold(gMonitors[i].handler);
				if (i + 1u < gMonitorCount) {
					memmove(&gMonitors[i], &gMonitors[i + 1u], (gMonitorCount - i - 1u) * sizeof(BtrcMonitorEntry));
				}
				gMonitorCount--;
				break;
			}
		}
	}
	gOrigRemoveMonitor(self, _cmd, monitor);
}

static void btrcDriverInstallMonitorHook(void) {
	if (gMonitorHookInstalled) {
		return;
	}
	Class meta = object_getClass([NSEvent class]);
	Method addMethod = class_getInstanceMethod(meta, @selector(addLocalMonitorForEventsMatchingMask:handler:));
	Method removeMethod = class_getInstanceMethod(meta, @selector(removeMonitor:));
	if (addMethod != NULL && removeMethod != NULL) {
		gOrigAddMonitor = (BtrcAddLocalMonitorImp)method_getImplementation(addMethod);
		gOrigRemoveMonitor = (BtrcRemoveMonitorImp)method_getImplementation(removeMethod);
		method_setImplementation(addMethod, (IMP)btrcOrigAddLocalMonitor);
		method_setImplementation(removeMethod, (IMP)btrcOrigRemoveMonitor);
		gMonitorHookInstalled = true;
	}
}

static bool btrcMonitorStillRegistered(void* token) {
	for (size_t i = 0u; i < gMonitorCount; i++) {
		if (gMonitors[i].token == token) {
			return true;
		}
	}
	return false;
}

static bool btrcDispatchThroughLocalMonitors(id eventObj, NSEventMask eventBit) {
	if (![NSThread isMainThread] || eventObj == nil || gMonitorCount == 0u) {
		return false;
	}
	size_t snapCount = gMonitorCount;
	BtrcMonitorEntry* snap = (BtrcMonitorEntry*)malloc(snapCount * sizeof(BtrcMonitorEntry));
	if (snap == NULL) {
		return false;
	}
	for (size_t i = 0u; i < snapCount; i++) {
		snap[i].token = gMonitors[i].token;
		snap[i].mask = gMonitors[i].mask;
		snap[i].handler = gMonitors[i].handler != NULL ? (void*)CFRetain((CFTypeRef)gMonitors[i].handler) : NULL;
	}

	NSEvent* current = (NSEvent*)eventObj;
	bool consumed = false;
	for (size_t i = 0u; i < snapCount && current != nil; i++) {
		if ((snap[i].mask & eventBit) == 0ULL) {
			continue;
		}
		if (!btrcMonitorStillRegistered(snap[i].token)) {
			continue;
		}
		if (gTel.inputMonitorToken != NULL && snap[i].token == gTel.inputMonitorToken) {
			continue;
		}
		if (snap[i].handler != NULL) {
			BtrcMonitorBlock block = (__bridge BtrcMonitorBlock)snap[i].handler;
			current = block(current);
			if (current == nil) {
				consumed = true;
				break;
			}
		}
	}

	for (size_t i = 0u; i < snapCount; i++) {
		btrcTelUnhold(snap[i].handler);
	}
	free(snap);
	return consumed;
}

@interface BtrcDriverTouch : NSObject
@property (nonatomic, assign) NSTouchType type;
@property (nonatomic, retain) NSNumber* identity;
@property (nonatomic, assign) NSTouchPhase phase;
@property (nonatomic, assign) NSPoint normalizedPosition;
@property (nonatomic, assign) NSSize deviceSize;
@end

@implementation BtrcDriverTouch
#if !__has_feature(objc_arc)
- (void)dealloc {
	[_identity release];
	_identity = nil;
	[super dealloc];
}
#endif
@end

@interface BtrcDriverEvent : NSObject
@property (nonatomic, assign) NSEventType type;
@property (nonatomic, assign) NSWindow* window;
@property (nonatomic, assign) NSPoint locationInWindow;
@property (nonatomic, assign) NSEventModifierFlags modifierFlags;
@property (nonatomic, assign) NSTimeInterval timestamp;
@property (nonatomic, assign) NSInteger buttonNumber;
@property (nonatomic, assign) NSInteger clickCount;
@property (nonatomic, assign) CGFloat scrollingDeltaX;
@property (nonatomic, assign) CGFloat scrollingDeltaY;
@property (nonatomic, assign) BOOL hasPreciseScrollingDeltas;
@property (nonatomic, assign) NSEventPhase phase;
@property (nonatomic, assign) NSEventPhase momentumPhase;
@property (nonatomic, assign) CGFloat magnification;
@property (nonatomic, assign) unsigned short keyCode;
@property (nonatomic, assign) BOOL isARepeat;
@property (nonatomic, retain) NSSet* syntheticTouches;
- (NSTrackingArea*)trackingArea;
- (NSSet*)touchesMatchingPhase:(NSTouchPhase)phase inView:(NSView*)view;
@end

@implementation BtrcDriverEvent
#if !__has_feature(objc_arc)
- (void)dealloc {
	[_syntheticTouches release];
	_syntheticTouches = nil;
	[super dealloc];
}
#endif
- (NSTrackingArea*)trackingArea {
	return nil;
}
- (NSSet*)touchesMatchingPhase:(NSTouchPhase)phase inView:(NSView*)view {
	(void)phase;
	(void)view;
	return self.syntheticTouches != nil ? self.syntheticTouches : [NSSet set];
}
@end

/* ------------------------------------------------------------------ */
/* Window selection, coordinate mapping & view tree inspection         */
/* ------------------------------------------------------------------ */

static NSArray<NSWindow*>* btrcDriverAppWindows(void) {
	NSMutableArray<NSWindow*>* out = [NSMutableArray array];
	for (NSWindow* win in [NSApp windows]) {
		if (win == nil || win.contentView == nil) {
			continue;
		}
		NSString* cls = NSStringFromClass([win class]);
		if (cls != nil && ([cls hasPrefix:@"_"] || [cls hasPrefix:@"NSStatusBar"] || [cls hasPrefix:@"NSToolTip"] || [cls hasPrefix:@"NSCarbonMenu"])) {
			continue;
		}
		[out addObject:win];
	}
	return out;
}

static NSWindow* btrcDriverWindowAt(int windowIndex) {
	NSArray<NSWindow*>* wins = btrcDriverAppWindows();
	if (wins.count == 0u) {
		return nil;
	}
	if (windowIndex < 0 || (NSUInteger)windowIndex >= wins.count) {
		return wins[0];
	}
	return wins[(NSUInteger)windowIndex];
}

static NSPoint btrcDriverTopLeftToWindowPoint(NSWindow* win, double x, double y) {
	NSView* content = win.contentView;
	if (content == nil) {
		return NSMakePoint((CGFloat)x, (CGFloat)y);
	}
	NSRect bounds = content.bounds;
	CGFloat cx = bounds.origin.x + (CGFloat)x;
	CGFloat cy = content.isFlipped ? (bounds.origin.y + (CGFloat)y) : (bounds.origin.y + bounds.size.height - (CGFloat)y);
	return [content convertPoint:NSMakePoint(cx, cy) toView:nil];
}

static NSView* btrcDriverHitTestContent(NSWindow* win, NSPoint winLoc) {
	NSView* content = win.contentView;
	if (content == nil) {
		return nil;
	}
	NSView* superview = content.superview;
	NSPoint hitPt = superview != nil ? [superview convertPoint:winLoc fromView:nil] : winLoc;
	return [content hitTest:hitPt];
}

static NSEventModifierFlags btrcDriverModifierFlags(unsigned int modifiers) {
	NSEventModifierFlags flags = 0;
	if ((modifiers & 1u) != 0u) {
		flags |= NSEventModifierFlagShift;
	}
	if ((modifiers & 2u) != 0u) {
		flags |= NSEventModifierFlagControl;
	}
	if ((modifiers & 4u) != 0u) {
		flags |= NSEventModifierFlagOption;
	}
	if ((modifiers & 8u) != 0u) {
		flags |= NSEventModifierFlagCommand;
	}
	return flags;
}

static NSEventPhase btrcDriverEventPhase(int phase) {
	switch (phase) {
	case 1: return NSEventPhaseBegan;
	case 2: return NSEventPhaseChanged;
	case 3: return NSEventPhaseEnded;
	case 4: return NSEventPhaseCancelled;
	case 5: return NSEventPhaseMayBegin;
	case 6: return NSEventPhaseStationary;
	default: return NSEventPhaseNone;
	}
}

static NSTouchPhase btrcDriverTouchPhase(int touchPhase) {
	switch (touchPhase) {
	case 0: return NSTouchPhaseBegan;
	case 1: return NSTouchPhaseMoved;
	case 2: return NSTouchPhaseStationary;
	case 3: return NSTouchPhaseEnded;
	default: return NSTouchPhaseCancelled;
	}
}

static void btrcInspectViewRecursive(BtrcJsonBuf* j, NSView* view, NSView* content, int depth) {
	if (view == nil || depth > 32) {
		return;
	}
	NSRect r = [view convertRect:view.bounds toView:content];
	NSRect cb = content.bounds;
	double x = (double)(r.origin.x - cb.origin.x);
	double y = content.isFlipped
		? (double)(r.origin.y - cb.origin.y)
		: (double)(cb.origin.y + cb.size.height - (r.origin.y + r.size.height));
	double w = (double)r.size.width;
	double h = (double)r.size.height;
	bool visible = !view.hiddenOrHasHiddenAncestor;
	bool localVisible = !view.hidden;

	const char* role = "view";
	NSString* titleStr = nil;
	NSString* textStr = nil;
	NSString* valueStr = nil;
	bool hasEnabled = false;
	bool enabled = true;
	bool hasNumericValue = false;
	double numericValue = 0.0;

	if ([view isKindOfClass:[NSPopUpButton class]]) {
		role = "select";
		NSPopUpButton* pop = (NSPopUpButton*)view;
		titleStr = pop.titleOfSelectedItem;
		textStr = titleStr;
		hasEnabled = true;
		enabled = pop.enabled;
		hasNumericValue = true;
		numericValue = (double)pop.indexOfSelectedItem;
	} else if ([view isKindOfClass:[NSButton class]]) {
		role = "button";
		NSButton* btn = (NSButton*)view;
		titleStr = btn.title;
		textStr = btn.title;
		hasEnabled = true;
		enabled = btn.enabled;
		valueStr = (btn.state == NSControlStateValueOn) ? @"on" : @"off";
	} else if ([view isKindOfClass:[NSSlider class]]) {
		role = "slider";
		NSSlider* sl = (NSSlider*)view;
		hasEnabled = true;
		enabled = sl.enabled;
		hasNumericValue = true;
		numericValue = sl.doubleValue;
		valueStr = [NSString stringWithFormat:@"%.4f", sl.doubleValue];
	} else if ([view isKindOfClass:[NSTextField class]]) {
		NSTextField* tf = (NSTextField*)view;
		role = tf.editable ? "text_field" : "label";
		textStr = tf.stringValue;
		titleStr = tf.placeholderString;
		valueStr = tf.stringValue;
		hasEnabled = true;
		enabled = tf.enabled;
	} else if ([view isKindOfClass:[NSScrollView class]]) {
		role = "scroll_view";
	} else if ([view isKindOfClass:[NSStackView class]]) {
		role = "stack";
	} else if ([view isKindOfClass:[NSGridView class]]) {
		role = "grid";
	} else if ([view isKindOfClass:[NSBox class]]) {
		role = "panel";
	} else if ([view isKindOfClass:[NSImageView class]]) {
		role = "image_view";
	} else if ([view isKindOfClass:[NSProgressIndicator class]]) {
		role = "progress_indicator";
	} else if ([view isKindOfClass:[NSLevelIndicator class]]) {
		role = "level_indicator";
		NSLevelIndicator* li = (NSLevelIndicator*)view;
		hasNumericValue = true;
		numericValue = li.doubleValue;
	} else if (view.layer != nil && [view.layer isKindOfClass:[CAMetalLayer class]]) {
		role = "gpu_view";
	} else if (view.subviews.count > 0u) {
		role = "container";
	}

	NSString* clsName = NSStringFromClass([view class]);
	NSString* accLabel = view.accessibilityLabel;
	NSString* tip = view.toolTip;

	btrcJsonAppendStr(j, "{\"role\":");
	btrcJsonAppendEscaped(j, role);
	btrcJsonAppendStr(j, ",\"className\":");
	btrcJsonAppendEscaped(j, clsName != nil ? [clsName UTF8String] : "");
	btrcJsonAppendStr(j, ",\"x\":");
	btrcJsonAppendDouble(j, x);
	btrcJsonAppendStr(j, ",\"y\":");
	btrcJsonAppendDouble(j, y);
	btrcJsonAppendStr(j, ",\"w\":");
	btrcJsonAppendDouble(j, w);
	btrcJsonAppendStr(j, ",\"h\":");
	btrcJsonAppendDouble(j, h);
	btrcJsonAppendFmt(j, ",\"visible\":%s,\"localVisible\":%s", visible ? "true" : "false", localVisible ? "true" : "false");
	if (hasEnabled) {
		btrcJsonAppendFmt(j, ",\"enabled\":%s", enabled ? "true" : "false");
	}
	if (titleStr != nil && titleStr.length > 0u) {
		btrcJsonAppendStr(j, ",\"title\":");
		btrcJsonAppendEscaped(j, [titleStr UTF8String]);
	}
	if (textStr != nil && textStr.length > 0u) {
		btrcJsonAppendStr(j, ",\"text\":");
		btrcJsonAppendEscaped(j, [textStr UTF8String]);
	}
	if (valueStr != nil && valueStr.length > 0u) {
		btrcJsonAppendStr(j, ",\"value\":");
		btrcJsonAppendEscaped(j, [valueStr UTF8String]);
	}
	if (hasNumericValue) {
		btrcJsonAppendStr(j, ",\"numericValue\":");
		btrcJsonAppendDouble(j, numericValue);
	}
	if (accLabel != nil && accLabel.length > 0u) {
		btrcJsonAppendStr(j, ",\"accessibilityLabel\":");
		btrcJsonAppendEscaped(j, [accLabel UTF8String]);
	}
	if (tip != nil && tip.length > 0u) {
		btrcJsonAppendStr(j, ",\"toolTip\":");
		btrcJsonAppendEscaped(j, [tip UTF8String]);
	}

	btrcJsonAppendStr(j, ",\"children\":[");
	NSArray<NSView*>* children = nil;
	if ([view isKindOfClass:[NSScrollView class]]) {
		NSView* doc = ((NSScrollView*)view).documentView;
		children = doc != nil ? @[doc] : @[];
	} else if ([view isKindOfClass:[NSBox class]]) {
		NSView* boxContent = ((NSBox*)view).contentView;
		children = boxContent != nil ? boxContent.subviews : @[];
	} else {
		children = view.subviews;
	}
	bool firstChild = true;
	for (NSView* child in children) {
		if ([child isKindOfClass:[NSScroller class]]) {
			continue;
		}
		if (!firstChild) {
			btrcJsonAppendRaw(j, ",", 1u);
		}
		firstChild = false;
		btrcInspectViewRecursive(j, child, content, depth + 1);
	}
	btrcJsonAppendStr(j, "]}");
}

BtrcTelemetryBuffer* btrcDriverInspectWindowsJson(void) {
	@autoreleasepool {
		BtrcJsonBuf j;
		btrcJsonInit(&j, 2048u);
		btrcJsonAppendStr(&j, "[");
		NSArray<NSWindow*>* wins = btrcDriverAppWindows();
		for (NSUInteger i = 0u; i < wins.count; i++) {
			if (i > 0u) {
				btrcJsonAppendRaw(&j, ",", 1u);
			}
			NSWindow* win = wins[i];
			NSView* content = win.contentView;
			NSRect bounds = content != nil ? content.bounds : NSZeroRect;
			NSString* title = win.title != nil ? win.title : @"";
			btrcJsonAppendFmt(&j, "{\"index\":%lu,\"title\":", (unsigned long)i);
			btrcJsonAppendEscaped(&j, [title UTF8String]);
			btrcJsonAppendStr(&j, ",\"x\":0.0,\"y\":0.0,\"w\":");
			btrcJsonAppendDouble(&j, (double)bounds.size.width);
			btrcJsonAppendStr(&j, ",\"h\":");
			btrcJsonAppendDouble(&j, (double)bounds.size.height);
			btrcJsonAppendStr(&j, ",\"backingScale\":");
			btrcJsonAppendDouble(&j, (double)win.backingScaleFactor);
			btrcJsonAppendFmt(
				&j,
				",\"visible\":%s,\"focused\":%s,\"views\":[",
				win.visible ? "true" : "false",
				win.keyWindow ? "true" : "false"
			);
			if (content != nil) {
				for (NSUInteger s = 0u; s < content.subviews.count; s++) {
					if (s > 0u) {
						btrcJsonAppendRaw(&j, ",", 1u);
					}
					btrcInspectViewRecursive(&j, content.subviews[s], content, 0);
				}
			}
			btrcJsonAppendStr(&j, "]}");
		}
		btrcJsonAppendStr(&j, "]");
		return btrcJsonIntoBuffer(&j);
	}
}

/* ------------------------------------------------------------------ */
/* Native AppKit event injection (pointer, scroll, magnify, touch, key)*/
/* ------------------------------------------------------------------ */

static NSInteger gDriverEventSeq = 1;

bool btrcDriverInjectPointer(
	int windowIndex,
	int action,
	int button,
	double x,
	double y,
	int clickCount,
	unsigned int modifiers,
	double timestampSec
) {
	@autoreleasepool {
		if (![NSThread isMainThread]) {
			return false;
		}
		NSWindow* win = btrcDriverWindowAt(windowIndex);
		if (win == nil || win.contentView == nil) {
			return false;
		}
		btrcTelemetryRecordInputEvent(1ULL);

		NSEventType evType = NSEventTypeMouseMoved;
		NSEventMask evMask = NSEventMaskMouseMoved;
		NSInteger btnNum = 0;
		float pressure = 0.0f;

		if (button == 2) {
			btnNum = 1;
			if (action == 1) { evType = NSEventTypeRightMouseDown; evMask = NSEventMaskRightMouseDown; pressure = 1.0f; }
			else if (action == 2) { evType = NSEventTypeRightMouseUp; evMask = NSEventMaskRightMouseUp; }
			else if (action == 5) { evType = NSEventTypeRightMouseDragged; evMask = NSEventMaskRightMouseDragged; pressure = 1.0f; }
		} else if (button == 3) {
			btnNum = 2;
			if (action == 1) { evType = NSEventTypeOtherMouseDown; evMask = NSEventMaskOtherMouseDown; pressure = 1.0f; }
			else if (action == 2) { evType = NSEventTypeOtherMouseUp; evMask = NSEventMaskOtherMouseUp; }
			else if (action == 5) { evType = NSEventTypeOtherMouseDragged; evMask = NSEventMaskOtherMouseDragged; pressure = 1.0f; }
		} else {
			btnNum = 0;
			if (action == 1) { evType = NSEventTypeLeftMouseDown; evMask = NSEventMaskLeftMouseDown; pressure = 1.0f; }
			else if (action == 2) { evType = NSEventTypeLeftMouseUp; evMask = NSEventMaskLeftMouseUp; }
			else if (action == 5) { evType = NSEventTypeLeftMouseDragged; evMask = NSEventMaskLeftMouseDragged; pressure = 1.0f; }
		}

		NSPoint winLoc = btrcDriverTopLeftToWindowPoint(win, x, y);
		NSEventModifierFlags flags = btrcDriverModifierFlags(modifiers);
		NSTimeInterval ts = timestampSec > 0.0 ? timestampSec : CACurrentMediaTime();
		NSInteger clicks = (action == 1 || action == 2 || action == 5) ? (clickCount < 1 ? 1 : clickCount) : 0;

		NSEvent* realEvent = [NSEvent mouseEventWithType:evType
			location:winLoc
			modifierFlags:flags
			timestamp:ts
			windowNumber:win.windowNumber
			context:nil
			eventNumber:gDriverEventSeq++
			clickCount:clicks
			pressure:pressure];

		id dispatchObj = realEvent;
		BtrcDriverEvent* fallback = nil;
		if (realEvent == nil || realEvent.window != win) {
			fallback = [[BtrcDriverEvent alloc] init];
			fallback.type = evType;
			fallback.window = win;
			fallback.locationInWindow = winLoc;
			fallback.modifierFlags = flags;
			fallback.timestamp = ts;
			fallback.buttonNumber = btnNum;
			fallback.clickCount = clicks;
			dispatchObj = fallback;
		}

		bool consumed = btrcDispatchThroughLocalMonitors(dispatchObj, evMask);
		BTRC_TEL_RELEASE(fallback);
		if (consumed) {
			return true;
		}

		/* Native AppKit control fallback (safe in background/headless Accessory mode). */
		NSView* hit = btrcDriverHitTestContent(win, winLoc);
		NSView* cursor = hit;
		while (cursor != nil && cursor != win.contentView) {
			if ([cursor isKindOfClass:[NSButton class]] && ![cursor isKindOfClass:[NSPopUpButton class]]) {
				NSButton* btn = (NSButton*)cursor;
				if (action == 1 && button == 1 && btn.enabled) {
					[btn performClick:nil];
					return true;
				}
				return false;
			}
			if ([cursor isKindOfClass:[NSSlider class]]) {
				NSSlider* sl = (NSSlider*)cursor;
				if ((action == 1 || action == 5 || action == 2) && sl.enabled) {
					NSPoint local = [sl convertPoint:winLoc fromView:nil];
					CGFloat width = sl.bounds.size.width;
					double frac = width > 0.0 ? (double)(local.x / width) : 0.0;
					if (frac < 0.0) { frac = 0.0; }
					if (frac > 1.0) { frac = 1.0; }
					double val = sl.minValue + frac * (sl.maxValue - sl.minValue);
					[sl setDoubleValue:val];
					if (sl.target != nil && sl.action != NULL) {
						[NSApp sendAction:sl.action to:sl.target from:sl];
					}
					return true;
				}
				return false;
			}
			if ([cursor isKindOfClass:[NSTextField class]]) {
				NSTextField* tf = (NSTextField*)cursor;
				if (action == 1 && tf.editable && tf.enabled) {
					[win makeFirstResponder:tf];
					return true;
				}
				return false;
			}
			cursor = cursor.superview;
		}
		return false;
	}
}

bool btrcDriverInjectScroll(
	int windowIndex,
	double x,
	double y,
	double deltaX,
	double deltaY,
	bool precise,
	int phase,
	int momentumPhase,
	unsigned int modifiers,
	double timestampSec
) {
	@autoreleasepool {
		if (![NSThread isMainThread]) {
			return false;
		}
		NSWindow* win = btrcDriverWindowAt(windowIndex);
		if (win == nil || win.contentView == nil) {
			return false;
		}
		btrcTelemetryRecordInputEvent(1ULL);

		NSPoint winLoc = btrcDriverTopLeftToWindowPoint(win, x, y);
		BtrcDriverEvent* ev = [[BtrcDriverEvent alloc] init];
		ev.type = NSEventTypeScrollWheel;
		ev.window = win;
		ev.locationInWindow = winLoc;
		ev.modifierFlags = btrcDriverModifierFlags(modifiers);
		ev.timestamp = timestampSec > 0.0 ? timestampSec : CACurrentMediaTime();
		ev.scrollingDeltaX = (CGFloat)deltaX;
		ev.scrollingDeltaY = (CGFloat)deltaY;
		ev.hasPreciseScrollingDeltas = precise ? YES : NO;
		ev.phase = btrcDriverEventPhase(phase);
		ev.momentumPhase = btrcDriverEventPhase(momentumPhase);

		bool consumed = btrcDispatchThroughLocalMonitors(ev, NSEventMaskScrollWheel);
		BTRC_TEL_RELEASE(ev);
		if (consumed) {
			return true;
		}

		/* Native NSScrollView fallback when no onScroll monitor consumed the wheel event. */
		NSView* cursor = btrcDriverHitTestContent(win, winLoc);
		while (cursor != nil) {
			if ([cursor isKindOfClass:[NSScrollView class]]) {
				NSScrollView* sv = (NSScrollView*)cursor;
				NSClipView* clip = sv.contentView;
				NSView* doc = sv.documentView;
				if (clip != nil && doc != nil) {
					NSPoint origin = clip.bounds.origin;
					origin.x -= (CGFloat)deltaX;
					origin.y -= (CGFloat)deltaY;
					CGFloat maxX = fmax(0.0, doc.frame.size.width - clip.bounds.size.width);
					CGFloat maxY = fmax(0.0, doc.frame.size.height - clip.bounds.size.height);
					if (origin.x < 0.0) { origin.x = 0.0; }
					if (origin.y < 0.0) { origin.y = 0.0; }
					if (origin.x > maxX) { origin.x = maxX; }
					if (origin.y > maxY) { origin.y = maxY; }
					[clip scrollToPoint:origin];
					[sv reflectScrolledClipView:clip];
					return true;
				}
				break;
			}
			cursor = cursor.superview;
		}
		return false;
	}
}

bool btrcDriverInjectMagnify(
	int windowIndex,
	double x,
	double y,
	double magnification,
	int phase,
	unsigned int modifiers,
	double timestampSec
) {
	@autoreleasepool {
		if (![NSThread isMainThread]) {
			return false;
		}
		NSWindow* win = btrcDriverWindowAt(windowIndex);
		if (win == nil || win.contentView == nil) {
			return false;
		}
		btrcTelemetryRecordInputEvent(1ULL);

		NSPoint winLoc = btrcDriverTopLeftToWindowPoint(win, x, y);
		BtrcDriverEvent* ev = [[BtrcDriverEvent alloc] init];
		ev.type = NSEventTypeMagnify;
		ev.window = win;
		ev.locationInWindow = winLoc;
		ev.modifierFlags = btrcDriverModifierFlags(modifiers);
		ev.timestamp = timestampSec > 0.0 ? timestampSec : CACurrentMediaTime();
		ev.magnification = (CGFloat)magnification;
		ev.phase = btrcDriverEventPhase(phase);

		bool consumed = btrcDispatchThroughLocalMonitors(ev, NSEventMaskMagnify);
		BTRC_TEL_RELEASE(ev);
		return consumed;
	}
}

bool btrcDriverInjectTwoFingerTouch(
	int windowIndex,
	double x,
	double y,
	int touchPhase,
	long long id1,
	double normX1,
	double normY1,
	long long id2,
	double normX2,
	double normY2,
	double surfaceWidth,
	double surfaceHeight,
	unsigned int modifiers,
	double timestampSec
) {
	@autoreleasepool {
		if (![NSThread isMainThread]) {
			return false;
		}
		NSWindow* win = btrcDriverWindowAt(windowIndex);
		if (win == nil || win.contentView == nil) {
			return false;
		}
		btrcTelemetryRecordInputEvent(1ULL);

		NSTouchPhase nsPhase = btrcDriverTouchPhase(touchPhase);
		NSSize surf = NSMakeSize(
			surfaceWidth > 0.0 ? (CGFloat)surfaceWidth : 160.0,
			surfaceHeight > 0.0 ? (CGFloat)surfaceHeight : 110.0
		);

		BtrcDriverTouch* t1 = [[BtrcDriverTouch alloc] init];
		t1.type = NSTouchTypeIndirect;
		t1.identity = [NSNumber numberWithLongLong:id1];
		t1.phase = nsPhase;
		t1.normalizedPosition = NSMakePoint((CGFloat)normX1, (CGFloat)(1.0 - normY1));
		t1.deviceSize = surf;

		BtrcDriverTouch* t2 = [[BtrcDriverTouch alloc] init];
		t2.type = NSTouchTypeIndirect;
		t2.identity = [NSNumber numberWithLongLong:id2];
		t2.phase = nsPhase;
		t2.normalizedPosition = NSMakePoint((CGFloat)normX2, (CGFloat)(1.0 - normY2));
		t2.deviceSize = surf;

		BtrcDriverEvent* ev = [[BtrcDriverEvent alloc] init];
		ev.type = NSEventTypeGesture;
		ev.window = win;
		NSRect contentBounds = win.contentView.bounds;
		double locX = x >= 0.0 ? x : (double)contentBounds.size.width * 0.5;
		double locY = y >= 0.0 ? y : (double)contentBounds.size.height * 0.5;
		ev.locationInWindow = btrcDriverTopLeftToWindowPoint(win, locX, locY);
		ev.modifierFlags = btrcDriverModifierFlags(modifiers);
		ev.timestamp = timestampSec > 0.0 ? timestampSec : CACurrentMediaTime();
		ev.syntheticTouches = [NSSet setWithObjects:t1, t2, nil];

		BTRC_TEL_RELEASE(t1);
		BTRC_TEL_RELEASE(t2);

		bool consumed = btrcDispatchThroughLocalMonitors(ev, NSEventMaskGesture);
		BTRC_TEL_RELEASE(ev);
		return consumed;
	}
}

static bool btrcDriverResolveKeyCode(const char* name, unsigned short* outCode, const char** outChars) {
	if (name == NULL || name[0] == '\0') {
		return false;
	}
	char low[32];
	size_t n = strlen(name);
	if (n >= sizeof(low)) {
		n = sizeof(low) - 1u;
	}
	for (size_t i = 0u; i < n; i++) {
		low[i] = (char)tolower((unsigned char)name[i]);
	}
	low[n] = '\0';

	*outChars = "";
	if (strcmp(low, "escape") == 0 || strcmp(low, "esc") == 0) { *outCode = kVK_Escape; *outChars = "\x1b"; return true; }
	if (strcmp(low, "return") == 0 || strcmp(low, "enter") == 0) { *outCode = kVK_Return; *outChars = "\r"; return true; }
	if (strcmp(low, "space") == 0 || strcmp(low, " ") == 0) { *outCode = kVK_Space; *outChars = " "; return true; }
	if (strcmp(low, "left") == 0 || strcmp(low, "arrowleft") == 0) { *outCode = kVK_LeftArrow; return true; }
	if (strcmp(low, "right") == 0 || strcmp(low, "arrowright") == 0) { *outCode = kVK_RightArrow; return true; }
	if (strcmp(low, "up") == 0 || strcmp(low, "arrowup") == 0) { *outCode = kVK_UpArrow; return true; }
	if (strcmp(low, "down") == 0 || strcmp(low, "arrowdown") == 0) { *outCode = kVK_DownArrow; return true; }
	if (strcmp(low, "tab") == 0) { *outCode = kVK_Tab; *outChars = "\t"; return true; }
	if (strcmp(low, "backspace") == 0) { *outCode = kVK_Delete; *outChars = "\x7f"; return true; }
	if (strcmp(low, "delete") == 0 || strcmp(low, "forwarddelete") == 0) { *outCode = kVK_ForwardDelete; return true; }
	if (strcmp(low, "home") == 0) { *outCode = kVK_Home; return true; }
	if (strcmp(low, "end") == 0) { *outCode = kVK_End; return true; }
	if (strcmp(low, "page_up") == 0 || strcmp(low, "pageup") == 0) { *outCode = kVK_PageUp; return true; }
	if (strcmp(low, "page_down") == 0 || strcmp(low, "pagedown") == 0) { *outCode = kVK_PageDown; return true; }
	if (strcmp(low, "minus") == 0 || strcmp(low, "-") == 0) { *outCode = kVK_ANSI_Minus; *outChars = "-"; return true; }
	if (strcmp(low, "equal") == 0 || strcmp(low, "=") == 0) { *outCode = kVK_ANSI_Equal; *outChars = "="; return true; }
	if (strcmp(low, "comma") == 0 || strcmp(low, ",") == 0) { *outCode = kVK_ANSI_Comma; *outChars = ","; return true; }
	if (strcmp(low, "period") == 0 || strcmp(low, ".") == 0) { *outCode = kVK_ANSI_Period; *outChars = "."; return true; }
	if (strcmp(low, "slash") == 0 || strcmp(low, "/") == 0) { *outCode = kVK_ANSI_Slash; *outChars = "/"; return true; }
	if (strcmp(low, "backslash") == 0 || strcmp(low, "\\") == 0) { *outCode = kVK_ANSI_Backslash; *outChars = "\\"; return true; }
	if (strcmp(low, "left_bracket") == 0 || strcmp(low, "[") == 0) { *outCode = kVK_ANSI_LeftBracket; *outChars = "["; return true; }
	if (strcmp(low, "right_bracket") == 0 || strcmp(low, "]") == 0) { *outCode = kVK_ANSI_RightBracket; *outChars = "]"; return true; }

	if (n == 1u) {
		char ch = low[0];
		static const struct { char c; unsigned short code; } kMap[] = {
			{'a', kVK_ANSI_A}, {'b', kVK_ANSI_B}, {'c', kVK_ANSI_C}, {'d', kVK_ANSI_D},
			{'e', kVK_ANSI_E}, {'f', kVK_ANSI_F}, {'g', kVK_ANSI_G}, {'h', kVK_ANSI_H},
			{'i', kVK_ANSI_I}, {'j', kVK_ANSI_J}, {'k', kVK_ANSI_K}, {'l', kVK_ANSI_L},
			{'m', kVK_ANSI_M}, {'n', kVK_ANSI_N}, {'o', kVK_ANSI_O}, {'p', kVK_ANSI_P},
			{'q', kVK_ANSI_Q}, {'r', kVK_ANSI_R}, {'s', kVK_ANSI_S}, {'t', kVK_ANSI_T},
			{'u', kVK_ANSI_U}, {'v', kVK_ANSI_V}, {'w', kVK_ANSI_W}, {'x', kVK_ANSI_X},
			{'y', kVK_ANSI_Y}, {'z', kVK_ANSI_Z},
			{'0', kVK_ANSI_0}, {'1', kVK_ANSI_1}, {'2', kVK_ANSI_2}, {'3', kVK_ANSI_3},
			{'4', kVK_ANSI_4}, {'5', kVK_ANSI_5}, {'6', kVK_ANSI_6}, {'7', kVK_ANSI_7},
			{'8', kVK_ANSI_8}, {'9', kVK_ANSI_9},
		};
		for (size_t i = 0u; i < sizeof(kMap) / sizeof(kMap[0]); i++) {
			if (kMap[i].c == ch) {
				*outCode = kMap[i].code;
				*outChars = name;
				return true;
			}
		}
	}
	return false;
}

bool btrcDriverInjectKey(
	int windowIndex,
	const char* keyName,
	unsigned int modifiers,
	const char* text
) {
	@autoreleasepool {
		if (![NSThread isMainThread]) {
			return false;
		}
		NSWindow* win = btrcDriverWindowAt(windowIndex);
		if (win == nil) {
			return false;
		}
		btrcTelemetryRecordInputEvent(1ULL);

		unsigned short code = 0u;
		const char* defaultChars = "";
		bool mapped = btrcDriverResolveKeyCode(keyName, &code, &defaultChars);
		NSString* chars = (text != NULL && text[0] != '\0')
			? [NSString stringWithUTF8String:text]
			: [NSString stringWithUTF8String:defaultChars];
		if (chars == nil) {
			chars = @"";
		}

		NSEventModifierFlags flags = btrcDriverModifierFlags(modifiers);
		NSTimeInterval ts = CACurrentMediaTime();

		bool consumed = false;
		if (mapped) {
			NSEvent* down = [NSEvent keyEventWithType:NSEventTypeKeyDown
				location:NSZeroPoint
				modifierFlags:flags
				timestamp:ts
				windowNumber:win.windowNumber
				context:nil
				characters:chars
				charactersIgnoringModifiers:chars
				isARepeat:NO
				keyCode:code];
			BtrcDriverEvent* downFallback = nil;
			id downObj = down;
			if (down == nil || down.window != win) {
				downFallback = [[BtrcDriverEvent alloc] init];
				downFallback.type = NSEventTypeKeyDown;
				downFallback.window = win;
				downFallback.modifierFlags = flags;
				downFallback.timestamp = ts;
				downFallback.keyCode = code;
				downFallback.isARepeat = NO;
				downObj = downFallback;
			}
			consumed = btrcDispatchThroughLocalMonitors(downObj, NSEventMaskKeyDown);
			BTRC_TEL_RELEASE(downFallback);

			NSEvent* up = [NSEvent keyEventWithType:NSEventTypeKeyUp
				location:NSZeroPoint
				modifierFlags:flags
				timestamp:ts + 0.004
				windowNumber:win.windowNumber
				context:nil
				characters:chars
				charactersIgnoringModifiers:chars
				isARepeat:NO
				keyCode:code];
			BtrcDriverEvent* upFallback = nil;
			id upObj = up;
			if (up == nil || up.window != win) {
				upFallback = [[BtrcDriverEvent alloc] init];
				upFallback.type = NSEventTypeKeyUp;
				upFallback.window = win;
				upFallback.modifierFlags = flags;
				upFallback.timestamp = ts + 0.004;
				upFallback.keyCode = code;
				upFallback.isARepeat = NO;
				upObj = upFallback;
			}
			(void)btrcDispatchThroughLocalMonitors(upObj, NSEventMaskKeyUp);
			BTRC_TEL_RELEASE(upFallback);
		}

		if (!consumed && text != NULL && text[0] != '\0') {
			NSResponder* first = win.firstResponder;
			if ([first isKindOfClass:[NSTextView class]] && ((NSTextView*)first).editable) {
				[(NSTextView*)first insertText:chars replacementRange:NSMakeRange(NSNotFound, 0)];
				consumed = true;
			} else if ([first isKindOfClass:[NSTextField class]] && ((NSTextField*)first).editable) {
				NSTextField* tf = (NSTextField*)first;
				NSString* existing = tf.stringValue != nil ? tf.stringValue : @"";
				tf.stringValue = [existing stringByAppendingString:chars];
				consumed = true;
			}
		}
		return consumed;
	}
}

double btrcDriverMonotonicSeconds(void) {
	return (double)btrcTelNowNs() / 1e9;
}

/* ------------------------------------------------------------------ */
/* Non-blocking Unix domain socket driver thread & off-UI PNG writer   */
/* ------------------------------------------------------------------ */

typedef struct BtrcPendingScreenshot {
	bool active;
	int requestId;
	bool hasRequestId;
	char* path;
	unsigned char* rgba;
	int width;
	int height;
} BtrcPendingScreenshot;

typedef struct BtrcDriverState {
	pthread_mutex_t lock;
	pthread_cond_t responseCond;
	pthread_t thread;
	bool running;
	bool stopRequested;
	int listenFd;
	int wakePipe[2];
	char socketPath[256];
	bool isTcp;
	BtrcDriverWakeCallback wakeCallback;

	char* pendingRequest;
	char* responseJson;
	bool responseReady;
	BtrcPendingScreenshot pendingShot;
} BtrcDriverState;

static BtrcDriverState gDriver = {
	.lock = PTHREAD_MUTEX_INITIALIZER,
	.responseCond = PTHREAD_COND_INITIALIZER,
	.running = false,
	.stopRequested = false,
	.listenFd = -1,
	.wakePipe = {-1, -1},
	.socketPath = {0},
	.isTcp = false,
	.wakeCallback = NULL,
	.pendingRequest = NULL,
	.responseJson = NULL,
	.responseReady = false,
};

static uint64_t btrcDriverFnv1a64(const unsigned char* bytes, size_t len) {
	uint64_t h = 14695981039346656037ULL;
	for (size_t i = 0u; i < len; i++) {
		h ^= (uint64_t)bytes[i];
		h *= 1099511628211ULL;
	}
	return h;
}

static char* btrcDriverWritePngOnWorker(const BtrcPendingScreenshot* shot) {
	@autoreleasepool {
		BtrcJsonBuf j;
		btrcJsonInit(&j, 512u);
		if (shot->rgba == NULL || shot->width <= 0 || shot->height <= 0 || shot->path == NULL || shot->path[0] == '\0') {
			btrcJsonAppendStr(&j, "{\"ok\":false,\"error\":\"invalid screenshot capture\"}");
			return j.data;
		}
		size_t byteCount = (size_t)shot->width * (size_t)shot->height * 4u;
		uint64_t hash = btrcDriverFnv1a64(shot->rgba, byteCount);

		NSBitmapImageRep* rep = [[NSBitmapImageRep alloc]
			initWithBitmapDataPlanes:NULL
			pixelsWide:shot->width
			pixelsHigh:shot->height
			bitsPerSample:8
			samplesPerPixel:4
			hasAlpha:YES
			isPlanar:NO
			colorSpaceName:NSCalibratedRGBColorSpace
			bitmapFormat:NSBitmapFormatAlphaNonpremultiplied
			bytesPerRow:shot->width * 4
			bitsPerPixel:32];
		if (rep == nil || [rep bitmapData] == NULL) {
			BTRC_TEL_RELEASE(rep);
			btrcJsonAppendStr(&j, "{\"ok\":false,\"error\":\"failed to allocate PNG bitmap\"}");
			return j.data;
		}
		memcpy([rep bitmapData], shot->rgba, byteCount);
		NSData* png = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
		BTRC_TEL_RELEASE(rep);
		if (png == nil || png.length == 0u) {
			btrcJsonAppendStr(&j, "{\"ok\":false,\"error\":\"failed to encode PNG\"}");
			return j.data;
		}
		FILE* fp = fopen(shot->path, "wb");
		if (fp == NULL) {
			btrcJsonAppendStr(&j, "{\"ok\":false,\"error\":\"failed to open screenshot output path\"}");
			return j.data;
		}
		size_t written = fwrite(png.bytes, 1u, (size_t)png.length, fp);
		int rc = fclose(fp);
		if (written != (size_t)png.length || rc != 0) {
			btrcJsonAppendStr(&j, "{\"ok\":false,\"error\":\"failed to write PNG file\"}");
			return j.data;
		}

		btrcJsonAppendStr(&j, "{");
		if (shot->hasRequestId) {
			btrcJsonAppendFmt(&j, "\"id\":%d,", shot->requestId);
		}
		btrcJsonAppendStr(&j, "\"ok\":true,\"path\":");
		btrcJsonAppendEscaped(&j, shot->path);
		btrcJsonAppendFmt(
			&j,
			",\"width\":%d,\"height\":%d,\"hash\":\"%016llx\"}",
			shot->width,
			shot->height,
			(unsigned long long)hash
		);
		return j.data;
	}
}

static bool btrcDriverWriteAll(int fd, const char* data, size_t len) {
	size_t off = 0u;
	while (off < len) {
		ssize_t n = write(fd, data + off, len - off);
		if (n < 0) {
			if (errno == EINTR) {
				continue;
			}
			if (errno == EAGAIN || errno == EWOULDBLOCK) {
				struct pollfd pfd;
				pfd.fd = fd;
				pfd.events = POLLOUT;
				pfd.revents = 0;
				if (poll(&pfd, 1, 1000) <= 0) {
					return false;
				}
				continue;
			}
			return false;
		}
		off += (size_t)n;
	}
	return true;
}

static char* btrcDriverDispatchLine(const char* line) {
	pthread_mutex_lock(&gDriver.lock);
	if (gDriver.stopRequested) {
		pthread_mutex_unlock(&gDriver.lock);
		return strdup("{\"ok\":false,\"error\":\"driver stopping\"}");
	}
	free(gDriver.pendingRequest);
	gDriver.pendingRequest = strdup(line);
	free(gDriver.responseJson);
	gDriver.responseJson = NULL;
	gDriver.responseReady = false;
	gDriver.pendingShot.active = false;
	BtrcDriverWakeCallback wakeCb = gDriver.wakeCallback;
	pthread_mutex_unlock(&gDriver.lock);

	if (wakeCb != NULL) {
		dispatch_async(dispatch_get_main_queue(), ^{
			wakeCb();
		});
	} else {
		return strdup("{\"ok\":false,\"error\":\"no driver wake callback registered\"}");
	}

	pthread_mutex_lock(&gDriver.lock);
	while (!gDriver.responseReady && !gDriver.stopRequested) {
		struct timespec ts;
		clock_gettime(CLOCK_REALTIME, &ts);
		ts.tv_nsec += 50000000L;
		if (ts.tv_nsec >= 1000000000L) {
			ts.tv_sec += 1;
			ts.tv_nsec -= 1000000000L;
		}
		pthread_cond_timedwait(&gDriver.responseCond, &gDriver.lock, &ts);
	}
	bool hasShot = gDriver.pendingShot.active;
	BtrcPendingScreenshot shot = gDriver.pendingShot;
	memset(&gDriver.pendingShot, 0, sizeof(gDriver.pendingShot));
	char* resp = gDriver.responseJson;
	gDriver.responseJson = NULL;
	gDriver.responseReady = false;
	pthread_mutex_unlock(&gDriver.lock);

	if (hasShot) {
		free(resp);
		resp = btrcDriverWritePngOnWorker(&shot);
		free(shot.path);
		free(shot.rgba);
	}
	if (resp == NULL) {
		resp = strdup("{\"ok\":false,\"error\":\"driver closed before response\"}");
	}
	return resp;
}

static void btrcDriverHandleClient(int clientFd) {
	size_t cap = 4096u;
	size_t len = 0u;
	char* buf = (char*)malloc(cap);
	if (buf == NULL) {
		return;
	}

	while (true) {
		pthread_mutex_lock(&gDriver.lock);
		bool stopping = gDriver.stopRequested;
		int wakeFd = gDriver.wakePipe[0];
		pthread_mutex_unlock(&gDriver.lock);
		if (stopping) {
			break;
		}

		struct pollfd pfds[2];
		pfds[0].fd = clientFd;
		pfds[0].events = POLLIN;
		pfds[0].revents = 0;
		pfds[1].fd = wakeFd;
		pfds[1].events = POLLIN;
		pfds[1].revents = 0;

		int pr = poll(pfds, 2, 100);
		if (pr < 0) {
			if (errno == EINTR) {
				continue;
			}
			break;
		}
		if ((pfds[1].revents & POLLIN) != 0) {
			break;
		}
		if ((pfds[0].revents & (POLLERR | POLLNVAL)) != 0) {
			break;
		}
		if ((pfds[0].revents & (POLLIN | POLLHUP)) == 0) {
			continue;
		}

		if (len + 4096u >= cap) {
			if (cap >= (4u * 1024u * 1024u)) {
				break;
			}
			size_t nextCap = cap * 2u;
			char* grown = (char*)realloc(buf, nextCap);
			if (grown == NULL) {
				break;
			}
			buf = grown;
			cap = nextCap;
		}

		ssize_t n = read(clientFd, buf + len, cap - len - 1u);
		if (n < 0) {
			if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) {
				continue;
			}
			break;
		}
		if (n == 0) {
			break;
		}
		len += (size_t)n;
		buf[len] = '\0';

		size_t start = 0u;
		while (start < len) {
			char* nl = (char*)memchr(buf + start, '\n', len - start);
			if (nl == NULL) {
				break;
			}
			*nl = '\0';
			size_t lineLen = (size_t)(nl - (buf + start));
			if (lineLen > 0u && buf[start + lineLen - 1u] == '\r') {
				buf[start + lineLen - 1u] = '\0';
			}
			if (buf[start] != '\0') {
				char* reply = btrcDriverDispatchLine(buf + start);
				if (reply != NULL) {
					size_t rlen = strlen(reply);
					bool ok = btrcDriverWriteAll(clientFd, reply, rlen) && btrcDriverWriteAll(clientFd, "\n", 1u);
					free(reply);
					if (!ok) {
						free(buf);
						return;
					}
				}
			}
			start = (size_t)(nl - buf) + 1u;
		}
		if (start > 0u) {
			if (start < len) {
				memmove(buf, buf + start, len - start);
			}
			len -= start;
			buf[len] = '\0';
		}
	}

	free(buf);
}

static void* btrcDriverThreadMain(void* unused) {
	(void)unused;
	while (true) {
		pthread_mutex_lock(&gDriver.lock);
		bool stopping = gDriver.stopRequested;
		int listenFd = gDriver.listenFd;
		int wakeFd = gDriver.wakePipe[0];
		pthread_mutex_unlock(&gDriver.lock);
		if (stopping || listenFd < 0) {
			break;
		}

		struct pollfd pfds[2];
		pfds[0].fd = listenFd;
		pfds[0].events = POLLIN;
		pfds[0].revents = 0;
		pfds[1].fd = wakeFd;
		pfds[1].events = POLLIN;
		pfds[1].revents = 0;

		int pr = poll(pfds, 2, 100);
		if (pr < 0) {
			if (errno == EINTR) {
				continue;
			}
			break;
		}
		if ((pfds[1].revents & POLLIN) != 0) {
			break;
		}
		if ((pfds[0].revents & POLLIN) != 0) {
			int clientFd = accept(listenFd, NULL, NULL);
			if (clientFd >= 0) {
				int flags = fcntl(clientFd, F_GETFL, 0);
				if (flags >= 0) {
					(void)fcntl(clientFd, F_SETFL, flags | O_NONBLOCK);
				}
				btrcDriverHandleClient(clientFd);
				close(clientFd);
			}
		}
	}
	return NULL;
}

static bool btrcDriverParseTcpEndpoint(const char* endpoint, char* outHost, size_t hostCap, uint16_t* outPort) {
	if (endpoint == NULL || strncmp(endpoint, "tcp://", 6u) != 0) {
		return false;
	}
	const char* rest = endpoint + 6u;
	const char* colon = strrchr(rest, ':');
	if (colon == NULL || colon == rest || colon[1] == '\0') {
		return false;
	}
	size_t hostLen = (size_t)(colon - rest);
	if (hostLen >= hostCap) {
		return false;
	}
	memcpy(outHost, rest, hostLen);
	outHost[hostLen] = '\0';
	char* endPtr = NULL;
	unsigned long port = strtoul(colon + 1, &endPtr, 10);
	if (endPtr == NULL || *endPtr != '\0' || port > 65535UL) {
		return false;
	}
	*outPort = (uint16_t)port;
	return true;
}

bool btrcDriverStart(const char* socketPath, BtrcDriverWakeCallback wakeCallback) {
	if (socketPath == NULL || socketPath[0] == '\0' || wakeCallback == NULL) {
		return false;
	}
	char tcpHost[128];
	uint16_t tcpPort = 0u;
	bool useTcp = btrcDriverParseTcpEndpoint(socketPath, tcpHost, sizeof(tcpHost), &tcpPort);
	if (!useTcp && strlen(socketPath) >= sizeof(((struct sockaddr_un*)0)->sun_path)) {
		return false;
	}

	btrcDriverInstallMonitorHook();

	pthread_mutex_lock(&gDriver.lock);
	if (gDriver.running) {
		pthread_mutex_unlock(&gDriver.lock);
		return true;
	}

	if (pipe(gDriver.wakePipe) != 0) {
		pthread_mutex_unlock(&gDriver.lock);
		return false;
	}
	(void)fcntl(gDriver.wakePipe[0], F_SETFL, O_NONBLOCK);
	(void)fcntl(gDriver.wakePipe[1], F_SETFL, O_NONBLOCK);

	int fd = -1;
	if (useTcp) {
		fd = socket(AF_INET, SOCK_STREAM, 0);
		if (fd >= 0) {
			int one = 1;
			(void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, (socklen_t)sizeof(one));
			int fl = fcntl(fd, F_GETFL, 0);
			if (fl >= 0) {
				(void)fcntl(fd, F_SETFL, fl | O_NONBLOCK);
			}
			struct sockaddr_in addr;
			memset(&addr, 0, sizeof(addr));
			addr.sin_family = AF_INET;
			addr.sin_port = htons(tcpPort);
			if (strcmp(tcpHost, "localhost") == 0) {
				addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
			} else if (inet_pton(AF_INET, tcpHost, &addr.sin_addr) != 1) {
				close(fd);
				fd = -1;
			}
			if (fd >= 0 && (bind(fd, (struct sockaddr*)&addr, (socklen_t)sizeof(addr)) != 0 || listen(fd, 8) != 0)) {
				close(fd);
				fd = -1;
			}
		}
	} else {
		fd = socket(AF_UNIX, SOCK_STREAM, 0);
		if (fd >= 0) {
			int fl = fcntl(fd, F_GETFL, 0);
			if (fl >= 0) {
				(void)fcntl(fd, F_SETFL, fl | O_NONBLOCK);
			}
			(void)unlink(socketPath);
			struct sockaddr_un addr;
			memset(&addr, 0, sizeof(addr));
			addr.sun_family = AF_UNIX;
			strncpy(addr.sun_path, socketPath, sizeof(addr.sun_path) - 1u);
			if (bind(fd, (struct sockaddr*)&addr, (socklen_t)sizeof(addr)) != 0 || listen(fd, 8) != 0) {
				close(fd);
				fd = -1;
			} else {
				(void)chmod(socketPath, 0600);
			}
		}
	}
	if (fd < 0) {
		close(gDriver.wakePipe[0]);
		close(gDriver.wakePipe[1]);
		gDriver.wakePipe[0] = -1;
		gDriver.wakePipe[1] = -1;
		pthread_mutex_unlock(&gDriver.lock);
		return false;
	}

	gDriver.listenFd = fd;
	gDriver.isTcp = useTcp;
	strncpy(gDriver.socketPath, socketPath, sizeof(gDriver.socketPath) - 1u);
	gDriver.socketPath[sizeof(gDriver.socketPath) - 1u] = '\0';
	gDriver.wakeCallback = wakeCallback;
	gDriver.stopRequested = false;
	gDriver.responseReady = false;

	int err = pthread_create(&gDriver.thread, NULL, btrcDriverThreadMain, NULL);
	if (err != 0) {
		close(fd);
		if (!useTcp) {
			(void)unlink(socketPath);
		}
		close(gDriver.wakePipe[0]);
		close(gDriver.wakePipe[1]);
		gDriver.listenFd = -1;
		gDriver.isTcp = false;
		gDriver.wakePipe[0] = -1;
		gDriver.wakePipe[1] = -1;
		gDriver.socketPath[0] = '\0';
		gDriver.wakeCallback = NULL;
		pthread_mutex_unlock(&gDriver.lock);
		return false;
	}
	gDriver.running = true;
	pthread_mutex_unlock(&gDriver.lock);
	return true;
}

void btrcDriverStop(void) {
	pthread_mutex_lock(&gDriver.lock);
	if (!gDriver.running) {
		pthread_mutex_unlock(&gDriver.lock);
		return;
	}
	gDriver.stopRequested = true;
	gDriver.wakeCallback = NULL;
	pthread_cond_broadcast(&gDriver.responseCond);
	if (gDriver.wakePipe[1] >= 0) {
		char b = 'q';
		ssize_t ignored = write(gDriver.wakePipe[1], &b, 1u);
		(void)ignored;
	}
	pthread_t tid = gDriver.thread;
	gDriver.running = false;
	pthread_mutex_unlock(&gDriver.lock);

	pthread_join(tid, NULL);

	pthread_mutex_lock(&gDriver.lock);
	if (gDriver.listenFd >= 0) {
		close(gDriver.listenFd);
		gDriver.listenFd = -1;
	}
	if (gDriver.wakePipe[0] >= 0) {
		close(gDriver.wakePipe[0]);
		gDriver.wakePipe[0] = -1;
	}
	if (gDriver.wakePipe[1] >= 0) {
		close(gDriver.wakePipe[1]);
		gDriver.wakePipe[1] = -1;
	}
	if (gDriver.socketPath[0] != '\0') {
		if (!gDriver.isTcp) {
			(void)unlink(gDriver.socketPath);
		}
		gDriver.socketPath[0] = '\0';
	}
	gDriver.isTcp = false;
	free(gDriver.pendingRequest);
	gDriver.pendingRequest = NULL;
	free(gDriver.responseJson);
	gDriver.responseJson = NULL;
	free(gDriver.pendingShot.path);
	free(gDriver.pendingShot.rgba);
	memset(&gDriver.pendingShot, 0, sizeof(gDriver.pendingShot));
	gDriver.responseReady = false;
	pthread_mutex_unlock(&gDriver.lock);
}

bool btrcDriverIsRunning(void) {
	pthread_mutex_lock(&gDriver.lock);
	bool r = gDriver.running;
	pthread_mutex_unlock(&gDriver.lock);
	return r;
}

BtrcTelemetryBuffer* btrcDriverTakePendingRequest(void) {
	pthread_mutex_lock(&gDriver.lock);
	char* req = gDriver.pendingRequest;
	gDriver.pendingRequest = NULL;
	pthread_mutex_unlock(&gDriver.lock);
	if (req == NULL) {
		return NULL;
	}
	BtrcTelemetryBuffer* out = (BtrcTelemetryBuffer*)malloc(sizeof(BtrcTelemetryBuffer));
	if (out == NULL) {
		free(req);
		return NULL;
	}
	out->data = req;
	out->length = strlen(req);
	return out;
}

void btrcDriverCompleteResponse(const char* jsonResponse) {
	pthread_mutex_lock(&gDriver.lock);
	free(gDriver.responseJson);
	gDriver.responseJson = strdup(jsonResponse != NULL ? jsonResponse : "{\"ok\":true}");
	gDriver.pendingShot.active = false;
	gDriver.responseReady = true;
	pthread_cond_broadcast(&gDriver.responseCond);
	pthread_mutex_unlock(&gDriver.lock);
}

void btrcDriverCompleteScreenshotResponse(
	int requestId,
	bool hasRequestId,
	const char* path,
	const unsigned char* rgba,
	int width,
	int height
) {
	unsigned char* copy = NULL;
	char* pathCopy = NULL;
	if (rgba != NULL && width > 0 && height > 0 && path != NULL && path[0] != '\0') {
		size_t byteCount = (size_t)width * (size_t)height * 4u;
		copy = (unsigned char*)malloc(byteCount);
		pathCopy = strdup(path);
		if (copy != NULL && pathCopy != NULL) {
			memcpy(copy, rgba, byteCount);
		} else {
			free(copy);
			free(pathCopy);
			copy = NULL;
			pathCopy = NULL;
		}
	}

	pthread_mutex_lock(&gDriver.lock);
	free(gDriver.pendingShot.path);
	free(gDriver.pendingShot.rgba);
	memset(&gDriver.pendingShot, 0, sizeof(gDriver.pendingShot));
	if (copy != NULL && pathCopy != NULL) {
		gDriver.pendingShot.active = true;
		gDriver.pendingShot.requestId = requestId;
		gDriver.pendingShot.hasRequestId = hasRequestId;
		gDriver.pendingShot.path = pathCopy;
		gDriver.pendingShot.rgba = copy;
		gDriver.pendingShot.width = width;
		gDriver.pendingShot.height = height;
	} else {
		free(gDriver.responseJson);
		gDriver.responseJson = strdup("{\"ok\":false,\"error\":\"screenshot capture failed\"}");
	}
	gDriver.responseReady = true;
	pthread_cond_broadcast(&gDriver.responseCond);
	pthread_mutex_unlock(&gDriver.lock);
}

void btrcMacOSUiDestroyDispatch(BtrcMacOSUiDestroyFn destroyFn, void* obj) {
	if (destroyFn == NULL) { return; }
	dispatch_async(dispatch_get_main_queue(), ^{
		destroyFn(obj);
	});
}
