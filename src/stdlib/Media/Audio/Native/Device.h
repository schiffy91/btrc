#ifndef BTRC_NATIVE_AUDIO_DEVICE_H
#define BTRC_NATIVE_AUDIO_DEVICE_H

typedef struct BtrcAudioDevices *BtrcAudioInventory;
typedef struct BtrcAudioDeviceSession *BtrcAudioSession;
typedef struct BtrcAudioDeviceRow {
    char id[512], name[512];
    int inputs, outputs, defaultInput, defaultOutput;
    int rate, minimumFrames, maximumFrames, currentFrames, rates[64], rateCount;
} BtrcAudioDeviceRow;

typedef struct BtrcAudioPeriod {
    const float *input;
    float *output;
    int frames, inputChannels, outputChannels;
    unsigned flags;
    unsigned long long inputFrame, outputFrame, hostNanoseconds;
} BtrcAudioPeriod;
typedef struct BtrcAudioCallback {
    int (*process)(void *context, const BtrcAudioPeriod *period);
    void *context;
} BtrcAudioCallback;

int btrcAudioEnumerate(BtrcAudioInventory *devices);
void btrcAudioFreeDevices(BtrcAudioInventory devices);
int btrcAudioDeviceCount(BtrcAudioInventory devices);
int btrcAudioDeviceAt(BtrcAudioInventory devices, int index, BtrcAudioDeviceRow *row);
int btrcAudioOpen(const char *inputId, const char *outputId, int inputs, int outputs, int rate, int frames,
                  int exclusive, unsigned long long *epoch, BtrcAudioSession *stream);
int btrcAudioSetCallback(BtrcAudioSession stream, const void *data, unsigned size);
int btrcAudioStart(BtrcAudioSession stream);
int btrcAudioStop(BtrcAudioSession stream);
int btrcAudioFault(BtrcAudioSession stream);
unsigned long long btrcAudioEpoch(BtrcAudioSession stream);
int btrcAudioInputLatencyFrames(BtrcAudioSession stream);
int btrcAudioOutputLatencyFrames(BtrcAudioSession stream);
int btrcAudioSafetyOffsetFrames(BtrcAudioSession stream);
int btrcAudioClose(BtrcAudioSession stream);
#endif
