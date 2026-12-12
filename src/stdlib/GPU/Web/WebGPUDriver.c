/* The WebGPU backend of the btrc GPU driver.
 *
 * One translation unit. It exports `btrc_gpu_webgpu_driver`, the table of
 * src/runtime/gpu/btrc_gpu_driver.h, and consumes WGSL payloads. It binds the
 * browser's `navigator.gpu` with EM_JS, the way the Web providers of
 * Library.UI.Native and Library.Media.Audio bind their browser APIs, and
 * links nothing but Emscripten's own runtime: no WebGPU C header, no Dawn.
 *
 * Shape. Each C object holds the index of a JavaScript record in
 * `Module.btrcGpu.objects`; the record holds the browser object. The C side
 * packs descriptors into 32-bit words and the JavaScript side reads them, so
 * no JavaScript depends on a C struct's layout except BtrcGpuError, whose
 * layout is asserted below.
 *
 * Layouts. Every bind group layout, vertex layout and pipeline is built from
 * the shader and pipeline descriptors; nothing is reflected from the WGSL.
 * The WGSL emitter puts a compute or vertex entry's bindings in group 0 and
 * a pixel entry's in group 1, each at its slot, and declares the uniform
 * block as a read-only storage buffer. `@specialize` values are WGSL
 * `override` constants keyed by their position.
 *
 * Storage modes (BtrcGpuStorageMode). A browser never shares memory with the
 * GPU, so this backend takes the header's discrete-GPU form for every mode
 * that has a host address:
 *
 *   DEVICE    a GPUBuffer; no host address.
 *   SHARED    a GPUBuffer and a host mirror in wasm memory.
 *   UPLOAD    `buffer_did_modify` records a dirty range of the mirror, which
 *   READBACK  `batch_submit` writes to the GPUBuffer of every buffer the
 *             batch names, before the batch's commands. The bytes a batch
 *             writes on the device are copied back to the mirror after its
 *             commands, so the host reads them once the fence signals.
 *
 * Batches. A batch records commands as closures and encodes them at
 * `batch_submit`, inside validation, out-of-memory and internal error
 * scopes, so an error the browser raises for the batch reaches that batch's
 * fence as FAILED with the browser's message and no other batch's. An error
 * raised outside a batch (creating an object) arrives at the device's
 * `uncapturederror` event and fails the next fence that completes.
 *
 * Uniform blocks are written, when a command is recorded, into chunks the
 * device recycles: a batch takes chunks from the device's free list and
 * returns them when its work completes.
 *
 * Waiting. `fence_wait`, `device_wait_idle`, `device_open`, `available` and
 * pipeline creation wait on the browser's promises through Asyncify
 * (EM_ASYNC_JS): the wasm stack is suspended and the page's event loop runs
 * until the promise settles or the time runs out. The link plan adds
 * `-sASYNCIFY` to every program that links this file. Emscripten suspends
 * one stack at a time, so a wait must not start from a browser event that
 * arrives while another wait is suspended.
 *
 * Surfaces. A surface is a `<canvas>` found by its CSS selector. A canvas
 * has no acquire step: the browser hands out the texture of the current
 * frame on request and presents it when the page's task ends. The frame a
 * surface lends is therefore resolved when the batch that draws to it is
 * encoded, and `batch_present` records nothing: draw and submit in the task
 * that acquired the frame. A frame that is acquired and never drawn leaves
 * the canvas as it was.
 *
 * Limits of the platform, each reported as an error and never worked around
 * silently:
 *
 *   - Textures have 1 or 4 samples.
 *   - A buffer binds at a multiple of the device's
 *     `minStorageBufferOffsetAlignment` (256 bytes on current browsers).
 *   - Buffer copies move whole 4-byte words.
 *   - A canvas presents with the compositor; there is no immediate mode.
 *   - A canvas has no Rec. 2020 color space.
 *   - WGSL has no 64-bit, 16-bit float or 8-bit storage types, so the device
 *     reports none of those features.
 *
 * Lifetime. A batch holds every buffer and texture it records. Destroying
 * one releases the browser object only when no batch that recorded it is
 * still open or running and the device's submitted work has completed, as
 * the Metal and Vulkan backends do. A mirrored buffer destroyed while a
 * batch holds it sends the host's last changes to the device first.
 *
 * Strict C11; compiles with -pedantic-errors -Wall -Wextra -Werror under
 * emcc. Two things follow from that. An EM_JS block expands to whole
 * declarations, so none is followed by a semicolon. A block's JavaScript is
 * one string literal, which C11 only promises up to 4095 characters, so the
 * JavaScript is installed by many small blocks and not by a few large ones.
 */
#ifndef __EMSCRIPTEN__
#error "WebGPUDriver.c is the browser backend of the GPU driver and builds only with Emscripten"
#endif

#include "../../../runtime/gpu/btrc_gpu_driver.h"

#include <emscripten.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* The JavaScript side reads pointers as 32-bit words and fills an error
 * record in place. */
_Static_assert(sizeof(void*) == 4, "the WebGPU backend packs pointers into 32-bit words");
_Static_assert(offsetof(BtrcGpuError, message) == 4 && sizeof(((BtrcGpuError*)0)->message) == 252, "JavaScript writes BtrcGpuError as a status word and 252 message bytes");

struct BtrcGpuDevice {
    int id;
    BtrcGpuDeviceInfo info;
};

struct BtrcGpuBuffer {
    BtrcGpuDevice* device;
    int id;
    uint64_t size;
    /* The host mirror; NULL for DEVICE storage. */
    unsigned char* mirror;
    /* The host's changes not yet written to the GPUBuffer, [begin, end).
     * JavaScript reads and clears both words at batch_submit. */
    uint32_t dirty[2];
};

struct BtrcGpuTexture {
    BtrcGpuDevice* device;
    int id;
};

struct BtrcGpuSampler {
    BtrcGpuDevice* device;
    int id;
};

struct BtrcGpuPipeline {
    BtrcGpuDevice* device;
    int id;
};

struct BtrcGpuBatch {
    BtrcGpuDevice* device;
    int id;
};

struct BtrcGpuFence {
    int id;
};

struct BtrcGpuSurface {
    BtrcGpuDevice* device;
    int id;
    /* The texture every acquired frame lends: one record for the surface's
     * life, resolved to the canvas's current texture at encode time. */
    BtrcGpuTexture frame;
};

EM_JS_DEPS(btrc_webgpu_driver, "$UTF8ToString,$stringToUTF8")

/* ------------------------------------------------------------------ */
/* JavaScript: the object table, the device and its resources          */
/* ------------------------------------------------------------------ */

EM_JS(void, btrcWgInstallDevice, (void), {
	if (Module.btrcGpu) { return; }
	var G = { objects: [null], free: [], usable: -1 };
	Module.btrcGpu = G;
	G.formats = [null, "r8unorm", "rg8unorm", "rgba8unorm", "rgba8unorm-srgb", "bgra8unorm", "bgra8unorm-srgb", "rgb10a2unorm", "r16uint", "r16float", "rg16float", "rgba16float", "r32uint", "r32sint", "r32float", "rg32float", "rgba32float", "depth32float", "depth32float-stencil8"];
	G.viewDimensions = [null, "2d", "2d-array", "3d"];
	G.compares = [null, "never", "less", "equal", "less-equal", "greater", "not-equal", "greater-equal", "always"];
	G.stencilOperations = [null, "keep", "zero", "replace", "increment-clamp", "decrement-clamp", "invert", "increment-wrap", "decrement-wrap"];
	G.vertexFormats = [null, "float32", "float32x2", "float32x3", "float32x4", "sint32", "sint32x2", "sint32x3", "sint32x4", "uint32", "uint32x2", "uint32x3", "uint32x4"];
	G.topologies = [null, "triangle-list", "triangle-strip", "line-list", "point-list"];
	G.put = function(object) {
		var id = G.free.length > 0 ? G.free.pop() : G.objects.length;
		G.objects[id] = object;
		return id;
	};
	G.get = function(id) { return G.objects[id]; };
	G.drop = function(id) {
		G.objects[id] = null;
		G.free.push(id);
	};
	G.fail = function(errorPtr, status, message) {
		if (errorPtr) {
			HEAP32[errorPtr >> 2] = status;
			stringToUTF8(String(message), errorPtr + 4, 252);
		}
		return 0;
	};
	G.text = function(pointer) { return pointer ? UTF8ToString(pointer) : ""; };
	G.reason = function(error) { return error && error.message ? error.message : String(error); };
	G.failure = function(error) {
		var memory = typeof GPUOutOfMemoryError !== "undefined" && error instanceof GPUOutOfMemoryError;
		return { status: memory ? 4 : 10, message: "WebGPU: " + G.reason(error) };
	};
	G.format = function(dev, format) { return format === 18 ? dev.depthStencil : G.formats[format]; };
	G.hasApi = function() { return typeof navigator !== "undefined" && !!navigator.gpu; };
	G.adapterFor = async function(lowPower) {
		if (!G.hasApi()) { return null; }
		try { return await navigator.gpu.requestAdapter({ powerPreference: lowPower ? "low-power" : "high-performance" }); } catch (error) { return null; }
	};
	/* Whether a device opens, found by opening one and closing it. An
	 * adapter that exists can still refuse a device. Asked once. */
	G.probe = async function() {
		if (G.usable < 0) {
			G.usable = 0;
			var adapter = await G.adapterFor(false);
			if (adapter) {
				try {
					(await adapter.requestDevice()).destroy();
					G.usable = 1;
				} catch (error) {}
			}
		}
		return G.usable;
	};
})

EM_JS(void, btrcWgInstallDeviceOpen, (void), {
	var G = Module.btrcGpu;
	G.deviceOpen = async function(lowPower, infoPtr, namePtr, errorPtr) {
		var adapter = await G.adapterFor(lowPower);
		if (!adapter) {
			return G.fail(errorPtr, 1, G.hasApi() ? "WebGPU: the browser offers no GPU adapter" : "WebGPU: this browser has no navigator.gpu");
		}
		var limits = {};
		for (var key in adapter.limits) {
			if (typeof adapter.limits[key] === "number") { limits[key] = adapter.limits[key]; }
		}
		var wanted = ["depth32float-stencil8", "float32-filterable", "float32-blendable", "bgra8unorm-storage", "indirect-first-instance", "texture-formats-tier1", "texture-formats-tier2"];
		var features = wanted.filter(function(name) { return adapter.features.has(name); });
		var device = null;
		try { device = await adapter.requestDevice({ requiredLimits: limits, requiredFeatures: features }); }
		catch (error) { return G.fail(errorPtr, 1, "WebGPU: the adapter refused a device: " + G.reason(error)); }
		var dev = {
			kind: "device", device: device, queue: device.queue, lost: null, closed: false, pending: null,
			inFlight: new Set(), uniformPool: [], stagingPool: new Map(), modules: new Map(), mipPipelines: {}, spaces: -1,
			storageAlign: device.limits.minStorageBufferOffsetAlignment,
			depthStencil: device.features.has("depth32float-stencil8") ? "depth32float-stencil8" : "depth24plus-stencil8"
		};
		dev.linear = device.createSampler({ minFilter: "linear", magFilter: "linear", mipmapFilter: "linear" });
		dev.nearest = device.createSampler({});
		device.lost.then(function(info) {
			if (!dev.closed) { dev.lost = "WebGPU: the device was lost: " + (info && info.message ? info.message : "the browser gave no reason"); }
		});
		device.addEventListener("uncapturederror", function(event) {
			if (!dev.pending) { dev.pending = G.failure(event.error); }
		});
		var info = adapter.info || {};
		var name = info.description || info.device || ((info.vendor || "") + " " + (info.architecture || "")).trim() || "WebGPU adapter";
		stringToUTF8(name, namePtr, 128);
		var at = infoPtr >> 3;
		HEAPF64[at] = device.limits.maxBufferSize;
		HEAPF64[at + 1] = device.limits.maxStorageBufferBindingSize;
		HEAPF64[at + 2] = device.limits.maxTextureDimension2D;
		HEAPF64[at + 3] = device.limits.maxTextureDimension3D;
		HEAPF64[at + 4] = device.limits.maxTextureArrayLayers;
		HEAPF64[at + 5] = device.limits.maxComputeInvocationsPerWorkgroup;
		HEAPF64[at + 6] = device.limits.maxComputeWorkgroupsPerDimension;
		return G.put(dev);
	};
	G.deviceClose = function(id) {
		var dev = G.get(id);
		dev.closed = true;
		try { dev.device.destroy(); } catch (error) {}
		G.drop(id);
	};
	G.afterWork = function(dev, action) {
		if (dev.inFlight.size === 0) { action(); } else { Promise.all(Array.from(dev.inFlight)).then(action); }
	};
	G.waitIdle = async function(id, milliseconds) {
		var dev = G.get(id);
		var deadline = milliseconds < 0 ? Infinity : performance.now() + milliseconds;
		while (dev.inFlight.size > 0) {
			var left = deadline - performance.now();
			if (left <= 0) { return 0; }
			var all = Promise.all(Array.from(dev.inFlight));
			if (left === Infinity) { await all; continue; }
			var timer = 0;
			await Promise.race([all, new Promise(function(resolve) { timer = setTimeout(resolve, left); })]);
			clearTimeout(timer);
		}
		return 1;
	};
})

