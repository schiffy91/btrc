#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "../../Shim/ShimBuiltinNames.h"
#include "SharedFrameGles.h"
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* A frame read through EGL: the planes become an EGLImage on an EGL device,
 * bound as an external texture, which the driver samples in whatever layout
 * it allocated, compressed or not. One draw copies it into an RGBA8
 * framebuffer that glReadPixels reads.
 *
 * YUV is converted here where the planes can be sampled one by one: each
 * plane is imported as an image of one 8- or 16-bit channel (R8 or R16, the
 * chroma plane twice as wide, Cb and Cr in turn), and the draw converts the
 * samples with the frame's encoding and range. That needs a layout in which
 * a plane's bytes sit where they would for any format of the same width in
 * bytes: linear, or Intel's and NVIDIA's tilings. Other layouts, and a
 * driver that does not import the planes so, leave the conversion to the
 * driver, given the encoding and range as hints; NVIDIA's takes the encoding
 * and ignores a full range.
 *
 * The device is the first EGL device (EGL_EXT_platform_device) that imports
 * the frame, and it stays open for the next. Its context is current only
 * while a frame is read; the thread's previous context is restored. The
 * EGL and GLES libraries are the system's, opened at the first read.
 * Application thread. */

typedef void *EGLDisplay, *EGLContext, *EGLSurface, *EGLConfig, *EGLImage, *EGLDeviceEXT, *EGLClientBuffer;
typedef int32_t EGLint;
typedef unsigned int EGLBoolean, EGLenum;
typedef unsigned int GLuint, GLenum, GLbitfield;
typedef int GLint, GLsizei;
typedef char GLchar;
typedef float GLfloat;
typedef unsigned char GLubyte, GLboolean;
typedef void (*Proc)(void);

enum {
    EGL_NONE = 0x3038, EGL_EXTENSIONS = 0x3055, EGL_HEIGHT = 0x3056, EGL_WIDTH = 0x3057,
    EGL_OPENGL_ES_API = 0x30A0, EGL_CONTEXT_CLIENT_VERSION = 0x3098, EGL_DRAW = 0x3059, EGL_READ = 0x305A,
    EGL_PLATFORM_DEVICE_EXT = 0x313F, EGL_DRM_RENDER_NODE_FILE_EXT = 0x3377,
    EGL_LINUX_DMA_BUF_EXT = 0x3270, EGL_LINUX_DRM_FOURCC_EXT = 0x3271,
    EGL_YUV_COLOR_SPACE_HINT_EXT = 0x327B, EGL_SAMPLE_RANGE_HINT_EXT = 0x327C,
    EGL_ITU_REC601_EXT = 0x327F, EGL_ITU_REC709_EXT = 0x3280, EGL_ITU_REC2020_EXT = 0x3281,
    EGL_YUV_FULL_RANGE_EXT = 0x3282, EGL_YUV_NARROW_RANGE_EXT = 0x3283,
    GL_TEXTURE_EXTERNAL_OES = 0x8D65, GL_TEXTURE_2D = 0x0DE1, GL_TEXTURE0 = 0x84C0,
    GL_TEXTURE_MIN_FILTER = 0x2801, GL_TEXTURE_MAG_FILTER = 0x2800, GL_NEAREST = 0x2600,
    GL_TEXTURE_WRAP_S = 0x2802, GL_TEXTURE_WRAP_T = 0x2803, GL_CLAMP_TO_EDGE = 0x812F,
    GL_RGBA = 0x1908, GL_UNSIGNED_BYTE = 0x1401, GL_FLOAT = 0x1406,
    GL_FRAMEBUFFER = 0x8D40, GL_COLOR_ATTACHMENT0 = 0x8CE0, GL_FRAMEBUFFER_COMPLETE = 0x8CD5,
    GL_VERTEX_SHADER = 0x8B31, GL_FRAGMENT_SHADER = 0x8B30, GL_COMPILE_STATUS = 0x8B81, GL_LINK_STATUS = 0x8B82,
    GL_TRIANGLE_STRIP = 0x0005, GL_EXTENSIONS = 0x1F03, GL_MAX_TEXTURE_SIZE = 0x0D33,
    GL_PACK_ALIGNMENT = 0x0D05, GL_BLEND = 0x0BE2, GL_SCISSOR_TEST = 0x0C11, GL_DITHER = 0x0BD0,
    GL_ARRAY_BUFFER = 0x8892, GL_NO_ERROR = 0
};

