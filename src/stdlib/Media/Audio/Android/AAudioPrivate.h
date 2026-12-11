#ifndef BTRC_AAUDIO_PRIVATE_H
#define BTRC_AAUDIO_PRIVATE_H
#include "../Native/DevicePrivate.h"
#include <aaudio/AAudio.h>

#define BTRC_AAUDIO_FUNCTIONS(X)                                                                                       \
    X(aaudio_result_t, AAudio_createStreamBuilder, (AAudioStreamBuilder **))                                           \
    X(aaudio_result_t, AAudioStreamBuilder_delete, (AAudioStreamBuilder *))                                            \
    X(void, AAudioStreamBuilder_setDirection, (AAudioStreamBuilder *, aaudio_direction_t))                             \
    X(void, AAudioStreamBuilder_setDeviceId, (AAudioStreamBuilder *, int32_t))                                         \
    X(void, AAudioStreamBuilder_setFormat, (AAudioStreamBuilder *, aaudio_format_t))                                   \
    X(void, AAudioStreamBuilder_setSampleRate, (AAudioStreamBuilder *, int32_t))                                       \
    X(void, AAudioStreamBuilder_setChannelCount, (AAudioStreamBuilder *, int32_t))                                     \
    X(void, AAudioStreamBuilder_setSharingMode, (AAudioStreamBuilder *, aaudio_sharing_mode_t))                        \
    X(void, AAudioStreamBuilder_setPerformanceMode, (AAudioStreamBuilder *, aaudio_performance_mode_t))                \
    X(void, AAudioStreamBuilder_setFramesPerDataCallback, (AAudioStreamBuilder *, int32_t))                            \
    X(void, AAudioStreamBuilder_setDataCallback, (AAudioStreamBuilder *, AAudioStream_dataCallback, void *))           \
    X(void, AAudioStreamBuilder_setErrorCallback, (AAudioStreamBuilder *, AAudioStream_errorCallback, void *))         \
    X(aaudio_result_t, AAudioStreamBuilder_openStream, (AAudioStreamBuilder *, AAudioStream **))                       \
    X(aaudio_result_t, AAudioStream_close, (AAudioStream *))                                                           \
    X(aaudio_result_t, AAudioStream_requestStart, (AAudioStream *))                                                    \
    X(aaudio_result_t, AAudioStream_requestStop, (AAudioStream *))                                                     \
    X(aaudio_stream_state_t, AAudioStream_getState, (AAudioStream *))                                                  \
    X(aaudio_result_t, AAudioStream_waitForStateChange,                                                                \
      (AAudioStream *, aaudio_stream_state_t, aaudio_stream_state_t *, int64_t))                                       \
    X(int32_t, AAudioStream_getXRunCount, (AAudioStream *))                                                            \
    X(int32_t, AAudioStream_getFramesPerBurst, (AAudioStream *))                                                       \
    X(int32_t, AAudioStream_getBufferSizeInFrames, (AAudioStream *))                                                   \
    X(int32_t, AAudioStream_getSampleRate, (AAudioStream *))                                                           \
    X(int32_t, AAudioStream_getDeviceId, (AAudioStream *))                                                             \
    X(int32_t, AAudioStream_getChannelCount, (AAudioStream *))                                                         \
    X(aaudio_format_t, AAudioStream_getFormat, (AAudioStream *))                                                       \
    X(aaudio_sharing_mode_t, AAudioStream_getSharingMode, (AAudioStream *))

struct BtrcAAudio {
#define FIELD(result, name, args) result(*name) args;
    BTRC_AAUDIO_FUNCTIONS(FIELD)
#undef FIELD
};
extern struct BtrcAAudio btrcAAudio;
int btrcAAudioAvailable(void);
struct BtrcAAudioRoute {
    int id, channels, rate, burst;
};
struct BtrcAAudioRoute btrcAAudioProbe(int direction, int device);
#endif
