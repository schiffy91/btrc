#ifndef BTRC_WAYLAND_ALERT_H
#define BTRC_WAYLAND_ALERT_H

typedef struct BtrcShimWindow BtrcShimWindow;
int btrcWaylandShowAlert(BtrcShimWindow *parent, const char *title, const char *message);

#endif
