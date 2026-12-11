#import <AVFAudio/AVFAudio.h>
#import <AudioToolbox/AudioToolbox.h>
#import <mach/mach_time.h>
#include "../Native/DevicePrivate.h"
#include <math.h>

static atomic_flag sessionLease = ATOMIC_FLAG_INIT;

static AVAudioSessionPortDescription *portWithId(NSArray<AVAudioSessionPortDescription *> *ports, NSString *uid) {
    for (AVAudioSessionPortDescription *port in ports)
        if ([port.UID isEqualToString:uid])
            return port;
    return nil;
}

/* Notifications can already be delivering when removeObserver returns. The
   observer has its own storage and never borrows the stream or the AudioUnit. */
@interface BtrcAudioRouteObserver : NSObject {
  @public
    atomic_int fault;
}
@property(copy, nonatomic) NSString *input;
@property(copy, nonatomic) NSString *output;
- (void)routeChanged:(NSNotification *)note;
- (void)interrupted:(NSNotification *)note;
- (void)mediaLost:(NSNotification *)note;
@end
@implementation BtrcAudioRouteObserver
- (void)routeChanged:(NSNotification *)note {
    AVAudioSession *session = note.object;
    if (!portWithId(session.currentRoute.outputs, self.output) ||
        (self.input && !portWithId(session.currentRoute.inputs, self.input)))
        atomic_store(&fault, AudioMissing);
}
- (void)interrupted:(NSNotification *)note {
    if ([note.userInfo[AVAudioSessionInterruptionTypeKey] unsignedIntegerValue] == AVAudioSessionInterruptionTypeBegan)
        atomic_store(&fault, AudioUnavailable);
}
- (void)mediaLost:(NSNotification *)note {
    (void)note;
    atomic_store(&fault, AudioUnavailable);
}
- (void)dealloc {
    [_input release];
    [_output release];
    [super dealloc];
}
@end

struct BtrcPlatformAudio {
    AudioUnit unit;
    float *input;
    UInt32 maximum;
    mach_timebase_info_data_t timebase;
    BtrcAudioRouteObserver *observer;
    NSString *category, *mode;
    AVAudioSessionCategoryOptions options;
    AVAudioSessionPortDescription *preferredInput;
    double savedRate, savedDuration;
    int leased, configured, active, initialized, running, havePosition;
    unsigned long long nextFrame;
};

static int sessionError(NSError *error) {
    switch (error.code) {
    case AVAudioSessionErrorCodeInsufficientPriority:
    case AVAudioSessionErrorCodeIsBusy:
        return AudioBusy;
    case AVAudioSessionErrorCodeCannotStartRecording:
        return AudioDenied;
    case AVAudioSessionErrorCodeBadParam:
        return AudioFormat;
    default:
        return AudioUnavailable;
    }
}

static int describe(BtrcAudioInventory devices, AVAudioSession *session, AVAudioSessionPortDescription *port, int input,
                    int isDefault) {
    const char *uid = port.UID.UTF8String, *name = port.portName.UTF8String;
    if (!uid || !*uid || !name || !*name || strlen(uid) >= 512 || strlen(name) >= 512)
        return AudioOK;
    NSInteger channels = (NSInteger)port.channels.count;
    if (!channels && isDefault)
        channels = input ? session.inputNumberOfChannels : session.outputNumberOfChannels;
    if (!channels && input)
        channels = 1; /* Every advertised input port has at least one channel. */
    if (channels <= 0 || channels > 256)
        return AudioOK;
    BtrcAudioDeviceRow added = {0}, *row = &added;
    for (int i = 0; i < devices->count; ++i)
        if (!strcmp(devices->rows[i].id, uid)) {
            row = &devices->rows[i];
            break;
        }
    strcpy(row->id, uid);
    strcpy(row->name, name);
    if (input) {
        row->inputs = (int)channels;
        row->defaultInput = isDefault;
    } else {
        row->outputs = (int)channels;
        row->defaultOutput = isDefault;
    }
    double rate = session.sampleRate;
    int frames = (int)llround(rate * session.IOBufferDuration);
    if (isDefault && rate >= 8000 && rate <= 768000 && frames >= 1 && frames <= 65536) {
        row->rateCount = 1;
        row->rates[0] = row->rate = (int)llround(rate);
        /* RemoteIO may deliver a larger slice; the client block is subdivided. */
        row->minimumFrames = 1;
        row->maximumFrames = frames > 8192 ? frames : 8192;
        row->currentFrames = frames;
    }
    return row == &added ? btrcAudioAppend(devices, row) : AudioOK;
}

