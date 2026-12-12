/* Ordered placements share the window's coordinate system with pointer
 * input, captures and GPU children. A hole clears all earlier placements
 * in that rectangle and exposes the underlying GPU scene. */
#include "../../Shim/ShimBuiltinNames.h"
#include "ButtonHost.h"
#include "Accessibility.h"
#include "Client.h"
#include "Slider.h"
#include "Tooltip.h"
#include "Label.h"
#include "TextField.h"
#include "Select.h"
#include "Drawn.h"
#include "../../EmbeddedWebHost/BtrcEmbeddedWebHost.h"
#include <linux/input-event-codes.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum ControlType { FILL, PICTURE, LEVEL, SPINNER, SCROLLBAR, BUTTON, SLIDER, LABEL, TEXT_FIELD, SELECT_MENU, EXTERNAL, DRAWN, MATERIAL };
enum { LEVEL_HEIGHT = 11, SPINNER_SIZE = 16, FRAME_MS = 70 };
static bool darkTheme = true;
static unsigned long long accessibilityRevision = 1;
void btrcWaylandAccessibilityChanged(void) { ++accessibilityRevision; }
unsigned long long btrcWaylandAccessibilityRevision(void) { return accessibilityRevision; }
struct BtrcShimControl {
    enum ControlType type;
    unsigned id;
    unsigned refs;
    bool closed, enabled;
    char *tooltip;
    char *accessibleLabel;
    BtrcWaylandButton *button;
    BtrcWaylandLabel *label;
    BtrcWaylandTextField *field;
    BtrcWaylandSelect *select;
    const BtrcWaylandButtonMethods *buttonMethods;
    unsigned char color[4];
    double radius;
    unsigned char borderColor[4];
    double borderWidth;
    double warning, critical, value;
    BtrcWaylandSlider slider;
    bool running, vertical;
    bool hasSpinnerColor;
    unsigned char spinnerColor[4];
    double viewport, content;
    unsigned char *image;
    size_t stride;
    void *imageOwner;
    void (*releaseImage)(void *);
    enum BtrcWaylandPixelLayout layout;
    int width;
    int height;
    void *externalState;
    const BtrcShimExternalMethods *externalMethods;
    BtrcShimWindow *externalWindow;
    int externalX, externalY, externalWidth, externalHeight;
    double externalScale;
    bool externalVisible;
    void *drawnState;
    const BtrcWaylandDrawnMethods *drawnMethods;
    BtrcWaylandPictureCapture capture;
    void *captureOwner;
};

static bool pixelSize(int width, int height, size_t *size) {
    if (width <= 0 || height <= 0 || width > INT_MAX / 4 / height) { return false; }
    *size = (size_t)width * height * 4;
    return true;
}

static void hideExternal(BtrcShimControl *control) {
    if (!control || control->type != EXTERNAL) { return; }
    bool wasVisible = control->externalVisible;
    double scale = control->externalScale > 0 ? control->externalScale : 1.0;
    control->externalVisible = false;
    control->externalWindow = NULL;
    if (wasVisible && control->externalMethods && control->externalMethods->place) {
        control->externalMethods->place(control->externalState, 0, 0, 0, 0, false, scale);
    }
}

static void release(BtrcShimControl *control) {
    if (control && !--control->refs) {
        if (control->button) { control->buttonMethods->destroy(control->button); }
        if (control->field) { btrcWaylandFieldDestroy(control->field); }
        free(control->tooltip);
        free(control->accessibleLabel);
        if (control->label) { btrcWaylandLabelDestroy(control->label); }
        if (control->select) { btrcWaylandSelectDestroy(control->select); }
        if (control->externalMethods && control->externalMethods->destroy) {
            control->externalMethods->destroy(control->externalState);
        }
        if (control->releaseImage) { control->releaseImage(control->imageOwner); }
        else { free(control->image); }
        if (control->drawnMethods) { control->drawnMethods->destroy(control->drawnState); }
        free(control);
    }
}

static void clearPlacements(BtrcWaylandPlacements *list) {
    for (size_t i = 0; i < list->count; i++) { release(list->items[i].control); }
    list->count = 0;
}

void btrcWaylandSceneClose(BtrcShimWindow *window) {
    btrcWaylandDismissMenu(window,false);
    btrcWaylandSelectClose(window->menu, false, false);
    btrcWaylandAccessibilityChanged();
    for (size_t i = 0; i < window->visible.count; i++) {
        BtrcShimControl *c = window->visible.items[i].control;
        if (c && c->type == EXTERNAL && c->externalWindow == window) { hideExternal(c); }
    }
    clearPlacements(&window->visible);
    clearPlacements(&window->pending);
    free(window->visible.items);
    free(window->pending.items);
    free(window->background);
}

void btrcWaylandControlChanged(BtrcShimControl *control) {
    btrcWaylandAccessibilityChanged();
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        for (size_t i = 0; i < w->visible.count; i++) {
            if (w->visible.items[i].control == control) { w->sceneDirty = true; break; }
        }
    }
}

static BtrcShimControl *createControl(enum ControlType type, unsigned id) {
    BtrcShimControl *control = calloc(1, sizeof(*control));
    if (control) { control->type = type; control->id = id; control->refs = 1; control->enabled = true; }
    return control;
}

static const BtrcWaylandPlacement *inputTarget(BtrcShimWindow *window, double x, double y);

static void dismissTooltip(BtrcShimWindow *w) {
    if (!w->tooltipTarget) { return; }
    w->tooltipTarget = NULL;
    w->tooltipAt = 0;
    btrcWaylandWindowClosePopup(w->native);
}

static void hoverTooltip(BtrcShimWindow *w, BtrcShimControl *control, double x, double y) {
    if (!control || !control->tooltip || w->pressed || w->rangeDrag) { dismissTooltip(w); return; }
    if (w->tooltipTarget != control) {
        dismissTooltip(w);
        w->tooltipTarget = control;
        w->tooltipAt = btrcWaylandMilliseconds() + 500;
    } else if (w->tooltipAt && (fabs(w->tooltipX-x) > 4 || fabs(w->tooltipY-y) > 4)) {
        w->tooltipAt = btrcWaylandMilliseconds() + 500;
    }
    w->tooltipX = x;
    w->tooltipY = y;
}

void btrcShimControlSetToolTip(BtrcShimControl *control, const char *text) {
    if (!control || control->closed) { return; }
    if (control->tooltip && text && !strcmp(control->tooltip, text)) { return; }
    char *copy = NULL;
    if (text && *text) {
        copy = malloc(strlen(text) + 1);
        if (!copy) { return; }
        strcpy(copy, text);
    }
    free(control->tooltip);
    control->tooltip = copy;
    btrcWaylandAccessibilityChanged();
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (w->tooltipTarget == control) {
            dismissTooltip(w);
            hoverTooltip(w, control, w->tooltipX, w->tooltipY);
        }
    }
}

void btrcShimControlSetAccessibilityLabel(BtrcShimControl *control, const char *label) {
    if (!control || control->closed) { return; }
    if (control->accessibleLabel && label && !strcmp(control->accessibleLabel, label)) { return; }
    char *copy = NULL;
    if (label && *label) {
        copy = malloc(strlen(label) + 1);
        if (!copy) { return; }
        strcpy(copy, label);
    }
    free(control->accessibleLabel);
    control->accessibleLabel = copy;
    btrcWaylandAccessibilityChanged();
}

static bool setFocus(BtrcShimWindow *w, BtrcShimControl *c);

void btrcShimControlFocus(BtrcShimControl *control) {
    if (!control || control->closed || !control->enabled) { return; }
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        for (size_t i = 0; i < w->visible.count; i++) {
            if (w->visible.items[i].control == control) {
                (void)setFocus(w, control);
                return;
            }
        }
    }
}

void btrcShimControlDestroy(BtrcShimControl *control) {
    if (control && !control->closed) {
        control->closed = true;
        btrcWaylandSelectClose(control->select, false, false);
        hideExternal(control);
        for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
            if (w->focused == control) {
                if (control->type == EXTERNAL && control->externalMethods && control->externalMethods->focus) {
                    control->externalMethods->focus(control->externalState, false);
                }
                w->focused = NULL;
            }
            if (w->hovered == control) { w->hovered = NULL; }
            if (w->tooltipTarget == control) { dismissTooltip(w); }
            if (w->pressed == control) { w->pressed = NULL; w->pressKey = 0; }
            if (w->rangeDrag == control) { w->rangeDrag = NULL; }
        }
        btrcWaylandControlChanged(control);
        release(control);
    }
}

BtrcShimControl *btrcShimExternalCreate(unsigned int id, void *state, const BtrcShimExternalMethods *methods) {
    BtrcShimControl *control = createControl(EXTERNAL, id);
    if (!control) { return NULL; }
    control->externalState = state;
    control->externalMethods = methods;
    return control;
}

void *btrcShimExternalState(BtrcShimControl *control) {
    return control && control->type == EXTERNAL && !control->closed ? control->externalState : NULL;
}

void btrcShimExternalMarkDirty(BtrcShimControl *control) {
    if (control && !control->closed) { btrcWaylandControlChanged(control); }
}

void btrcShimExternalPushText(BtrcShimControl *control, unsigned int type, int data, const char *text) {
    if (!control || control->closed || control->type != EXTERNAL) { return; }
    BtrcShimWindow *w = control->externalWindow;
    if (!w) {
        BtrcShimWindow *first = btrcWaylandPlatformWindows();
        if (first && !first->next) { w = first; }
    }
    if (!w) { return; }
    BtrcShimEvent event = {
        .type = type,
        .window = btrcShimWindowId(w),
        .control = control->id,
        .data1 = data,
        .text = text,
    };
    btrcWaylandQueueEvent(w->native->display, event);
    btrcWaylandDisplayWake(w->native->display);
}