/* DRM fourcc numbers. */
enum {
    XRGB8888 = 0x34325258, ARGB8888 = 0x34325241, XBGR8888 = 0x34324258, ABGR8888 = 0x34324241,
    XRGB2101010 = 0x30335258, ARGB2101010 = 0x30335241, XBGR2101010 = 0x30334258, ABGR2101010 = 0x30334241,
    NV12 = 0x3231564E, P010 = 0x30313050, R8 = 0x20203852, R16 = 0x20363152
};

/* EGL devices tried for a frame the open one does not import. */
enum { DEVICE_LIMIT = 16 };
static const uint64_t INVALID_MODIFIER = 0x00ffffffffffffffULL;

static struct {
    bool loaded, missing;
    void *egl, *gles;
    Proc (*GetProcAddress)(const char *);
    EGLBoolean (*QueryDevices)(EGLint, EGLDeviceEXT *, EGLint *);
    const char *(*QueryDeviceString)(EGLDeviceEXT, EGLint);
    EGLDisplay (*GetPlatformDisplay)(EGLenum, void *, const EGLint *);
    EGLBoolean (*Initialize)(EGLDisplay, EGLint *, EGLint *);
    EGLBoolean (*Terminate)(EGLDisplay);
    const char *(*QueryString)(EGLDisplay, EGLint);
    EGLBoolean (*BindAPI)(EGLenum);
    EGLContext (*CreateContext)(EGLDisplay, EGLConfig, EGLContext, const EGLint *);
    EGLBoolean (*DestroyContext)(EGLDisplay, EGLContext);
    EGLBoolean (*MakeCurrent)(EGLDisplay, EGLSurface, EGLSurface, EGLContext);
    EGLContext (*GetCurrentContext)(void);
    EGLDisplay (*GetCurrentDisplay)(void);
    EGLSurface (*GetCurrentSurface)(EGLint);
    EGLImage (*CreateImage)(EGLDisplay, EGLContext, EGLenum, EGLClientBuffer, const EGLint *);
    EGLBoolean (*DestroyImage)(EGLDisplay, EGLImage);
    void (*ImageTargetTexture)(GLenum, void *);
    void (*GenTextures)(GLsizei, GLuint *);
    void (*DeleteTextures)(GLsizei, const GLuint *);
    void (*BindTexture)(GLenum, GLuint);
    void (*ActiveTexture)(GLenum);
    void (*TexParameteri)(GLenum, GLenum, GLint);
    void (*TexImage2D)(GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void *);
    void (*GenFramebuffers)(GLsizei, GLuint *);
    void (*DeleteFramebuffers)(GLsizei, const GLuint *);
    void (*BindFramebuffer)(GLenum, GLuint);
    void (*FramebufferTexture2D)(GLenum, GLenum, GLenum, GLuint, GLint);
    GLenum (*CheckFramebufferStatus)(GLenum);
    void (*Viewport)(GLint, GLint, GLsizei, GLsizei);
    GLuint (*CreateShader)(GLenum);
    void (*ShaderSource)(GLuint, GLsizei, const GLchar *const *, const GLint *);
    void (*CompileShader)(GLuint);
    void (*GetShaderiv)(GLuint, GLenum, GLint *);
    void (*DeleteShader)(GLuint);
    GLuint (*CreateProgram)(void);
    void (*AttachShader)(GLuint, GLuint);
    void (*BindAttribLocation)(GLuint, GLuint, const GLchar *);
    void (*LinkProgram)(GLuint);
    void (*GetProgramiv)(GLuint, GLenum, GLint *);
    void (*UseProgram)(GLuint);
    GLint (*GetUniformLocation)(GLuint, const GLchar *);
    void (*Uniform1i)(GLint, GLint);
    void (*Uniform1f)(GLint, GLfloat);
    void (*Uniform2f)(GLint, GLfloat, GLfloat);
    void (*BindBuffer)(GLenum, GLuint);
    void (*VertexAttribPointer)(GLuint, GLint, GLenum, GLboolean, GLsizei, const void *);
    void (*EnableVertexAttribArray)(GLuint);
    void (*DrawArrays)(GLenum, GLint, GLsizei);
    void (*PixelStorei)(GLenum, GLint);
    void (*ReadPixels)(GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, void *);
    void (*Disable)(GLenum);
    GLenum (*GetError)(void);
    const GLubyte *(*GetString)(GLenum);
    void (*GetIntegerv)(GLenum, GLint *);
} api;

