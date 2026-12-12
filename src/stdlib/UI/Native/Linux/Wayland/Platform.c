/* The desktop GUI shim owns one event loop per process. Only its wake
 * operation crosses threads, as permitted by the wire transport. */
#define _POSIX_C_SOURCE 200809L
#include "../../Shim/ShimBuiltinNames.h"
#include "Platform.h"
#include "WaylandAlert.h"
#include "Accessibility.h"
#include "WirePrivate.h"
#include "Client.h"
#include "Clipboard.h"
#include "TextField.h"
#include "../../Shim/ShimInjectUtil.h"
#include "../../Shim/ShimAccessibility.h"
#include "../../EmbeddedWebHost/BtrcEmbeddedWebHost.h"
#include <errno.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static _Atomic(BtrcWaylandDisplay *) display;
static BtrcShimWindow *windows;
static pthread_t thread;
static int openError;
static bool disconnected;
static int (*accessibilityService)(int *, int *);
static BtrcShimLiveResizeFn liveResizeCallback;
typedef struct {
    int (*poll)(void *);
    void *context;
} ExternalPoller;
enum { EXTERNAL_POLLER_CAPACITY = 8 };
static ExternalPoller externalPollers[EXTERNAL_POLLER_CAPACITY];
static size_t externalPollerCount;

void btrcShimExternalRegisterPoller(int (*poll)(void *context), void *context) {
    if (!poll) { return; }
    for (size_t i = 0; i < externalPollerCount; i++) {
        if (externalPollers[i].poll == poll && externalPollers[i].context == context) { return; }
    }
    if (externalPollerCount < EXTERNAL_POLLER_CAPACITY) {
        externalPollers[externalPollerCount++] = (ExternalPoller){poll, context};
    }
}

static int runExternalPollers(void) {
    int wait = -1;
    for (size_t i = 0; i < externalPollerCount; i++) {
        int next = externalPollers[i].poll(externalPollers[i].context);
        if (next >= 0 && (wait < 0 || next < wait)) { wait = next; }
    }
    return wait;
}

void btrcWaylandAccessibilityInstall(int (*service)(int *, int *)) {
    accessibilityService = service;
    if (display) { display->accessibilityService = service; }
}

void btrcShimSetLiveResizeCallback(BtrcShimLiveResizeFn callback) {
    liveResizeCallback = callback;
    BtrcWaylandDisplay *current = display;
    if (current) { current->liveResize = callback; }
}

bool btrcShimInit(void) {
    if (display) { return !disconnected; }
    BtrcWaylandDisplay *opened = btrcWaylandDisplayOpen();
    if (!opened) { openError = errno; return false; }
    thread = pthread_self();
    opened->editContext = btrcWaylandSceneEditContext;
    opened->deleteAround = btrcWaylandSceneDeleteAround;
    opened->accessibilityChanged = btrcWaylandAccessibilityChanged;
    opened->accessibilityService = accessibilityService;
    opened->routeInput = btrcWaylandSceneInput;
    opened->liveResize = liveResizeCallback;
    display = opened;
    return true;
}

bool btrcShimIsMainThread(void) { return !display || pthread_equal(thread, pthread_self()); }

const char *btrcShimError(void) {
    return display ? btrcWaylandDisplayError(display) : (openError ? strerror(openError) : "");
}

unsigned long long btrcShimTicksNS(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (unsigned long long)now.tv_sec * 1000000000 + (unsigned long long)now.tv_nsec;
}

BtrcShimWindow *btrcWaylandPlatformWindows(void) { return windows; }
BtrcWaylandDisplay *btrcWaylandPlatformDisplay(void) { return disconnected ? NULL : display; }

BtrcShimWindow *btrcShimWindowCreate(const char *title, int width, int height) {
    if (!display || disconnected) { return NULL; }
    BtrcShimWindow *w = calloc(1, sizeof(*w));
    if (!w) { return NULL; }
    w->native = btrcWaylandWindowCreate(display, title, width, height);
    if (!w->native) { free(w); return NULL; }
    if (!btrcWaylandAttachMenuBar(w)) { btrcWaylandWindowDestroy(w->native); free(w); return NULL; }
    w->next = windows;
    windows = w;
    return w;
}

void btrcShimWindowDestroy(BtrcShimWindow *w) {
    if (!w) { return; }
    BtrcShimWindow **where = &windows;
    while (*where && *where != w) { where = &(*where)->next; }
    if (*where) { *where = w->next; }
    btrcShimAccessibilityForget(w);
    btrcWaylandAccessibilityChanged();
    btrcWaylandSceneClose(w);
    btrcWaylandWindowDestroy(w->native);
    free(w);
}

