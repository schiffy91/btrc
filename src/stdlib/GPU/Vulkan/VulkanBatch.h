/* Batches of the btrc Vulkan backend: recording, encoding with barriers,
 * submission and fences.
 *
 * Private to VulkanDriver.c, which includes this file once after its records
 * and resource functions. A batch records commands into its own list and
 * copies everything a command's argument pack points at. `batch_submit`
 * encodes the list into one Vulkan command buffer; that is where every
 * barrier and layout transition is decided, from the device's record of each
 * resource's last use, so batches recorded side by side still transition
 * resources in the order they are submitted.
 */
#ifndef BTRC_GPU_VULKAN_BATCH_H
#define BTRC_GPU_VULKAN_BATCH_H

typedef enum BvkCommandKind {
    BVK_DISPATCH = 1,
    BVK_COPY_BUFFER,
    BVK_COPY_TEXTURE,
    BVK_COPY_BUFFER_TO_TEXTURE,
    BVK_COPY_TEXTURE_TO_BUFFER,
    BVK_GENERATE_MIPMAPS,
    BVK_RENDER_BEGIN,
    BVK_RENDER_END,
    BVK_SET_VIEWPORT,
    BVK_SET_SCISSOR,
    BVK_SET_STENCIL_REFERENCE,
    BVK_SET_VERTEX_BUFFER,
    BVK_SET_INDEX_BUFFER,
    BVK_DRAW,
    BVK_PRESENT
} BvkCommandKind;

/* A copied argument pack: the pipeline, the bound resources, and where each
 * stage's uniform block image sits in the staging ring. */
typedef struct BvkBindings {
    BtrcGpuPipeline* pipeline;
    BtrcGpuBoundResource* resources;
    uint32_t resourceCount;
    VkBuffer uniformBuffer[2];
    VkDeviceSize uniformOffset[2];
} BvkBindings;

typedef struct BvkCommand {
    uint32_t kind;
    union {
        struct {
            BvkBindings bindings;
            uint32_t x;
            uint32_t y;
            uint32_t z;
            BtrcGpuBuffer* indirect; /* NULL for a direct dispatch */
            uint64_t offset;
        } dispatch;
        struct {
            BtrcGpuBuffer* source;
            BtrcGpuBuffer* destination;
            uint64_t sourceOffset;
            uint64_t destinationOffset;
            uint64_t size;
        } copyBuffer;
        struct {
            BtrcGpuTextureRegion source;
            BtrcGpuTextureRegion destination;
        } copyTexture;
        struct {
            BtrcGpuBuffer* buffer;
            BtrcGpuTexelLayout layout;
            BtrcGpuTextureRegion region;
        } copyTexels;
        BtrcGpuTexture* mipmaps;
        BtrcGpuRenderPassDescriptor* pass;
        struct {
            float x;
            float y;
            float width;
            float height;
            float minDepth;
            float maxDepth;
        } viewport;
        struct {
            uint32_t x;
            uint32_t y;
            uint32_t width;
            uint32_t height;
        } scissor;
        uint32_t stencilReference;
        struct {
            BtrcGpuBuffer* buffer;
            uint64_t offset;
            uint32_t index;  /* vertex buffer number */
            uint32_t format; /* BtrcGpuIndexFormat of an index buffer */
        } inputBuffer;
        struct {
            BvkBindings bindings;
            uint32_t count;
            uint32_t instances;
            uint32_t first;
            int32_t baseVertex;
            uint32_t firstInstance;
            BtrcGpuBuffer* indirect; /* NULL for a direct draw */
            uint64_t offset;
            uint32_t drawCount;
            uint32_t stride;
            bool indexed;
        } draw;
        BtrcGpuSurface* surface;
    } u;
} BvkCommand;

struct BtrcGpuBatch {
    BtrcGpuDevice* device;
    BtrcGpuBatch* next;
    BvkCommand* commands;
    uint32_t commandCount;
    uint32_t commandCapacity;
    /* Memory the commands point at, freed with the batch. */
    void** blocks;
    uint32_t blockCount;
    uint32_t blockCapacity;
    /* Every object a command references, once per reference. */
    BvkObject** objects;
    uint32_t objectCount;
    uint32_t objectCapacity;
    /* Staging ring chunks holding this batch's uniform block images. */
    BvkChunk* chunks;
    VkCommandPool commandPool;
    VkDescriptorPool* descriptorPools;
    uint32_t descriptorPoolCount;
    uint32_t descriptorPoolCapacity;
    VkFramebuffer* framebuffers;
    uint32_t framebufferCount;
    uint32_t framebufferCapacity;
    uint64_t value;            /* the timeline value its submission signals */
    BvkSync* sync;             /* per-submission VkFence when !device->hasTimeline */
    BvkExecRecord* execRecord; /* shared execution timer when telemetry is active */
    bool submittedToQueue;     /* true once vkQueueSubmit succeeded */
    bool exhausted;            /* a command could not be recorded: memory ran out */
};

/* ------------------------------------------------------------------ */
/* Recording                                                           */
/* ------------------------------------------------------------------ */

static BtrcGpuBatch* bvk_batch_begin(BtrcGpuDevice* device, BtrcGpuError* error) {
    bvk_collect(device);
    BtrcGpuBatch* batch = calloc(1, sizeof *batch);
    if (batch == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory beginning a batch");
        return NULL;
    }
    batch->device = device;
    return batch;
}

/* Releases everything a batch holds and the batch itself. Its staging
 * chunks, descriptor pools and command pool go back to the device. */
static void bvk_batch_retire(BtrcGpuBatch* batch) {
    BtrcGpuDevice* device = batch->device;
    if (device->pendingHead == batch) {
        device->pendingHead = batch->next;
        if (device->pendingHead == NULL) { device->pendingTail = NULL; }
    }
    while (batch->chunks != NULL) {
        BvkChunk* chunk = batch->chunks;
        batch->chunks = chunk->next;
        chunk->used = 0;
        chunk->next = device->freeChunks;
        device->freeChunks = chunk;
    }
    for (uint32_t index = 0; index < batch->descriptorPoolCount; index++) {
        VkDescriptorPool pool = batch->descriptorPools[index];
        VkDescriptorPool* grown = bvk_grow(device->freeDescriptorPools, &device->freeDescriptorPoolCapacity, device->freeDescriptorPoolCount + 1, sizeof *grown);
        if (grown != NULL && device->vk.ResetDescriptorPool(device->device, pool, 0) == VK_SUCCESS) {
            device->freeDescriptorPools = grown;
            device->freeDescriptorPools[device->freeDescriptorPoolCount++] = pool;
        } else {
            if (grown != NULL) { device->freeDescriptorPools = grown; }
            device->vk.DestroyDescriptorPool(device->device, pool, NULL);
        }
    }
    if (batch->commandPool != VK_NULL_HANDLE) {
        VkCommandPool* grown = bvk_grow(device->freeCommandPools, &device->freeCommandPoolCapacity, device->freeCommandPoolCount + 1, sizeof *grown);
        if (grown != NULL && device->vk.ResetCommandPool(device->device, batch->commandPool, 0) == VK_SUCCESS) {
            device->freeCommandPools = grown;
            device->freeCommandPools[device->freeCommandPoolCount++] = batch->commandPool;
        } else {
            if (grown != NULL) { device->freeCommandPools = grown; }
            device->vk.DestroyCommandPool(device->device, batch->commandPool, NULL);
        }
    }
    for (uint32_t index = 0; index < batch->framebufferCount; index++) { device->vk.DestroyFramebuffer(device->device, batch->framebuffers[index], NULL); }
    for (uint32_t index = 0; index < batch->objectCount; index++) { bvk_object_unuse(batch->objects[index]); }
    for (uint32_t index = 0; index < batch->blockCount; index++) { free(batch->blocks[index]); }
    if (batch->execRecord != NULL) {
        if (batch->submittedToQueue) {
            bvk_exec_record_complete(batch->execRecord, atomic_load(&device->lost));
        }
        bvk_exec_record_release(batch->execRecord);
        batch->execRecord = NULL;
    }
    if (batch->sync != NULL) {
        bvk_sync_release(device, batch->sync);
        batch->sync = NULL;
    }
    free(batch->descriptorPools);
    free(batch->framebuffers);
    free(batch->objects);
    free(batch->blocks);
    free(batch->commands);
    free(batch);
}

/* Retires the submitted batches whose work has completed. Device thread. */
static void bvk_collect(BtrcGpuDevice* device) {
    if (device->hasTimeline) {
        uint64_t done = 0;
        if (atomic_load(&device->lost) || device->vk.GetSemaphoreCounterValue(device->device, device->timeline, &done) != VK_SUCCESS) { done = UINT64_MAX; }
        while (device->pendingHead != NULL && device->pendingHead->value <= done) { bvk_batch_retire(device->pendingHead); }
        return;
    }
    if (atomic_load(&device->lost)) {
        while (device->pendingHead != NULL) { bvk_batch_retire(device->pendingHead); }
        return;
    }
    while (device->pendingHead != NULL) {
        BtrcGpuBatch* batch = device->pendingHead;
        if (batch->value <= atomic_load(&device->completed) || batch->sync == NULL) {
            bvk_batch_retire(batch);
            continue;
        }
        VkResult status = device->vk.GetFenceStatus(device->device, batch->sync->fence);
        if (status == VK_SUCCESS) {
            bvk_mark_completed(device, batch->value);
            bvk_batch_retire(batch);
        } else if (status == VK_NOT_READY) {
            break;
        } else {
            if (status == VK_ERROR_DEVICE_LOST) { atomic_store(&device->lost, true); }
            while (device->pendingHead != NULL) { bvk_batch_retire(device->pendingHead); }
            break;
        }
    }
}

static void bvk_batch_discard(BtrcGpuBatch* batch) {
    if (batch != NULL) { bvk_batch_retire(batch); }
}

/* Memory that lives as long as the batch. */
static void* bvk_batch_allocate(BtrcGpuBatch* batch, size_t size) {
    void** grown = bvk_grow(batch->blocks, &batch->blockCapacity, batch->blockCount + 1, sizeof *batch->blocks);
    if (grown == NULL) { return NULL; }
    batch->blocks = grown;
    void* block = calloc(1, size > 0 ? size : 1);
    if (block != NULL) { batch->blocks[batch->blockCount++] = block; }
    return block;
}

/* Keeps `object` alive until the batch retires. NULL is ignored. */
static bool bvk_batch_reference(BtrcGpuBatch* batch, BvkObject* object) {
    if (object == NULL) { return true; }
    BvkObject** grown = bvk_grow(batch->objects, &batch->objectCapacity, batch->objectCount + 1, sizeof *batch->objects);
    if (grown == NULL) { return false; }
    batch->objects = grown;
    batch->objects[batch->objectCount++] = object;
    object->uses++;
    return true;
}

