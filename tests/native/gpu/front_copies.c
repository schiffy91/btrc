/* Buffers, textures and the copies between them: the front's bounds and
 * usage rules, and data that survives a round trip through the fake, which
 * executes copies at submit. Also host memory wrapped without a copy, mapped
 * files on both of their paths, and the vendor GEMM checks.
 *
 * argv[1] names a scratch file this program may create and overwrite. */
#if !defined(_POSIX_C_SOURCE)
#define _POSIX_C_SOURCE 200809L
#endif

#include "front_test.h"

#include <unistd.h>

static void test_buffer_copies(BtrcGpuDevice* device) {
    BtrcGpuBuffer* upload = front_new_buffer(device, 64u, 0u, BTRC_GPU_STORAGE_UPLOAD);
    BtrcGpuBuffer* held = front_new_buffer(device, 64u, BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE | BTRC_GPU_BUFFER_COPY_DESTINATION, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBuffer* readback = front_new_buffer(device, 64u, 0u, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBuffer* storageOnly = front_new_buffer(device, 64u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_DEVICE);
    BtrcGpuBatch* batch = front_new_batch(device);
    unsigned char* bytes = (unsigned char*)btrc_gpu_buffer_contents(upload);
    unsigned char* result;
    CHECK(btrc_gpu_buffer_size(held) == 64u && btrc_gpu_buffer_storage(held) == BTRC_GPU_STORAGE_DEVICE);
    CHECK(btrc_gpu_buffer_size(NULL) == 0u && btrc_gpu_buffer_storage(NULL) == 0u);
    /* DEVICE storage has no host address. */
    CHECK(bytes != NULL && btrc_gpu_buffer_contents(held) == NULL && btrc_gpu_buffer_contents(NULL) == NULL);
    for (uint32_t index = 0u; index < 64u; index++) { bytes[index] = (unsigned char)(index + 1u); }
    btrc_gpu_buffer_did_modify(upload, 0u, 64u);
    CHECK(btrc_gpu_fake_call_count("buffer_did_modify") == 1u);
    /* A range outside the buffer, and a DEVICE buffer, tell the backend nothing. */
    btrc_gpu_buffer_did_modify(upload, 60u, 8u);
    btrc_gpu_buffer_did_modify(held, 0u, 8u);
    CHECK(btrc_gpu_fake_call_count("buffer_did_modify") == 1u);

    /* Staging storage implies its copy role; nothing else does. */
    ACCEPTED(btrc_gpu_batch_copy_buffer(batch, upload, 0u, held, 0u, 64u, &error_));
    ACCEPTED(btrc_gpu_batch_copy_buffer(batch, held, 8u, readback, 0u, 32u, &error_));
    ACCEPTED(btrc_gpu_batch_copy_buffer(batch, held, 0u, held, 32u, 32u, &error_));
    REJECTED(btrc_gpu_batch_copy_buffer(batch, storageOnly, 0u, readback, 0u, 8u, &error_), "copy-source usage");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, upload, 0u, storageOnly, 0u, 8u, &error_), "copy-destination usage");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, readback, 0u, held, 0u, 8u, &error_), "copy-source usage");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, upload, 0u, held, 0u, 0u, &error_), "does not fit");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, upload, 60u, held, 0u, 8u, &error_), "does not fit");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, upload, 0u, held, 60u, 8u, &error_), "does not fit");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, upload, UINT64_MAX, held, 0u, 8u, &error_), "does not fit");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, held, 0u, held, 16u, 32u, &error_), "overlaps itself");
    REJECTED(btrc_gpu_batch_copy_buffer(batch, NULL, 0u, held, 0u, 8u, &error_), "source and a destination");
    CHECK(front_run_batch(batch));
    result = (unsigned char*)btrc_gpu_buffer_contents(readback);
    CHECK(result != NULL && result[0] == 9u && result[31] == 40u && result[32] == 0u);

    REJECTED(btrc_gpu_buffer_create(device, &(BtrcGpuBufferDescriptor){0u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "empty"}, &error_) != NULL, "empty");
    REJECTED(btrc_gpu_buffer_create(device, &(BtrcGpuBufferDescriptor){16u, 1u << 9, BTRC_GPU_STORAGE_SHARED, "badUsage"}, &error_) != NULL, "badUsage");
    REJECTED(btrc_gpu_buffer_create(device, &(BtrcGpuBufferDescriptor){16u, BTRC_GPU_BUFFER_STORAGE, 7u, "badStorage"}, &error_) != NULL, "badStorage");
    btrc_gpu_buffer_destroy(upload);
    btrc_gpu_buffer_destroy(held);
    btrc_gpu_buffer_destroy(readback);
    btrc_gpu_buffer_destroy(storageOnly);
    btrc_gpu_buffer_destroy(NULL);
    printf("PASS buffer copies\n");
}

