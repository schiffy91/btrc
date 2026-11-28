/* The controls of the recording fake driver (../fake_driver.h) as a btrc
 * binding: plain scalars only. A test package compiles FakeGPU.c beside it. */
#ifndef BTRC_GPU_FAKE_GPU_BINDING_H
#define BTRC_GPU_FAKE_GPU_BINDING_H

#include <stdint.h>

/* Makes the fake the only backend the driver front selects from. */
void fakeGpuInstall(void);
/* 0: fences signal at submit. 1: pending until fakeGpuReleaseFences. 2: failed. */
void fakeGpuSetFenceMode(uint32_t mode);
void fakeGpuReleaseFences(void);
void fakeGpuSetLimits(uint32_t maxTextureDimension2D, uint32_t maxTextureDimension3D, uint32_t maxTextureArrayLayers, uint64_t maxBufferSize, uint64_t maxBufferBindingSize, uint64_t totalMemory);
/* Calls of one BtrcGpuDriver member since the install. */
uint32_t fakeGpuCallCount(const char* member);

#endif /* BTRC_GPU_FAKE_GPU_BINDING_H */