/* This toolkit draws every control itself and shows no GTK widget. */
bool btrcShimExternalAdoptWidget(BtrcShimControl *control, void *widget) {
    (void)control;
    (void)widget;
    return false;
}

BtrcShimControl *btrcWaylandAdoptDrawn(unsigned id, void *state, const BtrcWaylandDrawnMethods *methods) {
    BtrcShimControl *control = createControl(DRAWN, id);
    if (!control) { methods->destroy(state); return NULL; }
    control->drawnState = state;
    control->drawnMethods = methods;
    return control;
}

void *btrcWaylandDrawnState(BtrcShimControl *control) {
    return control && control->type == DRAWN && !control->closed ? control->drawnState : NULL;
}

BtrcShimControl *btrcWaylandAdoptButton(unsigned id, BtrcWaylandButton *state, const BtrcWaylandButtonMethods *methods) {
    BtrcShimControl *control = createControl(BUTTON, id);
    if (!control) { methods->destroy(state); return NULL; }
    control->button = state;
    control->buttonMethods = methods;
    return control;
}

BtrcWaylandButton *btrcWaylandButtonState(BtrcShimControl *control) { return control->button; }

BtrcShimControl *btrcWaylandAdoptLabel(unsigned id, BtrcWaylandLabel *state) {
    BtrcShimControl *control = createControl(LABEL, id);
    if (!control) { btrcWaylandLabelDestroy(state); return NULL; }
    control->label = state;
    return control;
}

BtrcWaylandLabel *btrcWaylandLabelState(BtrcShimControl *control) { return control ? control->label : NULL; }

BtrcShimControl *btrcWaylandAdoptTextField(unsigned id, BtrcWaylandTextField *field) {
    BtrcShimControl *control = createControl(TEXT_FIELD, id);
    if (!control) { btrcWaylandFieldDestroy(field); return NULL; }
    control->field = field;
    return control;
}

BtrcWaylandTextField *btrcWaylandFieldState(BtrcShimControl *control) { return control ? control->field : NULL; }

BtrcShimControl *btrcWaylandAdoptSelect(unsigned id, BtrcWaylandSelect *state) {
    BtrcShimControl *control = createControl(SELECT_MENU, id);
    if (!control) { btrcWaylandSelectDestroy(state); return NULL; }
    control->select = state;
    return control;
}

BtrcWaylandSelect *btrcWaylandSelectState(BtrcShimControl *control) { return control ? control->select : NULL; }

void btrcShimControlSetEnabled(BtrcShimControl *control, bool enabled) {
    if (control->enabled == enabled) { return; }
    control->enabled = enabled;
    if (!enabled) {
        btrcWaylandSelectClose(control->select, true, false);
        for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
            if (w->focused == control) {
                w->focused = NULL;
                btrcWaylandQueueEvent(w->native->display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_CONTROL_FOCUS_LOST,
                    .window = btrcShimWindowId(w), .control = control->id});
            }
            if (w->hovered == control) { w->hovered = NULL; }
            if (w->tooltipTarget == control) { dismissTooltip(w); }
            if (w->pressed == control) { w->pressed = NULL; w->pressKey = 0; }
            if (w->rangeDrag == control) { w->rangeDrag = NULL; }
        }
    }
    btrcWaylandControlChanged(control);
}

void btrcShimControlSetFont(BtrcShimControl *control, double size, bool bold) {
    if (control->field) {
        btrcWaylandFieldSetFont(control->field, size);
    } else if (control->select) {
        btrcWaylandSelectFont(control->select, size, bold);
        btrcWaylandControlChanged(control);
    } else if (control->label) {
        btrcWaylandLabelSetFont(control->label, size, bold);
        btrcWaylandControlChanged(control);
    } else if (control->button) {
        control->buttonMethods->setFont(control->button, size, bold);
        btrcWaylandControlChanged(control);
    }
}

bool btrcWaylandSceneDark(void) { return darkTheme; }

bool btrcWaylandWindowDark(const BtrcShimWindow *window) {
    return window && window->hasCustomAppearance ? window->darkAppearance : darkTheme;
}

void btrcShimSetDarkAppearance(bool dark) {
    if (darkTheme == dark) { return; }
    darkTheme = dark;
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) { w->sceneDirty = true; }
}

void btrcShimWindowSetDarkAppearance(BtrcShimWindow *window, bool dark) {
    if (!window) { return; }
    if (window->hasCustomAppearance && window->darkAppearance == dark) { return; }
    window->hasCustomAppearance = true;
    window->darkAppearance = dark;
    window->sceneDirty = true;
}

void btrcShimWindowInheritAppearance(BtrcShimWindow *window) {
    if (!window || !window->hasCustomAppearance) { return; }
    window->hasCustomAppearance = false;
    window->sceneDirty = true;
}

BtrcShimControl *btrcShimLevelCreate(unsigned id, double warning, double critical) {
    BtrcShimControl *c = createControl(LEVEL, id);
    if (c) { c->warning = warning; c->critical = critical; }
    return c;
}

void btrcShimLevelSetValue(BtrcShimControl *c, double value) {
    c->value = value;
    btrcWaylandControlChanged(c);
}

BtrcShimControl *btrcShimSpinnerCreate(unsigned id) { return createControl(SPINNER, id); }

void btrcShimSpinnerSetRunning(BtrcShimControl *spinner, bool running) {
    if (spinner->running == running) { return; }
    spinner->running = running;
    btrcWaylandControlChanged(spinner);
}

void btrcShimSpinnerSetColor(BtrcShimControl *spinner, bool custom, int red, int green, int blue, int alpha) {
    if (!spinner || spinner->type != SPINNER) { return; }
    spinner->hasSpinnerColor = custom;
    if (custom) {
        spinner->spinnerColor[0] = (unsigned char)red;
        spinner->spinnerColor[1] = (unsigned char)green;
        spinner->spinnerColor[2] = (unsigned char)blue;
        spinner->spinnerColor[3] = (unsigned char)alpha;
    }
    btrcWaylandControlChanged(spinner);
}

int btrcShimControlNaturalWidth(BtrcShimControl *c) {
    if (c->field) { return btrcWaylandFieldMeasure(c->field, true); }
    if (c->select) { return btrcShimSelectNaturalWidth(c); }
    if (c->button) { return c->buttonMethods->measure(c->button, true, -1); }
    if (c->label) { return btrcWaylandLabelMeasure(c->label, true, -1); }
    if (c->type == SPINNER) { return SPINNER_SIZE; }
    if (c->type == LEVEL) { return 2; }
    if (c->type == SLIDER) { return btrcWaylandSliderMarked(&c->slider) ? 35 : 34; }
    if (c->type == SCROLLBAR) { return c->vertical ? 14 : 46; }
    return c->width;
}

int btrcShimControlNaturalHeight(BtrcShimControl *c) {
    if (c->field) { return btrcWaylandFieldMeasure(c->field, false); }
    if (c->select) { return btrcWaylandSelectHeight(c->select); }
    if (c->button) { return c->buttonMethods->measure(c->button, false, -1); }
    if (c->label) { return btrcWaylandLabelMeasure(c->label, false, -1); }
    if (c->type == SPINNER) { return SPINNER_SIZE; }
    if (c->type == LEVEL) { return LEVEL_HEIGHT; }
    if (c->type == SLIDER) { return btrcWaylandSliderMarked(&c->slider) ? 40 : 34; }
    if (c->type == SCROLLBAR) { return c->vertical ? 46 : 14; }
    return c->height;
}

int btrcShimControlNaturalHeightFor(BtrcShimControl *c, int width) {
    if (c->button) { return c->buttonMethods->measure(c->button, false, width); }
    if (c->label) { return btrcWaylandLabelMeasure(c->label, false, width); }
    if (c->type == PICTURE && c->width > 0 && width > 0 && width < c->width) {
        return (int)ceil((double)c->height * width / c->width);
    }
    return btrcShimControlNaturalHeight(c);
}

BtrcShimControl *btrcShimSliderCreate(unsigned id) { return createControl(SLIDER, id); }

void btrcShimSliderSet(BtrcShimControl *control, double minimum, double maximum, double step, double value) {
    BtrcWaylandSlider *slider = &control->slider;
    if (slider->minimum == minimum && slider->maximum == maximum && slider->step == step && slider->value == value) { return; }
    slider->minimum = minimum;
    slider->maximum = maximum;
    slider->step = step;
    slider->value = value;
    btrcWaylandControlChanged(control);
}

void btrcShimSliderSetAccentColor(BtrcShimControl *control, bool custom, int red, int green, int blue, int alpha) {
    if (!control || control->type != SLIDER) { return; }
    control->slider.hasAccent = custom;
    if (custom) {
        control->slider.accent[0] = (unsigned char)red;
        control->slider.accent[1] = (unsigned char)green;
        control->slider.accent[2] = (unsigned char)blue;
        control->slider.accent[3] = (unsigned char)alpha;
    }
    btrcWaylandControlChanged(control);
}

void btrcShimSliderSetTrackColor(BtrcShimControl *control, bool custom, int red, int green, int blue, int alpha) {
    if (!control || control->type != SLIDER) { return; }
    control->slider.hasTrack = custom;
    if (custom) {
        control->slider.track[0] = (unsigned char)red;
        control->slider.track[1] = (unsigned char)green;
        control->slider.track[2] = (unsigned char)blue;
        control->slider.track[3] = (unsigned char)alpha;
    }
    btrcWaylandControlChanged(control);
}

