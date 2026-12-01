#ifndef BTRC_SYSTEM_PLATFORM_APPLE_LOCALE_H
#define BTRC_SYSTEM_PLATFORM_APPLE_LOCALE_H

#include <dlfcn.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* Writes newline-separated UTF-8 preferred language tags into buf; returns bytes written. */
static inline size_t btrcApplePreferredLanguages(char *buf, size_t cap) {
	if (buf == NULL || cap == 0u) { return 0u; }
	buf[0] = '\0';
	void *cf = dlopen("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", RTLD_LAZY | RTLD_LOCAL);
	if (cf == NULL) { return 0u; }

	typedef const void *(*BtrcCFCopyPreferredLanguagesFn)(void);
	typedef long (*BtrcCFArrayGetCountFn)(const void *);
	typedef const void *(*BtrcCFArrayGetValueAtIndexFn)(const void *, long);
	typedef unsigned char (*BtrcCFStringGetCStringFn)(const void *, char *, long, uint32_t);
	typedef void (*BtrcCFReleaseFn)(const void *);

	BtrcCFCopyPreferredLanguagesFn copyPreferred = NULL;
	BtrcCFArrayGetCountFn arrayGetCount = NULL;
	BtrcCFArrayGetValueAtIndexFn arrayGetValue = NULL;
	BtrcCFStringGetCStringFn stringGetCString = NULL;
	BtrcCFReleaseFn cfRelease = NULL;

	void *symCopy = dlsym(cf, "CFLocaleCopyPreferredLanguages");
	void *symCount = dlsym(cf, "CFArrayGetCount");
	void *symValue = dlsym(cf, "CFArrayGetValueAtIndex");
	void *symCString = dlsym(cf, "CFStringGetCString");
	void *symRelease = dlsym(cf, "CFRelease");
	if (symCopy == NULL || symCount == NULL || symValue == NULL || symCString == NULL || symRelease == NULL) {
		return 0u;
	}
	memcpy(&copyPreferred, &symCopy, sizeof(copyPreferred));
	memcpy(&arrayGetCount, &symCount, sizeof(arrayGetCount));
	memcpy(&arrayGetValue, &symValue, sizeof(arrayGetValue));
	memcpy(&stringGetCString, &symCString, sizeof(stringGetCString));
	memcpy(&cfRelease, &symRelease, sizeof(cfRelease));

	const void *langs = copyPreferred();
	if (langs == NULL) { return 0u; }
	long count = arrayGetCount(langs);
	size_t used = 0u;
	for (long i = 0; i < count; i++) {
		const void *item = arrayGetValue(langs, i);
		if (item == NULL) { continue; }
		char tag[128];
		if (!stringGetCString(item, tag, (long)sizeof(tag), 0x08000100u)) {
			continue;
		}
		size_t tlen = strlen(tag);
		if (tlen == 0u) { continue; }
		size_t need = tlen + (used > 0u ? 1u : 0u);
		if (used + need + 1u > cap) { break; }
		if (used > 0u) { buf[used++] = '\n'; }
		memcpy(buf + used, tag, tlen);
		used += tlen;
		buf[used] = '\0';
	}
	cfRelease(langs);
	return used;
}

#endif
