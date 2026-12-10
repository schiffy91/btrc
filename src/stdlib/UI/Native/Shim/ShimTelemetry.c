#if defined(__linux__) || defined(__ANDROID__)
#ifndef _GNU_SOURCE
#define _GNU_SOURCE 1
#endif
#elif defined(__APPLE__)
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE 1
#endif
#endif

#if defined(_WIN32)
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0601
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#if defined(__has_include)
#if __has_include(<afunix.h>)
#include <afunix.h>
#define BTRC_SHIM_WIN_HAS_AFUNIX 1
#endif
#endif
#include <windows.h>
#else
#include <arpa/inet.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>
#if defined(__APPLE__)
#include <TargetConditionals.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#elif defined(__linux__) || defined(__ANDROID__)
#include <sys/ucontext.h>
#endif
#endif

#include "ShimTelemetry.h"

#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "../../../../runtime/gpu/gpu_telemetry_bridge.h"

#define BTRC_SHIM_TEL_RING_CAP 2048u
#define BTRC_SHIM_TEL_MAX_HITCH_SAMPLES 16u
#define BTRC_SHIM_TEL_MAX_STACK_FRAMES 24u
#define BTRC_SHIM_TEL_WATCHDOG_POLL_MS 5u
#define BTRC_SHIM_TEL_WATCHDOG_POLL_NS 5000000ULL

struct BtrcShimTelemetryBuffer {
	char* data;
	size_t length;
};

/* ------------------------------------------------------------------ */
/* Portable primitives: mutex, condvar, monotonic clock, strdup        */
/* ------------------------------------------------------------------ */

#if defined(_WIN32)
typedef SRWLOCK BtrcShimMutex;
typedef CONDITION_VARIABLE BtrcShimCond;
typedef HANDLE BtrcShimThread;
#define BTRC_SHIM_MUTEX_INIT SRWLOCK_INIT
#define BTRC_SHIM_COND_INIT CONDITION_VARIABLE_INIT

static void btrcShimMutexLock(BtrcShimMutex* m) { AcquireSRWLockExclusive(m); }
static void btrcShimMutexUnlock(BtrcShimMutex* m) { ReleaseSRWLockExclusive(m); }
static void btrcShimCondBroadcast(BtrcShimCond* c) { WakeAllConditionVariable(c); }
static void btrcShimCondTimedWaitMs(BtrcShimCond* c, BtrcShimMutex* m, unsigned int ms) {
	(void)SleepConditionVariableSRW(c, m, (DWORD)ms, 0u);
}

static uint64_t btrcShimNowNs(void) {
	static LARGE_INTEGER freq = {0};
	if (freq.QuadPart == 0) {
		QueryPerformanceFrequency(&freq);
	}
	LARGE_INTEGER counter;
	QueryPerformanceCounter(&counter);
	if (freq.QuadPart <= 0) {
		return (uint64_t)GetTickCount64() * 1000000ULL;
	}
	uint64_t q = (uint64_t)counter.QuadPart;
	uint64_t f = (uint64_t)freq.QuadPart;
	return (q / f) * 1000000000ULL + ((q % f) * 1000000000ULL) / f;
}

static int btrcShimPid(void) { return (int)GetCurrentProcessId(); }
#else
typedef pthread_mutex_t BtrcShimMutex;
typedef pthread_cond_t BtrcShimCond;
typedef pthread_t BtrcShimThread;
#define BTRC_SHIM_MUTEX_INIT PTHREAD_MUTEX_INITIALIZER
#define BTRC_SHIM_COND_INIT PTHREAD_COND_INITIALIZER

static void btrcShimMutexLock(BtrcShimMutex* m) { pthread_mutex_lock(m); }
static void btrcShimMutexUnlock(BtrcShimMutex* m) { pthread_mutex_unlock(m); }
static void btrcShimCondBroadcast(BtrcShimCond* c) { pthread_cond_broadcast(c); }
static void btrcShimCondTimedWaitMs(BtrcShimCond* c, BtrcShimMutex* m, unsigned int ms) {
	struct timespec ts;
	clock_gettime(CLOCK_REALTIME, &ts);
	ts.tv_sec += (time_t)(ms / 1000u);
	ts.tv_nsec += (long)(ms % 1000u) * 1000000L;
	if (ts.tv_nsec >= 1000000000L) {
		ts.tv_sec += 1;
		ts.tv_nsec -= 1000000000L;
	}
	pthread_cond_timedwait(c, m, &ts);
}

static uint64_t btrcShimNowNs(void) {
#if defined(CLOCK_MONOTONIC_RAW)
	struct timespec ts;
	if (clock_gettime(CLOCK_MONOTONIC_RAW, &ts) == 0) {
		return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
	}
#endif
	struct timespec mono;
	if (clock_gettime(CLOCK_MONOTONIC, &mono) == 0) {
		return (uint64_t)mono.tv_sec * 1000000000ULL + (uint64_t)mono.tv_nsec;
	}
	return 0ULL;
}

static int btrcShimPid(void) { return (int)getpid(); }
#endif

static char* btrcShimStrdup(const char* src) {
	if (src == NULL) {
		return NULL;
	}
	size_t len = strlen(src);
	char* copy = (char*)malloc(len + 1u);
	if (copy != NULL) {
		memcpy(copy, src, len + 1u);
	}
	return copy;
}

/* ------------------------------------------------------------------ */
/* Growable JSON writer & telemetry buffer                            */
/* ------------------------------------------------------------------ */

typedef struct BtrcShimJsonBuf {
	char* data;
	size_t len;
	size_t cap;
	bool failed;
} BtrcShimJsonBuf;

static void btrcShimJsonInit(BtrcShimJsonBuf* buf, size_t initialCap) {
	buf->cap = initialCap > 64u ? initialCap : 64u;
	buf->data = (char*)malloc(buf->cap);
	buf->len = 0u;
	buf->failed = (buf->data == NULL);
	if (buf->data != NULL) {
		buf->data[0] = '\0';
	}
}