BtrcShimControl *btrcShimScrollbarCreate(unsigned id, bool vertical) {
    BtrcShimControl *bar = createControl(SCROLLBAR, id);
    if (bar) { bar->vertical = vertical; }
    return bar;
}

void btrcShimScrollbarSet(BtrcShimControl *bar, double offset, double viewport, double content) {
    double page = fmax(0, fmin(viewport, content));
    double value = fmax(0, fmin(offset, content - page));
    if (bar->value == value && bar->viewport == page && bar->content == content) { return; }
    bar->value = value;
    bar->viewport = page;
    bar->content = content;
    btrcWaylandControlChanged(bar);
}

BtrcShimControl *btrcShimFillCreate(unsigned id) { return createControl(FILL, id); }

/* A material (Material.c): nothing is drawn for it, and the compositor blurs
 * what is behind the window in its rectangle, rounded by `radius`. */
BtrcShimControl *btrcWaylandMaterialCreate(unsigned id) { return createControl(MATERIAL, id); }

void btrcWaylandMaterialSetRadius(BtrcShimControl *material, double radius) {
    material->radius = radius > 0 ? radius : 0;
    btrcWaylandControlChanged(material);
}

/* The rectangles of the window's content, in whole points, that the
 * materials it shows now cover: one per row of a rounded corner and one for
 * the straight middle, so the blur follows the corners to the point. Four
 * numbers each; the caller frees the list. */
static int *materialRegion(const BtrcShimWindow *w, size_t *count) {
    size_t capacity = 0, used = 0;
    int *rectangles = NULL;
    *count = 0;
    for (size_t i = 0; i < w->visible.count; i++) {
        const BtrcWaylandPlacement *p = &w->visible.items[i];
        const BtrcShimControl *c = p->control;
        if (!c || c->closed || c->type != MATERIAL) { continue; }
        double left = fmax(p->frame.x, p->clip.x), top = fmax(p->frame.y, p->clip.y);
        double right = fmin(p->frame.x + p->frame.width, p->clip.x + p->clip.width);
        double bottom = fmin(p->frame.y + p->frame.height, p->clip.y + p->clip.height);
        int x0 = (int)ceil(left), y0 = (int)ceil(top), x1 = (int)floor(right), y1 = (int)floor(bottom);
        if (x1 <= x0 || y1 <= y0) { continue; }
        int radius = (int)floor(fmin(c->radius, fmin(p->frame.width, p->frame.height) / 2));
        if (radius > 256) { radius = 256; }
        size_t needed = used + 4 * ((size_t)y1 - (size_t)y0 < 2 * (size_t)radius + 1 ? (size_t)y1 - (size_t)y0 : 2 * (size_t)radius + 1);
        if (needed > capacity) {
            size_t grown = needed * 2;
            int *more = realloc(rectangles, grown * sizeof *more);
            if (!more) { free(rectangles); return NULL; }
            rectangles = more;
            capacity = grown;
        }
        /* Rows within a radius of the frame's top or bottom are inset where
         * its rounded corner is; the rows between are one rectangle. */
        int frameLeft = (int)ceil(p->frame.x), frameRight = (int)floor(p->frame.x + p->frame.width);
        int frameTop = (int)ceil(p->frame.y), frameBottom = (int)floor(p->frame.y + p->frame.height);
        int middleTop = frameTop + radius > y0 ? frameTop + radius : y0;
        int middleBottom = frameBottom - radius < y1 ? frameBottom - radius : y1;
        for (int y = y0; y < y1; y++) {
            if (y >= middleTop && y < middleBottom) { continue; }
            int edge = y < middleTop ? y - frameTop : frameBottom - 1 - y;
            double dy = radius - edge - 0.5;
            int inset = (int)ceil(radius - sqrt(fmax(0.0, (double)radius * radius - dy * dy)));
            int rowLeft = frameLeft + inset > x0 ? frameLeft + inset : x0;
            int rowRight = frameRight - inset < x1 ? frameRight - inset : x1;
            if (rowRight <= rowLeft) { continue; }
            int *r = rectangles + used;
            r[0] = rowLeft; r[1] = y; r[2] = rowRight - rowLeft; r[3] = 1;
            used += 4;
        }
        if (middleBottom > middleTop) {
            int *r = rectangles + used;
            r[0] = x0; r[1] = middleTop; r[2] = x1 - x0; r[3] = middleBottom - middleTop;
            used += 4;
        }
    }
    *count = used / 4;
    return rectangles;
}

void btrcShimFillSet(BtrcShimControl *fill, int red, int green, int blue, int alpha, double radius) {
    fill->color[0] = (unsigned char)red;
    fill->color[1] = (unsigned char)green;
    fill->color[2] = (unsigned char)blue;
    fill->color[3] = (unsigned char)alpha;
    fill->radius = radius;
    btrcWaylandControlChanged(fill);
}

void btrcShimFillSetBorder(BtrcShimControl *fill, int red, int green, int blue, int alpha, double width) {
    if (!fill) { return; }
    fill->borderColor[0] = (unsigned char)red;
    fill->borderColor[1] = (unsigned char)green;
    fill->borderColor[2] = (unsigned char)blue;
    fill->borderColor[3] = (unsigned char)alpha;
    fill->borderWidth = width > 0.0 ? width : 0.0;
    btrcWaylandControlChanged(fill);
}

BtrcShimControl *btrcShimPictureCreate(unsigned id) { return createControl(PICTURE, id); }

void btrcShimPictureSet(BtrcShimControl *picture, const unsigned char *pixels, int width, int height) {
    unsigned char *copy = NULL;
    size_t size;
    if (pixels && pixelSize(width, height, &size)) {
        copy = malloc(size);
        if (!copy) { return; }
        memcpy(copy, pixels, size);
    }
    btrcWaylandPictureStorage(picture, copy, copy ? (size_t)width * 4 : 0,
                            copy ? width : 0, copy ? height : 0, BTRC_WL_RGBA, NULL, NULL);
}

void btrcWaylandPictureStorage(BtrcShimControl *picture, unsigned char *pixels, size_t stride,
                               int width, int height, enum BtrcWaylandPixelLayout layout,
                               void *owner, void (*release)(void *)) {
    if (picture->releaseImage) { picture->releaseImage(picture->imageOwner); }
    else { free(picture->image); }
    picture->image = pixels;
    picture->stride = stride;
    picture->width = width;
    picture->height = height;
    picture->layout = layout;
    picture->imageOwner = owner;
    picture->releaseImage = release;
    btrcWaylandControlChanged(picture);
}

void btrcWaylandPictureCaptureSource(BtrcShimControl *picture, BtrcWaylandPictureCapture capture, void *owner) {
    picture->capture = capture;
    picture->captureOwner = owner;
}

void btrcShimWindowBeginPlacement(BtrcShimWindow *window) {
    clearPlacements(&window->pending);
    window->placementFailed = false;
}

void btrcShimWindowPlace(BtrcShimWindow *window, BtrcShimControl *control, double x, double y, double width, double height,
                         double clipX, double clipY, double clipWidth, double clipHeight) {
    BtrcWaylandPlacements *list = &window->pending;
    if (window->placementFailed || (control && control->closed)) { return; }
    if (list->count == list->capacity) {
        size_t n = list->capacity ? list->capacity * 2 : 16;
        if (n < list->capacity || n > SIZE_MAX / sizeof(*list->items)) { window->placementFailed = true; return; }
        BtrcWaylandPlacement *items = realloc(list->items, n * sizeof(*items));
        if (!items) { window->placementFailed = true; return; }
        list->capacity = n;
        list->items = items;
    }
    if (control) { control->refs++; }
    list->items[list->count++] = (BtrcWaylandPlacement){control, {x,y,width,height}, {clipX,clipY,clipWidth,clipHeight}};
}

void btrcShimWindowPlaceHole(BtrcShimWindow *window, double x, double y, double width, double height,
                             double clipX, double clipY, double clipWidth, double clipHeight) {
    btrcShimWindowPlace(window, NULL, x, y, width, height, clipX, clipY, clipWidth, clipHeight);
}

static bool placed(const BtrcShimWindow *w, const BtrcShimControl *control) {
    for (size_t i = 0; i < w->visible.count; ++i) {
        const BtrcWaylandPlacement *p = &w->visible.items[i];
        if (p->control == control && p->frame.width > 0 && p->frame.height > 0 &&
            p->clip.width > 0 && p->clip.height > 0) { return true; }
    }
    return false;
}

