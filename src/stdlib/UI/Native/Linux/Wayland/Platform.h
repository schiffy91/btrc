#ifndef BTRC_WAYLAND_PLATFORM_H
#define BTRC_WAYLAND_PLATFORM_H
#include "Window.h"
#include "../../Shim/ShimControls.h"

typedef struct {
    double x, y, width, height;
} BtrcWaylandRect;

typedef struct {
    BtrcShimControl *control;
    BtrcWaylandRect frame;
    BtrcWaylandRect clip;
} BtrcWaylandPlacement;

typedef struct {
    BtrcWaylandPlacement *items;
    size_t count;
    size_t capacity;
} BtrcWaylandPlacements;

struct BtrcShimWindow {
    BtrcWaylandWindow *native;
    BtrcWaylandGPUView *gpu;
    BtrcShimWindow *next;
    BtrcWaylandPlacements visible;
    BtrcWaylandPlacements pending;
    bool placementFailed;
    bool sceneDirty;
    unsigned char *background;
    int backgroundWidth;
    int backgroundHeight;
    long long animationAt;
    struct BtrcWaylandSelect *menu;
    struct BtrcWaylandMenuLevel *applicationMenu;
    BtrcShimControl *tooltipTarget;
    long long tooltipAt;
    double tooltipX, tooltipY;
    BtrcShimControl *focused;
    BtrcShimControl *hovered;
    BtrcShimControl *pressed;
    unsigned pressKey;
    BtrcShimControl *rangeDrag;
    double rangeAnchor;
    bool hasCustomAppearance;
    bool darkAppearance;
};

/* The software painter samples immutable, premultiplied DRM XRGB/ARGB planes
 * directly from their producer's mapping. Replacing a plane releases its owner. */
enum BtrcWaylandPixelLayout { BTRC_WL_RGBA, BTRC_WL_DRM_XRGB, BTRC_WL_DRM_ARGB };
void btrcWaylandPictureStorage(BtrcShimControl *picture, unsigned char *pixels, size_t stride,
                               int width, int height, enum BtrcWaylandPixelLayout layout,
                               void *owner, void (*release)(void *));
/* A picture whose pixels the scene does not hold, because the compositor
 * shows them on a child surface (SharedFrame.c), names a source that reads
 * them for a capture. On screen a child surface is above the whole window,
 * and a newer sibling above an older one, so a capture draws these pictures
 * after every control, where the scene places them, in `stacking` order. */
typedef struct {
    unsigned char *pixels; /* malloc'd rows of `layout` texels; the scene frees them */
    size_t stride;
    int width, height;
    enum BtrcWaylandPixelLayout layout;
    unsigned long long stacking; /* when the child surface was made: higher is above */
} BtrcWaylandCapturedPicture;
enum BtrcWaylandCaptureResult { BTRC_WL_CAPTURE_NOTHING, BTRC_WL_CAPTURE_PIXELS, BTRC_WL_CAPTURE_FAILED };
typedef enum BtrcWaylandCaptureResult (*BtrcWaylandPictureCapture)(void *owner, BtrcWaylandCapturedPicture *picture);
void btrcWaylandPictureCaptureSource(BtrcShimControl *picture, BtrcWaylandPictureCapture capture, void *owner);
BtrcShimWindow *btrcWaylandPlatformWindows(void);
/* The open connection, or NULL. Application thread. */
BtrcWaylandDisplay *btrcWaylandPlatformDisplay(void);
bool btrcWaylandSceneDark(void);
bool btrcWaylandWindowDark(const BtrcShimWindow *window);
bool btrcWaylandSceneStandardEdit(BtrcShimWindow *window, int action);
bool btrcWaylandAttachMenuBar(BtrcShimWindow *window);
bool btrcWaylandDismissMenu(BtrcShimWindow *window, bool notify);
bool btrcWaylandApplicationMenuInput(BtrcShimWindow *window, const BtrcShimEvent *event, bool *handled);
void btrcWaylandSceneClose(BtrcShimWindow *window);
int btrcWaylandSceneAdvance(int timeout);
bool btrcWaylandScenePresent(BtrcShimWindow *window);
struct BtrcEditContext;
bool btrcWaylandSceneEditContext(BtrcWaylandWindow *window, struct BtrcEditContext *context);
bool btrcWaylandSceneDeleteAround(BtrcWaylandWindow *window, unsigned before, unsigned after);
bool btrcWaylandSceneInput(BtrcWaylandDisplay *display, const BtrcShimEvent *event, bool *handled);
int btrcWaylandShowAlert(BtrcShimWindow *parent, const char *title, const char *message);
#endif