int btrcPlatformAudioEnumerate(BtrcAudioInventory devices) {
    @autoreleasepool {
        AVAudioSession *s = AVAudioSession.sharedInstance;
        if (!s)
            return AudioUnavailable;
        NSString *category = [[s.category copy] autorelease], *mode = [[s.mode copy] autorelease];
        AVAudioSessionCategoryOptions options = s.categoryOptions;
        NSArray *outputs = [[s.currentRoute.outputs copy] autorelease];
        NSString *defaultOutput =
            outputs.firstObject ? [(AVAudioSessionPortDescription *)outputs.firstObject UID] : nil;
        BOOL temporary = ![category isEqualToString:AVAudioSessionCategoryPlayAndRecord] &&
                         ![category isEqualToString:AVAudioSessionCategoryRecord] &&
                         ![category isEqualToString:AVAudioSessionCategoryMultiRoute] &&
                         atomic_flag_test_and_set(&sessionLease) == 0;
        NSError *error = nil;
        if (temporary && ![s setCategory:AVAudioSessionCategoryPlayAndRecord
                                    mode:AVAudioSessionModeDefault
                                 options:0
                                   error:&error]) {
            atomic_flag_clear(&sessionLease);
            return sessionError(error);
        }
        int status = AudioOK;
        AVAudioSessionRouteDescription *route = s.currentRoute;
        NSArray *inputs = s.availableInputs.count ? s.availableInputs : route.inputs;
        for (AVAudioSessionPortDescription *port in inputs) {
            status = describe(devices, s, port, 1, [route.inputs.firstObject.UID isEqual:port.UID]);
            if (status != AudioOK)
                break;
        }
        for (AVAudioSessionPortDescription *port in outputs) {
            if (status != AudioOK)
                break;
            status = describe(devices, s, port, 0, [defaultOutput isEqual:port.UID]);
        }
        if (temporary) {
            if (![s setCategory:category mode:mode options:options error:&error])
                status = sessionError(error);
            atomic_flag_clear(&sessionLease);
        }
        return status;
    }
}

static OSStatus render(void *context, AudioUnitRenderActionFlags *flags, const AudioTimeStamp *time, UInt32 bus,
                       UInt32 frames, AudioBufferList *output) {
    (void)bus;
    BtrcAudioSession stream = context;
    struct BtrcPlatformAudio *p = stream->platform;
    if (!output || output->mNumberBuffers != 1 || !output->mBuffers[0].mData ||
        output->mBuffers[0].mNumberChannels != (UInt32)stream->outputs || frames > p->maximum ||
        output->mBuffers[0].mDataByteSize < (size_t)frames * (size_t)stream->outputs * sizeof(float)) {
        if (flags)
            *flags |= kAudioUnitRenderAction_OutputIsSilence;
        if (output)
            for (UInt32 i = 0; i < output->mNumberBuffers; i++)
                if (output->mBuffers[i].mData)
                    memset(output->mBuffers[i].mData, 0, output->mBuffers[i].mDataByteSize);
        atomic_store(&stream->fault, AudioFormat);
        return noErr;
    }
    int fault = atomic_load(&p->observer->fault);
    if (fault)
        atomic_store(&stream->fault, fault);
    int valid = time && (time->mFlags & kAudioTimeStampSampleTimeValid) && time->mSampleTime >= 0 &&
                time->mSampleTime < 9007199254740992.0;
    unsigned long long frame = valid ? (unsigned long long)time->mSampleTime : p->nextFrame;
    unsigned gaps =
        p->havePosition && valid && frame == p->nextFrame ? 0 : AudioOutputGap | (stream->inputs ? AudioInputGap : 0);
    p->havePosition = valid;
    p->nextFrame = frame + frames;
    const float *samples = NULL;
    if (stream->inputs && !fault) {
        AudioBufferList input = {
            1, {{(UInt32)stream->inputs, frames * (UInt32)stream->inputs * (UInt32)sizeof(float), p->input}}};
        AudioUnitRenderActionFlags action = 0;
        if (time && AudioUnitRender(p->unit, &action, time, 1, frames, &input) == noErr &&
            input.mBuffers[0].mData == p->input &&
            input.mBuffers[0].mDataByteSize >= frames * (UInt32)stream->inputs * sizeof(float))
            samples = p->input;
        else
            gaps |= AudioInputGap;
    }
    uint64_t host = time && (time->mFlags & kAudioTimeStampHostTimeValid) ? time->mHostTime : mach_absolute_time();
    uint64_t ns = (host / p->timebase.denom) * p->timebase.numer +
                  (host % p->timebase.denom) * p->timebase.numer / p->timebase.denom;
    BtrcAudioPeriod period = {
        samples, output->mBuffers[0].mData, (int)frames, stream->inputs, stream->outputs, gaps, frame, frame, ns};
    btrcAudioRender(stream, &period);
    return noErr;
}

