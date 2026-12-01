#include "AppDirectories.h"
#if defined(__ANDROID__)
#include <jni.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

static pthread_mutex_t dirLock = PTHREAD_MUTEX_INITIALIZER;
static JavaVM* dirVm = NULL;
static jobject dirContext = NULL;

JNIEXPORT void JNICALL Java_dev_btrc_filesystem_ApplicationDirectories_nativeInstall(JNIEnv* env, jclass cls, jobject context) {
	(void)cls;
	if (!env || !context) { return; }
	pthread_mutex_lock(&dirLock);
	JavaVM* vm = NULL;
	if ((*env)->GetJavaVM(env, &vm) == JNI_OK) {
		jobject ref = (*env)->NewGlobalRef(env, context);
		if (ref != NULL) {
			if (dirContext != NULL) { (*env)->DeleteGlobalRef(env, dirContext); }
			dirVm = vm;
			dirContext = ref;
		}
	}
	pthread_mutex_unlock(&dirLock);
}

static int queryFileDir(JNIEnv* env, jobject ctx, const char* methodName, char* out, size_t cap) {
	jclass ctxCls = (*env)->GetObjectClass(env, ctx);
	if (!ctxCls) { return 0; }
	jmethodID mid = (*env)->GetMethodID(env, ctxCls, methodName, "()Ljava/io/File;");
	(*env)->DeleteLocalRef(env, ctxCls);
	if (!mid || (*env)->ExceptionCheck(env)) { (*env)->ExceptionClear(env); return 0; }
	jobject fileObj = (*env)->CallObjectMethod(env, ctx, mid);
	if (!fileObj || (*env)->ExceptionCheck(env)) { (*env)->ExceptionClear(env); return 0; }
	jclass fileCls = (*env)->GetObjectClass(env, fileObj);
	jmethodID getAbs = fileCls ? (*env)->GetMethodID(env, fileCls, "getAbsolutePath", "()Ljava/lang/String;") : NULL;
	if (fileCls) { (*env)->DeleteLocalRef(env, fileCls); }
	if (!getAbs) { (*env)->DeleteLocalRef(env, fileObj); return 0; }
	jstring pathStr = (jstring)(*env)->CallObjectMethod(env, fileObj, getAbs);
	(*env)->DeleteLocalRef(env, fileObj);
	if (!pathStr || (*env)->ExceptionCheck(env)) { (*env)->ExceptionClear(env); return 0; }
	const char* utf = (*env)->GetStringUTFChars(env, pathStr, NULL);
	int rc = 0;
	if (utf != NULL) {
		size_t n = strlen(utf);
		if (n + 1u > cap) {
			rc = -1;
		} else {
			memcpy(out, utf, n + 1u);
			rc = 1;
		}
		(*env)->ReleaseStringUTFChars(env, pathStr, utf);
	}
	(*env)->DeleteLocalRef(env, pathStr);
	return rc;
}

int btrcAndroidResolveAppDirs(char* stateOut, size_t stateCap, char* cacheOut, size_t cacheCap, char* configOut, size_t configCap) {
	if (!stateOut || !cacheOut || !configOut || stateCap == 0 || cacheCap == 0 || configCap == 0) { return 0; }
	pthread_mutex_lock(&dirLock);
	JavaVM* vm = dirVm;
	jobject ctx = dirContext;
	pthread_mutex_unlock(&dirLock);
	if (!vm || !ctx) {
		const char* filesEnv = getenv("BTRC_ANDROID_FILES_DIR");
		const char* cacheEnv = getenv("BTRC_ANDROID_CACHE_DIR");
		const char* configEnv = getenv("BTRC_ANDROID_CONFIG_DIR");
		if (filesEnv && filesEnv[0] == '/' && cacheEnv && cacheEnv[0] == '/') {
			const char* cfg = (configEnv && configEnv[0] == '/') ? configEnv : filesEnv;
			if (strlen(filesEnv) + 1u > stateCap || strlen(cacheEnv) + 1u > cacheCap || strlen(cfg) + 1u > configCap) { return -1; }
			strcpy(stateOut, filesEnv);
			strcpy(cacheOut, cacheEnv);
			strcpy(configOut, cfg);
			return 1;
		}
		return 0;
	}
	JNIEnv* env = NULL;
	bool attached = false;
	jint st = (*vm)->GetEnv(vm, (void**)&env, JNI_VERSION_1_6);
	if (st == JNI_EDETACHED) {
		if ((*vm)->AttachCurrentThread(vm, &env, NULL) != JNI_OK) { return 0; }
		attached = true;
	} else if (st != JNI_OK || !env) {
		return 0;
	}
	int r1 = queryFileDir(env, ctx, "getFilesDir", stateOut, stateCap);
	int r2 = r1 == 1 ? queryFileDir(env, ctx, "getCacheDir", cacheOut, cacheCap) : r1;
	int r3 = r2 == 1 ? queryFileDir(env, ctx, "getNoBackupFilesDir", configOut, configCap) : r2;
	if (r2 == 1 && r3 == 0) {
		size_t n = strlen(stateOut);
		if (n + 1u > configCap) { r3 = -1; }
		else { memcpy(configOut, stateOut, n + 1u); r3 = 1; }
	}
	if (attached) { (*vm)->DetachCurrentThread(vm); }
	return r3;
}
#else
int btrcAndroidResolveAppDirs(char* stateOut, size_t stateCap, char* cacheOut, size_t cacheCap, char* configOut, size_t configCap) {
	(void)stateOut; (void)stateCap; (void)cacheOut; (void)cacheCap; (void)configOut; (void)configCap;
	return 0;
}
#endif
