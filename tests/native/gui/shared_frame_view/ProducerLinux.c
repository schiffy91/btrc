/* Independent EGL producer for the Linux Library.GUI frame test.
 *
 * Reads "address width mode" lines and sends one frame per line: TOP in the
 * upper half and BOTTOM in the lower half, whatever the format. Modes:
 *
 *   1         XRGB8888 in a layout Vulkan imports (linear, or uncompressed);
 *   default   XRGB8888 in the driver's own choice of layout, which on NVIDIA
 *             is a compressed one that only EGL imports;
 *   explicit  as 1, sent (BTF3) before it is drawn, with one DRM timeline
 *             syncobj for an acquire point signaled once it is drawn (the
 *             image is white until then) and a release point after it; the
 *             buffer is kept until "released" asks after it;
 *   NV12, NV12-601, NV12-2020, NV12-full, P010, P010-2020
 *             YUV, BT.709 limited range unless named;
 *   XR30, AR30, XB30, AB30
 *             10-bit RGB;
 *
 * the YUV and 10-bit formats written byte for byte through ABGR8888 render
 * targets of the same uncompressed layout. The mode "released" sends
 * nothing: it waits up to five seconds for the last explicit frame's release
 * point and answers "released" or "unreleased". Any other mode sends 1 with
 * an out-of-bounds plane offset. */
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

/* The two colors, chosen so that a YUV image decoded with the wrong
 * encoding or range misses at least one of them by more than the test's
 * tolerance. */
static const uint8_t TOP[3] = {204, 102, 51}, BOTTOM[3] = {51, 102, 204};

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

static void fillColor(unsigned width, unsigned top, unsigned bottom, const uint8_t color[3]) {
    fill(width, top, bottom, color[0] / 255.0f, color[1] / 255.0f, color[2] / 255.0f, 1);
}

/* The image: TOP over BOTTOM, in the bound target. */
static void drawHalves(unsigned width, unsigned height) {
    fillColor(width, 0, height / 2, TOP);
    fillColor(width, height / 2, height, BOTTOM);
}

static void finish(void) {
    glFinish();
    REQUIRE(glGetError() == GL_NO_ERROR);
}

static void announce(const char* mode, uint64_t modifier, unsigned planes) {
    fprintf(stderr, "Producer %s modifier 0x%llx planes %u\n", mode, (unsigned long long)modifier, planes);
}

/* ---- XRGB8888 ---- */

/* The last explicit frame: its buffer stays drawn until its release point
 * says the receiver is done with it. */
static struct {
    bool waiting;
    Target target;
    uint32_t syncobj;
} explicitFrame;

static void sendSyncobj(const char* path, Target* target, unsigned width, unsigned height) {
    struct drm_syncobj_create create = {0};
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_CREATE, &create) == 0);
    struct drm_syncobj_handle exported = { .handle = create.handle, .fd = -1 }, again = exported;
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_HANDLE_TO_FD, &exported) == 0);
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_HANDLE_TO_FD, &again) == 0);
    /* Sent first, then drawn: the receiver must wait for point 1, and
     * signals point 2 of the same timeline when it is done. */
    FrameExtension extension = { .acquirePoint = 1, .releasePoint = 2, .syncobj = exported.fd, .releaseSyncobj = again.fd };
    sendExtended(path, &target->fd, 1, width, height, GBM_FORMAT_XRGB8888, target->modifier, &target->stride, &target->offset, &extension);
    close(exported.fd);
    close(again.fd);
    struct timespec pause = { .tv_nsec = 500000000 };
    nanosleep(&pause, NULL);
    drawHalves(width, height);
    finish();
    uint64_t point = 1;
    struct drm_syncobj_timeline_array signal = { .handles = (uint64_t)(uintptr_t)&create.handle, .points = (uint64_t)(uintptr_t)&point, .count_handles = 1 };
    REQUIRE(ioctl(drm, DRM_IOCTL_SYNCOBJ_TIMELINE_SIGNAL, &signal) == 0);
    explicitFrame.syncobj = create.handle;
}

