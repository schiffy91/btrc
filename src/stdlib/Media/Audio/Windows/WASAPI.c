#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mmdeviceapi.h>
#include <audioclient.h>
#include <avrt.h>
#include <functiondiscoverykeys_devpkey.h>
#include <ks.h>
#include <ksmedia.h>
#include "../Native/DevicePrivate.h"

static int audioStatus(HRESULT hr) {
    if (SUCCEEDED(hr))
        return AudioOK;
    if (hr == E_ACCESSDENIED || hr == AUDCLNT_E_EXCLUSIVE_MODE_NOT_ALLOWED)
        return AudioDenied;
    if (hr == AUDCLNT_E_DEVICE_INVALIDATED || hr == HRESULT_FROM_WIN32(ERROR_NOT_FOUND))
        return AudioMissing;
    if (hr == AUDCLNT_E_UNSUPPORTED_FORMAT || hr == AUDCLNT_E_INVALID_DEVICE_PERIOD)
        return AudioFormat;
    if (hr == AUDCLNT_E_DEVICE_IN_USE)
        return AudioBusy;
    if (hr == E_OUTOFMEMORY)
        return AudioFailed;
    return AudioUnavailable;
}
static int clientFor(IMMDevice *device, IAudioClient **client) {
    return audioStatus(IMMDevice_Activate(device, &IID_IAudioClient, CLSCTX_ALL, NULL, (void **)client));
}
static WAVEFORMATEXTENSIBLE floatFormat(const WAVEFORMATEX *mix, unsigned rate) {
    WAVEFORMATEXTENSIBLE wave = {0};
    wave.Format.wFormatTag = WAVE_FORMAT_EXTENSIBLE;
    wave.Format.nChannels = mix->nChannels;
    wave.Format.nSamplesPerSec = rate;
    wave.Format.wBitsPerSample = 32;
    wave.Format.nBlockAlign = mix->nChannels * 4;
    wave.Format.nAvgBytesPerSec = rate * wave.Format.nBlockAlign;
    wave.Format.cbSize = sizeof(wave) - sizeof(wave.Format);
    wave.Samples.wValidBitsPerSample = 32;
    if (mix->wFormatTag == WAVE_FORMAT_EXTENSIBLE && mix->cbSize >= wave.Format.cbSize)
        wave.dwChannelMask = ((const WAVEFORMATEXTENSIBLE *)mix)->dwChannelMask;
    else if (mix->nChannels == 1)
        wave.dwChannelMask = SPEAKER_FRONT_CENTER;
    else if (mix->nChannels == 2)
        wave.dwChannelMask = SPEAKER_FRONT_LEFT | SPEAKER_FRONT_RIGHT;
    wave.SubFormat = KSDATAFORMAT_SUBTYPE_IEEE_FLOAT;
    return wave;
}
static LPWSTR defaultId(IMMDeviceEnumerator *devices, EDataFlow flow) {
    IMMDevice *device = NULL;
    LPWSTR id = NULL;
    if (SUCCEEDED(IMMDeviceEnumerator_GetDefaultAudioEndpoint(devices, flow, eConsole, &device))) {
        IMMDevice_GetId(device, &id);
        IMMDevice_Release(device);
    }
    return id;
}
static int utf8(const WCHAR *wide, char *out) {
    return wide && WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide, -1, out, 512, NULL, NULL) > 0;
}
static int describeDevice(IMMDevice *device, EDataFlow flow, const WCHAR *preferred, BtrcAudioInventory devices) {
    BtrcAudioDeviceRow row = {0};
    LPWSTR id = NULL;
    IPropertyStore *props = NULL;
    IAudioClient *client = NULL;
    WAVEFORMATEX *mix = NULL;
    int status = AudioOK;
    if (FAILED(IMMDevice_GetId(device, &id)) || !utf8(id, row.id))
        goto done;
    PROPVARIANT name;
    PropVariantInit(&name);
    if (SUCCEEDED(IMMDevice_OpenPropertyStore(device, STGM_READ, &props)) &&
        SUCCEEDED(IPropertyStore_GetValue(props, &PKEY_Device_FriendlyName, &name)) && name.vt == VT_LPWSTR)
        utf8(name.pwszVal, row.name);
    PropVariantClear(&name);
    if (!row.name[0])
        strcpy(row.name, row.id);
    if (clientFor(device, &client) || FAILED(IAudioClient_GetMixFormat(client, &mix)) || !mix->nChannels ||
        mix->nChannels > 256)
        goto done;
    if (flow == eRender) {
        row.outputs = mix->nChannels;
        row.defaultOutput = preferred && !wcscmp(preferred, id);
    } else {
        row.inputs = mix->nChannels;
        row.defaultInput = preferred && !wcscmp(preferred, id);
    }
    REFERENCE_TIME normal, minimum;
    if (SUCCEEDED(IAudioClient_GetDevicePeriod(client, &normal, &minimum)) && mix->nSamplesPerSec >= 8000 &&
        mix->nSamplesPerSec <= 768000 && normal > 0) {
        row.rate = (int)mix->nSamplesPerSec;
        row.currentFrames = (int)((normal * row.rate + 5000000) / 10000000);
        IAudioClient3 *low = NULL;
        WAVEFORMATEX *current = NULL;
        UINT32 frames = 0;
        if (SUCCEEDED(IAudioClient_QueryInterface(client, &IID_IAudioClient3, (void **)&low))) {
            if (SUCCEEDED(IAudioClient3_GetCurrentSharedModeEnginePeriod(low, &current, &frames)) &&
                current->nSamplesPerSec == mix->nSamplesPerSec && frames)
                row.currentFrames = (int)frames;
            CoTaskMemFree(current);
            IAudioClient3_Release(low);
        }
        if (row.currentFrames > 0 && row.currentFrames <= 65536) {
            row.minimumFrames = 1;
            row.maximumFrames = row.currentFrames > 8192 ? row.currentFrames : 8192;
            const int rates[] = {8000,  11025, 16000,  22050,  32000,  44100,  48000,
                                 88200, 96000, 176400, 192000, 352800, 384000, 768000};
            for (size_t i = 0; i < sizeof(rates) / sizeof(*rates); i++) {
                WAVEFORMATEXTENSIBLE test = floatFormat(mix, (unsigned)rates[i]);
                WAVEFORMATEX *nearest = NULL;
                HRESULT supported =
                    IAudioClient_IsFormatSupported(client, AUDCLNT_SHAREMODE_SHARED, &test.Format, &nearest);
                CoTaskMemFree(nearest);
                if (rates[i] == row.rate || supported == S_OK ||
                    S_OK == IAudioClient_IsFormatSupported(client, AUDCLNT_SHAREMODE_EXCLUSIVE, &test.Format, NULL))
                    row.rates[row.rateCount++] = rates[i];
            }
            int at = 0;
            while (at < row.rateCount && row.rates[at] < row.rate)
                ++at;
            if (at == row.rateCount || row.rates[at] != row.rate) {
                memmove(row.rates + at + 1, row.rates + at, (size_t)(row.rateCount - at) * sizeof(int));
                row.rates[at] = row.rate;
                row.rateCount++;
            }
        }
    }
    status = btrcAudioAppend(devices, &row);
done:
    CoTaskMemFree(mix);
    if (client)
        IAudioClient_Release(client);
    if (props)
        IPropertyStore_Release(props);
    CoTaskMemFree(id);
    return status;
}
int btrcPlatformAudioEnumerate(BtrcAudioInventory inventory) {
    HRESULT initialized = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    if (FAILED(initialized) && initialized != RPC_E_CHANGED_MODE)
        return audioStatus(initialized);
    IMMDeviceEnumerator *devices = NULL;
    int status = audioStatus(
        CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&devices));
    for (int direction = 0; status == AudioOK && direction < 2; direction++) {
        EDataFlow flow = direction ? eCapture : eRender;
        LPWSTR preferred = defaultId(devices, flow);
        IMMDeviceCollection *all = NULL;
        UINT count = 0;
        status = audioStatus(IMMDeviceEnumerator_EnumAudioEndpoints(devices, flow, DEVICE_STATE_ACTIVE, &all));
        if (!status)
            status = audioStatus(IMMDeviceCollection_GetCount(all, &count));
        for (UINT i = 0; !status && i < count; i++) {
            IMMDevice *device = NULL;
            if (SUCCEEDED(IMMDeviceCollection_Item(all, i, &device))) {
                status = describeDevice(device, flow, preferred, inventory);
                IMMDevice_Release(device);
            }
        }
        if (all)
            IMMDeviceCollection_Release(all);
        CoTaskMemFree(preferred);
    }
    if (devices)
        IMMDeviceEnumerator_Release(devices);
    if (SUCCEEDED(initialized))
        CoUninitialize();
    return status;
}