/* One EGL device with a context that samples external images. */
typedef struct {
    EGLDeviceEXT handle;
    EGLDisplay display;
    EGLContext context;
    GLuint program, planes;
    GLint limit;
    bool modifiers;
} Device;

static Device device;
static bool opened;

static Proc symbol(void *library, const char *name) {
    void *found = library ? dlsym(library, name) : NULL;
    Proc proc = NULL;
    if (found) { memcpy(&proc, &found, sizeof proc); }
    if (!proc && api.GetProcAddress) { proc = api.GetProcAddress(name); }
    return proc;
}

#define LOAD(library, field, name) \
    do { Proc proc = symbol(library, name); if (!proc) { return false; } memcpy(&api.field, &proc, sizeof proc); } while (0)

static bool loadAll(void) {
    api.egl = dlopen("libEGL.so.1", RTLD_NOW | RTLD_LOCAL);
    api.gles = dlopen("libGLESv2.so.2", RTLD_NOW | RTLD_LOCAL);
    if (!api.egl || !api.gles) { return false; }
    LOAD(api.egl, GetProcAddress, "eglGetProcAddress");
    LOAD(api.egl, QueryDevices, "eglQueryDevicesEXT");
    LOAD(api.egl, QueryDeviceString, "eglQueryDeviceStringEXT");
    LOAD(api.egl, GetPlatformDisplay, "eglGetPlatformDisplayEXT");
    LOAD(api.egl, Initialize, "eglInitialize");
    LOAD(api.egl, Terminate, "eglTerminate");
    LOAD(api.egl, QueryString, "eglQueryString");
    LOAD(api.egl, BindAPI, "eglBindAPI");
    LOAD(api.egl, CreateContext, "eglCreateContext");
    LOAD(api.egl, DestroyContext, "eglDestroyContext");
    LOAD(api.egl, MakeCurrent, "eglMakeCurrent");
    LOAD(api.egl, GetCurrentContext, "eglGetCurrentContext");
    LOAD(api.egl, GetCurrentDisplay, "eglGetCurrentDisplay");
    LOAD(api.egl, GetCurrentSurface, "eglGetCurrentSurface");
    LOAD(api.egl, CreateImage, "eglCreateImageKHR");
    LOAD(api.egl, DestroyImage, "eglDestroyImageKHR");
    LOAD(NULL, ImageTargetTexture, "glEGLImageTargetTexture2DOES");
    LOAD(api.gles, GenTextures, "glGenTextures");
    LOAD(api.gles, DeleteTextures, "glDeleteTextures");
    LOAD(api.gles, BindTexture, "glBindTexture");
    LOAD(api.gles, ActiveTexture, "glActiveTexture");
    LOAD(api.gles, TexParameteri, "glTexParameteri");
    LOAD(api.gles, TexImage2D, "glTexImage2D");
    LOAD(api.gles, GenFramebuffers, "glGenFramebuffers");
    LOAD(api.gles, DeleteFramebuffers, "glDeleteFramebuffers");
    LOAD(api.gles, BindFramebuffer, "glBindFramebuffer");
    LOAD(api.gles, FramebufferTexture2D, "glFramebufferTexture2D");
    LOAD(api.gles, CheckFramebufferStatus, "glCheckFramebufferStatus");
    LOAD(api.gles, Viewport, "glViewport");
    LOAD(api.gles, CreateShader, "glCreateShader");
    LOAD(api.gles, ShaderSource, "glShaderSource");
    LOAD(api.gles, CompileShader, "glCompileShader");
    LOAD(api.gles, GetShaderiv, "glGetShaderiv");
    LOAD(api.gles, DeleteShader, "glDeleteShader");
    LOAD(api.gles, CreateProgram, "glCreateProgram");
    LOAD(api.gles, AttachShader, "glAttachShader");
    LOAD(api.gles, BindAttribLocation, "glBindAttribLocation");
    LOAD(api.gles, LinkProgram, "glLinkProgram");
    LOAD(api.gles, GetProgramiv, "glGetProgramiv");
    LOAD(api.gles, UseProgram, "glUseProgram");
    LOAD(api.gles, GetUniformLocation, "glGetUniformLocation");
    LOAD(api.gles, Uniform1i, "glUniform1i");
    LOAD(api.gles, Uniform1f, "glUniform1f");
    LOAD(api.gles, Uniform2f, "glUniform2f");
    LOAD(api.gles, BindBuffer, "glBindBuffer");
    LOAD(api.gles, VertexAttribPointer, "glVertexAttribPointer");
    LOAD(api.gles, EnableVertexAttribArray, "glEnableVertexAttribArray");
    LOAD(api.gles, DrawArrays, "glDrawArrays");
    LOAD(api.gles, PixelStorei, "glPixelStorei");
    LOAD(api.gles, ReadPixels, "glReadPixels");
    LOAD(api.gles, Disable, "glDisable");
    LOAD(api.gles, GetError, "glGetError");
    LOAD(api.gles, GetString, "glGetString");
    LOAD(api.gles, GetIntegerv, "glGetIntegerv");
    return true;
}

