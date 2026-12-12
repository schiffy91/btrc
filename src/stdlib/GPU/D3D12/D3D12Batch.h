/* Batches, barriers and fences of the Direct3D 12 backend.
 *
 * Private to D3D12Driver.c, which includes it after its records. A batch
 * records commands into a list (copying the argument packs, and staging each
 * uniform block image into the upload ring at once) and encodes the list into
 * one direct command list at `batch_submit`. Encoding walks the commands in
 * order and puts the transition and UAV barriers each one needs in front of
 * it (docs/design/gpu-native.md, section 5.4).
 *
 * Copies between buffers and textures go through CopyTextureRegion, whose
 * buffer footprints need rows 256 bytes apart and images on 512-byte
 * offsets. A layout that meets both is copied directly; any other goes
 * through a scratch buffer with aligned rows, filled or drained one row at a
 * time with CopyBufferRegion.
 */

typedef enum BdxOp {
    BDX_OP_DISPATCH = 1,
    BDX_OP_DISPATCH_INDIRECT,
    BDX_OP_COPY_BUFFER,
    BDX_OP_COPY_TEXTURE,
    BDX_OP_BUFFER_TO_TEXTURE,
    BDX_OP_TEXTURE_TO_BUFFER,
    BDX_OP_RENDER_BEGIN,
    BDX_OP_RENDER_END,
    BDX_OP_VIEWPORT,
    BDX_OP_SCISSOR,
    BDX_OP_STENCIL_REFERENCE,
    BDX_OP_VERTEX_BUFFER,
    BDX_OP_INDEX_BUFFER,
    BDX_OP_DRAW,
    BDX_OP_DRAW_INDEXED,
    BDX_OP_DRAW_INDIRECT,
    BDX_OP_PRESENT,
    BDX_OP_MIPMAPS
} BdxOp;

/* One bound resource of a call, resolved to its pipeline stage and row. */
typedef struct BdxBind {
    uint32_t stage; /* index in the pipeline's stages */
    uint32_t row;   /* index in that stage's bindings */
    BtrcGpuBuffer* buffer;
    BtrcGpuTexture* texture;
    BtrcGpuSampler* sampler;
    uint64_t offset;
} BdxBind;

typedef struct BdxCall {
    BtrcGpuPipeline* pipeline;
    /* Each stage's uniform block in the ring; zero when the stage has none. */
    D3D12_GPU_VIRTUAL_ADDRESS uniforms[2];
    BdxBind* binds;
    uint32_t bindCount;
} BdxCall;

/* The attachments of a render pass, with their views made at record time. */
typedef struct BdxPass {
    BtrcGpuRenderPassDescriptor descriptor;
    D3D12_CPU_DESCRIPTOR_HANDLE colors[BTRC_GPU_MAX_COLOR_TARGETS];
    D3D12_CPU_DESCRIPTOR_HANDLE depth;
    uint32_t width;
    uint32_t height;
} BdxPass;

typedef struct BdxCommand {
    uint32_t op;
    union {
        struct {
            BdxCall call;
            uint32_t x;
            uint32_t y;
            uint32_t z;
            BtrcGpuBuffer* indirect;
            uint64_t offset;
        } dispatch;
        struct {
            BdxCall call;
            uint32_t count;
            uint32_t instances;
            uint32_t first;
            int32_t base;
            uint32_t firstInstance;
            BtrcGpuBuffer* indirect;
            uint64_t offset;
            uint32_t drawCount;
            uint32_t stride;
            bool indexed;
        } draw;
        struct {
            BtrcGpuBuffer* source;
            uint64_t sourceOffset;
            BtrcGpuBuffer* destination;
            uint64_t destinationOffset;
            uint64_t size;
        } copy;
        struct {
            BtrcGpuTextureRegion source;
            BtrcGpuTextureRegion destination;
        } textures;
        struct {
            BtrcGpuBuffer* buffer;
            BtrcGpuTexelLayout layout;
            BtrcGpuTextureRegion region;
        } texels;
        BdxPass* pass;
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
        uint32_t reference;
        struct {
            uint32_t index;
            uint32_t format;
            BtrcGpuBuffer* buffer;
            uint64_t offset;
        } vertex;
        struct {
            BtrcGpuSurface* surface;
            BtrcGpuTexture* texture;
        } present;
        struct {
            BtrcGpuTexture* texture;
            ID3D12PipelineState* state;
        } mipmaps;
    } u;
} BdxCommand;

struct BtrcGpuBatch {
    BtrcGpuDevice* device;
    BdxCommand* commands;
    uint32_t commandCount;
    uint32_t commandCapacity;
    /* Every object a command references, once per reference. */
    BdxObject** objects;
    uint32_t objectCount;
    uint32_t objectCapacity;
    /* Ring chunks this batch holds; the head is the one being filled. */
    BdxChunk* chunks;
    /* Shader-visible descriptor heaps; the heads are the ones bound. */
    BdxPage* viewPages;
    BdxPage* samplerPages;
    /* Default-heap buffers the encoder made for copies and indirect draws. */
    ID3D12Resource** scratch;
    uint32_t scratchCount;
    uint32_t scratchCapacity;
    uint64_t scratchBytes;
    BdxCommands* recorded;
    BtrcGpuBatch* next;
    uint64_t value;
    BdxExecRecord* execRecord;
    bool inPass;
};

static void bdx_surface_presented(BtrcGpuSurface* surface);

/* ------------------------------------------------------------------ */
/* Recording                                                           */
/* ------------------------------------------------------------------ */

static BtrcGpuBatch* bdx_batch_begin(BtrcGpuDevice* device, BtrcGpuError* error) {
    bdx_collect(device);
    BtrcGpuBatch* batch = calloc(1, sizeof *batch);
    if (batch == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory beginning a batch");
        return NULL;
    }
    batch->device = device;
    return batch;
}

static BdxCommand* bdx_command(BtrcGpuBatch* batch, uint32_t op, BtrcGpuError* error) {
    BdxCommand* grown = bdx_grow(batch->commands, &batch->commandCapacity, batch->commandCount + 1, sizeof *batch->commands);
    if (grown == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory recording a command");
        return NULL;
    }
    batch->commands = grown;
    BdxCommand* command = &batch->commands[batch->commandCount++];
    memset(command, 0, sizeof *command);
    command->op = op;
    return command;
}

/* Takes back the command bdx_command just added, when recording it failed. */
static void bdx_command_drop(BtrcGpuBatch* batch) { batch->commandCount--; }

/* Keeps `object` alive until the batch retires. */
static bool bdx_reference(BtrcGpuBatch* batch, BdxObject* object, BtrcGpuError* error) {
    if (object == NULL) { return true; }
    BdxObject** grown = bdx_grow(batch->objects, &batch->objectCapacity, batch->objectCount + 1, sizeof *batch->objects);
    if (grown == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory recording a command");
        return false;
    }
    batch->objects = grown;
    batch->objects[batch->objectCount++] = object;
    object->uses++;
    return true;
}

/* A mapped upload-heap chunk of at least `size` bytes: a free one of the
 * device's, else a new one. */
static BdxChunk* bdx_chunk_take(BtrcGpuDevice* device, uint64_t size, BtrcGpuError* error) {
    for (BdxChunk** link = &device->freeChunks; *link != NULL; link = &(*link)->next) {
        if ((*link)->size >= size) {
            BdxChunk* chunk = *link;
            *link = chunk->next;
            chunk->next = NULL;
            chunk->used = 0;
            return chunk;
        }
    }
    BdxChunk* chunk = calloc(1, sizeof *chunk);
    if (chunk == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory growing the upload ring");
        return NULL;
    }
    chunk->size = size > BDX_CHUNK_SIZE ? bdx_align(size, BDX_UNIFORM_ALIGNMENT) : BDX_CHUNK_SIZE;
    D3D12_HEAP_PROPERTIES heap = {.Type = D3D12_HEAP_TYPE_UPLOAD};
    D3D12_RESOURCE_DESC desc = bdx_buffer_desc(chunk->size, D3D12_RESOURCE_FLAG_NONE);
    HRESULT result = ID3D12Device_CreateCommittedResource(device->device, &heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_GENERIC_READ, NULL, &bdx_IID_ID3D12Resource, (void**)&chunk->resource);
    if (!bdx_check(device, result, "ID3D12Device::CreateCommittedResource (upload ring)", error)) {
        free(chunk);
        return NULL;
    }
    D3D12_RANGE none = {0, 0};
    void* bytes = NULL;
    result = ID3D12Resource_Map(chunk->resource, 0, &none, &bytes);
    if (!bdx_check(device, result, "ID3D12Resource::Map (upload ring)", error)) {
        ID3D12Resource_Release(chunk->resource);
        free(chunk);
        return NULL;
    }
    chunk->bytes = bytes;
    chunk->address = ID3D12Resource_GetGPUVirtualAddress(chunk->resource);
    bdx_memory_add(device, chunk->size);
    return chunk;
}

/* Copies `size` bytes (zeros when `bytes` is NULL) into the batch's ring and
 * returns their GPU address, or zero on failure. */
static D3D12_GPU_VIRTUAL_ADDRESS bdx_ring_stage(BtrcGpuBatch* batch, const void* bytes, uint64_t size, BtrcGpuError* error) {
    uint64_t needed = bdx_align(size > 0u ? size : 16u, 16u);
    BdxChunk* chunk = batch->chunks;
    if (chunk == NULL || bdx_align(chunk->used, BDX_UNIFORM_ALIGNMENT) + needed > chunk->size) {
        chunk = bdx_chunk_take(batch->device, needed, error);
        if (chunk == NULL) { return 0; }
        chunk->next = batch->chunks;
        batch->chunks = chunk;
    }
    uint64_t at = bdx_align(chunk->used, BDX_UNIFORM_ALIGNMENT);
    if (bytes != NULL) {
        memcpy(chunk->bytes + at, bytes, (size_t)size);
        if (needed > size) { memset(chunk->bytes + at + size, 0, (size_t)(needed - size)); }
    } else {
        memset(chunk->bytes + at, 0, (size_t)needed);
    }
    chunk->used = at + needed;
    return chunk->address + at;
}

/* The row of a stage's bindings that a bound resource names. */
static bool bdx_find_row(const BdxStage* stage, uint32_t slot, uint32_t* row) {
    for (uint32_t index = 0; index < stage->bindingCount; index++) {
        if (stage->bindings[index].slot == slot && stage->bindings[index].kind != BTRC_GPU_BINDING_UNIFORM_BLOCK) {
            *row = index;
            return true;
        }
    }
    return false;
}

