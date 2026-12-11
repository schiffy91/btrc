/* The Web material test's wait: see MaterialWebProbe.h. */
#include "MaterialWebProbe.h"

#include <emscripten.h>

void materialProbeWait(int milliseconds) {
	emscripten_sleep(milliseconds > 0 ? (unsigned int)milliseconds : 0u);
}
