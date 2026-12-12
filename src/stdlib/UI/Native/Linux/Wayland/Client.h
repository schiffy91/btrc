#ifndef BTRC_WAYLAND_CLIENT_H
#define BTRC_WAYLAND_CLIENT_H
#include "Window.h"
#include <pthread.h>

typedef struct BtrcClipboardTransfer BtrcClipboardTransfer;
typedef struct BtrcWaylandOutput BtrcWaylandOutput;
typedef struct BtrcWaylandSeat BtrcWaylandSeat;
typedef struct BtrcWaylandBuffer BtrcWaylandBuffer;
typedef struct BtrcWaylandEntered BtrcWaylandEntered;
typedef struct BtrcWaylandQueuedEvent BtrcWaylandQueuedEvent;

struct BtrcEditContext;

/* A pixel cursor as the program gave it: straight RGBA rows, the hot spot in
 * image pixels, and how many image pixels cover one point. */
typedef struct {
    unsigned char *rgba;
    int width, height, hotX, hotY;
    double scale;
} BtrcWaylandCursorSource;

/* A pixel cursor as its surface shows it: the buffer, the points it covers,
 * the hot spot in points, and the buffer scale. `stretched` means a
 * wp_viewport sizes the buffer and the buffer scale is 1; `resampled` means
 * the buffer was built for one output scale and is built again when the
 * window's scale changes. */
typedef struct {
    uint32_t buffer;
    int width, height, hotX, hotY;
    int scale;
    bool stretched;
    bool resampled;
} BtrcWaylandCursorImage;

struct BtrcWaylandDisplay {
    BtrcWaylandWire *wire;
    bool (*editContext)(BtrcWaylandWindow *, struct BtrcEditContext *);
    bool (*deleteAround)(BtrcWaylandWindow *, unsigned, unsigned);
    void (*accessibilityChanged)(void);
    int (*accessibilityService)(int *, int *);
    /* A D-Bus Set awaits the normal GUI dispatch of the marked control event. */
    bool accessibilityValuePending;
    bool (*routeInput)(BtrcWaylandDisplay *, const BtrcShimEvent *, bool *);
    BtrcShimLiveResizeFn liveResize;
    bool (*modalFilter)(void *, const BtrcShimEvent *, bool *);
    void *modal;
    BtrcWaylandWindow *modalWindow;
    uint32_t dialogManager, dialogManagerName;
    uint32_t registry;
    uint32_t compositor;
    uint32_t compositorVersion;
    uint32_t subcompositorName;
    uint32_t subcompositor;
    uint32_t shm;
    uint32_t shell;
    uint32_t cursorManager;
    uint32_t colorManager;
    uint32_t fractionalScaleManager;
    uint32_t viewporter;
    /* zwp_pointer_constraints_v1 and zwp_relative_pointer_manager_v1 give
     * the pointer lock; zwp_keyboard_shortcuts_inhibit_manager_v1 gives the
     * keyboard grab. Each is 0 when the compositor does not advertise it. */
    uint32_t pointerConstraints;
    uint32_t relativePointerManager;
    uint32_t shortcutsInhibitManager;
    uint32_t gestures, gesturesName, gestureVersion;
    uint32_t exporterName[2], exporter[2];
    uint32_t dataManager, dataVersion;
    /* Background blur: ext_background_effect_manager_v1 and the
     * capabilities it last sent, and org_kde_kwin_blur_manager. */
    uint32_t effectManager, effectManagerName, effectCapabilities;
    uint32_t blurManager, blurManagerName;
    BtrcClipboardTransfer *transfers;
    uint32_t textManager;
    BtrcWaylandWindow *windows;
    BtrcWaylandOutput *outputs;
    BtrcWaylandSeat *seats;
    BtrcWaylandQueuedEvent *first;
    BtrcWaylandQueuedEvent *last;
    char *lastText;
    size_t queueSize;
    pthread_mutex_t queueLock;
    bool (*queueFilter)(const BtrcShimEvent *);
    uint32_t nextWindow;
    unsigned long arrivals;
    unsigned modifiers;
    bool failed;
};

struct BtrcWaylandWindow {
    BtrcWaylandDisplay *display;
    BtrcWaylandWindow *next;
    uint32_t id;
    uint32_t surface;
    uint32_t xdg;
    uint32_t toplevel;
    uint32_t activationSeat, activationSerial;
    uint32_t dialog;
    BtrcWaylandExport *exports;
    struct BtrcWaylandPopup *popup;
    char *title;
    int barHeight;
    BtrcWaylandBarPainter paintBar;
    int minWidth;
    int minHeight;
    uint32_t frame;
    int width;
    int height;
    int requestedWidth;
    int requestedHeight;
    int configuredWidth;
    int configuredHeight;
    int preferredScale;
    int scale;
    uint32_t fractionalScaleObj;
    uint32_t viewport;
    uint32_t fractionalScale120;
    bool viewportActive;
    bool displayFrameActive;
    uint32_t displayFrameCallback;
    unsigned long long displayFrameSeq;
    bool visible;
    bool configured;
    bool activated, configuredActivated;
    bool configuredSuspended;
    bool suspended;
    bool resizing, configuredResizing;
    /* Whether each BtrcShimWindowMode is on, as its last event said. */
    bool modes[3];
    /* Full screen follows xdg_toplevel.configure. A request the compositor
     * has not answered yet is `fullscreenAsked` for `fullscreenWanted`.
     * `fullscreenSync` is the wl_display.sync that follows it, and
     * `fullscreenSettling` says it is the second one (see requestFullscreen). */
    bool configuredFullscreen;
    bool fullscreenAsked, fullscreenWanted;
    bool fullscreenUnavailable;
    bool fullscreenSettling;
    uint32_t fullscreenSync;
    int batchDepth;
    bool batchCommitPending;
    bool batchScenePending;
    bool textInput;
    int cursor;
    bool customCursor;
    BtrcWaylandCursorSource customCursorSource;
    BtrcWaylandCursorImage customCursorImage;
    bool edrEnabled;
    bool extendedSpace; /* the surface's frames are extended linear: see btrcShimWindowSetColorSpace */
    double edrHeadroom;
    int textX, textY, textWidth, textHeight;
    bool mapped;
    bool dirty;
    unsigned frames;
    uint32_t *pixels;
    BtrcWaylandGPUView *gpuViews;
    /* The blur behind the window's materials: the protocol object (an
     * ext_background_effect_surface_v1 or an org_kde_kwin_blur) and the
     * rectangles last sent, four numbers each, in surface points. */
    uint32_t backgroundEffect, blur;
    int *blurRectangles;
    size_t blurCount;
    BtrcWaylandBuffer *buffers;
    BtrcWaylandEntered *entered;
};

