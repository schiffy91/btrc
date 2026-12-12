/* Independent EGL producer for the Linux Library.GUI frame test.
 *
 * Reads "address width mode" lines and sends one frame per line: red in the
 * upper half and blue in the lower half, whatever the format. Modes:
 *
 *   1         XRGB8888 in a layout Vulkan imports (linear, or uncompressed);
 *   default   XRGB8888 in the driver's own choice of layout, which on NVIDIA
 *             is a compressed one that only EGL imports;
 *   explicit  as 1, sent before it is drawn with a DRM syncobj acquire point
 *             that is signaled once it is (the image is white until then);
 *   NV12, NV12-601, P010, XR30, AR30, XB30, AB30
 *             YUV (BT.709 limited range unless named) and 10-bit RGB, written
 *             byte for byte through ABGR8888 render targets of the same
 *             uncompressed layout;
 *
 * and any other mode sends 1 with an out-of-bounds plane offset. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <drm/drm.h>
#include <fcntl.h>
#include <gbm.h>
#include <sys/ioctl.h>
#include <time.h>
#include "LinuxFramePacket.h"

static int drm;
static struct gbm_device* device;
static EGLDisplay display;
static EGLContext context;

enum {
    NV12 = 0x3231564E, P010 = 0x30313050,
    XR30 = 0x30335258, AR30 = 0x30335241, XB30 = 0x30334258, AB30 = 0x30334241
};

static void initialize(const char* renderNode) {
    drm = open(renderNode, O_RDWR | O_CLOEXEC);
    REQUIRE(drm >= 0);
    device = gbm_create_device(drm);
    REQUIRE(device);
    display = eglGetPlatformDisplay(EGL_PLATFORM_GBM_KHR, device, NULL);
    REQUIRE(eglInitialize(display, NULL, NULL));
    REQUIRE(eglBindAPI(EGL_OPENGL_ES_API));
    EGLint attrs[] = { EGL_RENDERABLE_TYPE, EGL_OPENGL_ES2_BIT, EGL_SURFACE_TYPE, 0, EGL_NONE };
    EGLConfig config;
    EGLint count;
    REQUIRE(eglChooseConfig(display, attrs, &config, 1, &count) && count == 1);
    EGLint version[] = { EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE };
    context = eglCreateContext(display, config, EGL_NO_CONTEXT, version);
    REQUIRE(context != EGL_NO_CONTEXT);
    REQUIRE(eglMakeCurrent(display, EGL_NO_SURFACE, EGL_NO_SURFACE, context));
    fprintf(stderr, "Producer renderer %s\n", glGetString(GL_RENDERER));
}

/* Whether a modifier names one of NVIDIA's compressed block-linear layouts
 * (DRM_FORMAT_MOD_NVIDIA_BLOCK_LINEAR_2D with a nonzero compression field). */
static int compressedNvidia(uint64_t modifier) {
    return (modifier >> 56) == 0x03 && ((modifier >> 23) & 0x7) != 0;
}

/* The layouts EGL renders `format` in, without NVIDIA's compressed ones. */
static unsigned uncompressed(uint32_t format, uint64_t* usable) {
    PFNEGLQUERYDMABUFMODIFIERSEXTPROC query = (PFNEGLQUERYDMABUFMODIFIERSEXTPROC)eglGetProcAddress("eglQueryDmaBufModifiersEXT");
    REQUIRE(query);
    EGLuint64KHR found[64];
    EGLBoolean external[64];
    EGLint count = 0;
    REQUIRE(query(display, format, 64, found, external, &count));
    unsigned kept = 0;
    for (EGLint i = 0; i < count; i++) {
        if (!external[i] && !compressedNvidia(found[i])) { usable[kept++] = found[i]; }
    }
    return kept;
}

/* A render target in a layout the compositor and the capture's Vulkan import
 * can both read: linear where the driver renders to linear buffers, else one
 * of the uncompressed layouts EGL renders to. NVIDIA refuses linear render
 * targets, and its own choice is a compressed layout its Vulkan driver does
 * not list. With `driverDefault` the driver chooses. */
