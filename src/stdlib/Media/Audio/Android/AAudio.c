#define _POSIX_C_SOURCE 200809L
#include "AAudioPrivate.h"
#include <android/api-level.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <time.h>

struct BtrcAAudio btrcAAudio;
static pthread_once_t loadOnce = PTHREAD_ONCE_INIT;
static int available = AudioUnavailable;
static void loadAAudio(void) {
    if (android_get_device_api_level() < 26) {
        available = -26;
        return;
    }
    void *library = dlopen("libaaudio.so", RTLD_LOCAL | RTLD_NOW);
    if (!library)
        return;
    struct BtrcAAudio loaded;
#define RESOLVE(result, name, args)                                                                                    \
    {                                                                                                                  \
        void *entry = dlsym(library, #name);                                                                           \
        if (!entry) {                                                                                                  \
            dlclose(library);                                                                                          \
            return;                                                                                                    \
        }                                                                                                              \
        _Static_assert(sizeof(entry) == sizeof(loaded.name), "Android function pointer representation");               \
        memcpy(&loaded.name, &entry, sizeof(entry));                                                                   \
    }
    BTRC_AAUDIO_FUNCTIONS(RESOLVE)
#undef RESOLVE
    btrcAAudio = loaded;
    available = AudioOK;
}
int btrcAAudioAvailable(void) {
    pthread_once(&loadOnce, loadAAudio);
    return available;
}
static int audioStatus(aaudio_result_t status) {
    switch (status) {
    case AAUDIO_OK:
        return AudioOK;
    case AAUDIO_ERROR_DISCONNECTED:
        return AudioMissing;
    case AAUDIO_ERROR_INVALID_FORMAT:
    case AAUDIO_ERROR_INVALID_RATE:
    case AAUDIO_ERROR_OUT_OF_RANGE:
        return AudioFormat;
    case AAUDIO_ERROR_NO_MEMORY:
        return AudioFailed;
    case AAUDIO_ERROR_TIMEOUT:
        return AudioBusy;
    case AAUDIO_ERROR_ILLEGAL_ARGUMENT:
        return AudioInvalid;
    default:
        return AudioUnavailable;
    }
}
static struct BtrcAAudioRoute probeIdleRoute(int direction, int id) {
    struct BtrcAAudioRoute route = {0};
    struct {
        aaudio_performance_mode_t performance;
        int setI16;
    } attempts[3] = {
        {AAUDIO_PERFORMANCE_MODE_LOW_LATENCY, 0},
        {AAUDIO_PERFORMANCE_MODE_NONE, 0},
        {AAUDIO_PERFORMANCE_MODE_NONE, 1},
    };
    for (size_t i = 0; i < sizeof(attempts) / sizeof(*attempts); i++) {
        AAudioStreamBuilder *builder = NULL;
        if (btrcAAudio.AAudio_createStreamBuilder(&builder) != AAUDIO_OK)
            return route;
        btrcAAudio.AAudioStreamBuilder_setDirection(builder, direction);
        btrcAAudio.AAudioStreamBuilder_setDeviceId(builder, id);
        btrcAAudio.AAudioStreamBuilder_setPerformanceMode(builder, attempts[i].performance);
        if (attempts[i].setI16)
            btrcAAudio.AAudioStreamBuilder_setFormat(builder, AAUDIO_FORMAT_PCM_I16);
        AAudioStream *stream = NULL;
        aaudio_result_t status = btrcAAudio.AAudioStreamBuilder_openStream(builder, &stream);
        btrcAAudio.AAudioStreamBuilder_delete(builder);
        if (status == AAUDIO_OK) {
            route.id = btrcAAudio.AAudioStream_getDeviceId(stream);
            route.channels = btrcAAudio.AAudioStream_getChannelCount(stream);
            route.rate = btrcAAudio.AAudioStream_getSampleRate(stream);
            route.burst = btrcAAudio.AAudioStream_getFramesPerBurst(stream);
            btrcAAudio.AAudioStream_close(stream);
            return route;
        }
    }
    return route;
}

/* A discovery open can displace an exclusive owner. Keep the last measured
   capabilities while this process owns a stream. AudioManager still supplies
   a fresh list of attached device IDs on every inventory. */
static pthread_mutex_t probeLock = PTHREAD_MUTEX_INITIALIZER;
static unsigned streams;
static struct RouteObservation {
    int direction, id;
    struct BtrcAAudioRoute route;
} observations[514];
static size_t observationCount;
struct BtrcAAudioRoute btrcAAudioProbe(int direction, int id) {
    pthread_mutex_lock(&probeLock);
    size_t slot = 0;
    while (slot < observationCount && (observations[slot].direction != direction || observations[slot].id != id))
        slot++;
    struct BtrcAAudioRoute route = {0};
    if (streams) {
        if (slot < observationCount)
            route = observations[slot].route;
    } else {
        route = probeIdleRoute(direction, id);
        if (slot < sizeof(observations) / sizeof(*observations)) {
            observations[slot] = (struct RouteObservation){direction, id, route};
            if (slot == observationCount)
                observationCount++;
        }
    }
    pthread_mutex_unlock(&probeLock);
    return route;
}

struct BtrcPlatformAudio {
    AAudioStream *input, *output;
    float *ring, *selected, *outputScratch, *inputPrev, *outputPrev, *outputCurr, *outputMix;
    uint64_t *positions;
    unsigned capacity;
    atomic_uint read, write;
    uint64_t inputFrame, outputFrame, expectedInput;
    int inputXRuns, outputXRuns;
    int inputStarted, outputStarted, first;
    int inputI16, outputI16;
    int inputRate, outputRate;
    int inputChannels, outputChannels;
    double inputPhase, outputPhase;
    int outputHaveCurr, outputChunkFrames, outputChunkPos;
};
static uint64_t nanos(void) {
    struct timespec clock;
    clock_gettime(CLOCK_MONOTONIC, &clock);
    return (uint64_t)clock.tv_sec * 1000000000 + (uint64_t)clock.tv_nsec;
}
static void disconnected(AAudioStream *source, void *context, aaudio_result_t error) {
    (void)source;
    BtrcAudioSession stream = context;
    atomic_store_explicit(&stream->fault, audioStatus(error), memory_order_release);
}
static float readInputSample(const void *audio, int isI16, int hwChannels, unsigned frame, unsigned ch) {
    if ((int)ch >= hwChannels)
        return 0.0f;
    size_t index = (size_t)frame * (unsigned)hwChannels + ch;
    if (isI16)
        return (float)((const int16_t *)audio)[index] * (1.0f / 32768.0f);
    return ((const float *)audio)[index];
}
static void writeOutputFrame(void *audio, int isI16, int hwChannels, unsigned frame, const float *src,
                             int srcChannels) {
    size_t base = (size_t)frame * (unsigned)hwChannels;
    for (int c = 0; c < hwChannels; c++) {
        float sample = c < srcChannels ? src[c] : 0.0f;
        if (isI16) {
            if (sample > 1.0f)
                sample = 1.0f;
            else if (sample < -1.0f)
                sample = -1.0f;
            else if (!(sample == sample))
                sample = 0.0f;
            int32_t scaled = (int32_t)(sample * 32767.0f);
            if (scaled > INT16_MAX)
                scaled = INT16_MAX;
            else if (scaled < INT16_MIN)
                scaled = INT16_MIN;
            ((int16_t *)audio)[base + (unsigned)c] = (int16_t)scaled;
        } else {
            ((float *)audio)[base + (unsigned)c] = sample;
        }
    }
}
static aaudio_data_callback_result_t receive(AAudioStream *source, void *context, void *audio, int32_t frames) {
    (void)source;
    BtrcAudioSession stream = context;
    if (frames <= 0)
        return AAUDIO_CALLBACK_RESULT_CONTINUE;
    if (atomic_load_explicit(&stream->fault, memory_order_acquire))
        return AAUDIO_CALLBACK_RESULT_STOP;
    struct BtrcPlatformAudio *p = stream->platform;
    unsigned write = atomic_load_explicit(&p->write, memory_order_relaxed);
    unsigned read = atomic_load_explicit(&p->read, memory_order_acquire);
    unsigned room = p->capacity - (write - read);
    if (p->inputRate == stream->rate) {
        unsigned take = (unsigned)frames < room ? (unsigned)frames : room;
        for (unsigned i = 0; i < take; i++) {
            unsigned slot = (write + i) % p->capacity;
            float *dst = p->ring + (size_t)slot * (unsigned)stream->inputs;
            if (!p->inputI16 && p->inputChannels == stream->inputs) {
                memcpy(dst, (const float *)audio + (size_t)i * (unsigned)stream->inputs,
                       (unsigned)stream->inputs * sizeof(float));
            } else {
                for (unsigned c = 0; c < (unsigned)stream->inputs; c++)
                    dst[c] = readInputSample(audio, p->inputI16, p->inputChannels, i, c);
            }
            p->positions[slot] = p->inputFrame + i;
        }
        p->inputFrame += (unsigned)frames;
        atomic_store_explicit(&p->write, write + take, memory_order_release);
        return AAUDIO_CALLBACK_RESULT_CONTINUE;
    }
    double step = (double)p->inputRate / (double)stream->rate;
    unsigned produced = 0;
    while (p->inputPhase <= (double)(frames - 1)) {
        if (produced < room) {
            unsigned slot = (write + produced) % p->capacity;
            float *dst = p->ring + (size_t)slot * (unsigned)stream->inputs;
            if (p->inputPhase < 0.0) {
                float frac = (float)(p->inputPhase + 1.0);
                for (unsigned c = 0; c < (unsigned)stream->inputs; c++) {
                    float s0 = p->inputPrev[c];
                    float s1 = readInputSample(audio, p->inputI16, p->inputChannels, 0u, c);
                    dst[c] = s0 + (s1 - s0) * frac;
                }
            } else {
                unsigned idx = (unsigned)p->inputPhase;
                float frac = (float)(p->inputPhase - (double)idx);
                unsigned next = idx + 1u < (unsigned)frames ? idx + 1u : (unsigned)frames - 1u;
                for (unsigned c = 0; c < (unsigned)stream->inputs; c++) {
                    float s0 = readInputSample(audio, p->inputI16, p->inputChannels, idx, c);
                    float s1 = readInputSample(audio, p->inputI16, p->inputChannels, next, c);
                    dst[c] = s0 + (s1 - s0) * frac;
                }
            }
            p->positions[slot] = p->inputFrame;
            produced++;
        }
        p->inputFrame++;
        p->inputPhase += step;
    }
    for (unsigned c = 0; c < (unsigned)stream->inputs; c++)
        p->inputPrev[c] = readInputSample(audio, p->inputI16, p->inputChannels, (unsigned)(frames - 1), c);
    p->inputPhase -= (double)frames;
    atomic_store_explicit(&p->write, write + produced, memory_order_release);
    return AAUDIO_CALLBACK_RESULT_CONTINUE;
}
static void renderClientBlock(BtrcAudioSession stream, struct BtrcPlatformAudio *p, float *outBuf, int part,
                              uint64_t host, unsigned flags) {
    uint64_t position = 0;
    if (stream->inputs) {
        unsigned read = atomic_load_explicit(&p->read, memory_order_relaxed);
        unsigned write = atomic_load_explicit(&p->write, memory_order_acquire);
        unsigned take = write - read < (unsigned)part ? write - read : (unsigned)part;
        position = take ? p->positions[read % p->capacity] : p->expectedInput;
        if (position != p->expectedInput || take != (unsigned)part || p->first)
            flags |= AudioInputGap;
        for (unsigned i = 0; i < take; i++) {
            unsigned slot = (read + i) % p->capacity;
            if (p->positions[slot] != position + i)
                flags |= AudioInputGap;
            memcpy(p->selected + (size_t)i * (unsigned)stream->inputs,
                   p->ring + (size_t)slot * (unsigned)stream->inputs, (unsigned)stream->inputs * sizeof(float));
        }
        p->expectedInput = take ? p->positions[(read + take - 1) % p->capacity] + 1 : position;
        if (take < (unsigned)part)
            memset(p->selected + (size_t)take * (unsigned)stream->inputs, 0,
                   (size_t)((unsigned)part - take) * (unsigned)stream->inputs * sizeof(float));
        atomic_store_explicit(&p->read, read + take, memory_order_release);
    }
    BtrcAudioPeriod period = {p->selected, outBuf, part, stream->inputs, stream->outputs, flags, position,
                              p->outputFrame, host};
    btrcAudioRender(stream, &period);
    p->outputFrame += (unsigned)part;
    p->first = 0;
}
static aaudio_data_callback_result_t render(AAudioStream *source, void *context, void *audio, int32_t frames) {
    BtrcAudioSession stream = context;
    struct BtrcPlatformAudio *p = stream->platform;
    if (frames <= 0)
        return AAUDIO_CALLBACK_RESULT_CONTINUE;
    if (atomic_load_explicit(&stream->fault, memory_order_acquire)) {
        memset(audio, 0,
               (size_t)frames * (unsigned)p->outputChannels * (p->outputI16 ? sizeof(int16_t) : sizeof(float)));
        return AAUDIO_CALLBACK_RESULT_STOP;
    }
    uint64_t host = nanos();
    unsigned flags = p->first ? AudioOutputGap : 0;
    int xruns = btrcAAudio.AAudioStream_getXRunCount(source);
    if (xruns >= 0 && xruns != p->outputXRuns) {
        flags |= AudioOutputGap;
        p->outputXRuns = xruns;
    }
    if (p->input) {
        xruns = btrcAAudio.AAudioStream_getXRunCount(p->input);
        if (xruns >= 0 && xruns != p->inputXRuns) {
            flags |= AudioInputGap;
            p->inputXRuns = xruns;
        }
    }
    if (p->outputRate == stream->rate) {
        for (int offset = 0; offset < frames; offset += stream->frames) {
            int part = frames - offset < stream->frames ? frames - offset : stream->frames;
            int direct = !p->outputI16 && p->outputChannels == stream->outputs;
            float *outBuf = direct ? (float *)audio + (size_t)offset * (unsigned)stream->outputs : p->outputScratch;
            uint64_t blockHost = host + (uint64_t)(unsigned)offset * 1000000000 / (unsigned)stream->rate;
            renderClientBlock(stream, p, outBuf, part, blockHost, flags);
            if (!direct) {
                for (int i = 0; i < part; i++)
                    writeOutputFrame(audio, p->outputI16, p->outputChannels, (unsigned)(offset + i),
                                     outBuf + (size_t)i * (unsigned)stream->outputs, stream->outputs);
            }
            flags = 0;
        }
        return AAUDIO_CALLBACK_RESULT_CONTINUE;
    }
    double step = (double)stream->rate / (double)p->outputRate;
    size_t outFrameBytes = (unsigned)stream->outputs * sizeof(float);
    for (int f = 0; f < frames; f++) {
        uint64_t frameHost = host + (uint64_t)(unsigned)f * 1000000000 / (unsigned)p->outputRate;
        while (!p->outputHaveCurr || p->outputPhase >= 1.0) {
            if (p->outputChunkPos >= p->outputChunkFrames) {
                renderClientBlock(stream, p, p->outputScratch, stream->frames, frameHost, flags);
                flags = 0;
                p->outputChunkFrames = stream->frames;
                p->outputChunkPos = 0;
            }
            if (p->outputHaveCurr)
                memcpy(p->outputPrev, p->outputCurr, outFrameBytes);
            else
                memset(p->outputPrev, 0, outFrameBytes);
            memcpy(p->outputCurr, p->outputScratch + (size_t)p->outputChunkPos * (unsigned)stream->outputs,
                   outFrameBytes);
            p->outputChunkPos++;
            if (p->outputHaveCurr)
                p->outputPhase -= 1.0;
            else
                p->outputHaveCurr = 1;
        }
        float frac = (float)p->outputPhase;
        for (int c = 0; c < stream->outputs; c++)
            p->outputMix[c] = p->outputPrev[c] + (p->outputCurr[c] - p->outputPrev[c]) * frac;
        writeOutputFrame(audio, p->outputI16, p->outputChannels, (unsigned)f, p->outputMix, stream->outputs);
        p->outputPhase += step;
    }
    return AAUDIO_CALLBACK_RESULT_CONTINUE;
}
static int tryOpenStream(BtrcAudioSession stream, int32_t id, int input, int exclusive, aaudio_format_t format,
                         aaudio_performance_mode_t performance, int framesPerCallback, int specifyRate,
                         int specifyChannels, AAudioStream **opened, int *isI16, int *actualRateOut,
                         int *actualChannelsOut) {
    AAudioStreamBuilder *builder = NULL;
    aaudio_result_t status = btrcAAudio.AAudio_createStreamBuilder(&builder);
    if (status != AAUDIO_OK)
        return audioStatus(status);
    int channels = input ? stream->inputs : stream->outputs;
    btrcAAudio.AAudioStreamBuilder_setDirection(builder, input ? AAUDIO_DIRECTION_INPUT : AAUDIO_DIRECTION_OUTPUT);
    btrcAAudio.AAudioStreamBuilder_setDeviceId(builder, id);
    btrcAAudio.AAudioStreamBuilder_setFormat(builder, format);
    if (specifyRate)
        btrcAAudio.AAudioStreamBuilder_setSampleRate(builder, stream->rate);
    if (specifyChannels)
        btrcAAudio.AAudioStreamBuilder_setChannelCount(builder, channels);
    btrcAAudio.AAudioStreamBuilder_setSharingMode(builder, exclusive ? AAUDIO_SHARING_MODE_EXCLUSIVE
                                                                     : AAUDIO_SHARING_MODE_SHARED);
    btrcAAudio.AAudioStreamBuilder_setPerformanceMode(builder, performance);
    if (framesPerCallback > 0)
        btrcAAudio.AAudioStreamBuilder_setFramesPerDataCallback(builder, framesPerCallback);
    btrcAAudio.AAudioStreamBuilder_setDataCallback(builder, input ? receive : render, stream);
    btrcAAudio.AAudioStreamBuilder_setErrorCallback(builder, disconnected, stream);
    AAudioStream *candidate = NULL;
    status = btrcAAudio.AAudioStreamBuilder_openStream(builder, &candidate);
    btrcAAudio.AAudioStreamBuilder_delete(builder);
    if (status != AAUDIO_OK)
        return audioStatus(status);
    int actual = btrcAAudio.AAudioStream_getDeviceId(candidate);
    if (actual != (int)id) {
        btrcAAudio.AAudioStream_close(candidate);
        return actual == AAUDIO_UNSPECIFIED ? AudioUnavailable : AudioStale;
    }
    aaudio_format_t actualFormat = btrcAAudio.AAudioStream_getFormat(candidate);
    int actualRate = btrcAAudio.AAudioStream_getSampleRate(candidate);
    int actualChannels = btrcAAudio.AAudioStream_getChannelCount(candidate);
    if ((actualFormat != AAUDIO_FORMAT_PCM_FLOAT && actualFormat != AAUDIO_FORMAT_PCM_I16) || actualRate < 8000 ||
        actualRate > 768000 || actualChannels < 1 || actualChannels > 256) {
        btrcAAudio.AAudioStream_close(candidate);
        return AudioFormat;
    }
    if ((exclusive || specifyRate) && actualRate != stream->rate) {
        btrcAAudio.AAudioStream_close(candidate);
        return AudioFormat;
    }
    if ((exclusive || specifyChannels) && actualChannels != channels) {
        btrcAAudio.AAudioStream_close(candidate);
        return AudioFormat;
    }
    if (exclusive && btrcAAudio.AAudioStream_getSharingMode(candidate) != AAUDIO_SHARING_MODE_EXCLUSIVE) {
        btrcAAudio.AAudioStream_close(candidate);
        return AudioBusy;
    }
    *opened = candidate;
    *isI16 = actualFormat == AAUDIO_FORMAT_PCM_I16;
    *actualRateOut = actualRate;
    *actualChannelsOut = actualChannels;
    return AudioOK;
}
static int openStream(BtrcAudioSession stream, const char *device, int input, int exclusive, AAudioStream **opened,
                      int *isI16, int *actualRate, int *actualChannels) {
    const char *prefix = "aaudio:";
    if (strncmp(device, prefix, strlen(prefix)))
        return AudioMissing;
    errno = 0;
    char *end = NULL;
    long id = strtol(device + strlen(prefix), &end, 10);
    if (errno || *end || id <= 0 || id > INT32_MAX)
        return AudioMissing;
    /* Prefer low-latency float PCM at the requested callback period, rate and
       channel count. Legacy Android HALs (such as API 29 emulators) may only
       accept 16-bit PCM, may reject framesPerDataCallback larger than half the
       HAL buffer, or may open shared streams only at their native HAL rate or
       channel count; shared-mode fallbacks convert in the realtime callback. */
    struct {
        aaudio_format_t format;
        aaudio_performance_mode_t performance;
        int frames;
        int specifyRate;
        int specifyChannels;
    } attempts[10] = {
        {AAUDIO_FORMAT_PCM_FLOAT, AAUDIO_PERFORMANCE_MODE_LOW_LATENCY, stream->frames, 1, 1},
        {AAUDIO_FORMAT_PCM_I16, AAUDIO_PERFORMANCE_MODE_LOW_LATENCY, stream->frames, 1, 1},
        {AAUDIO_FORMAT_PCM_FLOAT, AAUDIO_PERFORMANCE_MODE_LOW_LATENCY, 0, 1, 1},
        {AAUDIO_FORMAT_PCM_I16, AAUDIO_PERFORMANCE_MODE_LOW_LATENCY, 0, 1, 1},
        {AAUDIO_FORMAT_PCM_FLOAT, AAUDIO_PERFORMANCE_MODE_NONE, 0, 1, 1},
        {AAUDIO_FORMAT_PCM_I16, AAUDIO_PERFORMANCE_MODE_NONE, 0, 1, 1},
        {AAUDIO_FORMAT_PCM_FLOAT, AAUDIO_PERFORMANCE_MODE_NONE, 0, 0, 1},
        {AAUDIO_FORMAT_PCM_I16, AAUDIO_PERFORMANCE_MODE_NONE, 0, 0, 1},
        {AAUDIO_FORMAT_PCM_FLOAT, AAUDIO_PERFORMANCE_MODE_NONE, 0, 0, 0},
        {AAUDIO_FORMAT_PCM_I16, AAUDIO_PERFORMANCE_MODE_NONE, 0, 0, 0},
    };
    size_t count = exclusive ? 2u : 10u;
    int status = AudioFormat;
    for (size_t i = 0; i < count; i++) {
        status = tryOpenStream(stream, (int32_t)id, input, exclusive, attempts[i].format, attempts[i].performance,
                               attempts[i].frames, attempts[i].specifyRate, attempts[i].specifyChannels, opened,
                               isI16, actualRate, actualChannels);
        if (status != AudioFormat)
            return status;
    }
    return status;
}
int btrcAudioAndroidCanRecord(void);
int btrcPlatformAudioOpen(BtrcAudioSession stream, const char *inputId, const char *outputId, int exclusive) {
    int status = btrcAAudioAvailable();
    if (status)
        return status;
    if (stream->inputs && !btrcAudioAndroidCanRecord())
        return AudioDenied;
    struct BtrcPlatformAudio *p = stream->platform = calloc(1, sizeof(*p));
    if (!p)
        return AudioFailed;
    pthread_mutex_lock(&probeLock);
    streams++;
    pthread_mutex_unlock(&probeLock);
    p->first = 1;
    p->capacity = 1;
    while (p->capacity < 8u * (unsigned)stream->frames)
        p->capacity *= 2;
    atomic_init(&p->read, 0);
    atomic_init(&p->write, 0);
    p->outputScratch = calloc((size_t)stream->frames * (unsigned)stream->outputs, sizeof(float));
    p->outputPrev = calloc((unsigned)stream->outputs, sizeof(float));
    p->outputCurr = calloc((unsigned)stream->outputs, sizeof(float));
    p->outputMix = calloc((unsigned)stream->outputs, sizeof(float));
    if (!p->outputScratch || !p->outputPrev || !p->outputCurr || !p->outputMix)
        return AudioFailed;
    if (stream->inputs) {
        p->ring = calloc((size_t)p->capacity * (unsigned)stream->inputs, sizeof(float));
        p->positions = calloc(p->capacity, sizeof(*p->positions));
        p->selected = calloc((size_t)stream->frames * (unsigned)stream->inputs, sizeof(float));
        p->inputPrev = calloc((unsigned)stream->inputs, sizeof(float));
        if (!p->ring || !p->positions || !p->selected || !p->inputPrev)
            return AudioFailed;
        status = openStream(stream, inputId, 1, exclusive, &p->input, &p->inputI16, &p->inputRate, &p->inputChannels);
        if (!status && p->input) {
            int32_t buf = btrcAAudio.AAudioStream_getBufferSizeInFrames(p->input);
            int32_t burst = btrcAAudio.AAudioStream_getFramesPerBurst(p->input);
            if (buf > stream->frames)
                stream->inputLatencyFrames = (int)(buf - stream->frames);
            else if (burst > 0)
                stream->inputLatencyFrames = (int)burst;
        }
    }
    if (!status) {
        status = openStream(stream, outputId, 0, exclusive, &p->output, &p->outputI16, &p->outputRate,
                            &p->outputChannels);
        if (!status && p->output) {
            int32_t buf = btrcAAudio.AAudioStream_getBufferSizeInFrames(p->output);
            int32_t burst = btrcAAudio.AAudioStream_getFramesPerBurst(p->output);
            if (buf > stream->frames)
                stream->outputLatencyFrames = (int)(buf - stream->frames);
            else if (burst > 0)
                stream->outputLatencyFrames = (int)burst;
        }
    }
    return status;
}
int btrcPlatformAudioStart(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    int status = atomic_load(&stream->fault);
    if (status)
        return status;
    if (p->input && !p->inputStarted) {
        status = audioStatus(btrcAAudio.AAudioStream_requestStart(p->input));
        if (status)
            return status;
        p->inputStarted = 1;
    }
    status = audioStatus(btrcAAudio.AAudioStream_requestStart(p->output));
    if (!status)
        p->outputStarted = 1;
    return status;
}
static int stopStream(AAudioStream *stream, int *started) {
    if (!stream || !*started)
        return AudioOK;
    aaudio_result_t request = btrcAAudio.AAudioStream_requestStop(stream);
    if (request != AAUDIO_OK && request != AAUDIO_ERROR_DISCONNECTED && request != AAUDIO_ERROR_INVALID_STATE)
        return AudioIndeterminate;
    uint64_t end = nanos() + 5000000000ULL;
    for (;;) {
        aaudio_stream_state_t state = btrcAAudio.AAudioStream_getState(stream);
        if (state == AAUDIO_STREAM_STATE_STOPPED || state == AAUDIO_STREAM_STATE_DISCONNECTED ||
            state == AAUDIO_STREAM_STATE_CLOSED) {
            *started = 0;
            return AudioOK;
        }
        uint64_t now = nanos();
        if (now >= end)
            return AudioIndeterminate;
        aaudio_stream_state_t next = state;
        aaudio_result_t status = btrcAAudio.AAudioStream_waitForStateChange(stream, state, &next, (int64_t)(end - now));
        if (status != AAUDIO_OK && status != AAUDIO_ERROR_DISCONNECTED)
            return AudioIndeterminate;
    }
}
int btrcPlatformAudioStop(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (!p)
        return AudioOK;
    int output = stopStream(p->output, &p->outputStarted);
    int input = stopStream(p->input, &p->inputStarted);
    return output ? output : input;
}
int btrcPlatformAudioClose(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (!p)
        return AudioOK;
    if (btrcPlatformAudioStop(stream))
        return AudioIndeterminate;
    /* AAudio_close also synchronizes with the SDK's error callbacks. */
    int output = p->output ? btrcAAudio.AAudioStream_close(p->output) : AAUDIO_OK;
    int input = p->input ? btrcAAudio.AAudioStream_close(p->input) : AAUDIO_OK;
    if (output != AAUDIO_OK || input != AAUDIO_OK)
        return AudioIndeterminate;
    free(p->ring);
    free(p->positions);
    free(p->selected);
    free(p->inputPrev);
    free(p->outputScratch);
    free(p->outputPrev);
    free(p->outputCurr);
    free(p->outputMix);
    free(p);
    pthread_mutex_lock(&probeLock);
    streams--;
    pthread_mutex_unlock(&probeLock);
    return AudioOK;
}