void btrcShimWindowEndPlacement(BtrcShimWindow *window) {
    if (window->placementFailed) { clearPlacements(&window->pending); return; }
    BtrcWaylandPlacements previous = window->visible;
    window->visible = window->pending;
    btrcWaylandAccessibilityChanged();
    window->pending = previous;
    if (window->tooltipTarget) {
        const BtrcWaylandPlacement *p = inputTarget(window, window->tooltipX, window->tooltipY);
        if (!p || p->control != window->tooltipTarget) { dismissTooltip(window); }
    }
    if (window->menu && window->focused && !placed(window, window->focused)) {
        btrcWaylandSelectClose(window->menu, true, false);
    }
    if (window->rangeDrag && !placed(window, window->rangeDrag)) { window->rangeDrag = NULL; }
    if (window->pressed && !placed(window, window->pressed)) { window->pressed = NULL; window->pressKey = 0; }
    if (window->hovered && !placed(window, window->hovered)) { window->hovered = NULL; }
    if (window->focused && !placed(window, window->focused)) {
        if (window->focused->type == EXTERNAL && window->focused->externalMethods && window->focused->externalMethods->focus) {
            window->focused->externalMethods->focus(window->focused->externalState, false);
        }
        btrcWaylandQueueEvent(window->native->display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_CONTROL_FOCUS_LOST,
            .window = btrcShimWindowId(window), .control = window->focused->id});
        window->focused = NULL;
    }
    for (size_t i = 0; i < window->pending.count; i++) {
        BtrcShimControl *c = window->pending.items[i].control;
        if (c && c->type == EXTERNAL && c->externalWindow == window && !placed(window, c)) {
            hideExternal(c);
        }
    }
    double scale = btrcWaylandWindowScale(window->native);
    for (size_t i = 0; i < window->visible.count; i++) {
        const BtrcWaylandPlacement *p = &window->visible.items[i];
        BtrcShimControl *c = p->control;
        if (!c || c->closed || c->type != EXTERNAL) { continue; }
        int px = (int)floor(p->frame.x + 0.5);
        int py = (int)floor(p->frame.y + 0.5);
        int pw = (int)floor(p->frame.width + 0.5);
        int ph = (int)floor(p->frame.height + 0.5);
        bool vis = pw > 0 && ph > 0 && p->clip.width > 0 && p->clip.height > 0;
        c->externalWindow = window;
        if (vis != c->externalVisible || px != c->externalX || py != c->externalY ||
            pw != c->externalWidth || ph != c->externalHeight || scale != c->externalScale) {
            c->externalVisible = vis;
            c->externalX = px;
            c->externalY = py;
            c->externalWidth = pw;
            c->externalHeight = ph;
            c->externalScale = scale;
            if (c->externalMethods && c->externalMethods->place) {
                c->externalMethods->place(c->externalState, px, py, pw, ph, vis, scale);
            }
        }
    }
    clearPlacements(&window->pending);
    size_t blurs = 0;
    int *region = materialRegion(window, &blurs);
    if (region || !blurs) { btrcWaylandWindowSetBlur(window->native, region, blurs); }
    free(region);
    if (window->native->batchDepth > 0) {
        window->native->batchScenePending = true;
    } else {
        btrcWaylandScenePresent(window);
    }
}

static void over(unsigned char *dst, const unsigned char *src) {
    unsigned sa = src[3], da = dst[3];
    if (!sa) { return; }
    if (sa == 255 || !da) { memcpy(dst, src, 4); return; }
    unsigned alpha = sa * 255 + da * (255 - sa);
    for (int i = 0; i < 3; i++) {
        dst[i] = (unsigned char)((src[i] * sa * 255 + dst[i] * da * (255 - sa) + alpha / 2) / alpha);
    }
    dst[3] = (unsigned char)((alpha + 127) / 255);
}

static int bound(double position, double scale, int maximum) {
    double pixel = ceil(position * scale - 0.5);
    if (!(pixel > 0)) { return 0; }
    return pixel < maximum ? (int)pixel : maximum;
}

static bool rounded(BtrcWaylandRect frame, double radius, double x, double y) {
    double dx = fmax(fmax(frame.x + radius - x, x - (frame.x + frame.width - radius)), 0);
    double dy = fmax(fmax(frame.y + radius - y, y - (frame.y + frame.height - radius)), 0);
    return dx * dx + dy * dy <= radius * radius;
}

static unsigned coverage(BtrcWaylandRect frame, double radius, double x, double y, double scale) {
    if (radius <= 0) { return 16; }
    unsigned count = 0;
    for (unsigned v = 0; v < 4; v++) {
        for (unsigned u = 0; u < 4; u++) {
            count += rounded(frame, radius, x + ((u + 0.5) / 4 - 0.5) / scale, y + ((v + 0.5) / 4 - 0.5) / scale);
        }
    }
    return count;
}

static void sample(const BtrcShimControl *c, double x, double y, unsigned char pixel[4]) {
    x = fmax(0, fmin(x, c->width - 1));
    y = fmax(0, fmin(y, c->height - 1));
    int left = (int)x, top = (int)y;
    double alpha = 0, rgb[3] = {0};
    for (int j = 0; j < 2; j++) {
        int sy = top + j < c->height ? top + j : top;
        double wy = j ? y - top : 1.0 - (y - top);
        for (int i = 0; i < 2; i++) {
            int sx = left + i < c->width ? left + i : left;
            const unsigned char *p = c->image + (size_t)sy * c->stride + (size_t)sx * 4;
            double weight = wy * (i ? x - left : 1.0 - (x - left));
            unsigned a = c->layout == BTRC_WL_DRM_XRGB ? 255 : p[3];
            alpha += weight * a;
            for (int k = 0; k < 3; k++) {
                /* DRM channels are premultiplied BGR. The regular picture
                 * stores straight RGB. Accumulate both before dividing. */
                double channel = c->layout == BTRC_WL_RGBA ? (double)a * p[k] : 255.0 * (p[2-k] < a ? p[2-k] : a);
                rgb[k] += weight * channel;
            }
        }
    }
    for (int k = 0; k < 3; k++) { pixel[k] = alpha ? (unsigned char)(rgb[k] / alpha + 0.5) : 0; }
    pixel[3] = (unsigned char)(alpha + 0.5);
}

static void levelPixel(const BtrcShimControl *c, BtrcWaylandRect frame, double px, double py, bool dark, unsigned char color[4]) {
    static const unsigned char normal[] = {80,190,110,255}, warning[] = {235,180,50,255}, critical[] = {220,70,70,255};
    unsigned char rest = dark ? 72 : 200;
    bool inside = py >= frame.y + 1 && py < frame.y + frame.height - 1 &&
                  px >= frame.x + 1 && px < frame.x + 1 + (frame.width - 2) * c->value;
    if (inside) { memcpy(color, c->value >= c->critical ? critical : c->value >= c->warning ? warning : normal, 4); }
    else { color[0] = color[1] = color[2] = rest; color[3] = 255; }
}

/* Geometry is shared by rendering and pointer routing, all in logical points. */
typedef struct { double start, length, travel, maximum; } ScrollThumb;

static ScrollThumb scrollThumb(const BtrcShimControl *bar, BtrcWaylandRect frame) {
    double size = bar->vertical ? frame.height : frame.width;
    double track = fmax(0, size - 4);
    double maximum = fmax(0, bar->content - bar->viewport);
    double length = maximum ? fmin(track, fmax(40, track * bar->viewport / bar->content)) : track;
    double travel = track - length;
    return (ScrollThumb){2 + (maximum ? travel * bar->value / maximum : 0), length, travel, maximum};
}

static bool contains(BtrcWaylandRect area, double x, double y) {
    return x >= area.x && x < area.x + area.width && y >= area.y && y < area.y + area.height;
}

static const BtrcWaylandPlacement *inputTarget(BtrcShimWindow *w, double x, double y) {
    for (size_t i = w->visible.count; i > 0; --i) {
        const BtrcWaylandPlacement *p = &w->visible.items[i-1];
        if (w->pressed && (w->pressed->field || w->pressed->type == EXTERNAL)) {
            if (p->control == w->pressed) { return p; }
        } else if (w->rangeDrag) {
            if (p->control == w->rangeDrag) { return p; }
        } else if (contains(p->frame, x, y) && contains(p->clip, x, y)) {
            if (!p->control) { return NULL; }
            if (!p->control->closed && (p->control->type == SCROLLBAR || p->control->type == BUTTON || p->control->type == SLIDER || p->control->type == EXTERNAL || p->control->field || p->control->select)) {
                return p->control->enabled && (!p->control->select || btrcWaylandSelectAvailable(p->control->select)) ? p : NULL;
            }
        }
    }
    return NULL;
}

static bool controlEvent(BtrcShimWindow *w, BtrcShimControl *c, unsigned type) {
    return btrcWaylandQueueEvent(w->native->display, (BtrcShimEvent){.type=type, .window=btrcShimWindowId(w), .control=c->id});
}

static bool setFocus(BtrcShimWindow *w, BtrcShimControl *c) {
    BtrcShimControl *previous = w->focused;
    if (previous == c) { return true; }
    w->focused = c;
    btrcWaylandAccessibilityChanged();
    w->pressed = NULL;
    w->pressKey = 0;
    w->sceneDirty = true;
    if (previous && previous->type == EXTERNAL && previous->externalMethods && previous->externalMethods->focus) {
        previous->externalMethods->focus(previous->externalState, false);
    }
    if (c && c->type == EXTERNAL && c->externalMethods && c->externalMethods->focus) {
        c->externalMethods->focus(c->externalState, true);
    }
    return (!previous || controlEvent(w, previous, BTRC_SHIM_EVENT_CONTROL_FOCUS_LOST)) &&
           (!c || controlEvent(w, c, BTRC_SHIM_EVENT_CONTROL_FOCUS_GAINED));
}

static BtrcShimControl *tabControl(const BtrcShimWindow *w, bool backwards) {
    size_t count = w->visible.count;
    size_t at = backwards ? 0 : count - 1;
    for (size_t i = 0; i < count; ++i) {
        if (w->focused && w->visible.items[i].control == w->focused) { at = i; break; }
    }
    for (size_t i = 0; i < count; ++i) {
        at = backwards ? (at ? at - 1 : count - 1) : (at + 1) % count;
        const BtrcWaylandPlacement *p = &w->visible.items[at];
        BtrcShimControl *c = p->control;
        if (c && (c->button || c->field || c->type == SLIDER || c->type == EXTERNAL || btrcWaylandSelectAvailable(c->select)) && !c->closed && c->enabled &&
            fmin(p->frame.x + p->frame.width, p->clip.x + p->clip.width) > fmax(p->frame.x, p->clip.x) &&
            fmin(p->frame.y + p->frame.height, p->clip.y + p->clip.height) > fmax(p->frame.y, p->clip.y)) { return c; }
    }
    return NULL;
}