/* Copies a call's arguments: uniform images into the ring, bound resources
 * resolved to rows, and a reference to every object. */
static bool bdx_call_record(BtrcGpuBatch* batch, BdxCall* call, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuError* error) {
    call->pipeline = pipeline;
    for (uint32_t stage = 0; stage < pipeline->stageCount; stage++) {
        const BdxStage* record = &pipeline->stages[stage];
        if (!record->hasUniforms) { continue; }
        const void* image = arguments != NULL ? arguments->uniforms[stage] : NULL;
        call->uniforms[stage] = bdx_ring_stage(batch, image, record->uniformSize, error);
        if (call->uniforms[stage] == 0) { return false; }
    }
    uint32_t count = arguments != NULL ? arguments->resourceCount : 0u;
    if (count > 0) {
        call->binds = calloc(count, sizeof *call->binds);
        if (call->binds == NULL) {
            bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory recording a call");
            return false;
        }
    }
    if (!bdx_reference(batch, &pipeline->object, error)) { return false; }
    for (uint32_t index = 0; index < count; index++) {
        const BtrcGpuBoundResource* resource = &arguments->resources[index];
        uint32_t stage = 0;
        if (pipeline->render) { stage = resource->stage == BTRC_GPU_STAGE_PIXEL ? 1u : 0u; }
        uint32_t row = 0;
        if (!bdx_find_row(&pipeline->stages[stage], resource->slot, &row)) { continue; }
        BdxBind* bind = &call->binds[call->bindCount++];
        bind->stage = stage;
        bind->row = row;
        bind->buffer = resource->buffer;
        bind->texture = resource->texture;
        bind->sampler = resource->sampler;
        bind->offset = resource->offset;
        bool referenced = bdx_reference(batch, resource->buffer != NULL ? &resource->buffer->object : NULL, error)
            && bdx_reference(batch, resource->texture != NULL ? &resource->texture->object : NULL, error)
            && bdx_reference(batch, resource->sampler != NULL ? &resource->sampler->object : NULL, error);
        if (!referenced) { return false; }
    }
    return true;
}

static void bdx_call_free(BdxCall* call) {
    free(call->binds);
    call->binds = NULL;
}

static void bdx_command_free(BdxCommand* command) {
    switch (command->op) {
        case BDX_OP_DISPATCH:
        case BDX_OP_DISPATCH_INDIRECT: bdx_call_free(&command->u.dispatch.call); break;
        case BDX_OP_DRAW:
        case BDX_OP_DRAW_INDEXED:
        case BDX_OP_DRAW_INDIRECT: bdx_call_free(&command->u.draw.call); break;
        case BDX_OP_RENDER_BEGIN: free(command->u.pass); break;
        default: break;
    }
}

static bool bdx_batch_dispatch(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t x, uint32_t y, uint32_t z, BtrcGpuError* error) {
    BdxCommand* command = bdx_command(batch, BDX_OP_DISPATCH, error);
    if (command == NULL) { return false; }
    command->u.dispatch.x = x;
    command->u.dispatch.y = y;
    command->u.dispatch.z = z;
    if (!bdx_call_record(batch, &command->u.dispatch.call, pipeline, arguments, error)) {
        bdx_command_free(command);
        bdx_command_drop(batch);
        return false;
    }
    return true;
}

static bool bdx_batch_dispatch_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, BtrcGpuError* error) {
    BdxCommand* command = bdx_command(batch, BDX_OP_DISPATCH_INDIRECT, error);
    if (command == NULL) { return false; }
    command->u.dispatch.indirect = indirect;
    command->u.dispatch.offset = offset;
    if (!bdx_call_record(batch, &command->u.dispatch.call, pipeline, arguments, error) || !bdx_reference(batch, &indirect->object, error)) {
        bdx_command_free(command);
        bdx_command_drop(batch);
        return false;
    }
    return true;
}

static bool bdx_batch_copy_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* source, uint64_t sourceOffset, BtrcGpuBuffer* destination, uint64_t destinationOffset, uint64_t size, BtrcGpuError* error) {
    BdxCommand* command = bdx_command(batch, BDX_OP_COPY_BUFFER, error);
    if (command == NULL) { return false; }
    command->u.copy.source = source;
    command->u.copy.sourceOffset = sourceOffset;
    command->u.copy.destination = destination;
    command->u.copy.destinationOffset = destinationOffset;
    command->u.copy.size = size;
    if (!bdx_reference(batch, &source->object, error) || !bdx_reference(batch, &destination->object, error)) {
        bdx_command_drop(batch);
        return false;
    }
    return true;
}

static bool bdx_batch_copy_texture(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    BdxCommand* command = bdx_command(batch, BDX_OP_COPY_TEXTURE, error);
    if (command == NULL) { return false; }
    command->u.textures.source = *source;
    command->u.textures.destination = *destination;
    if (!bdx_reference(batch, &source->texture->object, error) || !bdx_reference(batch, &destination->texture->object, error)) {
        bdx_command_drop(batch);
        return false;
    }
    return true;
}

static bool bdx_texels_record(BtrcGpuBatch* batch, uint32_t op, BtrcGpuBuffer* buffer, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* region, BtrcGpuError* error) {
    BdxCommand* command = bdx_command(batch, op, error);
    if (command == NULL) { return false; }
    command->u.texels.buffer = buffer;
    command->u.texels.layout = *layout;
    if (command->u.texels.layout.rowsPerImage == 0) { command->u.texels.layout.rowsPerImage = region->height; }
    command->u.texels.region = *region;
    if (!bdx_reference(batch, &buffer->object, error) || !bdx_reference(batch, &region->texture->object, error)) {
        bdx_command_drop(batch);
        return false;
    }
    return true;
}

static bool bdx_batch_copy_buffer_to_texture(BtrcGpuBatch* batch, BtrcGpuBuffer* source, const BtrcGpuTexelLayout* layout, const BtrcGpuTextureRegion* destination, BtrcGpuError* error) {
    return bdx_texels_record(batch, BDX_OP_BUFFER_TO_TEXTURE, source, layout, destination, error);
}

static bool bdx_batch_copy_texture_to_buffer(BtrcGpuBatch* batch, const BtrcGpuTextureRegion* source, BtrcGpuBuffer* destination, const BtrcGpuTexelLayout* layout, BtrcGpuError* error) {
    return bdx_texels_record(batch, BDX_OP_TEXTURE_TO_BUFFER, destination, layout, source, error);
}

static bool bdx_batch_render_begin(BtrcGpuBatch* batch, const BtrcGpuRenderPassDescriptor* descriptor, BtrcGpuError* error) {
    BdxPass* pass = calloc(1, sizeof *pass);
    if (pass == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory beginning a render pass");
        return false;
    }
    pass->descriptor = *descriptor;
    bool sized = false;
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        if (!bdx_texture_target(color->texture, color->layer, color->mipLevel, &pass->colors[index], error)) {
            free(pass);
            return false;
        }
        if (!sized) {
            pass->width = bdx_mip_extent(color->texture->descriptor.width, color->mipLevel);
            pass->height = bdx_mip_extent(color->texture->descriptor.height, color->mipLevel);
            sized = true;
        }
    }
    BtrcGpuTexture* depth = descriptor->depthStencil.texture;
    if (depth != NULL) {
        if (!bdx_texture_target(depth, 0, 0, &pass->depth, error)) {
            free(pass);
            return false;
        }
        if (!sized) {
            pass->width = depth->descriptor.width;
            pass->height = depth->descriptor.height;
        }
    }
    /* References taken before a failure stay with the batch, which is
     * harmless: they only delay a destroyed attachment's release. */
    bool referenced = bdx_reference(batch, depth != NULL ? &depth->object : NULL, error);
    for (uint32_t index = 0; index < descriptor->colorCount && referenced; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        referenced = bdx_reference(batch, &color->texture->object, error) && bdx_reference(batch, color->resolve != NULL ? &color->resolve->object : NULL, error);
    }
    BdxCommand* command = referenced ? bdx_command(batch, BDX_OP_RENDER_BEGIN, error) : NULL;
    if (command == NULL) {
        free(pass);
        return false;
    }
    command->u.pass = pass;
    batch->inPass = true;
    return true;
}

/* The setters return nothing; one that runs out of memory is dropped. */
static BdxCommand* bdx_setter(BtrcGpuBatch* batch, uint32_t op) { return bdx_command(batch, op, NULL); }

static void bdx_batch_render_end(BtrcGpuBatch* batch) {
    bdx_setter(batch, BDX_OP_RENDER_END);
    batch->inPass = false;
}

static void bdx_batch_set_viewport(BtrcGpuBatch* batch, float x, float y, float width, float height, float minDepth, float maxDepth) {
    BdxCommand* command = bdx_setter(batch, BDX_OP_VIEWPORT);
    if (command == NULL) { return; }
    command->u.viewport.x = x;
    command->u.viewport.y = y;
    command->u.viewport.width = width;
    command->u.viewport.height = height;
    command->u.viewport.minDepth = minDepth;
    command->u.viewport.maxDepth = maxDepth;
}

static void bdx_batch_set_scissor(BtrcGpuBatch* batch, uint32_t x, uint32_t y, uint32_t width, uint32_t height) {
    BdxCommand* command = bdx_setter(batch, BDX_OP_SCISSOR);
    if (command == NULL) { return; }
    command->u.scissor.x = x;
    command->u.scissor.y = y;
    command->u.scissor.width = width;
    command->u.scissor.height = height;
}

static void bdx_batch_set_stencil_reference(BtrcGpuBatch* batch, uint32_t reference) {
    BdxCommand* command = bdx_setter(batch, BDX_OP_STENCIL_REFERENCE);
    if (command != NULL) { command->u.reference = reference; }
}

static void bdx_batch_set_vertex_buffer(BtrcGpuBatch* batch, uint32_t index, BtrcGpuBuffer* buffer, uint64_t offset) {
    BdxCommand* command = bdx_setter(batch, BDX_OP_VERTEX_BUFFER);
    if (command == NULL) { return; }
    command->u.vertex.index = index;
    command->u.vertex.buffer = buffer;
    command->u.vertex.offset = offset;
    if (!bdx_reference(batch, buffer != NULL ? &buffer->object : NULL, NULL)) { command->u.vertex.buffer = NULL; }
}

