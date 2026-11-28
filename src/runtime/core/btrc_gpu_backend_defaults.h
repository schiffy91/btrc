/* Generated from src/language/gpu.toml by src/compiler/codegen/gpu.py.
 * Do not edit by hand.
 *
 * The backend the driver front opens on each platform when neither the
 * device descriptor nor BTRC_GPU_BACKEND names one. Include after
 * btrc_gpu_driver.h, which defines the BtrcGpuBackend values. iOS is told
 * apart from macOS by <TargetConditionals.h>. */
#ifndef BTRC_GPU_BACKEND_DEFAULTS_H
#define BTRC_GPU_BACKEND_DEFAULTS_H

#if defined(__APPLE__)
#include <TargetConditionals.h>
#if TARGET_OS_IPHONE
#define BTRC_GPU_TARGET_IOS 1
#endif
#endif

#define BTRC_GPU_DEFAULT_BACKEND_MACOS BTRC_GPU_BACKEND_METAL
#define BTRC_GPU_DEFAULT_BACKEND_IOS BTRC_GPU_BACKEND_METAL
#define BTRC_GPU_DEFAULT_BACKEND_LINUX BTRC_GPU_BACKEND_VULKAN
#define BTRC_GPU_DEFAULT_BACKEND_WINDOWS BTRC_GPU_BACKEND_VULKAN
#define BTRC_GPU_DEFAULT_BACKEND_ANDROID BTRC_GPU_BACKEND_VULKAN

#if defined(__ANDROID__)
#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_DEFAULT_BACKEND_ANDROID
#define BTRC_GPU_DEFAULT_BACKEND_NAME "vulkan"
#elif defined(__APPLE__) && defined(BTRC_GPU_TARGET_IOS)
#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_DEFAULT_BACKEND_IOS
#define BTRC_GPU_DEFAULT_BACKEND_NAME "metal"
#elif defined(__APPLE__)
#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_DEFAULT_BACKEND_MACOS
#define BTRC_GPU_DEFAULT_BACKEND_NAME "metal"
#elif defined(_WIN32)
#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_DEFAULT_BACKEND_WINDOWS
#define BTRC_GPU_DEFAULT_BACKEND_NAME "vulkan"
#elif defined(__linux__)
#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_DEFAULT_BACKEND_LINUX
#define BTRC_GPU_DEFAULT_BACKEND_NAME "vulkan"
#else
#define BTRC_GPU_DEFAULT_BACKEND BTRC_GPU_BACKEND_AUTO
#define BTRC_GPU_DEFAULT_BACKEND_NAME ""
#endif

#endif /* BTRC_GPU_BACKEND_DEFAULTS_H */