static BtrcGpuTextureRegion region_of(BtrcGpuTexture* texture, uint32_t x, uint32_t y, uint32_t z, uint32_t width, uint32_t height, uint32_t depth) {
    BtrcGpuTextureRegion region;
    memset(&region, 0, sizeof region);
    region.texture = texture;
    region.x = x;
    region.y = y;
    region.z = z;
    region.width = width;
    region.height = height;
    region.depth = depth;
    return region;
}

static void test_texture_copies(BtrcGpuDevice* device) {
    uint32_t every = BTRC_GPU_TEXTURE_SAMPLED | BTRC_GPU_TEXTURE_COPY_SOURCE | BTRC_GPU_TEXTURE_COPY_DESTINATION;
    BtrcGpuTexture* layers = front_new_texture(device, BTRC_GPU_TEXTURE_2D_ARRAY, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 3u, 2u, every);
    BtrcGpuTexture* flat = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 3u, 1u, every);
    BtrcGpuTexture* sampledOnly = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 4u, 3u, 1u, BTRC_GPU_TEXTURE_SAMPLED);
    BtrcGpuTexture* floats = front_new_texture(device, BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA32_FLOAT, 4u, 3u, 1u, every);
    BtrcGpuTextureDescriptor described;
    BtrcGpuTextureDescriptor mipped = front_texture_descriptor(BTRC_GPU_TEXTURE_2D, BTRC_GPU_FORMAT_RGBA8_UNORM, 8u, 8u, 1u, every);
    BtrcGpuTexture* pyramid;
    BtrcGpuError error;
    /* Rows of 4 texels (16 bytes) held 20 bytes apart, images 4 rows apart. */
    BtrcGpuTexelLayout padded = {8u, 20u, 4u};
    BtrcGpuTexelLayout tight = {0u, 16u, 0u};
    BtrcGpuBuffer* upload = front_new_buffer(device, 8u + 20u * 4u * 2u, 0u, BTRC_GPU_STORAGE_UPLOAD);
    BtrcGpuBuffer* readback = front_new_buffer(device, 16u * 3u, 0u, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch = front_new_batch(device);
    unsigned char* bytes = (unsigned char*)btrc_gpu_buffer_contents(upload);
    unsigned char* result;
    BtrcGpuTextureRegion both = region_of(layers, 0u, 0u, 0u, 4u, 3u, 2u);
    BtrcGpuTextureRegion second = region_of(layers, 0u, 0u, 1u, 4u, 3u, 1u);
    BtrcGpuTextureRegion whole = region_of(flat, 0u, 0u, 0u, 4u, 3u, 1u);
    BtrcGpuTextureRegion outside = region_of(flat, 2u, 0u, 0u, 4u, 3u, 1u);
    BtrcGpuTextureRegion thirdLayer = region_of(layers, 0u, 0u, 2u, 4u, 3u, 1u);
    BtrcGpuTextureRegion unreadable = region_of(sampledOnly, 0u, 0u, 0u, 4u, 3u, 1u);
    BtrcGpuTextureRegion otherFormat = region_of(floats, 0u, 0u, 0u, 4u, 3u, 1u);
    BtrcGpuTextureRegion smaller = region_of(flat, 0u, 0u, 0u, 2u, 3u, 1u);

    btrc_gpu_texture_describe(layers, &described);
    CHECK(described.dimension == BTRC_GPU_TEXTURE_2D_ARRAY && described.width == 4u && described.depthOrLayers == 2u && described.label == NULL);
    /* Texel (column, row) of layer L holds L * 100 + row * 10 + column. */
    for (uint32_t layer = 0u; layer < 2u; layer++) {
        for (uint32_t row = 0u; row < 3u; row++) {
            for (uint32_t column = 0u; column < 4u; column++) { bytes[8u + (layer * 4u + row) * 20u + column * 4u] = (unsigned char)(layer * 100u + row * 10u + column); }
        }
    }
    ACCEPTED(btrc_gpu_batch_copy_buffer_to_texture(batch, upload, &padded, &both, &error_));
    ACCEPTED(btrc_gpu_batch_copy_texture(batch, &second, &whole, &error_));
    ACCEPTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &tight, &error_));

    REJECTED(btrc_gpu_batch_copy_texture(batch, &second, &outside, &error_), "lies outside its texture");
    REJECTED(btrc_gpu_batch_copy_texture(batch, &thirdLayer, &whole, &error_), "lies outside its texture");
    REJECTED(btrc_gpu_batch_copy_texture(batch, &unreadable, &whole, &error_), "copy-source usage");
    REJECTED(btrc_gpu_batch_copy_texture(batch, &whole, &unreadable, &error_), "copy-destination usage");
    REJECTED(btrc_gpu_batch_copy_texture(batch, &otherFormat, &whole, &error_), "one size and format");
    REJECTED(btrc_gpu_batch_copy_texture(batch, &second, &smaller, &error_), "one size and format");
    REJECTED(btrc_gpu_batch_copy_texture(batch, &second, &second, &error_), "overlapping layers");
    REJECTED(btrc_gpu_batch_copy_texture(batch, NULL, &whole, &error_), "source region");
    /* A layout that cannot hold the region, and a buffer that cannot hold the layout. */
    REJECTED(btrc_gpu_batch_copy_buffer_to_texture(batch, upload, &(BtrcGpuTexelLayout){0u, 12u, 3u}, &whole, &error_), "too small");
    REJECTED(btrc_gpu_batch_copy_buffer_to_texture(batch, upload, &(BtrcGpuTexelLayout){0u, 16u, 2u}, &whole, &error_), "too small");
    REJECTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &both, readback, &tight, &error_), "bytes at byte 0 of a buffer that holds 48");
    REJECTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, &(BtrcGpuTexelLayout){4u, 16u, 3u}, &error_), "of a buffer that holds 48");
    REJECTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, upload, &tight, &error_), "copy-destination usage");
    REJECTED(btrc_gpu_batch_copy_buffer_to_texture(batch, readback, &tight, &whole, &error_), "copy-source usage");
    REJECTED(btrc_gpu_batch_copy_texture_to_buffer(batch, &whole, readback, NULL, &error_), "texel layout");

    CHECK(front_run_batch(batch));
    result = (unsigned char*)btrc_gpu_buffer_contents(readback);
    /* The second layer, read back row-tight. */
    CHECK(result[0] == 100u && result[4] == 101u && result[16] == 110u && result[32 + 12] == 123u);

    /* Mipmaps: nothing to do for one level; linear filtering needs a float format. */
    batch = front_new_batch(device);
    ACCEPTED(btrc_gpu_batch_generate_mipmaps(batch, flat, &error_));
    CHECK(btrc_gpu_fake_call_count("batch_generate_mipmaps") == 0u);
    mipped.mipLevels = 4u;
    pyramid = btrc_gpu_texture_create(device, &mipped, &error);
    CHECK(pyramid != NULL);
    ACCEPTED(btrc_gpu_batch_generate_mipmaps(batch, pyramid, &error_));
    CHECK(btrc_gpu_fake_call_count("batch_generate_mipmaps") == 1u);
    REJECTED(btrc_gpu_batch_generate_mipmaps(batch, NULL, &error_), "needs a texture");
    btrc_gpu_batch_discard(batch);

    CHECK(btrc_gpu_format_texel_size(BTRC_GPU_FORMAT_UNDEFINED) == 0u && btrc_gpu_format_texel_size(BTRC_GPU_FORMAT_R8_UNORM) == 1u);
    CHECK(btrc_gpu_format_texel_size(BTRC_GPU_FORMAT_RGBA16_FLOAT) == 8u && btrc_gpu_format_texel_size(BTRC_GPU_FORMAT_RGBA32_FLOAT) == 16u && btrc_gpu_format_texel_size(99u) == 0u);
    btrc_gpu_texture_destroy(pyramid);
    btrc_gpu_texture_destroy(layers);
    btrc_gpu_texture_destroy(flat);
    btrc_gpu_texture_destroy(sampledOnly);
    btrc_gpu_texture_destroy(floats);
    btrc_gpu_texture_destroy(NULL);
    btrc_gpu_buffer_destroy(upload);
    btrc_gpu_buffer_destroy(readback);
    printf("PASS texture copies\n");
}