static bool btrcShimJsonReserve(BtrcShimJsonBuf* buf, size_t extra) {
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

static void btrcShimJsonAppendRaw(BtrcShimJsonBuf* buf, const char* text, size_t count) {
	if (!btrcShimJsonReserve(buf, count)) {
		return;
	}
	memcpy(buf->data + buf->len, text, count);
	buf->len += count;
	buf->data[buf->len] = '\0';
}

static void btrcShimJsonAppendStr(BtrcShimJsonBuf* buf, const char* text) {
	if (text == NULL) {
		return;
	}
	btrcShimJsonAppendRaw(buf, text, strlen(text));
}

static void btrcShimJsonAppendFmt(BtrcShimJsonBuf* buf, const char* fmt, ...) {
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
	if (!btrcShimJsonReserve(buf, (size_t)needed)) {
		va_end(copy);
		return;
	}
	vsnprintf(buf->data + buf->len, (size_t)needed + 1u, fmt, copy);
	va_end(copy);
	buf->len += (size_t)needed;
}

static void btrcShimJsonAppendEscaped(BtrcShimJsonBuf* buf, const char* text) {
	btrcShimJsonAppendRaw(buf, "\"", 1u);
	if (text != NULL) {
		for (const unsigned char* p = (const unsigned char*)text; *p != '\0'; p++) {
			unsigned char c = *p;
			if (c == '"') {
				btrcShimJsonAppendRaw(buf, "\\\"", 2u);
			} else if (c == '\\') {
				btrcShimJsonAppendRaw(buf, "\\\\", 2u);
			} else if (c == '\b') {
				btrcShimJsonAppendRaw(buf, "\\b", 2u);
			} else if (c == '\f') {
				btrcShimJsonAppendRaw(buf, "\\f", 2u);
			} else if (c == '\n') {
				btrcShimJsonAppendRaw(buf, "\\n", 2u);
			} else if (c == '\r') {
				btrcShimJsonAppendRaw(buf, "\\r", 2u);
			} else if (c == '\t') {
				btrcShimJsonAppendRaw(buf, "\\t", 2u);
			} else if (c < 0x20u) {
				btrcShimJsonAppendFmt(buf, "\\u%04x", (unsigned int)c);
			} else {
				char ch = (char)c;
				btrcShimJsonAppendRaw(buf, &ch, 1u);
			}
		}
	}
	btrcShimJsonAppendRaw(buf, "\"", 1u);
}

static BtrcShimTelemetryBuffer* btrcShimJsonIntoBuffer(BtrcShimJsonBuf* buf) {
	if (buf->failed || buf->data == NULL) {
		free(buf->data);
		buf->data = NULL;
		return NULL;
	}
	BtrcShimTelemetryBuffer* out = (BtrcShimTelemetryBuffer*)malloc(sizeof(BtrcShimTelemetryBuffer));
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

const char* btrcShimTelemetryBufferText(const BtrcShimTelemetryBuffer* buffer) {
	return (buffer != NULL && buffer->data != NULL) ? buffer->data : "";
}

void btrcShimTelemetryBufferRelease(BtrcShimTelemetryBuffer* buffer) {
	if (buffer == NULL) {
		return;
	}
	free(buffer->data);
	free(buffer);
}

/* ------------------------------------------------------------------ */
/* Thread-safe UI-thread posted work queue (`btrcShimPost`)            */
/* ------------------------------------------------------------------ */

typedef struct BtrcShimPostedItem {
	BtrcShimPostedFn fn;
	void* context;
} BtrcShimPostedItem;

typedef struct BtrcShimPostQueue {
	BtrcShimMutex lock;
	BtrcShimPostedItem* items;
	size_t head;
	size_t count;
	size_t capacity;
	BtrcShimWakeFn wakeFn;
} BtrcShimPostQueue;

static BtrcShimPostQueue gPostQueue = {
	.lock = BTRC_SHIM_MUTEX_INIT,
	.items = NULL,
	.head = 0u,
	.count = 0u,
	.capacity = 0u,
	.wakeFn = NULL,
};

void btrcShimTelemetrySetWakeFn(BtrcShimWakeFn wakeFn) {
	btrcShimMutexLock(&gPostQueue.lock);
	gPostQueue.wakeFn = wakeFn;
	btrcShimMutexUnlock(&gPostQueue.lock);
}

bool btrcShimPost(BtrcShimPostedFn fn, void* context) {
	if (fn == NULL) {
		return false;
	}
	BtrcShimWakeFn wake = NULL;
	btrcShimMutexLock(&gPostQueue.lock);
	if (gPostQueue.count == gPostQueue.capacity) {
		size_t nextCap = gPostQueue.capacity == 0u ? 64u : gPostQueue.capacity * 2u;
		if (nextCap > 65536u) {
			btrcShimMutexUnlock(&gPostQueue.lock);
			return false;
		}
		BtrcShimPostedItem* grown = (BtrcShimPostedItem*)malloc(nextCap * sizeof(BtrcShimPostedItem));
		if (grown == NULL) {
			btrcShimMutexUnlock(&gPostQueue.lock);
			return false;
		}
		for (size_t i = 0u; i < gPostQueue.count; i++) {
			grown[i] = gPostQueue.items[(gPostQueue.head + i) % gPostQueue.capacity];
		}
		free(gPostQueue.items);
		gPostQueue.items = grown;
		gPostQueue.head = 0u;
		gPostQueue.capacity = nextCap;
	}
	size_t slot = (gPostQueue.head + gPostQueue.count) % gPostQueue.capacity;
	gPostQueue.items[slot].fn = fn;
	gPostQueue.items[slot].context = context;
	gPostQueue.count++;
	wake = gPostQueue.wakeFn;
	btrcShimMutexUnlock(&gPostQueue.lock);

	if (wake != NULL) {
		(void)wake();
	}
	return true;
}

int btrcShimPendingPostedCount(void) {
	btrcShimMutexLock(&gPostQueue.lock);
	int count = (int)gPostQueue.count;
	btrcShimMutexUnlock(&gPostQueue.lock);
	return count;
}

/* Forward declaration so draining on the UI thread captures the UI thread handle/id. */
static void btrcShimTelCaptureCurrentUiThread(void);

int btrcShimDrainPosted(int maxItems) {
	btrcShimTelCaptureCurrentUiThread();
	int limit = maxItems <= 0 ? 64 : maxItems;
	int ran = 0;
	while (ran < limit) {
		BtrcShimPostedItem item = {NULL, NULL};
		btrcShimMutexLock(&gPostQueue.lock);
		if (gPostQueue.count > 0u) {
			item = gPostQueue.items[gPostQueue.head];
			gPostQueue.head = (gPostQueue.head + 1u) % gPostQueue.capacity;
			gPostQueue.count--;
		}
		btrcShimMutexUnlock(&gPostQueue.lock);
		if (item.fn == NULL) {
			break;
		}
		item.fn(item.context);
		ran++;
	}
	return ran;
}

void btrcShimUiDestroyDispatch(BtrcShimUiDestroyFn destroyFn, void* obj) {
	if (destroyFn == NULL) {
		return;
	}
	if (!btrcShimPost(destroyFn, obj)) {
		destroyFn(obj);
	}
}

/* ------------------------------------------------------------------ */
/* Portable Game-Dev Telemetry Engine                                 */
/* ------------------------------------------------------------------ */

typedef struct BtrcShimHitchSample {
	double timestampMs;
	double durationMs;
	size_t frameCount;
	char frames[BTRC_SHIM_TEL_MAX_STACK_FRAMES][160];
} BtrcShimHitchSample;

typedef struct BtrcShimTelemetryState {
	BtrcShimMutex lock;
	BtrcShimCond stopCond;
	BtrcShimCond sampleDoneCond;
	BtrcShimThread watchdogThread;
	bool threadRunning;
	bool stopRequested;
	int hitchSampleInFlight;
	atomic_int active;
	uint64_t startNs;

	/* UI thread identity for mid-hitch stack sampling */
#if defined(_WIN32)
	HANDLE mainThreadHandle;
	DWORD mainThreadId;
#elif defined(__APPLE__)
	thread_port_t mainMachThread;
#else
	pthread_t mainPthread;
	bool hasMainPthread;
#endif

	atomic_uint_fast64_t pingSeq;
	atomic_uint_fast64_t pingSentNs;
	atomic_int pingInFlight;
	atomic_int hitchSampled;

	uint64_t hitches16Ms;
	uint64_t hitches33Ms;
	uint64_t hitches100Ms;
	uint64_t hitches500Ms;
	double maxHitchMs;
	BtrcShimHitchSample hitchSamples[BTRC_SHIM_TEL_MAX_HITCH_SAMPLES];
	size_t hitchSampleCount;
	size_t hitchSampleWrite;

	/* 2,048-frame GPU pacing, execution & drawable-acquire ring buffers */
	double presentIntervalsMs[BTRC_SHIM_TEL_RING_CAP];
	size_t presentCount;
	size_t presentWrite;
	double lastPresentedSec;
	uint64_t frameCount;
	uint64_t droppedVsyncs;

	double gpuExecMs[BTRC_SHIM_TEL_RING_CAP];
	size_t gpuExecCount;
	size_t gpuExecWrite;
	uint64_t gpuErrorCount;

	double nextDrawableWaitMs[BTRC_SHIM_TEL_RING_CAP];
	size_t nextDrawableWaitCount;
	size_t nextDrawableWaitWrite;
	uint64_t nextDrawableWaitMaxNs;
	uint64_t drawableRetries;

	atomic_uint_fast64_t gpuAllocatedBytes;
	atomic_uint_fast64_t inputEventsReceived;
	double displayRefreshHz;
	BtrcShimRefreshHzFn refreshHzFn;
} BtrcShimTelemetryState;

static BtrcShimTelemetryState gTel = {
	.lock = BTRC_SHIM_MUTEX_INIT,
	.stopCond = BTRC_SHIM_COND_INIT,
	.sampleDoneCond = BTRC_SHIM_COND_INIT,
	.threadRunning = false,
	.stopRequested = false,
	.hitchSampleInFlight = 0,
	.active = 0,
	.startNs = 0ULL,
#if defined(_WIN32)
	.mainThreadHandle = NULL,
	.mainThreadId = 0u,
#elif defined(__APPLE__)
	.mainMachThread = MACH_PORT_NULL,
#else
	.hasMainPthread = false,
#endif
	.pingSeq = 0ULL,
	.pingSentNs = 0ULL,
	.pingInFlight = 0,
	.hitchSampled = 0,
	.displayRefreshHz = 60.0,
	.refreshHzFn = NULL,
};

void btrcShimTelemetrySetRefreshHzFn(BtrcShimRefreshHzFn refreshFn) {
	btrcShimMutexLock(&gTel.lock);
	gTel.refreshHzFn = refreshFn;
	btrcShimMutexUnlock(&gTel.lock);
}

static void btrcShimTelCaptureCurrentUiThread(void) {
	btrcShimMutexLock(&gTel.lock);
#if defined(_WIN32)
	DWORD tid = GetCurrentThreadId();
	if (gTel.mainThreadHandle == NULL || gTel.mainThreadId != tid) {
		HANDLE dup = NULL;
		if (DuplicateHandle(
				GetCurrentProcess(),
				GetCurrentThread(),
				GetCurrentProcess(),
				&dup,
				THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION,
				FALSE,
				0u
			)) {
			if (gTel.mainThreadHandle != NULL) {
				CloseHandle(gTel.mainThreadHandle);
			}
			gTel.mainThreadHandle = dup;
			gTel.mainThreadId = tid;
		}
	}
#elif defined(__APPLE__)
	if (gTel.mainMachThread == MACH_PORT_NULL) {
		gTel.mainMachThread = mach_thread_self();
	}
#else
	gTel.mainPthread = pthread_self();
	gTel.hasMainPthread = true;
#endif
	btrcShimMutexUnlock(&gTel.lock);
}

static double btrcShimTelQueryDisplayRefreshHz(void) {
	btrcShimMutexLock(&gTel.lock);
	BtrcShimRefreshHzFn fn = gTel.refreshHzFn;
	double cached = gTel.displayRefreshHz;
	btrcShimMutexUnlock(&gTel.lock);

	if (fn != NULL) {
		double hz = fn();
		if (isfinite(hz) && hz > 0.0) {
			return hz;
		}
	}
#if defined(_WIN32)
	DEVMODEW dm;
	memset(&dm, 0, sizeof(dm));
	dm.dmSize = (WORD)sizeof(dm);
	if (EnumDisplaySettingsW(NULL, ENUM_CURRENT_SETTINGS, &dm) && dm.dmDisplayFrequency > 1u) {
		return (double)dm.dmDisplayFrequency;
	}
#endif
	return (isfinite(cached) && cached > 0.0) ? cached : 60.0;
}

/* ------------------------------------------------------------------ */
/* Platform stack sampling (> 100 ms hitches)                         */
/* ------------------------------------------------------------------ */

#if defined(__linux__) || defined(__ANDROID__)
typedef struct BtrcLinuxSignalSample {
	atomic_int state; /* 0=idle, 1=armed, 2=done */
	size_t count;
	uintptr_t pcs[BTRC_SHIM_TEL_MAX_STACK_FRAMES];
} BtrcLinuxSignalSample;

static BtrcLinuxSignalSample gLinuxSigSample = {.state = 0, .count = 0u};
static bool gLinuxSigInstalled = false;
static struct sigaction gLinuxPrevSigAction;

static void btrcShimLinuxSampleHandler(int signo, siginfo_t* info, void* uctxPtr) {
	(void)signo;
	(void)info;
	if (atomic_load_explicit(&gLinuxSigSample.state, memory_order_acquire) != 1) {
		return;
	}
	size_t count = 0u;
	if (uctxPtr != NULL) {
		const ucontext_t* uc = (const ucontext_t*)uctxPtr;
		uintptr_t pc = 0u;
		uintptr_t fp = 0u;
		uintptr_t sp = 0u;
		uintptr_t lr = 0u;
#if defined(__x86_64__)
		pc = (uintptr_t)uc->uc_mcontext.gregs[REG_RIP];
		fp = (uintptr_t)uc->uc_mcontext.gregs[REG_RBP];
		sp = (uintptr_t)uc->uc_mcontext.gregs[REG_RSP];
#elif defined(__aarch64__)
		pc = (uintptr_t)uc->uc_mcontext.pc;
		fp = (uintptr_t)uc->uc_mcontext.regs[29];
		lr = (uintptr_t)uc->uc_mcontext.regs[30];
		sp = (uintptr_t)uc->uc_mcontext.sp;
#elif defined(__i386__)
		pc = (uintptr_t)uc->uc_mcontext.gregs[REG_EIP];
		fp = (uintptr_t)uc->uc_mcontext.gregs[REG_EBP];
		sp = (uintptr_t)uc->uc_mcontext.gregs[REG_ESP];
#else
		(void)uc;
#endif
		if (pc != 0u && count < BTRC_SHIM_TEL_MAX_STACK_FRAMES) {
			gLinuxSigSample.pcs[count++] = pc;
		}
		if (lr != 0u && lr != pc && count < BTRC_SHIM_TEL_MAX_STACK_FRAMES) {
			gLinuxSigSample.pcs[count++] = lr;
		}
		uintptr_t curFp = fp;
		uintptr_t stackLo = sp != 0u ? sp : curFp;
		uintptr_t stackHi = stackLo + (512u * 1024u);
		while (count < BTRC_SHIM_TEL_MAX_STACK_FRAMES && curFp != 0u && (curFp & (sizeof(uintptr_t) - 1u)) == 0u &&
			   curFp >= stackLo && curFp + 2u * sizeof(uintptr_t) <= stackHi) {
			const uintptr_t* pair = (const uintptr_t*)curFp;
			uintptr_t nextFp = pair[0];
			uintptr_t retAddr = pair[1];
			if (retAddr == 0u) {
				break;
			}
			if (count == 0u || gLinuxSigSample.pcs[count - 1u] != retAddr) {
				gLinuxSigSample.pcs[count++] = retAddr;
			}
			if (nextFp <= curFp || nextFp >= stackHi) {
				break;
			}
			curFp = nextFp;
		}
	}
	gLinuxSigSample.count = count;
	atomic_store_explicit(&gLinuxSigSample.state, 2, memory_order_release);
}

static void btrcShimLinuxInstallSampler(void) {
	if (gLinuxSigInstalled) {
		return;
	}
	struct sigaction sa;
	memset(&sa, 0, sizeof(sa));
	sa.sa_sigaction = btrcShimLinuxSampleHandler;
	sa.sa_flags = SA_SIGINFO | SA_RESTART;
	sigemptyset(&sa.sa_mask);
	if (sigaction(SIGPROF, &sa, &gLinuxPrevSigAction) == 0) {
		gLinuxSigInstalled = true;
	}
}

static void btrcShimLinuxUninstallSampler(void) {
	if (!gLinuxSigInstalled) {
		return;
	}
	(void)sigaction(SIGPROF, &gLinuxPrevSigAction, NULL);
	gLinuxSigInstalled = false;
}
#endif

#if defined(__APPLE__)
static uint64_t btrcShimStripPtrAuth(uint64_t addr) {
#if defined(__arm64__) || defined(__aarch64__)
	if ((addr >> 48) != 0ULL) {
		return addr & 0x00007FFFFFFFFFFFULL;
	}
#endif
	return addr;
}

static size_t btrcShimSampleAppleThreadPcs(thread_port_t thread, uintptr_t* pcs, size_t maxFrames) {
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
		pc = btrcShimStripPtrAuth((uint64_t)arm_thread_state64_get_pc(state));
		fp = btrcShimStripPtrAuth((uint64_t)arm_thread_state64_get_fp(state));
		lr = btrcShimStripPtrAuth((uint64_t)arm_thread_state64_get_lr(state));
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
			pcs[count++] = (uintptr_t)pc;
		}
		if (lr != 0ULL && lr != pc && count < maxFrames) {
			pcs[count++] = (uintptr_t)lr;
		}
		uint64_t curFp = fp;
		while (count < maxFrames && curFp != 0ULL && (curFp & 7ULL) == 0ULL) {
			uint64_t framePair[2] = {0ULL, 0ULL};
			vm_size_t outSize = 0u;
			kern_return_t kr = vm_read_overwrite(
				mach_task_self(),
				(vm_address_t)curFp,
				(vm_size_t)sizeof(framePair),
				(vm_address_t)framePair,
				&outSize
			);
			if (kr != KERN_SUCCESS || outSize != sizeof(framePair)) {
				break;
			}
			uint64_t nextFp = btrcShimStripPtrAuth(framePair[0]);
			uint64_t retAddr = btrcShimStripPtrAuth(framePair[1]);
			if (retAddr == 0ULL) {
				break;
			}
			if (count == 0u || pcs[count - 1u] != (uintptr_t)retAddr) {
				pcs[count++] = (uintptr_t)retAddr;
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
#endif

#if defined(_WIN32)
static size_t btrcShimSampleWinThreadPcs(HANDLE threadHandle, bool onSelf, uintptr_t* pcs, size_t maxFrames) {
	if (pcs == NULL || maxFrames == 0u) {
		return 0u;
	}
	if (onSelf || threadHandle == NULL) {
		void* raw[BTRC_SHIM_TEL_MAX_STACK_FRAMES];
		USHORT cap = (USHORT)(maxFrames < BTRC_SHIM_TEL_MAX_STACK_FRAMES ? maxFrames : BTRC_SHIM_TEL_MAX_STACK_FRAMES);
		USHORT n = CaptureStackBackTrace(0u, cap, raw, NULL);
		for (USHORT i = 0u; i < n; i++) {
			pcs[i] = (uintptr_t)raw[i];
		}
		return (size_t)n;
	}
	if (SuspendThread(threadHandle) == (DWORD)-1) {
		return 0u;
	}
	size_t count = 0u;
	CONTEXT ctx;
	memset(&ctx, 0, sizeof(ctx));
	ctx.ContextFlags = CONTEXT_CONTROL;
	if (GetThreadContext(threadHandle, &ctx)) {
		uintptr_t pc = 0u;
		uintptr_t fp = 0u;
		uintptr_t sp = 0u;
		uintptr_t lr = 0u;
#if defined(_M_AMD64) || defined(__x86_64__)
		pc = (uintptr_t)ctx.Rip;
		fp = (uintptr_t)ctx.Rbp;
		sp = (uintptr_t)ctx.Rsp;
#elif defined(_M_ARM64) || defined(__aarch64__)
		pc = (uintptr_t)ctx.Pc;
		fp = (uintptr_t)ctx.Fp;
		lr = (uintptr_t)ctx.Lr;
		sp = (uintptr_t)ctx.Sp;
#elif defined(_M_IX86) || defined(__i386__)
		pc = (uintptr_t)ctx.Eip;
		fp = (uintptr_t)ctx.Ebp;
		sp = (uintptr_t)ctx.Esp;
#endif
		if (pc != 0u && count < maxFrames) {
			pcs[count++] = pc;
		}
		if (lr != 0u && lr != pc && count < maxFrames) {
			pcs[count++] = lr;
		}
		uintptr_t curFp = fp;
		uintptr_t stackLo = sp != 0u ? sp : curFp;
		uintptr_t stackHi = stackLo + (512u * 1024u);
		while (count < maxFrames && curFp != 0u && (curFp & (sizeof(uintptr_t) - 1u)) == 0u &&
			   curFp >= stackLo && curFp + 2u * sizeof(uintptr_t) <= stackHi) {
			uintptr_t pair[2] = {0u, 0u};
			SIZE_T readBytes = 0u;
			if (!ReadProcessMemory(GetCurrentProcess(), (LPCVOID)curFp, pair, sizeof(pair), &readBytes) ||
				readBytes != sizeof(pair)) {
				break;
			}
			uintptr_t nextFp = pair[0];
			uintptr_t retAddr = pair[1];
			if (retAddr == 0u) {
				break;
			}
			if (count == 0u || pcs[count - 1u] != retAddr) {
				pcs[count++] = retAddr;
			}
			if (nextFp <= curFp || nextFp >= stackHi) {
				break;
			}
			curFp = nextFp;
		}
	}
	ResumeThread(threadHandle);
	return count;
}
#endif

static void btrcShimFormatPc(uintptr_t pc, char* out, size_t outCap) {
#if defined(_WIN32)
	HMODULE mod = NULL;
	if (GetModuleHandleExW(
			GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
			(LPCWSTR)(uintptr_t)pc,
			&mod
		) &&
		mod != NULL) {
		wchar_t wpath[MAX_PATH];
		DWORD len = GetModuleFileNameW(mod, wpath, MAX_PATH);
		char modName[128];
		modName[0] = '\0';
		if (len > 0u) {
			const wchar_t* slash = wcsrchr(wpath, L'\\');
			const wchar_t* base = slash != NULL ? (slash + 1) : wpath;
			int n = WideCharToMultiByte(CP_UTF8, 0u, base, -1, modName, (int)sizeof(modName), NULL, NULL);
			if (n <= 0) {
				snprintf(modName, sizeof(modName), "module");
			}
		} else {
			snprintf(modName, sizeof(modName), "module");
		}
		uintptr_t offset = pc >= (uintptr_t)mod ? (pc - (uintptr_t)mod) : 0u;
		snprintf(out, outCap, "%s + 0x%llx", modName, (unsigned long long)offset);
		return;
	}
	snprintf(out, outCap, "0x%llx", (unsigned long long)pc);
#else
	Dl_info info;
	memset(&info, 0, sizeof(info));
	if (dladdr((const void*)pc, &info) != 0) {
		const char* sym = info.dli_sname != NULL ? info.dli_sname : "<unknown>";
		const char* img = info.dli_fname != NULL ? strrchr(info.dli_fname, '/') : NULL;
		const char* mod = img != NULL ? (img + 1) : (info.dli_fname != NULL ? info.dli_fname : "?");
		uintptr_t symAddr = (uintptr_t)info.dli_saddr;
		uintptr_t offset = (symAddr != 0u && pc >= symAddr) ? (pc - symAddr) : 0u;
		snprintf(out, outCap, "%s + 0x%lx (%s)", sym, (unsigned long)offset, mod);
	} else {
		snprintf(out, outCap, "0x%llx", (unsigned long long)pc);
	}
#endif
}

static void btrcShimCaptureHitchSample(double durationMs, bool onUiThread) {
	uintptr_t pcs[BTRC_SHIM_TEL_MAX_STACK_FRAMES];
	size_t n = 0u;
	uint64_t startNs = 0ULL;

#if defined(_WIN32)
	HANDLE target = NULL;
	btrcShimMutexLock(&gTel.lock);
	target = gTel.mainThreadHandle;
	startNs = gTel.startNs;
	btrcShimMutexUnlock(&gTel.lock);
	n = btrcShimSampleWinThreadPcs(target, onUiThread, pcs, BTRC_SHIM_TEL_MAX_STACK_FRAMES);
#elif defined(__APPLE__)
	thread_port_t target = MACH_PORT_NULL;
	btrcShimMutexLock(&gTel.lock);
	target = gTel.mainMachThread;
	startNs = gTel.startNs;
	btrcShimMutexUnlock(&gTel.lock);
	if (!onUiThread && target != MACH_PORT_NULL) {
		n = btrcShimSampleAppleThreadPcs(target, pcs, BTRC_SHIM_TEL_MAX_STACK_FRAMES);
	}
	if (n == 0u) {
		pcs[n++] = (uintptr_t)__builtin_return_address(0);
	}
#else
	pthread_t target;
	bool hasTarget = false;
	btrcShimMutexLock(&gTel.lock);
	target = gTel.mainPthread;
	hasTarget = gTel.hasMainPthread;
	startNs = gTel.startNs;
	btrcShimMutexUnlock(&gTel.lock);

	if (!onUiThread && hasTarget && gLinuxSigInstalled && !pthread_equal(target, pthread_self())) {
		int expected = 0;
		if (atomic_compare_exchange_strong_explicit(
				&gLinuxSigSample.state, &expected, 1, memory_order_acq_rel, memory_order_relaxed
			)) {
			gLinuxSigSample.count = 0u;
			if (pthread_kill(target, SIGPROF) == 0) {
				for (int spin = 0; spin < 20; spin++) {
					if (atomic_load_explicit(&gLinuxSigSample.state, memory_order_acquire) == 2) {
						break;
					}
					struct timespec slp = {0, 1000000L};
					nanosleep(&slp, NULL);
				}
			}
			if (atomic_load_explicit(&gLinuxSigSample.state, memory_order_acquire) == 2) {
				n = gLinuxSigSample.count;
				if (n > BTRC_SHIM_TEL_MAX_STACK_FRAMES) {
					n = BTRC_SHIM_TEL_MAX_STACK_FRAMES;
				}
				for (size_t i = 0u; i < n; i++) {
					pcs[i] = gLinuxSigSample.pcs[i];
				}
			}
			atomic_store_explicit(&gLinuxSigSample.state, 0, memory_order_release);
		}
	}
	if (n == 0u) {
		pcs[n++] = (uintptr_t)__builtin_return_address(0);
	}
#endif

	BtrcShimHitchSample sample;
	memset(&sample, 0, sizeof(sample));
	uint64_t nowNs = btrcShimNowNs();
	sample.timestampMs = nowNs >= startNs ? (double)(nowNs - startNs) / 1e6 : 0.0;
	sample.durationMs = durationMs;
	sample.frameCount = n;
	for (size_t i = 0u; i < n; i++) {
		btrcShimFormatPc(pcs[i], sample.frames[i], sizeof(sample.frames[i]));
	}

	btrcShimMutexLock(&gTel.lock);
	gTel.hitchSamples[gTel.hitchSampleWrite] = sample;
	gTel.hitchSampleWrite = (gTel.hitchSampleWrite + 1u) % BTRC_SHIM_TEL_MAX_HITCH_SAMPLES;
	if (gTel.hitchSampleCount < BTRC_SHIM_TEL_MAX_HITCH_SAMPLES) {
		gTel.hitchSampleCount++;
	}
	if (gTel.hitchSampleInFlight > 0) {
		gTel.hitchSampleInFlight--;
	}
	btrcShimCondBroadcast(&gTel.sampleDoneCond);
	btrcShimMutexUnlock(&gTel.lock);
}

/* ------------------------------------------------------------------ */
/* Watchdog ping/ack & hitch classification                           */
/* ------------------------------------------------------------------ */

static void btrcShimRecordCompletedHitchLocked(double delayMs) {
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

static void btrcShimTelWatchdogAck(void* context) {
	if (atomic_load_explicit(&gTel.active, memory_order_acquire) == 0) {
		atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
		return;
	}
	uintptr_t expectedSeq = (uintptr_t)context;
	uintptr_t curSeq = (uintptr_t)atomic_load_explicit(&gTel.pingSeq, memory_order_acquire);
	if (curSeq != expectedSeq) {
		return;
	}
	uint64_t ackNs = btrcShimNowNs();
	uint64_t sentNs = atomic_load_explicit(&gTel.pingSentNs, memory_order_acquire);
	double delayMs = ackNs >= sentNs ? (double)(ackNs - sentNs) / 1e6 : 0.0;
	bool shouldSample = false;
	btrcShimMutexLock(&gTel.lock);
	btrcShimRecordCompletedHitchLocked(delayMs);
	if (delayMs >= 100.0 && atomic_exchange_explicit(&gTel.hitchSampled, 1, memory_order_acq_rel) == 0) {
		gTel.hitchSampleInFlight++;
		shouldSample = true;
	}
	btrcShimMutexUnlock(&gTel.lock);

	if (shouldSample) {
		btrcShimCaptureHitchSample(delayMs, true);
	}
	atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
}

static void btrcShimWatchdogStep(void) {
	uint64_t nowNs = btrcShimNowNs();
	int inFlight = atomic_load_explicit(&gTel.pingInFlight, memory_order_acquire);
	if (inFlight == 0) {
		uint64_t seq = atomic_fetch_add_explicit(&gTel.pingSeq, 1ULL, memory_order_relaxed) + 1ULL;
		atomic_store_explicit(&gTel.pingSentNs, nowNs, memory_order_release);
		atomic_store_explicit(&gTel.hitchSampled, 0, memory_order_relaxed);
		atomic_store_explicit(&gTel.pingInFlight, 1, memory_order_release);
		if (!btrcShimPost(btrcShimTelWatchdogAck, (void*)(uintptr_t)seq)) {
			atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
		}
	} else {
		uint64_t sentNs = atomic_load_explicit(&gTel.pingSentNs, memory_order_acquire);
		double elapsedMs = nowNs >= sentNs ? (double)(nowNs - sentNs) / 1e6 : 0.0;
		bool shouldSample = false;
		btrcShimMutexLock(&gTel.lock);
		if (elapsedMs > gTel.maxHitchMs) {
			gTel.maxHitchMs = elapsedMs;
		}
		if (elapsedMs >= 100.0 && atomic_exchange_explicit(&gTel.hitchSampled, 1, memory_order_acq_rel) == 0) {
			gTel.hitchSampleInFlight++;
			shouldSample = true;
		}
		btrcShimMutexUnlock(&gTel.lock);

		if (shouldSample) {
			btrcShimCaptureHitchSample(elapsedMs, false);
		}
	}
}

#if defined(_WIN32)
static DWORD WINAPI btrcShimWatchdogThreadMain(LPVOID unused) {
	(void)unused;
	while (true) {
		btrcShimMutexLock(&gTel.lock);
		if (!gTel.stopRequested) {
			btrcShimCondTimedWaitMs(&gTel.stopCond, &gTel.lock, BTRC_SHIM_TEL_WATCHDOG_POLL_MS);
		}
		bool shouldStop = gTel.stopRequested;
		btrcShimMutexUnlock(&gTel.lock);
		if (shouldStop) {
			break;
		}
		btrcShimWatchdogStep();
	}
	return 0u;
}
#else
static void* btrcShimWatchdogThreadMain(void* unused) {
	(void)unused;
	while (true) {
		btrcShimMutexLock(&gTel.lock);
		if (!gTel.stopRequested) {
			btrcShimCondTimedWaitMs(&gTel.stopCond, &gTel.lock, BTRC_SHIM_TEL_WATCHDOG_POLL_MS);
		}
		bool shouldStop = gTel.stopRequested;
		btrcShimMutexUnlock(&gTel.lock);
		if (shouldStop) {
			break;
		}
		btrcShimWatchdogStep();
	}
	return NULL;
}
#endif

static void btrcShimRecordGpuPresentInternal(double tSec, double explicitIntervalMs);

static void btrcShimGpuBridgeAcquire(uint64_t waitNs, bool retried) {
	btrcShimTelemetryRecordGpuAcquire(waitNs, retried ? 1 : 0);
}

static void btrcShimGpuBridgePresent(uint64_t presentTimestampNs, uint64_t intervalNs) {
	double tSec = presentTimestampNs > 0ULL ? ((double)presentTimestampNs / 1e9) : ((double)btrcShimNowNs() / 1e9);
	double explicitIntervalMs = intervalNs > 0ULL ? ((double)intervalNs / 1e6) : -1.0;
	btrcShimRecordGpuPresentInternal(tSec, explicitIntervalMs);
}

static void btrcShimGpuBridgeExecution(uint64_t gpuExecNs, bool hadError) {
	btrcShimTelemetryRecordGpuExecution((double)gpuExecNs / 1e6, hadError ? 1 : 0);
}

static void btrcShimGpuBridgeError(int32_t errorCode) {
	(void)errorCode;
	btrcShimTelemetryRecordGpuError(1ULL);
}

static void btrcShimGpuBridgeMemory(uint64_t allocatedBytes) {
	btrcShimTelemetryRecordGpuMemory(allocatedBytes);
}

static const BtrcGpuTelemetryHooks kShimGpuTelemetryHooks = {
	.record_acquire = btrcShimGpuBridgeAcquire,
	.record_present = btrcShimGpuBridgePresent,
	.record_execution = btrcShimGpuBridgeExecution,
	.record_error = btrcShimGpuBridgeError,
	.record_memory = btrcShimGpuBridgeMemory,
};

bool btrcShimTelemetryStart(void) {
	btrcShimTelCaptureCurrentUiThread();

	btrcShimMutexLock(&gTel.lock);
	if (gTel.threadRunning) {
		btrcShimMutexUnlock(&gTel.lock);
		return true;
	}
	gTel.startNs = btrcShimNowNs();
	gTel.stopRequested = false;
	BtrcShimRefreshHzFn refreshFn = gTel.refreshHzFn;
	btrcShimMutexUnlock(&gTel.lock);

	double hz = (refreshFn != NULL) ? refreshFn() : btrcShimTelQueryDisplayRefreshHz();

	btrcShimMutexLock(&gTel.lock);
	if (gTel.threadRunning) {
		btrcShimMutexUnlock(&gTel.lock);
		return true;
	}
	if (isfinite(hz) && hz > 0.0) {
		gTel.displayRefreshHz = hz;
	}
	atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
	atomic_store_explicit(&gTel.hitchSampled, 0, memory_order_release);
	atomic_store_explicit(&gTel.active, 1, memory_order_release);

#if defined(__linux__) || defined(__ANDROID__)
	btrcShimLinuxInstallSampler();
#endif

#if defined(_WIN32)
	gTel.watchdogThread = CreateThread(NULL, 0u, btrcShimWatchdogThreadMain, NULL, 0u, NULL);
	if (gTel.watchdogThread == NULL) {
		atomic_store_explicit(&gTel.active, 0, memory_order_release);
		btrcShimMutexUnlock(&gTel.lock);
		return false;
	}
#else
	if (pthread_create(&gTel.watchdogThread, NULL, btrcShimWatchdogThreadMain, NULL) != 0) {
		atomic_store_explicit(&gTel.active, 0, memory_order_release);
#if defined(__linux__) || defined(__ANDROID__)
		btrcShimLinuxUninstallSampler();
#endif
		btrcShimMutexUnlock(&gTel.lock);
		return false;
	}
#endif
	gTel.threadRunning = true;
	btrcGpuTelemetryRegister(&kShimGpuTelemetryHooks);
	btrcShimMutexUnlock(&gTel.lock);
	return true;
}

void btrcShimTelemetryStop(void) {
	btrcShimMutexLock(&gTel.lock);
	if (!gTel.threadRunning) {
		btrcShimMutexUnlock(&gTel.lock);
		return;
	}
	btrcGpuTelemetryClear();
	atomic_store_explicit(&gTel.active, 0, memory_order_release);
	gTel.stopRequested = true;
	btrcShimCondBroadcast(&gTel.stopCond);
	BtrcShimThread tid = gTel.watchdogThread;
	gTel.threadRunning = false;
	btrcShimMutexUnlock(&gTel.lock);

#if defined(_WIN32)
	WaitForSingleObject(tid, INFINITE);
	CloseHandle(tid);
#else
	pthread_join(tid, NULL);
#endif

	btrcShimMutexLock(&gTel.lock);
#if defined(__linux__) || defined(__ANDROID__)
	btrcShimLinuxUninstallSampler();
#endif
#if defined(__APPLE__)
	if (gTel.mainMachThread != MACH_PORT_NULL) {
		mach_port_deallocate(mach_task_self(), gTel.mainMachThread);
		gTel.mainMachThread = MACH_PORT_NULL;
	}
#elif defined(_WIN32)
	if (gTel.mainThreadHandle != NULL) {
		CloseHandle(gTel.mainThreadHandle);
		gTel.mainThreadHandle = NULL;
		gTel.mainThreadId = 0u;
	}
#endif
	atomic_store_explicit(&gTel.pingInFlight, 0, memory_order_release);
	btrcShimMutexUnlock(&gTel.lock);
}

bool btrcShimTelemetryIsRunning(void) {
	return atomic_load_explicit(&gTel.active, memory_order_acquire) != 0;
}

void btrcShimTelemetryReset(void) {
	double hz = btrcShimTelQueryDisplayRefreshHz();
	btrcShimMutexLock(&gTel.lock);
	for (int waitIter = 0; gTel.hitchSampleInFlight > 0 && waitIter < 25; waitIter++) {
		btrcShimCondTimedWaitMs(&gTel.sampleDoneCond, &gTel.lock, 20u);
	}
	gTel.startNs = btrcShimNowNs();
	gTel.hitches16Ms = 0ULL;
	gTel.hitches33Ms = 0ULL;
	gTel.hitches100Ms = 0ULL;
	gTel.hitches500Ms = 0ULL;
	gTel.maxHitchMs = 0.0;
	gTel.hitchSampleCount = 0u;
	gTel.hitchSampleWrite = 0u;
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
	if (isfinite(hz) && hz > 0.0) {
		gTel.displayRefreshHz = hz;
	}
	btrcShimCondBroadcast(&gTel.stopCond);
	btrcShimMutexUnlock(&gTel.lock);
}

void btrcShimTelemetryRecordInputEvent(uint64_t count) {
	if (count == 0ULL) {
		return;
	}
	atomic_fetch_add_explicit(&gTel.inputEventsReceived, count, memory_order_relaxed);
}

void btrcShimTelemetryUpdateDisplayRefresh(double hz) {
	if (!isfinite(hz) || hz <= 0.0) {
		return;
	}
	btrcShimMutexLock(&gTel.lock);
	gTel.displayRefreshHz = hz;
	btrcShimMutexUnlock(&gTel.lock);
}

/* ------------------------------------------------------------------ */
/* Exported GPU pacing/memory hooks (2,048-frame ring buffers)        */
/* ------------------------------------------------------------------ */

void btrcShimTelemetryRecordGpuAcquire(uint64_t waitNs, int retried) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	double waitMs = (double)waitNs / 1e6;
	btrcShimMutexLock(&gTel.lock);
	if (waitNs > gTel.nextDrawableWaitMaxNs) {
		gTel.nextDrawableWaitMaxNs = waitNs;
	}
	if (isfinite(waitMs) && waitMs >= 0.0) {
		gTel.nextDrawableWaitMs[gTel.nextDrawableWaitWrite] = waitMs;
		gTel.nextDrawableWaitWrite = (gTel.nextDrawableWaitWrite + 1u) % BTRC_SHIM_TEL_RING_CAP;
		if (gTel.nextDrawableWaitCount < BTRC_SHIM_TEL_RING_CAP) {
			gTel.nextDrawableWaitCount++;
		}
	}
	if (retried != 0) {
		gTel.drawableRetries++;
	}
	btrcShimMutexUnlock(&gTel.lock);
}

static void btrcShimRecordGpuPresentInternal(double tSec, double explicitIntervalMs) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	btrcShimMutexLock(&gTel.lock);
	gTel.frameCount++;
	double intervalMs = explicitIntervalMs;
	if (intervalMs < 0.0 && gTel.lastPresentedSec > 0.0 && tSec >= gTel.lastPresentedSec) {
		intervalMs = (tSec - gTel.lastPresentedSec) * 1000.0;
	}
	if (isfinite(intervalMs) && intervalMs >= 0.0 && intervalMs < 60000.0) {
		gTel.presentIntervalsMs[gTel.presentWrite] = intervalMs;
		gTel.presentWrite = (gTel.presentWrite + 1u) % BTRC_SHIM_TEL_RING_CAP;
		if (gTel.presentCount < BTRC_SHIM_TEL_RING_CAP) {
			gTel.presentCount++;
		}
		double hz = gTel.displayRefreshHz > 0.0 ? gTel.displayRefreshHz : 60.0;
		double vsyncBudgetMs = (1000.0 / hz) + 1.0;
		if (intervalMs > vsyncBudgetMs) {
			gTel.droppedVsyncs++;
		}
	}
	gTel.lastPresentedSec = tSec;
	btrcShimMutexUnlock(&gTel.lock);
}

void btrcShimTelemetryRecordGpuPresent(double presentedTimeSec) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	double tSec = presentedTimeSec > 0.0 ? presentedTimeSec : ((double)btrcShimNowNs() / 1e9);
	btrcShimRecordGpuPresentInternal(tSec, -1.0);
}

void btrcShimTelemetryRecordGpuExecution(double gpuExecMs, int hadError) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0) {
		return;
	}
	btrcShimMutexLock(&gTel.lock);
	if (hadError != 0) {
		gTel.gpuErrorCount++;
	}
	if (isfinite(gpuExecMs) && gpuExecMs >= 0.0) {
		gTel.gpuExecMs[gTel.gpuExecWrite] = gpuExecMs;
		gTel.gpuExecWrite = (gTel.gpuExecWrite + 1u) % BTRC_SHIM_TEL_RING_CAP;
		if (gTel.gpuExecCount < BTRC_SHIM_TEL_RING_CAP) {
			gTel.gpuExecCount++;
		}
	}
	btrcShimMutexUnlock(&gTel.lock);
}

