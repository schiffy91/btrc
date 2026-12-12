/* The Wayland shared frame's compositor buffers, driven without a compositor.
 *
 * Each frame in planes the view has not shown before is imported as a new
 * wl_buffer, and a view keeps BUFFER_LIMIT of them. This imports more
 * distinct frames than that into one view, as place() does: take the
 * buffer, attach it, and let the compositor release the one shown before.
 * Built with AddressSanitizer, a buffer that the cache frees before it is
 * attached fails the run.
 *
 * The source is included so its static helpers can be driven; the Wayland
 * wire, the event loop and the DMA-BUF receiver are stubbed below. */
#include "../../../../src/stdlib/UI/Native/Linux/Wayland/SharedFrame.c"

#include <stdarg.h>

enum { OBJECT_LIMIT = 4096, FRAMES = 24 };

static struct {
    void *owner;
    BtrcWaylandDispatch dispatch;
} objects[OBJECT_LIMIT];
static uint32_t nextObject = 2;
static uint32_t pendingCallback;

uint32_t btrcWaylandObject(BtrcWaylandWire *wire, const char *interface, void *owner, BtrcWaylandDispatch dispatch, uint32_t fdEventMask) {
    (void)wire;
    (void)fdEventMask;
    if (nextObject >= OBJECT_LIMIT) { return 0; }
    uint32_t id = nextObject++;
    objects[id].owner = owner;
    objects[id].dispatch = dispatch;
    if (strcmp(interface, "wl_callback") == 0) { pendingCallback = id; }
    return id;
}

bool btrcWaylandSend(BtrcWaylandWire *wire, uint32_t object, unsigned opcode, const char *signature, ...) {
    (void)wire;
    (void)opcode;
    (void)signature;
    return object != 0;
}

void btrcWaylandRetire(BtrcWaylandWire *wire, uint32_t object) {
    (void)wire;
    if (object < OBJECT_LIMIT) { objects[object].owner = NULL; objects[object].dispatch = NULL; }
}

/* The compositor imports every frame: the sync callback is answered and no
 * zwp_linux_buffer_params_v1.failed arrives. */
int btrcWaylandPoll(BtrcWaylandWire *wire, int timeoutMs) {
    (void)timeoutMs;
    uint32_t id = pendingCallback;
    pendingCallback = 0;
    if (!id || !objects[id].dispatch) { return -1; }
    BtrcWaylandEvent event = {wire, NULL, 0, true};
    objects[id].dispatch(objects[id].owner, id, 0, &event);
    return 1;
}

long long btrcWaylandMilliseconds(void) { return 0; }
uint32_t btrcWaylandUint(BtrcWaylandEvent *event) { (void)event; return 0; }
bool btrcWaylandWake(BtrcWaylandWire *wire) { (void)wire; return true; }

/* Not reached by the buffer cache. */
const void *btrcWaylandArray(BtrcWaylandEvent *event, uint32_t *size) { (void)event; *size = 0; return NULL; }
int btrcWaylandFd(BtrcWaylandEvent *event) { (void)event; return -1; }
const char *btrcWaylandString(BtrcWaylandEvent *event) { (void)event; return ""; }
BtrcWaylandDisplay *btrcWaylandPlatformDisplay(void) { return NULL; }
BtrcShimWindow *btrcWaylandPlatformWindows(void) { return NULL; }
bool btrcWaylandWindowMapped(const BtrcWaylandWindow *window) { (void)window; return false; }
bool btrcWaylandQueueEvent(BtrcWaylandDisplay *display, BtrcShimEvent event) { (void)display; (void)event; return false; }
void btrcWaylandPictureStorage(BtrcShimControl *picture, unsigned char *pixels, size_t stride, int width, int height,
                               enum BtrcWaylandPixelLayout layout, void *owner, void (*release)(void *)) {
    (void)picture; (void)pixels; (void)stride; (void)width; (void)height; (void)layout; (void)owner; (void)release;
}
BtrcShimControl *btrcShimPictureCreate(unsigned int id) { (void)id; return NULL; }
void btrcShimPictureSet(BtrcShimControl *picture, const unsigned char *pixels, int width, int height) {
    (void)picture; (void)pixels; (void)width; (void)height;
}
void btrcShimControlDestroy(BtrcShimControl *control) { (void)control; }
void btrcExternalControlRegisterPoller(int (*poll)(void *context), void *context) { (void)poll; (void)context; }
BtrcDmaBufReceiver *btrcDmaBufListen(int producerPid) { (void)producerPid; return NULL; }
const char *btrcDmaBufAddress(BtrcDmaBufReceiver *receiver) { (void)receiver; return ""; }
void btrcDmaBufDisconnect(BtrcDmaBufReceiver *receiver) { (void)receiver; }
int btrcDmaBufTake(BtrcDmaBufReceiver *receiver, BtrcDmaBufFrame *frame) { (void)receiver; (void)frame; return 0; }
int btrcDmaBufDescriptor(BtrcDmaBufReceiver *receiver) { (void)receiver; return -1; }
void btrcDmaBufRelease(BtrcDmaBufFrame *frame) { (void)frame; }

int main(void) {
    BtrcWaylandDisplay display;
    memset(&display, 0, sizeof display);
    BtrcLinuxFrameView view;
    memset(&view, 0, sizeof view);
    view.display = &display;
    imports.global = 1;
    /* Every frame stays open, so each one's planes are a distinct file. */
    int planes[FRAMES];
    for (int index = 0; index < FRAMES; index++) {
        planes[index] = memfd_create("shared-frame", MFD_CLOEXEC);
        if (planes[index] < 0) { perror("memfd_create"); return 2; }
        BtrcDmaBufFrame frame;
        memset(&frame, 0, sizeof frame);
        frame.header.width = 64;
        frame.header.height = 64;
        frame.header.fourcc = XRGB8888;
        frame.header.planes = 1;
        frame.header.plane[0].stride = 256;
        frame.fd[0] = planes[index];
        Buffer *buffer = bufferFor(&view, &frame);
        if (!buffer) { fprintf(stderr, "frame %d was not imported\n", index); return 1; }
        /* What place() does with it: attach the buffer, then the compositor
         * releases the one it showed before. */
        if (!buffer->object) { fprintf(stderr, "frame %d has no wl_buffer\n", index); return 1; }
        Buffer *previous = view.attached;
        buffer->busy = true;
        buffer->used = ++view.clock;
        view.attached = buffer;
        if (previous && previous != buffer) {
            BtrcWaylandEvent released = {display.wire, NULL, 0, true};
            bufferEvent(previous, previous->object, 0, &released);
        }
    }
    size_t kept = 0;
    bool newestKept = false;
    for (Buffer *buffer = view.buffers; buffer; buffer = buffer->next) {
        if (!buffer->doomed) { kept++; }
        if (buffer == view.attached) { newestKept = true; }
    }
    if (kept > BUFFER_LIMIT || !newestKept) {
        fprintf(stderr, "the view keeps %zu buffers%s\n", kept, newestKept ? "" : " and lost the attached one");
        return 1;
    }
    while (view.buffers) { freeBuffer(&view, view.buffers, true); }
    for (int index = 0; index < FRAMES; index++) { close(planes[index]); }
    printf("imported %d frames, kept %zu\n", FRAMES, kept);
    return 0;
}