static int released = 0;

static void count_release(void* bytes, uint64_t size, void* context) {
    (void)bytes;
    (void)size;
    *(int*)context += 1;
}

static void test_wrap_host(BtrcGpuDevice* plain, BtrcGpuDevice* sharing) {
    static unsigned char memory[256];
    BtrcGpuBufferDescriptor descriptor = {sizeof memory, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED, "wrapped"};
    BtrcGpuBuffer* buffer = NULL;
    /* Without the feature the bytes stay the caller's: no release. */
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_buffer_wrap_host(plain, &descriptor, memory, count_release, &released, &error_) != NULL, "without a copy");
    REJECTED(btrc_gpu_buffer_wrap_host(sharing, &descriptor, NULL, count_release, &released, &error_) != NULL, "wrapped");
    CHECK(released == 0);
    ACCEPTED((buffer = btrc_gpu_buffer_wrap_host(sharing, &descriptor, memory, count_release, &released, &error_)) != NULL);
    /* The buffer's bytes are the host's bytes. */
    CHECK(btrc_gpu_buffer_contents(buffer) == memory && btrc_gpu_buffer_size(buffer) == sizeof memory);
    CHECK(released == 0);
    btrc_gpu_buffer_destroy(buffer);
    CHECK(released == 1);
    printf("PASS wrap host\n");
}