static OSStatus setFormat(AudioUnit unit, AudioUnitScope scope, AudioUnitElement bus, int rate, int channels) {
    UInt32 bytes = (UInt32)channels * sizeof(float);
    AudioStreamBasicDescription format = {
        rate, kAudioFormatLinearPCM, kAudioFormatFlagsNativeFloatPacked, bytes, 1, bytes, (UInt32)channels, 32, 0};
    return AudioUnitSetProperty(unit, kAudioUnitProperty_StreamFormat, scope, bus, &format, sizeof(format));
}
int btrcPlatformAudioOpen(BtrcAudioSession stream, const char *inputId, const char *outputId, int exclusive) {
    @autoreleasepool {
        if (exclusive)
            return AudioFormat;
        AVAudioSession *s = AVAudioSession.sharedInstance;
        if (stream->inputs &&
            AVAudioApplication.sharedInstance.recordPermission != AVAudioApplicationRecordPermissionGranted)
            return AudioDenied;
        struct BtrcPlatformAudio *p = stream->platform = calloc(1, sizeof(*p));
        if (!p)
            return AudioFailed;
        if (atomic_flag_test_and_set(&sessionLease))
            return AudioBusy;
        p->leased = 1;
        p->category = [s.category copy];
        p->mode = [s.mode copy];
        p->options = s.categoryOptions;
        p->preferredInput = [s.preferredInput retain];
        p->savedRate = s.preferredSampleRate;
        p->savedDuration = s.preferredIOBufferDuration;
        NSError *error = nil;
        AVAudioSessionPortDescription *selectedOutput =
            portWithId(s.currentRoute.outputs, [NSString stringWithUTF8String:outputId]);
        AVAudioSessionCategoryOptions routeOptions =
            stream->inputs && [selectedOutput.portType isEqualToString:AVAudioSessionPortBuiltInSpeaker]
                ? AVAudioSessionCategoryOptionDefaultToSpeaker
                : 0;
        if (![s setCategory:(stream->inputs ? AVAudioSessionCategoryPlayAndRecord : AVAudioSessionCategoryPlayback)
                       mode:AVAudioSessionModeDefault
                    options:routeOptions
                      error:&error])
            return sessionError(error);
        p->configured = 1;
        if (![s setPreferredSampleRate:stream->rate error:&error] ||
            ![s setPreferredIOBufferDuration:(double)stream->frames / stream->rate error:&error] ||
            ![s setActive:YES error:&error])
            return sessionError(error);
        p->active = 1;
        NSString *input = [NSString stringWithUTF8String:inputId], *output = [NSString stringWithUTF8String:outputId];
        if (stream->inputs) {
            AVAudioSessionPortDescription *port = portWithId(s.availableInputs, input);
            if (!port)
                return AudioMissing;
            if (![s setPreferredInput:port error:&error])
                return sessionError(error);
            if (!portWithId(s.currentRoute.inputs, input))
                return AudioUnavailable;
        }
        if (!portWithId(s.currentRoute.outputs, output))
            return AudioMissing;
        AudioComponentDescription desc = {kAudioUnitType_Output, kAudioUnitSubType_RemoteIO,
                                          kAudioUnitManufacturer_Apple, 0, 0};
        AudioComponent component = AudioComponentFindNext(NULL, &desc);
        if (!component || AudioComponentInstanceNew(component, &p->unit) != noErr)
            return AudioUnavailable;
        UInt32 enabled = !!stream->inputs;
        if (AudioUnitSetProperty(p->unit, kAudioOutputUnitProperty_EnableIO, kAudioUnitScope_Input, 1, &enabled,
                                 sizeof(enabled)) ||
            setFormat(p->unit, kAudioUnitScope_Input, 0, stream->rate, stream->outputs) ||
            (enabled && setFormat(p->unit, kAudioUnitScope_Output, 1, stream->rate, stream->inputs)))
            return AudioFormat;
        UInt32 bytes = sizeof(p->maximum);
        if (AudioUnitGetProperty(p->unit, kAudioUnitProperty_MaximumFramesPerSlice, kAudioUnitScope_Global, 0,
                                 &p->maximum, &bytes) ||
            !p->maximum || p->maximum > 65536 || mach_timebase_info(&p->timebase) || !p->timebase.denom)
            return AudioFormat;
        if (stream->inputs && !(p->input = calloc((size_t)p->maximum * (size_t)stream->inputs, sizeof(float))))
            return AudioFailed;
        AURenderCallbackStruct callback = {render, stream};
        if (AudioUnitSetProperty(p->unit, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &callback,
                                 sizeof(callback)) ||
            AudioUnitInitialize(p->unit))
            return AudioUnavailable;
        p->initialized = 1;
        p->observer = [BtrcAudioRouteObserver new];
        if (!p->observer)
            return AudioFailed;
        atomic_init(&p->observer->fault, 0);
        p->observer.input = stream->inputs ? input : nil;
        p->observer.output = output;
        NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
        [center addObserver:p->observer
                   selector:@selector(routeChanged:)
                       name:AVAudioSessionRouteChangeNotification
                     object:s];
        [center addObserver:p->observer
                   selector:@selector(interrupted:)
                       name:AVAudioSessionInterruptionNotification
                     object:s];
        [center addObserver:p->observer
                   selector:@selector(mediaLost:)
                       name:AVAudioSessionMediaServicesWereLostNotification
                     object:s];
        double outputSec = s.outputLatency;
        if (outputSec > 0.0)
            stream->outputLatencyFrames = (int)llround(outputSec * (double)stream->rate);
        if (stream->inputs) {
            double inputSec = s.inputLatency;
            if (inputSec > 0.0)
                stream->inputLatencyFrames = (int)llround(inputSec * (double)stream->rate);
        }
        double ioSec = s.IOBufferDuration;
        if (ioSec > 0.0) {
            int ioFrames = (int)llround(ioSec * (double)stream->rate);
            if (ioFrames > stream->frames)
                stream->safetyOffsetFrames = ioFrames - stream->frames;
        }
        return AudioOK;
    }
}
int btrcPlatformAudioStart(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (!p || !p->initialized || p->running)
        return AudioWrongState;
    int fault = atomic_load(&p->observer->fault);
    if (fault)
        return fault;
    if (AudioOutputUnitStart(p->unit))
        return AudioUnavailable;
    p->running = 1;
    return AudioOK;
}
int btrcPlatformAudioStop(BtrcAudioSession stream) {
    struct BtrcPlatformAudio *p = stream->platform;
    if (!p || !p->running)
        return AudioOK;
    if (AudioOutputUnitStop(p->unit))
        return AudioIndeterminate;
    p->running = 0;
    int fault = atomic_load(&p->observer->fault);
    if (fault)
        atomic_store(&stream->fault, fault);
    return AudioOK;
}
int btrcPlatformAudioClose(BtrcAudioSession stream) {
    @autoreleasepool {
        struct BtrcPlatformAudio *p = stream->platform;
        if (!p)
            return AudioOK;
        if (btrcPlatformAudioStop(stream) != AudioOK)
            return AudioIndeterminate;
        if (p->initialized && AudioUnitUninitialize(p->unit))
            return AudioIndeterminate;
        if (p->unit && AudioComponentInstanceDispose(p->unit))
            return AudioIndeterminate;
        if (p->observer)
            [NSNotificationCenter.defaultCenter removeObserver:p->observer];
        [p->observer release];
        AVAudioSession *s = AVAudioSession.sharedInstance;
        BOOL restored = YES;
        if (p->configured) {
            if (p->active && ![s setActive:NO
                                 withOptions:AVAudioSessionSetActiveOptionNotifyOthersOnDeactivation
                                       error:NULL])
                restored = NO;
            if (![s setCategory:p->category mode:p->mode options:p->options error:NULL])
                restored = NO;
            if (p->preferredInput && ![s setPreferredInput:p->preferredInput error:NULL])
                restored = NO;
            if (p->savedRate > 0 && ![s setPreferredSampleRate:p->savedRate error:NULL])
                restored = NO;
            if (p->savedDuration > 0 && ![s setPreferredIOBufferDuration:p->savedDuration error:NULL])
                restored = NO;
        }
        [p->category release];
        [p->mode release];
        [p->preferredInput release];
        free(p->input);
        if (p->leased)
            atomic_flag_clear(&sessionLease);
        free(p);
        stream->platform = NULL;
        return restored ? AudioOK : AudioIndeterminate;
    }
}