void btrcWaylandFieldModelChanged(BtrcShimControl *control) {
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (w->focused == control && w->native->textInput) { btrcWaylandUpdateTextInputs(w->native, false); }
    }
}

static BtrcShimWindow *editing(BtrcWaylandWindow *native) {
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (w->native == native && w->focused && w->focused->field) { return w; }
    }
    return NULL;
}

bool btrcWaylandSceneEditContext(BtrcWaylandWindow *native, struct BtrcEditContext *context) {
    BtrcShimWindow *w = editing(native);
    return w && btrcWaylandFieldContext(w->focused->field, context);
}

bool btrcWaylandSceneDeleteAround(BtrcWaylandWindow *native, unsigned before, unsigned after) {
    BtrcShimWindow *w = editing(native);
    return !w || btrcWaylandFieldDeleteAround(w->focused->field, w, w->focused->id, before, after);
}

bool btrcWaylandSceneStandardEdit(BtrcShimWindow *window, int action) {
    if (!window || !window->focused || !window->focused->field) { return true; }
    return btrcWaylandFieldStandardEdit(window->focused->field, window, window->focused->id, action);
}

static bool controlKey(BtrcShimWindow *w, const BtrcShimEvent *e, bool *handled) {
    if (w->menu) { *handled = true; return btrcWaylandSelectKey(w->menu, e); }
    if (e->key == BTRC_SHIM_KEY_TAB && e->down) {
        BtrcShimControl *next = tabControl(w, (e->modifiers & BTRC_SHIM_MOD_SHIFT) != 0);
        if (next) { *handled = true; return setFocus(w, next); }
    }
    BtrcShimControl *button = w->focused;
    if (!button) { return true; }
    if (button->field) { return btrcWaylandFieldEvent(button->field, w, button->id, e, handled); }
    if (button->type == EXTERNAL) {
        if (button->externalMethods && button->externalMethods->key) {
            button->externalMethods->key(button->externalState, e->type, e->key, e->scancode, e->modifiers, e->repeat != 0);
            *handled = true;
        }
        return true;
    }
    if (button->select && (e->key == BTRC_SHIM_KEY_RETURN || e->key == BTRC_SHIM_KEY_KP_ENTER ||
                           e->key == BTRC_SHIM_KEY_SPACE || e->key == BTRC_SHIM_KEY_DOWN)) {
        *handled = true;
        if (!e->down || e->repeat) { return true; }
        for (size_t i = 0; i < w->visible.count; i++) {
            if (w->visible.items[i].control == button) { return btrcWaylandSelectOpen(button->select, w, w->visible.items[i].frame, btrcWaylandWindowDark(w)); }
        }
        return true;
    }
    if (button->type == SLIDER) {
        int action;
        switch (e->key) {
        case BTRC_SHIM_KEY_ESCAPE:
            if (w->rangeDrag != button || !e->down) { return true; }
            w->rangeDrag = NULL;
            *handled = true;
            return controlEvent(w, button, BTRC_SHIM_EVENT_CONTROL_SLIDER_CANCELLED);
        case BTRC_SHIM_KEY_LEFT: case BTRC_SHIM_KEY_DOWN: action = BTRC_SHIM_SLIDER_STEP_BACKWARD; break;
        case BTRC_SHIM_KEY_RIGHT: case BTRC_SHIM_KEY_UP: action = BTRC_SHIM_SLIDER_STEP_FORWARD; break;
        case BTRC_SHIM_KEY_HOME: action = BTRC_SHIM_SLIDER_START; break;
        case BTRC_SHIM_KEY_END: action = BTRC_SHIM_SLIDER_END; break;
        default:
            if (e->data1 == KEY_PAGEUP) { action = BTRC_SHIM_SLIDER_PAGE_FORWARD; }
            else if (e->data1 == KEY_PAGEDOWN) { action = BTRC_SHIM_SLIDER_PAGE_BACKWARD; }
            else { return true; }
        }
        *handled = true;
        return !e->down || btrcWaylandQueueEvent(w->native->display, (BtrcShimEvent){.type=BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED,
            .window=e->window, .control=button->id, .data1=action, .value=button->slider.value});
    }
    if (e->key == BTRC_SHIM_KEY_ESCAPE && w->pressed == button) {
        w->pressed = NULL;
        w->pressKey = 0;
    } else if (e->key == BTRC_SHIM_KEY_SPACE || e->key == BTRC_SHIM_KEY_RETURN || e->key == BTRC_SHIM_KEY_KP_ENTER) {
        if (e->down) {
            if (!e->repeat) { w->pressed = button; w->pressKey = e->key; }
        } else if (w->pressed == button && w->pressKey == e->key) {
            w->pressed = NULL;
            w->pressKey = 0;
            if (!controlEvent(w, button, BTRC_SHIM_EVENT_CONTROL_ACTIVATED)) { return false; }
        }
    } else { return true; }
    *handled = true;
    w->sceneDirty = true;
    return true;
}

static bool buttonPointer(BtrcShimWindow *w, BtrcShimControl *button, const BtrcShimEvent *e, bool *handled) {
    bool changed = button != w->hovered;
    w->hovered = button;
    if (e->type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN && e->button == 1) {
        if (!setFocus(w, button)) { return false; }
        if (button) { w->pressed = button; w->pressKey = 0; *handled = changed = true; }
    } else if (e->type == BTRC_SHIM_EVENT_MOUSE_BUTTON_UP && e->button == 1 && w->pressed && !w->pressKey) {
        BtrcShimControl *pressed = w->pressed;
        w->pressed = NULL;
        if (button == pressed && !controlEvent(w, pressed, BTRC_SHIM_EVENT_CONTROL_ACTIVATED)) { return false; }
        *handled = changed = true;
    } else if (e->type == BTRC_SHIM_EVENT_MOUSE_MOTION && w->pressed && !w->pressKey) { *handled = true; }
    if (changed) { w->sceneDirty = true; }
    return true;
}

