#pragma once

#include <webgpu.h>

/* The legacy classes reach the driver's wgpu device through these. */
#include "Wgpu/WgpuInterop.h"

typedef void (*BtrcWGPUQueueWorkDoneCallback)(WGPUQueueWorkDoneStatus status, void *userdata1, void *userdata2);

typedef struct BtrcWGPUQueueWorkDoneCallbackInfo {
	WGPUCallbackMode mode;
	BtrcWGPUQueueWorkDoneCallback callback;
	void *userdata1;
	void *userdata2;
} BtrcWGPUQueueWorkDoneCallbackInfo;

WGPUFuture btrcWgpuQueueOnSubmittedWorkDone(WGPUQueue queue, BtrcWGPUQueueWorkDoneCallbackInfo callbackInfo);
