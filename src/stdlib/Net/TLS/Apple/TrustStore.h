#ifndef BTRC_STDLIB_TLS_APPLE_TRUST_STORE_H
#define BTRC_STDLIB_TLS_APPLE_TRUST_STORE_H

#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

typedef struct BtrcTlsAppleBufferStorage {
	unsigned char* data;
	int length;
	int capacity;
	int certCount;
} *BtrcTlsAppleBuffer;

static inline void btrcTlsAppleBufferRelease(BtrcTlsAppleBuffer buf) {
	if (buf == NULL) { return; }
	free(buf->data);
	free(buf);
}

static inline int btrcTlsAppleBufferLength(BtrcTlsAppleBuffer buf) {
	return buf != NULL ? buf->length : 0;
}

static inline const unsigned char* btrcTlsAppleBufferBytes(BtrcTlsAppleBuffer buf) {
	return (buf != NULL && buf->length > 0) ? buf->data : NULL;
}

static inline int btrcTlsAppleBufferAppend(BtrcTlsAppleBuffer buf, const unsigned char* bytes, int count) {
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

static inline int btrcTlsAppleBufferAppendDER(BtrcTlsAppleBuffer buf, const unsigned char* der, int len) {
	if (buf == NULL || der == NULL || len <= 0 || len > 196608 || buf->certCount >= 4096) { return 0; }
	unsigned char header[4];
	header[0] = (unsigned char)(((unsigned int)len >> 24) & 0xffu);
	header[1] = (unsigned char)(((unsigned int)len >> 16) & 0xffu);
	header[2] = (unsigned char)(((unsigned int)len >> 8) & 0xffu);
	header[3] = (unsigned char)((unsigned int)len & 0xffu);
	if (!btrcTlsAppleBufferAppend(buf, header, 4) || !btrcTlsAppleBufferAppend(buf, der, len)) { return 0; }
	buf->certCount++;
	return 1;
}

static inline BtrcTlsAppleBuffer btrcTlsAppleReadFile(const char* path) {
	if (path == NULL || path[0] == '\0') { return NULL; }
	int flags = O_RDONLY | O_NONBLOCK;
#ifdef O_CLOEXEC
	flags |= O_CLOEXEC;
#endif
	int fd = open(path, flags);
	if (fd < 0) { return NULL; }
#ifndef O_CLOEXEC
	(void)fcntl(fd, F_SETFD, FD_CLOEXEC);
#endif
	struct stat st;
	if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > 16777216) {
		close(fd);
		return NULL;
	}
	int length = (int)st.st_size;
	BtrcTlsAppleBuffer buf = (BtrcTlsAppleBuffer)calloc(1, sizeof(*buf));
	if (buf == NULL) { close(fd); return NULL; }
	buf->data = (unsigned char*)malloc((size_t)length);
	if (buf->data == NULL) { close(fd); free(buf); return NULL; }
	buf->capacity = length;
	int at = 0;
	while (at < length) {
		int left = length - at;
		ssize_t got = read(fd, buf->data + at, (size_t)(left > 65536 ? 65536 : left));
		if (got < (ssize_t)0 && errno == EINTR) { continue; }
		if (got <= (ssize_t)0) { close(fd); btrcTlsAppleBufferRelease(buf); return NULL; }
		at += (int)got;
	}
	unsigned char extra = 0;
	int complete = (at == length && read(fd, &extra, 1u) == (ssize_t)0);
	close(fd);
	if (!complete) { btrcTlsAppleBufferRelease(buf); return NULL; }
	buf->length = length;
	return buf;
}

static inline int btrcTlsAppleIsDirectory(const char* path) {
	if (path == NULL || path[0] == '\0') { return 0; }
	struct stat info;
	return (stat(path, &info) == 0 && S_ISDIR(info.st_mode)) ? 1 : 0;
}

static inline int btrcTlsAppleStatStatus(const char* path) {
	if (path == NULL || path[0] == '\0') { return -1; }
	struct stat info;
	if (stat(path, &info) == 0) { return 1; }
	return errno == ENOENT ? 0 : -1;
}

static inline int btrcTlsAppleHexNibble(char c) {
	if (c >= '0' && c <= '9') { return c - '0'; }
	if (c >= 'a' && c <= 'f') { return c - 'a' + 10; }
	if (c >= 'A' && c <= 'F') { return c - 'A' + 10; }
	return -1;
}