static struct gbm_bo* allocate(unsigned width, unsigned height, bool driverDefault) {
    if (driverDefault) {
        struct gbm_bo* bo = gbm_bo_create(device, width, height, GBM_FORMAT_XRGB8888, GBM_BO_USE_RENDERING);
        REQUIRE(bo);
        return bo;
    }
    struct gbm_bo* bo = gbm_bo_create(device, width, height, GBM_FORMAT_XRGB8888, GBM_BO_USE_RENDERING | GBM_BO_USE_SCANOUT | GBM_BO_USE_LINEAR);
    if (bo) { return bo; }
    uint64_t usable[64];
    unsigned kept = uncompressed(GBM_FORMAT_XRGB8888, usable);
    if (kept) { bo = gbm_bo_create_with_modifiers2(device, width, height, GBM_FORMAT_XRGB8888, usable, kept, GBM_BO_USE_RENDERING); }
    if (!bo) { bo = gbm_bo_create(device, width, height, GBM_FORMAT_XRGB8888, GBM_BO_USE_RENDERING); }
    REQUIRE(bo);
    return bo;
}

/* One buffer object bound as a framebuffer. */
typedef struct {
    struct gbm_bo* bo;
    int fd;
    uint32_t stride, offset;
    uint64_t modifier;
    EGLImage image;
    GLuint texture, framebuffer;
} Target;

static void attachTarget(Target* target, uint32_t format, unsigned width, unsigned height) {
    int planes = gbm_bo_get_plane_count(target->bo);
    REQUIRE(planes == 1);
    target->modifier = gbm_bo_get_modifier(target->bo);
    target->fd = gbm_bo_get_fd_for_plane(target->bo, 0);
    REQUIRE(target->fd >= 0);
    target->stride = gbm_bo_get_stride_for_plane(target->bo, 0);
    target->offset = gbm_bo_get_offset(target->bo, 0);
    EGLAttrib attrs[17];
    int n = 0;
    attrs[n++] = EGL_WIDTH; attrs[n++] = width; attrs[n++] = EGL_HEIGHT; attrs[n++] = height;
    attrs[n++] = EGL_LINUX_DRM_FOURCC_EXT; attrs[n++] = format;
    attrs[n++] = EGL_DMA_BUF_PLANE0_FD_EXT; attrs[n++] = target->fd;
    attrs[n++] = EGL_DMA_BUF_PLANE0_OFFSET_EXT; attrs[n++] = target->offset;
    attrs[n++] = EGL_DMA_BUF_PLANE0_PITCH_EXT; attrs[n++] = target->stride;
    /* An implicit layout (DRM_FORMAT_MOD_INVALID) is named by no modifier. */
    if (target->modifier != 0x00ffffffffffffffULL) {
        attrs[n++] = EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT; attrs[n++] = (EGLAttrib)(uint32_t)target->modifier;
        attrs[n++] = EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT; attrs[n++] = (EGLAttrib)(uint32_t)(target->modifier >> 32);
    }
    attrs[n++] = EGL_NONE;
    target->image = eglCreateImage(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attrs);
    REQUIRE(target->image != EGL_NO_IMAGE);
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC attach = (PFNGLEGLIMAGETARGETTEXTURE2DOESPROC)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    REQUIRE(attach);
    glGenTextures(1, &target->texture);
    glBindTexture(GL_TEXTURE_2D, target->texture);
    attach(GL_TEXTURE_2D, target->image);
    glGenFramebuffers(1, &target->framebuffer);
    glBindFramebuffer(GL_FRAMEBUFFER, target->framebuffer);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, target->texture, 0);
    REQUIRE(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
}

static void release(Target* target) {
    glDeleteFramebuffers(1, &target->framebuffer);
    glDeleteTextures(1, &target->texture);
    eglDestroyImage(display, target->image);
    close(target->fd);
    gbm_bo_destroy(target->bo);
}

/* Fill rows [top, bottom) of the bound target, counted from the image's top
 * row, which is the framebuffer's row 0. */
static void fill(unsigned width, unsigned top, unsigned bottom, float red, float green, float blue, float alpha) {
    glEnable(GL_SCISSOR_TEST);
    glScissor(0, (GLint)top, (GLsizei)width, (GLsizei)(bottom - top));
    glClearColor(red, green, blue, alpha);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
}

static void fillBytes(unsigned width, unsigned top, unsigned bottom, const uint8_t bytes[4]) {
    fill(width, top, bottom, bytes[0] / 255.0f, bytes[1] / 255.0f, bytes[2] / 255.0f, bytes[3] / 255.0f);
}

static void finish(void) {
    glFinish();
    REQUIRE(glGetError() == GL_NO_ERROR);
}

