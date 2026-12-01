#include "WicDecoder.h"
#if defined(_WIN32)
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <objbase.h>
#include <wincodec.h>
#include <stdlib.h>
#include <string.h>

unsigned char* btrcWicDecodeRGBA8(const unsigned char* encoded, size_t len, int maxW, int maxH, unsigned long long maxPixels, int* outW, int* outH, int* outStatus) {
	if (outStatus) *outStatus = 1;
	if (!encoded || len == 0 || !outW || !outH) { return NULL; }
	HRESULT hrInit = CoInitializeEx(NULL, COINIT_MULTITHREADED);
	int didInit = SUCCEEDED(hrInit);
	IWICImagingFactory* factory = NULL;
	IWICStream* stream = NULL;
	IWICBitmapDecoder* decoder = NULL;
	IWICBitmapFrameDecode* frame = NULL;
	IWICFormatConverter* converter = NULL;
	unsigned char* result = NULL;
	HRESULT hr = CoCreateInstance(&CLSID_WICImagingFactory, NULL, CLSCTX_INPROC_SERVER, &IID_IWICImagingFactory, (void**)&factory);
	if (SUCCEEDED(hr) && factory) {
		hr = IWICImagingFactory_CreateStream(factory, &stream);
	}
	if (SUCCEEDED(hr) && stream) {
		hr = IWICStream_InitializeFromMemory(stream, (WICInProcPointer)encoded, (DWORD)len);
	}
	if (SUCCEEDED(hr) && stream) {
		hr = IWICImagingFactory_CreateDecoderFromStream(factory, (IStream*)stream, NULL, WICDecodeMetadataCacheOnDemand, &decoder);
	}
	if (SUCCEEDED(hr) && decoder) {
		hr = IWICBitmapDecoder_GetFrame(decoder, 0, &frame);
	}
	if (SUCCEEDED(hr) && frame) {
		UINT w = 0, h = 0;
		hr = IWICBitmapFrameDecode_GetSize(frame, &w, &h);
		if (SUCCEEDED(hr) && w > 0 && h > 0) {
			unsigned long long px = (unsigned long long)w * (unsigned long long)h;
			if ((int)w > maxW || (int)h > maxH || px > maxPixels) {
				if (outStatus) *outStatus = 2;
				hr = E_FAIL;
			} else {
				hr = IWICImagingFactory_CreateFormatConverter(factory, &converter);
				if (SUCCEEDED(hr) && converter) {
					hr = IWICFormatConverter_Initialize(converter, (IWICBitmapSource*)frame, &GUID_WICPixelFormat32bppRGBA,
						WICBitmapDitherTypeNone, NULL, 0.0, WICBitmapPaletteTypeCustom);
				}
				if (SUCCEEDED(hr) && converter) {
					size_t stride = (size_t)w * 4u;
					size_t total = stride * (size_t)h;
					result = (unsigned char*)malloc(total);
					if (result) {
						hr = IWICFormatConverter_CopyPixels(converter, NULL, (UINT)stride, (UINT)total, result);
						if (SUCCEEDED(hr)) {
							*outW = (int)w;
							*outH = (int)h;
							if (outStatus) *outStatus = 0;
						} else {
							free(result);
							result = NULL;
						}
					}
				}
			}
		}
	}
	if (converter) IWICFormatConverter_Release(converter);
	if (frame) IWICBitmapFrameDecode_Release(frame);
	if (decoder) IWICBitmapDecoder_Release(decoder);
	if (stream) IWICStream_Release(stream);
	if (factory) IWICImagingFactory_Release(factory);
	if (didInit) CoUninitialize();
	return result;
}

void btrcWicFree(unsigned char* pixels) { free(pixels); }
#else
unsigned char* btrcWicDecodeRGBA8(const unsigned char* e, size_t l, int mw, int mh, unsigned long long mp, int* ow, int* oh, int* os) {
	(void)e;(void)l;(void)mw;(void)mh;(void)mp;(void)ow;(void)oh;
	if (os) *os = 1;
	return NULL;
}
void btrcWicFree(unsigned char* pixels) { (void)pixels; }
#endif