EM_JS(void, btrcWgInstallResources, (void), {
	var G = Module.btrcGpu;
	G.bufferCreate = function(devId, size, usage, mirror, dirtyPtr, labelPtr, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		var flags = GPUBufferUsage.COPY_SRC | GPUBufferUsage.COPY_DST;
		if (usage & 1) { flags |= GPUBufferUsage.STORAGE; }
		if (usage & 2) { flags |= GPUBufferUsage.VERTEX; }
		if (usage & 4) { flags |= GPUBufferUsage.INDEX; }
		if (usage & 8) { flags |= GPUBufferUsage.INDIRECT; }
		var aligned = Math.ceil(size / 4) * 4;
		var gpu = null;
		try { gpu = dev.device.createBuffer({ label: G.text(labelPtr), size: aligned, usage: flags }); }
		catch (error) { return G.fail(errorPtr, 4, "WebGPU: cannot create a buffer of " + size + " bytes: " + G.reason(error)); }
		return G.put({ kind: "buffer", dev: dev, gpu: gpu, size: size, aligned: aligned, mirror: mirror, dirtyPtr: dirtyPtr, alive: true, holds: 0, doomed: false });
	};
	/* Sends the host's changes to a mirrored buffer's bytes to the device. */
	G.flush = function(buffer) {
		if (!buffer.mirror) { return; }
		var words = buffer.dirtyPtr >> 2;
		var begin = HEAPU32[words] & ~3;
		var end = Math.min(buffer.aligned, (HEAPU32[words + 1] + 3) & ~3);
		HEAPU32[words] = 0;
		HEAPU32[words + 1] = 0;
		if (end > begin) { buffer.dev.queue.writeBuffer(buffer.gpu, begin, HEAPU8, buffer.mirror + begin, end - begin); }
	};
	/* Releases a destroyed buffer or texture once no batch that recorded it
	 * is still open or running and the device's submitted work is done. */
	G.doom = function(object) {
		if (object.holds > 0) { object.doomed = true; } else { G.afterWork(object.dev, function() { object.gpu.destroy(); }); }
	};
	/* A batch that recorded the buffer still gets the host's last bytes;
	 * the mirror itself is freed by the caller. */
	G.bufferDestroy = function(id) {
		var buffer = G.get(id);
		G.drop(id);
		if (buffer.holds > 0) { G.flush(buffer); }
		buffer.alive = false;
		buffer.mirror = 0;
		G.doom(buffer);
	};
	G.textureCreate = function(devId, dimension, format, width, height, depth, mips, samples, usage, labelPtr, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		if (samples !== 1 && samples !== 4) { return G.fail(errorPtr, 2, "WebGPU: a texture has 1 or 4 samples, not " + samples); }
		var flags = 0;
		if (usage & 1) { flags |= GPUTextureUsage.TEXTURE_BINDING; }
		if (usage & 2) { flags |= GPUTextureUsage.STORAGE_BINDING; }
		if (usage & 4) { flags |= GPUTextureUsage.RENDER_ATTACHMENT; }
		if (usage & 8) { flags |= GPUTextureUsage.COPY_SRC; }
		if (usage & 16) { flags |= GPUTextureUsage.COPY_DST; }
		var depthFormat = format >= 17;
		var integer = format === 8 || format === 12 || format === 13;
		if (mips > 1 && !depthFormat && !integer) { flags |= GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.RENDER_ATTACHMENT; }
		var gpu = null;
		try {
			gpu = dev.device.createTexture({
				label: G.text(labelPtr), dimension: dimension === 3 ? "3d" : "2d", format: G.format(dev, format),
				size: { width: width, height: height, depthOrArrayLayers: depth }, mipLevelCount: mips, sampleCount: samples, usage: flags
			});
		} catch (error) { return G.fail(errorPtr, 2, "WebGPU: cannot create the texture: " + G.reason(error)); }
		return G.put({ kind: "texture", dev: dev, gpu: gpu, surface: null, format: format, dimension: dimension, width: width, height: height, layers: depth, mips: mips, depth: depthFormat, stencil: format === 18, views: {}, holds: 0, doomed: false });
	};
	G.textureDestroy = function(id) {
		var texture = G.get(id);
		G.drop(id);
		G.doom(texture);
	};
})

EM_JS(void, btrcWgInstallViews, (void), {
	var G = Module.btrcGpu;
	G.gpuTexture = function(texture) { return texture.surface ? texture.surface.context.getCurrentTexture() : texture.gpu; };
	G.cachedView = function(texture, key, descriptor) {
		if (texture.surface) { return G.gpuTexture(texture).createView(descriptor); }
		if (!texture.views[key]) { texture.views[key] = texture.gpu.createView(descriptor); }
		return texture.views[key];
	};
	G.bindingView = function(texture, storage) {
		var descriptor = { dimension: G.viewDimensions[texture.dimension] };
		if (storage) {
			descriptor.baseMipLevel = 0;
			descriptor.mipLevelCount = 1;
		}
		if (texture.depth) { descriptor.aspect = "depth-only"; }
		return G.cachedView(texture, storage ? "storage" : "binding", descriptor);
	};
	G.attachmentView = function(texture, layer, mip) {
		if (texture.dimension === 3) { return G.cachedView(texture, "slice/" + mip, { dimension: "3d", baseMipLevel: mip, mipLevelCount: 1 }); }
		return G.cachedView(texture, "target/" + layer + "/" + mip, { dimension: "2d", baseMipLevel: mip, mipLevelCount: 1, baseArrayLayer: layer, arrayLayerCount: 1 });
	};
	G.samplerCreate = function(devId, minFilter, magFilter, mipFilter, addressU, addressV, addressW, anisotropy, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		var filters = [null, "nearest", "linear"];
		var modes = [null, "clamp-to-edge", "repeat", "mirror-repeat"];
		var linear = minFilter === 2 && magFilter === 2 && mipFilter === 2;
		var gpu = dev.device.createSampler({
			minFilter: filters[minFilter], magFilter: filters[magFilter], mipmapFilter: filters[mipFilter],
			addressModeU: modes[addressU], addressModeV: modes[addressV], addressModeW: modes[addressW],
			maxAnisotropy: linear ? Math.max(1, Math.min(16, anisotropy)) : 1
		});
		return G.put({ kind: "sampler", dev: dev, gpu: gpu });
	};
})

/* ------------------------------------------------------------------ */
/* JavaScript: pipelines                                               */
/* ------------------------------------------------------------------ */

EM_JS(void, btrcWgInstallPipelines, (void), {
	var G = Module.btrcGpu;
	/* Shader words: code, entry, name, bindings, binding count, constants,
	 * constant count, uniform size. Binding words: slot, kind, access,
	 * dimension, sample type, format. Constant words: type, low, high. */
	G.shader = function(pointer) {
		var at = pointer >> 2;
		var shader = { codePtr: HEAPU32[at], entry: UTF8ToString(HEAPU32[at + 1]), name: G.text(HEAPU32[at + 2]), bindings: [], constants: {}, uniformSize: HEAPU32[at + 7] };
		var bindings = HEAPU32[at + 3] >> 2;
		for (var index = 0; index < HEAPU32[at + 4]; index++) {
			var b = bindings + index * 6;
			shader.bindings.push({ slot: HEAPU32[b], kind: HEAPU32[b + 1], access: HEAPU32[b + 2], dimension: HEAPU32[b + 3], sampleType: HEAPU32[b + 4], format: HEAPU32[b + 5] });
		}
		var constants = HEAPU32[at + 5] >> 2;
		for (var slot = 0; slot < HEAPU32[at + 6]; slot++) {
			var type = HEAPU32[constants + slot * 3];
			var low = HEAPU32[constants + slot * 3 + 1];
			shader.constants[String(slot)] = type === 3 ? (low | 0) : type === 1 ? (low !== 0 ? 1 : 0) : low;
		}
		return shader;
	};
	/* The bind group layout of one stage, built from its binding slots. */
	G.group = function(dev, shader, visibility) {
		var group = { layout: null, uniformSlot: -1, uniformSize: shader.uniformSize, slots: {}, entryCount: 0 };
		var entries = [];
		shader.bindings.forEach(function(binding) {
			var entry = { binding: binding.slot, visibility: visibility };
			group.slots[binding.slot] = binding;
			if (binding.kind === 1) {
				group.uniformSlot = binding.slot;
				entry.buffer = { type: "read-only-storage" };
			} else if (binding.kind === 2) {
				entry.buffer = { type: binding.access === 1 ? "read-only-storage" : "storage" };
			} else if (binding.kind === 6) {
				entry.sampler = { type: "filtering" };
			} else if (binding.kind === 4) {
				entry.storageTexture = { access: binding.access === 1 ? "read-only" : binding.access === 2 ? "write-only" : "read-write", format: G.formats[binding.format], viewDimension: G.viewDimensions[binding.dimension] };
			} else {
				/* A texture that is only loaded takes any float format. One
				 * that is sampled is filtered, which 32-bit float formats
				 * allow only with the float32-filterable feature. */
				binding.filtering = binding.kind === 5 && binding.sampleType === 1;
				var sampleType = binding.sampleType === 2 ? "sint" : binding.sampleType === 3 ? "uint" : binding.filtering ? "float" : "unfilterable-float";
				entry.texture = { sampleType: sampleType, viewDimension: G.viewDimensions[binding.dimension] };
				if (binding.kind === 5) { entries.push({ binding: binding.slot + 1, visibility: visibility, sampler: { type: binding.filtering ? "filtering" : "non-filtering" } }); }
			}
			entries.push(entry);
		});
		group.entryCount = entries.length;
		group.layout = dev.device.createBindGroupLayout({ entries: entries });
		return group;
	};
	G.module = async function(dev, shader, errorPtr) {
		var cached = dev.modules.get(shader.codePtr);
		if (cached) { return cached; }
		dev.device.pushErrorScope("validation");
		var module = dev.device.createShaderModule({ label: shader.name, code: UTF8ToString(shader.codePtr) });
		var info = await module.getCompilationInfo();
		await dev.device.popErrorScope();
		var errors = info.messages.filter(function(message) { return message.type === "error"; });
		if (errors.length > 0) {
			G.fail(errorPtr, 5, "WebGPU: shader " + shader.name + " was rejected: " + errors.map(function(message) { return "line " + message.lineNum + ": " + message.message; }).join("; "));
			return null;
		}
		dev.modules.set(shader.codePtr, module);
		return module;
	};
})

EM_JS(void, btrcWgInstallCompute, (void), {
	var G = Module.btrcGpu;
	G.computePipeline = async function(devId, shaderPtr, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		var shader = G.shader(shaderPtr);
		var module = await G.module(dev, shader, errorPtr);
		if (!module) { return 0; }
		dev.device.pushErrorScope("validation");
		var group = null;
		var gpu = null;
		var reason = null;
		try {
			group = G.group(dev, shader, GPUShaderStage.COMPUTE);
			gpu = await dev.device.createComputePipelineAsync({
				label: shader.name, layout: dev.device.createPipelineLayout({ bindGroupLayouts: [group.layout] }),
				compute: { module: module, entryPoint: shader.entry, constants: shader.constants }
			});
		} catch (error) { reason = G.reason(error); }
		var scoped = await dev.device.popErrorScope();
		if (!gpu || scoped) { return G.fail(errorPtr, dev.lost ? 6 : 5, "WebGPU: cannot build the pipeline of shader " + shader.name + ": " + (reason || scoped.message)); }
		return G.put({ kind: "pipeline", dev: dev, compute: gpu, groups: [group] });
	};
	G.blends = function(blend) {
		if (blend === 2) { return { color: { srcFactor: "src-alpha", dstFactor: "one-minus-src-alpha", operation: "add" }, alpha: { srcFactor: "one", dstFactor: "one-minus-src-alpha", operation: "add" } }; }
		if (blend === 3) { return { color: { srcFactor: "one", dstFactor: "one-minus-src-alpha", operation: "add" }, alpha: { srcFactor: "one", dstFactor: "one-minus-src-alpha", operation: "add" } }; }
		if (blend === 4) { return { color: { srcFactor: "one", dstFactor: "one", operation: "add" }, alpha: { srcFactor: "one", dstFactor: "one", operation: "add" } }; }
		return undefined;
	};
	G.stencilFace = function(at) {
		return { compare: G.compares[HEAPU32[at]], failOp: G.stencilOperations[HEAPU32[at + 1]], depthFailOp: G.stencilOperations[HEAPU32[at + 2]], passOp: G.stencilOperations[HEAPU32[at + 3]] };
	};
})

EM_JS(void, btrcWgInstallRenderParts, (void), {
	var G = Module.btrcGpu;
	/* Render words: vertex shader, pixel shader, attributes, attribute
	 * count, vertex buffers, vertex buffer count, color target count, eight
	 * color formats, eight blends, depth format, depth compare, depth write,
	 * stencil enabled, front face words, back face words, read mask, write
	 * mask, topology, cull mode, front face, sample count, label. */
	G.renderParts = function(dev, at) {
		var parts = { buffers: [], targets: [], depthStencil: null, topology: HEAPU32[at + 37], samples: HEAPU32[at + 40] };
		parts.cull = HEAPU32[at + 38] === 2 ? "front" : HEAPU32[at + 38] === 3 ? "back" : "none";
		parts.frontFace = HEAPU32[at + 39] === 2 ? "cw" : "ccw";
		var layouts = HEAPU32[at + 4] >> 2;
		for (var index = 0; index < HEAPU32[at + 5]; index++) {
			parts.buffers.push({ arrayStride: HEAPU32[layouts + index * 2], stepMode: HEAPU32[layouts + index * 2 + 1] === 2 ? "instance" : "vertex", attributes: [] });
		}
		var attributes = HEAPU32[at + 2] >> 2;
		for (var attribute = 0; attribute < HEAPU32[at + 3]; attribute++) {
			var a = attributes + attribute * 4;
			parts.buffers[HEAPU32[a + 3]].attributes.push({ shaderLocation: HEAPU32[a], format: G.vertexFormats[HEAPU32[a + 1]], offset: HEAPU32[a + 2] });
		}
		for (var target = 0; target < HEAPU32[at + 6]; target++) {
			var color = { format: G.format(dev, HEAPU32[at + 7 + target]) };
			var blend = G.blends(HEAPU32[at + 15 + target]);
			if (blend) { color.blend = blend; }
			parts.targets.push(color);
		}
		var depthFormat = HEAPU32[at + 23];
		if (depthFormat !== 0) {
			parts.depthStencil = { format: G.format(dev, depthFormat), depthWriteEnabled: HEAPU32[at + 25] !== 0, depthCompare: G.compares[HEAPU32[at + 24]] || "always" };
			if (HEAPU32[at + 26] !== 0 && depthFormat === 18) {
				parts.depthStencil.stencilFront = G.stencilFace(at + 27);
				parts.depthStencil.stencilBack = G.stencilFace(at + 31);
				parts.depthStencil.stencilReadMask = HEAPU32[at + 35];
				parts.depthStencil.stencilWriteMask = HEAPU32[at + 36];
			}
		}
		return parts;
	};
})