static void announce(const char* mode, uint64_t modifier, unsigned planes) {
    fprintf(stderr, "Producer %s modifier 0x%llx planes %u\n", mode, (unsigned long long)modifier, planes);
}

/* ---- XRGB8888 ---- */

static void sendSyncobj(const char* path, Target* target, unsigned width, unsigned height) {
    struct drm_syncobj_create create = {0};
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_CREATE, &create) == 0);
    struct drm_syncobj_handle exported = { .handle = create.handle, .fd = -1 };
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_HANDLE_TO_FD, &exported) == 0);
    /* Sent first, then drawn: the receiver must wait for point 1. */
    FrameExtension extension = { .acquirePoint = 1, .syncobj = exported.fd };
    sendExtended(path, &target->fd, 1, width, height, GBM_FORMAT_XRGB8888, target->modifier, &target->stride, &target->offset, &extension);
    close(exported.fd);
    struct timespec pause = { .tv_nsec = 500000000 };
    nanosleep(&pause, NULL);
    fill(width, 0, height, 0, 0, 1, 1);
    fill(width, 0, height / 2, 1, 0, 0, 1);
    finish();
    uint64_t point = 1;
    struct drm_syncobj_timeline_array signal = { .handles = (uint64_t)(uintptr_t)&create.handle, .points = (uint64_t)(uintptr_t)&point, .count_handles = 1 };
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_TIMELINE_SIGNAL, &signal) == 0);
    struct drm_syncobj_destroy destroy = { .handle = create.handle };
    ioctl(drm, DRM_IOCTL_SYNCOBJ_DESTROY, &destroy);
}

static void deliverRgb(const char* path, unsigned width, const char* mode) {
    unsigned height = width / 2;
    bool driverDefault = !strcmp(mode, "default"), explicitSync = !strcmp(mode, "explicit");
    Target target = { .bo = allocate(width, height, driverDefault) };
    attachTarget(&target, GBM_FORMAT_XRGB8888, width, height);
    if (explicitSync) {
        fill(width, 0, height, 1, 1, 1, 1);
        finish();
        sendSyncobj(path, &target, width, height);
    } else {
        fill(width, 0, height, 0, 0, 1, 1);
        fill(width, 0, height / 2, 1, 0, 0, 1);
        finish();
        uint32_t offset = strcmp(mode, "1") && !driverDefault ? UINT32_MAX : target.offset;
        sendPlanes(path, &target.fd, 1, width, height, GBM_FORMAT_XRGB8888, target.modifier, &target.stride, &offset);
    }
    announce(mode, target.modifier, 1);
    release(&target);
}

/* ---- Byte-exact formats ---- */

/* A plane written as ABGR8888 texels, four bytes each, in the uncompressed
 * layout `modifier` names (0 for the first plane picks one). */
static void canvas(Target* target, unsigned texels, unsigned rows, uint64_t modifier) {
    uint64_t usable[64];
    unsigned kept = 0;
    if (modifier) { usable[kept++] = modifier; }
    else { kept = uncompressed(GBM_FORMAT_ABGR8888, usable); }
    REQUIRE(kept);
    target->bo = gbm_bo_create_with_modifiers2(device, texels, rows, GBM_FORMAT_ABGR8888, usable, kept, GBM_BO_USE_RENDERING);
    REQUIRE(target->bo);
    attachTarget(target, GBM_FORMAT_ABGR8888, texels, rows);
}

static void littleEndian16(uint8_t* bytes, unsigned value) {
    bytes[0] = (uint8_t)(value & 0xff);
    bytes[1] = (uint8_t)(value >> 8);
}

static void littleEndian32(uint8_t* bytes, uint32_t value) {
    for (int i = 0; i < 4; i++) { bytes[i] = (uint8_t)(value >> (8 * i)); }
}

/* Red and blue as 4:2:0 samples: Y, then Cb and Cr. */
typedef struct { unsigned y[2], cb[2], cr[2]; } Samples;