static bool bvk_reference_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer) { return buffer == NULL || bvk_batch_reference(batch, &buffer->object); }

static bool bvk_reference_texture(BtrcGpuBatch* batch, BtrcGpuTexture* texture) { return texture == NULL || bvk_batch_reference(batch, &texture->object); }

/* Appends a zeroed command; NULL when memory runs out. */
static BvkCommand* bvk_batch_push(BtrcGpuBatch* batch, uint32_t kind) {
    BvkCommand* grown = bvk_grow(batch->commands, &batch->commandCapacity, batch->commandCount + 1, sizeof *batch->commands);
    if (grown == NULL) {
        batch->exhausted = true;
        return NULL;
    }
    batch->commands = grown;
    BvkCommand* command = &batch->commands[batch->commandCount++];
    memset(command, 0, sizeof *command);
    command->kind = kind;
    return command;
}

static bool bvk_record_failed(BtrcGpuBatch* batch, BtrcGpuError* error) {
    batch->exhausted = true;
    bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory recording a command");
    return false;
}

/* Copies `size` bytes into the staging ring and says where they went. */
static bool bvk_stage(BtrcGpuBatch* batch, const void* bytes, VkDeviceSize size, VkBuffer* buffer, VkDeviceSize* offset, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    VkDeviceSize alignment = device->limits.minStorageBufferOffsetAlignment > 0 ? device->limits.minStorageBufferOffsetAlignment : 1;
    BvkChunk* chunk = batch->chunks;
    VkDeviceSize start = chunk != NULL ? (chunk->used + alignment - 1) / alignment * alignment : 0;
    if (chunk == NULL || start + size > chunk->size) {
        /* Take a free chunk that fits, or make one. */
        BvkChunk** link = &device->freeChunks;
        while (*link != NULL && (*link)->size < size) { link = &(*link)->next; }
        chunk = *link;
        if (chunk != NULL) {
            *link = chunk->next;
        } else {
            chunk = calloc(1, sizeof *chunk);
            if (chunk == NULL) { return bvk_record_failed(batch, error); }
            chunk->size = size > BVK_CHUNK_SIZE ? size : BVK_CHUNK_SIZE;
            void* mapped = NULL;
            const VkMemoryPropertyFlags host = VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
            if (!bvk_buffer_allocate(device, chunk->size, VK_BUFFER_USAGE_STORAGE_BUFFER_BIT, host, 0, &chunk->buffer, &chunk->memory, &chunk->memorySize, &mapped, error)) {
                free(chunk);
                batch->exhausted = true;
                return false;
            }
            chunk->bytes = mapped;
        }
        chunk->next = batch->chunks;
        batch->chunks = chunk;
        start = 0;
    }
    memcpy(chunk->bytes + start, bytes, (size_t)size);
    chunk->used = start + size;
    *buffer = chunk->buffer;
    *offset = start;
    return true;
}

/* Copies an argument pack into the batch: the pack's storage ends with the
 * call that passed it. */
static bool bvk_capture(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BvkBindings* bindings, BtrcGpuError* error) {
    bindings->pipeline = pipeline;
    if (!bvk_batch_reference(batch, &pipeline->object)) { return bvk_record_failed(batch, error); }
    bindings->resourceCount = arguments->resourceCount;
    if (arguments->resourceCount > 0) {
        bindings->resources = bvk_batch_allocate(batch, arguments->resourceCount * sizeof *bindings->resources);
        if (bindings->resources == NULL) { return bvk_record_failed(batch, error); }
        memcpy(bindings->resources, arguments->resources, arguments->resourceCount * sizeof *bindings->resources);
    }
    for (uint32_t index = 0; index < arguments->resourceCount; index++) {
        const BtrcGpuBoundResource* resource = &arguments->resources[index];
        bool kept = bvk_reference_buffer(batch, resource->buffer) && bvk_reference_texture(batch, resource->texture);
        if (kept && resource->sampler != NULL) { kept = bvk_batch_reference(batch, &resource->sampler->object); }
        if (!kept) { return bvk_record_failed(batch, error); }
    }
    for (uint32_t stage = 0; stage < pipeline->stageCount; stage++) {
        uint32_t size = pipeline->shaders[stage]->uniformSize;
        if (size == 0) { continue; }
        /* A stage whose block the call left NULL reads zeros, never stale
         * ring bytes. */
        const void* image = arguments->uniforms[stage];
        if (image == NULL) { image = bvk_batch_allocate(batch, size); }
        if (image == NULL) { return bvk_record_failed(batch, error); }
        if (!bvk_stage(batch, image, size, &bindings->uniformBuffer[stage], &bindings->uniformOffset[stage], error)) { return false; }
    }
    return true;
}

static bool bvk_batch_dispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_DISPATCH);
    if (command == NULL) { return bvk_record_failed(batch, error); }
    command->u.dispatch.x = x;
    command->u.dispatch.y = y;
    command->u.dispatch.z = z;
    return bvk_capture(batch, pipeline, arguments, &command->u.dispatch.bindings, error);
}

static bool bvk_batch_dispatch_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_DISPATCH);
    if (command == NULL || !bvk_reference_buffer(batch, indirect)) { return bvk_record_failed(batch, error); }
    command->u.dispatch.indirect = indirect;
    command->u.dispatch.offset = offset;
    return bvk_capture(batch, pipeline, arguments, &command->u.dispatch.bindings, error);
}

static bool bvk_batch_copy_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_COPY_BUFFER);
    if (command == NULL || !bvk_reference_buffer(batch, source) || !bvk_reference_buffer(batch, destination)) { return bvk_record_failed(batch, error); }
    command->u.copyBuffer.source = source;
    command->u.copyBuffer.destination = destination;
    command->u.copyBuffer.sourceOffset = sourceOffset;
    command->u.copyBuffer.destinationOffset = destinationOffset;
    command->u.copyBuffer.size = size;
    return true;
}

static bool bvk_batch_copy_texture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_COPY_TEXTURE);
    if (command == NULL || !bvk_reference_texture(batch, source->texture) || !bvk_reference_texture(batch, destination->texture)) { return bvk_record_failed(batch, error); }
    command->u.copyTexture.source = *source;
    command->u.copyTexture.destination = *destination;
    return true;
}

static bool bvk_batch_copy_buffer_to_texture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_COPY_BUFFER_TO_TEXTURE);
    if (command == NULL || !bvk_reference_buffer(batch, source) || !bvk_reference_texture(batch, destination->texture)) { return bvk_record_failed(batch, error); }
    command->u.copyTexels.buffer = source;
    command->u.copyTexels.layout = *layout;
    command->u.copyTexels.region = *destination;
    return true;
}

static bool bvk_batch_copy_texture_to_buffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_COPY_TEXTURE_TO_BUFFER);
    if (command == NULL || !bvk_reference_buffer(batch, destination) || !bvk_reference_texture(batch, source->texture)) { return bvk_record_failed(batch, error); }
    command->u.copyTexels.buffer = destination;
    command->u.copyTexels.layout = *layout;
    command->u.copyTexels.region = *source;
    return true;
}

static bool bvk_batch_generate_mipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_GENERATE_MIPMAPS);
    if (command == NULL || !bvk_reference_texture(batch, texture)) { return bvk_record_failed(batch, error); }
    command->u.mipmaps = texture;
    return true;
}

static bool bvk_batch_render_begin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_RENDER_BEGIN);
    BtrcGpuRenderPassDescriptor* pass = command != NULL ? bvk_batch_allocate(batch, sizeof *pass) : NULL;
    if (pass == NULL) { return bvk_record_failed(batch, error); }
    *pass = *descriptor;
    command->u.pass = pass;
    bool kept = bvk_reference_texture(batch, descriptor->depthStencil.texture);
    for (uint32_t index = 0; index < descriptor->colorCount && kept; index++) {
        kept = bvk_reference_texture(batch, descriptor->colors[index].texture) && bvk_reference_texture(batch, descriptor->colors[index].resolve);
    }
    return kept || bvk_record_failed(batch, error);
}

static void bvk_batch_render_end(BtrcGpuBatch* batch) { bvk_batch_push(batch, BVK_RENDER_END); }

static void bvk_batch_set_viewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth) {
    BvkCommand* command = bvk_batch_push(batch, BVK_SET_VIEWPORT);
    if (command == NULL) { return; }
    command->u.viewport.x = x;
    command->u.viewport.y = y;
    command->u.viewport.width = width;
    command->u.viewport.height = height;
    command->u.viewport.minDepth = minDepth;
    command->u.viewport.maxDepth = maxDepth;
}

static void bvk_batch_set_scissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    BvkCommand* command = bvk_batch_push(batch, BVK_SET_SCISSOR);
    if (command == NULL) { return; }
    command->u.scissor.x = x;
    command->u.scissor.y = y;
    command->u.scissor.width = width;
    command->u.scissor.height = height;
}

static void bvk_batch_set_stencil_reference(BtrcGpuBatch* batch, uint32_t reference) {
    BvkCommand* command = bvk_batch_push(batch, BVK_SET_STENCIL_REFERENCE);
    if (command != NULL) { command->u.stencilReference = reference; }
}

static void bvk_batch_set_vertex_buffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset) {
    BvkCommand* command = bvk_batch_push(batch, BVK_SET_VERTEX_BUFFER);
    if (command == NULL) { return; }
    if (!bvk_reference_buffer(batch, buffer)) { batch->exhausted = true; }
    command->u.inputBuffer.buffer = buffer;
    command->u.inputBuffer.offset = offset;
    command->u.inputBuffer.index = index;
}

static void bvk_batch_set_index_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset) {
    BvkCommand* command = bvk_batch_push(batch, BVK_SET_INDEX_BUFFER);
    if (command == NULL) { return; }
    if (!bvk_reference_buffer(batch, buffer)) { batch->exhausted = true; }
    command->u.inputBuffer.buffer = buffer;
    command->u.inputBuffer.offset = offset;
    command->u.inputBuffer.format = format;
}

static bool bvk_batch_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_DRAW);
    if (command == NULL) { return bvk_record_failed(batch, error); }
    command->u.draw.count = vertexCount;
    command->u.draw.instances = instanceCount;
    command->u.draw.first = firstVertex;
    command->u.draw.firstInstance = firstInstance;
    return bvk_capture(batch, pipeline, arguments, &command->u.draw.bindings, error);
}

static bool bvk_batch_draw_indexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_DRAW);
    if (command == NULL) { return bvk_record_failed(batch, error); }
    command->u.draw.indexed = true;
    command->u.draw.count = indexCount;
    command->u.draw.instances = instanceCount;
    command->u.draw.first = firstIndex;
    command->u.draw.baseVertex = baseVertex;
    command->u.draw.firstInstance = firstInstance;
    return bvk_capture(batch, pipeline, arguments, &command->u.draw.bindings, error);
}

