#ifndef BTRC_MEDIA_IMAGE_WIC_DECODER_H
#define BTRC_MEDIA_IMAGE_WIC_DECODER_H
#include <stddef.h>

/* Decodes encoded image bytes into RGBA8888 using Windows Imaging Component (WIC),
 * applying EXIF orientation and color profile conversion to sRGB.
 * Returns malloc'd RGBA buffer on success (free with btrcWicFree), NULL on unsupported/error. */
unsigned char* btrcWicDecodeRGBA8(const unsigned char* encoded, size_t len, int maxW, int maxH, unsigned long long maxPixels, int* outW, int* outH, int* outStatus);
void btrcWicFree(unsigned char* pixels);

#endif