EM_JS(void, btrcWgInstallRender, (void), {
	var G = Module.btrcGpu;
	G.renderPipeline = async function(devId, wordsPtr, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		var at = wordsPtr >> 2;
		var vertex = G.shader(HEAPU32[at]);
		var pixel = G.shader(HEAPU32[at + 1]);
		var parts = G.renderParts(dev, at);
		var label = G.text(HEAPU32[at + 41]) || (vertex.name + " + " + pixel.name);
		var vertexModule = await G.module(dev, vertex, errorPtr);
		if (!vertexModule) { return 0; }
		var pixelModule = await G.module(dev, pixel, errorPtr);
		if (!pixelModule) { return 0; }
		dev.device.pushErrorScope("validation");
		var pipeline = { kind: "pipeline", dev: dev, groups: null, empty: null, variants: {}, variant: null, strip: parts.topology === 2 };
		var gpu = null;
		var reason = null;
		try {
			pipeline.groups = [G.group(dev, vertex, GPUShaderStage.VERTEX), G.group(dev, pixel, GPUShaderStage.FRAGMENT)];
			var layout = dev.device.createPipelineLayout({ bindGroupLayouts: [pipeline.groups[0].layout, pipeline.groups[1].layout] });
			pipeline.empty = pipeline.groups.map(function(group) { return group.entryCount === 0 ? dev.device.createBindGroup({ layout: group.layout, entries: [] }) : null; });
			var describe = function(stripFormat) {
				var descriptor = {
					label: label, layout: layout,
					vertex: { module: vertexModule, entryPoint: vertex.entry, constants: vertex.constants, buffers: parts.buffers },
					fragment: { module: pixelModule, entryPoint: pixel.entry, constants: pixel.constants, targets: parts.targets },
					primitive: { topology: G.topologies[parts.topology], cullMode: parts.cull, frontFace: parts.frontFace },
					multisample: { count: parts.samples }
				};
				if (stripFormat) { descriptor.primitive.stripIndexFormat = stripFormat; }
				if (parts.depthStencil) { descriptor.depthStencil = parts.depthStencil; }
				return descriptor;
			};
			/* A strip drawn with indices names the index format in the
			 * pipeline, so a strip pipeline has one variant per format, the
			 * indexed ones built at their first draw. */
			pipeline.variant = function(stripFormat) {
				var key = stripFormat || "";
				if (!pipeline.variants[key]) { pipeline.variants[key] = dev.device.createRenderPipeline(describe(stripFormat)); }
				return pipeline.variants[key];
			};
			gpu = await dev.device.createRenderPipelineAsync(describe(null));
			pipeline.variants[""] = gpu;
		} catch (error) { reason = G.reason(error); }
		var scoped = await dev.device.popErrorScope();
		if (!gpu || scoped) { return G.fail(errorPtr, dev.lost ? 6 : 5, "WebGPU: cannot build the render pipeline " + label + ": " + (reason || scoped.message)); }
		return G.put(pipeline);
	};
})

EM_JS(void, btrcWgInstallMipmapPipeline, (void), {
	var G = Module.btrcGpu;
	/* Downsamples one level into the next with a box filter read through
	 * textureLoad, so it needs no filterable format. */
	G.mipPipeline = function(dev, format, volume) {
		var key = format + (volume ? "/3d" : "/2d");
		if (dev.mipPipelines[key]) { return dev.mipPipelines[key]; }
		var head = "struct Out { @builtin(position) position: vec4<f32>, @location(0) @interpolate(flat) slice: u32 } "
			+ "@vertex fn vs(@builtin(vertex_index) index: u32, @builtin(instance_index) instance: u32) -> Out { var out: Out; "
			+ "let x = f32((index << 1u) & 2u); let y = f32(index & 2u); out.position = vec4<f32>(x * 2.0 - 1.0, 1.0 - y * 2.0, 0.0, 1.0); out.slice = instance; return out; } ";
		var flat = "@group(0) @binding(0) var source: texture_2d<f32>; "
			+ "@fragment fn fs(in: Out) -> @location(0) vec4<f32> { let last = vec2<i32>(textureDimensions(source, 0)) - vec2<i32>(1, 1); let base = vec2<i32>(in.position.xy) * 2; "
			+ "return (textureLoad(source, min(base, last), 0) + textureLoad(source, min(base + vec2<i32>(1, 0), last), 0) + textureLoad(source, min(base + vec2<i32>(0, 1), last), 0) + textureLoad(source, min(base + vec2<i32>(1, 1), last), 0)) * 0.25; }";
		var solid = "@group(0) @binding(0) var source: texture_3d<f32>; "
			+ "@fragment fn fs(in: Out) -> @location(0) vec4<f32> { let last = vec3<i32>(textureDimensions(source, 0)) - vec3<i32>(1, 1, 1); let base = vec3<i32>(vec2<i32>(in.position.xy), i32(in.slice)) * 2; var sum = vec4<f32>(0.0); "
			+ "for (var corner = 0; corner < 8; corner++) { sum += textureLoad(source, min(base + vec3<i32>(corner & 1, (corner >> 1) & 1, (corner >> 2) & 1), last), 0); } return sum * 0.125; }";
		var module = dev.device.createShaderModule({ label: "btrc mipmap downsample", code: head + (volume ? solid : flat) });
		var layout = dev.device.createBindGroupLayout({ entries: [{ binding: 0, visibility: GPUShaderStage.FRAGMENT, texture: { sampleType: "unfilterable-float", viewDimension: volume ? "3d" : "2d" } }] });
		var gpu = dev.device.createRenderPipeline({
			label: "btrc mipmap downsample", layout: dev.device.createPipelineLayout({ bindGroupLayouts: [layout] }),
			vertex: { module: module, entryPoint: "vs" }, fragment: { module: module, entryPoint: "fs", targets: [{ format: format }] }, primitive: { topology: "triangle-list" }
		});
		dev.mipPipelines[key] = { gpu: gpu, layout: layout };
		return dev.mipPipelines[key];
	};
})

/* ------------------------------------------------------------------ */
/* JavaScript: batches and fences                                      */
/* ------------------------------------------------------------------ */

EM_JS(void, btrcWgInstallBatches, (void), {
	var G = Module.btrcGpu;
	G.batchBegin = function(devId, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		return G.put({ kind: "batch", dev: dev, commands: [], uses: new Map(), held: new Set(), chunks: [], chunk: null, cursor: 0, dedicated: [] });
	};
	/* Keeps a buffer or texture the batch records alive until the batch is
	 * discarded or its work is done, whenever the caller destroys it. */
	G.hold = function(batch, object) {
		if (batch.held.has(object)) { return; }
		batch.held.add(object);
		object.holds++;
	};
	G.recycle = function(batch) {
		var dev = batch.dev;
		batch.held.forEach(function(object) {
			object.holds--;
			if (object.holds === 0 && object.doomed) { G.doom(object); }
		});
		batch.held.clear();
		batch.chunks.forEach(function(chunk) {
			if (dev.uniformPool.length < 16 && !dev.closed) { dev.uniformPool.push(chunk); } else { chunk.destroy(); }
		});
		batch.dedicated.forEach(function(buffer) { buffer.destroy(); });
		batch.chunks = [];
		batch.dedicated = [];
	};
	G.batchDiscard = function(id) {
		var batch = G.get(id);
		G.drop(id);
		G.recycle(batch);
	};
	/* Notes that the batch names `buffer`, and that it writes [begin, end)
	 * on the device when the range is not empty. */
	G.use = function(batch, buffer, begin, end) {
		var use = batch.uses.get(buffer);
		if (!use) {
			use = { begin: 0, end: 0 };
			batch.uses.set(buffer, use);
			G.hold(batch, buffer);
		}
		if (end > begin) {
			if (use.end <= use.begin) {
				use.begin = begin;
				use.end = end;
			} else {
				use.begin = Math.min(use.begin, begin);
				use.end = Math.max(use.end, end);
			}
		}
	};
	/* Copies one uniform block image into the batch's chunks and returns the
	 * maker of its bind group entry. */
	G.uniformEntry = function(batch, group, pointer) {
		var dev = batch.dev;
		var size = group.uniformSize;
		var need = Math.max(4, (size + 3) & ~3);
		var usage = GPUBufferUsage.STORAGE | GPUBufferUsage.COPY_DST;
		var buffer = null;
		var offset = 0;
		if (need > 65536) {
			buffer = dev.device.createBuffer({ label: "btrc uniform block", size: need, usage: usage });
			batch.dedicated.push(buffer);
		} else {
			if (!batch.chunk || batch.cursor + need > 65536) {
				batch.chunk = dev.uniformPool.pop() || dev.device.createBuffer({ label: "btrc uniform chunk", size: 65536, usage: usage });
				batch.chunks.push(batch.chunk);
				batch.cursor = 0;
			}
			buffer = batch.chunk;
			offset = batch.cursor;
			batch.cursor += Math.ceil(need / dev.storageAlign) * dev.storageAlign;
		}
		if ((size & 3) === 0 && size > 0) {
			dev.queue.writeBuffer(buffer, offset, HEAPU8, pointer, size);
		} else {
			var padded = new Uint8Array(need);
			padded.set(HEAPU8.subarray(pointer, pointer + size));
			dev.queue.writeBuffer(buffer, offset, padded);
		}
		return function() { return { binding: group.uniformSlot, resource: { buffer: buffer, offset: offset, size: need } }; };
	};
	G.bufferEntry = function(slot, buffer, offset, size) {
		return function() { return { binding: slot, resource: { buffer: buffer.gpu, offset: offset, size: Math.min(buffer.aligned - offset, (size + 3) & ~3) } }; };
	};
	G.textureEntry = function(slot, texture, storage) {
		return function() { return { binding: slot, resource: G.bindingView(texture, storage) }; };
	};
	G.samplerEntry = function(slot, sampler) {
		return function() { return { binding: slot, resource: sampler }; };
	};
})

EM_JS(void, btrcWgInstallBindings, (void), {
	var G = Module.btrcGpu;
	/* Resource words: slot, stage, buffer, texture, sampler, offset, size.
	 * Returns the maker of one stage's bind group, or null after G.fail.
	 * `written`, when given, collects the buffers bound for writing. */
	G.bind = function(batch, group, stage, uniformPtr, words, count, written, errorPtr) {
		var dev = batch.dev;
		var makers = [];
		if (group.uniformSlot >= 0) { makers.push(G.uniformEntry(batch, group, uniformPtr)); }
		for (var index = 0; index < count; index++) {
			var at = (words >> 2) + index * 7;
			if (HEAPU32[at + 1] !== stage) { continue; }
			var binding = group.slots[HEAPU32[at]];
			if (!binding) { continue; }
			if (binding.kind === 2) {
				var buffer = G.get(HEAPU32[at + 2]);
				var offset = HEAPU32[at + 5];
				var size = HEAPU32[at + 6];
				if (offset % dev.storageAlign !== 0) {
					G.fail(errorPtr, 2, "WebGPU: a buffer binds at a multiple of " + dev.storageAlign + " bytes; slot " + binding.slot + " is bound at byte " + offset);
					return null;
				}
				var writes = binding.access !== 1;
				G.use(batch, buffer, writes ? offset : 0, writes ? offset + size : 0);
				if (writes && written) { written.push(buffer); }
				makers.push(G.bufferEntry(binding.slot, buffer, offset, size));
			} else if (binding.kind === 6) {
				makers.push(G.samplerEntry(binding.slot, G.get(HEAPU32[at + 4]).gpu));
			} else {
				var texture = G.get(HEAPU32[at + 3]);
				G.hold(batch, texture);
				makers.push(G.textureEntry(binding.slot, texture, binding.kind === 4));
				if (binding.kind === 5) {
					var samplerId = HEAPU32[at + 4];
					makers.push(G.samplerEntry(binding.slot + 1, samplerId ? G.get(samplerId).gpu : binding.filtering ? dev.linear : dev.nearest));
				}
			}
		}
		return function() { return dev.device.createBindGroup({ layout: group.layout, entries: makers.map(function(make) { return make(); }) }); };
	};
	/* A browser refuses a dispatch whose indirect arguments live in a buffer
	 * the kernel also writes. The arguments are read before the kernel
	 * runs, so such a dispatch takes them from a copy made just before it. */
	G.dispatch = function(batchId, pipelineId, uniformPtr, words, count, x, y, z, indirectId, indirectOffset, errorPtr) {
		var batch = G.get(batchId);
		var pipeline = G.get(pipelineId);
		var written = [];
		var bind = G.bind(batch, pipeline.groups[0], 1, uniformPtr, words, count, written, errorPtr);
		if (!bind) { return 0; }
		var indirect = indirectId ? G.get(indirectId) : null;
		if (indirect) { G.use(batch, indirect, 0, 0); }
		var aliased = indirect && written.indexOf(indirect) >= 0;
		batch.commands.push(function(E) {
			var source = indirect ? indirect.gpu : null;
			var offset = indirectOffset;
			if (aliased) {
				E.endCompute();
				source = batch.dev.device.createBuffer({ label: "btrc indirect arguments", size: 12, usage: GPUBufferUsage.INDIRECT | GPUBufferUsage.COPY_DST });
				E.scratch.push(source);
				E.commands().copyBufferToBuffer(indirect.gpu, indirectOffset, source, 0, 12);
				offset = 0;
			}
			var pass = E.computePass();
			pass.setPipeline(pipeline.compute);
			pass.setBindGroup(0, bind());
			if (indirect) { pass.dispatchWorkgroupsIndirect(source, offset); } else { pass.dispatchWorkgroups(x, y, z); }
		});
		return 1;
	};
})