typedef struct {
    IMMNotificationClient iface;
    LONG refs;
    WCHAR input[512], output[512];
    HANDLE removed;
} EndpointWatch;
static ULONG STDMETHODCALLTYPE watchAdd(IMMNotificationClient *self) {
    return (ULONG)InterlockedIncrement(&((EndpointWatch *)self)->refs);
}
static ULONG STDMETHODCALLTYPE watchRelease(IMMNotificationClient *self) {
    EndpointWatch *watch = (EndpointWatch *)self;
    LONG refs = InterlockedDecrement(&watch->refs);
    if (!refs) {
        CloseHandle(watch->removed);
        free(watch);
    }
    return (ULONG)refs;
}
static HRESULT STDMETHODCALLTYPE watchQuery(IMMNotificationClient *self, REFIID iid, void **object) {
    if (!object)
        return E_POINTER;
    *object = NULL;
    if (!IsEqualIID(iid, &IID_IUnknown) && !IsEqualIID(iid, &IID_IMMNotificationClient))
        return E_NOINTERFACE;
    watchAdd(self);
    *object = self;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE watchRemoved(IMMNotificationClient *self, LPCWSTR id) {
    EndpointWatch *watch = (EndpointWatch *)self;
    if (id && (!wcscmp(id, watch->output) || !wcscmp(id, watch->input)))
        SetEvent(watch->removed);
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE watchState(IMMNotificationClient *self, LPCWSTR id, DWORD state) {
    return (state & DEVICE_STATE_ACTIVE) ? S_OK : watchRemoved(self, id);
}
static HRESULT STDMETHODCALLTYPE watchAdded(IMMNotificationClient *self, LPCWSTR id) {
    (void)self;
    (void)id;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE watchDefault(IMMNotificationClient *self, EDataFlow flow, ERole role, LPCWSTR id) {
    (void)self;
    (void)flow;
    (void)role;
    (void)id;
    return S_OK;
}
static HRESULT STDMETHODCALLTYPE watchProperty(IMMNotificationClient *self, LPCWSTR id, const PROPERTYKEY key) {
    (void)self;
    (void)id;
    (void)key;
    return S_OK;
}
static IMMNotificationClientVtbl watchMethods = {watchQuery, watchAdd,     watchRelease, watchState,
                                                 watchAdded, watchRemoved, watchDefault, watchProperty};

typedef struct {
    IAudioClient *client;
    IAudioRenderClient *render;
    IAudioCaptureClient *capture;
    IAudioClock *clock;
    UINT32 capacity;
    UINT64 frequency;
    int pcmBytes, validBits;
    HANDLE event;
} AudioEndpoint;
struct BtrcPlatformAudio {
    AudioEndpoint input, output;
    IMMDeviceEnumerator *devices;
    EndpointWatch *watch;
    int registered, exclusive, first, gap, started;
    HANDLE worker, stop, start, ready, startedEvent;
    atomic_int prepareStatus, startStatus;
    float *ring, *selectedInput, *floatOutput;
    UINT32 ringFrames, head, used;
    UINT64 inputFrame, nextCapture, outputFrame;
    int capturePosition;
    LARGE_INTEGER counterFrequency;
};

static int initializeClient(IMMDevice *device, AudioEndpoint *ep, int frames, const WAVEFORMATEX *format,
                            int exclusive) {
    DWORD flags = AUDCLNT_STREAMFLAGS_EVENTCALLBACK | AUDCLNT_STREAMFLAGS_NOPERSIST;
    if (!exclusive) {
        IAudioClient3 *low = NULL;
        if (SUCCEEDED(IAudioClient_QueryInterface(ep->client, &IID_IAudioClient3, (void **)&low))) {
            UINT32 def, step, min, max;
            HRESULT hr = IAudioClient3_GetSharedModeEnginePeriod(low, format, &def, &step, &min, &max);
            if (SUCCEEDED(hr) && step && min <= max) {
                UINT32 period = (UINT32)frames;
                if (period < min)
                    period = min;
                else
                    period = min + (period - min) / step * step;
                if (period > max)
                    period = max;
                hr = IAudioClient3_InitializeSharedAudioStream(low, flags, period, format, NULL);
            }
            IAudioClient3_Release(low);
            if (hr == S_OK)
                return AudioOK;
            /* A failed initialization can consume this instance's initializer. */
            IAudioClient_Release(ep->client);
            ep->client = NULL;
            int status = clientFor(device, &ep->client);
            if (status)
                return status;
        }
        return audioStatus(IAudioClient_Initialize(
            ep->client, AUDCLNT_SHAREMODE_SHARED,
            flags | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY, 0, 0, format, NULL));
    }
    REFERENCE_TIME period = ((REFERENCE_TIME)frames * 10000000 + format->nSamplesPerSec / 2) / format->nSamplesPerSec;
    HRESULT hr = IAudioClient_Initialize(ep->client, AUDCLNT_SHAREMODE_EXCLUSIVE, flags, period, period, format, NULL);
    if (hr == AUDCLNT_E_BUFFER_SIZE_NOT_ALIGNED) {
        UINT32 aligned = 0;
        if (FAILED(IAudioClient_GetBufferSize(ep->client, &aligned)) || !aligned)
            return AudioFormat;
        IAudioClient_Release(ep->client);
        ep->client = NULL;
        int status = clientFor(device, &ep->client);
        if (status)
            return status;
        period = ((REFERENCE_TIME)aligned * 10000000 + format->nSamplesPerSec / 2) / format->nSamplesPerSec;
        hr = IAudioClient_Initialize(ep->client, AUDCLNT_SHAREMODE_EXCLUSIVE, flags, period, period, format, NULL);
    }
    return audioStatus(hr);
}
/* Exclusive endpoints often advertise 16-bit PCM or 24 valid bits in a
   32-bit container. WASAPI aligns valid bits at the most significant end. */
static int selectExclusive(IAudioClient *client, WAVEFORMATEXTENSIBLE *wave, AudioEndpoint *ep) {
    const int bits[] = {32, 32, 24, 16, 32, 8}, valid[] = {32, 24, 24, 16, 32, 8};
    for (size_t i = 0; i < sizeof(bits) / sizeof(*bits); i++) {
        wave->SubFormat = i ? KSDATAFORMAT_SUBTYPE_PCM : KSDATAFORMAT_SUBTYPE_IEEE_FLOAT;
        wave->Samples.wValidBitsPerSample = (WORD)valid[i];
        wave->Format.wBitsPerSample = (WORD)bits[i];
        wave->Format.nBlockAlign = wave->Format.nChannels * (WORD)(bits[i] / 8);
        wave->Format.nAvgBytesPerSec = wave->Format.nSamplesPerSec * wave->Format.nBlockAlign;
        wave->Format.wFormatTag = WAVE_FORMAT_EXTENSIBLE;
        wave->Format.cbSize = sizeof(*wave) - sizeof(wave->Format);
        if (S_OK != IAudioClient_IsFormatSupported(client, AUDCLNT_SHAREMODE_EXCLUSIVE, &wave->Format, NULL)) {
            if (wave->Format.nChannels > 2 || valid[i] != bits[i])
                continue;
            wave->Format.wFormatTag = i ? WAVE_FORMAT_PCM : WAVE_FORMAT_IEEE_FLOAT;
            wave->Format.cbSize = 0;
            if (S_OK != IAudioClient_IsFormatSupported(client, AUDCLNT_SHAREMODE_EXCLUSIVE, &wave->Format, NULL))
                continue;
        }
        ep->pcmBytes = i ? bits[i] / 8 : 0;
        ep->validBits = valid[i];
        return AudioOK;
    }
    return AudioFormat;
}
static float decodePcm(const BYTE *bytes, int width) {
    if (width == 1)
        return ((float)*bytes - 128.0f) / 128.0f;
    uint32_t bits = 0;
    for (int j = 0; j < width; j++)
        bits |= (uint32_t)bytes[j] << (j * 8);
    bits <<= (4 - width) * 8;
    int32_t sample;
    memcpy(&sample, &bits, sizeof(sample));
    return (float)((double)sample / 2147483648.0);
}
static void encodePcm(BYTE *dest, float sample, int width, int valid) {
    double scale = (double)(1ULL << (valid - 1));
    double value = sample != sample ? 0.0 : (double)sample * scale;
    int64_t code = value <= -scale ? -(int64_t)scale : value >= scale - 1 ? (int64_t)scale - 1 : (int64_t)value;
    if (width == 1) {
        dest[0] = (BYTE)(code + 128);
        return;
    }
    uint32_t shifted = (uint32_t)code << (width * 8 - valid);
    for (int j = 0; j < width; j++)
        dest[j] = (BYTE)(shifted >> (j * 8));
}
static int openEndpoint(BtrcAudioSession stream, AudioEndpoint *ep, const WCHAR *id, int input) {
    struct BtrcPlatformAudio *p = stream->platform;
    IMMDevice *device = NULL;
    WAVEFORMATEX *mix = NULL;
    int status = audioStatus(IMMDeviceEnumerator_GetDevice(p->devices, id, &device));
    if (!status)
        status = clientFor(device, &ep->client);
    if (!status)
        status = audioStatus(IAudioClient_GetMixFormat(ep->client, &mix));
    if (!status && mix->nChannels != (input ? stream->inputs : stream->outputs))
        status = AudioStale;
    if (!status) {
        WAVEFORMATEXTENSIBLE format = floatFormat(mix, (unsigned)stream->rate);
        if (p->exclusive)
            status = selectExclusive(ep->client, &format, ep);
        if (!status)
            status = initializeClient(device, ep, stream->frames, &format.Format, p->exclusive);
    }
    if (!status)
        status = audioStatus(IAudioClient_GetBufferSize(ep->client, &ep->capacity));
    if (!status && (!ep->capacity || ep->capacity > 65536))
        status = AudioFormat;
    if (!status) {
        REFERENCE_TIME latency = 0;
        int latencyFrames = 0;
        if (SUCCEEDED(IAudioClient_GetStreamLatency(ep->client, &latency)) && latency > 0)
            latencyFrames = (int)((latency * (long long)stream->rate + 5000000LL) / 10000000LL);
        int extraBuffer = ep->capacity > (UINT32)stream->frames ? (int)(ep->capacity - (UINT32)stream->frames) : 0;
        if (input)
            stream->inputLatencyFrames = latencyFrames + extraBuffer;
        else
            stream->outputLatencyFrames = latencyFrames + extraBuffer;
    }
    if (!status && !(ep->event = CreateEventW(NULL, FALSE, FALSE, NULL)))
        status = AudioFailed;
    if (!status)
        status = audioStatus(IAudioClient_SetEventHandle(ep->client, ep->event));
    if (!status && input)
        status = audioStatus(IAudioClient_GetService(ep->client, &IID_IAudioCaptureClient, (void **)&ep->capture));
    if (!status && !input) {
        status = audioStatus(IAudioClient_GetService(ep->client, &IID_IAudioRenderClient, (void **)&ep->render));
        if (!status)
            status = audioStatus(IAudioClient_GetService(ep->client, &IID_IAudioClock, (void **)&ep->clock));
        if (!status)
            status = audioStatus(IAudioClock_GetFrequency(ep->clock, &ep->frequency));
        if (!status && !ep->frequency)
            status = AudioUnavailable;
    }
    if (device)
        IMMDevice_Release(device);
    CoTaskMemFree(mix);
    return status;
}
static void releaseEndpoint(AudioEndpoint *ep) {
    if (ep->clock)
        IAudioClock_Release(ep->clock);
    if (ep->render)
        IAudioRenderClient_Release(ep->render);
    if (ep->capture)
        IAudioCaptureClient_Release(ep->capture);
    if (ep->client)
        IAudioClient_Release(ep->client);
    if (ep->event)
        CloseHandle(ep->event);
}
static int prepare(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    int status = audioStatus(
        CoCreateInstance(&CLSID_MMDeviceEnumerator, NULL, CLSCTX_ALL, &IID_IMMDeviceEnumerator, (void **)&p->devices));
    if (!status) {
        status = audioStatus(IMMDeviceEnumerator_RegisterEndpointNotificationCallback(p->devices, &p->watch->iface));
        p->registered = !status;
    }
    if (!status)
        status = openEndpoint(stream, &p->output, p->watch->output, 0);
    if (!status && p->output.pcmBytes) {
        p->floatOutput = calloc((size_t)p->output.capacity * (size_t)stream->outputs, sizeof(float));
        if (!p->floatOutput)
            status = AudioFailed;
    }
    if (!status && stream->inputs)
        status = openEndpoint(stream, &p->input, p->watch->input, 1);
    if (!status && stream->inputs) {
        p->ringFrames = 4 * (p->input.capacity > p->output.capacity ? p->input.capacity : p->output.capacity);
        p->ring = calloc((size_t)p->ringFrames * (size_t)stream->inputs, sizeof(float));
        p->selectedInput = calloc((size_t)p->output.capacity * (size_t)stream->inputs, sizeof(float));
        if (!p->ring || !p->selectedInput)
            status = AudioFailed;
    }
    return status;
}
static int capture(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    for (int packet = 0; packet < 64; packet++) {
        BYTE *bytes = NULL;
        UINT32 frames = 0;
        UINT64 position = 0;
        DWORD flags = 0;
        HRESULT hr = IAudioCaptureClient_GetBuffer(p->input.capture, &bytes, &frames, &flags, &position, NULL);
        if (hr == AUDCLNT_S_BUFFER_EMPTY || FAILED(hr))
            return audioStatus(hr);
        if ((flags & (AUDCLNT_BUFFERFLAGS_DATA_DISCONTINUITY | AUDCLNT_BUFFERFLAGS_TIMESTAMP_ERROR)) ||
            (p->capturePosition && position != p->nextCapture)) {
            p->used = 0;
            p->gap = 1;
        }
        p->capturePosition = 1;
        p->nextCapture = position + frames;
        if (frames > p->ringFrames) {
            IAudioCaptureClient_ReleaseBuffer(p->input.capture, frames);
            return AudioFormat;
        }
        if (p->used + frames > p->ringFrames) {
            UINT32 drop = p->used + frames - p->ringFrames;
            p->head = (p->head + drop) % p->ringFrames;
            p->used -= drop;
            p->inputFrame += drop;
            p->gap = 1;
        }
        if (!p->used)
            p->inputFrame = position;
        for (UINT32 i = 0; i < frames; i++) {
            float *dst = p->ring + (size_t)((p->head + p->used + i) % p->ringFrames) * (size_t)stream->inputs;
            if (!bytes || (flags & AUDCLNT_BUFFERFLAGS_SILENT))
                memset(dst, 0, (size_t)stream->inputs * sizeof(float));
            else if (p->input.pcmBytes) {
                for (int channel = 0; channel < stream->inputs; channel++)
                    dst[channel] = decodePcm(bytes + ((size_t)i * (size_t)stream->inputs + (unsigned)channel) *
                                                         (unsigned)p->input.pcmBytes,
                                             p->input.pcmBytes);
            } else
                memcpy(dst, (const float *)bytes + (size_t)i * (size_t)stream->inputs,
                       (size_t)stream->inputs * sizeof(float));
        }
        p->used += frames;
        hr = IAudioCaptureClient_ReleaseBuffer(p->input.capture, frames);
        if (FAILED(hr))
            return audioStatus(hr);
    }
    return AudioOK;
}
static int playback(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    UINT32 padding = 0;
    HRESULT hr;
    if (!p->exclusive && FAILED(hr = IAudioClient_GetCurrentPadding(p->output.client, &padding)))
        return audioStatus(hr);
    if (padding >= p->output.capacity)
        return AudioOK;
    UINT32 frames = p->output.capacity - padding;
    BYTE *bytes = NULL;
    if (FAILED(hr = IAudioRenderClient_GetBuffer(p->output.render, frames, &bytes)))
        return audioStatus(hr);
    UINT64 clock = 0, ticks = 0;
    unsigned gaps = (p->first || (!padding && !p->exclusive)) ? AudioOutputGap : 0;
    if (IAudioClock_GetPosition(p->output.clock, &clock, &ticks) == S_OK) {
        UINT64 played = clock / p->output.frequency * (unsigned)stream->rate +
                        (clock % p->output.frequency) * (unsigned)stream->rate / p->output.frequency;
        if (played > p->outputFrame) {
            p->outputFrame = played + padding;
            gaps |= AudioOutputGap;
        }
    }
    if (!ticks) {
        LARGE_INTEGER time;
        QueryPerformanceCounter(&time);
        UINT64 freq = (UINT64)p->counterFrequency.QuadPart, now = (UINT64)time.QuadPart;
        ticks = now / freq * 10000000 + now % freq * 10000000 / freq;
    }
    UINT64 firstInput = p->inputFrame;
    if (stream->inputs) {
        UINT32 take = frames < p->used ? frames : p->used;
        for (UINT32 i = 0; i < take; i++)
            memcpy(p->selectedInput + (size_t)i * (size_t)stream->inputs,
                   p->ring + (size_t)((p->head + i) % p->ringFrames) * (size_t)stream->inputs,
                   (size_t)stream->inputs * sizeof(float));
        if (take < frames)
            memset(p->selectedInput + (size_t)take * (size_t)stream->inputs, 0,
                   (size_t)(frames - take) * (size_t)stream->inputs * sizeof(float));
        if (p->first || p->gap || take < frames)
            gaps |= AudioInputGap;
        p->gap = take < frames;
        p->used -= take;
        p->head = (p->head + take) % p->ringFrames;
        p->inputFrame += take;
    }
    BtrcAudioPeriod period = {p->selectedInput, p->floatOutput ? p->floatOutput : (float *)bytes,
                              (int)frames,      stream->inputs,
                              stream->outputs,  gaps,
                              firstInput,       p->outputFrame,
                              ticks * 100};
    btrcAudioRender(stream, &period);
    if (p->floatOutput) {
        size_t count = (size_t)frames * (size_t)stream->outputs;
        for (size_t i = 0; i < count; i++)
            encodePcm(bytes + i * (unsigned)p->output.pcmBytes, p->floatOutput[i], p->output.pcmBytes,
                      p->output.validBits);
    }
    p->first = 0;
    p->outputFrame += frames;
    return audioStatus(IAudioRenderClient_ReleaseBuffer(p->output.render, frames, 0));
}
static int startClients(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    BYTE *silence = NULL;
    HRESULT hr = IAudioRenderClient_GetBuffer(p->output.render, p->output.capacity, &silence);
    if (SUCCEEDED(hr))
        hr = IAudioRenderClient_ReleaseBuffer(p->output.render, p->output.capacity, AUDCLNT_BUFFERFLAGS_SILENT);
    if (FAILED(hr))
        return audioStatus(hr);
    p->outputFrame = p->output.capacity;
    if (stream->inputs && FAILED(hr = IAudioClient_Start(p->input.client)))
        return audioStatus(hr);
    hr = IAudioClient_Start(p->output.client);
    if (FAILED(hr) && stream->inputs)
        IAudioClient_Stop(p->input.client);
    return audioStatus(hr);
}
static DWORD WINAPI runAudio(void *context) {
    BtrcAudioSession stream = context;
    struct BtrcPlatformAudio *p = stream->platform;
    HRESULT init = CoInitializeEx(NULL, COINIT_MULTITHREADED);
    int status = FAILED(init) ? audioStatus(init) : prepare(stream);
    atomic_store(&p->prepareStatus, status);
    SetEvent(p->ready);
    DWORD task = 0;
    HANDLE mmcss = NULL;
    if (!status) {
        HANDLE commands[] = {p->stop, p->start};
        if (WaitForMultipleObjects(2, commands, FALSE, INFINITE) == WAIT_OBJECT_0 + 1) {
            mmcss = AvSetMmThreadCharacteristicsW(L"Pro Audio", &task);
            status = mmcss ? startClients(stream) : AudioUnavailable;
            atomic_store(&p->startStatus, status);
            SetEvent(p->startedEvent);
            if (!status) {
                p->first = 1;
                HANDLE wake[] = {p->stop, p->watch->removed, p->output.event, p->input.event};
                while (!status) {
                    DWORD event = WaitForMultipleObjects(stream->inputs ? 4 : 3, wake, FALSE, 5000);
                    if (event == WAIT_OBJECT_0)
                        break;
                    if (event == WAIT_OBJECT_0 + 1)
                        status = AudioMissing;
                    else if (event == WAIT_OBJECT_0 + 2 || (stream->inputs && event == WAIT_OBJECT_0 + 3)) {
                        if (stream->inputs)
                            status = capture(stream);
                        if (!status && event == WAIT_OBJECT_0 + 2)
                            status = playback(stream);
                    } else
                        status = AudioUnavailable;
                }
                IAudioClient_Stop(p->output.client);
                if (stream->inputs)
                    IAudioClient_Stop(p->input.client);
            }
            if (status)
                atomic_store(&stream->fault, status);
        }
    }
    if (mmcss)
        AvRevertMmThreadCharacteristics(mmcss);
    if (p->registered && FAILED(IMMDeviceEnumerator_UnregisterEndpointNotificationCallback(p->devices, &p->watch->iface))) {
        /* The enumerator may retain its callback pointer after an error. */
        p->watch = NULL;
        atomic_store(&stream->fault, AudioIndeterminate);
    }
    releaseEndpoint(&p->input);
    releaseEndpoint(&p->output);
    if (p->devices)
        IMMDeviceEnumerator_Release(p->devices);
    if (SUCCEEDED(init))
        CoUninitialize();
    return 0;
}
int btrcPlatformAudioOpen(BtrcAudioSession stream, const char *inputId, const char *outputId, int exclusive) {
    struct BtrcPlatformAudio *p = stream->platform = calloc(1, sizeof(*p));
    if (!p)
        return AudioFailed;
    p->watch = calloc(1, sizeof(*p->watch));
    if (!p->watch)
        return AudioFailed;
    p->watch->iface.lpVtbl = &watchMethods;
    p->watch->refs = 1;
    if (!MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, outputId, -1, p->watch->output, 512) ||
        !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, inputId, -1, p->watch->input, 512))
        return AudioInvalid;
    p->exclusive = exclusive;
    QueryPerformanceFrequency(&p->counterFrequency);
    p->watch->removed = CreateEventW(NULL, TRUE, FALSE, NULL);
    p->ready = CreateEventW(NULL, TRUE, FALSE, NULL);
    p->startedEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
    p->start = CreateEventW(NULL, FALSE, FALSE, NULL);
    p->stop = CreateEventW(NULL, TRUE, FALSE, NULL);
    if (!p->ready || !p->startedEvent || !p->start || !p->stop || !p->watch->removed)
        return AudioFailed;
    atomic_init(&p->prepareStatus, AudioUnavailable);
    atomic_init(&p->startStatus, AudioUnavailable);
    p->worker = CreateThread(NULL, 0, runAudio, stream, 0, NULL);
    if (!p->worker)
        return AudioFailed;
    return WaitForSingleObject(p->ready, 5000) == WAIT_OBJECT_0 ? atomic_load(&p->prepareStatus) : AudioBusy;
}
int btrcPlatformAudioStart(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (p->started)
        return atomic_load(&p->startStatus) ? atomic_load(&p->startStatus) : AudioWrongState;
    p->started = 1;
    SetEvent(p->start);
    if (WaitForSingleObject(p->startedEvent, 5000) != WAIT_OBJECT_0) {
        SetEvent(p->stop);
        return AudioUnavailable;
    }
    return atomic_load(&p->startStatus);
}
int btrcPlatformAudioStop(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (!p || !p->worker)
        return AudioOK;
    SetEvent(p->stop);
    return WaitForSingleObject(p->worker, 5000) == WAIT_OBJECT_0 ? AudioOK : AudioIndeterminate;
}
int btrcPlatformAudioClose(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (!p)
        return AudioOK;
    if (btrcPlatformAudioStop(stream))
        return AudioIndeterminate;
    HANDLE handles[] = {p->worker, p->ready, p->startedEvent, p->start, p->stop};
    for (size_t i = 0; i < sizeof(handles) / sizeof(*handles); i++)
        if (handles[i])
            CloseHandle(handles[i]);
    if (p->watch)
        watchRelease(&p->watch->iface);
    free(p->ring);
    free(p->selectedInput);
    free(p->floatOutput);
    free(p);
    return AudioOK;
}
