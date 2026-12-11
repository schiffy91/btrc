#ifndef BTRC_NATIVE_AUDIO_DEVICE_PRIVATE_H
#define BTRC_NATIVE_AUDIO_DEVICE_PRIVATE_H
#include "Device.h"
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum BtrcAudioStatus {
    AudioOK,
    AudioInvalid,
    AudioStale,
    AudioMissing,
    AudioFormat,
    AudioDenied,
    AudioUnavailable,
    AudioWrongState,
    AudioBusy,
    AudioFailed,
    AudioIndeterminate
};
enum { AudioInputGap = 1, AudioOutputGap = 2 };

struct BtrcAudioDevices {
    BtrcAudioDeviceRow *rows;
    int count;
};

struct BtrcAudioDeviceSession {
    struct BtrcPlatformAudio *platform;
    BtrcAudioCallback callback;
    unsigned long long epoch;
    atomic_int fault;
    int rate, frames, inputs, outputs;
    int inputLatencyFrames, outputLatencyFrames, safetyOffsetFrames;
};

int btrcAudioAppend(BtrcAudioInventory devices, const BtrcAudioDeviceRow *row);
void btrcAudioRender(BtrcAudioSession stream, const BtrcAudioPeriod *period);
int btrcPlatformAudioEnumerate(BtrcAudioInventory devices);
int btrcPlatformAudioOpen(BtrcAudioSession stream, const char *inputId, const char *outputId, int exclusive);
int btrcPlatformAudioStart(BtrcAudioSession stream);
/* Success must bar future entries into btrcAudioRender; close also releases a prepared, unstarted stream. */
int btrcPlatformAudioStop(BtrcAudioSession stream);
int btrcPlatformAudioClose(BtrcAudioSession stream);
#endif
