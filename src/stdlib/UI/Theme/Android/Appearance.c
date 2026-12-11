/* The Android appearance settings through dev.btrc.theme.Appearance: see
 * Appearance.h. The Java class calls nativeInstall once from the activity,
 * so its class is held here for calls from the program's own threads, and
 * nativeChanged on the UI thread for each change it counts. */
#include "Appearance.h"

#include <jni.h>
#include <pthread.h>
#include <stdatomic.h>

static struct {
    pthread_mutex_t lock;
    JavaVM *vm;
    jclass type;
} bridge = {.lock = PTHREAD_MUTEX_INITIALIZER};
static atomic_uint changes;

typedef struct Call {
    JNIEnv *env;
    int attached;
} Call;

JNIEXPORT void JNICALL Java_dev_btrc_theme_Appearance_nativeInstall(JNIEnv *env, jclass type) {
    pthread_mutex_lock(&bridge.lock);
    if (!bridge.type && (*env)->GetJavaVM(env, &bridge.vm) == JNI_OK) bridge.type = (*env)->NewGlobalRef(env, type);
    pthread_mutex_unlock(&bridge.lock);
}

JNIEXPORT void JNICALL Java_dev_btrc_theme_Appearance_nativeChanged(JNIEnv *env, jclass type) {
    (void)env;
    (void)type;
    atomic_fetch_add(&changes, 1u);
}

/* Enters the VM from any thread; NULL until the activity has installed the class. */
static JNIEnv *enter(Call *call, jclass *type) {
    pthread_mutex_lock(&bridge.lock);
    *type = bridge.type;
    pthread_mutex_unlock(&bridge.lock);
    if (!*type) return NULL;
    JavaVM *vm = bridge.vm;
    jint status = (*vm)->GetEnv(vm, (void **)&call->env, JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        status = (*vm)->AttachCurrentThread(vm, &call->env, NULL);
        call->attached = status == JNI_OK;
    }
    if (status != JNI_OK) return NULL;
    if ((*call->env)->PushLocalFrame(call->env, 4) != JNI_OK) {
        (*call->env)->ExceptionClear(call->env);
        if (call->attached) (*vm)->DetachCurrentThread(vm);
        return NULL;
    }
    return call->env;
}

static void leave(Call *call) {
    JNIEnv *env = call->env;
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    (*env)->PopLocalFrame(env, NULL);
    if (call->attached) (*bridge.vm)->DetachCurrentThread(bridge.vm);
}

/* A static method of no arguments returning boolean (Z) or int (I); 0 when
 * the class is not installed or the call throws. */
static jint callStatic(const char *name, const char *signature) {
    Call call = {0};
    jclass type;
    JNIEnv *env = enter(&call, &type);
    if (!env) return 0;
    jint result = 0;
    jmethodID method = (*env)->GetStaticMethodID(env, type, name, signature);
    if (method) {
        if (signature[2] == 'Z') {
            result = (*env)->CallStaticBooleanMethod(env, type, method) ? 1 : 0;
        } else {
            result = (*env)->CallStaticIntMethod(env, type, method);
        }
        if ((*env)->ExceptionCheck(env)) result = 0;
    }
    leave(&call);
    return result;
}

bool btrcAndroidAppearanceDark(void) {
    return callStatic("dark", "()Z") != 0;
}

uint32_t btrcAndroidAppearanceAccent(void) {
    return (uint32_t)callStatic("accent", "()I");
}

bool btrcAndroidAppearanceHighContrast(void) {
    return callStatic("highContrast", "()Z") != 0;
}

uint32_t btrcAndroidAppearanceChanges(void) {
    return atomic_load(&changes);
}