bool btrcWaylandSceneInput(BtrcWaylandDisplay *display, const BtrcShimEvent *event, bool *handled) {
    unsigned type = event->type;
    bool cancel = type == BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST || type == BTRC_SHIM_EVENT_WINDOW_HIDDEN;
    bool key = type == BTRC_SHIM_EVENT_KEY_DOWN || type == BTRC_SHIM_EVENT_KEY_UP;
    bool text = type == BTRC_SHIM_EVENT_TEXT_INPUT || type == BTRC_SHIM_EVENT_TEXT_EDITING;
    if (!cancel && !key && !text && type != BTRC_SHIM_EVENT_TOUCH && type != BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER && type != BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE &&
        type != BTRC_SHIM_EVENT_MOUSE_MOTION && type != BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN &&
        type != BTRC_SHIM_EVENT_MOUSE_BUTTON_UP && type != BTRC_SHIM_EVENT_MOUSE_WHEEL) { return true; }
    BtrcShimWindow *w = btrcWaylandPlatformWindows();
    while (w && btrcShimWindowId(w) != event->window) { w = w->next; }
    if (!w) { return true; }
    if (!btrcWaylandApplicationMenuInput(w,event,handled)) return false;
    if (*handled || type==BTRC_SHIM_EVENT_TOUCH) return true;
    if (cancel || key) { dismissTooltip(w); }
    if (cancel && w->menu && !btrcWaylandSelectClose(w->menu, true, false)) { return false; }
    if (cancel) { w->rangeDrag = NULL; w->hovered = NULL; return setFocus(w, NULL); }
    if (key) { return controlKey(w, event, handled); }
    if (text) {
        BtrcShimControl *c = w->focused;
        if (c && c->type == EXTERNAL && type == BTRC_SHIM_EVENT_TEXT_INPUT) {
            if (c->externalMethods && c->externalMethods->text && event->text) {
                c->externalMethods->text(c->externalState, event->text);
                *handled = true;
            }
            return true;
        }
        return !c || !c->field || btrcWaylandFieldEvent(c->field, w, c->id, event, handled);
    }
    const BtrcWaylandPlacement *p = type == BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE ? NULL : inputTarget(w, event->x, event->y);
    if (w->menu) {
        /* Same-client surfaces continue to receive pointer events during an
         * xdg grab. An outside press dismisses and consumes that press. */
        *handled = true;
        if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN) { return btrcWaylandSelectClose(w->menu, true, false); }
        return true;
    }
    if (p && p->control->select && type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN && event->button == 1) {
        dismissTooltip(w);
        *handled = true;
        return setFocus(w, p->control) && btrcWaylandSelectOpen(p->control->select, w, p->frame, btrcWaylandWindowDark(w));
    }
    if (type == BTRC_SHIM_EVENT_MOUSE_MOTION || type == BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER) {
        hoverTooltip(w, p ? p->control : NULL, event->x, event->y);
    } else { dismissTooltip(w); }
    if (p && p->control->type == EXTERNAL) {
        BtrcShimControl *c = p->control;
        double localX = event->x - p->frame.x;
        double localY = event->y - p->frame.y;
        if (type == BTRC_SHIM_EVENT_MOUSE_WHEEL) {
            if (c->externalMethods && c->externalMethods->scroll) {
                c->externalMethods->scroll(c->externalState, localX, localY, event->wheelX, event->wheelY, event->data1 != 0, event->modifiers);
            }
            *handled = true;
            return true;
        }
        if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN) {
            if (!setFocus(w, c)) { return false; }
            w->pressed = c;
            w->pressKey = 0;
        } else if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_UP && w->pressed == c) {
            w->pressed = NULL;
        }
        w->hovered = c;
        if (c->externalMethods && c->externalMethods->pointer) {
            c->externalMethods->pointer(c->externalState, type, localX, localY, event->button, event->modifiers);
        }
        *handled = true;
        return true;
    }
    if (p && p->control->field) {
        BtrcShimControl *c = p->control;
        if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN && event->button == 1) {
            if (!setFocus(w, c)) { return false; }
            w->pressed = c;
            btrcWaylandFieldPoint(c->field, event->x - p->frame.x, (event->modifiers & BTRC_SHIM_MOD_SHIFT) != 0);
        } else if (type == BTRC_SHIM_EVENT_MOUSE_MOTION && w->pressed == c) {
            btrcWaylandFieldPoint(c->field, event->x - p->frame.x, true);
        } else if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_UP && event->button == 1 && w->pressed == c) {
            w->pressed = NULL;
        } else { return true; }
        w->sceneDirty = true;
        btrcWaylandFieldModelChanged(c);
        *handled = true;
        return true;
    }
    if (p && p->control->type == SLIDER) {
        BtrcShimControl *control = p->control;
        unsigned change = BTRC_SHIM_SLIDER_JUMP;
        if (type == BTRC_SHIM_EVENT_MOUSE_WHEEL) {
            double delta = event->wheelY ? event->wheelY : event->wheelX;
            if (!delta) { return true; }
            change = delta > 0 ? BTRC_SHIM_SLIDER_STEP_FORWARD : BTRC_SHIM_SLIDER_STEP_BACKWARD;
        } else if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN && event->button == 1) {
            if (event->clicks >= 2u || (event->modifiers & BTRC_SHIM_MOD_ALT) != 0u) {
                if (!setFocus(w, control)) { return false; }
                *handled = true;
                return btrcWaylandQueueEvent(display, (BtrcShimEvent){.type=BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED,
                    .window=event->window, .control=control->id, .data1=(int)BTRC_SHIM_SLIDER_RESET_DEFAULT, .value=control->slider.value});
            }
            if (!setFocus(w, control) || !controlEvent(w, control, BTRC_SHIM_EVENT_CONTROL_SLIDER_PRESSED)) { return false; }
            w->rangeDrag = control;
            double offset = event->x - btrcWaylandSliderCenter(&control->slider, p->frame);
            w->rangeAnchor = fabs(offset) <= 9 ? offset : 0;
        } else if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_UP && event->button == 1 && w->rangeDrag == control) {
            w->rangeDrag = NULL;
            *handled = true;
            return controlEvent(w, control, BTRC_SHIM_EVENT_CONTROL_SLIDER_RELEASED);
        } else if (w->rangeDrag != control || type != BTRC_SHIM_EVENT_MOUSE_MOTION) { return true; }
        *handled = true;
        double value = btrcWaylandSliderPosition(&control->slider, p->frame, event->x - w->rangeAnchor);
        return btrcWaylandQueueEvent(display, (BtrcShimEvent){.type=BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED,
            .window=event->window, .control=control->id, .data1=(int)change, .value=value});
    }
    BtrcShimControl *button = p && p->control->button ? p->control : NULL;
    if (!buttonPointer(w, button, event, handled)) { return false; }
    if (*handled || !p || p->control->type != SCROLLBAR) { return true; }
    BtrcShimControl *bar = p->control;
    ScrollThumb thumb = scrollThumb(bar, p->frame);
    double position = bar->vertical ? event->y - p->frame.y : event->x - p->frame.x;
    double value;
    if (type == BTRC_SHIM_EVENT_MOUSE_WHEEL) {
        double delta = bar->vertical || !event->wheelX ? -event->wheelY : event->wheelX;
        if (!delta || !thumb.maximum) { return true; }
        value = bar->value + (event->data1 ? delta : delta * 48);
    } else {
        if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN && event->button == 1 && thumb.maximum) {
            w->rangeDrag = bar;
            w->rangeAnchor = position >= thumb.start && position < thumb.start + thumb.length
                ? position - thumb.start : thumb.length / 2;
        } else if (!w->rangeDrag) { return true; }
        if (type == BTRC_SHIM_EVENT_MOUSE_BUTTON_UP && event->button == 1) {
            w->rangeDrag = NULL;
        } else if (type != BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN && type != BTRC_SHIM_EVENT_MOUSE_MOTION) { return true; }
        value = thumb.travel ? thumb.maximum * (position - w->rangeAnchor - 2) / thumb.travel : 0;
    }
    *handled = true;
    value = fmax(0, fmin(thumb.maximum, value));
    if (value == bar->value) { return true; }
    bar->value = value;
    btrcWaylandControlChanged(bar);
    return btrcWaylandQueueEvent(display, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_CONTROL_SCROLLBAR_CHANGED,
        .window = event->window, .control = bar->id, .data1 = bar->vertical, .value = value});
}

static void scrollPixel(const BtrcShimControl *bar, BtrcWaylandRect frame, const ScrollThumb *thumb,
                        double px, double py, bool dark, unsigned char color[4]) {
    BtrcWaylandRect knob = bar->vertical
        ? (BtrcWaylandRect){frame.x + 2, frame.y + thumb->start, fmax(0, frame.width - 4), thumb->length}
        : (BtrcWaylandRect){frame.x + thumb->start, frame.y + 2, thumb->length, fmax(0, frame.height - 4)};
    unsigned char shade = dark ? 52 : 230;
    double radius = fmin(knob.width, knob.height) / 2;
    if (contains(knob, px, py) && rounded(knob, radius, px, py)) { shade = dark ? 157 : 104; }
    color[0] = color[1] = color[2] = shade;
    color[3] = 255;
}

static void spinnerPixel(const BtrcShimControl *c, BtrcWaylandRect frame, double px, double py, unsigned phase, bool dark, unsigned char color[4]) {
    const double turn = 6.283185307179586;
    double dx = px - frame.x - frame.width / 2, dy = py - frame.y - frame.height / 2;
    double radius = frame.width / 2, distance = sqrt(dx*dx + dy*dy);
    double sector = (atan2(dy, dx) / turn + 1) * 12;
    unsigned index = (unsigned)floor(sector + 0.5);
    double shape = fmin(fmin(radius - distance, distance - radius * 0.47), 1 - fabs(sector - floor(sector + 0.5)) * 3);
    unsigned char spokeAlpha = (unsigned char)(fmax(0, fmin(1, shape)) * (48 + 18 * ((index + 12 - phase) % 12)));
    if (c->hasSpinnerColor) {
        color[0] = c->spinnerColor[0];
        color[1] = c->spinnerColor[1];
        color[2] = c->spinnerColor[2];
        color[3] = (unsigned char)(((unsigned)spokeAlpha * c->spinnerColor[3] + 127u) / 255u);
    } else {
        color[0] = color[1] = color[2] = dark ? 245 : 40;
        color[3] = spokeAlpha;
    }
}

void btrcWaylandPaintPixel(const BtrcWaylandControlCanvas *canvas, int x, int y, const unsigned char color[4]) {
    if (x < 0 || y < 0 || x >= canvas->width || y >= canvas->height) { return; }
    double px = (x + 0.5) / canvas->scale, py = (y + 0.5) / canvas->scale;
    if (contains(canvas->frame, px, py) && contains(canvas->clip, px, py)) {
        over(canvas->rgba + ((size_t)y * canvas->width + x) * 4, color);
    }
}