unsigned int btrcShimWindowId(BtrcShimWindow *w) { return btrcWaylandWindowId(w->native); }
bool btrcShimWindowShow(BtrcShimWindow *w) { btrcWaylandAccessibilityChanged(); return btrcWaylandWindowShow(w->native); }
bool btrcShimWindowPresentSheet(BtrcShimWindow *w, BtrcShimWindow *parent) {
    if (!w || !parent || w == parent) { return false; }
    (void)btrcWaylandWindowMakeDialog(w->native, parent->native);
    btrcWaylandAccessibilityChanged();
    return btrcWaylandWindowShow(w->native);
}
bool btrcShimWindowHide(BtrcShimWindow *w) { btrcWaylandAccessibilityChanged(); return btrcWaylandWindowHide(w->native); }
bool btrcShimWindowIsHidden(BtrcShimWindow *w) { return !w->native->visible; }
bool btrcShimWindowIsMinimized(BtrcShimWindow *w) { return w->native->suspended; }
int btrcShimWindowRefreshRateMillihertz(BtrcShimWindow *w) { return btrcWaylandWindowRefreshRateMillihertz(w ? w->native : NULL); }
long long btrcShimWindowDisplayId(BtrcShimWindow *w) { return btrcWaylandWindowDisplayId(w ? w->native : NULL); }
void btrcShimWindowSetDisplayFrameActive(BtrcShimWindow *w, bool active) { btrcWaylandWindowSetDisplayFrameActive(w ? w->native : NULL, active); }
void btrcShimWindowSetCursor(BtrcShimWindow *w, int kind) { btrcWaylandWindowCursor(w->native, kind); }
bool btrcShimWindowSetPixelCursor(BtrcShimWindow *w, const unsigned char *rgba, int width, int height, int hotX, int hotY, double scale) {
    return btrcWaylandWindowPixelCursor(w ? w->native : NULL, rgba, width, height, hotX, hotY, scale);
}
bool btrcShimWindowSupportsMode(BtrcShimWindow *w, int mode) { return w && btrcWaylandWindowSupportsMode(w->native, mode); }
void btrcShimWindowRequestMode(BtrcShimWindow *w, int mode, bool on) { if (w) { btrcWaylandWindowRequestMode(w->native, mode, on); } }
bool btrcShimWindowModeActive(BtrcShimWindow *w, int mode) { return w && btrcWaylandWindowModeActive(w->native, mode); }
void btrcShimWindowSetExtendedDynamicRange(BtrcShimWindow *w, bool enabled) { btrcWaylandWindowSetEdr(w ? w->native : NULL, enabled); }
double btrcShimWindowCurrentEdrHeadroom(BtrcShimWindow *w) { return btrcWaylandWindowCurrentEdrHeadroom(w ? w->native : NULL); }
double btrcShimWindowPotentialEdrHeadroom(BtrcShimWindow *w) { return btrcWaylandWindowPotentialEdrHeadroom(w ? w->native : NULL); }
void btrcShimWindowSetColorSpace(BtrcShimWindow *w, int colorSpace) { btrcWaylandWindowSetColorSpace(w ? w->native : NULL, colorSpace); }
void btrcShimWindowSetTitle(BtrcShimWindow *w, const char *title) { btrcWaylandAccessibilityChanged(); btrcWaylandWindowTitle(w->native, title); }
void btrcShimWindowSetSize(BtrcShimWindow *w, int width, int height) { btrcWaylandWindowResize(w->native, width, height); }
void btrcShimWindowSetMinimumSize(BtrcShimWindow *w, int width, int height) { btrcWaylandWindowMinimum(w->native, width, height); }
int btrcShimWindowWidth(BtrcShimWindow *w) { return btrcWaylandWindowWidth(w->native); }
int btrcShimWindowHeight(BtrcShimWindow *w) { return btrcWaylandWindowHeight(w->native); }
int btrcShimWindowPixelWidth(BtrcShimWindow *w) { return btrcWaylandWindowPixelWidth(w->native); }
int btrcShimWindowPixelHeight(BtrcShimWindow *w) { return btrcWaylandWindowPixelHeight(w->native); }
double btrcShimWindowPixelDensity(BtrcShimWindow *w) { return btrcWaylandWindowPixelDensity(w->native); }
void btrcShimWindowSafeAreaInsets(BtrcShimWindow *w, double *top, double *bottom, double *left, double *right) {
    (void)w;
    if (top) { *top = 0.0; }
    if (bottom) { *bottom = 0.0; }
    if (left) { *left = 0.0; }
    if (right) { *right = 0.0; }
}
int btrcShimInputModality(void) { return btrcWaylandInputModality(display); }
bool btrcShimWindowSupportsSoftware(BtrcShimWindow *w) { return w != NULL; }
bool btrcShimWindowShowsPictures(BtrcShimWindow *w) { return w->gpu == NULL; }