EM_JS(void, btrcWgInstallCopies, (void), {
	var G = Module.btrcGpu;
	G.copyBuffer = function(batchId, sourceId, sourceOffset, destinationId, destinationOffset, size, errorPtr) {
		var batch = G.get(batchId);
		var source = G.get(sourceId);
		var destination = G.get(destinationId);
		var whole = size;
		if ((size & 3) !== 0 && sourceOffset + size === source.size && destinationOffset + size === destination.size) { whole = (size + 3) & ~3; }
		if ((sourceOffset & 3) !== 0 || (destinationOffset & 3) !== 0 || (whole & 3) !== 0) {
			return G.fail(errorPtr, 2, "WebGPU: a buffer copy moves whole 4-byte words; this one copies " + size + " bytes from byte " + sourceOffset + " to byte " + destinationOffset);
		}
		G.use(batch, source, 0, 0);
		G.use(batch, destination, destinationOffset, destinationOffset + size);
		batch.commands.push(function(E) {
			E.endCompute();
			E.commands().copyBufferToBuffer(source.gpu, sourceOffset, destination.gpu, destinationOffset, whole);
		});
		return 1;
	};
	/* Region words: texture, mip level, x, y, z, width, height, depth. */
	G.region = function(batch, pointer) {
		var at = pointer >> 2;
		G.hold(batch, G.get(HEAPU32[at]));
		return { texture: G.get(HEAPU32[at]), mip: HEAPU32[at + 1], x: HEAPU32[at + 2], y: HEAPU32[at + 3], z: HEAPU32[at + 4], width: HEAPU32[at + 5], height: HEAPU32[at + 6], depth: HEAPU32[at + 7] };
	};
	G.copyTarget = function(region, row, slice) {
		var target = { texture: G.gpuTexture(region.texture), mipLevel: region.mip, origin: { x: region.x, y: region.y + row, z: region.z + slice } };
		if (region.texture.depth) { target.aspect = "depth-only"; }
		return target;
	};
	G.copyTexture = function(batchId, sourcePtr, destinationPtr) {
		var batch = G.get(batchId);
		var source = G.region(batch, sourcePtr);
		var destination = G.region(batch, destinationPtr);
		batch.commands.push(function(E) {
			E.endCompute();
			E.commands().copyTextureToTexture(G.copyTarget(source, 0, 0), G.copyTarget(destination, 0, 0), { width: source.width, height: source.height, depthOrArrayLayers: source.depth });
		});
	};
	/* A browser copies between a buffer and a texture in one command only
	 * when rows are 256 bytes apart or the copy is one row. Any other layout
	 * is copied a row at a time, which has no alignment rule. */
	G.copyTexels = function(batchId, bufferId, regionPtr, offset, bytesPerRow, rowsPerImage, texelSize, toTexture) {
		var batch = G.get(batchId);
		var buffer = G.get(bufferId);
		var region = G.region(batch, regionPtr);
		var end = offset + ((region.depth - 1) * rowsPerImage + (region.height - 1)) * bytesPerRow + region.width * texelSize;
		G.use(batch, buffer, toTexture ? 0 : offset, toTexture ? 0 : end);
		batch.commands.push(function(E) {
			E.endCompute();
			var encoder = E.commands();
			var copy = function(layout, target, extent) {
				if (toTexture) { encoder.copyBufferToTexture(layout, target, extent); } else { encoder.copyTextureToBuffer(target, layout, extent); }
			};
			if ((bytesPerRow & 255) === 0 || (region.height === 1 && region.depth === 1)) {
				var layout = { buffer: buffer.gpu, offset: offset };
				if (region.height > 1 || region.depth > 1) {
					layout.bytesPerRow = bytesPerRow;
					layout.rowsPerImage = rowsPerImage;
				}
				copy(layout, G.copyTarget(region, 0, 0), { width: region.width, height: region.height, depthOrArrayLayers: region.depth });
				return;
			}
			for (var slice = 0; slice < region.depth; slice++) {
				for (var row = 0; row < region.height; row++) {
					copy({ buffer: buffer.gpu, offset: offset + (slice * rowsPerImage + row) * bytesPerRow }, G.copyTarget(region, row, slice), { width: region.width, height: 1, depthOrArrayLayers: 1 });
				}
			}
		});
	};
})

EM_JS(void, btrcWgInstallPasses, (void), {
	var G = Module.btrcGpu;
	G.generateMipmaps = function(batchId, textureId) {
		var batch = G.get(batchId);
		var texture = G.get(textureId);
		var dev = batch.dev;
		G.hold(batch, texture);
		batch.commands.push(function(E) {
			E.endCompute();
			var volume = texture.dimension === 3;
			var mip = G.mipPipeline(dev, G.format(dev, texture.format), volume);
			for (var level = 1; level < texture.mips; level++) {
				var slices = volume ? Math.max(1, texture.layers >> level) : texture.layers;
				for (var slice = 0; slice < slices; slice++) {
					var source = volume
						? texture.gpu.createView({ dimension: "3d", baseMipLevel: level - 1, mipLevelCount: 1 })
						: texture.gpu.createView({ dimension: "2d", baseMipLevel: level - 1, mipLevelCount: 1, baseArrayLayer: slice, arrayLayerCount: 1 });
					var attachment = { view: G.attachmentView(texture, slice, level), loadOp: "clear", storeOp: "store", clearValue: { r: 0, g: 0, b: 0, a: 0 } };
					if (volume) { attachment.depthSlice = slice; }
					var pass = E.commands().beginRenderPass({ colorAttachments: [attachment] });
					pass.setPipeline(mip.gpu);
					pass.setBindGroup(0, dev.device.createBindGroup({ layout: mip.layout, entries: [{ binding: 0, resource: source }] }));
					pass.draw(3, 1, 0, slice);
					pass.end();
				}
			}
		});
	};
	/* Pass words: color count, then per color: texture, resolve, layer, mip
	 * level, load, store; then depth texture, depth load, depth store,
	 * stencil load, stencil store, stencil clear. `clears` holds four floats
	 * per color. */
	G.renderBegin = function(batchId, wordsPtr, clearsPtr, clearDepth) {
		var batch = G.get(batchId);
		var at = wordsPtr >> 2;
		var colors = [];
		var count = HEAPU32[at];
		for (var index = 0; index < count; index++) {
			var c = at + 1 + index * 6;
			var f = (clearsPtr >> 2) + index * 4;
			colors.push({
				texture: G.get(HEAPU32[c]), resolve: HEAPU32[c + 1] ? G.get(HEAPU32[c + 1]) : null, layer: HEAPU32[c + 2], mip: HEAPU32[c + 3], load: HEAPU32[c + 4], store: HEAPU32[c + 5],
				clear: { r: HEAPF32[f], g: HEAPF32[f + 1], b: HEAPF32[f + 2], a: HEAPF32[f + 3] }
			});
		}
		var d = at + 1 + count * 6;
		colors.forEach(function(color) {
			G.hold(batch, color.texture);
			if (color.resolve) { G.hold(batch, color.resolve); }
		});
		if (HEAPU32[d]) { G.hold(batch, G.get(HEAPU32[d])); }
		var depth = HEAPU32[d] ? { texture: G.get(HEAPU32[d]), depthLoad: HEAPU32[d + 1], depthStore: HEAPU32[d + 2], stencilLoad: HEAPU32[d + 3], stencilStore: HEAPU32[d + 4], stencilClear: HEAPU32[d + 5] } : null;
		batch.commands.push(function(E) {
			E.endCompute();
			var descriptor = { colorAttachments: colors.map(function(color) {
				var attachment = { view: G.attachmentView(color.texture, color.layer, color.mip), loadOp: color.load === 2 ? "load" : "clear", storeOp: color.store === 2 ? "discard" : "store", clearValue: color.clear };
				if (color.texture.dimension === 3) { attachment.depthSlice = color.layer; }
				if (color.resolve) { attachment.resolveTarget = G.attachmentView(color.resolve, 0, 0); }
				return attachment;
			}) };
			if (depth) {
				descriptor.depthStencilAttachment = { view: G.cachedView(depth.texture, "depth", {}), depthLoadOp: depth.depthLoad === 2 ? "load" : "clear", depthStoreOp: depth.depthStore === 2 ? "discard" : "store", depthClearValue: Math.max(0, Math.min(1, clearDepth)) };
				if (depth.texture.stencil) {
					descriptor.depthStencilAttachment.stencilLoadOp = depth.stencilLoad === 2 ? "load" : "clear";
					descriptor.depthStencilAttachment.stencilStoreOp = depth.stencilStore === 2 ? "discard" : "store";
					descriptor.depthStencilAttachment.stencilClearValue = depth.stencilClear;
				}
			}
			E.render = E.commands().beginRenderPass(descriptor);
			E.indexFormat = null;
		});
	};
	G.renderEnd = function(batchId) {
		G.get(batchId).commands.push(function(E) {
			if (E.render) { E.render.end(); }
			E.render = null;
		});
	};
})

EM_JS(void, btrcWgInstallDraws, (void), {
	var G = Module.btrcGpu;
	G.setViewport = function(batchId, x, y, width, height, minDepth, maxDepth) {
		G.get(batchId).commands.push(function(E) { E.render.setViewport(x, y, width, height, minDepth, maxDepth); });
	};
	G.setScissor = function(batchId, x, y, width, height) {
		G.get(batchId).commands.push(function(E) { E.render.setScissorRect(x, y, width, height); });
	};
	G.setStencilReference = function(batchId, reference) {
		G.get(batchId).commands.push(function(E) { E.render.setStencilReference(reference); });
	};
	G.setVertexBuffer = function(batchId, index, bufferId, offset) {
		var batch = G.get(batchId);
		var buffer = G.get(bufferId);
		G.use(batch, buffer, 0, 0);
		batch.commands.push(function(E) { E.render.setVertexBuffer(index, buffer.gpu, offset); });
	};
	G.setIndexBuffer = function(batchId, bufferId, format, offset) {
		var batch = G.get(batchId);
		var buffer = G.get(bufferId);
		G.use(batch, buffer, 0, 0);
		batch.commands.push(function(E) {
			E.indexFormat = format === 1 ? "uint16" : "uint32";
			E.render.setIndexBuffer(buffer.gpu, E.indexFormat, offset);
		});
	};
	/* Draw words: mode (0 draw, 1 indexed, 2 indirect, 3 indexed indirect),
	 * then the direct call's five arguments, or the indirect buffer, its
	 * offset, the draw count and the stride. */
	G.draw = function(batchId, pipelineId, vertexUniformPtr, pixelUniformPtr, words, count, drawPtr, errorPtr) {
		var batch = G.get(batchId);
		var pipeline = G.get(pipelineId);
		var binds = [0, 1].map(function(stage) { return pipeline.empty[stage] ? function() { return pipeline.empty[stage]; } : G.bind(batch, pipeline.groups[stage], stage === 0 ? 2 : 4, stage === 0 ? vertexUniformPtr : pixelUniformPtr, words, count, null, errorPtr); });
		if (!binds[0] || !binds[1]) { return 0; }
		var at = drawPtr >> 2;
		var mode = HEAPU32[at];
		var a = HEAPU32[at + 1];
		var b = HEAPU32[at + 2];
		var c = HEAPU32[at + 3];
		var d = HEAPU32[at + 4];
		var e = HEAPU32[at + 5];
		var indirect = mode >= 2 ? G.get(a) : null;
		if (indirect) { G.use(batch, indirect, 0, 0); }
		batch.commands.push(function(E) {
			var pass = E.render;
			var indexed = mode === 1 || mode === 3;
			pass.setPipeline(pipeline.variant(pipeline.strip && indexed ? E.indexFormat : null));
			pass.setBindGroup(0, binds[0]());
			pass.setBindGroup(1, binds[1]());
			if (mode === 0) { pass.draw(a, b, c, d); }
			else if (mode === 1) { pass.drawIndexed(a, b, c, d | 0, e); }
			else {
				for (var index = 0; index < c; index++) {
					if (indexed) { pass.drawIndexedIndirect(indirect.gpu, b + index * d); } else { pass.drawIndirect(indirect.gpu, b + index * d); }
				}
			}
		});
		return 1;
	};
})