static void draw(BtrcShimWindow *window, const BtrcWaylandPlacement *p, unsigned char *pixels, int width, int height, double scale) {
    BtrcShimControl *c = p->control;
    if (c && (c->closed || c->type == MATERIAL || (c->type == PICTURE && !c->image))) { return; }
    BtrcWaylandRect frame = p->frame;
    if (frame.width <= 0 || frame.height <= 0 || p->clip.width <= 0 || p->clip.height <= 0) { return; }
    if (c && c->type == EXTERNAL) {
        if (c->externalMethods && c->externalMethods->paint) {
            int bw = (int)floor(frame.width * scale + 0.5);
            int bh = (int)floor(frame.height * scale + 0.5);
            size_t bytes;
            if (pixelSize(bw, bh, &bytes)) {
                unsigned char *buf = calloc(1, bytes);
                if (buf) {
                    if (c->externalMethods->paint(c->externalState, buf, (size_t)bw * 4, bw, bh)) {
                        int left = bound(fmax(frame.x, p->clip.x), scale, width);
                        int top = bound(fmax(frame.y, p->clip.y), scale, height);
                        int right = bound(fmin(frame.x + frame.width, p->clip.x + p->clip.width), scale, width);
                        int bottom = bound(fmin(frame.y + frame.height, p->clip.y + p->clip.height), scale, height);
                        int originX = (int)floor(frame.x * scale + 0.5);
                        int originY = (int)floor(frame.y * scale + 0.5);
                        for (int y = top; y < bottom; y++) {
                            int sy = y - originY;
                            if (sy < 0 || sy >= bh) { continue; }
                            for (int x = left; x < right; x++) {
                                int sx = x - originX;
                                if (sx < 0 || sx >= bw) { continue; }
                                over(pixels + ((size_t)y * width + x) * 4, buf + ((size_t)sy * bw + sx) * 4);
                            }
                        }
                    }
                    free(buf);
                }
            }
        }
        return;
    }
    if (c && c->type == DRAWN) {
        /* The owner's pixels cover the frame one to one, from its rounded corner. */
        int bw = (int)floor(frame.width * scale + 0.5);
        int bh = (int)floor(frame.height * scale + 0.5);
        size_t bytes;
        const unsigned char *buf = pixelSize(bw, bh, &bytes) ? c->drawnMethods->pixels(c->drawnState, bw, bh, scale) : NULL;
        if (!buf) { return; }
        int left = bound(fmax(frame.x, p->clip.x), scale, width);
        int top = bound(fmax(frame.y, p->clip.y), scale, height);
        int right = bound(fmin(frame.x + frame.width, p->clip.x + p->clip.width), scale, width);
        int bottom = bound(fmin(frame.y + frame.height, p->clip.y + p->clip.height), scale, height);
        int originX = (int)floor(frame.x * scale + 0.5);
        int originY = (int)floor(frame.y * scale + 0.5);
        for (int y = top; y < bottom; y++) {
            int sy = y - originY;
            if (sy < 0 || sy >= bh) { continue; }
            for (int x = left; x < right; x++) {
                int sx = x - originX;
                if (sx < 0 || sx >= bw) { continue; }
                over(pixels + ((size_t)y * width + x) * 4, buf + ((size_t)sy * bw + sx) * 4);
            }
        }
        return;
    }
    if (c && (c->button || c->field || c->label || c->select || c->type == SLIDER)) {
        BtrcWaylandControlCanvas canvas = {.rgba=pixels, .width=width, .height=height, .scale=scale,
            .frame=frame, .clip=p->clip, .dark=btrcWaylandWindowDark(window), .enabled=c->enabled, .focused=window->focused==c,
            .pressed=window->pressed==c && (window->pressKey || window->hovered==c), .hovered=window->hovered==c};
        if (c->button) { c->buttonMethods->paint(c->button, &canvas); }
        else if (c->field) { btrcWaylandFieldPaint(c->field, &canvas); }
        else if (c->label) { btrcWaylandLabelPaint(c->label, &canvas); }
        else if (c->select) { btrcWaylandSelectPaint(c->select, &canvas); }
        else { btrcWaylandSliderPaint(&c->slider, &canvas); }
        return;
    }
    double fit = 1;
    unsigned phase = 0;
    ScrollThumb thumb = {0};
    if (c && c->type == SCROLLBAR) { thumb = scrollThumb(c, frame); }
    if (c && c->type == LEVEL) {
        double h = fmin(frame.height, LEVEL_HEIGHT);
        frame.y += (frame.height - h) / 2;
        frame.height = h;
    } else if (c && c->type == SPINNER) {
        if (!c->running) { return; }
        double size = fmin(fmin(frame.width, frame.height), SPINNER_SIZE);
        frame.x += (frame.width - size) / 2;
        frame.y += (frame.height - size) / 2;
        frame.width = frame.height = size;
        phase = (unsigned)((btrcWaylandMilliseconds() / FRAME_MS) % 12);
    }
    if (c && c->type == PICTURE) {
        fit = fmin(frame.width / c->width, frame.height / c->height);
        frame.x += (frame.width - c->width * fit) / 2;
        frame.y += (frame.height - c->height * fit) / 2;
        frame.width = c->width * fit;
        frame.height = c->height * fit;
    }
    int left = bound(fmax(frame.x, p->clip.x), scale, width);
    int top = bound(fmax(frame.y, p->clip.y), scale, height);
    int right = bound(fmin(frame.x + frame.width, p->clip.x + p->clip.width), scale, width);
    int bottom = bound(fmin(frame.y + frame.height, p->clip.y + p->clip.height), scale, height);
    double radius = c ? fmin(c->radius, fmin(frame.width, frame.height) / 2) : 0;
    for (int y = top; y < bottom; y++) {
        for (int x = left; x < right; x++) {
            unsigned char *dst = pixels + ((size_t)y * width + x) * 4;
            if (!c) { memset(dst, 0, 4); continue; }
            double px = (x + 0.5) / scale, py = (y + 0.5) / scale;
            unsigned char color[4];
            if (c->type == FILL) {
                unsigned cov = coverage(frame, radius, px, py, scale);
                memcpy(color, c->color, 4);
                color[3] = (unsigned char)((color[3] * cov + 8) / 16);
                if (c->borderWidth > 0.0 && c->borderColor[3] > 0 && cov > 0) {
                    double bw = c->borderWidth;
                    BtrcWaylandRect inner = {frame.x + bw, frame.y + bw, fmax(0.0, frame.width - 2.0 * bw), fmax(0.0, frame.height - 2.0 * bw)};
                    double innerRadius = fmax(0.0, radius - bw);
                    bool inInner = inner.width > 0.0 && inner.height > 0.0 && rounded(inner, innerRadius, px, py);
                    if (!inInner) {
                        unsigned char bc[4] = {c->borderColor[0], c->borderColor[1], c->borderColor[2], (unsigned char)((c->borderColor[3] * cov + 8) / 16)};
                        over(color, bc);
                    }
                }
            } else if (c->type == LEVEL) { levelPixel(c, frame, px, py, btrcWaylandWindowDark(window), color); }
            else if (c->type == SCROLLBAR) { scrollPixel(c, frame, &thumb, px, py, btrcWaylandWindowDark(window), color); }
            else if (c->type == SPINNER) { spinnerPixel(c, frame, px, py, phase, btrcWaylandWindowDark(window), color); }
            else { sample(c, (px - frame.x) / fit - 0.5, (py - frame.y) / fit - 0.5, color); }
            over(dst, color);
        }
    }
}

/* A capture draws a picture shown on a child surface from its source, in
 * the picture's place; the screen's own frames leave that place to the
 * child. False when the source could not read the pixels. */
/* A picture whose pixels a capture source holds: on screen it is a child
 * surface above the window. */
static bool captured(const BtrcWaylandPlacement *p) {
    const BtrcShimControl *c = p->control;
    return c && c->type == PICTURE && !c->closed && !c->image && c->capture;
}

/* One captured picture and where the scene places it. */
typedef struct {
    const BtrcWaylandPlacement *placement;
    BtrcWaylandCapturedPicture shot;
} Captured;

static void drawShot(BtrcShimWindow *window, const Captured *item, unsigned char *pixels, int width, int height, double scale) {
    BtrcShimControl stand = *item->placement->control;
    stand.image = item->shot.pixels;
    stand.stride = item->shot.stride;
    stand.width = item->shot.width;
    stand.height = item->shot.height;
    stand.layout = item->shot.layout;
    BtrcWaylandPlacement placement = *item->placement;
    placement.control = &stand;
    draw(window, &placement, pixels, width, height, scale);
}

/* Reads every captured picture, then draws them over the controls in the
 * compositor's order. False when a source fails. */
static bool drawCapturedPictures(BtrcShimWindow *window, unsigned char *pixels, int width, int height, double scale) {
    size_t count = 0;
    for (size_t i = 0; i < window->visible.count; i++) { count += captured(&window->visible.items[i]); }
    if (!count) { return true; }
    Captured *items = calloc(count, sizeof *items);
    if (!items) { return false; }
    size_t taken = 0;
    bool ok = true;
    for (size_t i = 0; i < window->visible.count && ok; i++) {
        const BtrcWaylandPlacement *p = &window->visible.items[i];
        if (!captured(p)) { continue; }
        BtrcShimControl *c = p->control;
        BtrcWaylandCapturedPicture shot = {0};
        enum BtrcWaylandCaptureResult result = c->capture(c->captureOwner, &shot);
        if (result == BTRC_WL_CAPTURE_FAILED) { free(shot.pixels); ok = false; }
        else if (result == BTRC_WL_CAPTURE_PIXELS && shot.pixels && shot.width > 0 && shot.height > 0) {
            /* Insertion keeps equal keys in the scene's order. */
            size_t at = taken++;
            while (at > 0 && items[at - 1].shot.stacking > shot.stacking) { items[at] = items[at - 1]; at--; }
            items[at] = (Captured){p, shot};
        } else { free(shot.pixels); }
    }
    for (size_t i = 0; i < taken; i++) {
        if (ok) { drawShot(window, &items[i], pixels, width, height, scale); }
        free(items[i].shot.pixels);
    }
    free(items);
    return ok;
}

static bool drawControls(BtrcShimWindow *window, unsigned char *rgba, int width, int height, bool capture) {
    size_t size;
    if (!rgba || !pixelSize(width, height, &size)) { return false; }
    if (!window->visible.count) { return true; }
    unsigned char *overlay = calloc(1, size);
    if (!overlay) { return false; }
    double scale = btrcWaylandWindowPixelDensity(window->native);
    for (size_t i = 0; i < window->visible.count; i++) {
        if (!capture || !captured(&window->visible.items[i])) { draw(window, &window->visible.items[i], overlay, width, height, scale); }
    }
    bool drawn = !capture || drawCapturedPictures(window, overlay, width, height, scale);
    if (drawn) {
        for (size_t i = 0; i < size; i += 4) { over(rgba + i, overlay + i); }
    }
    free(overlay);
    return drawn;
}

/* Every caller outside this file draws a capture. */
bool btrcShimWindowDrawControls(BtrcShimWindow *window, unsigned char *rgba, int width, int height) {
    return drawControls(window, rgba, width, height, true);
}

