#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <wincrypt.h>
#include "TrustStore.h"

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

struct BtrcTlsWinBufferStorage {
	unsigned char* data;
	int length;
	int capacity;
	int certCount;
};

void btrcTlsWinBufferRelease(BtrcTlsWinBuffer buf) {
	if (buf == NULL) { return; }
	free(buf->data);
	free(buf);
}

int btrcTlsWinBufferLength(BtrcTlsWinBuffer buf) {
	return buf != NULL ? buf->length : 0;
}

const unsigned char* btrcTlsWinBufferBytes(BtrcTlsWinBuffer buf) {
	return (buf != NULL && buf->length > 0) ? buf->data : NULL;
}

static wchar_t* btrcTlsWinToWide(const char* utf8) {
	if (utf8 == NULL || utf8[0] == '\0') { return NULL; }
	int needed = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, NULL, 0);
	if (needed <= 0) { return NULL; }
	wchar_t* wide = (wchar_t*)malloc((size_t)needed * sizeof(wchar_t));
	if (wide == NULL) { return NULL; }
	if (MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, utf8, -1, wide, needed) != needed) {
		free(wide);
		return NULL;
	}
	return wide;
}

static int btrcTlsWinBufferAppend(BtrcTlsWinBuffer buf, const unsigned char* bytes, int count) {
	if (buf == NULL || count < 0 || buf->length > 16777216 - count) { return 0; }
	if (count == 0) { return 1; }
	if (buf->length + count > buf->capacity) {
		int nextCap = buf->capacity > 0 ? buf->capacity : 4096;
		while (nextCap < buf->length + count) {
			if (nextCap > 8388608) { nextCap = 16777216; break; }
			nextCap *= 2;
		}
		if (nextCap < buf->length + count) { return 0; }
		unsigned char* grown = (unsigned char*)realloc(buf->data, (size_t)nextCap);
		if (grown == NULL) { return 0; }
		buf->data = grown;
		buf->capacity = nextCap;
	}
	memcpy(buf->data + buf->length, bytes, (size_t)count);
	buf->length += count;
	return 1;
}

BtrcTlsWinBuffer btrcTlsWinReadFile(const char* path) {
	wchar_t* wide = btrcTlsWinToWide(path);
	if (wide == NULL) { return NULL; }
	HANDLE file = CreateFileW(wide, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
	free(wide);
	if (file == INVALID_HANDLE_VALUE) { return NULL; }
	if (GetFileType(file) != FILE_TYPE_DISK) {
		CloseHandle(file);
		return NULL;
	}
	LARGE_INTEGER size;
	if (!GetFileSizeEx(file, &size) || size.QuadPart <= 0LL || size.QuadPart > 16777216LL) {
		CloseHandle(file);
		return NULL;
	}
	int length = (int)size.QuadPart;
	BtrcTlsWinBuffer buf = (BtrcTlsWinBuffer)calloc(1, sizeof(*buf));
	if (buf == NULL) { CloseHandle(file); return NULL; }
	buf->data = (unsigned char*)malloc((size_t)length);
	if (buf->data == NULL) { CloseHandle(file); free(buf); return NULL; }
	buf->capacity = length;
	int at = 0;
	while (at < length) {
		DWORD want = (DWORD)(length - at > 65536 ? 65536 : length - at);
		DWORD got = 0;
		if (!ReadFile(file, buf->data + at, want, &got, NULL) || got == 0) {
			CloseHandle(file);
			btrcTlsWinBufferRelease(buf);
			return NULL;
		}
		at += (int)got;
	}
	CloseHandle(file);
	buf->length = length;
	return buf;
}

int btrcTlsWinIsDirectory(const char* path) {
	wchar_t* wide = btrcTlsWinToWide(path);
	if (wide == NULL) { return 0; }
	DWORD attr = GetFileAttributesW(wide);
	free(wide);
	return (attr != INVALID_FILE_ATTRIBUTES && (attr & FILE_ATTRIBUTE_DIRECTORY) != 0) ? 1 : 0;
}

int btrcTlsWinStatStatus(const char* path) {
	wchar_t* wide = btrcTlsWinToWide(path);
	if (wide == NULL) { return -1; }
	DWORD attr = GetFileAttributesW(wide);
	free(wide);
	if (attr != INVALID_FILE_ATTRIBUTES) { return 1; }
	DWORD err = GetLastError();
	return (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) ? 0 : -1;
}

/* Dynamically load crypt32.dll so consumers do not import crypt32 unless TLS runs. */
BtrcTlsWinBuffer btrcTlsWinSystemAnchors(void) {
	HMODULE crypt32 = LoadLibraryA("crypt32.dll");
	if (crypt32 == NULL) { return NULL; }

	typedef HCERTSTORE(WINAPI* BtrcCertOpenSystemStoreWFn)(HCRYPTPROV_LEGACY, LPCWSTR);
	typedef PCCERT_CONTEXT(WINAPI* BtrcCertEnumCertificatesInStoreFn)(HCERTSTORE, PCCERT_CONTEXT);
	typedef BOOL(WINAPI* BtrcCertCloseStoreFn)(HCERTSTORE, DWORD);

	BtrcCertOpenSystemStoreWFn openStore = NULL;
	BtrcCertEnumCertificatesInStoreFn enumCerts = NULL;
	BtrcCertCloseStoreFn closeStore = NULL;

	FARPROC pOpen = GetProcAddress(crypt32, "CertOpenSystemStoreW");
	FARPROC pEnum = GetProcAddress(crypt32, "CertEnumCertificatesInStore");
	FARPROC pClose = GetProcAddress(crypt32, "CertCloseStore");
	if (pOpen == NULL || pEnum == NULL || pClose == NULL) {
		FreeLibrary(crypt32);
		return NULL;
	}
	memcpy(&openStore, &pOpen, sizeof(openStore));
	memcpy(&enumCerts, &pEnum, sizeof(enumCerts));
	memcpy(&closeStore, &pClose, sizeof(closeStore));

	HCERTSTORE store = openStore(0, L"ROOT");
	if (store == NULL) {
		FreeLibrary(crypt32);
		return NULL;
	}

	BtrcTlsWinBuffer out = (BtrcTlsWinBuffer)calloc(1, sizeof(*out));
	if (out == NULL) {
		closeStore(store, 0);
		FreeLibrary(crypt32);
		return NULL;
	}

	PCCERT_CONTEXT ctx = NULL;
	while ((ctx = enumCerts(store, ctx)) != NULL) {
		if ((ctx->dwCertEncodingType & X509_ASN_ENCODING) == 0 || ctx->pbCertEncoded == NULL) { continue; }
		if (ctx->cbCertEncoded == 0u || ctx->cbCertEncoded > 196608u || out->certCount >= 4096) { continue; }
		unsigned char header[4];
		header[0] = (unsigned char)((ctx->cbCertEncoded >> 24) & 0xffu);
		header[1] = (unsigned char)((ctx->cbCertEncoded >> 16) & 0xffu);
		header[2] = (unsigned char)((ctx->cbCertEncoded >> 8) & 0xffu);
		header[3] = (unsigned char)(ctx->cbCertEncoded & 0xffu);
		if (!btrcTlsWinBufferAppend(out, header, 4) ||
		    !btrcTlsWinBufferAppend(out, ctx->pbCertEncoded, (int)ctx->cbCertEncoded)) {
			break;
		}
		out->certCount++;
	}
	closeStore(store, 0);
	FreeLibrary(crypt32);
	if (out->length == 0) {
		btrcTlsWinBufferRelease(out);
		return NULL;
	}
	return out;
}