void btrcShimWindowStartTextInput(BtrcShimWindow *w) { btrcWaylandWindowTextInput(w->native, true); }
void btrcShimWindowStopTextInput(BtrcShimWindow *w) { btrcWaylandWindowTextInput(w->native, false); }
void btrcShimWindowClearComposition(BtrcShimWindow *w) {
    btrcWaylandUpdateTextInputs(w->native, true);
}
void btrcShimWindowSetTextInputArea(BtrcShimWindow *w, int x, int y, int width, int height) {
    BtrcWaylandWindow *n = w->native;
    if (n->textX == x && n->textY == y && n->textWidth == width && n->textHeight == height) { return; }
    n->textX = x; n->textY = y; n->textWidth = width; n->textHeight = height;
    if (n->textInput) { btrcWaylandUpdateTextInputs(n, false); }
}
bool btrcShimWindowTextInputActive(BtrcShimWindow *w) { return w->native->textInput; }

bool btrcShimPushWake(void) {
    BtrcWaylandDisplay *current = display;
    return current && btrcWaylandDisplayWake(current);
}

int btrcShimWaitEvent(BtrcShimEvent *out, int timeout) {
    if (!display || !out) { return 0; }
    long long deadline = timeout >= 0 ? btrcWaylandMilliseconds() + timeout : 0;
    int remaining = timeout;
    for (;;) {
        int externalWait = runExternalPollers();
        if (btrcWaylandDisplayPop(display, out)) { return 1; }
        if (disconnected) { return 0; }
        int wait = btrcWaylandSceneAdvance(remaining);
        if (externalWait >= 0 && (wait < 0 || externalWait < wait)) { wait = externalWait; }
        int result = btrcWaylandDisplayPoll(display, wait);
        if (result < 0) {
            disconnected = true;
            *out = (BtrcShimEvent){.type = BTRC_SHIM_EVENT_QUIT};
            return 1;
        }
        (void)runExternalPollers();
        if (btrcWaylandDisplayPop(display, out)) { return 1; }
        if (timeout >= 0) {
            long long left = deadline - btrcWaylandMilliseconds();
            if (left <= 0) { return 0; }
            remaining = (int)left;
        }
    }
}

int btrcShimPollEvent(BtrcShimEvent *out) { return btrcShimWaitEvent(out, 0); }

void btrcShimWindowShowMessage(BtrcShimWindow *window, const char *title, const char *message) {
    (void)btrcWaylandShowAlert(window, title, message);
}

int btrcShimWindowConfirm(BtrcShimWindow *window, const char *title, const char *message, const char *packedButtons, int count) {
    return btrcWaylandShowConfirm(window, title, message, packedButtons, count);
}

char *btrcShimWindowPrompt(BtrcShimWindow *window, const char *title, const char *message, const char *defaultValue, const char *placeholder, const char *confirmLabel, const char *cancelLabel) {
    return btrcWaylandShowPrompt(window, title, message, defaultValue, placeholder, confirmLabel, cancelLabel);
}

void btrcShimWindowBeginBatchUpdates(BtrcShimWindow *window) {
    if (!window || !window->native) { return; }
    btrcWaylandWindowBeginBatch(window->native);
}

void btrcShimWindowEndBatchUpdates(BtrcShimWindow *window) {
    if (!window || !window->native) { return; }
    if (window->native->batchDepth == 1 && window->native->batchScenePending) {
        window->native->batchScenePending = false;
        btrcWaylandScenePresent(window);
    }
    btrcWaylandWindowEndBatch(window->native);
}

/* Directory selection on Linux uses org.freedesktop.portal.FileChooser via
 * Linux.PortalDirectoryPickerProvider; no toolkit folder dialog exists here. */