static bool load(void) {
    if (!api.loaded) {
        api.loaded = true;
        api.missing = !loadAll();
    }
    return !api.missing;
}

static bool listed(const char *extensions, const char *name) {
    size_t length = strlen(name);
    for (const char *at = extensions; at && (at = strstr(at, name)) != NULL; at += length) {
        if ((at == extensions || at[-1] == ' ') && (at[length] == ' ' || at[length] == '\0')) { return true; }
    }
    return false;
}

/* The thread's context, put back after a read. */
typedef struct {
    EGLDisplay display;
    EGLSurface draw, read;
    EGLContext context;
} Previous;

static Previous remember(void) {
    return (Previous){api.GetCurrentDisplay(), api.GetCurrentSurface(EGL_DRAW), api.GetCurrentSurface(EGL_READ), api.GetCurrentContext()};
}

static void restore(const Previous *previous, EGLDisplay ours) {
    if (previous->display) { api.MakeCurrent(previous->display, previous->draw, previous->read, previous->context); }
    else { api.MakeCurrent(ours, NULL, NULL, NULL); }
}

static GLuint compile(GLenum kind, const char *source) {
    GLuint shader = api.CreateShader(kind);
    GLint done = 0;
    api.ShaderSource(shader, 1, &source, NULL);
    api.CompileShader(shader);
    api.GetShaderiv(shader, GL_COMPILE_STATUS, &done);
    if (!done) { api.DeleteShader(shader); return 0; }
    return shader;
}

/* Both programs cover the framebuffer: framebuffer row 0, the first row
 * glReadPixels returns, samples the image's top row. */
static const char *VERTEX =
    "attribute vec2 position;\n"
    "varying vec2 coordinate;\n"
    "void main() { coordinate = position * 0.5 + 0.5; gl_Position = vec4(position, 0.0, 1.0); }\n";

/* Samples the external image. */
static const char *SAMPLE =
    "#extension GL_OES_EGL_image_external : require\n"
    "#ifdef GL_FRAGMENT_PRECISION_HIGH\nprecision highp float;\n#else\nprecision mediump float;\n#endif\n"
    "uniform samplerExternalOES image;\n"
    "varying vec2 coordinate;\n"
    "void main() { gl_FragColor = texture2D(image, coordinate); }\n";

/* Converts 4:2:0 samples to RGB: `luma` and `chroma` hold one channel each,
 * the chroma plane's texels alternating Cb and Cr. `scale` turns a sampled
 * value into a code value, `offsets` and `ranges` are Y's and C's black or
 * zero and their span, and `weights` are the encoding's Kr and Kb. Each
 * pixel takes the samples of its own texels, unfiltered. */