EM_JS(void, btrcWgInstallEncode, (void), {
	var G = Module.btrcGpu;
	G.staging = function(dev, size) {
		var bucket = 4096;
		while (bucket < size) { bucket *= 2; }
		var pool = dev.stagingPool.get(bucket);
		if (pool && pool.length > 0) { return pool.pop(); }
		var buffer = dev.device.createBuffer({ label: "btrc readback staging", size: bucket, usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST });
		buffer.btrcBucket = bucket;
		return buffer;
	};
	G.releaseStaging = function(dev, buffer) {
		var pool = dev.stagingPool.get(buffer.btrcBucket);
		if (!pool) {
			pool = [];
			dev.stagingPool.set(buffer.btrcBucket, pool);
		}
		if (pool.length < 4 && !dev.closed) { pool.push(buffer); } else { buffer.destroy(); }
	};
	/* Encodes and submits the batch. Returns the mirror readbacks to map. */
	G.encode = function(batch) {
		var dev = batch.dev;
		var E = { dev: dev, encoder: null, compute: null, render: null, indexFormat: null, scratch: [] };
		E.commands = function() {
			if (!E.encoder) { E.encoder = dev.device.createCommandEncoder(); }
			return E.encoder;
		};
		E.computePass = function() {
			if (!E.compute) { E.compute = E.commands().beginComputePass(); }
			return E.compute;
		};
		E.endCompute = function() {
			if (E.compute) { E.compute.end(); }
			E.compute = null;
		};
		var downloads = [];
		/* The host's changes reach the device before the commands. */
		batch.uses.forEach(function(use, buffer) { G.flush(buffer); });
		batch.commands.forEach(function(command) { command(E); });
		E.endCompute();
		/* What the commands wrote goes back to the mirrors after them. */
		batch.uses.forEach(function(use, buffer) {
			if (!buffer.mirror || use.end <= use.begin) { return; }
			var begin = use.begin & ~3;
			var end = Math.min(buffer.aligned, (use.end + 3) & ~3);
			var staging = G.staging(dev, end - begin);
			E.commands().copyBufferToBuffer(buffer.gpu, begin, staging, 0, end - begin);
			downloads.push({ buffer: buffer, staging: staging, begin: begin, end: Math.min(buffer.size, use.end), length: end - begin, mapped: false });
		});
		if (E.encoder) { dev.queue.submit([E.encoder.finish()]); }
		E.scratch.forEach(function(buffer) { buffer.destroy(); });
		return downloads;
	};
})

EM_JS(void, btrcWgInstallSubmit, (void), {
	var G = Module.btrcGpu;
	/* Runs when the batch's work, error scopes and readback maps have all
	 * settled: copies the readbacks into the mirrors and sets the fence. */
	G.settle = function(batch, fence, thrown, downloads, results) {
		var dev = batch.dev;
		var failure = thrown ? { status: 10, message: "WebGPU: " + G.reason(thrown) } : null;
		for (var index = 0; index < 3; index++) {
			if (results[index] && !failure) { failure = G.failure(results[index]); }
		}
		if (!failure && dev.pending) {
			failure = dev.pending;
			dev.pending = null;
		}
		if (dev.lost) { failure = { status: 6, message: dev.lost }; }
		downloads.forEach(function(download) {
			if (!download.mapped) {
				download.staging.destroy();
				if (!failure) { failure = { status: 10, message: "WebGPU: the browser could not map a readback buffer" }; }
				return;
			}
			if (!failure && download.buffer.alive) {
				var bytes = new Uint8Array(download.staging.getMappedRange(0, download.length), 0, download.end - download.begin);
				HEAPU8.set(bytes, download.buffer.mirror + download.begin);
			}
			download.staging.unmap();
			G.releaseStaging(dev, download.staging);
		});
		G.recycle(batch);
		if (failure) {
			fence.status = failure.status;
			fence.message = failure.status === 6 ? failure.message : "WebGPU: the batch failed: " + failure.message.replace("WebGPU: ", "");
		}
		fence.state = failure ? 2 : 1;
	};
	G.submit = function(batchId, errorPtr) {
		var batch = G.get(batchId);
		var dev = batch.dev;
		G.drop(batchId);
		if (dev.lost) {
			G.recycle(batch);
			return G.fail(errorPtr, 6, dev.lost);
		}
		var fence = { kind: "fence", state: 0, status: 0, message: "", promise: null };
		var downloads = [];
		var thrown = null;
		dev.device.pushErrorScope("validation");
		dev.device.pushErrorScope("out-of-memory");
		dev.device.pushErrorScope("internal");
		try { downloads = G.encode(batch); } catch (error) { thrown = error; }
		var quiet = function(promise) { return promise.then(function(value) { return value; }, function(error) { return error; }); };
		var waits = [quiet(dev.device.popErrorScope()), quiet(dev.device.popErrorScope()), quiet(dev.device.popErrorScope()), quiet(dev.queue.onSubmittedWorkDone())];
		downloads.forEach(function(download) {
			waits.push(download.staging.mapAsync(GPUMapMode.READ, 0, download.length).then(function() { download.mapped = true; }, function() {}));
		});
		var done = Promise.all(waits).then(function(results) {
			G.settle(batch, fence, thrown, downloads, results);
			dev.inFlight.delete(done);
		});
		dev.inFlight.add(done);
		fence.promise = done;
		return G.put(fence);
	};
})

EM_JS(void, btrcWgInstallFences, (void), {
	var G = Module.btrcGpu;
	G.fenceWait = async function(id, milliseconds) {
		var fence = G.get(id);
		if (fence.state !== 0) { return fence.state; }
		if (milliseconds < 0) {
			await fence.promise;
			return fence.state;
		}
		var timer = 0;
		await Promise.race([fence.promise, new Promise(function(resolve) { timer = setTimeout(resolve, milliseconds); })]);
		clearTimeout(timer);
		return fence.state;
	};
	G.fenceError = function(id, errorPtr) {
		var fence = G.get(id);
		G.fail(errorPtr, fence.status, fence.message);
	};
})

/* ------------------------------------------------------------------ */
/* JavaScript: canvas surfaces                                         */
/* ------------------------------------------------------------------ */

EM_JS(void, btrcWgInstallSurfaces, (void), {
	var G = Module.btrcGpu;
	/* The color spaces this browser's canvases take, as a mask of
	 * (1 << BtrcGpuColorSpace). Each is tried on a canvas of its own, and
	 * the configuration is read back where the browser allows that, so a
	 * setting the browser ignores does not count as supported. */
	G.canvasSpaces = function(dev) {
		if (dev.spaces >= 0) { return dev.spaces; }
		var accepts = function(configuration) {
			try {
				var context = document.createElement("canvas").getContext("webgpu");
				if (!context) { return false; }
				configuration.device = dev.device;
				context.configure(configuration);
				var applied = typeof context.getConfiguration === "function" ? context.getConfiguration() : null;
				context.unconfigure();
				if (!applied) { return !configuration.toneMapping; }
				return applied.colorSpace === configuration.colorSpace && (!configuration.toneMapping || (!!applied.toneMapping && applied.toneMapping.mode === configuration.toneMapping.mode));
			} catch (error) { return false; }
		};
		var mask = 3;
		if (accepts({ format: navigator.gpu.getPreferredCanvasFormat(), colorSpace: "display-p3" })) { mask |= 4; }
		if (accepts({ format: "rgba16float", colorSpace: "srgb-linear", toneMapping: { mode: "extended" } })) { mask |= 16; }
		dev.spaces = mask;
		return mask;
	};
	G.surfaceCreate = function(devId, selectorPtr, errorPtr) {
		var dev = G.get(devId);
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		var selector = UTF8ToString(selectorPtr);
		var canvas = null;
		try { canvas = document.querySelector(selector); } catch (error) { canvas = null; }
		if (!canvas || typeof canvas.getContext !== "function") { return G.fail(errorPtr, 3, "WebGPU: no canvas matches the selector " + selector); }
		var context = canvas.getContext("webgpu");
		if (!context) { return G.fail(errorPtr, 2, "WebGPU: the canvas " + selector + " already draws with another context"); }
		var surface = { kind: "surface", dev: dev, canvas: canvas, context: context, configured: false, width: 0, height: 0, format: 0, extended: false, space: 0, frameId: 0 };
		surface.frameId = G.put({ kind: "texture", dev: dev, gpu: null, surface: surface, format: 0, dimension: 1, width: 0, height: 0, layers: 1, mips: 1, depth: false, stencil: false, views: {}, holds: 0, doomed: false });
		return G.put(surface);
	};
})

EM_JS(void, btrcWgInstallSurfaceConfigure, (void), {
	var G = Module.btrcGpu;
	G.surfaceFrame = function(id) { return G.get(id).frameId; };
	G.surfaceConfigure = function(id, width, height, format, presentMode, extendedRange, readable, transparent, colorSpace, errorPtr) {
		var surface = G.get(id);
		var dev = surface.dev;
		if (dev.lost) { return G.fail(errorPtr, 6, dev.lost); }
		if (presentMode === 2) { return G.fail(errorPtr, 2, "WebGPU: a canvas presents with the browser's compositor; immediate presentation does not exist"); }
		var spaces = G.canvasSpaces(dev);
		if (colorSpace === 3) { return G.fail(errorPtr, 2, "WebGPU: a canvas has no Rec. 2020 color space"); }
		if (colorSpace === 2 && (spaces & 4) === 0) { return G.fail(errorPtr, 2, "WebGPU: this browser's canvases do not take the display-p3 color space"); }
		if (colorSpace === 4 && (spaces & 16) === 0) { return G.fail(errorPtr, 2, "WebGPU: this browser's canvases do not take linear float16 with extended tone mapping"); }
		/* The legacy request for an HDR format is granted where the browser
		 * can present it and is otherwise answered with the 8-bit canvas. */
		var extended = colorSpace === 4 || (colorSpace === 0 && extendedRange && (spaces & 16) !== 0);
		var canvasFormat = extended ? "rgba16float" : format === 0 ? navigator.gpu.getPreferredCanvasFormat() : format === 3 || format === 5 || format === 11 ? G.formats[format] : null;
		if (!canvasFormat || (extended && format !== 0 && format !== 11)) { return G.fail(errorPtr, 2, "WebGPU: a canvas takes bgra8unorm, rgba8unorm or rgba16float, not " + G.formats[format]); }
		if (surface.canvas.width !== width) { surface.canvas.width = width; }
		if (surface.canvas.height !== height) { surface.canvas.height = height; }
		/* Extended range is linear sRGB in 16-bit float: 1.0 is SDR white
		 * and the browser maps values above it to the display's headroom. */
		var configuration = {
			/* A transparent canvas lets the page beneath it show through: its
			 * pixels are premultiplied, as the frames drawn into it are. */
			device: dev.device, format: canvasFormat, alphaMode: transparent ? "premultiplied" : "opaque",
			usage: GPUTextureUsage.RENDER_ATTACHMENT | (readable ? GPUTextureUsage.COPY_SRC : 0),
			colorSpace: extended ? "srgb-linear" : colorSpace === 2 ? "display-p3" : "srgb"
		};
		if (extended) { configuration.toneMapping = { mode: "extended" }; }
		try { surface.context.configure(configuration); }
		catch (error) {
			surface.configured = false;
			return G.fail(errorPtr, 2, "WebGPU: the canvas refused the configuration: " + G.reason(error));
		}
		surface.configured = true;
		surface.width = width;
		surface.height = height;
		surface.format = canvasFormat === "bgra8unorm" ? 5 : canvasFormat === "rgba8unorm" ? 3 : 11;
		surface.extended = extended;
		surface.space = colorSpace;
		var frame = G.get(surface.frameId);
		frame.format = surface.format;
		frame.width = width;
		frame.height = height;
		return 1;
	};
	/* Frame words: width, height, format, extended range, color space. */
	G.surfaceAcquire = function(id, framePtr, errorPtr) {
		var surface = G.get(id);
		if (surface.dev.lost) { return G.fail(errorPtr, 8, surface.dev.lost); }
		if (surface.canvas.width !== surface.width || surface.canvas.height !== surface.height) { return G.fail(errorPtr, 7, "WebGPU: the canvas was resized to " + surface.canvas.width + " x " + surface.canvas.height + " after it was configured"); }
		var at = framePtr >> 2;
		HEAPU32[at] = surface.width;
		HEAPU32[at + 1] = surface.height;
		HEAPU32[at + 2] = surface.format;
		HEAPU32[at + 3] = surface.extended ? 1 : 0;
		HEAPU32[at + 4] = surface.space;
		return 1;
	};
	G.surfaceDestroy = function(id) {
		var surface = G.get(id);
		try { surface.context.unconfigure(); } catch (error) {}
		G.drop(surface.frameId);
		G.drop(id);
	};
})

/* ------------------------------------------------------------------ */
/* The C to JavaScript calls                                           */
/* ------------------------------------------------------------------ */

