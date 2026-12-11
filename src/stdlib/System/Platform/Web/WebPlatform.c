#include "WebPlatform.h"

#include <stdlib.h>
#include <string.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>

EM_JS(int, btrcJsPlatformIsApple, (void), {
	if (typeof navigator === "undefined") return 0;
	var p = String(navigator.platform || "");
	var ua = String(navigator.userAgent || "");
	return (/Mac|iPhone|iPad|iPod/i.test(p) || /Macintosh|iPhone|iPad|iPod/i.test(ua)) ? 1 : 0;
});

EM_JS(int, btrcJsPlatformCpuCount, (void), {
	if (typeof navigator !== "undefined" && typeof navigator.hardwareConcurrency === "number" && navigator.hardwareConcurrency > 0) {
		return navigator.hardwareConcurrency | 0;
	}
	return 1;
});

static char gWebPlatformLang[64] = "en";

EM_JS(void, btrcJsPlatformReadLanguage, (char* buf, int cap), {
	var lang = "en";
	if (typeof navigator !== "undefined") {
		if (navigator.languages && navigator.languages.length > 0 && navigator.languages[0]) {
			lang = String(navigator.languages[0]);
		} else if (navigator.language) {
			lang = String(navigator.language);
		}
	}
	if (typeof stringToUTF8 === "function") {
		stringToUTF8(lang, buf, cap);
	}
});
#endif

bool btrcWebPlatformIsAppleUserAgent(void) {
#ifdef __EMSCRIPTEN__
	return btrcJsPlatformIsApple() != 0;
#else
	const char* override = getenv("BTRC_WEB_APPLE_UA");
	if (override != NULL && (strcmp(override, "1") == 0 || strcmp(override, "true") == 0)) {
		return true;
	}
	return false;
#endif
}

int btrcWebPlatformCpuCount(void) {
#ifdef __EMSCRIPTEN__
	int n = btrcJsPlatformCpuCount();
	return n > 0 ? n : 1;
#else
	return 1;
#endif
}

const char* btrcWebPlatformPreferredLanguage(void) {
#ifdef __EMSCRIPTEN__
	btrcJsPlatformReadLanguage(gWebPlatformLang, (int)sizeof(gWebPlatformLang));
	return gWebPlatformLang[0] != '\0' ? gWebPlatformLang : "en";
#else
	const char* lang = getenv("LANG");
	return (lang != NULL && lang[0] != '\0') ? lang : "en";
#endif
}