static const char *CONVERT =
    "#extension GL_OES_EGL_image_external : require\n"
    "precision highp float;\n"
    "uniform samplerExternalOES luma, chroma;\n"
    "uniform vec2 size, offsets, ranges, weights;\n"
    "uniform float scale;\n"
    "varying vec2 coordinate;\n"
    "void main() {\n"
    "  vec2 pixel = min(floor(coordinate * size), size - 1.0);\n"
    "  vec2 pairs = vec2(2.0 * ceil(size.x / 2.0), ceil(size.y / 2.0));\n"
    "  vec2 pair = vec2(2.0 * floor(pixel.x / 2.0), floor(pixel.y / 2.0));\n"
    "  float y = (texture2D(luma, (pixel + 0.5) / size).r * scale - offsets.x) / ranges.x;\n"
    "  float pb = (texture2D(chroma, (pair + vec2(0.5, 0.5)) / pairs).r * scale - offsets.y) / ranges.y;\n"
    "  float pr = (texture2D(chroma, (pair + vec2(1.5, 0.5)) / pairs).r * scale - offsets.y) / ranges.y;\n"
    "  float r = y + 2.0 * (1.0 - weights.x) * pr;\n"
    "  float b = y + 2.0 * (1.0 - weights.y) * pb;\n"
    "  float g = (y - weights.x * r - weights.y * b) / (1.0 - weights.x - weights.y);\n"
    "  gl_FragColor = vec4(clamp(vec3(r, g, b), 0.0, 1.0), 1.0);\n"
    "}\n";

static GLuint linkProgram(const char *fragment) {
    GLuint v = compile(GL_VERTEX_SHADER, VERTEX), f = compile(GL_FRAGMENT_SHADER, fragment);
    GLuint program = v && f ? api.CreateProgram() : 0;
    GLint linked = 0;
    if (program) {
        api.AttachShader(program, v);
        api.AttachShader(program, f);
        api.BindAttribLocation(program, 0, "position");
        api.LinkProgram(program);
        api.GetProgramiv(program, GL_LINK_STATUS, &linked);
    }
    if (v) { api.DeleteShader(v); }
    if (f) { api.DeleteShader(f); }
    if (program && !linked) { program = 0; }
    return program;
}

static void closeDevice(Device *closing) {
    if (closing->context) { api.DestroyContext(closing->display, closing->context); }
    if (closing->display) { api.Terminate(closing->display); }
    *closing = (Device){0};
}

/* A device's display and a GLES 2 context with no surface or config. */
static bool openDevice(EGLDeviceEXT handle, Device *opening) {
    *opening = (Device){0};
    if (!api.QueryDeviceString(handle, EGL_DRM_RENDER_NODE_FILE_EXT)) { return false; }
    EGLDisplay display = api.GetPlatformDisplay(EGL_PLATFORM_DEVICE_EXT, handle, NULL);
    EGLint major = 0, minor = 0;
    if (!display || !api.Initialize(display, &major, &minor)) { return false; }
    opening->handle = handle;
    opening->display = display;
    const char *extensions = api.QueryString(display, EGL_EXTENSIONS);
    if (!listed(extensions, "EGL_EXT_image_dma_buf_import") || !listed(extensions, "EGL_KHR_image_base") ||
        !listed(extensions, "EGL_KHR_surfaceless_context") || !listed(extensions, "EGL_KHR_no_config_context") ||
        !api.BindAPI(EGL_OPENGL_ES_API)) {
        closeDevice(opening);
        return false;
    }
    opening->modifiers = listed(extensions, "EGL_EXT_image_dma_buf_import_modifiers");
    const EGLint attributes[] = {EGL_CONTEXT_CLIENT_VERSION, 2, EGL_NONE};
    opening->context = api.CreateContext(display, NULL, NULL, attributes);
    Previous previous = remember();
    bool ready = opening->context && api.MakeCurrent(display, NULL, NULL, opening->context);
    if (ready) {
        const char *gl = (const char *)api.GetString(GL_EXTENSIONS);
        api.GetIntegerv(GL_MAX_TEXTURE_SIZE, &opening->limit);
        ready = listed(gl, "GL_OES_EGL_image_external") && opening->limit > 0 && (opening->program = linkProgram(SAMPLE)) != 0;
        if (ready) {
            api.UseProgram(opening->program);
            api.Uniform1i(api.GetUniformLocation(opening->program, "image"), 0);
            /* Without high precision in fragment shaders, the driver converts. */
            if ((opening->planes = linkProgram(CONVERT)) != 0) {
                api.UseProgram(opening->planes);
                api.Uniform1i(api.GetUniformLocation(opening->planes, "luma"), 0);
                api.Uniform1i(api.GetUniformLocation(opening->planes, "chroma"), 1);
            }
        }
        restore(&previous, display);
    }
    if (!ready) { closeDevice(opening); }
    return ready;
}

