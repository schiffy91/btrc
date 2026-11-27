#pragma once

#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>

static inline CGImageSourceRef btrcImageSourceCreateWithMutableData(CFMutableDataRef data, CFDictionaryRef options) {
    return CGImageSourceCreateWithData((CFDataRef)data, options);
}