static const BtrcGpuBindingDescriptor file_bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"table", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, 16u, 4u},
};

static const BtrcGpuBindingDescriptor writing_bindings[] = {
    {"uniforms", 0u, BTRC_GPU_BINDING_UNIFORM_BLOCK, BTRC_GPU_ACCESS_READ, 0u, 0u, 0u, 0u, BTRC_GPU_NO_LENGTH, 32u},
    {"table", 1u, BTRC_GPU_BINDING_BUFFER, BTRC_GPU_ACCESS_READ_WRITE, 0u, 0u, 0u, 0u, 16u, 4u},
};

/* Reads `count` bytes of a buffer through a READBACK copy. */
static void read_back(BtrcGpuDevice* device, BtrcGpuBuffer* buffer, uint64_t offset, unsigned char* destination, uint64_t count) {
    BtrcGpuBuffer* readback = front_new_buffer(device, count, 0u, BTRC_GPU_STORAGE_READBACK);
    BtrcGpuBatch* batch = front_new_batch(device);
    ACCEPTED(btrc_gpu_batch_copy_buffer(batch, buffer, offset, readback, 0u, count, &error_));
    CHECK(front_run_batch(batch));
    memcpy(destination, btrc_gpu_buffer_contents(readback), (size_t)count);
    btrc_gpu_buffer_destroy(readback);
}

