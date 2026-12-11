/* Drawn views on Android: their elements as virtual views of the window's
 * AccessibilityNodeProvider and their text input through its
 * InputConnection, both kept by dev.btrc.shim.ShimDrawn on the UI thread.
 * After each commit every element of the window crosses to Java; what the
 * accessibility service and the input method do comes back on the queue. */
#include "AndroidShimPrivate.h"
#include "../Shim/ShimAccessibility.h"

#include <stdio.h>

#define BTRC_DRAWN_CALL(env, name, signature) \
	static jmethodID method; \
	JNIEnv* env = btrcAndroidEnv(); \
	jclass drawnClass = btrcAndroidDrawnClass(); \
	if (env == NULL || drawnClass == NULL) { return BTRC_DRAWN_FAILED; } \
	if (method == NULL) { method = btrcAndroidMethod(env, drawnClass, name, signature); } \
	(*env)->PushLocalFrame(env, 64)

#define BTRC_DRAWN_DONE(env) \
	btrcAndroidFailed(env); \
	(*env)->PopLocalFrame(env, NULL)

/* Where the view's elements start among the window's, in publish order. */
static int btrcDrawnOffset(BtrcShimWindow* window, BtrcShimAccessibleView* view) {
	int offset = 0;
	for (BtrcShimAccessibleView* other = btrcShimAccessibleViews(window); other != NULL && other != view; other = other->next) {
		if (other->window == window) { offset += other->count; }
	}
	return offset;
}

static jobjectArray btrcDrawnStrings(JNIEnv* env, int count) {
	jclass string = (*env)->FindClass(env, "java/lang/String");
	return string == NULL ? NULL : (*env)->NewObjectArray(env, count, string, NULL);
}

#define BTRC_DRAWN_FAILED
void btrcShimAccessibilityPublished(BtrcShimWindow* window, BtrcShimAccessibleView* changed, bool removed) {
	(void)changed;
	(void)removed;
	int count = 0;
	for (BtrcShimAccessibleView* view = btrcShimAccessibleViews(window); view != NULL; view = view->next) {
		if (view->window == window) { count += view->count; }
	}
	BTRC_DRAWN_CALL(env, "publish", "(I[I[J[J[I[I[Ljava/lang/String;[Ljava/lang/String;[Ljava/lang/String;[F[D)V");
	jintArray views = (*env)->NewIntArray(env, count);
	jlongArray keys = (*env)->NewLongArray(env, count);
	jlongArray parents = (*env)->NewLongArray(env, count);
	jintArray roles = (*env)->NewIntArray(env, count);
	jintArray states = (*env)->NewIntArray(env, count);
	jobjectArray labels = btrcDrawnStrings(env, count);
	jobjectArray values = btrcDrawnStrings(env, count);
	jobjectArray hints = btrcDrawnStrings(env, count);
	jfloatArray frames = (*env)->NewFloatArray(env, count * 4);
	jdoubleArray ranges = (*env)->NewDoubleArray(env, count * 3);
	if (views && keys && parents && roles && states && labels && values && hints && frames && ranges) {
		int at = 0;
		for (BtrcShimAccessibleView* view = btrcShimAccessibleViews(window); view != NULL; view = view->next) {
			if (view->window != window) { continue; }
			for (int index = 0; index < view->count; index++, at++) {
				const BtrcShimAccessible* node = &view->nodes[index];
				jint viewId = (jint)view->view, role = (jint)node->role, state = (jint)node->state;
				jlong key = (jlong)node->key, parent = (jlong)node->parent;
				jfloat frame[4] = {node->x, node->y, node->width, node->height};
				jdouble range[3] = {node->minimum, node->maximum, node->current};
				(*env)->SetIntArrayRegion(env, views, at, 1, &viewId);
				(*env)->SetLongArrayRegion(env, keys, at, 1, &key);
				(*env)->SetLongArrayRegion(env, parents, at, 1, &parent);
				(*env)->SetIntArrayRegion(env, roles, at, 1, &role);
				(*env)->SetIntArrayRegion(env, states, at, 1, &state);
				(*env)->SetObjectArrayElement(env, labels, at, btrcAndroidString(env, node->label));
				(*env)->SetObjectArrayElement(env, values, at, btrcAndroidString(env, node->value));
				(*env)->SetObjectArrayElement(env, hints, at, btrcAndroidString(env, node->hint));
				(*env)->SetFloatArrayRegion(env, frames, at * 4, 4, frame);
				(*env)->SetDoubleArrayRegion(env, ranges, at * 3, 3, range);
			}
		}
		(*env)->CallStaticVoidMethod(env, drawnClass, method, (jint)btrcShimWindowId(window), views, keys, parents, roles, states, labels, values, hints, frames, ranges);
	}
	BTRC_DRAWN_DONE(env);
}