EM_JS(int, btrcWgHasApi, (void), { return Module.btrcGpu.hasApi() ? 1 : 0; })
EM_ASYNC_JS(int, btrcWgProbe, (void), { return await Module.btrcGpu.probe(); })
EM_ASYNC_JS(int, btrcWgDeviceOpen, (int lowPower, double* info, char* name, BtrcGpuError* error), { return await Module.btrcGpu.deviceOpen(lowPower, info, name, error); })
EM_JS(void, btrcWgDeviceClose, (int device), { Module.btrcGpu.deviceClose(device); })
EM_ASYNC_JS(int, btrcWgWaitIdle, (int device, double milliseconds), { return await Module.btrcGpu.waitIdle(device, milliseconds); })
EM_JS(int, btrcWgDeviceLost, (int device, BtrcGpuError* error), {
	var dev = Module.btrcGpu.get(device);
	if (!dev.lost) { return 0; }
	Module.btrcGpu.fail(error, 6, dev.lost);
	return 1;
})
EM_JS(int, btrcWgBufferCreate, (int device, double size, int usage, unsigned char* mirror, uint32_t* dirty, const char* label, BtrcGpuError* error), { return Module.btrcGpu.bufferCreate(device, size, usage, mirror, dirty, label, error); })
EM_JS(void, btrcWgBufferDestroy, (int buffer), { Module.btrcGpu.bufferDestroy(buffer); })
EM_JS(int, btrcWgTextureCreate, (int device, int dimension, int format, int width, int height, int depth, int mips, int samples, int usage, const char* label, BtrcGpuError* error), { return Module.btrcGpu.textureCreate(device, dimension, format, width, height, depth, mips, samples, usage, label, error); })
EM_JS(void, btrcWgTextureDestroy, (int texture), { Module.btrcGpu.textureDestroy(texture); })
EM_JS(int, btrcWgSamplerCreate, (int device, int minFilter, int magFilter, int mipFilter, int addressU, int addressV, int addressW, int anisotropy, BtrcGpuError* error), { return Module.btrcGpu.samplerCreate(device, minFilter, magFilter, mipFilter, addressU, addressV, addressW, anisotropy, error); })
EM_JS(void, btrcWgDrop, (int object), { Module.btrcGpu.drop(object); })
EM_ASYNC_JS(int, btrcWgComputePipeline, (int device, const uint32_t* shader, BtrcGpuError* error), { return await Module.btrcGpu.computePipeline(device, shader, error); })
EM_ASYNC_JS(int, btrcWgRenderPipeline, (int device, const uint32_t* words, BtrcGpuError* error), { return await Module.btrcGpu.renderPipeline(device, words, error); })
EM_JS(int, btrcWgBatchBegin, (int device, BtrcGpuError* error), { return Module.btrcGpu.batchBegin(device, error); })
EM_JS(void, btrcWgBatchDiscard, (int batch), { Module.btrcGpu.batchDiscard(batch); })
EM_JS(int, btrcWgSubmit, (int batch, BtrcGpuError* error), { return Module.btrcGpu.submit(batch, error); })
EM_JS(int, btrcWgDispatch, (int batch, int pipeline, const void* uniforms, const uint32_t* resources, int count, double x, double y, double z, int indirect, double indirectOffset, BtrcGpuError* error), { return Module.btrcGpu.dispatch(batch, pipeline, uniforms, resources, count, x, y, z, indirect, indirectOffset, error); })
EM_JS(int, btrcWgCopyBuffer, (int batch, int source, double sourceOffset, int destination, double destinationOffset, double size, BtrcGpuError* error), { return Module.btrcGpu.copyBuffer(batch, source, sourceOffset, destination, destinationOffset, size, error); })
EM_JS(void, btrcWgCopyTexture, (int batch, const uint32_t* source, const uint32_t* destination), { Module.btrcGpu.copyTexture(batch, source, destination); })
EM_JS(void, btrcWgCopyTexels, (int batch, int buffer, const uint32_t* region, double offset, double bytesPerRow, double rowsPerImage, int texelSize, int toTexture), { Module.btrcGpu.copyTexels(batch, buffer, region, offset, bytesPerRow, rowsPerImage, texelSize, toTexture); })
EM_JS(void, btrcWgGenerateMipmaps, (int batch, int texture), { Module.btrcGpu.generateMipmaps(batch, texture); })
EM_JS(void, btrcWgRenderBegin, (int batch, const uint32_t* words, const float* clears, double clearDepth), { Module.btrcGpu.renderBegin(batch, words, clears, clearDepth); })
EM_JS(void, btrcWgRenderEnd, (int batch), { Module.btrcGpu.renderEnd(batch); })
EM_JS(void, btrcWgSetViewport, (int batch, double x, double y, double width, double height, double minDepth, double maxDepth), { Module.btrcGpu.setViewport(batch, x, y, width, height, minDepth, maxDepth); })
EM_JS(void, btrcWgSetScissor, (int batch, double x, double y, double width, double height), { Module.btrcGpu.setScissor(batch, x, y, width, height); })
EM_JS(void, btrcWgSetStencilReference, (int batch, double reference), { Module.btrcGpu.setStencilReference(batch, reference); })
EM_JS(void, btrcWgSetVertexBuffer, (int batch, int index, int buffer, double offset), { Module.btrcGpu.setVertexBuffer(batch, index, buffer, offset); })
EM_JS(void, btrcWgSetIndexBuffer, (int batch, int buffer, int format, double offset), { Module.btrcGpu.setIndexBuffer(batch, buffer, format, offset); })
EM_JS(int, btrcWgDraw, (int batch, int pipeline, const void* vertexUniforms, const void* pixelUniforms, const uint32_t* resources, int count, const uint32_t* draw, BtrcGpuError* error), { return Module.btrcGpu.draw(batch, pipeline, vertexUniforms, pixelUniforms, resources, count, draw, error); })
EM_JS(int, btrcWgFenceState, (int fence), { return Module.btrcGpu.get(fence).state; })
EM_ASYNC_JS(int, btrcWgFenceWait, (int fence, double milliseconds), { return await Module.btrcGpu.fenceWait(fence, milliseconds); })
EM_JS(void, btrcWgFenceError, (int fence, BtrcGpuError* error), { Module.btrcGpu.fenceError(fence, error); })
EM_JS(int, btrcWgSurfaceCreate, (int device, const char* selector, BtrcGpuError* error), { return Module.btrcGpu.surfaceCreate(device, selector, error); })
EM_JS(int, btrcWgSurfaceFrame, (int surface), { return Module.btrcGpu.surfaceFrame(surface); })
EM_JS(int, btrcWgSurfaceConfigure, (int surface, int width, int height, int format, int presentMode, int extendedRange, int readable, int transparent, int colorSpace, BtrcGpuError* error), { return Module.btrcGpu.surfaceConfigure(surface, width, height, format, presentMode, extendedRange, readable, transparent, colorSpace, error); })
EM_JS(int, btrcWgSurfaceAcquire, (int surface, uint32_t* frame, BtrcGpuError* error), { return Module.btrcGpu.surfaceAcquire(surface, frame, error); })
EM_JS(int, btrcWgSurfaceSpaces, (int surface), { return Module.btrcGpu.canvasSpaces(Module.btrcGpu.get(surface).dev); })
EM_JS(void, btrcWgSurfaceDestroy, (int surface), { Module.btrcGpu.surfaceDestroy(surface); })

/* ------------------------------------------------------------------ */
/* Helpers                                                             */
/* ------------------------------------------------------------------ */

#if defined(__GNUC__) || defined(__clang__)
static bool wg_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* format, ...) __attribute__((format(printf, 3, 4)));
#endif

static bool wg_fail(BtrcGpuError* error, BtrcGpuStatus status, const char* format, ...) {
    if (error != NULL) {
        va_list arguments;
        error->status = status;
        va_start(arguments, format);
        vsnprintf(error->message, sizeof error->message, format, arguments);
        va_end(arguments);
    }
    return false;
}

static void wg_install(void) {
    static bool installed = false;
    if (installed) { return; }
    btrcWgInstallDevice();
    btrcWgInstallDeviceOpen();
    btrcWgInstallResources();
    btrcWgInstallViews();
    btrcWgInstallPipelines();
    btrcWgInstallCompute();
    btrcWgInstallRenderParts();
    btrcWgInstallRender();
    btrcWgInstallMipmapPipeline();
    btrcWgInstallBatches();
    btrcWgInstallBindings();
    btrcWgInstallCopies();
    btrcWgInstallPasses();
    btrcWgInstallDraws();
    btrcWgInstallEncode();
    btrcWgInstallSubmit();
    btrcWgInstallFences();
    btrcWgInstallSurfaces();
    btrcWgInstallSurfaceConfigure();
    installed = true;
}

/* A wait's time limit in milliseconds for JavaScript: negative for none. */
static double wg_milliseconds(uint64_t nanoseconds) { return nanoseconds == UINT64_MAX ? -1.0 : (double)nanoseconds / 1.0e6; }

/* ------------------------------------------------------------------ */
/* Device                                                              */
/* ------------------------------------------------------------------ */

static bool wg_available(void) {
    static int known = -1;
    if (known < 0) {
        wg_install();
        known = btrcWgHasApi() != 0 ? btrcWgProbe() : 0;
    }
    return known == 1;
}

static BtrcGpuDevice* wg_device_open(const BtrcGpuDeviceDescriptor* descriptor, BtrcGpuError* error) {
    double limits[7] = {0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0};
    BtrcGpuDevice* device;
    wg_install();
    if (descriptor->deviceIndex > 0) {
        wg_fail(error, BTRC_GPU_UNAVAILABLE, "WebGPU: a browser offers one adapter; there is no adapter %d", (int)descriptor->deviceIndex);
        return NULL;
    }
    device = calloc(1u, sizeof *device);
    if (device == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory opening a device");
        return NULL;
    }
    device->id = btrcWgDeviceOpen(descriptor->preferLowPower ? 1 : 0, limits, device->info.name, error);
    if (device->id == 0) {
        free(device);
        return NULL;
    }
    device->info.backend = BTRC_GPU_BACKEND_WEBGPU;
    /* WGSL has no 64-bit integers, no 16-bit floats and no 8-bit or 16-bit
     * storage, and a write texture names its format, so none of those
     * features is offered. A browser shares no memory with the page. */
    device->info.features = BTRC_GPU_FEATURE_RENDER | BTRC_GPU_FEATURE_INDIRECT;
    device->info.maxBufferSize = (uint64_t)limits[0];
    device->info.maxBufferBindingSize = (uint64_t)limits[1];
    /* The uniform block is a read-only storage buffer, so it shares the
     * storage binding limit. */
    device->info.maxUniformBlockSize = (uint64_t)limits[1];
    device->info.totalMemory = 0u;
    device->info.maxTextureDimension2D = (uint32_t)limits[2];
    device->info.maxTextureDimension3D = (uint32_t)limits[3];
    device->info.maxTextureArrayLayers = (uint32_t)limits[4];
    device->info.maxSampleCount = 4u;
    device->info.maxWorkgroupTotal = (uint32_t)limits[5];
    device->info.maxWorkgroupsPerDimension = (uint32_t)limits[6];
    return device;
}

static void wg_device_close(BtrcGpuDevice* device) {
    btrcWgDeviceClose(device->id);
    free(device);
}

static void wg_device_info(BtrcGpuDevice* device, BtrcGpuDeviceInfo* info) { *info = device->info; }

static bool wg_device_wait_idle(BtrcGpuDevice* device, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    if (btrcWgWaitIdle(device->id, wg_milliseconds(timeoutNanoseconds)) != 0) { return true; }
    return wg_fail(error, BTRC_GPU_TIMEOUT, "WebGPU: submitted work did not complete within the time limit");
}

/* ------------------------------------------------------------------ */
/* Buffers, textures, samplers                                         */
/* ------------------------------------------------------------------ */

static BtrcGpuBuffer* wg_buffer_create(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuBuffer* buffer = calloc(1u, sizeof *buffer);
    if (buffer == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory creating a buffer");
        return NULL;
    }
    buffer->device = device;
    buffer->size = descriptor->size;
    if (descriptor->storage != BTRC_GPU_STORAGE_DEVICE) {
        /* Whole words, zeroed like the GPUBuffer, so an upload may read to
         * the padded end. */
        uint64_t aligned = (descriptor->size + 3u) & ~(uint64_t)3u;
        buffer->mirror = aligned <= SIZE_MAX ? calloc(1u, (size_t)aligned) : NULL;
        if (buffer->mirror == NULL) {
            free(buffer);
            wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory for the host copy of a %llu-byte buffer", (unsigned long long)descriptor->size);
            return NULL;
        }
    }
    buffer->id = btrcWgBufferCreate(device->id, (double)descriptor->size, (int)descriptor->usage, buffer->mirror, buffer->dirty, descriptor->label, error);
    if (buffer->id == 0) {
        free(buffer->mirror);
        free(buffer);
        return NULL;
    }
    return buffer;
}

static BtrcGpuBuffer* wg_buffer_wrap_host(BtrcGpuDevice* device, const BtrcGpuBufferDescriptor* descriptor, void* bytes, BtrcGpuHostRelease release, void* context, BtrcGpuError* error) {
    (void)device;
    (void)descriptor;
    (void)bytes;
    (void)release;
    (void)context;
    wg_fail(error, BTRC_GPU_UNSUPPORTED, "WebGPU: a browser cannot share host memory with the GPU without a copy");
    return NULL;
}

static void wg_buffer_destroy(BtrcGpuBuffer* buffer) {
    btrcWgBufferDestroy(buffer->id);
    free(buffer->mirror);
    free(buffer);
}

static void* wg_buffer_contents(BtrcGpuBuffer* buffer) { return buffer->mirror; }

static void wg_buffer_did_modify(BtrcGpuBuffer* buffer, uint64_t offset, uint64_t size) {
    uint64_t end = offset + size;
    if (buffer->mirror == NULL || size == 0u || offset >= buffer->size) { return; }
    if (end > buffer->size) { end = buffer->size; }
    if (buffer->dirty[1] <= buffer->dirty[0]) {
        buffer->dirty[0] = (uint32_t)offset;
        buffer->dirty[1] = (uint32_t)end;
        return;
    }
    if (offset < buffer->dirty[0]) { buffer->dirty[0] = (uint32_t)offset; }
    if (end > buffer->dirty[1]) { buffer->dirty[1] = (uint32_t)end; }
}