static bool bvk_batch_draw_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error) {
    BvkCommand* command = bvk_batch_push(batch, BVK_DRAW);
    if (command == NULL || !bvk_reference_buffer(batch, indirect)) { return bvk_record_failed(batch, error); }
    command->u.draw.indexed = indexed;
    command->u.draw.indirect = indirect;
    command->u.draw.offset = offset;
    command->u.draw.drawCount = drawCount;
    command->u.draw.stride = stride;
    return bvk_capture(batch, pipeline, arguments, &command->u.draw.bindings, error);
}

static bool bvk_batch_present(BtrcGpuBatch* batch, BtrcGpuSurface* surface, BtrcGpuError* error) {
    if (!surface->holding) {
        bvk_fail(error, BTRC_GPU_INVALID_ARGUMENT, "Vulkan: the surface has no acquired frame to present");
        return false;
    }
    BvkCommand* command = bvk_batch_push(batch, BVK_PRESENT);
    if (command == NULL || !bvk_reference_texture(batch, surface->images[surface->current])) { return bvk_record_failed(batch, error); }
    command->u.surface = surface;
    return true;
}

/* ------------------------------------------------------------------ */
/* Encoding                                                            */
/* ------------------------------------------------------------------ */

#define BVK_INLINE_SURFACES 4u

/* One buffer's combined accesses gathered for the next command before
 * `bvk_flush`. Keeping writes and reads separate lets a command that uses one
 * buffer in multiple roles (such as a storage binding and an indirect argument
 * buffer) emit one barrier from the buffer's prior committed state without a
 * read role hiding the command's writes from later commands. */
typedef struct BvkPendingBuffer {
    BtrcGpuBuffer* buffer;
    VkPipelineStageFlags writeStages;
    VkAccessFlags writeAccess;
    VkPipelineStageFlags readStages;
    VkAccessFlags readAccess;
} BvkPendingBuffer;

typedef struct BvkPendingImage {
    BtrcGpuTexture* texture;
    uint32_t level;
    uint32_t slice;
    VkImageLayout layout;
    VkPipelineStageFlags writeStages;
    VkAccessFlags writeAccess;
    VkPipelineStageFlags readStages;
    VkAccessFlags readAccess;
} BvkPendingImage;

typedef struct BvkEncoder {
    BtrcGpuBatch* batch;
    BtrcGpuDevice* device;
    VkCommandBuffer commands;
    /* Resource uses gathered for the next command, resolved in `bvk_flush`. */
    BvkPendingBuffer* pendingBuffers;
    uint32_t pendingBufferCount;
    uint32_t pendingBufferCapacity;
    BvkPendingImage* pendingImages;
    uint32_t pendingImageCount;
    uint32_t pendingImageCapacity;
    /* Barriers emitted by `bvk_flush` for the next command. */
    VkBufferMemoryBarrier* bufferBarriers;
    uint32_t bufferBarrierCount;
    uint32_t bufferBarrierCapacity;
    VkImageMemoryBarrier* imageBarriers;
    uint32_t imageBarrierCount;
    uint32_t imageBarrierCapacity;
    VkPipelineStageFlags sourceStages;
    VkPipelineStageFlags destinationStages;
    /* Mirrored SHARED buffers this batch writes. */
    BtrcGpuBuffer** written;
    uint32_t writtenCount;
    uint32_t writtenCapacity;
    /* Swapchains whose image this batch touches first, and those it presents. */
    BtrcGpuSurface** waits;
    uint32_t waitCount;
    uint32_t waitCapacity;
    BtrcGpuSurface** presents;
    uint32_t presentCount;
    uint32_t presentCapacity;
    /* The open render pass's target size, and the color targets it resolves. */
    uint32_t width;
    uint32_t height;
    uint32_t resolveMask;
    bool exhausted;
} BvkEncoder;

/* Declares a use of `buffer` by the command about to be encoded. Uses of the
 * same buffer before `bvk_flush` coalesce so every role sees the buffer's prior
 * writes and a read role never overwrites a write role. */
static void bvk_use_buffer(BvkEncoder* encoder, BtrcGpuBuffer* buffer, VkPipelineStageFlags stages, VkAccessFlags access) {
    VkAccessFlags writeAccess = access & BVK_WRITE_ACCESS;
    VkAccessFlags readAccess = access & (VkAccessFlags)~BVK_WRITE_ACCESS;
    if (writeAccess != 0 && buffer->mirror != VK_NULL_HANDLE && !buffer->written) {
        BtrcGpuBuffer** grown = bvk_grow(encoder->written, &encoder->writtenCapacity, encoder->writtenCount + 1, sizeof *encoder->written);
        if (grown == NULL) {
            encoder->exhausted = true;
            return;
        }
        encoder->written = grown;
        encoder->written[encoder->writtenCount++] = buffer;
        buffer->written = true;
    }
    BvkPendingBuffer* entry = NULL;
    for (uint32_t index = 0; index < encoder->pendingBufferCount; index++) {
        if (encoder->pendingBuffers[index].buffer == buffer) {
            entry = &encoder->pendingBuffers[index];
            break;
        }
    }
    if (entry == NULL) {
        BvkPendingBuffer* grown = bvk_grow(encoder->pendingBuffers, &encoder->pendingBufferCapacity, encoder->pendingBufferCount + 1, sizeof *encoder->pendingBuffers);
        if (grown == NULL) {
            encoder->exhausted = true;
            return;
        }
        encoder->pendingBuffers = grown;
        entry = &encoder->pendingBuffers[encoder->pendingBufferCount++];
        memset(entry, 0, sizeof *entry);
        entry->buffer = buffer;
    }
    if (writeAccess != 0) {
        entry->writeStages |= stages;
        entry->writeAccess |= writeAccess;
    }
    if (readAccess != 0) {
        entry->readStages |= stages;
        entry->readAccess |= readAccess;
    }
}

/* The first submission to touch an acquired swapchain image waits for it. */
static void bvk_note_surface(BvkEncoder* encoder, BtrcGpuSurface* surface) {
    if (!surface->waitPending) { return; }
    for (uint32_t index = 0; index < encoder->waitCount; index++) {
        if (encoder->waits[index] == surface) { return; }
    }
    BtrcGpuSurface** grown = bvk_grow(encoder->waits, &encoder->waitCapacity, encoder->waitCount + 1, sizeof *encoder->waits);
    if (grown == NULL) {
        encoder->exhausted = true;
        return;
    }
    encoder->waits = grown;
    encoder->waits[encoder->waitCount++] = surface;
}

/* Declares a use of a range of texture subresources by the command about to be
 * encoded. Uses of the same subresource and layout coalesce before `bvk_flush`. */
static void bvk_use_image(BvkEncoder* encoder, BtrcGpuTexture* texture, uint32_t mip, uint32_t mipCount, uint32_t layer, uint32_t layerCount, VkImageLayout layout, VkPipelineStageFlags stages, VkAccessFlags access) {
    if (texture->surface != NULL) { bvk_note_surface(encoder, texture->surface); }
    VkAccessFlags writeAccess = access & BVK_WRITE_ACCESS;
    VkAccessFlags readAccess = access & (VkAccessFlags)~BVK_WRITE_ACCESS;
    for (uint32_t level = mip; level < mip + mipCount && level < texture->mips; level++) {
        for (uint32_t slice = layer; slice < layer + layerCount && slice < texture->layers; slice++) {
            BvkPendingImage* entry = NULL;
            for (uint32_t index = 0; index < encoder->pendingImageCount; index++) {
                BvkPendingImage* candidate = &encoder->pendingImages[index];
                if (candidate->texture == texture && candidate->level == level && candidate->slice == slice && candidate->layout == layout) {
                    entry = candidate;
                    break;
                }
            }
            if (entry == NULL) {
                BvkPendingImage* grown = bvk_grow(encoder->pendingImages, &encoder->pendingImageCapacity, encoder->pendingImageCount + 1, sizeof *encoder->pendingImages);
                if (grown == NULL) {
                    encoder->exhausted = true;
                    return;
                }
                encoder->pendingImages = grown;
                entry = &encoder->pendingImages[encoder->pendingImageCount++];
                memset(entry, 0, sizeof *entry);
                entry->texture = texture;
                entry->level = level;
                entry->slice = slice;
                entry->layout = layout;
            }
            if (writeAccess != 0) {
                entry->writeStages |= stages;
                entry->writeAccess |= writeAccess;
            }
            if (readAccess != 0 || access == 0) {
                entry->readStages |= stages;
                entry->readAccess |= readAccess;
            }
        }
    }
}

static void bvk_flush_buffer(BvkEncoder* encoder, const BvkPendingBuffer* pending) {
    BtrcGpuBuffer* buffer = pending->buffer;
    BvkUse* use = &buffer->use;
    VkPipelineStageFlags nextStages = pending->writeStages | pending->readStages;
    VkAccessFlags nextAccess = pending->writeAccess | pending->readAccess;
    bool writes = pending->writeAccess != 0;

    if (use->waitStages == 0 && use->writeStages == 0) {
        if (writes) {
            use->writeStages = pending->writeStages;
            use->writeAccess = pending->writeAccess;
            use->waitStages = nextStages;
            use->visibleStages = 0;
            use->visibleAccess = 0;
        } else {
            use->waitStages = pending->readStages;
            use->visibleStages = pending->readStages;
            use->visibleAccess = pending->readAccess;
        }
        return;
    }

    if (!writes) {
        if (use->writeStages == 0) {
            use->waitStages |= pending->readStages;
            use->visibleStages |= pending->readStages;
            use->visibleAccess |= pending->readAccess;
            return;
        }
        bool covered = (use->visibleStages & pending->readStages) == pending->readStages
            && (use->visibleAccess & pending->readAccess) == pending->readAccess;
        if (covered) { return; }
        VkBufferMemoryBarrier* grown = bvk_grow(encoder->bufferBarriers, &encoder->bufferBarrierCapacity, encoder->bufferBarrierCount + 1, sizeof *encoder->bufferBarriers);
        if (grown == NULL) {
            encoder->exhausted = true;
            return;
        }
        encoder->bufferBarriers = grown;
        encoder->bufferBarriers[encoder->bufferBarrierCount++] = (VkBufferMemoryBarrier){
            .sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,
            .srcAccessMask = use->writeAccess,
            .dstAccessMask = pending->readAccess,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .buffer = buffer->buffer,
            .offset = 0,
            .size = VK_WHOLE_SIZE,
        };
        encoder->sourceStages |= use->writeStages;
        encoder->destinationStages |= pending->readStages;
        use->waitStages |= pending->readStages;
        use->visibleStages |= pending->readStages;
        use->visibleAccess |= pending->readAccess;
        return;
    }

    if (use->writeAccess != 0) {
        VkBufferMemoryBarrier* grown = bvk_grow(encoder->bufferBarriers, &encoder->bufferBarrierCapacity, encoder->bufferBarrierCount + 1, sizeof *encoder->bufferBarriers);
        if (grown == NULL) {
            encoder->exhausted = true;
            return;
        }
        encoder->bufferBarriers = grown;
        encoder->bufferBarriers[encoder->bufferBarrierCount++] = (VkBufferMemoryBarrier){
            .sType = VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,
            .srcAccessMask = use->writeAccess,
            .dstAccessMask = nextAccess,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .buffer = buffer->buffer,
            .offset = 0,
            .size = VK_WHOLE_SIZE,
        };
        encoder->sourceStages |= use->waitStages | use->writeStages;
        encoder->destinationStages |= nextStages;
    } else {
        /* Pure write-after-read: an execution dependency is sufficient. */
        encoder->sourceStages |= use->waitStages;
        encoder->destinationStages |= pending->writeStages;
    }
    use->writeStages = pending->writeStages;
    use->writeAccess = pending->writeAccess;
    use->waitStages = nextStages;
    use->visibleStages = 0;
    use->visibleAccess = 0;
}