static void bdx_batch_set_index_buffer(BtrcGpuBatch* batch, BtrcGpuBuffer* buffer, uint32_t format, uint64_t offset) {
    BdxCommand* command = bdx_setter(batch, BDX_OP_INDEX_BUFFER);
    if (command == NULL) { return; }
    command->u.vertex.buffer = buffer;
    command->u.vertex.format = format;
    command->u.vertex.offset = offset;
    if (!bdx_reference(batch, buffer != NULL ? &buffer->object : NULL, NULL)) { command->u.vertex.buffer = NULL; }
}

static BdxCommand* bdx_draw_record(BtrcGpuBatch* batch, uint32_t op, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuError* error) {
    BdxCommand* command = bdx_command(batch, op, error);
    if (command == NULL) { return NULL; }
    if (!bdx_call_record(batch, &command->u.draw.call, pipeline, arguments, error)) {
        bdx_command_free(command);
        bdx_command_drop(batch);
        return NULL;
    }
    return command;
}

static bool bdx_batch_draw(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t vertexCount, uint32_t instanceCount, uint32_t firstVertex, uint32_t firstInstance, BtrcGpuError* error) {
    BdxCommand* command = bdx_draw_record(batch, BDX_OP_DRAW, pipeline, arguments, error);
    if (command == NULL) { return false; }
    command->u.draw.count = vertexCount;
    command->u.draw.instances = instanceCount;
    command->u.draw.first = firstVertex;
    command->u.draw.firstInstance = firstInstance;
    return true;
}

static bool bdx_batch_draw_indexed(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, uint32_t indexCount, uint32_t instanceCount, uint32_t firstIndex, int32_t baseVertex, uint32_t firstInstance, BtrcGpuError* error) {
    BdxCommand* command = bdx_draw_record(batch, BDX_OP_DRAW_INDEXED, pipeline, arguments, error);
    if (command == NULL) { return false; }
    command->u.draw.count = indexCount;
    command->u.draw.instances = instanceCount;
    command->u.draw.first = firstIndex;
    command->u.draw.base = baseVertex;
    command->u.draw.firstInstance = firstInstance;
    command->u.draw.indexed = true;
    return true;
}

static bool bdx_batch_draw_indirect(BtrcGpuBatch* batch, BtrcGpuPipeline* pipeline, const BtrcGpuArguments* arguments, BtrcGpuBuffer* indirect, uint64_t offset, uint32_t drawCount, uint32_t stride, bool indexed, BtrcGpuError* error) {
    if (bdx_draw_signature(pipeline, indexed, error) == NULL) { return false; }
    BdxCommand* command = bdx_draw_record(batch, BDX_OP_DRAW_INDIRECT, pipeline, arguments, error);
    if (command == NULL) { return false; }
    command->u.draw.indirect = indirect;
    command->u.draw.offset = offset;
    command->u.draw.drawCount = drawCount;
    command->u.draw.stride = stride != 0u ? stride : (indexed ? 20u : 16u);
    command->u.draw.indexed = indexed;
    if (!bdx_reference(batch, &indirect->object, error)) {
        bdx_command_free(command);
        bdx_command_drop(batch);
        return false;
    }
    return true;
}

/* Levels past the first, as many as the texture has: each is drawn from the
 * one above it (D3D12Shaders.h). The pipeline and every level's
 * render-target views are made here, so encoding cannot fail. */
static bool bdx_batch_generate_mipmaps(BtrcGpuBatch* batch, BtrcGpuTexture* texture, BtrcGpuError* error) {
    ID3D12PipelineState* state = bdx_mip_pipeline(batch->device, texture, error);
    if (state == NULL) { return false; }
    bool volume = bdx_volume(texture);
    for (uint32_t mip = 1; mip < texture->mips; mip++) {
        uint32_t slices = volume ? bdx_mip_extent(texture->descriptor.depthOrLayers, mip) : texture->layers;
        for (uint32_t slice = 0; slice < slices; slice++) {
            D3D12_CPU_DESCRIPTOR_HANDLE view;
            if (!bdx_texture_target(texture, slice, mip, &view, error)) { return false; }
        }
    }
    if (!bdx_reference(batch, &texture->object, error)) { return false; }
    BdxCommand* command = bdx_command(batch, BDX_OP_MIPMAPS, error);
    if (command == NULL) { return false; }
    command->u.mipmaps.texture = texture;
    command->u.mipmaps.state = state;
    return true;
}

/* ------------------------------------------------------------------ */
/* Encoding                                                            */
/* ------------------------------------------------------------------ */

#define BDX_BARRIER_BATCH 32u

typedef struct BdxEncoder {
    BtrcGpuBatch* batch;
    BtrcGpuDevice* device;
    ID3D12GraphicsCommandList* list;
    uint64_t encoding;
    D3D12_RESOURCE_BARRIER barriers[BDX_BARRIER_BATCH];
    uint32_t barrierCount;
    /* Input assembler state the draws of the current pass use. */
    BtrcGpuBuffer* vertexBuffers[BTRC_GPU_MAX_VERTEX_BUFFERS];
    uint64_t vertexOffsets[BTRC_GPU_MAX_VERTEX_BUFFERS];
    BtrcGpuBuffer* indexBuffer;
    uint64_t indexOffset;
    uint32_t indexFormat;
    const BdxPass* pass;
    /* The pipeline and root signature last set, to skip repeats. */
    BtrcGpuPipeline* pipeline;
} BdxEncoder;

static void bdx_barriers_flush(BdxEncoder* encoder) {
    if (encoder->barrierCount == 0) { return; }
    ID3D12GraphicsCommandList_ResourceBarrier(encoder->list, encoder->barrierCount, encoder->barriers);
    encoder->barrierCount = 0;
}

static void bdx_barrier_push(BdxEncoder* encoder, const D3D12_RESOURCE_BARRIER* barrier) {
    if (encoder->barrierCount == BDX_BARRIER_BATCH) { bdx_barriers_flush(encoder); }
    encoder->barriers[encoder->barrierCount++] = *barrier;
}

static void bdx_transition(BdxEncoder* encoder, ID3D12Resource* resource, UINT subresource, D3D12_RESOURCE_STATES before, D3D12_RESOURCE_STATES after) {
    D3D12_RESOURCE_BARRIER barrier;
    memset(&barrier, 0, sizeof barrier);
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Flags = D3D12_RESOURCE_BARRIER_FLAG_NONE;
    barrier.Transition.pResource = resource;
    barrier.Transition.Subresource = subresource;
    barrier.Transition.StateBefore = before;
    barrier.Transition.StateAfter = after;
    bdx_barrier_push(encoder, &barrier);
}

static void bdx_uav_barrier(BdxEncoder* encoder, ID3D12Resource* resource) {
    D3D12_RESOURCE_BARRIER barrier;
    memset(&barrier, 0, sizeof barrier);
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_UAV;
    barrier.UAV.pResource = resource;
    bdx_barrier_push(encoder, &barrier);
}

#define BDX_READ_STATES                                                                                                                                                 \
    (D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER | D3D12_RESOURCE_STATE_INDEX_BUFFER | D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE                               \
        | D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE | D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT | D3D12_RESOURCE_STATE_COPY_SOURCE | D3D12_RESOURCE_STATE_DEPTH_READ \
        | D3D12_RESOURCE_STATE_RESOLVE_SOURCE)

#define BDX_SHADER_READ (D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE | D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE)

static bool bdx_read_state(D3D12_RESOURCE_STATES state) { return state != 0 && (state & ~(D3D12_RESOURCE_STATES)BDX_READ_STATES) == 0; }

/* Brings one tracked subresource (and its other planes, `planes` of them
 * `planeStride` subresources apart) to `wanted`. Read states combine, so a
 * resource read two ways needs one transition; successive UAV accesses get a
 * UAV barrier when either writes. */
static void bdx_track(BdxEncoder* encoder, ID3D12Resource* resource, BdxTrack* track, UINT subresource, uint32_t planes, UINT planeStride, D3D12_RESOURCE_STATES wanted, uint8_t access) {
    D3D12_RESOURCE_STATES current = track->state;
    if (wanted == D3D12_RESOURCE_STATE_UNORDERED_ACCESS && current == wanted) {
        bool hazard = (track->uav & BDX_UAV_WRITE) != 0 || ((access & BDX_UAV_WRITE) != 0 && track->uav != 0);
        if (hazard) {
            bdx_uav_barrier(encoder, resource);
            track->uav = 0;
        }
        track->uav |= access;
        return;
    }
    if (current == wanted) { return; }
    if (bdx_read_state(current) && bdx_read_state(wanted)) {
        if ((current & wanted) == wanted) { return; }
        wanted |= current;
    }
    for (uint32_t plane = 0; plane < planes; plane++) { bdx_transition(encoder, resource, subresource + plane * planeStride, current, wanted); }
    track->state = wanted;
    track->uav = wanted == D3D12_RESOURCE_STATE_UNORDERED_ACCESS ? access : 0;
}

static void bdx_buffer_use(BdxEncoder* encoder, BtrcGpuBuffer* buffer, D3D12_RESOURCE_STATES wanted, uint8_t access) {
    if (buffer == NULL || buffer->fixed) { return; }
    /* Buffers return to COMMON when the work of each ExecuteCommandLists
     * completes, so every batch finds them there. */
    if (buffer->encoding != encoder->encoding) {
        buffer->encoding = encoder->encoding;
        buffer->track.state = D3D12_RESOURCE_STATE_COMMON;
        buffer->track.uav = 0;
    }
    bdx_track(encoder, buffer->resource, &buffer->track, 0, 1, 0, wanted, access);
}

static UINT bdx_subresource(const BtrcGpuTexture* texture, uint32_t mip, uint32_t layer, uint32_t plane) { return mip + layer * texture->mips + plane * texture->mips * texture->layers; }

/* Brings mips [mip, mip + mipCount) of layers [layer, layer + layerCount)
 * to `wanted`. */
static void bdx_texture_use(BdxEncoder* encoder, BtrcGpuTexture* texture, uint32_t mip, uint32_t mipCount, uint32_t layer, uint32_t layerCount, D3D12_RESOURCE_STATES wanted, uint8_t access) {
    if (texture == NULL) { return; }
    UINT planeStride = texture->mips * texture->layers;
    for (uint32_t l = layer; l < layer + layerCount && l < texture->layers; l++) {
        for (uint32_t m = mip; m < mip + mipCount && m < texture->mips; m++) {
            bdx_track(encoder, texture->resource, &texture->tracks[l * texture->mips + m], bdx_subresource(texture, m, l, 0), texture->planes, planeStride, wanted, access);
        }
    }
}