static void test_map_file(BtrcGpuDevice* plain, BtrcGpuDevice* sharing, const char* path) {
    uint64_t page = (uint64_t)sysconf(_SC_PAGESIZE);
    uint64_t length = page * 3u + 100u;
    uint32_t usage = BTRC_GPU_BUFFER_STORAGE | BTRC_GPU_BUFFER_COPY_SOURCE;
    static BtrcGpuShaderDescriptor reads;
    static BtrcGpuShaderDescriptor writes;
    BtrcGpuBuffer* uploaded = NULL;
    BtrcGpuBuffer* mapped = NULL;
    BtrcGpuBuffer* unaligned = NULL;
    BtrcGpuBoundResource resource;
    BtrcGpuArguments arguments;
    BtrcGpuBatch* batch;
    unsigned char uniforms[32];
    unsigned char sample[8];
    uint32_t wraps;
    FILE* file = fopen(path, "wb");
    reads = front_shader(BTRC_GPU_STAGE_COMPUTE, "lookup", file_bindings, 2u, 32u);
    writes = front_shader(BTRC_GPU_STAGE_COMPUTE, "scribble", writing_bindings, 2u, 32u);
    CHECK(file != NULL);
    if (file == NULL) { return; }
    /* Byte i holds i modulo 251, so every offset is recognisable. */
    for (uint64_t index = 0u; index < length; index++) { (void)fputc((int)(index % 251u), file); }
    (void)fclose(file);

    /* Upload path: a device that cannot share host memory. */
    wraps = btrc_gpu_fake_call_count("buffer_wrap_host");
    ACCEPTED((uploaded = btrc_gpu_buffer_map_file(plain, path, page, page + 60u, usage, &error_)) != NULL);
    CHECK(btrc_gpu_fake_call_count("buffer_wrap_host") == wraps);
    CHECK(btrc_gpu_buffer_size(uploaded) == page + 60u && btrc_gpu_buffer_storage(uploaded) == BTRC_GPU_STORAGE_DEVICE);
    read_back(plain, uploaded, page + 52u, sample, 8u);
    CHECK(sample[0] == (unsigned char)((page * 2u + 52u) % 251u) && sample[7] == (unsigned char)((page * 2u + 59u) % 251u));

    /* A mapped file is read-only: no write binding, no copy into it. */
    memset(uniforms, 0, sizeof uniforms);
    resource = front_bound_buffer(1u, BTRC_GPU_STAGE_COMPUTE, uploaded);
    batch = front_new_batch(plain);
    arguments = front_arguments(&writes, NULL, uniforms, NULL, &resource, 1u);
    REJECTED(btrc_gpu_batch_dispatch_elements(batch, &arguments, 4u, &error_), "read-only mapped file");
    arguments = front_arguments(&reads, NULL, uniforms, NULL, &resource, 1u);
    ACCEPTED(btrc_gpu_batch_dispatch_elements(batch, &arguments, 4u, &error_));
    CHECK(front_word(uniforms, 16u) == (uint32_t)((page + 60u) / 4u));
    btrc_gpu_batch_discard(batch);

    /* Zero-copy path: the buffer's bytes are the file's pages. */
    ACCEPTED((mapped = btrc_gpu_buffer_map_file(sharing, path, page, page + 60u, usage, &error_)) != NULL);
    CHECK(btrc_gpu_fake_call_count("buffer_wrap_host") == wraps + 1u);
    CHECK(btrc_gpu_buffer_size(mapped) == page + 60u && btrc_gpu_buffer_storage(mapped) == BTRC_GPU_STORAGE_SHARED);
    CHECK(btrc_gpu_buffer_contents(mapped) != NULL);
    if (btrc_gpu_buffer_contents(mapped) != NULL) {
        const unsigned char* bytes = (const unsigned char*)btrc_gpu_buffer_contents(mapped);
        CHECK(bytes[0] == (unsigned char)(page % 251u) && bytes[page + 59u] == (unsigned char)((page * 2u + 59u) % 251u));
    }
    /* An offset that is not on a page boundary takes the upload path. */
    ACCEPTED((unaligned = btrc_gpu_buffer_map_file(sharing, path, 10u, 100u, usage, &error_)) != NULL);
    CHECK(btrc_gpu_fake_call_count("buffer_wrap_host") == wraps + 1u);
    read_back(sharing, unaligned, 0u, sample, 8u);
    CHECK(sample[0] == 10u && sample[7] == 17u);

    REJECTED(btrc_gpu_buffer_map_file(plain, path, page * 3u, 101u, usage, &error_) != NULL, "lie outside");
    REJECTED(btrc_gpu_buffer_map_file(plain, path, 0u, 0u, usage, &error_) != NULL, "size zero");
    REJECTED(btrc_gpu_buffer_map_file(plain, "/nonexistent/btrc-gpu-front-test", 0u, 16u, usage, &error_) != NULL, "cannot open");
    REJECTED(btrc_gpu_buffer_map_file(plain, NULL, 0u, 16u, usage, &error_) != NULL, "needs a path");
    btrc_gpu_buffer_destroy(uploaded);
    btrc_gpu_buffer_destroy(mapped);
    btrc_gpu_buffer_destroy(unaligned);
    (void)remove(path);
    printf("PASS map file\n");
}

static BtrcGpuBlasOperand operand(BtrcGpuBuffer* buffer, uint32_t rows, uint32_t columns) {
    BtrcGpuBlasOperand matrix;
    memset(&matrix, 0, sizeof matrix);
    matrix.buffer = buffer;
    matrix.rows = rows;
    matrix.columns = columns;
    matrix.rowStride = columns;
    return matrix;
}

