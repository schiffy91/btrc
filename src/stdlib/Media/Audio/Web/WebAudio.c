#include "WebAudio.h"

#ifdef __EMSCRIPTEN__
#include <emscripten.h>

EM_JS(int, btrcWebAudioJsSampleRate, (void), {
    var Ctor = typeof AudioContext !== "undefined" ? AudioContext
        : (typeof webkitAudioContext !== "undefined" ? webkitAudioContext : null);
    if (!Ctor)
        return 48000;
    try {
        if (!window.__btrcAudioCtx)
            window.__btrcAudioCtx = new Ctor();
        var rate = Number(window.__btrcAudioCtx.sampleRate || 48000);
        return (rate >= 8000 && rate <= 768000) ? Math.round(rate) : 48000;
    } catch (e) {
        return 48000;
    }
});

EM_JS(double, btrcWebAudioJsBaseLatency, (void), {
    var Ctor = typeof AudioContext !== "undefined" ? AudioContext
        : (typeof webkitAudioContext !== "undefined" ? webkitAudioContext : null);
    if (!Ctor)
        return 128.0 / 48000.0;
    try {
        if (!window.__btrcAudioCtx)
            window.__btrcAudioCtx = new Ctor();
        var v = Number(window.__btrcAudioCtx.baseLatency || 0);
        return (v > 0 && isFinite(v)) ? v : (128.0 / (window.__btrcAudioCtx.sampleRate || 48000.0));
    } catch (e) {
        return 128.0 / 48000.0;
    }
});

EM_JS(double, btrcWebAudioJsOutputLatency, (void), {
    if (typeof window === "undefined" || !window.__btrcAudioCtx)
        return 0.0;
    var v = Number(window.__btrcAudioCtx.outputLatency || 0);
    return (v > 0 && isFinite(v)) ? v : 0.0;
});
#endif

static int g_testOverride = 0;
static double g_testBaseLatency = 0.0;
static double g_testOutputLatency = 0.0;

void btrcWebAudioTestSetLatency(double baseSeconds, double outputSeconds) {
    g_testOverride = 1;
    g_testBaseLatency = baseSeconds > 0.0 ? baseSeconds : 0.0;
    g_testOutputLatency = outputSeconds > 0.0 ? outputSeconds : 0.0;
}

void btrcWebAudioTestResetLatency(void) {
    g_testOverride = 0;
    g_testBaseLatency = 0.0;
    g_testOutputLatency = 0.0;
}

int btrcWebAudioSampleRate(void) {
#ifdef __EMSCRIPTEN__
    return btrcWebAudioJsSampleRate();
#else
    return 48000;
#endif
}

double btrcWebAudioBaseLatencySeconds(void) {
    if (g_testOverride)
        return g_testBaseLatency;
#ifdef __EMSCRIPTEN__
    return btrcWebAudioJsBaseLatency();
#else
    return 128.0 / 48000.0;
#endif
}

double btrcWebAudioOutputLatencySeconds(void) {
    if (g_testOverride)
        return g_testOutputLatency;
#ifdef __EMSCRIPTEN__
    return btrcWebAudioJsOutputLatency();
#else
    return 0.0;
#endif
}