static BtrcGpuTexture* wg_texture_create(BtrcGpuDevice* device, const BtrcGpuTextureDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuTexture* texture = calloc(1u, sizeof *texture);
    if (texture == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory creating a texture");
        return NULL;
    }
    texture->device = device;
    /* DEPTH32_FLOAT_STENCIL8 is `depth32float-stencil8` where the device has
     * that feature and `depth24plus-stencil8`, which every device has,
     * where it does not: the stencil is the same and the depth is coarser. */
    texture->id = btrcWgTextureCreate(device->id, (int)descriptor->dimension, (int)descriptor->format, (int)descriptor->width, (int)descriptor->height, (int)descriptor->depthOrLayers, (int)descriptor->mipLevels, (int)descriptor->sampleCount, (int)descriptor->usage, descriptor->label, error);
    if (texture->id == 0) {
        free(texture);
        return NULL;
    }
    return texture;
}

static void wg_texture_destroy(BtrcGpuTexture* texture) {
    btrcWgTextureDestroy(texture->id);
    free(texture);
}

static BtrcGpuSampler* wg_sampler_create(BtrcGpuDevice* device, const BtrcGpuSamplerDescriptor* descriptor, BtrcGpuError* error) {
    BtrcGpuSampler* sampler = calloc(1u, sizeof *sampler);
    if (sampler == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory creating a sampler");
        return NULL;
    }
    sampler->device = device;
    sampler->id = btrcWgSamplerCreate(device->id, (int)descriptor->minFilter, (int)descriptor->magFilter, (int)descriptor->mipFilter, (int)descriptor->addressU, (int)descriptor->addressV, (int)descriptor->addressW, (int)descriptor->maxAnisotropy, error);
    if (sampler->id == 0) {
        free(sampler);
        return NULL;
    }
    return sampler;
}

static void wg_sampler_destroy(BtrcGpuSampler* sampler) {
    btrcWgDrop(sampler->id);
    free(sampler);
}

/* ------------------------------------------------------------------ */
/* Pipelines                                                           */
/* ------------------------------------------------------------------ */

#define WG_SHADER_WORDS 8u
#define WG_BINDING_WORDS 6u
#define WG_CONSTANT_WORDS 3u

/* One shader's words and the arrays they point at, alive for one call. */
typedef struct WgShaderPack {
    uint32_t words[WG_SHADER_WORDS];
    uint32_t bindings[BTRC_GPU_MAX_BINDING_SLOTS * WG_BINDING_WORDS];
    uint32_t* constants;
} WgShaderPack;

static bool wg_pack_shader(const BtrcGpuShaderDescriptor* shader, WgShaderPack* pack, BtrcGpuError* error) {
    const BtrcGpuShaderPayload* payload = NULL;
    const char* name = shader->name != NULL ? shader->name : "<unnamed>";
    memset(pack, 0, sizeof *pack);
    for (uint32_t index = 0u; index < shader->payloadCount; index++) {
        if (shader->payloads[index].format == BTRC_GPU_PAYLOAD_WGSL) { payload = &shader->payloads[index]; }
    }
    if (payload == NULL || payload->data == NULL || payload->entry == NULL) { return wg_fail(error, BTRC_GPU_SHADER_REJECTED, "WebGPU: shader '%.80s' carries no WGSL payload; compile it with --gpu-target wgsl", name); }
    if (shader->bindingCount > BTRC_GPU_MAX_BINDING_SLOTS) { return wg_fail(error, BTRC_GPU_SHADER_REJECTED, "WebGPU: shader '%.80s' declares %u bindings; at most %u exist", name, (unsigned)shader->bindingCount, (unsigned)BTRC_GPU_MAX_BINDING_SLOTS); }
    for (uint32_t index = 0u; index < shader->bindingCount; index++) {
        const BtrcGpuBindingDescriptor* binding = &shader->bindings[index];
        uint32_t* words = &pack->bindings[index * WG_BINDING_WORDS];
        if (binding->kind == BTRC_GPU_BINDING_STORAGE_TEXTURE && binding->format == BTRC_GPU_FORMAT_UNDEFINED) { return wg_fail(error, BTRC_GPU_UNSUPPORTED, "WebGPU: shader '%.80s': the write texture '%.60s' names no format, which WGSL requires", name, binding->name != NULL ? binding->name : "<unnamed>"); }
        words[0] = binding->slot;
        words[1] = binding->kind;
        words[2] = binding->access;
        words[3] = binding->dimension;
        words[4] = binding->sampleType;
        words[5] = binding->format;
    }
    if (shader->specializationCount != 0u) {
        pack->constants = calloc(shader->specializationCount, WG_CONSTANT_WORDS * sizeof *pack->constants);
        if (pack->constants == NULL) { return wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory packing the constants of shader '%.80s'", name); }
        for (uint32_t index = 0u; index < shader->specializationCount; index++) {
            uint32_t type = shader->specializationTypes[index];
            uint64_t value = shader->specializationValues != NULL ? shader->specializationValues[index] : 0u;
            if (type == BTRC_GPU_SPECIALIZE_I64 || type == BTRC_GPU_SPECIALIZE_U64 || type == BTRC_GPU_SPECIALIZE_F16 || type == BTRC_GPU_SPECIALIZE_BF16) {
                free(pack->constants);
                pack->constants = NULL;
                return wg_fail(error, BTRC_GPU_UNSUPPORTED, "WebGPU: shader '%.80s': constant %u has a 64-bit or 16-bit float type, which WGSL does not have", name, (unsigned)index);
            }
            pack->constants[index * WG_CONSTANT_WORDS] = type;
            pack->constants[index * WG_CONSTANT_WORDS + 1u] = (uint32_t)value;
            pack->constants[index * WG_CONSTANT_WORDS + 2u] = (uint32_t)(value >> 32u);
        }
    }
    pack->words[0] = (uint32_t)(uintptr_t)payload->data;
    pack->words[1] = (uint32_t)(uintptr_t)payload->entry;
    pack->words[2] = (uint32_t)(uintptr_t)shader->name;
    pack->words[3] = (uint32_t)(uintptr_t)pack->bindings;
    pack->words[4] = shader->bindingCount;
    pack->words[5] = (uint32_t)(uintptr_t)pack->constants;
    pack->words[6] = shader->specializationCount;
    pack->words[7] = shader->uniformSize;
    return true;
}

static BtrcGpuPipeline* wg_pipeline_wrap(BtrcGpuDevice* device, int id, BtrcGpuError* error) {
    BtrcGpuPipeline* pipeline;
    if (id == 0) { return NULL; }
    pipeline = calloc(1u, sizeof *pipeline);
    if (pipeline == NULL) {
        btrcWgDrop(id);
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory creating a pipeline");
        return NULL;
    }
    pipeline->device = device;
    pipeline->id = id;
    return pipeline;
}

static BtrcGpuPipeline* wg_compute_pipeline_create(BtrcGpuDevice* device, const BtrcGpuShaderDescriptor* shader, BtrcGpuError* error) {
    WgShaderPack pack;
    int id;
    if (!wg_pack_shader(shader, &pack, error)) { return NULL; }
    id = btrcWgComputePipeline(device->id, pack.words, error);
    free(pack.constants);
    return wg_pipeline_wrap(device, id, error);
}

static BtrcGpuPipeline* wg_render_pipeline_create(BtrcGpuDevice* device, const BtrcGpuRenderPipelineDescriptor* descriptor, BtrcGpuError* error) {
    WgShaderPack vertex;
    WgShaderPack pixel;
    uint32_t attributes[BTRC_GPU_MAX_VERTEX_ATTRIBUTES * 4u];
    uint32_t buffers[BTRC_GPU_MAX_VERTEX_BUFFERS * 2u];
    uint32_t words[42];
    int id;
    if (descriptor->vertex->attributeCount > BTRC_GPU_MAX_VERTEX_ATTRIBUTES || descriptor->vertex->vertexBufferCount > BTRC_GPU_MAX_VERTEX_BUFFERS) {
        wg_fail(error, BTRC_GPU_SHADER_REJECTED, "WebGPU: the vertex shader declares more attributes or vertex buffers than exist");
        return NULL;
    }
    if (!wg_pack_shader(descriptor->vertex, &vertex, error)) { return NULL; }
    if (!wg_pack_shader(descriptor->pixel, &pixel, error)) {
        free(vertex.constants);
        return NULL;
    }
    for (uint32_t index = 0u; index < descriptor->vertex->attributeCount; index++) {
        const BtrcGpuVertexAttribute* attribute = &descriptor->vertex->attributes[index];
        attributes[index * 4u] = attribute->location;
        attributes[index * 4u + 1u] = attribute->format;
        attributes[index * 4u + 2u] = attribute->offset;
        attributes[index * 4u + 3u] = attribute->buffer;
    }
    for (uint32_t index = 0u; index < descriptor->vertex->vertexBufferCount; index++) {
        buffers[index * 2u] = descriptor->vertex->vertexBuffers[index].stride;
        buffers[index * 2u + 1u] = descriptor->vertex->vertexBuffers[index].step;
    }
    memset(words, 0, sizeof words);
    words[0] = (uint32_t)(uintptr_t)vertex.words;
    words[1] = (uint32_t)(uintptr_t)pixel.words;
    words[2] = (uint32_t)(uintptr_t)attributes;
    words[3] = descriptor->vertex->attributeCount;
    words[4] = (uint32_t)(uintptr_t)buffers;
    words[5] = descriptor->vertex->vertexBufferCount;
    words[6] = descriptor->colorTargetCount;
    for (uint32_t index = 0u; index < BTRC_GPU_MAX_COLOR_TARGETS; index++) {
        words[7u + index] = descriptor->colorFormats[index];
        words[15u + index] = descriptor->blend[index];
    }
    words[23] = descriptor->depthStencilFormat;
    words[24] = descriptor->depthCompare;
    words[25] = descriptor->depthWrite ? 1u : 0u;
    words[26] = descriptor->stencilEnabled ? 1u : 0u;
    words[27] = descriptor->stencilFront.compare;
    words[28] = descriptor->stencilFront.fail;
    words[29] = descriptor->stencilFront.depthFail;
    words[30] = descriptor->stencilFront.pass;
    words[31] = descriptor->stencilBack.compare;
    words[32] = descriptor->stencilBack.fail;
    words[33] = descriptor->stencilBack.depthFail;
    words[34] = descriptor->stencilBack.pass;
    words[35] = descriptor->stencilReadMask;
    words[36] = descriptor->stencilWriteMask;
    words[37] = descriptor->topology;
    words[38] = descriptor->cullMode;
    words[39] = descriptor->frontFace;
    words[40] = descriptor->sampleCount;
    words[41] = (uint32_t)(uintptr_t)descriptor->label;
    id = btrcWgRenderPipeline(device->id, words, error);
    free(vertex.constants);
    free(pixel.constants);
    return wg_pipeline_wrap(device, id, error);
}

static void wg_pipeline_destroy(BtrcGpuPipeline* pipeline) {
    btrcWgDrop(pipeline->id);
    free(pipeline);
}

/* ------------------------------------------------------------------ */
/* Batches                                                             */
/* ------------------------------------------------------------------ */

#define WG_RESOURCE_WORDS 7u
/* The front forwards at most two stages of BTRC_GPU_MAX_BINDING_SLOTS. */
#define WG_MAX_RESOURCES (2u * BTRC_GPU_MAX_BINDING_SLOTS)

static BtrcGpuBatch* wg_batch_begin(BtrcGpuDevice* device, BtrcGpuError* error) {
    BtrcGpuBatch* batch = calloc(1u, sizeof *batch);
    if (batch == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory beginning a batch");
        return NULL;
    }
    batch->device = device;
    batch->id = btrcWgBatchBegin(device->id, error);
    if (batch->id == 0) {
        free(batch);
        return NULL;
    }
    return batch;
}

static void wg_batch_discard(BtrcGpuBatch* batch) {
    btrcWgBatchDiscard(batch->id);
    free(batch);
}

static BtrcGpuFence* wg_batch_submit(BtrcGpuBatch* batch, BtrcGpuError* error) {
    BtrcGpuFence* fence = calloc(1u, sizeof *fence);
    if (fence == NULL) {
        wg_batch_discard(batch);
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory submitting a batch");
        return NULL;
    }
    fence->id = btrcWgSubmit(batch->id, error);
    free(batch);
    if (fence->id == 0) {
        free(fence);
        return NULL;
    }
    return fence;
}

/* Packs the bound resources of a call. Returns the count, or -1 when the
 * call binds more than a backend can receive. */
static int wg_pack_resources(const BtrcGpuArguments* arguments, uint32_t* words, BtrcGpuError* error) {
    if (arguments->resourceCount > WG_MAX_RESOURCES) {
        wg_fail(error, BTRC_GPU_INVALID_ARGUMENT, "WebGPU: a call binds %u resources; at most %u exist", (unsigned)arguments->resourceCount, (unsigned)WG_MAX_RESOURCES);
        return -1;
    }
    for (uint32_t index = 0u; index < arguments->resourceCount; index++) {
        const BtrcGpuBoundResource* resource = &arguments->resources[index];
        uint32_t* record = &words[index * WG_RESOURCE_WORDS];
        record[0] = resource->slot;
        record[1] = resource->stage;
        record[2] = resource->buffer != NULL ? (uint32_t)resource->buffer->id : 0u;
        record[3] = resource->texture != NULL ? (uint32_t)resource->texture->id : 0u;
        record[4] = resource->sampler != NULL ? (uint32_t)resource->sampler->id : 0u;
        record[5] = (uint32_t)resource->offset;
        record[6] = (uint32_t)(resource->size != 0u || resource->buffer == NULL ? resource->size : resource->buffer->size - resource->offset);
    }
    return (int)arguments->resourceCount;
}

static bool wg_batch_dispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error) {
    uint32_t resources[WG_MAX_RESOURCES * WG_RESOURCE_WORDS];
    int count = wg_pack_resources(arguments, resources, error);
    return count >= 0 && btrcWgDispatch(batch->id, pipeline->id, arguments->uniforms[0], resources, count, (double)x, (double)y, (double)z, 0, 0.0, error) != 0;
}