bool btrcWaylandScenePresent(BtrcShimWindow *window) {
    int width = btrcWaylandWindowPixelWidth(window->native);
    int height = btrcWaylandWindowPixelHeight(window->native);
    size_t size;
    if (!pixelSize(width, height, &size)) { return false; }
    uint32_t *pixels = calloc(1, size);
    if (!pixels) { return false; }
    unsigned char *rgba = (unsigned char *)pixels;
    if (window->backgroundWidth == width && window->backgroundHeight == height) {
        memcpy(rgba, window->background, size);
    }
    bool ok = drawControls(window, rgba, width, height, false);
    if (ok) {
        for (size_t i = 0; i < size / 4; i++) {
            unsigned r = rgba[i*4], g = rgba[i*4+1], b = rgba[i*4+2], a = rgba[i*4+3];
            pixels[i] = a << 24 | ((r*a+127)/255) << 16 | ((g*a+127)/255) << 8 | ((b*a+127)/255);
        }
        ok = btrcWaylandWindowPaint(window->native, pixels, width, height, (size_t)width * 4);
    }
    free(pixels);
    if (ok) { window->sceneDirty = false; }
    return ok;
}

/* A native spinner animates on the event loop even while BTRC is waiting
 * for input. Hidden windows and stopped controls leave no timer behind. */
int btrcWaylandSceneAdvance(int timeout) {
    long long now = btrcWaylandMilliseconds();
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (!btrcWaylandWindowMapped(w->native) || btrcShimWindowIsMinimized(w)) { dismissTooltip(w); continue; }
        if (w->tooltipTarget && w->tooltipAt) {
            long long left = w->tooltipAt - now;
            if (left <= 0) {
                w->tooltipAt = 0;
                btrcWaylandShowTooltip(w->native, w->tooltipTarget->tooltip, (int)w->tooltipX, (int)w->tooltipY, btrcWaylandWindowDark(w));
            } else if (timeout < 0 || left < timeout) { timeout = (int)left; }
        }
        for (size_t i = 0; i < w->visible.count; i++) {
            const BtrcWaylandPlacement *p = &w->visible.items[i];
            const BtrcShimControl *c = p->control;
            if (!c || c->closed || !c->running || p->clip.width <= 0 || p->clip.height <= 0) { continue; }
            if (now >= w->animationAt) {
                w->sceneDirty = true;
                w->animationAt = now + FRAME_MS - now % FRAME_MS;
            }
            int left = (int)(w->animationAt - now);
            if (timeout < 0 || left < timeout) { timeout = left; }
            break;
        }
        /* Many setters can assemble a single control in one application
         * turn. Present their final state once before sleeping for input. */
        if (w->sceneDirty) { btrcWaylandScenePresent(w); }
    }
    return timeout;
}

void btrcShimWindowShowPicture(BtrcShimWindow *window, const unsigned char *rgba, int width, int height) {
    size_t size;
    if (!rgba) {
        free(window->background);
        window->background = NULL;
        window->backgroundWidth = window->backgroundHeight = 0;
        btrcWaylandScenePresent(window);
        return;
    }
    if (!pixelSize(width, height, &size)) { return; }
    unsigned char *background = realloc(window->background, size);
    if (!background) { return; }
    window->background = background;
    window->backgroundWidth = width;
    window->backgroundHeight = height;
    memcpy(background, rgba, size);
    btrcWaylandScenePresent(window);
}

/* Ordered scene placements contain decorative paint as well as semantic controls. */
extern const char *btrcWaylandButtonAccessibleName(BtrcWaylandButton *);
extern const char *btrcWaylandLabelAccessibleName(BtrcWaylandLabel *);

void btrcWaylandDescribeField(BtrcWaylandAccessible *out, const BtrcWaylandTextField *field);

/* Numeric roles and state bits are the AT-SPI wire ABI. */
static unsigned accessibleRole(enum ControlType type) {
    switch (type) {
    case LABEL: return 29;
    case BUTTON: return 43;
    case TEXT_FIELD: return 79;
    case LEVEL: return 103;
    case SPINNER: return 42;
    case SCROLLBAR: return 48;
    case SLIDER: return 51;
    default: return 0;
    }
}

bool btrcWaylandAccessibleChild(unsigned window, int index, BtrcWaylandAccessible *out) {
    if (index < 0 || !out) { return false; }
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (!w->native->visible) { continue; }
        unsigned wid = btrcShimWindowId(w);
        BtrcWaylandWindow *modal = w->native->display->modalWindow;
        bool enabled = !modal || w->native == modal;
        unsigned state = (1u << 25) | (1u << 30); // AT-SPI showing, visible
        if (!window) {
            if (index-- != 0) { continue; }
            *out = (BtrcWaylandAccessible){.window=wid, .role=w->native == modal ? 16u : 23u, .state=state | (w->native->activated ? (1u << 1) : 0u) | (enabled ? (1u<<8) | (1u<<24) : 0u) | (w->native == modal ? (1u<<16) : 0u),
                .name=w->native->title, .description="", .width=btrcShimWindowWidth(w), .height=btrcShimWindowHeight(w)};
            return true;
        }
        if (window != wid) { continue; }
        for (size_t i = 0; i < w->visible.count; ++i) {
            BtrcWaylandPlacement *p = &w->visible.items[i];
            BtrcShimControl *c = p->control;
            if (!c || c->closed || !accessibleRole(c->type)) { continue; }
            if (index-- != 0) { continue; }
            if (enabled && c->enabled) { state |= (1u << 8) | (1u << 24); }
            if (enabled && (c->type == BUTTON || c->type == TEXT_FIELD || c->type == SLIDER) && c->enabled) { state |= 1u << 11; }
            if (enabled && w->focused == c) { state |= 1u << 12; }
            const char *name = (c->accessibleLabel && *c->accessibleLabel)
                ? c->accessibleLabel
                : (c->type == BUTTON ? btrcWaylandButtonAccessibleName(c->button) : c->label ? btrcWaylandLabelAccessibleName(c->label) : "");
            *out = (BtrcWaylandAccessible){.window=wid, .control=c->id, .role=accessibleRole(c->type),
                .state=state, .name=name,
                .description=c->tooltip ? c->tooltip : "", .x=(int)p->frame.x, .y=(int)p->frame.y,
                .width=(int)p->frame.width, .height=(int)p->frame.height};
            if (c->type == LEVEL) {
                out->maximum = 1.0; out->value = c->value;
                out->state |= 1u << 14; out->stateHigh |= 1u << (43 - 32); /* horizontal, read-only */
            } else if (c->type == SPINNER && c->running) {
                out->state |= 1u << 3; out->stateHigh |= 1u; /* busy, indeterminate */
            } else if (c->type == SCROLLBAR) {
                out->maximum = fmax(0, c->content - c->viewport); out->value = c->value; out->increment = 48.0;
                out->state |= 1u << (c->vertical ? 29 : 14);
            } else if (c->type == SLIDER) {
                out->minimum = c->slider.minimum; out->maximum = c->slider.maximum;
                out->increment = c->slider.step; out->value = c->slider.value; out->state |= 1u << 14;
            }
            if (c->field) {
                out->state |= 1u << 26;  /* single line */
                if (enabled && c->enabled) { out->state |= 1u << 7; } /* editable */
                btrcWaylandDescribeField(out, c->field);
            }
            return true;
        }
    }
    return false;
}

BtrcShimControl *btrcWaylandAccessibleControl(unsigned window, unsigned control, bool vertical, BtrcShimWindow **owner) {
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (!w->native->visible || btrcShimWindowId(w) != window) { continue; }
        if (w->native->display->modalWindow && w->native->display->modalWindow != w->native) { return NULL; }
        for (size_t i = 0; i < w->visible.count; ++i) {
            BtrcShimControl *c = w->visible.items[i].control;
            if (c && c->id == control && c->enabled && !c->closed && (c->type != SCROLLBAR || c->vertical == vertical)) {
                *owner = w;
                return c;
            }
        }
    }
    return NULL;
}

bool btrcWaylandAccessibleAction(unsigned window, unsigned control, bool focusOnly) {
    BtrcShimWindow *w = NULL;
    BtrcShimControl *c = btrcWaylandAccessibleControl(window, control, false, &w);
    if (!c || (c->type != BUTTON && !(focusOnly && (c->type == TEXT_FIELD || c->type == SLIDER)))) { return false; }
    return setFocus(w, c) && (focusOnly || controlEvent(w, c, BTRC_SHIM_EVENT_CONTROL_ACTIVATED));
}

bool btrcWaylandAccessibleValuePending(void) {
    BtrcShimWindow *window = btrcWaylandPlatformWindows();
    return window && window->native->display->accessibilityValuePending;
}

bool btrcWaylandAccessibleSetValue(unsigned window, unsigned control, bool vertical, double value) {
    BtrcShimWindow *w = NULL;
    BtrcShimControl *c = btrcWaylandAccessibleControl(window, control, vertical, &w);
    if (!c || !isfinite(value) || w->native->display->accessibilityValuePending) { return false; }
    /* data2 marks this value change for completion in btrcWaylandDisplayPop. */
    BtrcShimEvent event = {.window=window, .control=control, .value=value, .data2=1};
    if (c->type == SLIDER) {
        if (value < c->slider.minimum || value > c->slider.maximum) { return false; }
        event.type = BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED;
        event.data1 = BTRC_SHIM_SLIDER_ASSISTIVE_VALUE;
    } else if (c->type == SCROLLBAR) {
        if (value < 0 || value > c->content - c->viewport) { return false; }
        event.type = BTRC_SHIM_EVENT_CONTROL_SCROLLBAR_CHANGED;
        event.data1 = c->vertical;
    } else { return false; }
    if (!btrcWaylandQueueEvent(w->native->display, event)) { return false; }
    w->native->display->accessibilityValuePending = true;
    return true;
}
