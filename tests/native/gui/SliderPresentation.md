# Native slider presentation on macOS

`SliderPresentation.m` verifies the macOS AppKit `NSSlider` presentation repair
mirrored in `src/stdlib/UI/Native/MacOS/MacOSSlider.btrc` (`syncPresentation`).
Compile with the active Xcode SDK:

```sh
clang -fobjc-arc -O2 -Wall -Wextra -Werror -Wno-deprecated-declarations -framework AppKit SliderPresentation.m -o SliderPresentation
```

Run the executable in a disposable directory. It renders offscreen without
activating or showing a window, writes initial, post-tracking, and compact TIFF
captures, and exits nonzero if the bright knob pixels do not occupy the high
end when the native value is 100.

## Root cause

When AppKit's `NSSliderCell` tracks a click (`trackMouse:inRect:ofView:untilMouseUp:`),
macOS 26/27 AppKit starts an internal value animation on the cell
(`_valueAnimationEnabled = 1`, `_animateFromValue` at the prior value,
`_animateToValue` at the clicked value, `_valueAnimationStartTime = 0.0`).
Subsequent programmatic `setDoubleValue:` calls update `_value` without
clearing the unstarted animation, so `knobRectFlipped:` and AppKit's hosted
slider view draw the knob at the stale `_animateFromValue` (the left end) and a
later run-loop tick can even overwrite `_value` back to `_animateToValue`.

## Provider repair

`MacOSSlider.syncPresentation()` compares `-[NSSliderCell knobRectFlipped:]`
against the expected horizontal offset within `-[NSSliderCell barRectFlipped:]`
for the cell's `doubleValue`. When AppKit leaves a stale animation active and
those positions disagree by more than 2 points, it replaces `slider.cell` with
a fresh `NSSliderCell` carrying the exact same public properties (`sliderType`,
`controlSize`, `minValue`, `maxValue`, `numberOfTickMarks`, `tickMarkPosition`,
`allowsTickMarkValuesOnly`, `continuous`, `enabled`, `doubleValue`). This uses
only public AppKit APIs, keeps the native `NSSlider` control, and produces
pixel-identical native rendering.