/* Wait for the explicit frame's release point, then free its buffer. */
static void awaitRelease(void) {
    bool released = false;
    if (explicitFrame.waiting) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        uint64_t point = 2;
        struct drm_syncobj_timeline_wait wait = {
            .handles = (uint64_t)(uintptr_t)&explicitFrame.syncobj, .points = (uint64_t)(uintptr_t)&point,
            .timeout_nsec = (int64_t)now.tv_sec * 1000000000 + now.tv_nsec + 5000000000LL,
            .count_handles = 1, .flags = DRM_SYNCOBJ_WAIT_FLAGS_WAIT_FOR_SUBMIT };
        released = ioctl(drm, DRM_IOCTL_SYNCOBJ_TIMELINE_WAIT, &wait) == 0;
        struct drm_syncobj_destroy destroy = { .handle = explicitFrame.syncobj };
        ioctl(drm, DRM_IOCTL_SYNCOBJ_DESTROY, &destroy);
        release(&explicitFrame.target);
        explicitFrame.waiting = false;
    }
    puts(released ? "released" : "unreleased");
    fflush(stdout);
}

static void deliverRgb(const char* path, unsigned width, const char* mode) {
    unsigned height = width / 2;
    bool driverDefault = !strcmp(mode, "default"), explicitSync = !strcmp(mode, "explicit");
    Target target = { .bo = allocate(width, height, driverDefault) };
    attachTarget(&target, GBM_FORMAT_XRGB8888, width, height);
    if (explicitSync) {
        if (explicitFrame.waiting) { awaitRelease(); }
        fill(width, 0, height, 1, 1, 1, 1);
        finish();
        sendSyncobj(path, &target, width, height);
        announce(mode, target.modifier, 1);
        explicitFrame.target = target;
        explicitFrame.waiting = true;
        return;
    }
    drawHalves(width, height);
    finish();
    uint32_t offset = strcmp(mode, "1") && !driverDefault ? UINT32_MAX : target.offset;
    sendPlanes(path, &target.fd, 1, width, height, GBM_FORMAT_XRGB8888, target.modifier, &target.stride, &offset);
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

/* One color's Y, Cb and Cr in `bits`-bit samples, with BT.709, BT.601 or
 * BT.2020 (encoding 0, 1, 2) in limited or full range. */
static void encodeYuv(const uint8_t color[3], unsigned encoding, bool full, unsigned bits, unsigned samples[3]) {
    static const double kr[] = {0.2126, 0.299, 0.2627}, kb[] = {0.0722, 0.114, 0.0593};
    double red = color[0] / 255.0, green = color[1] / 255.0, blue = color[2] / 255.0;
    double luma = kr[encoding] * red + (1 - kr[encoding] - kb[encoding]) * green + kb[encoding] * blue;
    double pb = (blue - luma) / (2 * (1 - kb[encoding])), pr = (red - luma) / (2 * (1 - kr[encoding]));
    double most = (double)((1u << bits) - 1), scale = (double)(1u << (bits - 8));
    double values[3] = {
        full ? luma * most : (16 + 219 * luma) * scale,
        full ? 128 * scale + pb * most : (128 + 224 * pb) * scale,
        full ? 128 * scale + pr * most : (128 + 224 * pr) * scale,
    };
    for (int i = 0; i < 3; i++) {
        double rounded = values[i] + 0.5;
        samples[i] = rounded < 0 ? 0 : rounded > most ? (unsigned)most : (unsigned)rounded;
    }
}

static void deliverYuv(const char* path, unsigned width, const char* mode, uint32_t fourcc) {
    unsigned height = width / 2;
    bool wide = fourcc == P010, full = strstr(mode, "-full") != NULL;
    unsigned encoding = strstr(mode, "-601") ? 1 : strstr(mode, "-2020") ? 2 : 0;
    unsigned sampleBytes = wide ? 2 : 1;
    unsigned texels = width * sampleBytes / 4;
    Target luma = {0}, chroma = {0};
    canvas(&luma, texels, height, 0);
    canvas(&chroma, texels, height / 2, luma.modifier);
    for (int half = 0; half < 2; half++) {
        unsigned samples[3];
        encodeYuv(half ? BOTTOM : TOP, encoding, full, wide ? 10 : 8, samples);
        uint8_t y[4], c[4];
        if (wide) {
            /* P010 keeps a 10-bit sample in the high bits of 16. */
            littleEndian16(y, samples[0] << 6);
            littleEndian16(y + 2, samples[0] << 6);
            littleEndian16(c, samples[1] << 6);
            littleEndian16(c + 2, samples[2] << 6);
        } else {
            y[0] = y[1] = y[2] = y[3] = (uint8_t)samples[0];
            c[0] = c[2] = (uint8_t)samples[1];
            c[1] = c[3] = (uint8_t)samples[2];
        }
        glBindFramebuffer(GL_FRAMEBUFFER, luma.framebuffer);
        fillBytes(texels, half * height / 2, (half + 1) * height / 2, y);
        glBindFramebuffer(GL_FRAMEBUFFER, chroma.framebuffer);
        fillBytes(texels, half * height / 4, (half + 1) * height / 4, c);
    }
    finish();
    int fds[2] = {luma.fd, chroma.fd};
    uint32_t strides[2] = {luma.stride, chroma.stride}, offsets[2] = {luma.offset, chroma.offset};
    if (wide || encoding || full) {
        FrameExtension extension = { .encoding = encoding, .range = full ? 1 : 0, .syncobj = -1, .releaseSyncobj = -1 };
        sendExtended(path, fds, 2, width, height, fourcc, luma.modifier, strides, offsets, &extension);
    } else {
        sendPlanes(path, fds, 2, width, height, fourcc, luma.modifier, strides, offsets);
    }
    announce(mode, luma.modifier, 2);
    release(&luma);
    release(&chroma);
}

static unsigned ten(uint8_t value) { return (value * 1023u + 127u) / 255u; }

static uint32_t pack30(uint32_t fourcc, unsigned red, unsigned green, unsigned blue) {
    unsigned high = fourcc == XR30 || fourcc == AR30 ? red : blue, low = fourcc == XR30 || fourcc == AR30 ? blue : red;
    return 3u << 30 | high << 20 | green << 10 | low;
}

static void deliverTenBit(const char* path, unsigned width, const char* mode, uint32_t fourcc) {
    unsigned height = width / 2;
    Target target = {0};
    canvas(&target, width, height, 0);
    uint8_t top[4], bottom[4];
    littleEndian32(top, pack30(fourcc, ten(TOP[0]), ten(TOP[1]), ten(TOP[2])));
    littleEndian32(bottom, pack30(fourcc, ten(BOTTOM[0]), ten(BOTTOM[1]), ten(BOTTOM[2])));
    fillBytes(width, 0, height / 2, top);
    fillBytes(width, height / 2, height, bottom);
    finish();
    sendPlanes(path, &target.fd, 1, width, height, fourcc, target.modifier, &target.stride, &target.offset);
    announce(mode, target.modifier, 1);
    release(&target);
}

static void deliver(const char* path, unsigned width, const char* mode) {
    static const struct { const char* name; uint32_t fourcc; } yuv[] = {
        {"NV12", NV12}, {"NV12-601", NV12}, {"NV12-2020", NV12}, {"NV12-full", NV12}, {"P010", P010}, {"P010-2020", P010}};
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
        if (!strcmp(mode, "released")) { awaitRelease(); continue; }
        REQUIRE(width == 320 || width == 640);
        deliver(address, width, mode);
    }
    return 0;
}
