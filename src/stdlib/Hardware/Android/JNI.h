#ifndef BTRC_HARDWARE_ANDROID_JNI_H
#define BTRC_HARDWARE_ANDROID_JNI_H
#include <jni.h>
#include <pthread.h>

/* Each hardware package installs its class on the app's class-loader thread.
 * Native callers may then enter it from any attached or unattached thread. */
typedef struct {
    pthread_mutex_t lock;
    JavaVM *vm;
    jclass type;
} HardwareBinding;

typedef struct {
    JNIEnv *env;
    HardwareBinding *binding;
    int attached;
} HardwareCall;

static inline void hardwareInstall(HardwareBinding *binding, JNIEnv *env, jclass type) {
    pthread_mutex_lock(&binding->lock);
    if (!binding->type && (*env)->GetJavaVM(env, &binding->vm) == JNI_OK) {
        binding->type = (*env)->NewGlobalRef(env, type);
    }
    pthread_mutex_unlock(&binding->lock);
}

static inline JNIEnv *hardwareEnter(HardwareBinding *binding, HardwareCall *call) {
    pthread_mutex_lock(&binding->lock);
    jclass type = binding->type;
    pthread_mutex_unlock(&binding->lock);
    if (!type) return NULL;
    call->binding = binding;
    JavaVM *vm = binding->vm;
    jint status = (*vm)->GetEnv(vm, (void **)&call->env, JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        status = (*vm)->AttachCurrentThread(vm, &call->env, NULL);
        call->attached = status == JNI_OK;
    }
    if (status != JNI_OK) return NULL;
    if ((*call->env)->PushLocalFrame(call->env, 12) != JNI_OK) {
        (*call->env)->ExceptionClear(call->env);
        if (call->attached) (*vm)->DetachCurrentThread(vm);
        return NULL;
    }
    return call->env;
}

static inline int hardwareLeave(HardwareCall *call) {
    JNIEnv *env = call->env;
    int ok = !(*env)->ExceptionCheck(env);
    if (!ok) (*env)->ExceptionClear(env);
    (*env)->PopLocalFrame(env, NULL);
    if (call->attached) (*call->binding->vm)->DetachCurrentThread(call->binding->vm);
    return ok;
}
#endif