bool btrcWaylandQueueEvent(BtrcWaylandDisplay *display, BtrcShimEvent event);
bool btrcWaylandDisplayPushDirect(BtrcWaylandDisplay *display, const BtrcShimEvent *event, const char *text);
int btrcWaylandDisplayQueued(BtrcWaylandDisplay *display, unsigned int firstType, unsigned int lastType);
void btrcWaylandDisplayFlush(BtrcWaylandDisplay *display);
void btrcWaylandDisplayFilter(BtrcWaylandDisplay *display, bool (*accept)(const BtrcShimEvent *));
BtrcWaylandWindow *btrcWaylandSurfaceWindow(BtrcWaylandDisplay *display, uint32_t surface);
bool btrcWaylandMenuSurface(const BtrcWaylandWindow *window, uint32_t surface);
bool btrcWaylandMenuPointer(BtrcWaylandWindow *window, uint32_t surface, const BtrcShimEvent *event);
int btrcWaylandRepeatTimeout(BtrcWaylandDisplay *display, int timeout);
int btrcWaylandSendRepeats(BtrcWaylandDisplay *display);
bool btrcWaylandSeatBind(BtrcWaylandDisplay *display, uint32_t name, uint32_t version);
void btrcWaylandSeatRemove(BtrcWaylandDisplay *display, uint32_t name);
bool btrcWaylandBindGestures(BtrcWaylandDisplay *display);
bool btrcWaylandBindTextInputs(BtrcWaylandDisplay *display);
bool btrcWaylandDeliverKey(BtrcWaylandWindow *window, uint32_t code);
void btrcWaylandUpdateTextInputs(BtrcWaylandWindow *window, bool reset);
void btrcWaylandWindowCursor(BtrcWaylandWindow *window, int kind);
bool btrcWaylandWindowPixelCursor(BtrcWaylandWindow *window, const unsigned char *rgba, int width, int height, int hotX, int hotY, double scale);
/* The window's integer scale changed: build its pixel cursor for it again. */
bool btrcWaylandWindowCursorRescale(BtrcWaylandWindow *window);
/* The three BtrcShimWindowMode calls of Shim.h, for one window. */
bool btrcWaylandWindowSupportsMode(const BtrcWaylandWindow *window, int mode);
void btrcWaylandWindowRequestMode(BtrcWaylandWindow *window, int mode, bool on);
bool btrcWaylandWindowModeActive(const BtrcWaylandWindow *window, int mode);
/* Record a mode's state and queue its BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED. */
bool btrcWaylandWindowModeChanged(BtrcWaylandWindow *window, int mode, bool on, int reason);
/* Ask a seat for the pointer lock or the keyboard grab, or give it back. */
void btrcWaylandSeatRequestMode(BtrcWaylandWindow *window, int mode, bool on);
/* The toplevel stopped being the active window: end what its seats hold for it. */
bool btrcWaylandSeatsDeactivated(BtrcWaylandDisplay *display, BtrcWaylandWindow *window);
int btrcWaylandWindowRefreshRateMillihertz(const BtrcWaylandWindow *window);
long long btrcWaylandWindowDisplayId(const BtrcWaylandWindow *window);
double btrcWaylandWindowPixelDensity(const BtrcWaylandWindow *window);
int btrcWaylandWindowPixelWidth(const BtrcWaylandWindow *window);
int btrcWaylandWindowPixelHeight(const BtrcWaylandWindow *window);
void btrcWaylandWindowSetDisplayFrameActive(BtrcWaylandWindow *window, bool active);
void btrcWaylandWindowSetEdr(BtrcWaylandWindow *window, bool enabled);
void btrcWaylandWindowSetColorSpace(BtrcWaylandWindow *window, int colorSpace);
double btrcWaylandWindowCurrentEdrHeadroom(const BtrcWaylandWindow *window);
double btrcWaylandWindowPotentialEdrHeadroom(const BtrcWaylandWindow *window);
bool btrcWaylandPointerPosition(BtrcWaylandDisplay *display, uint32_t window, double *x, double *y);
int btrcWaylandInputModality(BtrcWaylandDisplay *display);
void btrcWaylandSeatForget(BtrcWaylandDisplay *display, BtrcWaylandWindow *window);
void btrcWaylandSeatsClose(BtrcWaylandDisplay *display);
#endif