static EGLint low(uint64_t value) {
    uint32_t bits = (uint32_t)(value & 0xffffffffu);
    return bits <= INT32_MAX ? (EGLint)bits : (EGLint)((int64_t)bits - 4294967296LL);
}

/* An image of `fourcc`, `width` by `height`, in the frame's planes from
 * `first` on, `count` of them; with the frame's YUV hints when `hinted`. */
static EGLImage importPlanes(const Device *on, const BtrcDmaBufFrame *frame, uint32_t fourcc, uint32_t width, uint32_t height,
                             uint32_t first, uint32_t count, bool hinted) {
    static const EGLint planeFd[4] = {0x3272, 0x3275, 0x3278, 0x3440};
    static const EGLint planeOffset[4] = {0x3273, 0x3276, 0x3279, 0x3441};
    static const EGLint planePitch[4] = {0x3274, 0x3277, 0x327A, 0x3442};
    static const EGLint planeModifierLow[4] = {0x3443, 0x3445, 0x3447, 0x3449};
    static const EGLint planeModifierHigh[4] = {0x3444, 0x3446, 0x3448, 0x344A};
    const BtrcDmaBufHeader *header = &frame->header;
    if ((int64_t)width > on->limit || (int64_t)height > on->limit) { return NULL; }
    bool modifier = header->modifier != INVALID_MODIFIER;
    if (modifier && header->modifier != 0 && !on->modifiers) { return NULL; }
    EGLint attributes[64];
    size_t n = 0;
    attributes[n++] = EGL_WIDTH; attributes[n++] = (EGLint)width;
    attributes[n++] = EGL_HEIGHT; attributes[n++] = (EGLint)height;
    attributes[n++] = EGL_LINUX_DRM_FOURCC_EXT; attributes[n++] = low(fourcc);
    for (uint32_t i = 0; i < count && first + i < header->planes && i < 4; i++) {
        uint32_t plane = first + i;
        attributes[n++] = planeFd[i]; attributes[n++] = frame->fd[plane];
        attributes[n++] = planeOffset[i]; attributes[n++] = low(header->plane[plane].offset);
        attributes[n++] = planePitch[i]; attributes[n++] = low(header->plane[plane].stride);
        if (modifier && on->modifiers) {
            attributes[n++] = planeModifierLow[i]; attributes[n++] = low(header->modifier);
            attributes[n++] = planeModifierHigh[i]; attributes[n++] = low(header->modifier >> 32);
        }
    }
    if (hinted) {
        const BtrcDmaBufExtension *color = &frame->extension;
        attributes[n++] = EGL_YUV_COLOR_SPACE_HINT_EXT;
        attributes[n++] = color->encoding == BTRC_DMABUF_BT601 ? EGL_ITU_REC601_EXT
                        : color->encoding == BTRC_DMABUF_BT2020 ? EGL_ITU_REC2020_EXT : EGL_ITU_REC709_EXT;
        attributes[n++] = EGL_SAMPLE_RANGE_HINT_EXT;
        attributes[n++] = color->range == BTRC_DMABUF_FULL ? EGL_YUV_FULL_RANGE_EXT : EGL_YUV_NARROW_RANGE_EXT;
    }
    attributes[n++] = EGL_NONE;
    return api.CreateImage(on->display, NULL, EGL_LINUX_DMA_BUF_EXT, NULL, attributes);
}

