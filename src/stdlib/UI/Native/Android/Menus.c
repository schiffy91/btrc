#include "AndroidShimPrivate.h"
#include "../Shim/Menu.h"
#include <limits.h>

_Static_assert(BTRC_SHIM_EVENT_MENU_CHOSEN == 42 && BTRC_SHIM_EVENT_MENU_DISMISSED == 43, "ShimMenus.java menu events");

/* NewStringUTF takes modified UTF-8. Menu titles are standard UTF-8, including non-BMP characters. */
static jstring menuText(JNIEnv *env, jclass strings, jmethodID constructor, jstring utf8, const char *text) {
    size_t length = strlen(text);
    if (length > INT_MAX) return NULL;
    jbyteArray bytes = (*env)->NewByteArray(env, (jsize)length);
    if (!bytes) return NULL;
    (*env)->SetByteArrayRegion(env, bytes, 0, (jsize)length, (const jbyte *)text);
    jstring result = (*env)->ExceptionCheck(env) ? NULL : (*env)->NewObject(env, strings, constructor, bytes, utf8);
    (*env)->DeleteLocalRef(env, bytes);
    return result;
}

bool btrcShimHasMenuBar(void) { return true; }
bool btrcShimHasContextMenus(void) { return true; }

bool btrcShimMenuPresent(BtrcShimMenu *menu, BtrcShimWindow *window, double x, double y) {
    if (!menu || (!menu->bar && !window) || menu->count > INT_MAX / 6) return false;
    JNIEnv *env = btrcAndroidEnv();
    jclass shim = btrcAndroidShimClass();
    if (!env || !shim || (*env)->PushLocalFrame(env, 12) < 0) return false;
    bool ok = false;
    jclass strings = (*env)->FindClass(env, "java/lang/String");
    jmethodID make = strings ? (*env)->GetMethodID(env, strings, "<init>", "([BLjava/lang/String;)V") : NULL;
    jstring utf8 = make ? (*env)->NewStringUTF(env, "UTF-8") : NULL;
    jintArray values = utf8 ? (*env)->NewIntArray(env, menu->count * 6) : NULL;
    jobjectArray labels = values ? (*env)->NewObjectArray(env, menu->count * 3, strings, NULL) : NULL;
    if (!labels) goto done;
    for (int i = 0; i < menu->count; i++) {
        const BtrcShimMenuItem *item = &menu->items[i];
        jint fields[] = {item->parent, item->kind, item->id, item->enabled, item->checked, (jint)item->modifiers};
        (*env)->SetIntArrayRegion(env, values, i * 6, 6, fields);
        if ((*env)->ExceptionCheck(env)) goto done;
        const char *texts[] = {item->title, item->key, item->shortcut};
        for (int n = 0; n < 3; n++) {
            jstring label = menuText(env, strings, make, utf8, texts[n]);
            if (!label) goto done;
            (*env)->SetObjectArrayElement(env, labels, i * 3 + n, label);
            (*env)->DeleteLocalRef(env, label);
            if ((*env)->ExceptionCheck(env)) goto done;
        }
    }
    jmethodID show = btrcAndroidMethod(env, shim, "presentMenu", "(IZIDD[I[Ljava/lang/String;)Z");
    ok = (*env)->CallStaticBooleanMethod(env, shim, show, (jint)menu->token, (jboolean)menu->bar,
                    (jint)(window ? window->id : 0), (jdouble)x, (jdouble)y, values, labels) == JNI_TRUE;
done:
    if (btrcAndroidFailed(env)) ok = false;
    (*env)->PopLocalFrame(env, NULL);
    if (ok) menu->platform = menu;
    return ok;
}

void btrcShimMenuDismiss(BtrcShimMenu *menu) {
    if (!menu || !menu->platform) return;
    menu->platform = NULL;
    JNIEnv *env = btrcAndroidEnv();
    jclass shim = btrcAndroidShimClass();
    if (!env || !shim) return;
    jmethodID close = btrcAndroidMethod(env, shim, "dismissMenu", "(I)V");
    (*env)->CallStaticVoidMethod(env, shim, close, (jint)menu->token);
    btrcAndroidFailed(env);
}
