#ifndef BTRC_ANDROID_AUDIO_MANAGER_H
#define BTRC_ANDROID_AUDIO_MANAGER_H
#include <jni.h>
/* Call from the application's activity host, before BTRC main. The bridge
   retains only the application context, across activity recreation. */
int btrcAudioAndroidInstall(JavaVM *machine, jobject context);
#endif
