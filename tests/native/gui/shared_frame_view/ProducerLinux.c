/* Independent EGL producer for the Linux Library.GUI frame test. */
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <GLES2/gl2ext.h>
#include <fcntl.h>
#include <gbm.h>
#include "LinuxFramePacket.h"

static struct gbm_device* device;
static EGLDisplay display;
static EGLContext context;

static void initialize(const char* renderNode) {
    int drm = open(renderNode, O_RDWR | O_CLOEXEC);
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

/* A render target in a layout the compositor and the capture's Vulkan import
 * can both read: linear where the driver renders to linear buffers, else one
 * of the layouts EGL renders to. NVIDIA refuses linear render targets, and
 * its own choice is a compressed layout that its Vulkan driver does not list,
 * so the compressed ones are left out. */
static struct gbm_bo* allocate(unsigned width, unsigned height) {
    struct gbm_bo* bo = gbm_bo_create(device, width, height, GBM_FORMAT_XRGB8888, GBM_BO_USE_RENDERING | GBM_BO_USE_SCANOUT | GBM_BO_USE_LINEAR);
    if (bo) { return bo; }
    PFNEGLQUERYDMABUFMODIFIERSEXTPROC query = (PFNEGLQUERYDMABUFMODIFIERSEXTPROC)eglGetProcAddress("eglQueryDmaBufModifiersEXT");
    REQUIRE(query);
    EGLuint64KHR found[64];
    EGLBoolean external[64];
    EGLint count = 0;
    REQUIRE(query(display, GBM_FORMAT_XRGB8888, 64, found, external, &count));
    uint64_t usable[64];
    unsigned kept = 0;
    for (EGLint i = 0; i < count; i++) {
        if (!external[i] && !compressedNvidia(found[i])) { usable[kept++] = found[i]; }
    }
    if (kept) { bo = gbm_bo_create_with_modifiers2(device, width, height, GBM_FORMAT_XRGB8888, usable, kept, GBM_BO_USE_RENDERING); }
    if (!bo) { bo = gbm_bo_create(device, width, height, GBM_FORMAT_XRGB8888, GBM_BO_USE_RENDERING); }
    REQUIRE(bo);
    return bo;
}

static void deliver(const char* path, unsigned width, unsigned format) {
    unsigned height = width / 2;
    struct gbm_bo* bo = allocate(width, height);
    int planes = gbm_bo_get_plane_count(bo);
    REQUIRE(planes >= 1 && planes <= 4);
    uint64_t modifier = gbm_bo_get_modifier(bo);
    int fds[4];
    uint32_t strides[4], offsets[4];
    static const EGLint keys[4][5] = {
        {EGL_DMA_BUF_PLANE0_FD_EXT, EGL_DMA_BUF_PLANE0_OFFSET_EXT, EGL_DMA_BUF_PLANE0_PITCH_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE0_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE1_FD_EXT, EGL_DMA_BUF_PLANE1_OFFSET_EXT, EGL_DMA_BUF_PLANE1_PITCH_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE1_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE2_FD_EXT, EGL_DMA_BUF_PLANE2_OFFSET_EXT, EGL_DMA_BUF_PLANE2_PITCH_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE2_MODIFIER_HI_EXT},
        {EGL_DMA_BUF_PLANE3_FD_EXT, EGL_DMA_BUF_PLANE3_OFFSET_EXT, EGL_DMA_BUF_PLANE3_PITCH_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_LO_EXT, EGL_DMA_BUF_PLANE3_MODIFIER_HI_EXT}};
    EGLAttrib attrs[6 + 4 * 10 + 1];
    int n = 0;
    attrs[n++] = EGL_WIDTH; attrs[n++] = width; attrs[n++] = EGL_HEIGHT; attrs[n++] = height;
    attrs[n++] = EGL_LINUX_DRM_FOURCC_EXT; attrs[n++] = GBM_FORMAT_XRGB8888;
    for (int i = 0; i < planes; i++) {
        fds[i] = gbm_bo_get_fd_for_plane(bo, i);
        REQUIRE(fds[i] >= 0);
        strides[i] = gbm_bo_get_stride_for_plane(bo, i);
        offsets[i] = gbm_bo_get_offset(bo, i);
        attrs[n++] = keys[i][0]; attrs[n++] = fds[i];
        attrs[n++] = keys[i][1]; attrs[n++] = offsets[i];
        attrs[n++] = keys[i][2]; attrs[n++] = strides[i];
        /* An implicit layout (DRM_FORMAT_MOD_INVALID) is named by no modifier. */
        if (modifier != 0x00ffffffffffffffULL) {
            attrs[n++] = keys[i][3]; attrs[n++] = (EGLAttrib)(uint32_t)modifier;
            attrs[n++] = keys[i][4]; attrs[n++] = (EGLAttrib)(uint32_t)(modifier >> 32);
        }
    }
    attrs[n++] = EGL_NONE;
    EGLImage backing = eglCreateImage(display, EGL_NO_CONTEXT, EGL_LINUX_DMA_BUF_EXT, NULL, attrs);
    REQUIRE(backing != EGL_NO_IMAGE);
    PFNGLEGLIMAGETARGETTEXTURE2DOESPROC target = (PFNGLEGLIMAGETARGETTEXTURE2DOESPROC)eglGetProcAddress("glEGLImageTargetTexture2DOES");
    REQUIRE(target);
    GLuint texture, fb;
    glGenTextures(1, &texture);
    glBindTexture(GL_TEXTURE_2D, texture);
    target(GL_TEXTURE_2D, backing);
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
    REQUIRE(glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE);
    /* Rows from zero are the top of the image: red above, blue below. */
    glClearColor(0, 0, 1, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glEnable(GL_SCISSOR_TEST);
    glScissor(0, 0, width, height / 2);
    glClearColor(1, 0, 0, 1);
    glClear(GL_COLOR_BUFFER_BIT);
    glDisable(GL_SCISSOR_TEST);
    glFinish();
    REQUIRE(glGetError() == GL_NO_ERROR);

    if (format != 1) { offsets[0] = UINT32_MAX; }
    sendPlanes(path, fds, (unsigned)planes, width, height, GBM_FORMAT_XRGB8888, modifier, strides, offsets);
    fprintf(stderr, "Producer modifier 0x%llx planes %d\n", (unsigned long long)modifier, planes);
    eglDestroyImage(display, backing);
    for (int i = 0; i < planes; i++) { close(fds[i]); }
    gbm_bo_destroy(bo);
    glDeleteFramebuffers(1, &fb);
    glDeleteTextures(1, &texture);
}

int main(int argc, char** argv) {
    REQUIRE(argc == 2);
    initialize(argv[1]);
    char address[108];
    unsigned width, format;
    while (scanf("%107s %u %u", address, &width, &format) == 3) {
        REQUIRE(width == 320 || width == 640);
        deliver(address, width, format);
    }
    return 0;
}