BtrcShimFolderDialog *btrcShimFolderDialogOpen(BtrcShimWindow *window, const char *initialDirectory, const char *title) {
    (void)window;
    (void)initialDirectory;
    (void)title;
    return NULL;
}
int btrcShimFolderDialogState(BtrcShimFolderDialog *dialog) { (void)dialog; return 3; }
const char *btrcShimFolderDialogPath(const BtrcShimFolderDialog *dialog) { (void)dialog; return ""; }
void btrcShimFolderDialogRelease(BtrcShimFolderDialog *dialog) { (void)dialog; }

BtrcShimFileDialog *btrcShimFileDialogOpen(BtrcShimWindow *window, int mode, const char *title, const char *initialDirectory, const char *defaultName, const char *filters, bool canCreateDirectories) {
    (void)window;
    (void)mode;
    (void)title;
    (void)initialDirectory;
    (void)defaultName;
    (void)filters;
    (void)canCreateDirectories;
    return NULL;
}
int btrcShimFileDialogState(BtrcShimFileDialog *dialog) { (void)dialog; return 4; }
int btrcShimFileDialogPathCount(const BtrcShimFileDialog *dialog) { (void)dialog; return 0; }
const char *btrcShimFileDialogPathAt(const BtrcShimFileDialog *dialog, int index) { (void)dialog; (void)index; return ""; }
void btrcShimFileDialogRelease(BtrcShimFileDialog *dialog) { (void)dialog; }

bool btrcWaylandQueuePush(const BtrcShimEvent *event, const char *text) {
    BtrcWaylandDisplay *current = display;
    return current && btrcWaylandDisplayPushDirect(current, event, text);
}
int btrcWaylandQueueCount(unsigned int firstType, unsigned int lastType) {
    BtrcWaylandDisplay *current = display;
    return current ? btrcWaylandDisplayQueued(current, firstType, lastType) : 0;
}
void btrcWaylandQueueFlush(void) {
    BtrcWaylandDisplay *current = display;
    if (current) { btrcWaylandDisplayFlush(current); }
}
void btrcWaylandQueueFilter(bool (*accept)(const BtrcShimEvent *event)) {
    BtrcWaylandDisplay *current = display;
    if (current) { btrcWaylandDisplayFilter(current, accept); }
}

int btrcShimAutomationDisplay(void) { return display ? BTRC_SHIM_DISPLAY_WAYLAND : BTRC_SHIM_DISPLAY_NONE; }

int btrcShimTouchCapability(void) { return BTRC_SHIM_TOUCH_SUPPORTS_DIRECT; }
const char* btrcShimTouchLimitation(void) {
    return "Wayland exposes trackpad gestures but no raw trackpad contacts";
}

unsigned int btrcShimWindowNamed(const char *title) {
    for (BtrcShimWindow *w = windows; w; w = w->next) {
        if (title && !strcmp(w->native->title, title)) { return btrcShimWindowId(w); }
    }
    return 0;
}

int btrcShimAutomationTextFocused(unsigned int window) {
    for (BtrcShimWindow *w = windows; w; w = w->next) {
        if (btrcShimWindowId(w) == window) { return btrcWaylandFieldState(w->focused) != NULL; }
    }
    return 0;
}

int btrcShimAutomationWindows(void) {
    int n = 0;
    for (BtrcShimWindow *w = windows; w; w = w->next) { ++n; }
    return n;
}

unsigned int btrcShimModState(void) { return display ? display->modifiers : 0; }

unsigned long btrcShimAutomationSerial(void) { return display ? display->arrivals : 0; }

int btrcShimAutomationPointer(unsigned int window, double *x, double *y) {
    return display && x && y && btrcWaylandPointerPosition(display, window, x, y);
}

int btrcShimAutomationAwait(unsigned long serial, int timeout) {
    if (!display || disconnected) { return 0; }
    if (timeout <= 0) { return serial != display->arrivals; }
    long long deadline = btrcWaylandMilliseconds() + timeout;
    unsigned long seen = serial;
    long long quiet = 0;
    for (;;) {
        long long now = btrcWaylandMilliseconds();
        if (seen != display->arrivals) { seen = display->arrivals; quiet = now + 20; }
        if (now >= deadline || (quiet && now >= quiet)) { return seen != serial; }
        int wait = (int)((quiet && quiet < deadline ? quiet : deadline) - now);
        if (btrcWaylandDisplayPoll(display, wait) < 0) { return 0; }
    }
}

bool btrcShimSetClipboardText(const char *text) { return btrcWaylandClipboardSet(btrcWaylandActiveClipboard(display), text); }
bool btrcShimHasClipboardText(void) { return btrcWaylandClipboardHas(btrcWaylandActiveClipboard(display)); }
char *btrcShimGetClipboardText(void) { return btrcWaylandClipboardRead(btrcWaylandActiveClipboard(display)); }
void btrcShimFree(char *text) { free(text); }