static bool wg_batch_dispatch_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error) {
    uint32_t resources[WG_MAX_RESOURCES * WG_RESOURCE_WORDS];
    int count = wg_pack_resources(arguments, resources, error);
    return count >= 0 && btrcWgDispatch(batch->id, pipeline->id, arguments->uniforms[0], resources, count, 0.0, 0.0, 0.0, indirect->id, (double)offset, error) != 0;
}

static bool wg_batch_copy_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error) {
    return btrcWgCopyBuffer(batch->id, source->id, (double)sourceOffset, destination->id, (double)destinationOffset, (double)size, error) != 0;
}

static void wg_pack_region(const BtrcGpuTextureRegion* region, uint32_t words[8]) {
    words[0] = (uint32_t)region->texture->id;
    words[1] = region->mipLevel;
    words[2] = region->x;
    words[3] = region->y;
    words[4] = region->z;
    words[5] = region->width;
    words[6] = region->height;
    words[7] = region->depth;
}

static bool wg_batch_copy_texture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    uint32_t from[8];
    uint32_t to[8];
    (void)error;
    wg_pack_region(source, from);
    wg_pack_region(destination, to);
    btrcWgCopyTexture(batch->id, from, to);
    return true;
}

/* The bytes one texel of a copy occupies in a buffer: the layout's rows
 * divided by the region's width. The front resolved the layout, so a row
 * holds at least the region's texels. */
static int wg_texel_size(const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* region) { return (int)(layout->bytesPerRow / region->width); }

static bool wg_batch_copy_buffer_to_texture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    uint32_t region[8];
    (void)error;
    wg_pack_region(destination, region);
    btrcWgCopyTexels(batch->id, source->id, region, (double)layout->offset, (double)layout->bytesPerRow, (double)layout->rowsPerImage, wg_texel_size(layout, destination), 1);
    return true;
}

static bool wg_batch_copy_texture_to_buffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error) {
    uint32_t region[8];
    (void)error;
    wg_pack_region(source, region);
    btrcWgCopyTexels(batch->id, destination->id, region, (double)layout->offset, (double)layout->bytesPerRow, (double)layout->rowsPerImage, wg_texel_size(layout, source), 0);
    return true;
}

static bool wg_batch_generate_mipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error) {
    (void)error;
    btrcWgGenerateMipmaps(batch->id, texture->id);
    return true;
}

static bool wg_batch_render_begin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error) {
    uint32_t words[1u + BTRC_GPU_MAX_COLOR_TARGETS * 6u + 6u];
    float clears[BTRC_GPU_MAX_COLOR_TARGETS * 4u];
    uint32_t* depth = &words[1u + descriptor->colorCount * 6u];
    (void)error;
    memset(words, 0, sizeof words);
    memset(clears, 0, sizeof clears);
    words[0] = descriptor->colorCount;
    for (uint32_t index = 0u; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        uint32_t* record = &words[1u + index * 6u];
        record[0] = (uint32_t)color->texture->id;
        record[1] = color->resolve != NULL ? (uint32_t)color->resolve->id : 0u;
        record[2] = color->layer;
        record[3] = color->mipLevel;
        record[4] = color->load;
        record[5] = color->store;
        memcpy(&clears[index * 4u], color->clear, sizeof color->clear);
    }
    if (descriptor->depthStencil.texture != NULL) {
        depth[0] = (uint32_t)descriptor->depthStencil.texture->id;
        depth[1] = descriptor->depthStencil.depthLoad;
        depth[2] = descriptor->depthStencil.depthStore;
        depth[3] = descriptor->depthStencil.stencilLoad;
        depth[4] = descriptor->depthStencil.stencilStore;
        depth[5] = descriptor->depthStencil.clearStencil;
    }
    btrcWgRenderBegin(batch->id, words, clears, (double)descriptor->depthStencil.clearDepth);
    return true;
}

static void wg_batch_render_end(BtrcGpuBatch* batch) { btrcWgRenderEnd(batch->id); }

static void wg_batch_set_viewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth) {
    btrcWgSetViewport(batch->id, (double)x, (double)y, (double)width, (double)height, (double)minDepth, (double)maxDepth);
}

static void wg_batch_set_scissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    btrcWgSetScissor(batch->id, (double)x, (double)y, (double)width, (double)height);
}

static void wg_batch_set_stencil_reference(BtrcGpuBatch* batch, uint32_t reference) { btrcWgSetStencilReference(batch->id, (double)reference); }

static void wg_batch_set_vertex_buffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset) {
    btrcWgSetVertexBuffer(batch->id, (int)index, buffer->id, (double)offset);
}

static void wg_batch_set_index_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset) {
    btrcWgSetIndexBuffer(batch->id, buffer->id, (int)format, (double)offset);
}

static bool wg_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, const uint32_t draw[6], BtrcGpuError* error) {
    uint32_t resources[WG_MAX_RESOURCES * WG_RESOURCE_WORDS];
    int count = wg_pack_resources(arguments, resources, error);
    return count >= 0 && btrcWgDraw(batch->id, pipeline->id, arguments->uniforms[0], arguments->uniforms[1], resources, count, draw, error) != 0;
}

static bool wg_batch_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error) {
    const uint32_t draw[6] = {0u, vertexCount, instanceCount, firstVertex, firstInstance, 0u};
    return wg_draw(batch, pipeline, arguments, draw, error);
}

static bool wg_batch_draw_indexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error) {
    const uint32_t draw[6] = {1u, indexCount, instanceCount, firstIndex, (uint32_t)baseVertex, firstInstance};
    return wg_draw(batch, pipeline, arguments, draw, error);
}

static bool wg_batch_draw_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error) {
    const uint32_t draw[6] = {indexed ? 3u : 2u, (uint32_t)indirect->id, (uint32_t)offset, drawCount, stride, 0u};
    return wg_draw(batch, pipeline, arguments, draw, error);
}

/* The browser presents a canvas when the page's task ends, so a present
 * records nothing; the frame's draws are already in the batch. */
static bool wg_batch_present(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error) {
    (void)batch;
    (void)surface;
    (void)error;
    return true;
}

/* ------------------------------------------------------------------ */
/* Fences                                                              */
/* ------------------------------------------------------------------ */

static BtrcGpuFenceState wg_fence_state(BtrcGpuFence* fence) { return (BtrcGpuFenceState)btrcWgFenceState(fence->id); }

static BtrcGpuFenceState wg_fence_wait(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    int state = btrcWgFenceState(fence->id);
    /* Zero polls: nothing settles without a turn of the event loop, so a
     * caller that polls must yield between polls. */
    if (state == BTRC_GPU_FENCE_PENDING && timeoutNanoseconds != 0u) { state = btrcWgFenceWait(fence->id, wg_milliseconds(timeoutNanoseconds)); }
    if (state == BTRC_GPU_FENCE_FAILED && error != NULL) { btrcWgFenceError(fence->id, error); }
    return (BtrcGpuFenceState)state;
}

static void wg_fence_destroy(BtrcGpuFence* fence) {
    btrcWgDrop(fence->id);
    free(fence);
}

/* ------------------------------------------------------------------ */
/* Surfaces                                                            */
/* ------------------------------------------------------------------ */

static BtrcGpuSurface* wg_surface_create(BtrcGpuDevice* device, const BtrcGpuSurfaceSource* source, BtrcGpuError* error) {
    BtrcGpuSurface* surface;
    if (source->kind != BTRC_GPU_SURFACE_WEB_CANVAS) {
        wg_fail(error, BTRC_GPU_UNSUPPORTED, "WebGPU: a surface is a canvas named by its CSS selector, not surface kind %u", (unsigned)source->kind);
        return NULL;
    }
    surface = calloc(1u, sizeof *surface);
    if (surface == NULL) {
        wg_fail(error, BTRC_GPU_OUT_OF_MEMORY, "WebGPU: out of memory creating a surface");
        return NULL;
    }
    surface->device = device;
    /* The selector is read here and not kept: the record holds the canvas. */
    surface->id = btrcWgSurfaceCreate(device->id, (const char*)source->first, error);
    if (surface->id == 0) {
        free(surface);
        return NULL;
    }
    surface->frame.device = device;
    surface->frame.id = btrcWgSurfaceFrame(surface->id);
    return surface;
}

static bool wg_surface_configure(BtrcGpuSurface* surface, const BtrcGpuSurfaceConfiguration* configuration, BtrcGpuError* error) {
    return btrcWgSurfaceConfigure(surface->id, (int)configuration->width, (int)configuration->height, (int)configuration->format, (int)configuration->presentMode, configuration->extendedRange ? 1 : 0, configuration->readable ? 1 : 0, configuration->transparent ? 1 : 0, (int)configuration->colorSpace, error) != 0;
}

static bool wg_surface_acquire(BtrcGpuSurface* surface, BtrcGpuSurfaceFrame* frame, BtrcGpuError* error) {
    uint32_t words[5] = {0u, 0u, 0u, 0u, 0u};
    if (btrcWgSurfaceAcquire(surface->id, words, error) == 0) { return false; }
    frame->texture = &surface->frame;
    frame->width = words[0];
    frame->height = words[1];
    frame->format = words[2];
    frame->extendedRange = words[3] != 0u;
    frame->colorSpace = words[4];
    return true;
}

/* A canvas keeps its last presented picture until something is drawn. */
static void wg_surface_discard(BtrcGpuSurface* surface) { (void)surface; }

static void wg_surface_destroy(BtrcGpuSurface* surface) {
    btrcWgSurfaceDestroy(surface->id);
    free(surface);
}

/* What the browser's canvases accept, which does not depend on the display:
 * the browser converts a wide-gamut or extended canvas to whatever display
 * it is shown on. */
static bool wg_surface_capabilities(BtrcGpuSurface* surface, BtrcGpuSurfaceCapabilities* capabilities, BtrcGpuError* error) {
    if (btrcWgDeviceLost(surface->device->id, error) != 0) { return false; }
    capabilities->colorSpaces = (uint32_t)btrcWgSurfaceSpaces(surface->id);
    /* Every WebGPU canvas takes alphaMode "premultiplied". */
    capabilities->transparent = 1u;
    return true;
}

/* ------------------------------------------------------------------ */
/* The table                                                           */
/* ------------------------------------------------------------------ */

static const BtrcGpuDriver wg_driver = {
    .abi = BTRC_GPU_DRIVER_ABI,
    .backend = BTRC_GPU_BACKEND_WEBGPU,
    .name = "webgpu",
    .available = wg_available,
    .device_open = wg_device_open,
    .device_close = wg_device_close,
    .device_info = wg_device_info,
    .device_wait_idle = wg_device_wait_idle,
    .buffer_create = wg_buffer_create,
    .buffer_wrap_host = wg_buffer_wrap_host,
    .buffer_destroy = wg_buffer_destroy,
    .buffer_contents = wg_buffer_contents,
    .buffer_did_modify = wg_buffer_did_modify,
    .texture_create = wg_texture_create,
    .texture_destroy = wg_texture_destroy,
    .sampler_create = wg_sampler_create,
    .sampler_destroy = wg_sampler_destroy,
    .compute_pipeline_create = wg_compute_pipeline_create,
    .render_pipeline_create = wg_render_pipeline_create,
    .pipeline_destroy = wg_pipeline_destroy,
    .batch_begin = wg_batch_begin,
    .batch_discard = wg_batch_discard,
    .batch_submit = wg_batch_submit,
    .batch_dispatch = wg_batch_dispatch,
    .batch_dispatch_indirect = wg_batch_dispatch_indirect,
    .batch_copy_buffer = wg_batch_copy_buffer,
    .batch_copy_texture = wg_batch_copy_texture,
    .batch_copy_buffer_to_texture = wg_batch_copy_buffer_to_texture,
    .batch_copy_texture_to_buffer = wg_batch_copy_texture_to_buffer,
    .batch_generate_mipmaps = wg_batch_generate_mipmaps,
    .batch_render_begin = wg_batch_render_begin,
    .batch_render_end = wg_batch_render_end,
    .batch_set_viewport = wg_batch_set_viewport,
    .batch_set_scissor = wg_batch_set_scissor,
    .batch_set_stencil_reference = wg_batch_set_stencil_reference,
    .batch_set_vertex_buffer = wg_batch_set_vertex_buffer,
    .batch_set_index_buffer = wg_batch_set_index_buffer,
    .batch_draw = wg_batch_draw,
    .batch_draw_indexed = wg_batch_draw_indexed,
    .batch_draw_indirect = wg_batch_draw_indirect,
    .batch_present = wg_batch_present,
    .fence_state = wg_fence_state,
    .fence_wait = wg_fence_wait,
    .fence_destroy = wg_fence_destroy,
    .surface_create = wg_surface_create,
    .surface_configure = wg_surface_configure,
    .surface_acquire = wg_surface_acquire,
    .surface_discard = wg_surface_discard,
    .surface_destroy = wg_surface_destroy,
    /* No vendor GEMM: Library.GPU.Blas runs its portable kernel. */
    .blas_gemm = NULL,
    /* No stage fusion: the front dispatches the stages one by one. */
    .fused_pipeline_create = NULL,
    .surface_capabilities = wg_surface_capabilities,
    /* DMA-BUF import is Linux-only. */
    .texture_import_dmabuf = NULL,
};

const BtrcGpuDriver* btrc_gpu_webgpu_driver(void) { return &wg_driver; }