void btrcShimAccessibilitySpeak(BtrcShimWindow* window, const char* text, bool assertive) {
	(void)assertive;
	BTRC_DRAWN_CALL(env, "announce", "(ILjava/lang/String;)V");
	(*env)->CallStaticVoidMethod(env, drawnClass, method, (jint)btrcShimWindowId(window), btrcAndroidString(env, text));
	BTRC_DRAWN_DONE(env);
}

void btrcShimWindowStartTextInput(BtrcShimWindow* window) {
	window->textInput = true;
	BTRC_DRAWN_CALL(env, "textInput", "(IZFFFF)V");
	(*env)->CallStaticVoidMethod(env, drawnClass, method, (jint)window->id, JNI_TRUE, (jfloat)window->textX, (jfloat)window->textY, (jfloat)window->textWidth, (jfloat)window->textHeight);
	BTRC_DRAWN_DONE(env);
}

void btrcShimWindowStopTextInput(BtrcShimWindow* window) {
	window->textInput = false;
	BTRC_DRAWN_CALL(env, "textInput", "(IZFFFF)V");
	(*env)->CallStaticVoidMethod(env, drawnClass, method, (jint)window->id, JNI_FALSE, 0.0f, 0.0f, 0.0f, 0.0f);
	BTRC_DRAWN_DONE(env);
}

void btrcShimWindowClearComposition(BtrcShimWindow* window) {
	BTRC_DRAWN_CALL(env, "clearComposition", "(I)V");
	(*env)->CallStaticVoidMethod(env, drawnClass, method, (jint)window->id);
	BTRC_DRAWN_DONE(env);
}

/* x, y, width and height in window points. */
void btrcShimWindowSetTextInputArea(BtrcShimWindow* window, int x, int y, int width, int height) {
	window->textX = x;
	window->textY = y;
	window->textWidth = width;
	window->textHeight = height;
	if (!window->textInput) { return; }
	BTRC_DRAWN_CALL(env, "textInput", "(IZFFFF)V");
	(*env)->CallStaticVoidMethod(env, drawnClass, method, (jint)window->id, JNI_TRUE, (jfloat)x, (jfloat)y, (jfloat)width, (jfloat)height);
	BTRC_DRAWN_DONE(env);
}
#undef BTRC_DRAWN_FAILED

#define BTRC_DRAWN_FAILED false
bool btrcShimWindowTextInputActive(BtrcShimWindow* window) { return window->textInput; }

/* kind: 1 commit, 2 compose, 3 command, through the window's InputConnection. */
static bool btrcDrawnDeliver(BtrcShimWindow* window, int kind, const char* text, int start, int length) {
	if (window == NULL || !window->textInput) { return false; }
	BTRC_DRAWN_CALL(env, "deliver", "(IILjava/lang/String;II)Z");
	bool done = (*env)->CallStaticBooleanMethod(env, drawnClass, method, (jint)window->id, (jint)kind, btrcAndroidString(env, text), (jint)start, (jint)length) != JNI_FALSE;
	BTRC_DRAWN_DONE(env);
	return done;
}

bool btrcShimWindowDeliverText(BtrcShimWindow* window, const char* text) { return btrcDrawnDeliver(window, 1, text, 0, 0); }

/* start and length count characters (code points); the connection takes
 * UTF-16 units. */
bool btrcShimWindowDeliverComposition(BtrcShimWindow* window, const char* text, int start, int length) {
	int units = 0, end = 0, counted = 0;
	for (int at = 0; text[at] != '\0'; at++) {
		unsigned char byte = (unsigned char)text[at];
		if ((byte & 0xc0u) == 0x80u) { continue; }
		int width = byte >= 0xf0u ? 2 : 1;
		if (counted < start) { units += width; }
		if (counted < start + length) { end += width; }
		counted++;
	}
	return btrcDrawnDeliver(window, 2, text, units, end - units);
}

bool btrcShimWindowDeliverCommand(BtrcShimWindow* window, const char* name) { return btrcDrawnDeliver(window, 3, name, 0, 0); }

