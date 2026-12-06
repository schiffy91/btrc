#import <AppKit/AppKit.h>

/* Standalone actual-SDK verifier for the macOS AppKit NSSlider presentation
 * defect (#253) and the provider-side public-API cell sync repair mirrored in
 * MacOSSlider.syncPresentation(). Runs offscreen without activating or ordering
 * a window on screen; captures are written to the working directory. */
static void syncSliderCellIfNeeded(NSSlider *slider) {
    NSSliderCell *old = (NSSliderCell *)slider.cell;
    if (![old isKindOfClass:[NSSliderCell class]]) { return; }
    double minValue = old.minValue;
    double maxValue = old.maxValue;
    double span = maxValue - minValue;
    if (span <= 0.0 || slider.bounds.size.width <= 0.0) { return; }
    BOOL flipped = slider.flipped;
    NSRect bar = [old barRectFlipped:flipped];
    NSRect knob = [old knobRectFlipped:flipped];
    double travel = bar.size.width - knob.size.width;
    if (travel <= 1.0) { return; }
    double fraction = (old.doubleValue - minValue) / span;
    if (fraction < 0.0) { fraction = 0.0; }
    if (fraction > 1.0) { fraction = 1.0; }
    double expectedX = bar.origin.x + fraction * travel;
    if (fabs(knob.origin.x - expectedX) <= 2.0) { return; }
    NSSliderCell *fresh = [NSSliderCell new];
    fresh.sliderType = old.sliderType;
    fresh.controlSize = old.controlSize;
    fresh.minValue = minValue;
    fresh.maxValue = maxValue;
    fresh.numberOfTickMarks = old.numberOfTickMarks;
    fresh.tickMarkPosition = old.tickMarkPosition;
    fresh.allowsTickMarkValuesOnly = old.allowsTickMarkValuesOnly;
    fresh.continuous = old.continuous;
    fresh.enabled = old.enabled;
    fresh.target = old.target;
    fresh.action = old.action;
    fresh.doubleValue = old.doubleValue;
    slider.cell = fresh;
    slider.needsDisplay = YES;
}

static BOOL maximumIsDrawn(NSSlider *slider, NSString *name) {
    slider.doubleValue = 100;
    syncSliderCellIfNeeded(slider);
    slider.needsDisplay = YES;
    NSBitmapImageRep *bitmap = [slider bitmapImageRepForCachingDisplayInRect:slider.bounds];
    [slider cacheDisplayInRect:slider.bounds toBitmapImageRep:bitmap];
    [bitmap.TIFFRepresentation writeToFile:name atomically:YES];
    CGFloat scale = bitmap.pixelsWide / slider.bounds.size.width;
    CGFloat xSum = 0;
    NSUInteger ink = 0;
    // The bright knob extends above the thin horizontal track. Sampling that
    // band distinguishes its actual pixels from the filled 100-percent track.
    for (NSInteger y = (NSInteger)(9 * scale); y < (NSInteger)(12 * scale); y++) {
        for (NSInteger x = 0; x < bitmap.pixelsWide; x++) {
            NSColor *color = [[bitmap colorAtX:x y:y] colorUsingColorSpace:NSColorSpace.genericRGBColorSpace];
            if (color.alphaComponent > 0.5 && color.redComponent > 0.85 && color.greenComponent > 0.85 && color.blueComponent > 0.85) {
                xSum += x;
                ink++;
            }
        }
    }
    CGFloat center = ink == 0 ? -1 : xSum / ink / scale;
    NSRect knob = [(NSSliderCell *)slider.cell knobRectFlipped:slider.flipped];
    printf("%s: width=%.0f range=%.0f..%.0f value=%.0f cell=%.0f knobX=%.1f pixelCenter=%.1f ink=%lu\n",
           name.UTF8String, slider.bounds.size.width, slider.minValue, slider.maxValue,
           slider.doubleValue, slider.cell.doubleValue, knob.origin.x, center, (unsigned long)ink);
    return slider.doubleValue == 100 && ink > 0 && center > slider.bounds.size.width * 0.75;
}

int main(void) {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(-20000, -20000, 360, 160)
                                                      styleMask:NSWindowStyleMaskTitled
                                                        backing:NSBackingStoreBuffered defer:NO];
        window.releasedWhenClosed = NO;
        window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
        NSSlider *slider = [NSSlider new];
        slider.minValue = 10;
        slider.maxValue = 100;
        slider.numberOfTickMarks = 10;
        slider.allowsTickMarkValuesOnly = YES;
        slider.continuous = NO;
        slider.frame = NSMakeRect(20, 65, 320, 30);
        [window.contentView addSubview:slider];
        printf("intrinsic=%s fitting=%s\n", NSStringFromSize(slider.intrinsicContentSize).UTF8String,
               NSStringFromSize(slider.fittingSize).UTF8String);
        BOOL initial = maximumIsDrawn(slider, @"SliderPresentation-initial.tiff");
        NSPoint point = NSMakePoint(305, 80);
        for (NSNumber *enabled in @[@YES, @NO]) {
            slider.enabled = enabled.boolValue;
            slider.doubleValue = enabled.boolValue ? 10 : 20;
            NSEvent *down = [NSEvent mouseEventWithType:NSEventTypeLeftMouseDown location:point modifierFlags:0 timestamp:0
                                         windowNumber:window.windowNumber context:nil eventNumber:1 clickCount:1 pressure:1];
            NSEvent *up = [NSEvent mouseEventWithType:NSEventTypeLeftMouseUp location:point modifierFlags:0 timestamp:0
                                       windowNumber:window.windowNumber context:nil eventNumber:2 clickCount:1 pressure:0];
            [NSApp postEvent:up atStart:NO];
            if (enabled.boolValue) {
                [(NSSliderCell *)slider.cell trackMouse:down inRect:slider.bounds ofView:slider untilMouseUp:YES];
            } else {
                [window sendEvent:down];
            }
            NSEvent *leftover;
            while ((leftover = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:nil inMode:NSDefaultRunLoopMode dequeue:YES])) {}
        }
        slider.enabled = YES;
        BOOL tracked = maximumIsDrawn(slider, @"SliderPresentation-tracked.tiff");
        slider.hidden = YES;
        slider.frame = NSMakeRect(120, 65, 64, 30);
        slider.hidden = NO;
        BOOL compact = maximumIsDrawn(slider, @"SliderPresentation-compact.tiff");
        [window close];
        return initial && tracked && compact ? 0 : 1;
    }
}