static void bdx_texture_use_all(BdxEncoder* encoder, BtrcGpuTexture* texture, D3D12_RESOURCE_STATES wanted, uint8_t access) {
    if (texture != NULL) { bdx_texture_use(encoder, texture, 0, texture->mips, 0, texture->layers, wanted, access); }
}

/* Layers a region covers: its array layers, or the one 3D subresource. */
static void bdx_region_layers(const BtrcGpuTextureRegion* region, uint32_t* first, uint32_t* count) {
    if (bdx_volume(region->texture)) {
        *first = 0;
        *count = 1;
    } else {
        *first = region->z;
        *count = region->depth > 0u ? region->depth : 1u;
    }
}

/* A default-heap buffer that lives until the batch retires. */
static ID3D12Resource* bdx_scratch(BdxEncoder* encoder, uint64_t size, BtrcGpuError* error) {
    BtrcGpuBatch* batch = encoder->batch;
    ID3D12Resource** grown = bdx_grow(batch->scratch, &batch->scratchCapacity, batch->scratchCount + 1, sizeof *batch->scratch);
    if (grown == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory encoding a copy");
        return NULL;
    }
    batch->scratch = grown;
    D3D12_HEAP_PROPERTIES heap = {.Type = D3D12_HEAP_TYPE_DEFAULT};
    D3D12_RESOURCE_DESC desc = bdx_buffer_desc(bdx_align(size, 256u), D3D12_RESOURCE_FLAG_NONE);
    ID3D12Resource* resource = NULL;
    HRESULT result = ID3D12Device_CreateCommittedResource(encoder->device->device, &heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COMMON, NULL, &bdx_IID_ID3D12Resource, (void**)&resource);
    if (!bdx_check(encoder->device, result, "ID3D12Device::CreateCommittedResource (scratch)", error)) { return NULL; }
    batch->scratch[batch->scratchCount++] = resource;
    batch->scratchBytes += desc.Width;
    bdx_memory_add(encoder->device, desc.Width);
    return resource;
}

/* A shader-visible descriptor range of `count` entries in the batch's
 * current heap of `type`, moving to a new heap (and binding both) when the
 * current one is full. */
static bool bdx_descriptors(BdxEncoder* encoder, bool samplers, uint32_t count, D3D12_CPU_DESCRIPTOR_HANDLE* cpu, D3D12_GPU_DESCRIPTOR_HANDLE* gpu, BtrcGpuError* error) {
    BtrcGpuBatch* batch = encoder->batch;
    BtrcGpuDevice* device = encoder->device;
    BdxPage** pages = samplers ? &batch->samplerPages : &batch->viewPages;
    BdxPage** free_ = samplers ? &device->freeSamplerPages : &device->freeViewPages;
    UINT increment = samplers ? device->samplerIncrement : device->viewIncrement;
    BdxPage* page = *pages;
    if (page == NULL || page->used + count > page->capacity) {
        page = *free_;
        if (page != NULL) {
            *free_ = page->next;
        } else {
            page = calloc(1, sizeof *page);
            if (page == NULL) {
                bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory allocating descriptors");
                return false;
            }
            page->capacity = samplers ? BDX_SAMPLER_PAGE : BDX_VIEW_PAGE;
            if (!bdx_descriptor_heap(device, samplers ? D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER : D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, page->capacity, true, &page->heap, error)) {
                free(page);
                return false;
            }
            page->cpu = bdx_heap_cpu(page->heap);
            page->gpu = bdx_heap_gpu(page->heap);
        }
        page->used = 0;
        page->next = *pages;
        *pages = page;
        ID3D12DescriptorHeap* heaps[2];
        UINT heapCount = 0;
        if (batch->viewPages != NULL) { heaps[heapCount++] = batch->viewPages->heap; }
        if (batch->samplerPages != NULL) { heaps[heapCount++] = batch->samplerPages->heap; }
        ID3D12GraphicsCommandList_SetDescriptorHeaps(encoder->list, heapCount, heaps);
    }
    cpu->ptr = page->cpu.ptr + (SIZE_T)page->used * increment;
    gpu->ptr = page->gpu.ptr + (UINT64)page->used * increment;
    page->used += count;
    return true;
}

/* The barriers a call's bound resources need. */
static void bdx_call_barriers(BdxEncoder* encoder, const BdxCall* call) {
    for (uint32_t index = 0; index < call->bindCount; index++) {
        const BdxBind* bind = &call->binds[index];
        const BtrcGpuBindingDescriptor* row = &call->pipeline->stages[bind->stage].bindings[bind->row];
        uint8_t access = row->access == BTRC_GPU_ACCESS_READ ? BDX_UAV_READ : row->access == BTRC_GPU_ACCESS_READ_WRITE ? (uint8_t)(BDX_UAV_READ | BDX_UAV_WRITE) : BDX_UAV_WRITE;
        switch (row->kind) {
            case BTRC_GPU_BINDING_BUFFER:
                if (row->access == BTRC_GPU_ACCESS_READ) {
                    bdx_buffer_use(encoder, bind->buffer, BDX_SHADER_READ, 0);
                } else {
                    bdx_buffer_use(encoder, bind->buffer, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, access);
                }
                break;
            case BTRC_GPU_BINDING_TEXTURE:
            case BTRC_GPU_BINDING_SAMPLED_TEXTURE: bdx_texture_use_all(encoder, bind->texture, BDX_SHADER_READ, 0); break;
            case BTRC_GPU_BINDING_STORAGE_TEXTURE:
                if (bind->texture != NULL) { bdx_texture_use(encoder, bind->texture, 0, 1, 0, bind->texture->layers, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, access); }
                break;
            default: break;
        }
    }
}

/* Sets a call's pipeline, root signature and root arguments. `constants0`
 * and `constants1` are DWORDs 0 and 1 of the vertex stage's root constants
 * (the first vertex and first instance of a draw). */
