#include "AudioManager.h"
#include "AAudioPrivate.h"
#include <pthread.h>
#include <stdio.h>

static pthread_mutex_t applicationLock = PTHREAD_MUTEX_INITIALIZER;
static JavaVM *applicationVM;
static jobject application;
static int attach(JavaVM *vm, JNIEnv **env, int *ours) {
    *ours = 0;
    jint status = (*vm)->GetEnv(vm, (void **)env, JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        if ((*vm)->AttachCurrentThread(vm, env, NULL) != JNI_OK)
            return 0;
        *ours = 1;
    } else if (status != JNI_OK)
        return 0;
    return 1;
}
static int clearException(JNIEnv *env) {
    if (!(*env)->ExceptionCheck(env))
        return 0;
    (*env)->ExceptionClear(env);
    return 1;
}
int btrcAudioAndroidInstall(JavaVM *vm, jobject context) {
    if (!vm || !context)
        return AudioInvalid;
    JNIEnv *env = NULL;
    int ours = 0;
    if (!attach(vm, &env, &ours))
        return AudioUnavailable;
    int status = AudioUnavailable;
    if ((*env)->PushLocalFrame(env, 4) == JNI_OK) {
        jclass cls = (*env)->FindClass(env, "android/content/Context");
        jmethodID method =
            cls ? (*env)->GetMethodID(env, cls, "getApplicationContext", "()Landroid/content/Context;") : NULL;
        jobject app = method ? (*env)->CallObjectMethod(env, context, method) : NULL;
        if (app && !clearException(env)) {
            pthread_mutex_lock(&applicationLock);
            if (!application) {
                application = (*env)->NewGlobalRef(env, app);
                if (application)
                    applicationVM = vm;
            }
            status = application && vm == applicationVM ? AudioOK : AudioFailed;
            pthread_mutex_unlock(&applicationLock);
        }
        (*env)->PopLocalFrame(env, NULL);
    }
    clearException(env);
    if (ours)
        (*vm)->DetachCurrentThread(vm);
    return status;
}
static JavaVM *vmForControl(void) {
    pthread_mutex_lock(&applicationLock);
    JavaVM *vm = applicationVM;
    pthread_mutex_unlock(&applicationLock);
    return vm;
}
static int granted(JNIEnv *env) {
    jclass cls = (*env)->FindClass(env, "android/content/Context");
    jmethodID method = cls ? (*env)->GetMethodID(env, cls, "checkSelfPermission", "(Ljava/lang/String;)I") : NULL;
    jstring name = method ? (*env)->NewStringUTF(env, "android.permission.RECORD_AUDIO") : NULL;
    if (!name)
        return 0;
    int result = (*env)->CallIntMethod(env, application, method, name);
    return !clearException(env) && result == 0;
}
int btrcAudioAndroidCanRecord(void) {
    JavaVM *vm = vmForControl();
    JNIEnv *env = NULL;
    int ours = 0, result = 0;
    if (!vm || !attach(vm, &env, &ours))
        return 0;
    if ((*env)->PushLocalFrame(env, 4) == JNI_OK) {
        result = granted(env);
        (*env)->PopLocalFrame(env, NULL);
    }
    clearException(env);
    if (ours)
        (*vm)->DetachCurrentThread(vm);
    return result;
}
typedef struct {
    jmethodID id, product, input, output, channels, rates, toString, bytes;
} DeviceMethods;
static int copyProduct(JNIEnv *env, jobject info, const DeviceMethods *m, char out[512]) {
    jobject title = (*env)->CallObjectMethod(env, info, m->product);
    if (!title || clearException(env))
        return 0;
    jstring text = (*env)->CallObjectMethod(env, title, m->toString);
    if (!text || clearException(env))
        return 0;
    jstring utf8 = (*env)->NewStringUTF(env, "UTF-8");
    if (!utf8)
        return 0;
    jbyteArray bytes = (*env)->CallObjectMethod(env, text, m->bytes, utf8);
    if (!bytes || clearException(env))
        return 0;
    jsize size = (*env)->GetArrayLength(env, bytes);
    if (size <= 0 || size >= 512)
        return 0;
    (*env)->GetByteArrayRegion(env, bytes, 0, size, (jbyte *)out);
    out[size] = 0;
    return !clearException(env) && !memchr(out, 0, (size_t)size);
}
static void insertRate(BtrcAudioDeviceRow *row, int rate) {
    if (rate < 8000 || rate > 768000 || row->rateCount == 64)
        return;
    int at = 0;
    while (at < row->rateCount && row->rates[at] < rate)
        ++at;
    if (at < row->rateCount && row->rates[at] == rate)
        return;
    memmove(row->rates + at + 1, row->rates + at, (size_t)(row->rateCount - at) * sizeof(int));
    row->rates[at] = rate;
    row->rateCount++;
}
static int describe(JNIEnv *env, jobject info, const DeviceMethods *m, BtrcAudioInventory devices,
                    struct BtrcAAudioRoute defaultIn, struct BtrcAAudioRoute defaultOut, int record) {
    int id = (*env)->CallIntMethod(env, info, m->id);
    if (clearException(env) || id <= 0)
        return AudioUnavailable;
    int input = (*env)->CallBooleanMethod(env, info, m->input);
    if (clearException(env))
        return AudioUnavailable;
    int output = (*env)->CallBooleanMethod(env, info, m->output);
    if (clearException(env))
        return AudioUnavailable;
    if (!input && !output)
        return AudioOK;
    BtrcAudioDeviceRow row = {0};
    snprintf(row.id, sizeof(row.id), "aaudio:%d", id);
    if (!copyProduct(env, info, m, row.name)) {
        clearException(env);
        strcpy(row.name, row.id);
    }
    row.defaultInput = input && defaultIn.id == id;
    row.defaultOutput = output && defaultOut.id == id;
    struct BtrcAAudioRoute route = row.defaultOutput  ? defaultOut
                                   : row.defaultInput ? defaultIn
                                                      : (struct BtrcAAudioRoute){0};
    if (!route.id && (output || record))
        route = btrcAAudioProbe(output ? AAUDIO_DIRECTION_OUTPUT : AAUDIO_DIRECTION_INPUT, id);
    if (route.id != id)
        route = (struct BtrcAAudioRoute){0};
    jintArray counts = (*env)->CallObjectMethod(env, info, m->channels);
    if (!counts || clearException(env))
        return AudioUnavailable;
    int channels = route.channels;
    if (channels <= 0 || channels > 256) {
        channels = 0;
        jsize n = (*env)->GetArrayLength(env, counts);
        for (jsize i = 0; i < n; i++) {
            jint count = 0;
            (*env)->GetIntArrayRegion(env, counts, i, 1, &count);
            if (clearException(env))
                return AudioUnavailable;
            if (count > channels && count <= 256)
                channels = count;
        }
    }
    /* An empty channel count array denotes arbitrary counts. */
    if (!channels)
        channels = output ? 2 : 1;
    row.inputs = input ? channels : 0;
    row.outputs = output ? channels : 0;
    if (route.rate >= 8000 && route.rate <= 768000 && route.burst > 0 && route.burst <= 65536) {
        row.rate = route.rate;
        row.currentFrames = route.burst;
        row.minimumFrames = 1;
        row.maximumFrames = route.burst > 8192 ? route.burst : 8192;
        insertRate(&row, route.rate);
        jintArray rates = (*env)->CallObjectMethod(env, info, m->rates);
        if (!rates || clearException(env))
            return AudioUnavailable;
        jsize rateLen = (*env)->GetArrayLength(env, rates);
        if (rateLen == 0) {
            /* Per Android AudioDeviceInfo.getSampleRates(), an empty array denotes arbitrary rates. */
            static const int standardRates[] = {8000, 11025, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000};
            for (size_t i = 0; i < sizeof(standardRates) / sizeof(*standardRates); i++)
                insertRate(&row, standardRates[i]);
        } else {
            for (jsize i = 0; i < rateLen && row.rateCount < 64; i++) {
                jint rate;
                (*env)->GetIntArrayRegion(env, rates, i, 1, &rate);
                if (clearException(env))
                    return AudioUnavailable;
                insertRate(&row, rate);
            }
        }
    }
    return btrcAudioAppend(devices, &row);
}
static int enumerate(JNIEnv *env, BtrcAudioInventory devices) {
    jclass ctx = (*env)->FindClass(env, "android/content/Context");
    if (!ctx)
        return AudioUnavailable;
    jmethodID service = (*env)->GetMethodID(env, ctx, "getSystemService", "(Ljava/lang/String;)Ljava/lang/Object;");
    if (!service)
        return AudioUnavailable;
    jstring audio = (*env)->NewStringUTF(env, "audio");
    if (!audio)
        return AudioFailed;
    jobject manager = (*env)->CallObjectMethod(env, application, service, audio);
    if (!manager || clearException(env))
        return AudioUnavailable;
    jclass managerClass = (*env)->GetObjectClass(env, manager);
    if (!managerClass)
        return AudioUnavailable;
    jmethodID getDevices = (*env)->GetMethodID(env, managerClass, "getDevices", "(I)[Landroid/media/AudioDeviceInfo;");
    if (!getDevices)
        return AudioUnavailable;
    jobjectArray list = (*env)->CallObjectMethod(env, manager, getDevices, (jint)3 /* GET_DEVICES_ALL */);
    if (!list || clearException(env))
        return AudioUnavailable;
    jclass info = (*env)->FindClass(env, "android/media/AudioDeviceInfo");
    if (!info)
        return AudioUnavailable;
    jclass sequence = (*env)->FindClass(env, "java/lang/CharSequence");
    if (!sequence)
        return AudioUnavailable;
    jclass string = (*env)->FindClass(env, "java/lang/String");
    if (!string)
        return AudioUnavailable;
    DeviceMethods m;
#define METHOD(field, cls, name, sig)                                                                                  \
    if (!(m.field = (*env)->GetMethodID(env, cls, name, sig)))                                                         \
    return AudioUnavailable
    METHOD(id, info, "getId", "()I");
    METHOD(input, info, "isSource", "()Z");
    METHOD(output, info, "isSink", "()Z");
    METHOD(product, info, "getProductName", "()Ljava/lang/CharSequence;");
    METHOD(channels, info, "getChannelCounts", "()[I");
    METHOD(rates, info, "getSampleRates", "()[I");
    METHOD(toString, sequence, "toString", "()Ljava/lang/String;");
    METHOD(bytes, string, "getBytes", "(Ljava/lang/String;)[B");
#undef METHOD
    int record = granted(env);
    struct BtrcAAudioRoute output = btrcAAudioProbe(AAUDIO_DIRECTION_OUTPUT, AAUDIO_UNSPECIFIED);
    struct BtrcAAudioRoute input =
        record ? btrcAAudioProbe(AAUDIO_DIRECTION_INPUT, AAUDIO_UNSPECIFIED) : (struct BtrcAAudioRoute){0};
    int status = AudioOK;
    jsize count = (*env)->GetArrayLength(env, list);
    for (jsize i = 0; !status && i < count; i++) {
        if ((*env)->PushLocalFrame(env, 12) != JNI_OK)
            return AudioFailed;
        jobject device = (*env)->GetObjectArrayElement(env, list, i);
        status = device ? describe(env, device, &m, devices, input, output, record) : AudioUnavailable;
        (*env)->PopLocalFrame(env, NULL);
    }
    return status;
}
int btrcPlatformAudioEnumerate(BtrcAudioInventory devices) {
    int status = btrcAAudioAvailable();
    if (status)
        return status;
    JavaVM *vm = vmForControl();
    JNIEnv *env = NULL;
    int ours = 0;
    if (!vm || !attach(vm, &env, &ours))
        return AudioUnavailable;
    status = AudioFailed;
    if ((*env)->PushLocalFrame(env, 24) == JNI_OK) {
        status = enumerate(env, devices);
        (*env)->PopLocalFrame(env, NULL);
    }
    if (clearException(env))
        status = AudioUnavailable;
    if (ours)
        (*vm)->DetachCurrentThread(vm);
    return status;
}
