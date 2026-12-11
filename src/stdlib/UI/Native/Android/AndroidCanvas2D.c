/* The Android shim's canvas control; ../Shim/Canvas2D.h is the contract. The
 * view is dev.btrc.shim.ShimCanvas, which keeps the drawing and replays it
 * with android.graphics.Canvas. A drawing is gathered and checked here, so
 * the Java side only ever walks a well-formed one, and then handed over
 * whole: nothing of it stays on this side. */
#include "../Shim/Canvas2D.h"
#include "../Canvas2DList.h"
#include "AndroidShimPrivate.h"

/* CANVAS in Shim.java. */
enum { BTRC_ANDROID_CANVAS = 13 };

/* The program's thread runs inside a method of the application's own
 * classes, so its lookups find them. */
static jclass canvasClass(JNIEnv *env) {
	static jclass class;
	if (class == NULL) {
		jclass found = (*env)->FindClass(env, "dev/btrc/shim/ShimCanvas");
		if (btrcAndroidFailed(env) || found == NULL) { abort(); }
		class = (*env)->NewGlobalRef(env, found);
	}
	return class;
}

static void releaseList(void *extension) {
	btrcCanvasListReset(extension);
	free(extension);
}

BtrcShimControl *btrcShimCanvasCreate(unsigned int id) {
	BtrcCanvasList *list = calloc(1, sizeof *list);
	if (list == NULL) { return NULL; }
	BtrcShimControl *control = btrcAndroidControlNew(BTRC_ANDROID_CANVAS, id, "", "", false);
	if (control == NULL) { free(list); return NULL; }
	control->extension = list;
	control->release = releaseList;
	return control;
}

void btrcShimCanvasBegin(BtrcShimControl *canvas) { btrcCanvasListReset(canvas->extension); }

void btrcShimCanvasNumber(BtrcShimControl *canvas, double value) { btrcCanvasListNumber(canvas->extension, value); }

void btrcShimCanvasImage(BtrcShimControl *canvas, const unsigned char *rgba, int width, int height) { btrcCanvasListImage(canvas->extension, rgba, width, height); }

/* Give a checked list to the view: the numbers, each image's bytes, and a
 * width and height for each image. False when the virtual machine cannot
 * hold them; the view then still has its previous drawing. */
static bool show(JNIEnv *env, jclass class, int handle, const BtrcCanvasList *list) {
	static jmethodID method;
	if (method == NULL) { method = btrcAndroidMethod(env, class, "show", "(I[D[[B[I)Z"); }
	jclass bytes = (*env)->FindClass(env, "[B");
	jdoubleArray numbers = (*env)->NewDoubleArray(env, (jsize)list->count);
	jintArray sizes = (*env)->NewIntArray(env, (jsize)list->imageCount * 2);
	jobjectArray images = bytes != NULL ? (*env)->NewObjectArray(env, (jsize)list->imageCount, bytes, NULL) : NULL;
	if (numbers == NULL || sizes == NULL || images == NULL) { return false; }
	if (list->count > 0) { (*env)->SetDoubleArrayRegion(env, numbers, 0, (jsize)list->count, list->numbers); }
	for (int index = 0; index < list->imageCount; index++) {
		const BtrcCanvasImage *image = &list->images[index];
		/* At most 16384 by 16384 pixels (Canvas2DList.c), which a Java array's length holds. */
		jsize length = (jsize)((size_t)image->width * (size_t)image->height * 4u);
		jbyteArray pixels = (*env)->NewByteArray(env, length);
		if (pixels == NULL) { return false; }
		(*env)->SetByteArrayRegion(env, pixels, 0, length, (const jbyte *)image->pixels);
		(*env)->SetObjectArrayElement(env, images, (jsize)index, pixels);
		(*env)->DeleteLocalRef(env, pixels);
		const jint size[2] = {(jint)image->width, (jint)image->height};
		(*env)->SetIntArrayRegion(env, sizes, (jsize)index * 2, 2, size);
	}
	return (*env)->CallStaticBooleanMethod(env, class, method, (jint)handle, numbers, images, sizes) != JNI_FALSE;
}

bool btrcShimCanvasEnd(BtrcShimControl *canvas) {
	BtrcCanvasList *list = canvas->extension;
	JNIEnv *env = btrcAndroidEnv();
	(*env)->PushLocalFrame(env, 16);
	jclass class = canvasClass(env);
	bool accepted = btrcCanvasListCheck(list) && show(env, class, canvas->handle, list);
	if (btrcAndroidFailed(env)) { accepted = false; }
	if (!accepted) {
		/* A refused drawing leaves the control empty, not showing the one before. */
		static jmethodID clear;
		if (clear == NULL) { clear = btrcAndroidMethod(env, class, "clear", "(I)V"); }
		(*env)->CallStaticVoidMethod(env, class, clear, (jint)canvas->handle);
		btrcAndroidFailed(env);
	}
	(*env)->PopLocalFrame(env, NULL);
	btrcCanvasListReset(list);
	return accepted;
}