static bool yuv(uint32_t fourcc) { return fourcc == NV12 || fourcc == P010; }

/* The whole frame as one image, which the driver samples and converts. */
static EGLImage importOn(const Device *on, const BtrcDmaBufFrame *frame) {
    const BtrcDmaBufHeader *header = &frame->header;
    return importPlanes(on, frame, header->fourcc, header->width, header->height, 0, header->planes, yuv(header->fourcc));
}

/* Whether a plane's bytes sit where they would for any format of its width
 * in bytes: a linear layout, or Intel's or NVIDIA's tiling, which lay out
 * bytes and not texels. */
static bool byteLayout(uint64_t modifier) {
    uint64_t vendor = modifier >> 56;
    return modifier != INVALID_MODIFIER && (modifier == 0 || vendor == 0x01 || vendor == 0x03);
}

/* Draws the images, bound to texture units 0 on, into an RGBA8 framebuffer
 * with the program in use, and reads it. The context is current. */
static unsigned char *draw(EGLImage *images, int count, uint32_t width, uint32_t height) {
    static const GLfloat corners[] = {-1.0f, -1.0f, 1.0f, -1.0f, -1.0f, 1.0f, 1.0f, 1.0f};
    size_t size = (size_t)width * height * 4;
    unsigned char *rows = malloc(size);
    if (!rows) { return NULL; }
    while (api.GetError() != GL_NO_ERROR) {}
    GLuint textures[3] = {0, 0, 0}, framebuffer = 0, target = 0;
    api.GenTextures(count + 1, textures);
    for (int i = 0; i < count; i++) {
        api.ActiveTexture(GL_TEXTURE0 + (GLenum)i);
        api.BindTexture(GL_TEXTURE_EXTERNAL_OES, textures[i]);
        api.TexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        api.TexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        api.TexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        api.TexParameteri(GL_TEXTURE_EXTERNAL_OES, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        api.ImageTargetTexture(GL_TEXTURE_EXTERNAL_OES, images[i]);
    }
    target = textures[count];
    api.ActiveTexture(GL_TEXTURE0 + (GLenum)count);
    api.BindTexture(GL_TEXTURE_2D, target);
    api.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, (GLsizei)width, (GLsizei)height, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    api.GenFramebuffers(1, &framebuffer);
    api.BindFramebuffer(GL_FRAMEBUFFER, framebuffer);
    api.FramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, target, 0);
    bool ok = api.CheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    if (ok) {
        api.Disable(GL_BLEND);
        api.Disable(GL_SCISSOR_TEST);
        api.Disable(GL_DITHER);
        api.BindBuffer(GL_ARRAY_BUFFER, 0);
        api.VertexAttribPointer(0, 2, GL_FLOAT, 0, 0, corners);
        api.EnableVertexAttribArray(0);
        api.Viewport(0, 0, (GLsizei)width, (GLsizei)height);
        api.DrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        api.PixelStorei(GL_PACK_ALIGNMENT, 4);
        api.ReadPixels(0, 0, (GLsizei)width, (GLsizei)height, GL_RGBA, GL_UNSIGNED_BYTE, rows);
        ok = api.GetError() == GL_NO_ERROR;
    }
    api.BindFramebuffer(GL_FRAMEBUFFER, 0);
    api.DeleteFramebuffers(1, &framebuffer);
    api.DeleteTextures(count + 1, textures);
    api.ActiveTexture(GL_TEXTURE0);
    if (!ok) { free(rows); rows = NULL; }
    return rows;
}

