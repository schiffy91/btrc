#include "AndroidLocale.h"

#include <jni.h>
#include <stdlib.h>
#include <string.h>
#include <sys/system_properties.h>

static JavaVM *g_btrc_platform_android_vm = NULL;

void btrcPlatformAdoptAndroidVM(JavaVM *vm) {
	g_btrc_platform_android_vm = vm;
}

static size_t btrcAndroidAppendTag(char *buf, size_t cap, size_t used, const char *tag) {
	if (tag == NULL || tag[0] == '\0') { return used; }
	size_t tlen = strlen(tag);
	size_t need = tlen + (used > 0u ? 1u : 0u);
	if (used + need + 1u > cap) { return used; }
	if (used > 0u) { buf[used++] = '\n'; }
	memcpy(buf + used, tag, tlen);
	used += tlen;
	buf[used] = '\0';
	return used;
}

size_t btrcAndroidPreferredLanguages(char *buf, size_t cap) {
	if (buf == NULL || cap == 0u) { return 0u; }
	buf[0] = '\0';
	size_t used = 0u;

	if (g_btrc_platform_android_vm != NULL) {
		JNIEnv *env = NULL;
		int attached = 0;
		jint st = (*g_btrc_platform_android_vm)->GetEnv(g_btrc_platform_android_vm, (void **)&env, JNI_VERSION_1_6);
		if (st == JNI_EDETACHED) {
			if ((*g_btrc_platform_android_vm)->AttachCurrentThread(g_btrc_platform_android_vm, &env, NULL) == JNI_OK) {
				attached = 1;
			}
		}
		if (env != NULL) {
			jclass llCls = (*env)->FindClass(env, "android/os/LocaleList");
			if (llCls != NULL) {
				jmethodID getDef = (*env)->GetStaticMethodID(env, llCls, "getAdjustedDefault", "()Landroid/os/LocaleList;");
				jmethodID toTags = (*env)->GetMethodID(env, llCls, "toLanguageTags", "()Ljava/lang/String;");
				if (getDef != NULL && toTags != NULL) {
					jobject listObj = (*env)->CallStaticObjectMethod(env, llCls, getDef);
					if (listObj != NULL) {
						jstring jtags = (jstring)(*env)->CallObjectMethod(env, listObj, toTags);
						if (jtags != NULL) {
							const char *utf = (*env)->GetStringUTFChars(env, jtags, NULL);
							if (utf != NULL) {
								const char *p = utf;
								while (*p != '\0') {
									const char *comma = strchr(p, ',');
									size_t segLen = comma != NULL ? (size_t)(comma - p) : strlen(p);
									char tmp[128];
									if (segLen > 0u && segLen < sizeof(tmp)) {
										memcpy(tmp, p, segLen);
										tmp[segLen] = '\0';
										used = btrcAndroidAppendTag(buf, cap, used, tmp);
									}
									if (comma == NULL) { break; }
									p = comma + 1;
								}
								(*env)->ReleaseStringUTFChars(env, jtags, utf);
							}
							(*env)->DeleteLocalRef(env, jtags);
						}
						(*env)->DeleteLocalRef(env, listObj);
					}
				}
				(*env)->DeleteLocalRef(env, llCls);
			}
			if ((*env)->ExceptionCheck(env)) { (*env)->ExceptionClear(env); }
			if (attached) { (*g_btrc_platform_android_vm)->DetachCurrentThread(g_btrc_platform_android_vm); }
		}
	}

	if (used == 0u) {
		char prop[PROP_VALUE_MAX];
		if (__system_property_get("persist.sys.locale", prop) > 0) {
			used = btrcAndroidAppendTag(buf, cap, used, prop);
		} else if (__system_property_get("ro.product.locale", prop) > 0) {
			used = btrcAndroidAppendTag(buf, cap, used, prop);
		}
	}
	if (used == 0u) {
		const char *lcAll = getenv("LC_ALL");
		const char *lang = getenv("LANG");
		if (lcAll != NULL && lcAll[0] != '\0') { used = btrcAndroidAppendTag(buf, cap, used, lcAll); }
		if (lang != NULL && lang[0] != '\0') { used = btrcAndroidAppendTag(buf, cap, used, lang); }
	}
	return used;
}
