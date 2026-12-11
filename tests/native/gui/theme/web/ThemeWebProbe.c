/* The Web appearance test's wait: see ThemeWebProbe.h. */
#include "ThemeWebProbe.h"

#include <emscripten.h>

void themeProbeWait(int milliseconds) {
    emscripten_sleep(milliseconds > 0 ? (unsigned int)milliseconds : 0u);
}
