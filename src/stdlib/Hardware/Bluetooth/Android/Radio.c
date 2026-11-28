#include "../Radio.h"
#include "../../Android/JNI.h"
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static HardwareBinding radioClass = {.lock = PTHREAD_MUTEX_INITIALIZER};

JNIEXPORT void JNICALL Java_dev_btrc_hardware_BluetoothRadio_nativeInstall(JNIEnv *env, jclass type) {
    hardwareInstall(&radioClass, env, type);
}

int btrcBluetoothRadioAvailable(void) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (!env) return 0;
    jmethodID method = (*env)->GetStaticMethodID(env, radioClass.type, "available", "()Z");
    int available = method && (*env)->CallStaticBooleanMethod(env, radioClass.type, method);
    return hardwareLeave(&call) && available;
}

long long btrcBluetoothRadioOpen(const char *name) {
    if (strcmp(name, "default") && strcmp(name, "hci0")) return -1;
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (!env) return -1;
    jmethodID method = (*env)->GetStaticMethodID(env, radioClass.type, "open", "(Ljava/lang/String;)Ldev/btrc/hardware/BluetoothRadio;");
    jstring key = method ? (*env)->NewStringUTF(env, name) : NULL;
    jobject local = key ? (*env)->CallStaticObjectMethod(env, radioClass.type, method, key) : NULL;
    jobject radio = local && !(*env)->ExceptionCheck(env) ? (*env)->NewGlobalRef(env, local) : NULL;
    return hardwareLeave(&call) && radio ? (long long)(intptr_t)radio : -1;
}

void btrcBluetoothRadioClose(long long radio) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (env) { (*env)->DeleteGlobalRef(env, (jobject)(intptr_t)radio); hardwareLeave(&call); }
}

char *btrcBluetoothRadioText(long long radio, const char *property) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (!env) return NULL;
    jmethodID method = (*env)->GetMethodID(env, radioClass.type, "text", "(Ljava/lang/String;)[B");
    jstring key = method ? (*env)->NewStringUTF(env, property) : NULL;
    jbyteArray utf8 = key ? (*env)->CallObjectMethod(env, (jobject)(intptr_t)radio, method, key) : NULL;
    char *text = NULL;
    if (utf8 && !(*env)->ExceptionCheck(env)) {
        jsize size = (*env)->GetArrayLength(env, utf8);
        text = malloc((size_t)size + 1);
        if (text) {
            (*env)->GetByteArrayRegion(env, utf8, 0, size, (jbyte *)text);
            text[size] = 0;
        }
    }
    if (!hardwareLeave(&call)) { free(text); return NULL; }
    return text;
}

int btrcBluetoothRadioFlag(long long radio, const char *property) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (!env) return 0;
    jmethodID method = (*env)->GetMethodID(env, radioClass.type, "flag", "(Ljava/lang/String;)Z");
    jstring key = method ? (*env)->NewStringUTF(env, property) : NULL;
    int value = key && (*env)->CallBooleanMethod(env, (jobject)(intptr_t)radio, method, key);
    return hardwareLeave(&call) && value;
}

int btrcBluetoothRadioSetText(long long radio, const char *property, const char *value) {
    size_t size = strlen(value);
    if (size > INT_MAX) return 0;
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (!env) return 0;
    jmethodID method = (*env)->GetMethodID(env, radioClass.type, "setText", "(Ljava/lang/String;[B)Z");
    jstring key = method ? (*env)->NewStringUTF(env, property) : NULL;
    jbyteArray bytes = key ? (*env)->NewByteArray(env, (jsize)size) : NULL;
    if (bytes) (*env)->SetByteArrayRegion(env, bytes, 0, (jsize)size, (const jbyte *)value);
    int ok = bytes && !(*env)->ExceptionCheck(env) && (*env)->CallBooleanMethod(env, (jobject)(intptr_t)radio, method, key, bytes);
    return hardwareLeave(&call) && ok;
}

int btrcBluetoothRadioDeviceFlag(long long radio, const char *address, const char *property) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&radioClass, &call);
    if (!env) return 0;
    jmethodID method = (*env)->GetMethodID(env, radioClass.type, "deviceFlag", "(Ljava/lang/String;Ljava/lang/String;)Z");
    jstring peer = method ? (*env)->NewStringUTF(env, address) : NULL;
    jstring key = peer ? (*env)->NewStringUTF(env, property) : NULL;
    int ok = key && (*env)->CallBooleanMethod(env, (jobject)(intptr_t)radio, method, peer, key);
    return hardwareLeave(&call) && ok;
}

int btrcBluetoothRadioSetFlag(long long radio, const char *property, int value) {
    (void)radio; (void)property; (void)value; return 0;
}
int btrcBluetoothRadioForget(long long radio, const char *address) { (void)radio; (void)address; return 0; }