static bool bdx_call_bind(BdxEncoder* encoder, const BdxCall* call, uint32_t constants0, uint32_t constants1, BtrcGpuError* error) {
    BtrcGpuPipeline* pipeline = call->pipeline;
    ID3D12GraphicsCommandList* list = encoder->list;
    bool graphics = pipeline->render;
    if (encoder->pipeline != pipeline) {
        if (graphics) {
            ID3D12GraphicsCommandList_SetGraphicsRootSignature(list, pipeline->root);
            ID3D12GraphicsCommandList_IASetPrimitiveTopology(list, pipeline->topology);
        } else {
            ID3D12GraphicsCommandList_SetComputeRootSignature(list, pipeline->root);
        }
        ID3D12GraphicsCommandList_SetPipelineState(list, pipeline->state);
        encoder->pipeline = pipeline;
    }
    const BdxBind* rows[2][BTRC_GPU_MAX_BINDING_SLOTS];
    memset(rows, 0, sizeof rows);
    for (uint32_t index = 0; index < call->bindCount; index++) { rows[call->binds[index].stage][call->binds[index].row] = &call->binds[index]; }
    BtrcGpuDevice* device = encoder->device;
    for (uint32_t stageIndex = 0; stageIndex < pipeline->stageCount; stageIndex++) {
        const BdxStage* stage = &pipeline->stages[stageIndex];
        stage->constants[0] = stageIndex == 0 ? constants0 : 0u;
        stage->constants[1] = stageIndex == 0 ? constants1 : 0u;
        if (graphics) {
            ID3D12GraphicsCommandList_SetGraphicsRoot32BitConstants(list, stage->constantParam, stage->constantCount, stage->constants, 0);
        } else {
            ID3D12GraphicsCommandList_SetComputeRoot32BitConstants(list, stage->constantParam, stage->constantCount, stage->constants, 0);
        }
        D3D12_CPU_DESCRIPTOR_HANDLE tableCpu = {0};
        D3D12_GPU_DESCRIPTOR_HANDLE tableGpu = {0};
        D3D12_CPU_DESCRIPTOR_HANDLE samplerCpu = {0};
        D3D12_GPU_DESCRIPTOR_HANDLE samplerGpu = {0};
        if (stage->tableCount > 0 && !bdx_descriptors(encoder, false, stage->tableCount, &tableCpu, &tableGpu, error)) { return false; }
        if (stage->samplerCount > 0 && !bdx_descriptors(encoder, true, stage->samplerCount, &samplerCpu, &samplerGpu, error)) { return false; }
        for (uint32_t row = 0; row < stage->bindingCount; row++) {
            const BtrcGpuBindingDescriptor* binding = &stage->bindings[row];
            const BdxBind* bind = rows[stageIndex][row];
            const BdxRow* place = &stage->rows[row];
            switch (binding->kind) {
                case BTRC_GPU_BINDING_UNIFORM_BLOCK:
                    if (graphics) {
                        ID3D12GraphicsCommandList_SetGraphicsRootShaderResourceView(list, place->param, call->uniforms[stageIndex]);
                    } else {
                        ID3D12GraphicsCommandList_SetComputeRootShaderResourceView(list, place->param, call->uniforms[stageIndex]);
                    }
                    break;
                case BTRC_GPU_BINDING_BUFFER: {
                    D3D12_GPU_VIRTUAL_ADDRESS address = bind != NULL && bind->buffer != NULL ? bind->buffer->address + bind->offset : 0;
                    bool writes = binding->access != BTRC_GPU_ACCESS_READ;
                    if (address == 0) { break; }
                    if (graphics && writes) {
                        ID3D12GraphicsCommandList_SetGraphicsRootUnorderedAccessView(list, place->param, address);
                    } else if (graphics) {
                        ID3D12GraphicsCommandList_SetGraphicsRootShaderResourceView(list, place->param, address);
                    } else if (writes) {
                        ID3D12GraphicsCommandList_SetComputeRootUnorderedAccessView(list, place->param, address);
                    } else {
                        ID3D12GraphicsCommandList_SetComputeRootShaderResourceView(list, place->param, address);
                    }
                    break;
                }
                case BTRC_GPU_BINDING_TEXTURE:
                case BTRC_GPU_BINDING_SAMPLED_TEXTURE:
                case BTRC_GPU_BINDING_STORAGE_TEXTURE:
                    if (bind != NULL && bind->texture != NULL && bind->texture->views != NULL) {
                        bool uav = binding->kind == BTRC_GPU_BINDING_STORAGE_TEXTURE;
                        D3D12_CPU_DESCRIPTOR_HANDLE source = bdx_cpu_offset(bdx_heap_cpu(bind->texture->views), uav ? 1u : 0u, device->viewIncrement);
                        ID3D12Device_CopyDescriptorsSimple(device->device, 1, bdx_cpu_offset(tableCpu, place->table, device->viewIncrement), source, D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV);
                    }
                    if (binding->kind == BTRC_GPU_BINDING_SAMPLED_TEXTURE) {
                        ID3D12DescriptorHeap* sampler = bind != NULL && bind->sampler != NULL ? bind->sampler->heap : device->defaultSampler;
                        ID3D12Device_CopyDescriptorsSimple(device->device, 1, bdx_cpu_offset(samplerCpu, place->sampler, device->samplerIncrement), bdx_heap_cpu(sampler), D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
                    }
                    break;
                case BTRC_GPU_BINDING_SAMPLER: {
                    ID3D12DescriptorHeap* sampler = bind != NULL && bind->sampler != NULL ? bind->sampler->heap : device->defaultSampler;
                    ID3D12Device_CopyDescriptorsSimple(device->device, 1, bdx_cpu_offset(samplerCpu, place->sampler, device->samplerIncrement), bdx_heap_cpu(sampler), D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
                    break;
                }
                default: break;
            }
        }
        if (stage->tableCount > 0) {
            if (graphics) {
                ID3D12GraphicsCommandList_SetGraphicsRootDescriptorTable(list, stage->tableParam, tableGpu);
            } else {
                ID3D12GraphicsCommandList_SetComputeRootDescriptorTable(list, stage->tableParam, tableGpu);
            }
        }
        if (stage->samplerCount > 0) {
            if (graphics) {
                ID3D12GraphicsCommandList_SetGraphicsRootDescriptorTable(list, stage->samplerParam, samplerGpu);
            } else {
                ID3D12GraphicsCommandList_SetComputeRootDescriptorTable(list, stage->samplerParam, samplerGpu);
            }
        }
    }
    return true;
}

static bool bdx_encode_dispatch(BdxEncoder* encoder, const BdxCommand* command, BtrcGpuError* error) {
    const BdxCall* call = &command->u.dispatch.call;
    bdx_call_barriers(encoder, call);
    if (command->op == BDX_OP_DISPATCH_INDIRECT) { bdx_buffer_use(encoder, command->u.dispatch.indirect, D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT, 0); }
    bdx_barriers_flush(encoder);
    if (!bdx_call_bind(encoder, call, 0, 0, error)) { return false; }
    if (command->op == BDX_OP_DISPATCH_INDIRECT) {
        ID3D12GraphicsCommandList_ExecuteIndirect(encoder->list, encoder->device->dispatchSignature, 1, command->u.dispatch.indirect->resource, command->u.dispatch.offset, NULL, 0);
    } else {
        ID3D12GraphicsCommandList_Dispatch(encoder->list, command->u.dispatch.x, command->u.dispatch.y, command->u.dispatch.z);
    }
    return true;
}

static bool bdx_encode_copy_buffer(BdxEncoder* encoder, const BdxCommand* command, BtrcGpuError* error) {
    BtrcGpuBuffer* source = command->u.copy.source;
    BtrcGpuBuffer* destination = command->u.copy.destination;
    uint64_t size = command->u.copy.size;
    if (source == destination) {
        /* One resource cannot be in COPY_SOURCE and COPY_DEST at once: go
         * through scratch. */
        ID3D12Resource* scratch = bdx_scratch(encoder, size, error);
        if (scratch == NULL) { return false; }
        bdx_buffer_use(encoder, source, D3D12_RESOURCE_STATE_COPY_SOURCE, 0);
        bdx_transition(encoder, scratch, 0, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_DEST);
        bdx_barriers_flush(encoder);
        ID3D12GraphicsCommandList_CopyBufferRegion(encoder->list, scratch, 0, source->resource, command->u.copy.sourceOffset, size);
        bdx_transition(encoder, scratch, 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_COPY_SOURCE);
        bdx_buffer_use(encoder, destination, D3D12_RESOURCE_STATE_COPY_DEST, 0);
        bdx_barriers_flush(encoder);
        ID3D12GraphicsCommandList_CopyBufferRegion(encoder->list, destination->resource, command->u.copy.destinationOffset, scratch, 0, size);
        return true;
    }
    bdx_buffer_use(encoder, source, D3D12_RESOURCE_STATE_COPY_SOURCE, 0);
    bdx_buffer_use(encoder, destination, D3D12_RESOURCE_STATE_COPY_DEST, 0);
    bdx_barriers_flush(encoder);
    ID3D12GraphicsCommandList_CopyBufferRegion(encoder->list, destination->resource, command->u.copy.destinationOffset, source->resource, command->u.copy.sourceOffset, size);
    return true;
}

static D3D12_TEXTURE_COPY_LOCATION bdx_location_subresource(const BtrcGpuTexture* texture, UINT subresource) {
    D3D12_TEXTURE_COPY_LOCATION location;
    memset(&location, 0, sizeof location);
    location.pResource = texture->resource;
    location.Type = D3D12_TEXTURE_COPY_TYPE_SUBRESOURCE_INDEX;
    location.SubresourceIndex = subresource;
    return location;
}

static D3D12_TEXTURE_COPY_LOCATION bdx_location_footprint(ID3D12Resource* buffer, uint64_t offset, DXGI_FORMAT format, uint32_t width, uint32_t height, uint32_t depth, uint32_t pitch) {
    D3D12_TEXTURE_COPY_LOCATION location;
    memset(&location, 0, sizeof location);
    location.pResource = buffer;
    location.Type = D3D12_TEXTURE_COPY_TYPE_PLACED_FOOTPRINT;
    location.PlacedFootprint.Offset = offset;
    location.PlacedFootprint.Footprint.Format = format;
    location.PlacedFootprint.Footprint.Width = width;
    location.PlacedFootprint.Footprint.Height = height;
    location.PlacedFootprint.Footprint.Depth = depth;
    location.PlacedFootprint.Footprint.RowPitch = pitch;
    return location;
}

static bool bdx_encode_copy_texture(BdxEncoder* encoder, const BdxCommand* command) {
    const BtrcGpuTextureRegion* source = &command->u.textures.source;
    const BtrcGpuTextureRegion* destination = &command->u.textures.destination;
    uint32_t sourceLayer = 0;
    uint32_t destinationLayer = 0;
    uint32_t layers = 0;
    uint32_t ignored = 0;
    bdx_region_layers(source, &sourceLayer, &layers);
    bdx_region_layers(destination, &destinationLayer, &ignored);
    bdx_texture_use(encoder, source->texture, source->mipLevel, 1, sourceLayer, layers, D3D12_RESOURCE_STATE_COPY_SOURCE, 0);
    bdx_texture_use(encoder, destination->texture, destination->mipLevel, 1, destinationLayer, ignored, D3D12_RESOURCE_STATE_COPY_DEST, 0);
    bdx_barriers_flush(encoder);
    bool sourceVolume = bdx_volume(source->texture);
    bool destinationVolume = bdx_volume(destination->texture);
    uint32_t depth = source->depth > 0u ? source->depth : 1u;
    uint32_t copies = sourceVolume && destinationVolume ? 1u : depth;
    for (uint32_t plane = 0; plane < source->texture->planes; plane++) {
        for (uint32_t index = 0; index < copies; index++) {
            uint32_t slices = copies == 1u ? depth : 1u;
            D3D12_BOX box = {
                .left = source->x,
                .top = source->y,
                .front = sourceVolume ? source->z + (copies == 1u ? 0u : index) : 0u,
                .right = source->x + source->width,
                .bottom = source->y + source->height,
            };
            box.back = box.front + slices;
            D3D12_TEXTURE_COPY_LOCATION from = bdx_location_subresource(source->texture, bdx_subresource(source->texture, source->mipLevel, sourceVolume ? 0u : source->z + index, plane));
            D3D12_TEXTURE_COPY_LOCATION to = bdx_location_subresource(destination->texture, bdx_subresource(destination->texture, destination->mipLevel, destinationVolume ? 0u : destination->z + index, plane));
            UINT z = destinationVolume ? destination->z + (copies == 1u ? 0u : index) : 0u;
            ID3D12GraphicsCommandList_CopyTextureRegion(encoder->list, &to, destination->x, destination->y, z, &from, &box);
        }
    }
    return true;
}

/* The format a buffer footprint of the texture's first plane names. */
static DXGI_FORMAT bdx_footprint_format(const BtrcGpuTexture* texture) {
    if (texture->format->depth) { return DXGI_FORMAT_R32_TYPELESS; }
    return texture->resourceFormat;
}

/* Copies between a buffer and a texture region. A layout CopyTextureRegion
 * accepts (rows 256 bytes apart, images on 512-byte offsets) is used as is;
 * any other is re-pitched through scratch one row at a time. */
static bool bdx_encode_texels(BdxEncoder* encoder, const BdxCommand* command, BtrcGpuError* error) {
    bool upload = command->op == BDX_OP_BUFFER_TO_TEXTURE;
    BtrcGpuBuffer* buffer = command->u.texels.buffer;
    const BtrcGpuTexelLayout* layout = &command->u.texels.layout;
    const BtrcGpuTextureRegion* region = &command->u.texels.region;
    BtrcGpuTexture* texture = region->texture;
    bool volume = bdx_volume(texture);
    uint32_t depth = region->depth > 0u ? region->depth : 1u;
    uint32_t layer = 0;
    uint32_t layers = 0;
    bdx_region_layers(region, &layer, &layers);
    uint64_t rowBytes = (uint64_t)region->width * texture->format->texelSize;
    uint64_t image = (uint64_t)layout->bytesPerRow * layout->rowsPerImage;
    DXGI_FORMAT format = bdx_footprint_format(texture);
    bool direct = layout->bytesPerRow % BDX_PITCH_ALIGNMENT == 0 && layout->offset % BDX_PLACEMENT_ALIGNMENT == 0 && (volume || depth == 1u || image % BDX_PLACEMENT_ALIGNMENT == 0);

    ID3D12Resource* staged = buffer->resource;
    uint64_t base = layout->offset;
    uint32_t pitch = layout->bytesPerRow;
    uint32_t rows = layout->rowsPerImage;
    uint64_t stride = image;
    if (!direct) {
        pitch = (uint32_t)bdx_align(rowBytes, BDX_PITCH_ALIGNMENT);
        rows = region->height;
        /* A 3D footprint's slices lie RowPitch * Height apart; each array
         * layer is its own copy and needs a placement-aligned offset. */
        stride = volume ? (uint64_t)pitch * rows : bdx_align((uint64_t)pitch * rows, BDX_PLACEMENT_ALIGNMENT);
        base = 0;
        staged = bdx_scratch(encoder, stride * depth, error);
        if (staged == NULL) { return false; }
        bdx_transition(encoder, staged, 0, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_DEST);
    }
    if (upload) {
        bdx_buffer_use(encoder, buffer, D3D12_RESOURCE_STATE_COPY_SOURCE, 0);
        if (!direct) {
            bdx_barriers_flush(encoder);
            for (uint32_t slice = 0; slice < depth; slice++) {
                for (uint32_t row = 0; row < region->height; row++) {
                    ID3D12GraphicsCommandList_CopyBufferRegion(encoder->list, staged, slice * stride + (uint64_t)row * pitch, buffer->resource, layout->offset + slice * image + (uint64_t)row * layout->bytesPerRow, rowBytes);
                }
            }
            bdx_transition(encoder, staged, 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_COPY_SOURCE);
        }
        bdx_texture_use(encoder, texture, region->mipLevel, 1, layer, layers, D3D12_RESOURCE_STATE_COPY_DEST, 0);
    } else {
        bdx_texture_use(encoder, texture, region->mipLevel, 1, layer, layers, D3D12_RESOURCE_STATE_COPY_SOURCE, 0);
        if (direct) { bdx_buffer_use(encoder, buffer, D3D12_RESOURCE_STATE_COPY_DEST, 0); }
    }
    bdx_barriers_flush(encoder);
    uint32_t copies = volume ? 1u : depth;
    for (uint32_t index = 0; index < copies; index++) {
        UINT subresource = bdx_subresource(texture, region->mipLevel, volume ? 0u : region->z + index, 0);
        D3D12_TEXTURE_COPY_LOCATION texels = bdx_location_subresource(texture, subresource);
        D3D12_TEXTURE_COPY_LOCATION footprint = bdx_location_footprint(staged, base + index * stride, format, region->width, volume ? rows : region->height, volume ? depth : 1u, pitch);
        if (upload) {
            D3D12_BOX box = {.left = 0, .top = 0, .front = 0, .right = region->width, .bottom = region->height, .back = volume ? depth : 1u};
            ID3D12GraphicsCommandList_CopyTextureRegion(encoder->list, &texels, region->x, region->y, volume ? region->z : 0u, &footprint, &box);
        } else {
            D3D12_BOX box = {
                .left = region->x,
                .top = region->y,
                .front = volume ? region->z : 0u,
                .right = region->x + region->width,
                .bottom = region->y + region->height,
                .back = volume ? region->z + depth : 1u,
            };
            ID3D12GraphicsCommandList_CopyTextureRegion(encoder->list, &footprint, 0, 0, 0, &texels, &box);
        }
    }
    if (!upload && !direct) {
        bdx_transition(encoder, staged, 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_COPY_SOURCE);
        bdx_buffer_use(encoder, buffer, D3D12_RESOURCE_STATE_COPY_DEST, 0);
        bdx_barriers_flush(encoder);
        for (uint32_t slice = 0; slice < depth; slice++) {
            for (uint32_t row = 0; row < region->height; row++) {
                ID3D12GraphicsCommandList_CopyBufferRegion(encoder->list, buffer->resource, layout->offset + slice * image + (uint64_t)row * layout->bytesPerRow, staged, slice * stride + (uint64_t)row * pitch, rowBytes);
            }
        }
    }
    return true;
}

static void bdx_encode_render_begin(BdxEncoder* encoder, const BdxPass* pass) {
    const BtrcGpuRenderPassDescriptor* descriptor = &pass->descriptor;
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        bdx_texture_use(encoder, color->texture, color->mipLevel, 1, bdx_volume(color->texture) ? 0u : color->layer, 1, D3D12_RESOURCE_STATE_RENDER_TARGET, 0);
    }
    BtrcGpuTexture* depth = descriptor->depthStencil.texture;
    if (depth != NULL) { bdx_texture_use(encoder, depth, 0, 1, 0, 1, D3D12_RESOURCE_STATE_DEPTH_WRITE, 0); }
    bdx_barriers_flush(encoder);
    ID3D12GraphicsCommandList* list = encoder->list;
    ID3D12GraphicsCommandList_OMSetRenderTargets(list, descriptor->colorCount, descriptor->colorCount > 0 ? pass->colors : NULL, FALSE, depth != NULL ? &pass->depth : NULL);
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        if (descriptor->colors[index].load == BTRC_GPU_LOAD_CLEAR) { ID3D12GraphicsCommandList_ClearRenderTargetView(list, pass->colors[index], descriptor->colors[index].clear, 0, NULL); }
    }
    if (depth != NULL) {
        D3D12_CLEAR_FLAGS flags = 0;
        if (descriptor->depthStencil.depthLoad == BTRC_GPU_LOAD_CLEAR) { flags |= D3D12_CLEAR_FLAG_DEPTH; }
        if (depth->format->stencil && descriptor->depthStencil.stencilLoad == BTRC_GPU_LOAD_CLEAR) { flags |= D3D12_CLEAR_FLAG_STENCIL; }
        if (flags != 0) { ID3D12GraphicsCommandList_ClearDepthStencilView(list, pass->depth, flags, descriptor->depthStencil.clearDepth, (UINT8)(descriptor->depthStencil.clearStencil & 0xFFu), 0, NULL); }
    }
    D3D12_VIEWPORT viewport = {0.0f, 0.0f, (float)pass->width, (float)pass->height, 0.0f, 1.0f};
    D3D12_RECT scissor = {0, 0, (LONG)pass->width, (LONG)pass->height};
    ID3D12GraphicsCommandList_RSSetViewports(list, 1, &viewport);
    ID3D12GraphicsCommandList_RSSetScissorRects(list, 1, &scissor);
    ID3D12GraphicsCommandList_OMSetStencilRef(list, 0);
    encoder->pass = pass;
    memset(encoder->vertexBuffers, 0, sizeof encoder->vertexBuffers);
    encoder->indexBuffer = NULL;
}