static void bvk_flush_image(BvkEncoder* encoder, const BvkPendingImage* pending) {
    BtrcGpuTexture* texture = pending->texture;
    BvkImageUse* use = &texture->uses[pending->level * texture->layers + pending->slice];
    VkPipelineStageFlags nextStages = pending->writeStages | pending->readStages;
    VkAccessFlags nextAccess = pending->writeAccess | pending->readAccess;
    bool writes = pending->writeAccess != 0;
    /* An imported DMA-BUF's first use takes it over from its producer,
     * which makes the producer's writes visible; the barrier is needed even
     * where the layout stays. */
    bool acquire = texture->foreignOwned;
    bool layoutChanged = use->layout != pending->layout || acquire;

    if (!layoutChanged && !writes) {
        if (use->syncStages == 0) {
            use->waitStages |= pending->readStages;
            use->visibleStages |= pending->readStages;
            use->visibleAccess |= pending->readAccess;
            return;
        }
        bool covered = pending->readAccess != 0
            && (use->visibleStages & pending->readStages) == pending->readStages
            && (use->visibleAccess & pending->readAccess) == pending->readAccess;
        if (covered) { return; }
        VkImageMemoryBarrier* grown = bvk_grow(encoder->imageBarriers, &encoder->imageBarrierCapacity, encoder->imageBarrierCount + 1, sizeof *encoder->imageBarriers);
        if (grown == NULL) {
            encoder->exhausted = true;
            return;
        }
        encoder->imageBarriers = grown;
        encoder->imageBarriers[encoder->imageBarrierCount++] = (VkImageMemoryBarrier){
            .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
            .srcAccessMask = use->writeAccess,
            .dstAccessMask = pending->readAccess,
            .oldLayout = use->layout,
            .newLayout = pending->layout,
            .srcQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED,
            .image = texture->image,
            .subresourceRange = {texture->aspect, pending->level, 1, pending->slice, 1},
        };
        encoder->sourceStages |= use->syncStages;
        encoder->destinationStages |= pending->readStages;
        use->waitStages |= pending->readStages;
        use->visibleStages |= pending->readStages;
        use->visibleAccess |= pending->readAccess;
        return;
    }

    VkImageMemoryBarrier* grown = bvk_grow(encoder->imageBarriers, &encoder->imageBarrierCapacity, encoder->imageBarrierCount + 1, sizeof *encoder->imageBarriers);
    if (grown == NULL) {
        encoder->exhausted = true;
        return;
    }
    encoder->imageBarriers = grown;
    VkPipelineStageFlags srcStages = use->waitStages | use->syncStages;
    if (srcStages == 0) { srcStages = VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT; }
    encoder->imageBarriers[encoder->imageBarrierCount++] = (VkImageMemoryBarrier){
        .sType = VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,
        .srcAccessMask = use->writeAccess,
        .dstAccessMask = nextAccess,
        .oldLayout = use->layout,
        .newLayout = pending->layout,
        .srcQueueFamilyIndex = acquire ? VK_QUEUE_FAMILY_FOREIGN_EXT : VK_QUEUE_FAMILY_IGNORED,
        .dstQueueFamilyIndex = acquire ? texture->device->queueFamily : VK_QUEUE_FAMILY_IGNORED,
        .image = texture->image,
        .subresourceRange = {texture->aspect, pending->level, 1, pending->slice, 1},
    };
    encoder->sourceStages |= srcStages;
    encoder->destinationStages |= nextStages;
    texture->foreignOwned = false;
    use->layout = pending->layout;
    if (writes) {
        use->syncStages = pending->writeStages;
        use->writeAccess = pending->writeAccess;
        use->waitStages = nextStages;
        use->visibleStages = 0;
        use->visibleAccess = 0;
    } else {
        /* Read-only layout transition (or present): later reads in other stages
         * chain after `nextStages` to wait for the layout transition and gain
         * visibility of its writes. */
        use->syncStages = nextStages;
        use->writeAccess = 0;
        use->waitStages = nextStages;
        use->visibleStages = pending->readAccess != 0 ? pending->readStages : 0;
        use->visibleAccess = pending->readAccess;
    }
}

/* Resolves the command's gathered uses against prior committed state and puts
 * the resulting pipeline barrier before the command about to be encoded. */
static void bvk_flush(BvkEncoder* encoder) {
    for (uint32_t index = 0; index < encoder->pendingBufferCount; index++) { bvk_flush_buffer(encoder, &encoder->pendingBuffers[index]); }
    for (uint32_t index = 0; index < encoder->pendingImageCount; index++) { bvk_flush_image(encoder, &encoder->pendingImages[index]); }
    encoder->pendingBufferCount = 0;
    encoder->pendingImageCount = 0;
    if (encoder->sourceStages == 0 && encoder->bufferBarrierCount == 0 && encoder->imageBarrierCount == 0) { return; }
    VkPipelineStageFlags source = encoder->sourceStages != 0 ? encoder->sourceStages : (VkPipelineStageFlags)VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT;
    encoder->device->vk.CmdPipelineBarrier(encoder->commands, source, encoder->destinationStages, 0, 0, NULL, encoder->bufferBarrierCount, encoder->bufferBarriers, encoder->imageBarrierCount, encoder->imageBarriers);
    encoder->bufferBarrierCount = 0;
    encoder->imageBarrierCount = 0;
    encoder->sourceStages = 0;
    encoder->destinationStages = 0;
}

static VkPipelineStageFlags bvk_pipeline_stage(uint32_t stage) {
    if (stage == BTRC_GPU_STAGE_VERTEX) { return VK_PIPELINE_STAGE_VERTEX_SHADER_BIT; }
    if (stage == BTRC_GPU_STAGE_PIXEL) { return VK_PIPELINE_STAGE_FRAGMENT_SHADER_BIT; }
    return VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT;
}

/* The resource an argument pack binds to one slot of one stage. */
static const BtrcGpuBoundResource* bvk_bound(const BvkBindings* bindings, uint32_t stage, uint32_t slot) {
    for (uint32_t index = 0; index < bindings->resourceCount; index++) {
        if (bindings->resources[index].slot == slot && bindings->resources[index].stage == stage) { return &bindings->resources[index]; }
    }
    return NULL;
}

/* Declares every use an argument pack's shaders make of its resources: the
 * access of each binding is the one its descriptor row states. */
static void bvk_use_bindings(BvkEncoder* encoder, const BvkBindings* bindings) {
    for (uint32_t index = 0; index < bindings->pipeline->stageCount; index++) {
        const BtrcGpuShaderDescriptor* shader = bindings->pipeline->shaders[index];
        VkPipelineStageFlags stages = bvk_pipeline_stage(shader->stage);
        for (uint32_t row = 0; row < shader->bindingCount; row++) {
            const BtrcGpuBindingDescriptor* binding = &shader->bindings[row];
            const BtrcGpuBoundResource* resource = bvk_bound(bindings, shader->stage, binding->slot);
            if (resource == NULL) { continue; }
            VkAccessFlags access = VK_ACCESS_SHADER_READ_BIT;
            if (binding->access == BTRC_GPU_ACCESS_WRITE) { access = VK_ACCESS_SHADER_WRITE_BIT; }
            if (binding->access == BTRC_GPU_ACCESS_READ_WRITE) { access = VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT; }
            if (binding->kind == BTRC_GPU_BINDING_BUFFER && resource->buffer != NULL) {
                bvk_use_buffer(encoder, resource->buffer, stages, access);
            } else if ((binding->kind == BTRC_GPU_BINDING_TEXTURE || binding->kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE) && resource->texture != NULL) {
                BtrcGpuTexture* texture = resource->texture;
                bvk_use_image(encoder, texture, 0, texture->mips, 0, texture->layers, VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL, stages, VK_ACCESS_SHADER_READ_BIT);
            } else if (binding->kind == BTRC_GPU_BINDING_STORAGE_TEXTURE && resource->texture != NULL) {
                BtrcGpuTexture* texture = resource->texture;
                bvk_use_image(encoder, texture, 0, texture->mips, 0, texture->layers, VK_IMAGE_LAYOUT_GENERAL, stages, access);
            }
        }
    }
}

/* Allocates a descriptor set from the batch's pools, taking another pool
 * from the device when the current one is full. */
static bool bvk_descriptor_set(BvkEncoder* encoder, VkDescriptorSetLayout layout, VkDescriptorSet* set, BtrcGpuError* error) {
    BtrcGpuBatch* batch = encoder->batch;
    BtrcGpuDevice* device = encoder->device;
    for (int attempt = 0; attempt < 2; attempt++) {
        if (batch->descriptorPoolCount > 0 && attempt == 0) {
            VkDescriptorSetAllocateInfo allocate = {
                .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
                .descriptorPool = batch->descriptorPools[batch->descriptorPoolCount - 1],
                .descriptorSetCount = 1,
                .pSetLayouts = &layout,
            };
            VkResult result = device->vk.AllocateDescriptorSets(device->device, &allocate, set);
            if (result == VK_SUCCESS) { return true; }
            if (result != VK_ERROR_OUT_OF_POOL_MEMORY && result != VK_ERROR_FRAGMENTED_POOL) { return bvk_check(device, result, "vkAllocateDescriptorSets", error); }
        }
        VkDescriptorPool* grown = bvk_grow(batch->descriptorPools, &batch->descriptorPoolCapacity, batch->descriptorPoolCount + 1, sizeof *batch->descriptorPools);
        if (grown == NULL) {
            bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory taking a descriptor pool");
            return false;
        }
        batch->descriptorPools = grown;
        VkDescriptorPool pool = VK_NULL_HANDLE;
        if (device->freeDescriptorPoolCount > 0) {
            pool = device->freeDescriptorPools[--device->freeDescriptorPoolCount];
        } else {
            const VkDescriptorPoolSize sizes[] = {
                {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, 4u * BVK_POOL_SETS},
                {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE, BVK_POOL_SETS},
                {VK_DESCRIPTOR_TYPE_STORAGE_IMAGE, BVK_POOL_SETS},
                {VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER, BVK_POOL_SETS},
                {VK_DESCRIPTOR_TYPE_SAMPLER, BVK_POOL_SETS},
            };
            VkDescriptorPoolCreateInfo create = {
                .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO,
                .maxSets = BVK_POOL_SETS,
                .poolSizeCount = sizeof sizes / sizeof sizes[0],
                .pPoolSizes = sizes,
            };
            if (!bvk_check(device, device->vk.CreateDescriptorPool(device->device, &create, NULL, &pool), "vkCreateDescriptorPool", error)) { return false; }
        }
        batch->descriptorPools[batch->descriptorPoolCount++] = pool;
        VkDescriptorSetAllocateInfo allocate = {
            .sType = VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
            .descriptorPool = pool,
            .descriptorSetCount = 1,
            .pSetLayouts = &layout,
        };
        return bvk_check(device, device->vk.AllocateDescriptorSets(device->device, &allocate, set), "vkAllocateDescriptorSets", error);
    }
    return false;
}