static inline unsigned char* btrcTlsAppleDecodeHex(const char* hex, int* outLen) {
	*outLen = 0;
	if (hex == NULL) { return NULL; }
	size_t n = strlen(hex);
	if (n == 0u || (n & 1u) != 0u || n > 8388608u) { return NULL; }
	unsigned char* raw = (unsigned char*)malloc(n / 2u);
	if (raw == NULL) { return NULL; }
	for (size_t i = 0u; i < n; i += 2u) {
		int hi = btrcTlsAppleHexNibble(hex[i]);
		int lo = btrcTlsAppleHexNibble(hex[i + 1u]);
		if (hi < 0 || lo < 0) { free(raw); return NULL; }
		raw[i / 2u] = (unsigned char)((hi << 4) | lo);
	}
	*outLen = (int)(n / 2u);
	return raw;
}

/* Dynamically loads Security.framework and CoreFoundation.framework via dlopen
 * so consumers incur zero framework linkage overhead unless TLS runs.
 * On macOS: enumerates system/admin/user anchor certificates.
 * On iOS: evaluates the presented chain via SecTrustEvaluateWithError and
 * extracts the verified OS anchor certificate from SecTrustCopyCertificateChain. */
static inline BtrcTlsAppleBuffer btrcTlsAppleSystemAnchors(const char* peerChainHex, const char* host, long long unixTime) {
	void* sec = dlopen("/System/Library/Frameworks/Security.framework/Security", RTLD_LAZY | RTLD_LOCAL);
	void* cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_LAZY | RTLD_LOCAL);
	if (sec == NULL || cf == NULL) { return NULL; }

	typedef long (*BtrcCFArrayGetCountFn)(const void*);
	typedef const void* (*BtrcCFArrayGetValueAtIndexFn)(const void*, long);
	typedef long (*BtrcCFDataGetLengthFn)(const void*);
	typedef const unsigned char* (*BtrcCFDataGetBytePtrFn)(const void*);
	typedef void (*BtrcCFReleaseFn)(const void*);
	typedef const void* (*BtrcSecCertCopyDataFn)(const void*);
	typedef int32_t (*BtrcSecCopyAnchorsFn)(const void**);
	typedef int32_t (*BtrcSecSettingsCopyCertsFn)(uint32_t, const void**);

	BtrcCFArrayGetCountFn arrayGetCount = NULL;
	BtrcCFArrayGetValueAtIndexFn arrayGetValue = NULL;
	BtrcCFDataGetLengthFn dataGetLength = NULL;
	BtrcCFDataGetBytePtrFn dataGetBytePtr = NULL;
	BtrcCFReleaseFn cfRelease = NULL;
	BtrcSecCertCopyDataFn certCopyData = NULL;
	BtrcSecCopyAnchorsFn copyAnchors = NULL;
	BtrcSecSettingsCopyCertsFn copySettingsCerts = NULL;

	void* symCount = dlsym(cf, "CFArrayGetCount");
	void* symValue = dlsym(cf, "CFArrayGetValueAtIndex");
	void* symDataLen = dlsym(cf, "CFDataGetLength");
	void* symDataPtr = dlsym(cf, "CFDataGetBytePtr");
	void* symRelease = dlsym(cf, "CFRelease");
	void* symCertData = dlsym(sec, "SecCertificateCopyData");
	if (symCount == NULL || symValue == NULL || symDataLen == NULL || symDataPtr == NULL || symRelease == NULL || symCertData == NULL) {
		return NULL;
	}
	memcpy(&arrayGetCount, &symCount, sizeof(arrayGetCount));
	memcpy(&arrayGetValue, &symValue, sizeof(arrayGetValue));
	memcpy(&dataGetLength, &symDataLen, sizeof(dataGetLength));
	memcpy(&dataGetBytePtr, &symDataPtr, sizeof(dataGetBytePtr));
	memcpy(&cfRelease, &symRelease, sizeof(cfRelease));
	memcpy(&certCopyData, &symCertData, sizeof(certCopyData));

	BtrcTlsAppleBuffer out = (BtrcTlsAppleBuffer)calloc(1, sizeof(*out));
	if (out == NULL) { return NULL; }

	/* macOS path: SecTrustCopyAnchorCertificates + SecTrustSettingsCopyCertificates. */
	void* symCopyAnchors = dlsym(sec, "SecTrustCopyAnchorCertificates");
	void* symCopySettings = dlsym(sec, "SecTrustSettingsCopyCertificates");
	if (symCopyAnchors != NULL) {
		memcpy(&copyAnchors, &symCopyAnchors, sizeof(copyAnchors));
		const void* anchors = NULL;
		if (copyAnchors(&anchors) == 0 && anchors != NULL) {
			long count = arrayGetCount(anchors);
			for (long i = 0; i < count; i++) {
				const void* cert = arrayGetValue(anchors, i);
				if (cert == NULL) { continue; }
				const void* der = certCopyData(cert);
				if (der == NULL) { continue; }
				long len = dataGetLength(der);
				const unsigned char* bytes = dataGetBytePtr(der);
				if (len > 0 && len <= 196608 && bytes != NULL) {
					(void)btrcTlsAppleBufferAppendDER(out, bytes, (int)len);
				}
				cfRelease(der);
			}
			cfRelease(anchors);
		}
	}
	if (symCopySettings != NULL) {
		memcpy(&copySettingsCerts, &symCopySettings, sizeof(copySettingsCerts));
		for (uint32_t domain = 0u; domain < 3u; domain++) {
			const void* certs = NULL;
			if (copySettingsCerts(domain, &certs) == 0 && certs != NULL) {
				long count = arrayGetCount(certs);
				for (long i = 0; i < count; i++) {
					const void* cert = arrayGetValue(certs, i);
					if (cert == NULL) { continue; }
					const void* der = certCopyData(cert);
					if (der == NULL) { continue; }
					long len = dataGetLength(der);
					const unsigned char* bytes = dataGetBytePtr(der);
					if (len > 0 && len <= 196608 && bytes != NULL) {
						(void)btrcTlsAppleBufferAppendDER(out, bytes, (int)len);
					}
					cfRelease(der);
				}
				cfRelease(certs);
			}
		}
	}
	if (out->length > 0) { return out; }

	/* iOS path: SecTrustCreateWithCertificates + SecTrustEvaluateWithError. */
	int rawLen = 0;
	unsigned char* raw = btrcTlsAppleDecodeHex(peerChainHex, &rawLen);
	if (raw == NULL || rawLen < 4) {
		free(raw);
		btrcTlsAppleBufferRelease(out);
		return NULL;
	}

	typedef const void* (*BtrcCFDataCreateFn)(const void*, const unsigned char*, long);
	typedef const void* (*BtrcCFArrayCreateFn)(const void*, const void**, long, const void*);
	typedef const void* (*BtrcCFStringCreateFn)(const void*, const char*, uint32_t);
	typedef const void* (*BtrcCFDateCreateFn)(const void*, double);
	typedef const void* (*BtrcSecCertCreateFn)(const void*, const void*);
	typedef const void* (*BtrcSecPolicyCreateSSLFn)(unsigned char, const void*);
	typedef int32_t (*BtrcSecTrustCreateFn)(const void*, const void*, const void**);
	typedef int32_t (*BtrcSecTrustSetDateFn)(const void*, const void*);
	typedef unsigned char (*BtrcSecTrustEvalFn)(const void*, const void**);
	typedef const void* (*BtrcSecTrustCopyChainFn)(const void*);

	BtrcCFDataCreateFn dataCreate = NULL;
	BtrcCFArrayCreateFn arrayCreate = NULL;
	BtrcCFStringCreateFn stringCreate = NULL;
	BtrcCFDateCreateFn dateCreate = NULL;
	BtrcSecCertCreateFn certCreate = NULL;
	BtrcSecPolicyCreateSSLFn policyCreateSSL = NULL;
	BtrcSecTrustCreateFn trustCreate = NULL;
	BtrcSecTrustSetDateFn trustSetDate = NULL;
	BtrcSecTrustEvalFn trustEval = NULL;
	BtrcSecTrustCopyChainFn trustCopyChain = NULL;

	void* sDataCreate = dlsym(cf, "CFDataCreate");
	void* sArrayCreate = dlsym(cf, "CFArrayCreate");
	void* sArrayCbs = dlsym(cf, "kCFTypeArrayCallBacks");
	void* sStrCreate = dlsym(cf, "CFStringCreateWithCString");
	void* sDateCreate = dlsym(cf, "CFDateCreate");
	void* sCertCreate = dlsym(sec, "SecCertificateCreateWithData");
	void* sPolicySSL = dlsym(sec, "SecPolicyCreateSSL");
	void* sTrustCreate = dlsym(sec, "SecTrustCreateWithCertificates");
	void* sTrustDate = dlsym(sec, "SecTrustSetVerifyDate");
	void* sTrustEval = dlsym(sec, "SecTrustEvaluateWithError");
	void* sTrustChain = dlsym(sec, "SecTrustCopyCertificateChain");

	if (sDataCreate && sArrayCreate && sStrCreate && sDateCreate && sCertCreate && sPolicySSL && sTrustCreate && sTrustDate && sTrustEval && sTrustChain) {
		memcpy(&dataCreate, &sDataCreate, sizeof(dataCreate));
		memcpy(&arrayCreate, &sArrayCreate, sizeof(arrayCreate));
		memcpy(&stringCreate, &sStrCreate, sizeof(stringCreate));
		memcpy(&dateCreate, &sDateCreate, sizeof(dateCreate));
		memcpy(&certCreate, &sCertCreate, sizeof(certCreate));
		memcpy(&policyCreateSSL, &sPolicySSL, sizeof(policyCreateSSL));
		memcpy(&trustCreate, &sTrustCreate, sizeof(trustCreate));
		memcpy(&trustSetDate, &sTrustDate, sizeof(trustSetDate));
		memcpy(&trustEval, &sTrustEval, sizeof(trustEval));
		memcpy(&trustCopyChain, &sTrustChain, sizeof(trustCopyChain));

		const void* items[18];
		long itemCount = 0;
		int offset = 0;
		while (offset + 4 <= rawLen && itemCount < 18) {
			uint32_t clen = ((uint32_t)raw[offset] << 24) | ((uint32_t)raw[offset + 1] << 16) |
			                ((uint32_t)raw[offset + 2] << 8) | (uint32_t)raw[offset + 3];
			offset += 4;
			if (clen == 0u || clen > 196608u || offset + (int)clen > rawLen) { break; }
			const void* cfData = dataCreate(NULL, raw + offset, (long)clen);
			offset += (int)clen;
			if (cfData == NULL) { continue; }
			const void* cert = certCreate(NULL, cfData);
			cfRelease(cfData);
			if (cert != NULL) { items[itemCount++] = cert; }
		}
		if (itemCount > 0) {
			const void* certArray = arrayCreate(NULL, items, itemCount, sArrayCbs);
			for (long i = 0; i < itemCount; i++) { cfRelease(items[i]); }
			const void* hostStr = (host != NULL && host[0] != '\0') ? stringCreate(NULL, host, 0x08000100u) : NULL;
			const void* policy = policyCreateSSL(1, hostStr);
			if (hostStr != NULL) { cfRelease(hostStr); }
			const void* trust = NULL;
			if (certArray != NULL && policy != NULL && trustCreate(certArray, policy, &trust) == 0 && trust != NULL) {
				const void* date = dateCreate(NULL, (double)unixTime - 978307200.0);
				if (date != NULL) {
					(void)trustSetDate(trust, date);
					cfRelease(date);
				}
				const void* evalErr = NULL;
				if (trustEval(trust, &evalErr)) {
					const void* chain = trustCopyChain(trust);
					if (chain != NULL) {
						long ccount = arrayGetCount(chain);
						if (ccount > 0) {
							const void* rootCert = arrayGetValue(chain, ccount - 1);
							if (rootCert != NULL) {
								const void* der = certCopyData(rootCert);
								if (der != NULL) {
									long dlen = dataGetLength(der);
									const unsigned char* dptr = dataGetBytePtr(der);
									if (dlen > 0 && dlen <= 196608 && dptr != NULL) {
										(void)btrcTlsAppleBufferAppendDER(out, dptr, (int)dlen);
									}
									cfRelease(der);
								}
							}
						}
						cfRelease(chain);
					}
				}
				if (evalErr != NULL) { cfRelease(evalErr); }
				cfRelease(trust);
			}
			if (policy != NULL) { cfRelease(policy); }
			if (certArray != NULL) { cfRelease(certArray); }
		}
	}
	free(raw);
	if (out->length == 0) {
		btrcTlsAppleBufferRelease(out);
		return NULL;
	}
	return out;
}

#endif