static void test_blas(BtrcGpuDevice* plain) {
    BtrcGpuDevice* vendor;
    BtrcGpuBuffer* a;
    BtrcGpuBuffer* b;
    BtrcGpuBuffer* c;
    BtrcGpuBuffer* plainBuffer = front_new_buffer(plain, 256u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    BtrcGpuBatch* batch = front_new_batch(plain);
    BtrcGpuBlasGemm gemm;
    memset(&gemm, 0, sizeof gemm);
    gemm.type = BTRC_GPU_BLAS_FLOAT;
    gemm.batchCount = 1u;
    gemm.alpha = 1.0f;
    gemm.a = operand(plainBuffer, 2u, 3u);
    gemm.b = operand(plainBuffer, 3u, 4u);
    gemm.c = operand(plainBuffer, 2u, 4u);
    /* No vendor GEMM: Library.GPU.Blas then runs its portable kernel. */
    REJECTED_AS(BTRC_GPU_UNSUPPORTED, btrc_gpu_blas_gemm(batch, &gemm, &error_), "no vendor GEMM");
    btrc_gpu_batch_discard(batch);
    btrc_gpu_buffer_destroy(plainBuffer);

    btrc_gpu_fake_set_features(BTRC_GPU_FEATURE_BLAS);
    vendor = front_open_device();
    a = front_new_buffer(vendor, 2u * 3u * 4u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    b = front_new_buffer(vendor, 3u * 4u * 4u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    c = front_new_buffer(vendor, 2u * 4u * 4u, BTRC_GPU_BUFFER_STORAGE, BTRC_GPU_STORAGE_SHARED);
    batch = front_new_batch(vendor);
    gemm.a = operand(a, 2u, 3u);
    gemm.b = operand(b, 3u, 4u);
    gemm.c = operand(c, 2u, 4u);
    ACCEPTED(btrc_gpu_blas_gemm(batch, &gemm, &error_));
    CHECK(btrc_gpu_fake_call_count("blas_gemm") == 1u);
    gemm.b = operand(b, 4u, 3u);
    REJECTED(btrc_gpu_blas_gemm(batch, &gemm, &error_), "does not conform");
    gemm.b.transpose = true;
    ACCEPTED(btrc_gpu_blas_gemm(batch, &gemm, &error_));
    gemm.b = operand(b, 3u, 4u);
    gemm.batchCount = 2u;
    REJECTED(btrc_gpu_blas_gemm(batch, &gemm, &error_), "batch stride");
    gemm.batchCount = 1u;
    gemm.a.rows = 3u;
    gemm.c.rows = 3u;
    REJECTED(btrc_gpu_blas_gemm(batch, &gemm, &error_), "matrix a of a GEMM spans");
    gemm.a = operand(c, 2u, 3u);
    gemm.c = operand(c, 2u, 4u);
    REJECTED(btrc_gpu_blas_gemm(batch, &gemm, &error_), "overlaps one of its inputs");
    gemm.type = 9u;
    REJECTED(btrc_gpu_blas_gemm(batch, &gemm, &error_), "element type 9");
    btrc_gpu_batch_discard(batch);
    btrc_gpu_buffer_destroy(a);
    btrc_gpu_buffer_destroy(b);
    btrc_gpu_buffer_destroy(c);
    btrc_gpu_device_close(vendor);
    printf("PASS blas\n");
}

int main(int argumentCount, char** arguments) {
    BtrcGpuDevice* plain;
    BtrcGpuDevice* sharing;
    if (argumentCount < 2) {
        fprintf(stderr, "usage: front_copies <scratch file>\n");
        return 2;
    }
    btrc_gpu_fake_install();
    plain = front_open_device();
    /* A second device that shares host memory with the GPU. */
    btrc_gpu_fake_set_features(BTRC_GPU_FEATURE_HOST_NO_COPY | BTRC_GPU_FEATURE_UNIFIED_MEMORY | BTRC_GPU_FEATURE_RENDER);
    sharing = front_open_device();
    test_buffer_copies(plain);
    test_texture_copies(plain);
    test_wrap_host(plain, sharing);
    test_map_file(plain, sharing, arguments[1]);
    test_blas(plain);
    btrc_gpu_device_close(sharing);
    btrc_gpu_device_close(plain);
    return front_finish("front_copies");
}