/* Binds an argument pack's pipeline and one descriptor set per stage that
 * has bindings: set s holds stage s. */
static bool bvk_bind(BvkEncoder* encoder, const BvkBindings* bindings, BtrcGpuError* error) {
    BtrcGpuDevice* device = encoder->device;
    BtrcGpuPipeline* pipeline = bindings->pipeline;
    VkPipeline handle = pipeline->pipeline;
    if (pipeline->bindPoint == VK_PIPELINE_BIND_POINT_GRAPHICS) {
        handle = bvk_render_variant(pipeline, encoder->resolveMask, error);
        if (handle == VK_NULL_HANDLE) { return false; }
    }
    device->vk.CmdBindPipeline(encoder->commands, pipeline->bindPoint, handle);
    for (uint32_t index = 0; index < pipeline->stageCount; index++) {
        const BtrcGpuShaderDescriptor* shader = pipeline->shaders[index];
        if (shader->bindingCount == 0) { continue; }
        VkDescriptorSet set = VK_NULL_HANDLE;
        if (!bvk_descriptor_set(encoder, pipeline->setLayouts[index], &set, error)) { return false; }
        VkWriteDescriptorSet writes[BTRC_GPU_MAX_BINDING_SLOTS];
        VkDescriptorBufferInfo buffers[BTRC_GPU_MAX_BINDING_SLOTS];
        VkDescriptorImageInfo images[BTRC_GPU_MAX_BINDING_SLOTS];
        uint32_t count = 0;
        for (uint32_t row = 0; row < shader->bindingCount && row < BTRC_GPU_MAX_BINDING_SLOTS; row++) {
            const BtrcGpuBindingDescriptor* binding = &shader->bindings[row];
            const BtrcGpuBoundResource* resource = bvk_bound(bindings, shader->stage, binding->slot);
            VkWriteDescriptorSet write = {
                .sType = VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,
                .dstSet = set,
                .dstBinding = binding->slot,
                .descriptorCount = 1,
                .descriptorType = bvk_descriptor_type(binding->kind),
            };
            if (binding->kind == BTRC_GPU_BINDING_UNIFORM_BLOCK) {
                if (bindings->uniformBuffer[index] == VK_NULL_HANDLE) { continue; }
                buffers[count] = (VkDescriptorBufferInfo){bindings->uniformBuffer[index], bindings->uniformOffset[index], shader->uniformSize};
                write.pBufferInfo = &buffers[count];
            } else if (resource == NULL) {
                continue;
            } else if (binding->kind == BTRC_GPU_BINDING_BUFFER) {
                VkDeviceSize range = resource->size != 0 ? resource->size : resource->buffer->size - resource->offset;
                buffers[count] = (VkDescriptorBufferInfo){resource->buffer->buffer, resource->offset, range};
                write.pBufferInfo = &buffers[count];
            } else if (binding->kind == BTRC_GPU_BINDING_SAMPLER) {
                images[count] = (VkDescriptorImageInfo){resource->sampler->sampler, VK_NULL_HANDLE, VK_IMAGE_LAYOUT_UNDEFINED};
                write.pImageInfo = &images[count];
            } else {
                VkSampler sampler = VK_NULL_HANDLE;
                if (binding->kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE) { sampler = resource->sampler != NULL ? resource->sampler->sampler : device->defaultSampler; }
                VkImageLayout layout = binding->kind == BTRC_GPU_BINDING_STORAGE_TEXTURE ? VK_IMAGE_LAYOUT_GENERAL : VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL;
                images[count] = (VkDescriptorImageInfo){sampler, resource->texture->view, layout};
                write.pImageInfo = &images[count];
            }
            writes[count++] = write;
        }
        device->vk.UpdateDescriptorSets(device->device, count, writes, 0, NULL);
        device->vk.CmdBindDescriptorSets(encoder->commands, pipeline->bindPoint, pipeline->layout, index, 1, &set, 0, NULL);
    }
    return true;
}

static bool bvk_volume(const BtrcGpuTexture* texture) { return texture->descriptor.dimension == BTRC_GPU_TEXTURE_3D; }

/* A region's `z` and `depth` are array layers, or slices of a 3D texture. */
static VkImageSubresourceLayers bvk_region_layers(const BtrcGpuTextureRegion* region, VkImageAspectFlags aspect) {
    bool volume = bvk_volume(region->texture);
    return (VkImageSubresourceLayers){aspect, region->mipLevel, volume ? 0u : region->z, volume ? 1u : region->depth};
}

static VkOffset3D bvk_region_offset(const BtrcGpuTextureRegion* region) { return (VkOffset3D){(int32_t)region->x, (int32_t)region->y, bvk_volume(region->texture) ? (int32_t)region->z : 0}; }

static VkExtent3D bvk_region_extent(const BtrcGpuTextureRegion* region) { return (VkExtent3D){region->width, region->height, bvk_volume(region->texture) ? region->depth : 1u}; }

static void bvk_use_region(BvkEncoder* encoder, const BtrcGpuTextureRegion* region, VkImageLayout layout, VkAccessFlags access) {
    bool volume = bvk_volume(region->texture);
    bvk_use_image(encoder, region->texture, region->mipLevel, 1, volume ? 0u : region->z, volume ? 1u : region->depth, layout, VK_PIPELINE_STAGE_TRANSFER_BIT, access);
}

static VkBufferImageCopy bvk_texel_copy(const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* region) {
    BtrcGpuTexture* texture = region->texture;
    uint32_t texel = bvk_format(texture->descriptor.format)->texelSize;
    /* Depth-stencil texels are copied through the depth aspect. */
    VkImageAspectFlags aspect = (texture->aspect & VK_IMAGE_ASPECT_DEPTH_BIT) != 0 ? VK_IMAGE_ASPECT_DEPTH_BIT : texture->aspect;
    return (VkBufferImageCopy){
        .bufferOffset = layout->offset,
        .bufferRowLength = texel != 0 ? layout->bytesPerRow / texel : 0,
        .bufferImageHeight = layout->rowsPerImage,
        .imageSubresource = bvk_region_layers(region, aspect),
        .imageOffset = bvk_region_offset(region),
        .imageExtent = bvk_region_extent(region),
    };
}

static uint32_t bvk_mip_extent(uint32_t extent, uint32_t level) {
    uint32_t reduced = extent >> level;
    return reduced > 0 ? reduced : 1u;
}

