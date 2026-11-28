#include "Android/AndroidShimPrivate.h"
#include "Shim/Menu.h"
#include <stdio.h>

int main(int argc, char **argv) {
    (void)argc; (void)argv;
    if (!btrcShimInit()) return 1;
    BtrcShimWindow *window = btrcShimWindowCreate("Menus and contacts", 320, 240);
    if (!window) return 2;
    btrcShimWindowShow(window);
    BtrcShimMenu *bar = btrcShimMenuCreate(71, true);
    if (!bar || !btrcShimMenuAdd(bar, 0, BTRC_MENU_SUBMENU, 0, "Edit", true, false, "", 0, "") ||
        !btrcShimMenuAdd(bar, 1, BTRC_MENU_ACTION, 80, "Next", true, true, "PageDown", BTRC_SHIM_MOD_CTRL, "Ctrl+PageDown") ||
        !btrcShimMenuAdd(bar, 1, BTRC_MENU_SEPARATOR, 0, "", true, false, "", 0, "") ||
        !btrcShimMenuAdd(bar, 1, BTRC_MENU_ACTION, 81, "Disabled", false, false, "", 0, "") ||
        !btrcShimMenuPresent(bar, NULL, 0, 0)) return 3;
    JNIEnv *env = btrcAndroidEnv();
    jclass test = (*env)->FindClass(env, "dev/btrc/shim/MenuTouches");
    jmethodID input = test ? (*env)->GetStaticMethodID(env, test, "input", "()Z") : NULL;
    if (!input || !(*env)->CallStaticBooleanMethod(env, test, input) || btrcAndroidFailed(env)) return 4;

    const int phases[] = {0, 2, 0, 1, 1, 2, 3, 3};
    const int ids[] = {4, 4, 5, 4, 5, 4, 5, 4};
    const unsigned remaining[] = {0, 1, 0, 1, 0, 1, 0, 0};
    int count = 0, selected = 0;
    BtrcShimEvent event;
    while (btrcShimPollEvent(&event)) {
        if (event.type == BTRC_SHIM_EVENT_MENU_CHOSEN && event.data1 == 71 && event.data2 == 80) selected++;
        if (event.type != BTRC_SHIM_EVENT_TOUCH) continue;
        if (count == 8 || event.touchPhase != (unsigned)phases[count] || event.touchKind != BTRC_SHIM_TOUCH_DIRECT ||
            (unsigned)event.touchId != (unsigned)ids[count] || event.touchRemaining != remaining[count] ||
            event.touchTime <= 0 || event.touchWidth <= 0 || event.touchX <= 0 || event.touchX >= 1) return 5;
        count++;
    }
    bool valid = count == 8 && selected == 1 && btrcShimModState() == BTRC_SHIM_MOD_CTRL;
    btrcShimMenuDestroy(bar);
    btrcShimWindowDestroy(window);
    if (!valid) return 6;
    puts("PASS Android contact frames and menu choices");
    return 0;
}