/* Resolves the pass's multisampled colors into their single-sample twins. */
static void bdx_encode_render_end(BdxEncoder* encoder) {
    const BdxPass* pass = encoder->pass;
    encoder->pass = NULL;
    if (pass == NULL) { return; }
    const BtrcGpuRenderPassDescriptor* descriptor = &pass->descriptor;
    bool any = false;
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        if (color->resolve == NULL) { continue; }
        bdx_texture_use(encoder, color->texture, 0, 1, color->layer, 1, D3D12_RESOURCE_STATE_RESOLVE_SOURCE, 0);
        bdx_texture_use(encoder, color->resolve, 0, 1, 0, 1, D3D12_RESOURCE_STATE_RESOLVE_DEST, 0);
        any = true;
    }
    if (!any) { return; }
    bdx_barriers_flush(encoder);
    for (uint32_t index = 0; index < descriptor->colorCount; index++) {
        const BtrcGpuColorAttachment* color = &descriptor->colors[index];
        if (color->resolve == NULL) { continue; }
        ID3D12GraphicsCommandList_ResolveSubresource(encoder->list, color->resolve->resource, 0, color->texture->resource, bdx_subresource(color->texture, 0, color->layer, 0), color->texture->format->typed);
    }
}

static bool bdx_encode_draw(BdxEncoder* encoder, const BdxCommand* command, BtrcGpuError* error) {
    const BdxCall* call = &command->u.draw.call;
    BtrcGpuPipeline* pipeline = call->pipeline;
    bool indexed = command->u.draw.indexed;
    ID3D12GraphicsCommandList* list = encoder->list;
    bdx_call_barriers(encoder, call);
    for (uint32_t index = 0; index < pipeline->vertexBufferCount; index++) { bdx_buffer_use(encoder, encoder->vertexBuffers[index], D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER, 0); }
    if (indexed) { bdx_buffer_use(encoder, encoder->indexBuffer, D3D12_RESOURCE_STATE_INDEX_BUFFER, 0); }

    /* ExecuteIndirect reads the first vertex (or base vertex) and first
     * instance as root constants ahead of each draw's arguments, so the
     * caller's records are rearranged into scratch with two copies a draw. */
    ID3D12Resource* arguments = NULL;
    uint32_t argumentStride = indexed ? 28u : 24u;
    if (command->op == BDX_OP_DRAW_INDIRECT) {
        BtrcGpuBuffer* indirect = command->u.draw.indirect;
        uint32_t drawCount = command->u.draw.drawCount;
        arguments = bdx_scratch(encoder, (uint64_t)argumentStride * (drawCount > 0u ? drawCount : 1u), error);
        if (arguments == NULL) { return false; }
        bdx_buffer_use(encoder, indirect, D3D12_RESOURCE_STATE_COPY_SOURCE, 0);
        bdx_transition(encoder, arguments, 0, D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_COPY_DEST);
        bdx_barriers_flush(encoder);
        uint64_t recordBytes = indexed ? 20u : 16u;
        uint64_t firsts = indexed ? 12u : 8u;
        for (uint32_t draw = 0; draw < drawCount; draw++) {
            uint64_t from = command->u.draw.offset + (uint64_t)draw * command->u.draw.stride;
            uint64_t to = (uint64_t)draw * argumentStride;
            ID3D12GraphicsCommandList_CopyBufferRegion(list, arguments, to + 8u, indirect->resource, from, recordBytes);
            ID3D12GraphicsCommandList_CopyBufferRegion(list, arguments, to, indirect->resource, from + firsts, 8u);
        }
        bdx_transition(encoder, arguments, 0, D3D12_RESOURCE_STATE_COPY_DEST, D3D12_RESOURCE_STATE_INDIRECT_ARGUMENT);
    }
    bdx_barriers_flush(encoder);
    uint32_t first = indexed ? (uint32_t)command->u.draw.base : command->u.draw.first;
    if (!bdx_call_bind(encoder, call, first, command->u.draw.firstInstance, error)) { return false; }
    D3D12_VERTEX_BUFFER_VIEW views[BTRC_GPU_MAX_VERTEX_BUFFERS];
    memset(views, 0, sizeof views);
    for (uint32_t index = 0; index < pipeline->vertexBufferCount; index++) {
        BtrcGpuBuffer* buffer = encoder->vertexBuffers[index];
        if (buffer == NULL) { continue; }
        uint64_t offset = encoder->vertexOffsets[index];
        views[index].BufferLocation = buffer->address + offset;
        views[index].SizeInBytes = (UINT)(buffer->allocated > offset ? buffer->allocated - offset : 0u);
        views[index].StrideInBytes = pipeline->strides[index];
    }
    if (pipeline->vertexBufferCount > 0) { ID3D12GraphicsCommandList_IASetVertexBuffers(list, 0, pipeline->vertexBufferCount, views); }
    if (indexed && encoder->indexBuffer != NULL) {
        uint64_t offset = encoder->indexOffset;
        D3D12_INDEX_BUFFER_VIEW view = {
            .BufferLocation = encoder->indexBuffer->address + offset,
            .SizeInBytes = (UINT)(encoder->indexBuffer->allocated > offset ? encoder->indexBuffer->allocated - offset : 0u),
            .Format = encoder->indexFormat == BTRC_GPU_INDEX_UINT16 ? DXGI_FORMAT_R16_UINT : DXGI_FORMAT_R32_UINT,
        };
        ID3D12GraphicsCommandList_IASetIndexBuffer(list, &view);
    }
    if (command->op == BDX_OP_DRAW_INDIRECT) {
        if (command->u.draw.drawCount > 0) { ID3D12GraphicsCommandList_ExecuteIndirect(list, pipeline->drawSignatures[indexed ? 1 : 0], command->u.draw.drawCount, arguments, 0, NULL, 0); }
    } else if (indexed) {
        ID3D12GraphicsCommandList_DrawIndexedInstanced(list, command->u.draw.count, command->u.draw.instances, command->u.draw.first, command->u.draw.base, command->u.draw.firstInstance);
    } else {
        ID3D12GraphicsCommandList_DrawInstanced(list, command->u.draw.count, command->u.draw.instances, command->u.draw.first, command->u.draw.firstInstance);
    }
    return true;
}