/* keyCode is an Android KeyEvent key code. */
bool btrcShimWindowDeliverKey(BtrcShimWindow* window, const char* characters, int keyCode) {
	(void)characters;
	if (window == NULL || keyCode <= 0) { return false; }
	BTRC_DRAWN_CALL(env, "deliverKey", "(II)Z");
	bool done = (*env)->CallStaticBooleanMethod(env, drawnClass, method, (jint)window->id, (jint)keyCode) != JNI_FALSE;
	BTRC_DRAWN_DONE(env);
	return done;
}

bool btrcShimAccessibilityPushAction(BtrcShimWindow* window, unsigned int view, long long key, int action) {
	unsigned long long bits = (unsigned long long)key;
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION;
	event.window = window->id;
	event.control = view;
	event.data1 = (int)(unsigned int)(bits & 0xffffffffu);
	event.data2 = (int)(unsigned int)(bits >> 32);
	event.button = (unsigned int)action;
	return btrcAndroidPush(&event, NULL);
}

bool btrcShimAccessibilityPlatformPerform(BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, int action) {
	if (index < 0 || index >= view->count) { return false; }
	BTRC_DRAWN_CALL(env, "perform", "(III)Z");
	bool done = (*env)->CallStaticBooleanMethod(env, drawnClass, method, (jint)window->id, (jint)(btrcDrawnOffset(window, view) + index), (jint)action) != JNI_FALSE;
	BTRC_DRAWN_DONE(env);
	return done;
}

/* What the provider's AccessibilityNodeInfo says, fields joined by U+001F. */
bool btrcShimAccessibilityPlatformRead(BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, BtrcShimExposed* out) {
	if (index < 0 || index >= view->count) { return false; }
	BTRC_DRAWN_CALL(env, "read", "(II)Ljava/lang/String;");
	jstring record = (jstring)(*env)->CallStaticObjectMethod(env, drawnClass, method, (jint)window->id, (jint)(btrcDrawnOffset(window, view) + index));
	bool read = false;
	const char* text = record == NULL ? NULL : (*env)->GetStringUTFChars(env, record, NULL);
	if (text != NULL) {
		char fields[10][256];
		int field = 0, length = 0;
		memset(fields, 0, sizeof fields);
		for (const char* at = text; *at != '\0' && field < 10; at++) {
			if (*at == '\x1f') { field++; length = 0; continue; }
			if (length < 255) { fields[field][length++] = *at; }
		}
		if (field == 9) {
			btrcShimAccessibleCopy(out->role, sizeof out->role, fields[0]);
			btrcShimAccessibleCopy(out->label, sizeof out->label, fields[1]);
			btrcShimAccessibleCopy(out->value, sizeof out->value, fields[2]);
			out->depth = atoi(fields[3]);
			out->enabled = fields[4][0] == '1';
			out->focused = fields[5][0] == '1';
			out->x = atof(fields[6]);
			out->y = atof(fields[7]);
			out->width = atof(fields[8]);
			out->height = atof(fields[9]);
			read = true;
		}
		(*env)->ReleaseStringUTFChars(env, record, text);
	}
	BTRC_DRAWN_DONE(env);
	return read;
}
#undef BTRC_DRAWN_FAILED

const char* btrcShimAccessibilityPlatformName(void) { return "AccessibilityNodeProvider"; }

const char* btrcShimTextInputPlatformName(void) { return "InputConnection"; }

int btrcShimAccessibilityPlatformCount(BtrcShimWindow* window, BtrcShimAccessibleView* view) {
	(void)window;
	return view->count;
}

/* Hit testing is the service's own, over the bounds the provider reports;
 * it finds the innermost element there, as this does. */
long long btrcShimAccessibilityPlatformKeyAt(BtrcShimWindow* window, BtrcShimAccessibleView* view, double x, double y) {
	(void)window;
	BtrcShimAccessible* hit = btrcShimAccessibleHit(view, x, y);
	return hit == NULL ? -1 : hit->key;
}

#define BTRC_DRAWN_FAILED 0.0
/* The caret given the input method, on the screen in pixels. */
double btrcShimWindowTextInputCaret(BtrcShimWindow* window, int component) {
	BTRC_DRAWN_CALL(env, "caret", "(II)F");
	double value = (double)(*env)->CallStaticFloatMethod(env, drawnClass, method, (jint)window->id, (jint)component);
	BTRC_DRAWN_DONE(env);
	return value;
}
#undef BTRC_DRAWN_FAILED