/* The program's uniforms for the frame's encoding, range and bit depth. */
static void setConversion(GLuint program, const BtrcDmaBufFrame *frame) {
    static const GLfloat kr[] = {0.2126f, 0.299f, 0.2627f}, kb[] = {0.0722f, 0.114f, 0.0593f};
    const BtrcDmaBufHeader *header = &frame->header;
    bool ten = header->fourcc == P010, full = frame->extension.range == BTRC_DMABUF_FULL;
    uint32_t encoding = frame->extension.encoding <= BTRC_DMABUF_BT2020 ? frame->extension.encoding : BTRC_DMABUF_BT709;
    /* An R16 sample of P010 holds 10 bits in its high bits. */
    GLfloat step = ten ? 4.0f : 1.0f, most = ten ? 1023.0f : 255.0f;
    api.Uniform1f(api.GetUniformLocation(program, "scale"), ten ? 65535.0f / 64.0f : 255.0f);
    api.Uniform2f(api.GetUniformLocation(program, "size"), (GLfloat)header->width, (GLfloat)header->height);
    api.Uniform2f(api.GetUniformLocation(program, "offsets"), full ? 0.0f : 16.0f * step, 128.0f * step);
    api.Uniform2f(api.GetUniformLocation(program, "ranges"), full ? most : 219.0f * step, full ? most : 224.0f * step);
    api.Uniform2f(api.GetUniformLocation(program, "weights"), kr[encoding], kb[encoding]);
}

/* A 4:2:0 frame converted from its planes' samples, or NULL when the device
 * does not import the planes one by one. */
static unsigned char *readPlanes(const Device *on, const BtrcDmaBufFrame *frame) {
    const BtrcDmaBufHeader *header = &frame->header;
    if (!on->planes || header->planes != 2 || !byteLayout(header->modifier)) { return NULL; }
    uint32_t channel = header->fourcc == P010 ? R16 : R8;
    EGLImage images[2] = {
        importPlanes(on, frame, channel, header->width, header->height, 0, 1, false),
        importPlanes(on, frame, channel, 2 * ((header->width + 1) / 2), (header->height + 1) / 2, 1, 1, false),
    };
    unsigned char *rows = NULL;
    Previous previous = remember();
    if (images[0] && images[1] && api.MakeCurrent(on->display, NULL, NULL, on->context)) {
        api.UseProgram(on->planes);
        setConversion(on->planes, frame);
        rows = draw(images, 2, header->width, header->height);
        restore(&previous, on->display);
    }
    for (int i = 0; i < 2; i++) { if (images[i]) { api.DestroyImage(on->display, images[i]); } }
    return rows;
}

static unsigned char *readOn(const Device *on, const BtrcDmaBufFrame *frame, bool *planes) {
    unsigned char *rows = yuv(frame->header.fourcc) ? readPlanes(on, frame) : NULL;
    *planes = rows != NULL;
    if (rows) { return rows; }
    EGLImage image = importOn(on, frame);
    if (!image) { return NULL; }
    Previous previous = remember();
    if (api.MakeCurrent(on->display, NULL, NULL, on->context)) {
        api.UseProgram(on->program);
        rows = draw(&image, 1, frame->header.width, frame->header.height);
        restore(&previous, on->display);
    }
    api.DestroyImage(on->display, image);
    return rows;
}

static bool known(uint32_t fourcc) {
    switch (fourcc) {
    case XRGB8888: case ARGB8888: case XBGR8888: case ABGR8888:
    case XRGB2101010: case ARGB2101010: case XBGR2101010: case ABGR2101010:
    case NV12: case P010:
        return true;
    default:
        return false;
    }
}

unsigned char *btrcLinuxFrameReadGles(const BtrcDmaBufFrame *frame, bool *planes) {
    const BtrcDmaBufHeader *header = &frame->header;
    *planes = false;
    if (!known(header->fourcc) || header->planes < 1 || header->planes > 4 || !load()) { return NULL; }
    if (opened) {
        unsigned char *rows = readOn(&device, frame, planes);
        if (rows) { return rows; }
    }
    EGLDeviceEXT handles[DEVICE_LIMIT];
    EGLint count = 0;
    if (!api.QueryDevices(DEVICE_LIMIT, handles, &count)) { return NULL; }
    for (EGLint i = 0; i < count; i++) {
        /* A device's display is one handle: the open device is not opened
         * again, which would end it when the attempt closes. */
        Device candidate;
        if ((opened && handles[i] == device.handle) || !openDevice(handles[i], &candidate)) { continue; }
        unsigned char *rows = readOn(&candidate, frame, planes);
        if (rows) {
            if (opened) { closeDevice(&device); }
            device = candidate;
            opened = true;
            return rows;
        }
        closeDevice(&candidate);
    }
    return NULL;
}
