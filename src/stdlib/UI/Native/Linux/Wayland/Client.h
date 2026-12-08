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
    uint32_t gestures, gesturesName, gestureVersion;
    uint32_t exporterName[2], exporter[2];
    uint32_t dataManager, dataVersion;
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
    bool visible;
    bool configured;
    bool activated, configuredActivated;
    bool configuredSuspended;
    bool suspended;
    bool textInput;
    int cursor;
    bool customCursor;
    uint32_t customCursorBuffer;
    int customCursorWidth, customCursorHeight, customCursorHotX, customCursorHotY;
    bool edrEnabled;
    double edrHeadroom;
    int textX, textY, textWidth, textHeight;
    bool mapped;
    bool dirty;
    unsigned frames;
    uint32_t *pixels;
    BtrcWaylandGPUView *gpuViews;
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
void btrcWaylandUpdateTextInputs(BtrcWaylandWindow *window, bool reset);
void btrcWaylandWindowCursor(BtrcWaylandWindow *window, int kind);
bool btrcWaylandWindowPixelCursor(BtrcWaylandWindow *window, const unsigned char *rgba, int width, int height, int hotX, int hotY);
int btrcWaylandWindowRefreshRateMillihertz(const BtrcWaylandWindow *window);
long long btrcWaylandWindowDisplayId(const BtrcWaylandWindow *window);
void btrcWaylandWindowSetEdr(BtrcWaylandWindow *window, bool enabled);
double btrcWaylandWindowCurrentEdrHeadroom(const BtrcWaylandWindow *window);
double btrcWaylandWindowPotentialEdrHeadroom(const BtrcWaylandWindow *window);
bool btrcWaylandPointerPosition(BtrcWaylandDisplay *display, uint32_t window, double *x, double *y);
void btrcWaylandSeatForget(BtrcWaylandDisplay *display, BtrcWaylandWindow *window);
void btrcWaylandSeatsClose(BtrcWaylandDisplay *display);
#endif