static void deliverYuv(const char* path, unsigned width, const char* mode, uint32_t fourcc) {
    unsigned height = width / 2;
    bool wide = fourcc == P010, bt601 = !strcmp(mode, "NV12-601");
    /* BT.709 and BT.601 limited range, 8 bits; P010 is BT.709 at 10 bits in
     * a sample's high bits. Red, then blue. */
    static const Samples bt709 = {{63, 32}, {102, 240}, {240, 118}};
    static const Samples bt601Samples = {{82, 41}, {90, 240}, {240, 110}};
    static const Samples bt709Ten = {{250, 127}, {409, 960}, {960, 471}};
    const Samples* samples = wide ? &bt709Ten : bt601 ? &bt601Samples : &bt709;
    unsigned sampleBytes = wide ? 2 : 1;
    unsigned texels = width * sampleBytes / 4;
    Target luma = {0}, chroma = {0};
    canvas(&luma, texels, height, 0);
    canvas(&chroma, texels, height / 2, luma.modifier);
    for (int half = 0; half < 2; half++) {
        uint8_t y[4], c[4];
        if (wide) {
            littleEndian16(y, samples->y[half] << 6);
            littleEndian16(y + 2, samples->y[half] << 6);
            littleEndian16(c, samples->cb[half] << 6);
            littleEndian16(c + 2, samples->cr[half] << 6);
        } else {
            y[0] = y[1] = y[2] = y[3] = (uint8_t)samples->y[half];
            c[0] = c[2] = (uint8_t)samples->cb[half];
            c[1] = c[3] = (uint8_t)samples->cr[half];
        }
        glBindFramebuffer(GL_FRAMEBUFFER, luma.framebuffer);
        fillBytes(texels, half * height / 2, (half + 1) * height / 2, y);
        glBindFramebuffer(GL_FRAMEBUFFER, chroma.framebuffer);
        fillBytes(texels, half * height / 4, (half + 1) * height / 4, c);
    }
    finish();
    int fds[2] = {luma.fd, chroma.fd};
    uint32_t strides[2] = {luma.stride, chroma.stride}, offsets[2] = {luma.offset, chroma.offset};
    if (wide || bt601) {
        FrameExtension extension = { .encoding = bt601 ? 1 : 0, .syncobj = -1 };
        sendExtended(path, fds, 2, width, height, fourcc, luma.modifier, strides, offsets, &extension);
    } else {
        sendPlanes(path, fds, 2, width, height, fourcc, luma.modifier, strides, offsets);
    }
    announce(mode, luma.modifier, 2);
    release(&luma);
    release(&chroma);
}

static uint32_t pack30(uint32_t fourcc, unsigned red, unsigned green, unsigned blue) {
    unsigned high = fourcc == XR30 || fourcc == AR30 ? red : blue, low = fourcc == XR30 || fourcc == AR30 ? blue : red;
    return 3u << 30 | high << 20 | green << 10 | low;
}

static void deliverTenBit(const char* path, unsigned width, const char* mode, uint32_t fourcc) {
    unsigned height = width / 2;
    Target target = {0};
    canvas(&target, width, height, 0);
    uint8_t red[4], blue[4];
    littleEndian32(red, pack30(fourcc, 1023, 0, 0));
    littleEndian32(blue, pack30(fourcc, 0, 0, 1023));
    fillBytes(width, 0, height / 2, red);
    fillBytes(width, height / 2, height, blue);
    finish();
    sendPlanes(path, &target.fd, 1, width, height, fourcc, target.modifier, &target.stride, &target.offset);
    announce(mode, target.modifier, 1);
    release(&target);
}

static void deliver(const char* path, unsigned width, const char* mode) {
    static const struct { const char* name; uint32_t fourcc; } yuv[] = {{"NV12", NV12}, {"NV12-601", NV12}, {"P010", P010}};
    static const struct { const char* name; uint32_t fourcc; } tenBit[] = {{"XR30", XR30}, {"AR30", AR30}, {"XB30", XB30}, {"AB30", AB30}};
    for (size_t i = 0; i < sizeof yuv / sizeof yuv[0]; i++) {
        if (!strcmp(mode, yuv[i].name)) { deliverYuv(path, width, mode, yuv[i].fourcc); return; }
    }
    for (size_t i = 0; i < sizeof tenBit / sizeof tenBit[0]; i++) {
        if (!strcmp(mode, tenBit[i].name)) { deliverTenBit(path, width, mode, tenBit[i].fourcc); return; }
    }
    deliverRgb(path, width, mode);
}

int main(int argc, char** argv) {
    REQUIRE(argc == 2);
    initialize(argv[1]);
    char address[108], mode[16];
    unsigned width;
    while (scanf("%107s %u %15s", address, &width, mode) == 3) {
        REQUIRE(width == 320 || width == 640);
        deliver(address, width, mode);
    }
    return 0;
}
