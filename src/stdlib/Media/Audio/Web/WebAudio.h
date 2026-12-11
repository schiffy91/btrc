#ifndef BTRC_WEB_AUDIO_H
#define BTRC_WEB_AUDIO_H

int btrcWebAudioSampleRate(void);
double btrcWebAudioBaseLatencySeconds(void);
double btrcWebAudioOutputLatencySeconds(void);
void btrcWebAudioTestSetLatency(double baseSeconds, double outputSeconds);
void btrcWebAudioTestResetLatency(void);

#endif