static void bvk_encode_mipmaps(BvkEncoder* encoder, BtrcGpuTexture* texture) {
    const BtrcGpuTextureDescriptor* descriptor = &texture->descriptor;
    uint32_t depth = bvk_volume(texture) ? descriptor->depthOrLayers : 1u;
    for (uint32_t level = 1; level < texture->mips; level++) {
        bvk_use_image(encoder, texture, level - 1, 1, 0, texture->layers, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_READ_BIT);
        bvk_use_image(encoder, texture, level, 1, 0, texture->layers, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
        bvk_flush(encoder);
        VkImageBlit blit = {
            .srcSubresource = {texture->aspect, level - 1, 0, texture->layers},
            .srcOffsets = {{0, 0, 0}, {(int32_t)bvk_mip_extent(descriptor->width, level - 1), (int32_t)bvk_mip_extent(descriptor->height, level - 1), (int32_t)bvk_mip_extent(depth, level - 1)}},
            .dstSubresource = {texture->aspect, level, 0, texture->layers},
            .dstOffsets = {{0, 0, 0}, {(int32_t)bvk_mip_extent(descriptor->width, level), (int32_t)bvk_mip_extent(descriptor->height, level), (int32_t)bvk_mip_extent(depth, level)}},
        };
        encoder->device->vk.CmdBlitImage(encoder->commands, texture->image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, texture->image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &blit, VK_FILTER_LINEAR);
    }
}

/* The layer of an attachment's view: a 3D texture's slice is a layer of its
 * 2D view, and its use record has one layer. */
static uint32_t bvk_attachment_layer(const BtrcGpuTexture* texture, uint32_t layer) { return bvk_volume(texture) ? 0u : layer; }

static void bvk_use_color(BvkEncoder* encoder, BtrcGpuTexture* texture, uint32_t layer, uint32_t mip) {
    const VkAccessFlags access = VK_ACCESS_COLOR_ATTACHMENT_READ_BIT | VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT;
    bvk_use_image(encoder, texture, mip, 1, bvk_attachment_layer(texture, layer), 1, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, access);
}

/* Begins the render pass that opens at command `position`. Every use the
 * pass makes (attachments, the resources of each draw, vertex, index and
 * indirect buffers) is declared and settled first: no barrier can be put
 * inside a pass. */
static bool bvk_encode_render_begin(BvkEncoder* encoder, uint32_t position, BtrcGpuError* error) {
    BtrcGpuBatch* batch = encoder->batch;
    BtrcGpuDevice* device = encoder->device;
    const BtrcGpuRenderPassDescriptor* descriptor = batch->commands[position].u.pass;
    const BtrcGpuDepthStencilAttachment* depth = &descriptor->depthStencil;

    BvkPassKey key;
    memset(&key, 0, sizeof key);
    key.colorCount = descriptor->colorCount;
    key.samples = 1;
    VkImageView views[2 * BTRC_GPU_MAX_COLOR_TARGETS + 1];
    VkClearValue clears[2 * BTRC_GPU_MAX_COLOR_TARGETS + 1];
    memset(clears, 0, sizeof clears);
    uint32_t count = 0;
    uint32_t width = 0;
    uint32_t height = 0;
    uint32_t resolveMask = 0;
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        BtrcGpuTexture* texture = color->texture;
        const BvkFormat* format = bvk_format(texture->descriptor.format);
        key.colors[index] = texture->format;
        key.colorLoad[index] = (uint8_t)color->load;
        key.colorStore[index] = (uint8_t)color->store;
        key.resolve[index] = color->resolve != NULL ? 1 : 0;
        if (color->resolve != NULL) { resolveMask |= 1u << index; }
        key.samples = texture->descriptor.sampleCount;
        width = bvk_mip_extent(texture->descriptor.width, color->mipLevel);
        height = bvk_mip_extent(texture->descriptor.height, color->mipLevel);
        bvk_use_color(encoder, texture, color->layer, color->mipLevel);
        views[count] = bvk_texture_view(texture, color->layer, color->mipLevel, error);
        if (views[count] == VK_NULL_HANDLE) { return false; }
        for (uint32_t channel = 0; channel < 4; channel++) {
            if (format->numeric == 1) {
                clears[count].color.uint32[channel] = (uint32_t)color->clear[channel];
            } else if (format->numeric == 2) {
                clears[count].color.int32[channel] = (int32_t)color->clear[channel];
            } else {
                clears[count].color.float32[channel] = color->clear[channel];
            }
        }
        count++;
    }
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        if (color->resolve == NULL) { continue; }
        /* The resolve target takes the attachment's layer and level where it has them. */
        uint32_t layer = color->layer < color->resolve->descriptor.depthOrLayers ? color->layer : 0u;
        uint32_t mip = color->mipLevel < color->resolve->mips ? color->mipLevel : 0u;
        bvk_use_color(encoder, color->resolve, layer, mip);
        views[count] = bvk_texture_view(color->resolve, layer, mip, error);
        if (views[count] == VK_NULL_HANDLE) { return false; }
        count++;
    }
    if (depth->texture != NULL) {
        BtrcGpuTexture* texture = depth->texture;
        key.depth = texture->format;
        key.depthLoad = (uint8_t)depth->depthLoad;
        key.depthStore = (uint8_t)depth->depthStore;
        key.stencilLoad = (uint8_t)depth->stencilLoad;
        key.stencilStore = (uint8_t)depth->stencilStore;
        key.samples = texture->descriptor.sampleCount;
        if (width == 0) {
            width = texture->descriptor.width;
            height = texture->descriptor.height;
        }
        const VkPipelineStageFlags stages = VK_PIPELINE_STAGE_EARLY_FRAGMENT_TESTS_BIT | VK_PIPELINE_STAGE_LATE_FRAGMENT_TESTS_BIT;
        const VkAccessFlags access = VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_READ_BIT | VK_ACCESS_DEPTH_STENCIL_ATTACHMENT_WRITE_BIT;
        bvk_use_image(encoder, texture, 0, 1, 0, 1, VK_IMAGE_LAYOUT_DEPTH_STENCIL_ATTACHMENT_OPTIMAL, stages, access);
        views[count] = bvk_texture_view(texture, 0, 0, error);
        if (views[count] == VK_NULL_HANDLE) { return false; }
        clears[count].depthStencil.depth = depth->clearDepth;
        clears[count].depthStencil.stencil = depth->clearStencil;
        count++;
    }

    for (uint32_t index = position + 1; index < batch->commandCount && batch->commands[index].kind != BVK_RENDER_END; index++) {
        const BvkCommand* command = &batch->commands[index];
        if (command->kind == BVK_DRAW) {
            bvk_use_bindings(encoder, &command->u.draw.bindings);
            if (command->u.draw.indirect != NULL) { bvk_use_buffer(encoder, command->u.draw.indirect, VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT, VK_ACCESS_INDIRECT_COMMAND_READ_BIT); }
        } else if (command->kind == BVK_SET_VERTEX_BUFFER && command->u.inputBuffer.buffer != NULL) {
            bvk_use_buffer(encoder, command->u.inputBuffer.buffer, VK_PIPELINE_STAGE_VERTEX_INPUT_BIT, VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT);
        } else if (command->kind == BVK_SET_INDEX_BUFFER && command->u.inputBuffer.buffer != NULL) {
            bvk_use_buffer(encoder, command->u.inputBuffer.buffer, VK_PIPELINE_STAGE_VERTEX_INPUT_BIT, VK_ACCESS_INDEX_READ_BIT);
        }
    }
    bvk_flush(encoder);

    VkRenderPass pass = bvk_render_pass(device, &key, error);
    if (pass == VK_NULL_HANDLE) { return false; }
    VkFramebuffer* grown = bvk_grow(batch->framebuffers, &batch->framebufferCapacity, batch->framebufferCount + 1, sizeof *batch->framebuffers);
    if (grown == NULL) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory creating a framebuffer");
        return false;
    }
    batch->framebuffers = grown;
    VkFramebufferCreateInfo create = {
        .sType = VK_STRUCTURE_TYPE_FRAMEBUFFER_CREATE_INFO,
        .renderPass = pass,
        .attachmentCount = count,
        .pAttachments = views,
        .width = width,
        .height = height,
        .layers = 1,
    };
    VkFramebuffer framebuffer = VK_NULL_HANDLE;
    if (!bvk_check(device, device->vk.CreateFramebuffer(device->device, &create, NULL, &framebuffer), "vkCreateFramebuffer", error)) { return false; }
    batch->framebuffers[batch->framebufferCount++] = framebuffer;
    VkRenderPassBeginInfo begin = {
        .sType = VK_STRUCTURE_TYPE_RENDER_PASS_BEGIN_INFO,
        .renderPass = pass,
        .framebuffer = framebuffer,
        .renderArea = {{0, 0}, {width, height}},
        .clearValueCount = count,
        .pClearValues = clears,
    };
    device->vk.CmdBeginRenderPass(encoder->commands, &begin, VK_SUBPASS_CONTENTS_INLINE);
    /* Draw state starts fresh: the viewport and scissor cover the target. */
    VkViewport viewport = {0.0f, 0.0f, (float)width, (float)height, 0.0f, 1.0f};
    VkRect2D scissor = {{0, 0}, {width, height}};
    device->vk.CmdSetViewport(encoder->commands, 0, 1, &viewport);
    device->vk.CmdSetScissor(encoder->commands, 0, 1, &scissor);
    device->vk.CmdSetStencilReference(encoder->commands, VK_STENCIL_FACE_FRONT_AND_BACK, 0);
    encoder->width = width;
    encoder->height = height;
    encoder->resolveMask = resolveMask;
    return true;
}

static bool bvk_encode_draw(BvkEncoder* encoder, const BvkCommand* command, BtrcGpuError* error) {
    BtrcGpuDevice* device = encoder->device;
    if (!bvk_bind(encoder, &command->u.draw.bindings, error)) { return false; }
    if (command->u.draw.indirect == NULL) {
        if (command->u.draw.indexed) {
            device->vk.CmdDrawIndexed(encoder->commands, command->u.draw.count, command->u.draw.instances, command->u.draw.first, command->u.draw.baseVertex, command->u.draw.firstInstance);
        } else {
            device->vk.CmdDraw(encoder->commands, command->u.draw.count, command->u.draw.instances, command->u.draw.first, command->u.draw.firstInstance);
        }
        return true;
    }
    /* Without multiDrawIndirect each draw of the buffer is its own command. */
    VkBuffer indirect = command->u.draw.indirect->buffer;
    uint32_t calls = device->multiDrawIndirect ? 1u : command->u.draw.drawCount;
    uint32_t each = device->multiDrawIndirect ? command->u.draw.drawCount : 1u;
    for (uint32_t call = 0; call < calls; call++) {
        VkDeviceSize offset = command->u.draw.offset + (VkDeviceSize)call * command->u.draw.stride;
        if (command->u.draw.indexed) {
            device->vk.CmdDrawIndexedIndirect(encoder->commands, indirect, offset, each, command->u.draw.stride);
        } else {
            device->vk.CmdDrawIndirect(encoder->commands, indirect, offset, each, command->u.draw.stride);
        }
    }
    return true;
}

