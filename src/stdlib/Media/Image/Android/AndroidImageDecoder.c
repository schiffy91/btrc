#include "AndroidImageDecoder.h"
#if defined(__ANDROID__)
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>

typedef struct AImageDecoder AImageDecoder;
typedef struct AImageDecoderHeaderInfo AImageDecoderHeaderInfo;
typedef int (*CreateFromBufferFn)(const void*, size_t, AImageDecoder**);
typedef const AImageDecoderHeaderInfo* (*GetHeaderInfoFn)(const AImageDecoder*);
typedef int32_t (*GetInt32Fn)(const AImageDecoderHeaderInfo*);
typedef int (*SetFormatFn)(AImageDecoder*, int32_t);
typedef size_t (*GetMinStrideFn)(AImageDecoder*);
typedef int (*DecodeImageFn)(AImageDecoder*, void*, size_t, size_t);
typedef void (*DeleteDecoderFn)(AImageDecoder*);

unsigned char* btrcAndroidDecodeRGBA8(const unsigned char* encoded, size_t len, int maxW, int maxH, unsigned long long maxPixels, int* outW, int* outH, int* outStatus) {
	if (outStatus) *outStatus = 1;
	if (!encoded || len == 0 || !outW || !outH) { return NULL; }
	void* lib = dlopen("libjnigraphics.so", RTLD_LAZY | RTLD_LOCAL);
	if (!lib) { return NULL; }
	CreateFromBufferFn createFn = (CreateFromBufferFn)dlsym(lib, "AImageDecoder_createFromBuffer");
	GetHeaderInfoFn headerFn = (GetHeaderInfoFn)dlsym(lib, "AImageDecoder_getHeaderInfo");
	GetInt32Fn widthFn = (GetInt32Fn)dlsym(lib, "AImageDecoderHeaderInfo_getWidth");
	GetInt32Fn heightFn = (GetInt32Fn)dlsym(lib, "AImageDecoderHeaderInfo_getHeight");
	SetFormatFn setFmtFn = (SetFormatFn)dlsym(lib, "AImageDecoder_setAndroidBitmapFormat");
	GetMinStrideFn strideFn = (GetMinStrideFn)dlsym(lib, "AImageDecoder_getMinimumStride");
	DecodeImageFn decodeFn = (DecodeImageFn)dlsym(lib, "AImageDecoder_decodeImage");
	DeleteDecoderFn delFn = (DeleteDecoderFn)dlsym(lib, "AImageDecoder_delete");
	if (!createFn || !headerFn || !widthFn || !heightFn || !setFmtFn || !strideFn || !decodeFn || !delFn) {
		dlclose(lib);
		return NULL;
	}
	AImageDecoder* dec = NULL;
	if (createFn(encoded, len, &dec) != 0 || !dec) { dlclose(lib); return NULL; }
	const AImageDecoderHeaderInfo* info = headerFn(dec);
	int32_t w = info ? widthFn(info) : 0;
	int32_t h = info ? heightFn(info) : 0;
	unsigned char* result = NULL;
	if (w > 0 && h > 0) {
		unsigned long long px = (unsigned long long)w * (unsigned long long)h;
		if (w > maxW || h > maxH || px > maxPixels) {
			if (outStatus) *outStatus = 2;
		} else if (setFmtFn(dec, 1 /* ANDROID_BITMAP_FORMAT_RGBA_8888 */) == 0) {
			size_t stride = strideFn(dec);
			size_t total = stride * (size_t)h;
			unsigned char* buf = (unsigned char*)malloc(total);
			if (buf && decodeFn(dec, buf, stride, total) == 0) {
				if (stride == (size_t)w * 4u) {
					result = buf;
				} else {
					result = (unsigned char*)malloc((size_t)w * (size_t)h * 4u);
					if (result) {
						for (int32_t y = 0; y < h; y++) {
							for (size_t x = 0; x < (size_t)w * 4u; x++) {
								result[(size_t)y * (size_t)w * 4u + x] = buf[(size_t)y * stride + x];
							}
						}
					}
					free(buf);
				}
				if (result) {
					*outW = (int)w;
					*outH = (int)h;
					if (outStatus) *outStatus = 0;
				}
			} else {
				free(buf);
			}
		}
	}
	delFn(dec);
	dlclose(lib);
	return result;
}

void btrcAndroidImageFree(unsigned char* pixels) { free(pixels); }
#else
unsigned char* btrcAndroidDecodeRGBA8(const unsigned char* e, size_t l, int mw, int mh, unsigned long long mp, int* ow, int* oh, int* os) {
	(void)e;(void)l;(void)mw;(void)mh;(void)mp;(void)ow;(void)oh;
	if (os) *os = 1;
	return NULL;
}
void btrcAndroidImageFree(unsigned char* pixels) { (void)pixels; }
#endif
