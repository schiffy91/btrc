#ifndef MATERIAL_WEB_PROBE_H
#define MATERIAL_WEB_PROBE_H
/* The Web material test's wait: the program yields to the page, which then
 * presents the canvas's frame and lets the test capture the screen. */
void materialProbeWait(int milliseconds);
#endif