static bool bvk_encode_command(BvkEncoder* encoder, uint32_t position, BtrcGpuError* error) {
    BtrcGpuDevice* device = encoder->device;
    const BvkCommand* command = &encoder->batch->commands[position];
    switch (command->kind) {
        case BVK_DISPATCH: {
            bvk_use_bindings(encoder, &command->u.dispatch.bindings);
            if (command->u.dispatch.indirect != NULL) { bvk_use_buffer(encoder, command->u.dispatch.indirect, VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT, VK_ACCESS_INDIRECT_COMMAND_READ_BIT); }
            bvk_flush(encoder);
            if (!bvk_bind(encoder, &command->u.dispatch.bindings, error)) { return false; }
            if (command->u.dispatch.indirect != NULL) {
                device->vk.CmdDispatchIndirect(encoder->commands, command->u.dispatch.indirect->buffer, command->u.dispatch.offset);
            } else {
                device->vk.CmdDispatch(encoder->commands, command->u.dispatch.x, command->u.dispatch.y, command->u.dispatch.z);
            }
            return true;
        }
        case BVK_COPY_BUFFER: {
            bvk_use_buffer(encoder, command->u.copyBuffer.source, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_READ_BIT);
            bvk_use_buffer(encoder, command->u.copyBuffer.destination, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
            bvk_flush(encoder);
            VkBufferCopy region = {command->u.copyBuffer.sourceOffset, command->u.copyBuffer.destinationOffset, command->u.copyBuffer.size};
            device->vk.CmdCopyBuffer(encoder->commands, command->u.copyBuffer.source->buffer, command->u.copyBuffer.destination->buffer, 1, &region);
            return true;
        }
        case BVK_COPY_TEXTURE: {
            const BtrcGpuTextureRegion* source = &command->u.copyTexture.source;
            const BtrcGpuTextureRegion* destination = &command->u.copyTexture.destination;
            bvk_use_region(encoder, source, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_ACCESS_TRANSFER_READ_BIT);
            bvk_use_region(encoder, destination, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_ACCESS_TRANSFER_WRITE_BIT);
            bvk_flush(encoder);
            VkImageCopy region = {
                .srcSubresource = bvk_region_layers(source, source->texture->aspect),
                .srcOffset = bvk_region_offset(source),
                .dstSubresource = bvk_region_layers(destination, destination->texture->aspect),
                .dstOffset = bvk_region_offset(destination),
                .extent = bvk_region_extent(source),
            };
            device->vk.CmdCopyImage(encoder->commands, source->texture->image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, destination->texture->image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &region);
            return true;
        }
        case BVK_COPY_BUFFER_TO_TEXTURE: {
            const BtrcGpuTextureRegion* region = &command->u.copyTexels.region;
            bvk_use_buffer(encoder, command->u.copyTexels.buffer, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_READ_BIT);
            bvk_use_region(encoder, region, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, VK_ACCESS_TRANSFER_WRITE_BIT);
            bvk_flush(encoder);
            VkBufferImageCopy copy = bvk_texel_copy(&command->u.copyTexels.layout, region);
            device->vk.CmdCopyBufferToImage(encoder->commands, command->u.copyTexels.buffer->buffer, region->texture->image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &copy);
            return true;
        }
        case BVK_COPY_TEXTURE_TO_BUFFER: {
            const BtrcGpuTextureRegion* region = &command->u.copyTexels.region;
            bvk_use_region(encoder, region, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, VK_ACCESS_TRANSFER_READ_BIT);
            bvk_use_buffer(encoder, command->u.copyTexels.buffer, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
            bvk_flush(encoder);
            VkBufferImageCopy copy = bvk_texel_copy(&command->u.copyTexels.layout, region);
            device->vk.CmdCopyImageToBuffer(encoder->commands, region->texture->image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, command->u.copyTexels.buffer->buffer, 1, &copy);
            return true;
        }
        case BVK_GENERATE_MIPMAPS:
            bvk_encode_mipmaps(encoder, command->u.mipmaps);
            return true;
        case BVK_RENDER_BEGIN:
            return bvk_encode_render_begin(encoder, position, error);
        case BVK_RENDER_END:
            device->vk.CmdEndRenderPass(encoder->commands);
            return true;
        case BVK_SET_VIEWPORT: {
            /* A positive height: the emitter already turned clip-space y. */
            VkViewport viewport = {command->u.viewport.x, command->u.viewport.y, command->u.viewport.width, command->u.viewport.height, command->u.viewport.minDepth, command->u.viewport.maxDepth};
            device->vk.CmdSetViewport(encoder->commands, 0, 1, &viewport);
            return true;
        }
        case BVK_SET_SCISSOR: {
            VkRect2D scissor = {{(int32_t)command->u.scissor.x, (int32_t)command->u.scissor.y}, {command->u.scissor.width, command->u.scissor.height}};
            device->vk.CmdSetScissor(encoder->commands, 0, 1, &scissor);
            return true;
        }
        case BVK_SET_STENCIL_REFERENCE:
            device->vk.CmdSetStencilReference(encoder->commands, VK_STENCIL_FACE_FRONT_AND_BACK, command->u.stencilReference);
            return true;
        case BVK_SET_VERTEX_BUFFER: {
            VkDeviceSize offset = command->u.inputBuffer.offset;
            device->vk.CmdBindVertexBuffers(encoder->commands, command->u.inputBuffer.index, 1, &command->u.inputBuffer.buffer->buffer, &offset);
            return true;
        }
        case BVK_SET_INDEX_BUFFER: {
            VkIndexType type = command->u.inputBuffer.format == BTRC_GPU_INDEX_UINT16 ? VK_INDEX_TYPE_UINT16 : VK_INDEX_TYPE_UINT32;
            device->vk.CmdBindIndexBuffer(encoder->commands, command->u.inputBuffer.buffer->buffer, command->u.inputBuffer.offset, type);
            return true;
        }
        case BVK_DRAW:
            return bvk_encode_draw(encoder, command, error);
        case BVK_PRESENT: {
            BtrcGpuSurface* surface = command->u.surface;
            BtrcGpuTexture* texture = surface->images[surface->current];
            bvk_use_image(encoder, texture, 0, 1, 0, 1, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, 0);
            bvk_flush(encoder);
            BtrcGpuSurface** grown = bvk_grow(encoder->presents, &encoder->presentCapacity, encoder->presentCount + 1, sizeof *encoder->presents);
            if (grown == NULL) {
                encoder->exhausted = true;
                bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory tracking present surfaces");
                return false;
            }
            encoder->presents = grown;
            encoder->presents[encoder->presentCount++] = surface;
            return true;
        }
        default:
            bvk_fail(error, BTRC_GPU_INTERNAL, "Vulkan: a batch holds an unknown command");
            return false;
    }
}

/* Copies the host's changes to every mirrored SHARED buffer the batch
 * references to the device, before the batch's own commands. */
static void bvk_encode_uploads(BvkEncoder* encoder) {
    BtrcGpuBatch* batch = encoder->batch;
    uint64_t encoding = ++encoder->device->encodings;
    for (uint32_t index = 0; index < batch->objectCount; index++) {
        if (batch->objects[index]->kind != BVK_KIND_BUFFER) { continue; }
        BtrcGpuBuffer* buffer = (BtrcGpuBuffer*)batch->objects[index];
        if (buffer->mirror == VK_NULL_HANDLE || buffer->visited == encoding) { continue; }
        buffer->visited = encoding;
        if (buffer->dirtyEnd <= buffer->dirtyBegin) { continue; }
        bvk_use_buffer(encoder, buffer, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_WRITE_BIT);
        bvk_flush(encoder);
        VkBufferCopy region = {buffer->dirtyBegin, buffer->dirtyBegin, buffer->dirtyEnd - buffer->dirtyBegin};
        encoder->device->vk.CmdCopyBuffer(encoder->commands, buffer->mirror, buffer->buffer, 1, &region);
        buffer->dirtyBegin = 0;
        buffer->dirtyEnd = 0;
    }
    /* The upload itself is not a write the host needs back. */
    for (uint32_t index = 0; index < encoder->writtenCount; index++) { encoder->written[index]->written = false; }
    encoder->writtenCount = 0;
}

/* Copies every mirrored SHARED buffer the batch wrote back to its mirror,
 * after the batch's own commands. */
static void bvk_encode_readbacks(BvkEncoder* encoder) {
    for (uint32_t index = 0; index < encoder->writtenCount; index++) {
        BtrcGpuBuffer* buffer = encoder->written[index];
        buffer->written = false;
        bvk_use_buffer(encoder, buffer, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_ACCESS_TRANSFER_READ_BIT);
        bvk_flush(encoder);
        VkBufferCopy region = {0, 0, buffer->size};
        encoder->device->vk.CmdCopyBuffer(encoder->commands, buffer->buffer, buffer->mirror, 1, &region);
    }
    encoder->writtenCount = 0;
}

/* Takes a command pool for the batch and begins its one command buffer. */
static bool bvk_begin_commands(BvkEncoder* encoder, BtrcGpuError* error) {
    BtrcGpuBatch* batch = encoder->batch;
    BtrcGpuDevice* device = encoder->device;
    if (device->freeCommandPoolCount > 0) {
        batch->commandPool = device->freeCommandPools[--device->freeCommandPoolCount];
    } else {
        VkCommandPoolCreateInfo create = {
            .sType = VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,
            .flags = VK_COMMAND_POOL_CREATE_TRANSIENT_BIT,
            .queueFamilyIndex = device->queueFamily,
        };
        if (!bvk_check(device, device->vk.CreateCommandPool(device->device, &create, NULL, &batch->commandPool), "vkCreateCommandPool", error)) { return false; }
    }
    VkCommandBufferAllocateInfo allocate = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,
        .commandPool = batch->commandPool,
        .level = VK_COMMAND_BUFFER_LEVEL_PRIMARY,
        .commandBufferCount = 1,
    };
    VkCommandBufferBeginInfo begin = {
        .sType = VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,
        .flags = VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT,
    };
    return bvk_check(device, device->vk.AllocateCommandBuffers(device->device, &allocate, &encoder->commands), "vkAllocateCommandBuffers", error)
        && bvk_check(device, device->vk.BeginCommandBuffer(encoder->commands, &begin), "vkBeginCommandBuffer", error);
}

static bool bvk_encode(BvkEncoder* encoder, BtrcGpuError* error) {
    if (!bvk_begin_commands(encoder, error)) { return false; }
    bvk_encode_uploads(encoder);
    for (uint32_t position = 0; position < encoder->batch->commandCount; position++) {
        if (!bvk_encode_command(encoder, position, error)) { return false; }
    }
    bvk_encode_readbacks(encoder);
    /* Device writes reach host-visible memory (READBACK and SHARED buffers,
     * mirrors) only through a barrier to the host stage; waiting for the
     * timeline does not make them available by itself. */
    VkMemoryBarrier host = {
        .sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
        .srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT,
        .dstAccessMask = VK_ACCESS_HOST_READ_BIT,
    };
    encoder->device->vk.CmdPipelineBarrier(encoder->commands, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 1, &host, 0, NULL, 0, NULL);
    if (encoder->exhausted) {
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory encoding a batch");
        return false;
    }
    return bvk_check(encoder->device, encoder->device->vk.EndCommandBuffer(encoder->commands), "vkEndCommandBuffer", error);
}

/* ------------------------------------------------------------------ */
/* Submission and fences                                               */
/* ------------------------------------------------------------------ */

static BtrcGpuFence* bvk_batch_submit(BtrcGpuBatch* batch, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    bvk_collect(device);
    BtrcGpuFence* fence = calloc(1, sizeof *fence);
    if (fence == NULL || batch->exhausted) {
        free(fence);
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory submitting a batch");
        bvk_batch_retire(batch);
        return NULL;
    }
    BvkEncoder encoder;
    memset(&encoder, 0, sizeof encoder);
    encoder.batch = batch;
    encoder.device = device;
    bool encoded = bvk_encode(&encoder, error);
    free(encoder.pendingBuffers);
    free(encoder.pendingImages);
    free(encoder.bufferBarriers);
    free(encoder.imageBarriers);
    free(encoder.written);
    if (!encoded) {
        free(encoder.waits);
        free(encoder.presents);
        free(fence);
        bvk_batch_retire(batch);
        return NULL;
    }

    uint64_t value = atomic_load(&device->submitted) + 1;
    VkSemaphore inlineWaits[BVK_INLINE_SURFACES];
    VkPipelineStageFlags inlineWaitStages[BVK_INLINE_SURFACES];
    uint64_t inlineWaitValues[BVK_INLINE_SURFACES];
    VkSemaphore inlineSignals[BVK_INLINE_SURFACES + 1];
    uint64_t inlineSignalValues[BVK_INLINE_SURFACES + 1];

    VkSemaphore* waits = inlineWaits;
    VkPipelineStageFlags* waitStages = inlineWaitStages;
    uint64_t* waitValues = inlineWaitValues;
    VkSemaphore* signals = inlineSignals;
    uint64_t* signalValues = inlineSignalValues;
    uint32_t totalSignals = encoder.presentCount + (device->hasTimeline ? 1u : 0u);
    if (encoder.waitCount > BVK_INLINE_SURFACES) {
        waits = (VkSemaphore*)calloc(encoder.waitCount, sizeof *waits);
        waitStages = (VkPipelineStageFlags*)calloc(encoder.waitCount, sizeof *waitStages);
        waitValues = (uint64_t*)calloc(encoder.waitCount, sizeof *waitValues);
    }
    if (totalSignals > BVK_INLINE_SURFACES + 1u) {
        signals = (VkSemaphore*)calloc(totalSignals, sizeof *signals);
        signalValues = (uint64_t*)calloc(totalSignals, sizeof *signalValues);
    }
    if (waits == NULL || waitStages == NULL || waitValues == NULL || signals == NULL || signalValues == NULL) {
        if (waits != inlineWaits) { free(waits); }
        if (waitStages != inlineWaitStages) { free(waitStages); }
        if (waitValues != inlineWaitValues) { free(waitValues); }
        if (signals != inlineSignals) { free(signals); }
        if (signalValues != inlineSignalValues) { free(signalValues); }
        free(encoder.waits);
        free(encoder.presents);
        free(fence);
        bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory allocating submission semaphores");
        bvk_batch_retire(batch);
        return NULL;
    }
    for (uint32_t index = 0; index < encoder.waitCount; index++) {
        waits[index] = encoder.waits[index]->acquired;
        waitStages[index] = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
        waitValues[index] = 0;
    }
    BvkSync* sync = NULL;
    VkFence submitFence = VK_NULL_HANDLE;
    uint32_t signalCount = 0;
    if (device->hasTimeline) {
        signals[0] = device->timeline;
        signalValues[0] = value;
        signalCount = 1;
    } else {
        sync = calloc(1, sizeof *sync);
        if (sync == NULL) {
            if (waits != inlineWaits) { free(waits); }
            if (waitStages != inlineWaitStages) { free(waitStages); }
            if (waitValues != inlineWaitValues) { free(waitValues); }
            if (signals != inlineSignals) { free(signals); }
            if (signalValues != inlineSignalValues) { free(signalValues); }
            free(encoder.waits);
            free(encoder.presents);
            free(fence);
            bvk_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Vulkan: out of memory allocating a submission fence");
            bvk_batch_retire(batch);
            return NULL;
        }
        atomic_init(&sync->refs, 1u);
        sync->value = value;
        VkFenceCreateInfo fenceCreate = {.sType = VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
        if (!bvk_check(device, device->vk.CreateFence(device->device, &fenceCreate, NULL, &sync->fence), "vkCreateFence", error)) {
            bvk_sync_release(device, sync);
            if (waits != inlineWaits) { free(waits); }
            if (waitStages != inlineWaitStages) { free(waitStages); }
            if (waitValues != inlineWaitValues) { free(waitValues); }
            if (signals != inlineSignals) { free(signals); }
            if (signalValues != inlineSignalValues) { free(signalValues); }
            free(encoder.waits);
            free(encoder.presents);
            free(fence);
            bvk_batch_retire(batch);
            return NULL;
        }
        submitFence = sync->fence;
    }
    for (uint32_t index = 0; index < encoder.presentCount; index++) {
        signals[signalCount] = encoder.presents[index]->rendered;
        signalValues[signalCount] = 0;
        signalCount++;
    }
    VkTimelineSemaphoreSubmitInfo timeline = {
        .sType = VK_STRUCTURE_TYPE_TIMELINE_SEMAPHORE_SUBMIT_INFO,
        .waitSemaphoreValueCount = encoder.waitCount,
        .pWaitSemaphoreValues = waitValues,
        .signalSemaphoreValueCount = signalCount,
        .pSignalSemaphoreValues = signalValues,
    };
    VkSubmitInfo submit = {
        .sType = VK_STRUCTURE_TYPE_SUBMIT_INFO,
        .pNext = device->hasTimeline ? &timeline : NULL,
        .waitSemaphoreCount = encoder.waitCount,
        .pWaitSemaphores = waits,
        .pWaitDstStageMask = waitStages,
        .commandBufferCount = 1,
        .pCommandBuffers = &encoder.commands,
        .signalSemaphoreCount = signalCount,
        .pSignalSemaphores = signals,
    };
    bool telemetryActive = btrcGpuTelemetryIsActive();
    uint64_t submitNs = telemetryActive ? bvk_now_ns() : 0ull;
    bool submitted = bvk_check(device, device->vk.QueueSubmit(device->queue, 1, &submit, submitFence), "vkQueueSubmit", error);
    if (waits != inlineWaits) { free(waits); }
    if (waitStages != inlineWaitStages) { free(waitStages); }
    if (waitValues != inlineWaitValues) { free(waitValues); }
    if (signals != inlineSignals) { free(signals); }
    if (signalValues != inlineSignalValues) { free(signalValues); }
    if (!submitted) {
        if (telemetryActive) {
            uint64_t nowNs = bvk_now_ns();
            uint64_t elapsedNs = nowNs >= submitNs ? (nowNs - submitNs) : 0ull;
            btrcGpuTelemetryEmitExecution(elapsedNs, true);
        }
        bvk_sync_release(device, sync);
        free(encoder.waits);
        free(encoder.presents);
        free(fence);
        bvk_batch_retire(batch);
        return NULL;
    }
    BvkExecRecord* execRecord = telemetryActive ? bvk_exec_record_create(submitNs) : NULL;
    if (sync != NULL) {
        bvk_fence_lock(device);
        BvkSync* previous = device->lastSync;
        device->lastSync = bvk_sync_retain(sync);
        bvk_fence_unlock(device);
        bvk_sync_release(device, previous);
    }
    atomic_store(&device->submitted, value);
    for (uint32_t index = 0; index < encoder.waitCount; index++) {
        BtrcGpuSurface* surface = encoder.waits[index];
        surface->waitPending = false;
        if (surface->acquireValues != NULL && surface->acquiredSlot < surface->semaphoreCount) {
            surface->acquireValues[surface->acquiredSlot] = value;
        }
    }
    for (uint32_t index = 0; index < encoder.presentCount; index++) {
        BtrcGpuSurface* surface = encoder.presents[index];
        VkPresentInfoKHR present = {
            .sType = VK_STRUCTURE_TYPE_PRESENT_INFO_KHR,
            .waitSemaphoreCount = 1,
            .pWaitSemaphores = &surface->rendered,
            .swapchainCount = 1,
            .pSwapchains = &surface->swapchain,
            .pImageIndices = &surface->current,
        };
        VkResult result = device->vk.QueuePresentKHR(device->queue, &present);
        /* The frame is gone either way; the next acquire reports the reason. */
        if (result == VK_SUBOPTIMAL_KHR || result == VK_ERROR_OUT_OF_DATE_KHR || result == VK_ERROR_SURFACE_LOST_KHR) {
            surface->outdated = true;
        }
        if (result == VK_ERROR_DEVICE_LOST) { atomic_store(&device->lost, true); }
        if (result == VK_SUCCESS || result == VK_SUBOPTIMAL_KHR) {
            if (btrcGpuTelemetryIsActive()) {
                uint64_t presentNs = bvk_now_ns();
                uint64_t prevNs = surface->lastPresentNs;
                uint64_t intervalNs = (prevNs != 0ull && presentNs >= prevNs) ? (presentNs - prevNs) : 0ull;
                surface->lastPresentNs = presentNs;
                btrcGpuTelemetryEmitPresent(presentNs, intervalNs);
            } else {
                surface->lastPresentNs = 0ull;
            }
        } else if (result != VK_ERROR_OUT_OF_DATE_KHR) {
            /* Out of date after a resize is not an error: the next acquire
             * counts the retry and the caller recreates the swapchain. */
            btrcGpuTelemetryEmitError((int32_t)bvk_status(result));
        }
        surface->holding = false;
    }
    free(encoder.waits);
    free(encoder.presents);
    batch->value = value;
    batch->sync = bvk_sync_retain(sync);
    batch->execRecord = execRecord;
    batch->submittedToQueue = true;
    batch->next = NULL;
    if (device->pendingTail != NULL) {
        device->pendingTail->next = batch;
    } else {
        device->pendingHead = batch;
    }
    device->pendingTail = batch;
    fence->device = device;
    fence->value = value;
    fence->sync = sync;
    fence->execRecord = execRecord;
    return fence;
}

static BtrcGpuFenceState bvk_fence_state(BtrcGpuFence* fence) {
    BtrcGpuDevice* device = fence->device;
    if (atomic_load(&device->lost)) {
        bvk_exec_record_complete(fence->execRecord, true);
        return BTRC_GPU_FENCE_FAILED;
    }
    if (device->hasTimeline) {
        uint64_t done = 0;
        VkResult result = device->vk.GetSemaphoreCounterValue(device->device, device->timeline, &done);
        if (result != VK_SUCCESS) {
            if (result == VK_ERROR_DEVICE_LOST) { atomic_store(&device->lost, true); }
            btrcGpuTelemetryEmitError((int32_t)bvk_status(result));
            bvk_exec_record_complete(fence->execRecord, true);
            return BTRC_GPU_FENCE_FAILED;
        }
        if (done >= fence->value) {
            bvk_exec_record_complete(fence->execRecord, false);
            return BTRC_GPU_FENCE_SIGNALED;
        }
        return BTRC_GPU_FENCE_PENDING;
    }
    if (fence->sync == NULL || atomic_load(&device->completed) >= fence->value) {
        bvk_exec_record_complete(fence->execRecord, false);
        return BTRC_GPU_FENCE_SIGNALED;
    }
    VkResult result = device->vk.GetFenceStatus(device->device, fence->sync->fence);
    if (result == VK_SUCCESS) {
        bvk_mark_completed(device, fence->value);
        bvk_exec_record_complete(fence->execRecord, false);
        return BTRC_GPU_FENCE_SIGNALED;
    }
    if (result == VK_NOT_READY) { return BTRC_GPU_FENCE_PENDING; }
    if (result == VK_ERROR_DEVICE_LOST) { atomic_store(&device->lost, true); }
    btrcGpuTelemetryEmitError((int32_t)bvk_status(result));
    bvk_exec_record_complete(fence->execRecord, true);
    return BTRC_GPU_FENCE_FAILED;
}

static BtrcGpuFenceState bvk_fence_wait(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    BtrcGpuFenceState state = fence->device->hasTimeline
        ? bvk_wait_value(fence->device, fence->value, timeoutNanoseconds, error)
        : bvk_wait_sync(fence->device, fence->sync, timeoutNanoseconds, error);
    if (state != BTRC_GPU_FENCE_PENDING) {
        bvk_exec_record_complete(fence->execRecord, state == BTRC_GPU_FENCE_FAILED);
    }
    return state;
}

static void bvk_fence_destroy(BtrcGpuFence* fence) {
    if (fence == NULL) { return; }
    if (fence->sync != NULL) { bvk_sync_release(fence->device, fence->sync); }
    bvk_exec_record_release(fence->execRecord);
    free(fence);
}

#endif /* BTRC_GPU_VULKAN_BATCH_H */
