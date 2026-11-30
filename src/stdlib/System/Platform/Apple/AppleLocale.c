#include "AppleLocale.h"

#include <CoreFoundation/CoreFoundation.h>
#include <string.h>

size_t btrcApplePreferredLanguages(char *buf, size_t cap) {
	if (buf == NULL || cap == 0u) { return 0u; }
	buf[0] = '\0';
	CFArrayRef langs = CFLocaleCopyPreferredLanguages();
	if (langs == NULL) { return 0u; }
	CFIndex count = CFArrayGetCount(langs);
	size_t used = 0u;
	for (CFIndex i = 0; i < count; i++) {
		CFStringRef item = (CFStringRef)CFArrayGetValueAtIndex(langs, i);
		if (item == NULL) { continue; }
		char tag[128];
		if (!CFStringGetCString(item, tag, (CFIndex)sizeof(tag), kCFStringEncodingUTF8)) {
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
	CFRelease(langs);
	return used;
}