static BtrcShimWindow *btrcWaylandWindowById(unsigned int windowId) {
    for (BtrcShimWindow *w = windows; w; w = w->next) {
        if (btrcShimWindowId(w) == windowId) { return w; }
    }
    return NULL;
}

static bool btrcWaylandInjectEmit(void *ctx, const BtrcShimEvent *event, const char *text) {
    (void)ctx;
    BtrcWaylandDisplay *current = display;
    if (!current || !event) { return false; }
    if (event->type < BTRC_SHIM_EVENT_CONTROL_ACTIVATED) {
        bool handled = false;
        if (btrcWaylandSceneInput(current, event, &handled) && handled) {
            (void)btrcWaylandDisplayWake(current);
            return true;
        }
    }
    bool pushed = btrcWaylandQueuePush(event, text);
    if (pushed) { (void)btrcWaylandDisplayWake(current); }
    return pushed;
}

bool btrcShimInjectClick(unsigned int windowId, double x, double y, int button, int clickCount) {
    if (!btrcWaylandWindowById(windowId)) { return false; }
    return btrcShimEmitClickEvents(btrcWaylandInjectEmit, NULL, windowId, x, y, button, clickCount);
}

bool btrcShimInjectDrag(unsigned int windowId, double fromX, double fromY, double toX, double toY, int steps) {
    if (!btrcWaylandWindowById(windowId)) { return false; }
    return btrcShimEmitDragEvents(btrcWaylandInjectEmit, NULL, windowId, fromX, fromY, toX, toY, steps);
}

bool btrcShimInjectScroll(unsigned int windowId, double x, double y, double dx, double dy, bool momentum) {
    if (!btrcWaylandWindowById(windowId)) { return false; }
    return btrcShimEmitScrollEvents(btrcWaylandInjectEmit, NULL, windowId, x, y, dx, dy, momentum);
}

bool btrcShimInjectTwoFingerSwipe(unsigned int windowId, double x, double y, double dx, double dy, int steps) {
    if (!btrcWaylandWindowById(windowId)) { return false; }
    double nowSec = (double)btrcShimTicksNS() / 1e9;
    return btrcShimEmitTwoFingerSwipeEvents(btrcWaylandInjectEmit, NULL, windowId, x, y, dx, dy, steps, nowSec);
}

bool btrcShimInjectPinch(unsigned int windowId, double x, double y, double magnification, int steps) {
    if (!btrcWaylandWindowById(windowId)) { return false; }
    double nowSec = (double)btrcShimTicksNS() / 1e9;
    return btrcShimEmitPinchEvents(btrcWaylandInjectEmit, NULL, windowId, x, y, magnification, steps, nowSec);
}

bool btrcShimInjectKey(unsigned int windowId, const char *keyName, const char *text, unsigned int modifiers) {
    if (!btrcWaylandWindowById(windowId)) { return false; }
    return btrcShimEmitKeyEvents(btrcWaylandInjectEmit, NULL, windowId, keyName, text, modifiers);
}

unsigned char *btrcShimCaptureWindowRgba(unsigned int windowId, int *outWidth, int *outHeight) {
    if (!outWidth || !outHeight) { return NULL; }
    *outWidth = 0;
    *outHeight = 0;
    BtrcShimWindow *w = btrcWaylandWindowById(windowId);
    if (!w) { return NULL; }
    int pw = btrcShimWindowPixelWidth(w);
    int ph = btrcShimWindowPixelHeight(w);
    if (pw <= 0 || ph <= 0) { return NULL; }
    if ((size_t)pw > SIZE_MAX / 4u || (size_t)ph > (SIZE_MAX / 4u) / (size_t)pw) { return NULL; }
    size_t byteCount = (size_t)pw * (size_t)ph * 4u;
    unsigned char *rgba = (unsigned char *)calloc(1u, byteCount);
    if (!rgba) { return NULL; }
    if (w->background && w->backgroundWidth == pw && w->backgroundHeight == ph) {
        memcpy(rgba, w->background, byteCount);
    } else {
        for (size_t i = 0u; i < byteCount; i += 4u) {
            rgba[i + 3u] = 255u;
        }
    }
    if (!btrcShimWindowDrawControls(w, rgba, pw, ph)) {
        free(rgba);
        return NULL;
    }
    *outWidth = pw;
    *outHeight = ph;
    return rgba;
}