static bool bdx_encode_mipmaps(BdxEncoder* encoder, const BdxCommand* command, BtrcGpuError* error) {
    BtrcGpuTexture* texture = command->u.mipmaps.texture;
    BtrcGpuDevice* device = encoder->device;
    ID3D12GraphicsCommandList* list = encoder->list;
    bool volume = bdx_volume(texture);
    bool array = texture->descriptor.dimension == BTRC_GPU_TEXTURE_2D_ARRAY;
    for (uint32_t mip = 1; mip < texture->mips; mip++) {
        uint32_t width = bdx_mip_extent(texture->descriptor.width, mip);
        uint32_t height = bdx_mip_extent(texture->descriptor.height, mip);
        uint32_t slices = volume ? bdx_mip_extent(texture->descriptor.depthOrLayers, mip) : texture->layers;
        bdx_texture_use(encoder, texture, mip - 1u, 1, 0, texture->layers, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, 0);
        bdx_texture_use(encoder, texture, mip, 1, 0, texture->layers, D3D12_RESOURCE_STATE_RENDER_TARGET, 0);
        bdx_barriers_flush(encoder);
        D3D12_CPU_DESCRIPTOR_HANDLE cpu;
        D3D12_GPU_DESCRIPTOR_HANDLE gpu;
        if (!bdx_descriptors(encoder, false, 1, &cpu, &gpu, error)) { return false; }
        /* A view of the level above alone, so the shader samples at LOD 0. */
        D3D12_SHADER_RESOURCE_VIEW_DESC srv;
        memset(&srv, 0, sizeof srv);
        srv.Format = texture->format->srv;
        srv.Shader4ComponentMapping = D3D12_DEFAULT_SHADER_4_COMPONENT_MAPPING;
        if (volume) {
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE3D;
            srv.Texture3D.MostDetailedMip = mip - 1u;
            srv.Texture3D.MipLevels = 1;
        } else if (array) {
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2DARRAY;
            srv.Texture2DArray.MostDetailedMip = mip - 1u;
            srv.Texture2DArray.MipLevels = 1;
            srv.Texture2DArray.ArraySize = texture->layers;
        } else {
            srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURE2D;
            srv.Texture2D.MostDetailedMip = mip - 1u;
            srv.Texture2D.MipLevels = 1;
        }
        ID3D12Device_CreateShaderResourceView(device->device, texture->resource, &srv, cpu);
        ID3D12GraphicsCommandList_SetGraphicsRootSignature(list, device->mipRoot);
        ID3D12GraphicsCommandList_SetPipelineState(list, command->u.mipmaps.state);
        ID3D12GraphicsCommandList_IASetPrimitiveTopology(list, D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        ID3D12GraphicsCommandList_SetGraphicsRootDescriptorTable(list, 1, gpu);
        D3D12_VIEWPORT viewport = {0.0f, 0.0f, (float)width, (float)height, 0.0f, 1.0f};
        D3D12_RECT scissor = {0, 0, (LONG)width, (LONG)height};
        ID3D12GraphicsCommandList_RSSetViewports(list, 1, &viewport);
        ID3D12GraphicsCommandList_RSSetScissorRects(list, 1, &scissor);
        for (uint32_t slice = 0; slice < slices; slice++) {
            D3D12_CPU_DESCRIPTOR_HANDLE target;
            if (!bdx_texture_target(texture, slice, mip, &target, error)) { return false; }
            ID3D12GraphicsCommandList_OMSetRenderTargets(list, 1, &target, FALSE, NULL);
            float constants[4] = {1.0f / (float)width, 1.0f / (float)height, volume ? ((float)slice + 0.5f) / (float)slices : (float)slice, 0.0f};
            ID3D12GraphicsCommandList_SetGraphicsRoot32BitConstants(list, 0, 4, constants, 0);
            ID3D12GraphicsCommandList_DrawInstanced(list, 3, 1, 0, 0);
        }
    }
    /* The next call sets its own root signature and pipeline. */
    encoder->pipeline = NULL;
    return true;
}

static bool bdx_encode(BdxEncoder* encoder, BtrcGpuError* error) {
    BtrcGpuBatch* batch = encoder->batch;
    ID3D12GraphicsCommandList* list = encoder->list;
    for (uint32_t index = 0; index < batch->commandCount; index++) {
        const BdxCommand* command = &batch->commands[index];
        switch (command->op) {
            case BDX_OP_DISPATCH:
            case BDX_OP_DISPATCH_INDIRECT:
                if (!bdx_encode_dispatch(encoder, command, error)) { return false; }
                break;
            case BDX_OP_COPY_BUFFER:
                if (!bdx_encode_copy_buffer(encoder, command, error)) { return false; }
                break;
            case BDX_OP_COPY_TEXTURE: bdx_encode_copy_texture(encoder, command); break;
            case BDX_OP_BUFFER_TO_TEXTURE:
            case BDX_OP_TEXTURE_TO_BUFFER:
                if (!bdx_encode_texels(encoder, command, error)) { return false; }
                break;
            case BDX_OP_RENDER_BEGIN: bdx_encode_render_begin(encoder, command->u.pass); break;
            case BDX_OP_RENDER_END: bdx_encode_render_end(encoder); break;
            case BDX_OP_VIEWPORT: {
                D3D12_VIEWPORT viewport = {command->u.viewport.x, command->u.viewport.y, command->u.viewport.width, command->u.viewport.height, command->u.viewport.minDepth, command->u.viewport.maxDepth};
                ID3D12GraphicsCommandList_RSSetViewports(list, 1, &viewport);
                break;
            }
            case BDX_OP_SCISSOR: {
                D3D12_RECT rect = {(LONG)command->u.scissor.x, (LONG)command->u.scissor.y, (LONG)(command->u.scissor.x + command->u.scissor.width), (LONG)(command->u.scissor.y + command->u.scissor.height)};
                ID3D12GraphicsCommandList_RSSetScissorRects(list, 1, &rect);
                break;
            }
            case BDX_OP_STENCIL_REFERENCE: ID3D12GraphicsCommandList_OMSetStencilRef(list, command->u.reference); break;
            case BDX_OP_VERTEX_BUFFER:
                if (command->u.vertex.index < BTRC_GPU_MAX_VERTEX_BUFFERS) {
                    encoder->vertexBuffers[command->u.vertex.index] = command->u.vertex.buffer;
                    encoder->vertexOffsets[command->u.vertex.index] = command->u.vertex.offset;
                }
                break;
            case BDX_OP_INDEX_BUFFER:
                encoder->indexBuffer = command->u.vertex.buffer;
                encoder->indexOffset = command->u.vertex.offset;
                encoder->indexFormat = command->u.vertex.format;
                break;
            case BDX_OP_DRAW:
            case BDX_OP_DRAW_INDEXED:
            case BDX_OP_DRAW_INDIRECT:
                if (!bdx_encode_draw(encoder, command, error)) { return false; }
                break;
            case BDX_OP_PRESENT: bdx_texture_use_all(encoder, command->u.present.texture, D3D12_RESOURCE_STATE_PRESENT, 0); break;
            case BDX_OP_MIPMAPS:
                if (!bdx_encode_mipmaps(encoder, command, error)) { return false; }
                break;
            default: break;
        }
    }
    bdx_barriers_flush(encoder);
    return true;
}

/* ------------------------------------------------------------------ */
/* Submission and retirement                                           */
/* ------------------------------------------------------------------ */

/* A command allocator and list no submission is using, reset for recording. */
static BdxCommands* bdx_commands_take(BtrcGpuDevice* device, BtrcGpuError* error) {
    BdxCommands* commands = device->freeCommands;
    if (commands != NULL) {
        device->freeCommands = commands->next;
        commands->next = NULL;
        HRESULT result = ID3D12CommandAllocator_Reset(commands->allocator);
        if (SUCCEEDED(result)) { result = ID3D12GraphicsCommandList_Reset(commands->list, commands->allocator, NULL); }
        if (!bdx_check(device, result, "ID3D12GraphicsCommandList::Reset", error)) {
            ID3D12GraphicsCommandList_Release(commands->list);
            ID3D12CommandAllocator_Release(commands->allocator);
            free(commands);
            return NULL;
        }
        return commands;
    }
    commands = calloc(1, sizeof *commands);
    if (commands == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory creating a command list");
        return NULL;
    }
    HRESULT result = ID3D12Device_CreateCommandAllocator(device->device, D3D12_COMMAND_LIST_TYPE_DIRECT, &bdx_IID_ID3D12CommandAllocator, (void**)&commands->allocator);
    if (!bdx_check(device, result, "ID3D12Device::CreateCommandAllocator", error)) {
        free(commands);
        return NULL;
    }
    result = ID3D12Device_CreateCommandList(device->device, 0, D3D12_COMMAND_LIST_TYPE_DIRECT, commands->allocator, NULL, &bdx_IID_ID3D12GraphicsCommandList, (void**)&commands->list);
    if (!bdx_check(device, result, "ID3D12Device::CreateCommandList", error)) {
        ID3D12CommandAllocator_Release(commands->allocator);
        free(commands);
        return NULL;
    }
    return commands;
}

/* Gives back everything a batch holds: recycled chunks, descriptor heaps and
 * the command list go to the device, references are dropped. */
static void bdx_batch_release(BtrcGpuBatch* batch) {
    BtrcGpuDevice* device = batch->device;
    for (uint32_t index = 0; index < batch->commandCount; index++) { bdx_command_free(&batch->commands[index]); }
    free(batch->commands);
    for (uint32_t index = 0; index < batch->objectCount; index++) { bdx_object_unuse(batch->objects[index]); }
    free(batch->objects);
    while (batch->chunks != NULL) {
        BdxChunk* chunk = batch->chunks;
        batch->chunks = chunk->next;
        if (chunk->size == BDX_CHUNK_SIZE) {
            chunk->used = 0;
            chunk->next = device->freeChunks;
            device->freeChunks = chunk;
        } else {
            bdx_chunk_free(device, chunk);
        }
    }
    BdxPage** lists[2] = {&batch->viewPages, &batch->samplerPages};
    BdxPage** frees[2] = {&device->freeViewPages, &device->freeSamplerPages};
    for (uint32_t kind = 0; kind < 2; kind++) {
        while (*lists[kind] != NULL) {
            BdxPage* page = *lists[kind];
            *lists[kind] = page->next;
            page->next = *frees[kind];
            *frees[kind] = page;
        }
    }
    for (uint32_t index = 0; index < batch->scratchCount; index++) { ID3D12Resource_Release(batch->scratch[index]); }
    free(batch->scratch);
    bdx_memory_remove(device, batch->scratchBytes);
    if (batch->recorded != NULL) {
        batch->recorded->next = device->freeCommands;
        device->freeCommands = batch->recorded;
    }
    free(batch);
}

/* Unlinks a submitted batch whose work completed and releases it. */
static void bdx_batch_retire(BtrcGpuBatch* batch) {
    BtrcGpuDevice* device = batch->device;
    BtrcGpuBatch** link = &device->pendingHead;
    BtrcGpuBatch* previous = NULL;
    while (*link != NULL && *link != batch) {
        previous = *link;
        link = &(*link)->next;
    }
    if (*link == batch) {
        *link = batch->next;
        if (device->pendingTail == batch) { device->pendingTail = previous; }
    }
    if (batch->execRecord != NULL) {
        bdx_exec_record_complete(batch->execRecord, atomic_load(&device->lost));
        bdx_exec_record_release(batch->execRecord);
    }
    bdx_batch_release(batch);
}

/* Retires every submitted batch the fence has passed. */
static void bdx_collect(BtrcGpuDevice* device) {
    if (device->pendingHead == NULL) {
        bdx_reap_zombies(device, false);
        return;
    }
    uint64_t completed = 0;
    if (!bdx_completed(device, &completed)) { return; }
    while (device->pendingHead != NULL && device->pendingHead->value <= completed) { bdx_batch_retire(device->pendingHead); }
    bdx_reap_zombies(device, false);
}

static void bdx_batch_discard(BtrcGpuBatch* batch) {
    if (batch == NULL) { return; }
    bdx_batch_release(batch);
}

/* The texture states an encoding started from, put back when the list it
 * produced is never executed. */
typedef struct BdxSaved {
    BtrcGpuTexture* texture;
    BdxTrack* tracks;
} BdxSaved;

static void bdx_tracks_free(BdxSaved* saved, uint32_t count) {
    for (uint32_t index = 0; index < count; index++) { free(saved[index].tracks); }
    free(saved);
}

static bool bdx_tracks_save(BtrcGpuBatch* batch, BdxSaved** saved, uint32_t* count, BtrcGpuError* error) {
    *saved = NULL;
    *count = 0;
    uint32_t textures = 0;
    for (uint32_t index = 0; index < batch->objectCount; index++) { textures += batch->objects[index]->kind == BDX_KIND_TEXTURE ? 1u : 0u; }
    if (textures == 0) { return true; }
    BdxSaved* records = calloc(textures, sizeof *records);
    if (records == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory submitting a batch");
        return false;
    }
    uint32_t filled = 0;
    for (uint32_t index = 0; index < batch->objectCount; index++) {
        if (batch->objects[index]->kind != BDX_KIND_TEXTURE) { continue; }
        BtrcGpuTexture* texture = (BtrcGpuTexture*)(void*)batch->objects[index];
        size_t bytes = (size_t)texture->mips * texture->layers * sizeof *texture->tracks;
        records[filled].texture = texture;
        records[filled].tracks = malloc(bytes);
        if (records[filled].tracks == NULL) {
            bdx_tracks_free(records, filled);
            bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory submitting a batch");
            return false;
        }
        memcpy(records[filled].tracks, texture->tracks, bytes);
        filled++;
    }
    *saved = records;
    *count = filled;
    return true;
}

static void bdx_tracks_restore(BdxSaved* saved, uint32_t count) {
    for (uint32_t index = 0; index < count; index++) {
        BtrcGpuTexture* texture = saved[index].texture;
        memcpy(texture->tracks, saved[index].tracks, (size_t)texture->mips * texture->layers * sizeof *texture->tracks);
    }
    bdx_tracks_free(saved, count);
}

static BtrcGpuFence* bdx_batch_submit(BtrcGpuBatch* batch, BtrcGpuError* error) {
    BtrcGpuDevice* device = batch->device;
    bdx_collect(device);
    if (atomic_load(&device->lost)) {
        bdx_lost(device, error);
        bdx_batch_release(batch);
        return NULL;
    }
    BtrcGpuFence* fence = calloc(1, sizeof *fence);
    if (fence == NULL) {
        bdx_fail(error, BTRC_GPU_OUT_OF_MEMORY, "Direct3D 12: out of memory submitting a batch");
        bdx_batch_release(batch);
        return NULL;
    }
    batch->recorded = bdx_commands_take(device, error);
    if (batch->recorded == NULL) {
        free(fence);
        bdx_batch_release(batch);
        return NULL;
    }
    BdxSaved* saved = NULL;
    uint32_t savedCount = 0;
    if (!bdx_tracks_save(batch, &saved, &savedCount, error)) {
        free(fence);
        bdx_batch_release(batch);
        return NULL;
    }
    BdxEncoder encoder;
    memset(&encoder, 0, sizeof encoder);
    encoder.batch = batch;
    encoder.device = device;
    encoder.list = batch->recorded->list;
    encoder.encoding = ++device->encodings;
    bool encoded = bdx_encode(&encoder, error);
    HRESULT result = ID3D12GraphicsCommandList_Close(encoder.list);
    if (!encoded || !bdx_check(device, result, "ID3D12GraphicsCommandList::Close", error)) {
        /* The list never runs: the textures keep the states they had. */
        bdx_tracks_restore(saved, savedCount);
        free(fence);
        bdx_batch_release(batch);
        return NULL;
    }
    bdx_tracks_free(saved, savedCount);
    bool telemetry = btrcGpuTelemetryIsActive();
    uint64_t submitNs = telemetry ? bdx_now_ns() : 0u;
    ID3D12CommandList* lists[1] = {(ID3D12CommandList*)(void*)encoder.list};
    ID3D12CommandQueue_ExecuteCommandLists(device->queue, 1, lists);
    for (uint32_t index = 0; index < batch->commandCount; index++) {
        if (batch->commands[index].op == BDX_OP_PRESENT) { bdx_surface_presented(batch->commands[index].u.present.surface); }
    }
    uint64_t value = (uint64_t)atomic_load(&device->submitted) + 1u;
    result = ID3D12CommandQueue_Signal(device->queue, device->fence, value);
    bool signaled = bdx_check(device, result, "ID3D12CommandQueue::Signal", error);
    /* Without a signal the list may still run: the batch then stays pending
     * until the device closes. */
    batch->value = signaled ? value : UINT64_MAX;
    if (device->pendingTail != NULL) {
        device->pendingTail->next = batch;
    } else {
        device->pendingHead = batch;
    }
    device->pendingTail = batch;
    if (!signaled) {
        free(fence);
        return NULL;
    }
    atomic_store(&device->submitted, value);
    if (telemetry) {
        batch->execRecord = bdx_exec_record_create(submitNs);
        fence->execRecord = batch->execRecord;
    }
    fence->device = device;
    fence->value = value;
    return fence;
}

/* ------------------------------------------------------------------ */
/* Fences                                                              */
/* ------------------------------------------------------------------ */

static BtrcGpuFenceState bdx_fence_state(BtrcGpuFence* fence) {
    uint64_t completed = 0;
    if (!bdx_completed(fence->device, &completed)) {
        bdx_exec_record_complete(fence->execRecord, true);
        return BTRC_GPU_FENCE_FAILED;
    }
    if (completed < fence->value) { return BTRC_GPU_FENCE_PENDING; }
    bdx_exec_record_complete(fence->execRecord, false);
    return BTRC_GPU_FENCE_SIGNALED;
}

static BtrcGpuFenceState bdx_fence_wait(BtrcGpuFence* fence, uint64_t timeoutNanoseconds, BtrcGpuError* error) {
    BtrcGpuFenceState state = bdx_wait_value(fence->device, fence->value, timeoutNanoseconds, error);
    if (state != BTRC_GPU_FENCE_PENDING) { bdx_exec_record_complete(fence->execRecord, state == BTRC_GPU_FENCE_FAILED); }
    return state;
}

static void bdx_fence_destroy(BtrcGpuFence* fence) {
    if (fence == NULL) { return; }
    bdx_exec_record_release(fence->execRecord);
    free(fence);
}
