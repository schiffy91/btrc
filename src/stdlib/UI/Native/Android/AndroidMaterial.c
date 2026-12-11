/* The Android shim's material control; ../Shim/Material.h is the contract.
 * The window's drawn content is on a SurfaceView, whose surface lies behind
 * the window holding it, so no view can lie beneath that content. What can
 * show through its transparent pixels is the screen behind the activity's
 * window: dev.btrc.shim.Shim blurs it (FLAG_BLUR_BEHIND with a blur radius,
 * API 31 and later) while a material is placed, in a translucent activity.
 * The control itself is a view that draws nothing. Nothing tints itself, so
 * the caller draws the tint. */
#include "../Shim/Material.h"
#include "AndroidShimPrivate.h"

/* MATERIAL in Shim.java. */
enum { BTRC_ANDROID_MATERIAL = 14 };

const char *btrcShimMaterialLimitation(void) {
	/* The answer can change (battery saving turns cross-window blur off),
	 * so it is asked each time and kept here until the next. */
	static char reason[256];
	JNIEnv *env = btrcAndroidEnv();
	jclass shim = btrcAndroidShimClass();
	static jmethodID method;
	if (method == NULL) { method = btrcAndroidMethod(env, shim, "materialLimitation", "()Ljava/lang/String;"); }
	(*env)->PushLocalFrame(env, 4);
	jstring answer = (jstring)(*env)->CallStaticObjectMethod(env, shim, method);
	const char *result = NULL;
	if (btrcAndroidFailed(env)) {
		result = "the activity could not be asked about blur";
	} else if (answer != NULL) {
		const char *text = (*env)->GetStringUTFChars(env, answer, NULL);
		if (text != NULL) {
			strncpy(reason, text, sizeof reason - 1u);
			reason[sizeof reason - 1u] = '\0';
			(*env)->ReleaseStringUTFChars(env, answer, text);
			result = reason;
		} else {
			result = "the activity's answer about blur could not be read";
		}
	}
	(*env)->PopLocalFrame(env, NULL);
	return result;
}

BtrcShimControl *btrcShimMaterialCreate(unsigned int id, int kind) {
	if (kind < 0 || kind > 4) { return NULL; }
	return btrcAndroidControlNew(BTRC_ANDROID_MATERIAL, id, "", "", false);
}

bool btrcShimMaterialIsGlass(BtrcShimControl *material) {
	(void)material;
	return false;
}

bool btrcShimMaterialSetTint(BtrcShimControl *material, double red, double green, double blue, double alpha) {
	(void)material;
	(void)red;
	(void)green;
	(void)blue;
	(void)alpha;
	return false;
}

/* The blur is the whole screen's behind the window; the frame's cleared
 * rectangle, which the shim rounds, gives the material its corners. */
void btrcShimMaterialSetCornerRadius(BtrcShimControl *material, double radius) {
	(void)material;
	(void)radius;
}
