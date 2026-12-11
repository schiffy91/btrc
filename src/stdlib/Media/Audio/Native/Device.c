#include "DevicePrivate.h"

static atomic_ullong nextEpoch = 1;
static int compareRows(const void *a, const void *b) {
    return strcmp(((const BtrcAudioDeviceRow *)a)->id, ((const BtrcAudioDeviceRow *)b)->id);
}
int btrcAudioAppend(BtrcAudioInventory devices, const BtrcAudioDeviceRow *row) {
    if (!row->id[0] || !row->name[0] || row->inputs < 0 || row->inputs > 256 || row->outputs < 0 ||
        row->outputs > 256 || (!row->inputs && !row->outputs))
        return AudioFormat;
    if (devices->count >= 256)
        return AudioFailed;
    BtrcAudioDeviceRow *rows = realloc(devices->rows, ((size_t)devices->count + 1) * sizeof(*rows));
    if (!rows)
        return AudioFailed;
    devices->rows = rows;
    rows[devices->count++] = *row;
    return AudioOK;
}
int btrcAudioEnumerate(BtrcAudioInventory *result) {
    if (!result)
        return AudioInvalid;
    *result = NULL;
    BtrcAudioInventory devices = calloc(1, sizeof(*devices));
    if (!devices)
        return AudioFailed;
    int status = btrcPlatformAudioEnumerate(devices);
    if (status != AudioOK) {
        btrcAudioFreeDevices(devices);
        return status;
    }
    if (devices->count)
        qsort(devices->rows, (size_t)devices->count, sizeof(*devices->rows), compareRows);
    *result = devices;
    return AudioOK;
}
void btrcAudioFreeDevices(BtrcAudioInventory devices) {
    if (devices) {
        free(devices->rows);
        free(devices);
    }
}
int btrcAudioDeviceCount(BtrcAudioInventory devices) { return devices ? devices->count : 0; }
int btrcAudioDeviceAt(BtrcAudioInventory devices, int index, BtrcAudioDeviceRow *row) {
    if (!devices || !row || index < 0 || index >= devices->count)
        return AudioInvalid;
    *row = devices->rows[index];
    return AudioOK;
}
int btrcAudioOpen(const char *inputId, const char *outputId, int inputs, int outputs, int rate, int frames,
                  int exclusive, unsigned long long *epoch, BtrcAudioSession *result) {
    if (!result || !epoch)
        return AudioInvalid;
    *result = NULL;
    if (!inputId || !outputId || !*outputId || inputs < 0 || inputs > 256 || outputs < 1 || outputs > 256 ||
        (!!*inputId != !!inputs) || rate < 8000 || rate > 768000 || frames < 16 || frames > 8192)
        return AudioInvalid;
    BtrcAudioSession stream = calloc(1, sizeof(*stream));
    if (!stream)
        return AudioFailed;
    stream->inputs = inputs;
    stream->outputs = outputs;
    stream->rate = rate;
    stream->frames = frames;
    atomic_init(&stream->fault, AudioOK);
    unsigned long long epochValue = atomic_load_explicit(&nextEpoch, memory_order_relaxed);
    while (epochValue && !atomic_compare_exchange_weak_explicit(&nextEpoch, &epochValue, epochValue + 1,
                                                                memory_order_relaxed, memory_order_relaxed)) {
    }
    stream->epoch = epochValue;
    if (!stream->epoch) {
        free(stream);
        return AudioFailed;
    }
    /* A partially opened platform stays with the caller for ordinary close. */
    int status = btrcPlatformAudioOpen(stream, inputId, outputId, exclusive);
    *epoch = stream->epoch;
    *result = stream;
    return status;
}
int btrcAudioSetCallback(BtrcAudioSession stream, const void *data, unsigned size) {
    if (!stream || !data || size != sizeof(BtrcAudioCallback) || stream->callback.process)
        return AudioInvalid;
    memcpy(&stream->callback, data, sizeof(stream->callback));
    return AudioOK;
}
int btrcAudioStart(BtrcAudioSession stream) {
    return stream && stream->callback.process ? btrcPlatformAudioStart(stream) : AudioWrongState;
}
int btrcAudioStop(BtrcAudioSession stream) { return stream ? btrcPlatformAudioStop(stream) : AudioInvalid; }
int btrcAudioFault(BtrcAudioSession stream) {
    return stream ? atomic_load_explicit(&stream->fault, memory_order_acquire) : AudioInvalid;
}
unsigned long long btrcAudioEpoch(BtrcAudioSession stream) { return stream->epoch; }
int btrcAudioInputLatencyFrames(BtrcAudioSession stream) {
    return stream && stream->inputLatencyFrames > 0 ? stream->inputLatencyFrames : 0;
}
int btrcAudioOutputLatencyFrames(BtrcAudioSession stream) {
    return stream && stream->outputLatencyFrames > 0 ? stream->outputLatencyFrames : 0;
}
int btrcAudioSafetyOffsetFrames(BtrcAudioSession stream) {
    return stream && stream->safetyOffsetFrames > 0 ? stream->safetyOffsetFrames : 0;
}
int btrcAudioClose(BtrcAudioSession stream) {
    if (!stream)
        return AudioOK;
    int status = btrcPlatformAudioClose(stream);
    if (status == AudioOK)
        free(stream);
    return status;
}
void btrcAudioRender(BtrcAudioSession stream, const BtrcAudioPeriod *period) {
    memset(period->output, 0, (size_t)period->frames * (size_t)period->outputChannels * sizeof(float));
    if (!stream->callback.process || btrcAudioFault(stream) != AudioOK)
        return;
    for (int offset = 0; offset < period->frames; offset += stream->frames) {
        BtrcAudioPeriod slice = *period;
        slice.frames = period->frames - offset;
        if (slice.frames > stream->frames)
            slice.frames = stream->frames;
        if (slice.input)
            slice.input += (size_t)offset * (size_t)slice.inputChannels;
        slice.output += (size_t)offset * (size_t)slice.outputChannels;
        if (slice.inputChannels)
            slice.inputFrame += (unsigned)offset;
        slice.outputFrame += (unsigned)offset;
        slice.hostNanoseconds += (unsigned long long)offset * 1000000000 / (unsigned)stream->rate;
        if (offset)
            slice.flags = 0;
        stream->callback.process(stream->callback.context, &slice);
    }
}
