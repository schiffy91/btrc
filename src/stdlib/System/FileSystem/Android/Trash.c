#include "../Trash.h"
#include <jni.h>
#include <limits.h>
#include <pthread.h>
#include <string.h>

static pthread_mutex_t bindingLock = PTHREAD_MUTEX_INITIALIZER;
static JavaVM *machine;
static jclass provider;
static jmethodID move;

JNIEXPORT void JNICALL Java_dev_btrc_filesystem_MediaTrash_nativeInstall(JNIEnv *env, jclass type) {
    pthread_mutex_lock(&bindingLock);
    if (!provider) {
        jmethodID method = (*env)->GetStaticMethodID(env, type, "move", "([B)[B");
        JavaVM *vm = NULL;
        if (method && (*env)->GetJavaVM(env, &vm) == JNI_OK) {
            jclass owner = (*env)->NewGlobalRef(env, type);
            if (owner) {
                machine = vm;
                move = method;
                provider = owner;
            }
        }
    }
    pthread_mutex_unlock(&bindingLock);
}

static char *copyBytes(JNIEnv *env, jbyteArray bytes) {
    if (!bytes) return NULL;
    jsize n = (*env)->GetArrayLength(env, bytes);
    char *text = malloc((size_t)n + 1);
    if (text) {
        (*env)->GetByteArrayRegion(env, bytes, 0, n, (jbyte *)text);
        text[n] = 0;
    }
    return text;
}

static char *exceptionText(JNIEnv *env, jthrowable failure) {
    jclass type = (*env)->GetObjectClass(env, failure);
    jmethodID show = type ? (*env)->GetMethodID(env, type, "toString", "()Ljava/lang/String;") : NULL;
    jstring message = show ? (*env)->CallObjectMethod(env, failure, show) : NULL;
    if ((*env)->ExceptionCheck(env) || !message) return NULL;
    jclass string = (*env)->GetObjectClass(env, message);
    jmethodID bytes = string ? (*env)->GetMethodID(env, string, "getBytes", "(Ljava/lang/String;)[B") : NULL;
    jstring utf8 = bytes ? (*env)->NewStringUTF(env, "UTF-8") : NULL;
    jbyteArray encoded = utf8 ? (*env)->CallObjectMethod(env, message, bytes, utf8) : NULL;
    if ((*env)->ExceptionCheck(env)) return NULL;
    return copyBytes(env, encoded);
}

BtrcTrashResult btrcMoveToTrash(const char *path) {
    BtrcTrashResult result = calloc(1, sizeof *result);
    if (!result) return NULL;
    pthread_mutex_lock(&bindingLock);
    JavaVM *vm = machine;
    jclass type = provider;
    jmethodID method = move;
    pthread_mutex_unlock(&bindingLock);
    if (!type) {
        result->fallback = "Install dev.btrc.filesystem.MediaTrash with an Android Context before using MediaStore";
        return result;
    }
    size_t length = strlen(path);
    if (length > INT_MAX) { result->fallback = "Android path is too long"; return result; }
    JNIEnv *env = NULL;
    jint status = (*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6);
    int attached = 0;
    if (status == JNI_EDETACHED) {
        status = (*vm)->AttachCurrentThread(vm, &env, NULL);
        attached = status == JNI_OK;
    }
    if (status != JNI_OK) { result->fallback = "Could not attach to the Android VM"; return result; }
    if ((*env)->PushLocalFrame(env, 16) < 0) {
        (*env)->ExceptionClear(env);
        result->fallback = "Could not allocate Android JNI references";
    } else {
        jbyteArray bytes = (*env)->NewByteArray(env, (jsize)length);
        if (bytes) (*env)->SetByteArrayRegion(env, bytes, 0, (jsize)length, (const jbyte *)path);
        if (!(*env)->ExceptionCheck(env)) {
            jbyteArray destination = (*env)->CallStaticObjectMethod(env, type, method, bytes);
            if (!(*env)->ExceptionCheck(env)) result->destination = copyBytes(env, destination);
        }
        if ((*env)->ExceptionCheck(env)) {
            jthrowable failure = (*env)->ExceptionOccurred(env);
            (*env)->ExceptionClear(env);
            result->fallback = "MediaStore could not trash the item";
            result->message = exceptionText(env, failure);
            if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
        }
        (*env)->PopLocalFrame(env, NULL);
    }
    if (attached) (*vm)->DetachCurrentThread(vm);
    return result;
}