void btrcShimTelemetryRecordGpuError(uint64_t count) {
	if (atomic_load_explicit(&gTel.active, memory_order_relaxed) == 0 || count == 0ULL) {
		return;
	}
	btrcShimMutexLock(&gTel.lock);
	gTel.gpuErrorCount += count;
	btrcShimMutexUnlock(&gTel.lock);
}

void btrcShimTelemetryRecordGpuMemory(uint64_t allocatedBytes) {
	atomic_store_explicit(&gTel.gpuAllocatedBytes, allocatedBytes, memory_order_relaxed);
}

/* ------------------------------------------------------------------ */
/* Statistics, OS memory/CPU query, and JSON snapshot                 */
/* ------------------------------------------------------------------ */

static int btrcShimCompareDouble(const void* a, const void* b) {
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

static double btrcShimPercentile(const double* sorted, size_t n, double q) {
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

static double btrcShimLowTailFps(const double* sorted, size_t n, double tailFraction) {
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

static void btrcShimQueryVmAndCpu(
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

#if defined(_WIN32)
	typedef struct BtrcWinProcMemCountersEx {
		DWORD cb;
		DWORD PageFaultCount;
		SIZE_T PeakWorkingSetSize;
		SIZE_T WorkingSetSize;
		SIZE_T QuotaPeakPagedPoolUsage;
		SIZE_T QuotaPagedPoolUsage;
		SIZE_T QuotaPeakNonPagedPoolUsage;
		SIZE_T QuotaNonPagedPoolUsage;
		SIZE_T PagefileUsage;
		SIZE_T PeakPagefileUsage;
		SIZE_T PrivateUsage;
	} BtrcWinProcMemCountersEx;
	typedef BOOL(WINAPI* BtrcK32GetProcMemInfoFn)(HANDLE, void*, DWORD);

	HMODULE k32 = GetModuleHandleW(L"kernel32.dll");
	if (k32 != NULL) {
		FARPROC rawProc = GetProcAddress(k32, "K32GetProcessMemoryInfo");
		if (rawProc != NULL) {
			BtrcK32GetProcMemInfoFn getMem = NULL;
			memcpy(&getMem, &rawProc, sizeof(getMem));
			BtrcWinProcMemCountersEx pmc;
			memset(&pmc, 0, sizeof(pmc));
			pmc.cb = (DWORD)sizeof(pmc);
			if (getMem(GetCurrentProcess(), &pmc, (DWORD)sizeof(pmc))) {
				*outPhysMb = (double)pmc.WorkingSetSize / (1024.0 * 1024.0);
				*outInternalMb = (double)pmc.PrivateUsage / (1024.0 * 1024.0);
			}
		}
	}

	FILETIME creation, exitTime, kernelTime, userTime;
	if (GetProcessTimes(GetCurrentProcess(), &creation, &exitTime, &kernelTime, &userTime)) {
		uint64_t u = ((uint64_t)userTime.dwHighDateTime << 32) | (uint64_t)userTime.dwLowDateTime;
		uint64_t k = ((uint64_t)kernelTime.dwHighDateTime << 32) | (uint64_t)kernelTime.dwLowDateTime;
		*outCpuUserMs = (double)u / 10000.0;
		*outCpuSysMs = (double)k / 10000.0;
	}
#elif defined(__APPLE__)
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
#else
	FILE* fp = fopen("/proc/self/statm", "r");
	if (fp != NULL) {
		unsigned long long sizePages = 0ULL;
		unsigned long long rssPages = 0ULL;
		unsigned long long sharedPages = 0ULL;
		if (fscanf(fp, "%llu %llu %llu", &sizePages, &rssPages, &sharedPages) >= 2) {
			long pageSize = sysconf(_SC_PAGESIZE);
			double bytesPerPage = pageSize > 0L ? (double)pageSize : 4096.0;
			*outPhysMb = ((double)rssPages * bytesPerPage) / (1024.0 * 1024.0);
			unsigned long long privPages = rssPages > sharedPages ? (rssPages - sharedPages) : 0ULL;
			*outInternalMb = ((double)privPages * bytesPerPage) / (1024.0 * 1024.0);
		}
		fclose(fp);
	}
	struct rusage usage;
	memset(&usage, 0, sizeof(usage));
	if (getrusage(RUSAGE_SELF, &usage) == 0) {
		*outCpuUserMs = (double)usage.ru_utime.tv_sec * 1000.0 + (double)usage.ru_utime.tv_usec / 1000.0;
		*outCpuSysMs = (double)usage.ru_stime.tv_sec * 1000.0 + (double)usage.ru_stime.tv_usec / 1000.0;
	}
#endif
}

static double btrcShimLivePendingHitchMs(void) {
	if (atomic_load_explicit(&gTel.pingInFlight, memory_order_acquire) == 0) {
		return 0.0;
	}
	uint64_t nowNs = btrcShimNowNs();
	uint64_t sentNs = atomic_load_explicit(&gTel.pingSentNs, memory_order_acquire);
	return nowNs >= sentNs ? (double)(nowNs - sentNs) / 1e6 : 0.0;
}

BtrcShimTelemetryBuffer* btrcShimTelemetrySnapshotJson(void) {
	double presentCopy[BTRC_SHIM_TEL_RING_CAP];
	double gpuExecCopy[BTRC_SHIM_TEL_RING_CAP];
	double waitCopy[BTRC_SHIM_TEL_RING_CAP];
	BtrcShimHitchSample sampleCopy[BTRC_SHIM_TEL_MAX_HITCH_SAMPLES];

	double refreshHz = btrcShimTelQueryDisplayRefreshHz();

	btrcShimMutexLock(&gTel.lock);
	for (int waitIter = 0; gTel.hitchSampleInFlight > 0 && waitIter < 25; waitIter++) {
		btrcShimCondTimedWaitMs(&gTel.sampleDoneCond, &gTel.lock, 20u);
	}
	if (isfinite(refreshHz) && refreshHz > 0.0) {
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
	size_t waitCount = gTel.nextDrawableWaitCount;
	if (waitCount > 0u) {
		memcpy(waitCopy, gTel.nextDrawableWaitMs, waitCount * sizeof(double));
	}
	size_t sampleCount = gTel.hitchSampleCount;
	size_t sampleStart = (sampleCount < BTRC_SHIM_TEL_MAX_HITCH_SAMPLES) ? 0u : gTel.hitchSampleWrite;
	for (size_t i = 0u; i < sampleCount; i++) {
		sampleCopy[i] = gTel.hitchSamples[(sampleStart + i) % BTRC_SHIM_TEL_MAX_HITCH_SAMPLES];
	}
	btrcShimMutexUnlock(&gTel.lock);

	double pendingMs = btrcShimLivePendingHitchMs();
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
		qsort(presentCopy, presentCount, sizeof(double), btrcShimCompareDouble);
		presentP50 = btrcShimPercentile(presentCopy, presentCount, 0.50);
		presentP95 = btrcShimPercentile(presentCopy, presentCount, 0.95);
		presentP99 = btrcShimPercentile(presentCopy, presentCount, 0.99);
		presentMax = presentCopy[presentCount - 1u];
		double meanMs = sum / (double)presentCount;
		fpsAvg = meanMs > 1e-6 ? (1000.0 / meanMs) : 0.0;
		fps1Low = btrcShimLowTailFps(presentCopy, presentCount, 0.01);
		fps01Low = btrcShimLowTailFps(presentCopy, presentCount, 0.001);
	}

	double gpuExecP95 = 0.0;
	double gpuExecMax = 0.0;
	if (gpuExecCount > 0u) {
		qsort(gpuExecCopy, gpuExecCount, sizeof(double), btrcShimCompareDouble);
		gpuExecP95 = btrcShimPercentile(gpuExecCopy, gpuExecCount, 0.95);
		gpuExecMax = gpuExecCopy[gpuExecCount - 1u];
	}

	double waitP95 = 0.0;
	if (waitCount > 0u) {
		qsort(waitCopy, waitCount, sizeof(double), btrcShimCompareDouble);
		waitP95 = btrcShimPercentile(waitCopy, waitCount, 0.95);
	}

	double physMb = 0.0;
	double internalMb = 0.0;
	double compressedMb = 0.0;
	double cpuUserMs = 0.0;
	double cpuSysMs = 0.0;
	btrcShimQueryVmAndCpu(&physMb, &internalMb, &compressedMb, &cpuUserMs, &cpuSysMs);

	uint64_t gpuBytes = atomic_load_explicit(&gTel.gpuAllocatedBytes, memory_order_relaxed);
	double gpuMb = (double)gpuBytes / (1024.0 * 1024.0);
	uint64_t inputEvents = atomic_load_explicit(&gTel.inputEventsReceived, memory_order_relaxed);
	double coalesceRatio = frameCount > 0ULL ? ((double)inputEvents / (double)frameCount) : 0.0;
	uint64_t nowNs = btrcShimNowNs();
	double uptimeMs = (startNs > 0ULL && nowNs >= startNs) ? (double)(nowNs - startNs) / 1e6 : 0.0;
	double vsyncBudgetMs = 1000.0 / displayHz;

	BtrcShimJsonBuf j;
	btrcShimJsonInit(&j, 2048u);
	btrcShimJsonAppendFmt(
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
		btrcShimPid(),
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
		waitP95,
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
			btrcShimJsonAppendRaw(&j, ",", 1u);
		}
		btrcShimJsonAppendFmt(
			&j,
			"{\"timestamp_ms\":%.4f,\"duration_ms\":%.4f,\"stack\":[",
			sampleCopy[i].timestampMs,
			sampleCopy[i].durationMs
		);
		for (size_t f = 0u; f < sampleCopy[i].frameCount; f++) {
			if (f > 0u) {
				btrcShimJsonAppendRaw(&j, ",", 1u);
			}
			btrcShimJsonAppendEscaped(&j, sampleCopy[i].frames[f]);
		}
		btrcShimJsonAppendStr(&j, "]}");
	}
	btrcShimJsonAppendStr(&j, "]}");
	return btrcShimJsonIntoBuffer(&j);
}

bool btrcShimTelemetryWriteSnapshot(const char* path) {
	if (path == NULL || path[0] == '\0') {
		return false;
	}
	BtrcShimTelemetryBuffer* snap = btrcShimTelemetrySnapshotJson();
	if (snap == NULL || snap->data == NULL) {
		btrcShimTelemetryBufferRelease(snap);
		return false;
	}
	FILE* fp = fopen(path, "wb");
	if (fp == NULL) {
		btrcShimTelemetryBufferRelease(snap);
		return false;
	}
	size_t written = fwrite(snap->data, 1u, snap->length, fp);
	int rc = fclose(fp);
	bool ok = (written == snap->length) && (rc == 0);
	btrcShimTelemetryBufferRelease(snap);
	return ok;
}

double btrcShimTelemetryMaxHitchMs(void) {
	btrcShimMutexLock(&gTel.lock);
	double v = gTel.maxHitchMs;
	btrcShimMutexUnlock(&gTel.lock);
	double pending = btrcShimLivePendingHitchMs();
	return pending > v ? pending : v;
}

uint64_t btrcShimTelemetryHitches16Ms(void) {
	btrcShimMutexLock(&gTel.lock);
	uint64_t v = gTel.hitches16Ms;
	btrcShimMutexUnlock(&gTel.lock);
	return v + (btrcShimLivePendingHitchMs() >= 16.67 ? 1ULL : 0ULL);
}

uint64_t btrcShimTelemetryHitches33Ms(void) {
	btrcShimMutexLock(&gTel.lock);
	uint64_t v = gTel.hitches33Ms;
	btrcShimMutexUnlock(&gTel.lock);
	return v + (btrcShimLivePendingHitchMs() >= 33.33 ? 1ULL : 0ULL);
}

uint64_t btrcShimTelemetryHitches100Ms(void) {
	btrcShimMutexLock(&gTel.lock);
	uint64_t v = gTel.hitches100Ms;
	btrcShimMutexUnlock(&gTel.lock);
	return v + (btrcShimLivePendingHitchMs() >= 100.0 ? 1ULL : 0ULL);
}

uint64_t btrcShimTelemetryHitches500Ms(void) {
	btrcShimMutexLock(&gTel.lock);
	uint64_t v = gTel.hitches500Ms;
	btrcShimMutexUnlock(&gTel.lock);
	return v + (btrcShimLivePendingHitchMs() >= 500.0 ? 1ULL : 0ULL);
}

uint64_t btrcShimTelemetryFrameCount(void) {
	btrcShimMutexLock(&gTel.lock);
	uint64_t v = gTel.frameCount;
	btrcShimMutexUnlock(&gTel.lock);
	return v;
}

uint64_t btrcShimTelemetryGpuErrorCount(void) {
	btrcShimMutexLock(&gTel.lock);
	uint64_t v = gTel.gpuErrorCount;
	btrcShimMutexUnlock(&gTel.lock);
	return v;
}

uint64_t btrcShimTelemetryInputEventsReceived(void) {
	return atomic_load_explicit(&gTel.inputEventsReceived, memory_order_relaxed);
}

double btrcShimTelemetryDisplayRefreshHz(void) {
	double hz = btrcShimTelQueryDisplayRefreshHz();
	btrcShimMutexLock(&gTel.lock);
	if (isfinite(hz) && hz > 0.0) {
		gTel.displayRefreshHz = hz;
	}
	double out = gTel.displayRefreshHz;
	btrcShimMutexUnlock(&gTel.lock);
	return out > 0.0 ? out : 60.0;
}

double btrcShimTelemetryPhysFootprintMb(void) {
	double phys = 0.0, internal = 0.0, comp = 0.0, u = 0.0, s = 0.0;
	btrcShimQueryVmAndCpu(&phys, &internal, &comp, &u, &s);
	return phys;
}

double btrcShimTelemetryGpuAllocatedMb(void) {
	uint64_t bytes = atomic_load_explicit(&gTel.gpuAllocatedBytes, memory_order_relaxed);
	return (double)bytes / (1024.0 * 1024.0);
}

int btrcShimTelemetryProcessId(void) { return btrcShimPid(); }

double btrcShimDriverMonotonicSeconds(void) { return (double)btrcShimNowNs() / 1e9; }

/* ------------------------------------------------------------------ */
/* Zero-dependency pure-C11 PNG encoder (off-UI-thread screenshots)   */
/* ------------------------------------------------------------------ */

static uint64_t btrcShimFnv1a64(const unsigned char* bytes, size_t len) {
	uint64_t h = 14695981039346656037ULL;
	for (size_t i = 0u; i < len; i++) {
		h ^= (uint64_t)bytes[i];
		h *= 1099511628211ULL;
	}
	return h;
}

static uint32_t btrcShimCrc32Update(uint32_t crc, const unsigned char* data, size_t len) {
	uint32_t c = crc;
	for (size_t i = 0u; i < len; i++) {
		c ^= (uint32_t)data[i];
		for (int bit = 0; bit < 8; bit++) {
			c = (c & 1u) != 0u ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
		}
	}
	return c;
}

static void btrcShimPutBe32(unsigned char* dst, uint32_t v) {
	dst[0] = (unsigned char)((v >> 24) & 0xFFu);
	dst[1] = (unsigned char)((v >> 16) & 0xFFu);
	dst[2] = (unsigned char)((v >> 8) & 0xFFu);
	dst[3] = (unsigned char)(v & 0xFFu);
}

static bool btrcShimWritePngChunk(FILE* fp, const char tag[4], const unsigned char* data, size_t len) {
	unsigned char header[8];
	btrcShimPutBe32(header, (uint32_t)len);
	memcpy(header + 4, tag, 4u);
	if (fwrite(header, 1u, 8u, fp) != 8u) {
		return false;
	}
	if (len > 0u && fwrite(data, 1u, len, fp) != len) {
		return false;
	}
	uint32_t crc = 0xFFFFFFFFu;
	crc = btrcShimCrc32Update(crc, (const unsigned char*)tag, 4u);
	if (len > 0u) {
		crc = btrcShimCrc32Update(crc, data, len);
	}
	unsigned char tail[4];
	btrcShimPutBe32(tail, crc ^ 0xFFFFFFFFu);
	return fwrite(tail, 1u, 4u, fp) == 4u;
}

static bool btrcShimWriteRgbaPng(const char* path, const unsigned char* rgba, int width, int height) {
	if (path == NULL || path[0] == '\0' || rgba == NULL || width <= 0 || height <= 0 || width > 16384 || height > 16384) {
		return false;
	}
	size_t stride = (size_t)width * 4u;
	size_t rawLen = (size_t)height * (stride + 1u);
	unsigned char* raw = (unsigned char*)malloc(rawLen);
	if (raw == NULL) {
		return false;
	}
	uint32_t s1 = 1u;
	uint32_t s2 = 0u;
	for (int y = 0; y < height; y++) {
		unsigned char* dst = raw + (size_t)y * (stride + 1u);
		dst[0] = 0u; /* PNG filter type 0 (None) */
		memcpy(dst + 1u, rgba + (size_t)y * stride, stride);
		for (size_t i = 0u; i < stride + 1u; i++) {
			s1 += (uint32_t)dst[i];
			if (s1 >= 65521u) {
				s1 -= 65521u;
			}
			s2 += s1;
			if (s2 >= 65521u) {
				s2 -= 65521u;
			}
		}
	}
	uint32_t adler = (s2 << 16) | s1;

	/* Wrap raw scanlines in RFC 1950 zlib stream with RFC 1951 stored DEFLATE blocks. */
	size_t blockCount = (rawLen + 65534u) / 65535u;
	if (blockCount == 0u) {
		blockCount = 1u;
	}
	size_t zLen = 2u + rawLen + blockCount * 5u + 4u;
	unsigned char* zbuf = (unsigned char*)malloc(zLen);
	if (zbuf == NULL) {
		free(raw);
		return false;
	}
	size_t zPos = 0u;
	zbuf[zPos++] = 0x78u; /* CMF: DEFLATE, 32K window */
	zbuf[zPos++] = 0x01u; /* FLG: no dict, check bits (0x7801 % 31 == 0) */
	size_t off = 0u;
	while (off < rawLen || off == 0u) {
		size_t chunk = rawLen - off;
		if (chunk > 65535u) {
			chunk = 65535u;
		}
		bool finalBlock = (off + chunk) >= rawLen;
		zbuf[zPos++] = finalBlock ? 0x01u : 0x00u;
		uint16_t len16 = (uint16_t)chunk;
		uint16_t nlen16 = (uint16_t)(~len16);
		zbuf[zPos++] = (unsigned char)(len16 & 0xFFu);
		zbuf[zPos++] = (unsigned char)((len16 >> 8) & 0xFFu);
		zbuf[zPos++] = (unsigned char)(nlen16 & 0xFFu);
		zbuf[zPos++] = (unsigned char)((nlen16 >> 8) & 0xFFu);
		if (chunk > 0u) {
			memcpy(zbuf + zPos, raw + off, chunk);
			zPos += chunk;
		}
		off += chunk;
		if (finalBlock) {
			break;
		}
	}
	btrcShimPutBe32(zbuf + zPos, adler);
	zPos += 4u;
	free(raw);

	FILE* fp = fopen(path, "wb");
	if (fp == NULL) {
		free(zbuf);
		return false;
	}
	static const unsigned char kPngSig[8] = {0x89u, 0x50u, 0x4Eu, 0x47u, 0x0Du, 0x0Au, 0x1Au, 0x0Au};
	unsigned char ihdr[13];
	btrcShimPutBe32(ihdr + 0, (uint32_t)width);
	btrcShimPutBe32(ihdr + 4, (uint32_t)height);
	ihdr[8] = 8u;  /* bit depth */
	ihdr[9] = 6u;  /* RGBA */
	ihdr[10] = 0u; /* compression */
	ihdr[11] = 0u; /* filter */
	ihdr[12] = 0u; /* interlace */

	bool ok = fwrite(kPngSig, 1u, 8u, fp) == 8u && btrcShimWritePngChunk(fp, "IHDR", ihdr, 13u) &&
			  btrcShimWritePngChunk(fp, "IDAT", zbuf, zPos) && btrcShimWritePngChunk(fp, "IEND", NULL, 0u);
	int rc = fclose(fp);
	free(zbuf);
	return ok && rc == 0;
}

/* ------------------------------------------------------------------ */
/* Live App-Driver Socket Server (AF_UNIX + tcp://host:port)          */
/* ------------------------------------------------------------------ */

#if defined(_WIN32)
typedef SOCKET BtrcShimSock;
#define BTRC_SHIM_INVALID_SOCK INVALID_SOCKET
static void btrcShimCloseSock(BtrcShimSock s) {
	if (s != INVALID_SOCKET) {
		closesocket(s);
	}
}
static void btrcShimSetNonBlocking(BtrcShimSock s) {
	u_long mode = 1u;
	(void)ioctlsocket(s, (long)FIONBIO, &mode);
}
#else
typedef int BtrcShimSock;
#define BTRC_SHIM_INVALID_SOCK (-1)
static void btrcShimCloseSock(BtrcShimSock s) {
	if (s >= 0) {
		close(s);
	}
}
static void btrcShimSetNonBlocking(BtrcShimSock s) {
	int flags = fcntl(s, F_GETFL, 0);
	if (flags >= 0) {
		(void)fcntl(s, F_SETFL, flags | O_NONBLOCK);
	}
}
#endif

typedef struct BtrcShimPendingShot {
	bool active;
	int requestId;
	bool hasRequestId;
	char* path;
	unsigned char* rgba;
	int width;
	int height;
} BtrcShimPendingShot;

typedef struct BtrcShimDriverState {
	BtrcShimMutex lock;
	BtrcShimCond responseCond;
	BtrcShimThread thread;
	bool running;
	bool stopRequested;
	bool isUnix;
	BtrcShimSock listenFd;
#if !defined(_WIN32)
	int wakePipe[2];
#endif
	char unixPath[256];
	char boundAddress[256];
	BtrcShimDriverWakeCallback wakeCallback;

	char* pendingRequest;
	char* responseJson;
	bool responseReady;
	BtrcShimPendingShot pendingShot;
} BtrcShimDriverState;

static BtrcShimDriverState gDriver = {
	.lock = BTRC_SHIM_MUTEX_INIT,
	.responseCond = BTRC_SHIM_COND_INIT,
	.running = false,
	.stopRequested = false,
	.isUnix = false,
	.listenFd = BTRC_SHIM_INVALID_SOCK,
#if !defined(_WIN32)
	.wakePipe = {-1, -1},
#endif
	.unixPath = {0},
	.boundAddress = {0},
	.wakeCallback = NULL,
	.pendingRequest = NULL,
	.responseJson = NULL,
	.responseReady = false,
};

static char* btrcShimDriverWriteShotOnWorker(const BtrcShimPendingShot* shot) {
	BtrcShimJsonBuf j;
	btrcShimJsonInit(&j, 512u);
	if (shot->rgba == NULL || shot->width <= 0 || shot->height <= 0 || shot->path == NULL || shot->path[0] == '\0') {
		btrcShimJsonAppendStr(&j, "{\"ok\":false,\"error\":\"invalid screenshot capture\"}");
		return j.data;
	}
	size_t byteCount = (size_t)shot->width * (size_t)shot->height * 4u;
	uint64_t hash = btrcShimFnv1a64(shot->rgba, byteCount);
	if (!btrcShimWriteRgbaPng(shot->path, shot->rgba, shot->width, shot->height)) {
		btrcShimJsonAppendStr(&j, "{\"ok\":false,\"error\":\"failed to write PNG file\"}");
		return j.data;
	}
	btrcShimJsonAppendStr(&j, "{");
	if (shot->hasRequestId) {
		btrcShimJsonAppendFmt(&j, "\"id\":%d,", shot->requestId);
	}
	btrcShimJsonAppendStr(&j, "\"ok\":true,\"path\":");
	btrcShimJsonAppendEscaped(&j, shot->path);
	btrcShimJsonAppendFmt(&j, ",\"width\":%d,\"height\":%d,\"hash\":\"%016llx\"}", shot->width, shot->height, (unsigned long long)hash);
	return j.data;
}

static bool btrcShimDriverWriteAll(BtrcShimSock fd, const char* data, size_t len) {
	size_t off = 0u;
	while (off < len) {
#if defined(_WIN32)
		int n = send(fd, data + off, (int)(len - off), 0);
		if (n == SOCKET_ERROR) {
			int err = WSAGetLastError();
			if (err == WSAEWOULDBLOCK) {
				fd_set wfds;
				FD_ZERO(&wfds);
				FD_SET(fd, &wfds);
				struct timeval tv = {1, 0};
				if (select(0, NULL, &wfds, NULL, &tv) <= 0) {
					return false;
				}
				continue;
			}
			return false;
		}
		if (n <= 0) {
			return false;
		}
		off += (size_t)n;
#else
		ssize_t n = send(fd, data + off, len - off, 0);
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
#endif
	}
	return true;
}

static void btrcShimDriverWakeOnUi(void* context) {
	(void)context;
	btrcShimMutexLock(&gDriver.lock);
	BtrcShimDriverWakeCallback cb = gDriver.wakeCallback;
	btrcShimMutexUnlock(&gDriver.lock);
	if (cb != NULL) {
		cb();
	}
}

static char* btrcShimDriverDispatchLine(const char* line) {
	btrcShimMutexLock(&gDriver.lock);
	if (gDriver.stopRequested) {
		btrcShimMutexUnlock(&gDriver.lock);
		return btrcShimStrdup("{\"ok\":false,\"error\":\"driver stopping\"}");
	}
	free(gDriver.pendingRequest);
	gDriver.pendingRequest = btrcShimStrdup(line);
	free(gDriver.responseJson);
	gDriver.responseJson = NULL;
	gDriver.responseReady = false;
	gDriver.pendingShot.active = false;
	BtrcShimDriverWakeCallback wakeCb = gDriver.wakeCallback;
	btrcShimMutexUnlock(&gDriver.lock);

	if (wakeCb == NULL) {
		return btrcShimStrdup("{\"ok\":false,\"error\":\"no driver wake callback registered\"}");
	}
	if (!btrcShimPost(btrcShimDriverWakeOnUi, NULL)) {
		return btrcShimStrdup("{\"ok\":false,\"error\":\"failed to post driver request onto UI thread\"}");
	}

	btrcShimMutexLock(&gDriver.lock);
	while (!gDriver.responseReady && !gDriver.stopRequested) {
		btrcShimCondTimedWaitMs(&gDriver.responseCond, &gDriver.lock, 50u);
	}
	bool hasShot = gDriver.pendingShot.active;
	BtrcShimPendingShot shot = gDriver.pendingShot;
	memset(&gDriver.pendingShot, 0, sizeof(gDriver.pendingShot));
	char* resp = gDriver.responseJson;
	gDriver.responseJson = NULL;
	gDriver.responseReady = false;
	btrcShimMutexUnlock(&gDriver.lock);

	if (hasShot) {
		free(resp);
		resp = btrcShimDriverWriteShotOnWorker(&shot);
		free(shot.path);
		free(shot.rgba);
	}
	if (resp == NULL) {
		resp = btrcShimStrdup("{\"ok\":false,\"error\":\"driver closed before response\"}");
	}
	return resp;
}

static void btrcShimDriverHandleClient(BtrcShimSock clientFd) {
	size_t cap = 4096u;
	size_t len = 0u;
	char* buf = (char*)malloc(cap);
	if (buf == NULL) {
		return;
	}

	while (true) {
		btrcShimMutexLock(&gDriver.lock);
		bool stopping = gDriver.stopRequested;
#if !defined(_WIN32)
		int wakeFd = gDriver.wakePipe[0];
#endif
		btrcShimMutexUnlock(&gDriver.lock);
		if (stopping) {
			break;
		}

#if defined(_WIN32)
		fd_set rfds;
		FD_ZERO(&rfds);
		FD_SET(clientFd, &rfds);
		struct timeval tv = {0, 50000};
		int sr = select(0, &rfds, NULL, NULL, &tv);
		if (sr < 0) {
			break;
		}
		if (sr == 0) {
			continue;
		}
#else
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
#endif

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

#if defined(_WIN32)
		int n = recv(clientFd, buf + len, (int)(cap - len - 1u), 0);
		if (n == SOCKET_ERROR) {
			if (WSAGetLastError() == WSAEWOULDBLOCK) {
				continue;
			}
			break;
		}
		if (n == 0) {
			break;
		}
#else
		ssize_t n = recv(clientFd, buf + len, cap - len - 1u, 0);
		if (n < 0) {
			if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK) {
				continue;
			}
			break;
		}
		if (n == 0) {
			break;
		}
#endif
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
				char* reply = btrcShimDriverDispatchLine(buf + start);
				if (reply != NULL) {
					size_t rlen = strlen(reply);
					bool ok = btrcShimDriverWriteAll(clientFd, reply, rlen) && btrcShimDriverWriteAll(clientFd, "\n", 1u);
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

static void btrcShimDriverLoop(void) {
	while (true) {
		btrcShimMutexLock(&gDriver.lock);
		bool stopping = gDriver.stopRequested;
		BtrcShimSock listenFd = gDriver.listenFd;
#if !defined(_WIN32)
		int wakeFd = gDriver.wakePipe[0];
#endif
		btrcShimMutexUnlock(&gDriver.lock);
		if (stopping || listenFd == BTRC_SHIM_INVALID_SOCK) {
			break;
		}

#if defined(_WIN32)
		fd_set rfds;
		FD_ZERO(&rfds);
		FD_SET(listenFd, &rfds);
		struct timeval tv = {0, 50000};
		int sr = select(0, &rfds, NULL, NULL, &tv);
		if (sr < 0) {
			break;
		}
		if (sr > 0 && FD_ISSET(listenFd, &rfds)) {
			BtrcShimSock clientFd = accept(listenFd, NULL, NULL);
			if (clientFd != BTRC_SHIM_INVALID_SOCK) {
				btrcShimSetNonBlocking(clientFd);
				btrcShimDriverHandleClient(clientFd);
				btrcShimCloseSock(clientFd);
			}
		}
#else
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
			BtrcShimSock clientFd = accept(listenFd, NULL, NULL);
			if (clientFd != BTRC_SHIM_INVALID_SOCK) {
				btrcShimSetNonBlocking(clientFd);
				btrcShimDriverHandleClient(clientFd);
				btrcShimCloseSock(clientFd);
			}
		}
#endif
	}
}

#if defined(_WIN32)
static DWORD WINAPI btrcShimDriverThreadMain(LPVOID unused) {
	(void)unused;
	btrcShimDriverLoop();
	return 0u;
}
#else
static void* btrcShimDriverThreadMain(void* unused) {
	(void)unused;
	btrcShimDriverLoop();
	return NULL;
}
#endif

static bool btrcShimParseTcpAddress(const char* address, char* hostOut, size_t hostCap, uint16_t* portOut) {
	const char* rest = address;
	if (strncmp(rest, "tcp://", 6u) == 0) {
		rest += 6u;
	}
	const char* colon = strrchr(rest, ':');
	if (colon == NULL || colon == rest || colon[1] == '\0') {
		return false;
	}
	size_t hostLen = (size_t)(colon - rest);
	if (hostLen >= hostCap) {
		return false;
	}
	memcpy(hostOut, rest, hostLen);
	hostOut[hostLen] = '\0';
	if (strcmp(hostOut, "localhost") == 0) {
		snprintf(hostOut, hostCap, "127.0.0.1");
	}
	char* endPtr = NULL;
	unsigned long port = strtoul(colon + 1, &endPtr, 10);
	if (endPtr == NULL || *endPtr != '\0' || port > 65535UL) {
		return false;
	}
	*portOut = (uint16_t)port;
	return true;
}

static bool btrcShimLooksLikeTcpAddress(const char* address) {
	if (address == NULL || address[0] == '\0') {
		return false;
	}
	if (strncmp(address, "tcp://", 6u) == 0) {
		return true;
	}
	/* Also accept bare loopback host:port (e.g. "127.0.0.1:9455" or "localhost:9455") */
	if (strncmp(address, "127.0.0.1:", 10u) == 0 || strncmp(address, "localhost:", 10u) == 0) {
		return true;
	}
	return false;
}

bool btrcShimDriverStart(const char* address, BtrcShimDriverWakeCallback wakeCallback) {
	if (address == NULL || address[0] == '\0' || wakeCallback == NULL) {
		return false;
	}
#if defined(_WIN32)
	static bool gWsaReady = false;
	if (!gWsaReady) {
		WSADATA wsa;
		if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) {
			return false;
		}
		gWsaReady = true;
	}
#endif

	btrcShimMutexLock(&gDriver.lock);
	if (gDriver.running) {
		btrcShimMutexUnlock(&gDriver.lock);
		return true;
	}

#if !defined(_WIN32)
	if (pipe(gDriver.wakePipe) != 0) {
		btrcShimMutexUnlock(&gDriver.lock);
		return false;
	}
	(void)fcntl(gDriver.wakePipe[0], F_SETFL, O_NONBLOCK);
	(void)fcntl(gDriver.wakePipe[1], F_SETFL, O_NONBLOCK);
#endif

	BtrcShimSock fd = BTRC_SHIM_INVALID_SOCK;
	bool isUnix = !btrcShimLooksLikeTcpAddress(address);
	char boundBuf[256];
	boundBuf[0] = '\0';
	char unixBuf[256];
	unixBuf[0] = '\0';

	if (!isUnix) {
		char host[128];
		uint16_t port = 0u;
		if (!btrcShimParseTcpAddress(address, host, sizeof(host), &port)) {
			goto fail_pipe;
		}
		fd = socket(AF_INET, SOCK_STREAM, 0);
		if (fd == BTRC_SHIM_INVALID_SOCK) {
			goto fail_pipe;
		}
		int reuse = 1;
		(void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, (const char*)&reuse, (socklen_t)sizeof(reuse));
		btrcShimSetNonBlocking(fd);

		struct sockaddr_in addr;
		memset(&addr, 0, sizeof(addr));
		addr.sin_family = AF_INET;
		addr.sin_port = htons(port);
		if (inet_pton(AF_INET, host, &addr.sin_addr) != 1) {
			goto fail_sock;
		}
		if (bind(fd, (const struct sockaddr*)&addr, (socklen_t)sizeof(addr)) != 0 || listen(fd, 8) != 0) {
			goto fail_sock;
		}
		struct sockaddr_in actual;
		memset(&actual, 0, sizeof(actual));
		socklen_t actualLen = (socklen_t)sizeof(actual);
		if (getsockname(fd, (struct sockaddr*)&actual, &actualLen) == 0) {
			uint16_t actualPort = ntohs(actual.sin_port);
			snprintf(boundBuf, sizeof(boundBuf), "tcp://%s:%u", host, (unsigned int)actualPort);
		} else {
			snprintf(boundBuf, sizeof(boundBuf), "tcp://%s:%u", host, (unsigned int)port);
		}
	} else {
#if defined(_WIN32) && !defined(BTRC_SHIM_WIN_HAS_AFUNIX)
		goto fail_pipe;
#else
		if (strlen(address) >= sizeof(((struct sockaddr_un*)0)->sun_path)) {
			goto fail_pipe;
		}
		fd = socket(AF_UNIX, SOCK_STREAM, 0);
		if (fd == BTRC_SHIM_INVALID_SOCK) {
			goto fail_pipe;
		}
		btrcShimSetNonBlocking(fd);
#if defined(_WIN32)
		(void)DeleteFileA(address);
#else
		(void)unlink(address);
#endif
		struct sockaddr_un addr;
		memset(&addr, 0, sizeof(addr));
		addr.sun_family = AF_UNIX;
		strncpy(addr.sun_path, address, sizeof(addr.sun_path) - 1u);
		if (bind(fd, (const struct sockaddr*)&addr, (socklen_t)sizeof(addr)) != 0 || listen(fd, 8) != 0) {
			goto fail_sock;
		}
#if !defined(_WIN32)
		(void)chmod(address, 0600);
#endif
		snprintf(unixBuf, sizeof(unixBuf), "%s", address);
		snprintf(boundBuf, sizeof(boundBuf), "%s", address);
#endif
	}

	gDriver.listenFd = fd;
	gDriver.isUnix = isUnix;
	snprintf(gDriver.unixPath, sizeof(gDriver.unixPath), "%s", unixBuf);
	snprintf(gDriver.boundAddress, sizeof(gDriver.boundAddress), "%s", boundBuf);
	gDriver.wakeCallback = wakeCallback;
	gDriver.stopRequested = false;
	gDriver.responseReady = false;

#if defined(_WIN32)
	gDriver.thread = CreateThread(NULL, 0u, btrcShimDriverThreadMain, NULL, 0u, NULL);
	if (gDriver.thread == NULL) {
		goto fail_bind;
	}
#else
	if (pthread_create(&gDriver.thread, NULL, btrcShimDriverThreadMain, NULL) != 0) {
		goto fail_bind;
	}
#endif
	gDriver.running = true;
	btrcShimMutexUnlock(&gDriver.lock);
	return true;

fail_bind:
	if (isUnix && unixBuf[0] != '\0') {
#if defined(_WIN32)
		(void)DeleteFileA(unixBuf);
#else
		(void)unlink(unixBuf);
#endif
	}
	gDriver.listenFd = BTRC_SHIM_INVALID_SOCK;
	gDriver.unixPath[0] = '\0';
	gDriver.boundAddress[0] = '\0';
	gDriver.wakeCallback = NULL;
fail_sock:
	btrcShimCloseSock(fd);
fail_pipe:
#if !defined(_WIN32)
	if (gDriver.wakePipe[0] >= 0) {
		close(gDriver.wakePipe[0]);
		gDriver.wakePipe[0] = -1;
	}
	if (gDriver.wakePipe[1] >= 0) {
		close(gDriver.wakePipe[1]);
		gDriver.wakePipe[1] = -1;
	}
#endif
	btrcShimMutexUnlock(&gDriver.lock);
	return false;
}

void btrcShimDriverStop(void) {
	btrcShimMutexLock(&gDriver.lock);
	if (!gDriver.running) {
		btrcShimMutexUnlock(&gDriver.lock);
		return;
	}
	gDriver.stopRequested = true;
	gDriver.wakeCallback = NULL;
	btrcShimCondBroadcast(&gDriver.responseCond);
#if !defined(_WIN32)
	if (gDriver.wakePipe[1] >= 0) {
		char b = 'q';
		ssize_t ignored = write(gDriver.wakePipe[1], &b, 1u);
		(void)ignored;
	}
#endif
	BtrcShimThread tid = gDriver.thread;
	gDriver.running = false;
	btrcShimMutexUnlock(&gDriver.lock);

#if defined(_WIN32)
	WaitForSingleObject(tid, INFINITE);
	CloseHandle(tid);
#else
	pthread_join(tid, NULL);
#endif

	btrcShimMutexLock(&gDriver.lock);
	if (gDriver.listenFd != BTRC_SHIM_INVALID_SOCK) {
		btrcShimCloseSock(gDriver.listenFd);
		gDriver.listenFd = BTRC_SHIM_INVALID_SOCK;
	}
#if !defined(_WIN32)
	if (gDriver.wakePipe[0] >= 0) {
		close(gDriver.wakePipe[0]);
		gDriver.wakePipe[0] = -1;
	}
	if (gDriver.wakePipe[1] >= 0) {
		close(gDriver.wakePipe[1]);
		gDriver.wakePipe[1] = -1;
	}
#endif
	if (gDriver.isUnix && gDriver.unixPath[0] != '\0') {
#if defined(_WIN32)
		(void)DeleteFileA(gDriver.unixPath);
#else
		(void)unlink(gDriver.unixPath);
#endif
	}
	gDriver.isUnix = false;
	gDriver.unixPath[0] = '\0';
	gDriver.boundAddress[0] = '\0';
	free(gDriver.pendingRequest);
	gDriver.pendingRequest = NULL;
	free(gDriver.responseJson);
	gDriver.responseJson = NULL;
	free(gDriver.pendingShot.path);
	free(gDriver.pendingShot.rgba);
	memset(&gDriver.pendingShot, 0, sizeof(gDriver.pendingShot));
	gDriver.responseReady = false;
	btrcShimMutexUnlock(&gDriver.lock);
}

bool btrcShimDriverIsRunning(void) {
	btrcShimMutexLock(&gDriver.lock);
	bool r = gDriver.running;
	btrcShimMutexUnlock(&gDriver.lock);
	return r;
}

BtrcShimTelemetryBuffer* btrcShimDriverBoundAddress(void) {
	btrcShimMutexLock(&gDriver.lock);
	char* copy = btrcShimStrdup(gDriver.boundAddress);
	btrcShimMutexUnlock(&gDriver.lock);
	if (copy == NULL) {
		return NULL;
	}
	BtrcShimTelemetryBuffer* out = (BtrcShimTelemetryBuffer*)malloc(sizeof(BtrcShimTelemetryBuffer));
	if (out == NULL) {
		free(copy);
		return NULL;
	}
	out->data = copy;
	out->length = strlen(copy);
	return out;
}

BtrcShimTelemetryBuffer* btrcShimDriverTakePendingRequest(void) {
	btrcShimMutexLock(&gDriver.lock);
	char* req = gDriver.pendingRequest;
	gDriver.pendingRequest = NULL;
	btrcShimMutexUnlock(&gDriver.lock);
	if (req == NULL) {
		return NULL;
	}
	BtrcShimTelemetryBuffer* out = (BtrcShimTelemetryBuffer*)malloc(sizeof(BtrcShimTelemetryBuffer));
	if (out == NULL) {
		free(req);
		return NULL;
	}
	out->data = req;
	out->length = strlen(req);
	return out;
}

void btrcShimDriverCompleteResponse(const char* jsonResponse) {
	btrcShimMutexLock(&gDriver.lock);
	free(gDriver.responseJson);
	gDriver.responseJson = btrcShimStrdup(jsonResponse != NULL ? jsonResponse : "{\"ok\":true}");
	gDriver.pendingShot.active = false;
	gDriver.responseReady = true;
	btrcShimCondBroadcast(&gDriver.responseCond);
	btrcShimMutexUnlock(&gDriver.lock);
}

void btrcShimDriverCompleteScreenshotResponse(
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
		pathCopy = btrcShimStrdup(path);
		if (copy != NULL && pathCopy != NULL) {
			memcpy(copy, rgba, byteCount);
		} else {
			free(copy);
			free(pathCopy);
			copy = NULL;
			pathCopy = NULL;
		}
	}

	btrcShimMutexLock(&gDriver.lock);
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
		gDriver.responseJson = btrcShimStrdup("{\"ok\":false,\"error\":\"screenshot capture failed\"}");
	}
	gDriver.responseReady = true;
	btrcShimCondBroadcast(&gDriver.responseCond);
	btrcShimMutexUnlock(&gDriver.lock);
}
