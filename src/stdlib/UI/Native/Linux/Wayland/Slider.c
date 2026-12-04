/* The BTRC slider owns the value model; this thin C ABI shim delegates
 * Wayland slider geometry and track rasterization to pure-BTRC
 * Library.UI.Native.Linux.Wayland.WaylandSliderModel. */
#include "Slider.h"
#include "SliderBridge.h"
#include <stddef.h>

static BtrcWaylandSliderMarkedFn sliderMarkedProvider;
static BtrcWaylandSliderCenterFn sliderCenterProvider;
static BtrcWaylandSliderPositionFn sliderPositionProvider;
static BtrcWaylandSliderPaintFn sliderPaintProvider;

void btrcWaylandSliderPublish(BtrcWaylandSliderMarkedFn markedFn, BtrcWaylandSliderCenterFn centerFn,
                              BtrcWaylandSliderPositionFn positionFn, BtrcWaylandSliderPaintFn paintFn) {
    sliderMarkedProvider = markedFn;
    sliderCenterProvider = centerFn;
    sliderPositionProvider = positionFn;
    sliderPaintProvider = paintFn;
}

bool btrcWaylandSliderMarked(const BtrcWaylandSlider *slider) {
    if (!slider || !sliderMarkedProvider) { return false; }
    return sliderMarkedProvider(slider->minimum, slider->maximum, slider->step);
}

double btrcWaylandSliderCenter(const BtrcWaylandSlider *s, BtrcWaylandRect frame) {
    if (!s || !sliderCenterProvider) { return frame.x; }
    return sliderCenterProvider(s->minimum, s->maximum, s->value, frame.x, frame.width);
}

double btrcWaylandSliderPosition(const BtrcWaylandSlider *s, BtrcWaylandRect frame, double x) {
    if (!s || !sliderPositionProvider) { return 0; }
    return sliderPositionProvider(s->minimum, s->maximum, frame.x, frame.width, x);
}

void btrcWaylandSliderPaint(const BtrcWaylandSlider *s, const BtrcWaylandControlCanvas *canvas) {
    if (!s || !canvas || !canvas->rgba || !sliderPaintProvider) { return; }
    sliderPaintProvider(s->minimum, s->maximum, s->step, s->value, canvas->rgba, canvas->width, canvas->height,
                        canvas->scale, canvas->frame.x, canvas->frame.y, canvas->frame.width, canvas->frame.height,
                        canvas->clip.x, canvas->clip.y, canvas->clip.width, canvas->clip.height, canvas->dark,
                        canvas->enabled, canvas->focused);
}
