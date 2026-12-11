#ifndef THEME_WEB_PROBE_H
#define THEME_WEB_PROBE_H

/* Lets the page's event loop run for `milliseconds`, so the browser can
 * deliver media query `change` events. Needs a link with -sASYNCIFY. */
void themeProbeWait(int milliseconds);

#endif
