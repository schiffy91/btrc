package dev.btrc.shim;

import android.view.KeyEvent;
import android.view.Menu;
import android.view.MenuItem;
import android.view.SubMenu;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.PopupMenu;
import android.widget.TextView;

/** The options menu belongs to the activity. A popup belongs to a point in a window. */
final class ShimMenus {
    private static final int ACTION = 0, SEPARATOR = 1, SUBMENU = 2, STANDARD_EDIT = 3;
    private static final int CHOSEN = 42, DISMISSED = 43;
    private static ShimMenus bar, context;
    private final int token;
    private final int[] fields;
    private final String[] labels;
    private PopupMenu popup;
    private View anchor;
    private int chosen;

    ShimMenus(int token, int[] fields, String[] labels) {
        this.token = token;
        this.fields = fields;
        this.labels = labels;
    }

    private void signal(int kind, int action) {
        Shim.push(kind, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, token, action, 0, 0.0, null);
    }

    private static int androidModifiers(int flags) {
        return ((flags & 1) != 0 ? KeyEvent.META_SHIFT_ON : 0)
             | ((flags & 2) != 0 ? KeyEvent.META_CTRL_ON : 0)
             | ((flags & 4) != 0 ? KeyEvent.META_ALT_ON : 0)
             | ((flags & 8) != 0 ? KeyEvent.META_META_ON : 0);
    }

    private static boolean dispatchStandardEdit(int action) {
        View focused = Shim.currentFocus();
        if (!(focused instanceof TextView)) return false;
        int menuId;
        switch (action) {
            case 1: menuId = android.R.id.cut; break;
            case 2: menuId = android.R.id.copy; break;
            case 3: menuId = android.R.id.paste; break;
            case 4: menuId = android.R.id.selectAll; break;
            default: return false;
        }
        return ((TextView) focused).onTextContextMenuItem(menuId);
    }

    private void populate(Menu root) {
        int count = fields.length / 6;
        Menu[] parents = new Menu[count + 1];
        int[] groups = new int[count + 1];
        parents[0] = root;
        root.setGroupDividerEnabled(true);
        for (int i = 0; i < count; i++) {
            int index = i * 6, parent = fields[index], kind = fields[index + 1];
            if (kind == SEPARATOR) { groups[parent]++; continue; }
            int id = fields[index + 2];
            String title = labels[i * 3], key = labels[i * 3 + 1], shortcut = labels[i * 3 + 2];
            MenuItem item;
            if (kind == SUBMENU) {
                SubMenu submenu = parents[parent].addSubMenu(groups[parent], Menu.NONE, Menu.NONE, title);
                submenu.setGroupDividerEnabled(true);
                parents[i + 1] = submenu;
                item = submenu.getItem();
            } else if (kind == STANDARD_EDIT) {
                item = parents[parent].add(groups[parent], Menu.NONE, Menu.NONE, shortcut.isEmpty() ? title : title + "\t" + shortcut);
                if (key.length() == 1) item.setAlphabeticShortcut(Character.toLowerCase(key.charAt(0)), androidModifiers(fields[index + 5]));
                item.setOnMenuItemClickListener(selected -> {
                    dispatchStandardEdit(id);
                    return true;
                });
            } else {
                item = parents[parent].add(groups[parent], id, Menu.NONE, shortcut.isEmpty() ? title : title + "\t" + shortcut);
                if (fields[index + 4] != 0) item.setCheckable(true).setChecked(true);
                if (key.length() == 1) item.setAlphabeticShortcut(Character.toLowerCase(key.charAt(0)), androidModifiers(fields[index + 5]));
                item.setOnMenuItemClickListener(selected -> {
                    if (this == bar) signal(CHOSEN, id);
                    else if (this == context) chosen = id;
                    return true;
                });
            }
            item.setEnabled(fields[index + 3] != 0);
        }
    }

    static boolean show(ShimActivity activity, Shim.Window window, boolean asBar, double x, double y, ShimMenus menu) {
        if (asBar) {
            bar = menu;
            activity.enableMenuBar(true);
            activity.invalidateOptionsMenu();
            return true;
        }
        if (window == null || !window.isShown()) return false;
        if (context != null) context.popup.dismiss();
        menu.anchor = new View(activity);
        menu.anchor.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        FrameLayout.LayoutParams point = new FrameLayout.LayoutParams(1, 1);
        point.leftMargin = Shim.pixels(x);
        point.topMargin = Shim.pixels(y);
        window.addView(menu.anchor, point);
        menu.popup = new PopupMenu(activity, menu.anchor);
        menu.populate(menu.popup.getMenu());
        menu.popup.setOnDismissListener(closed -> {
            window.removeView(menu.anchor);
            if (context == menu) {
                context = null;
                if (menu.chosen > 0) menu.signal(CHOSEN, menu.chosen);
                menu.signal(DISMISSED, 0);
            }
        });
        context = menu;
        menu.popup.show();
        return true;
    }

    static boolean options(Menu platform) {
        if (bar == null) return false;
        bar.populate(platform);
        return true;
    }

    /** Android routes key equivalents for printable keys through its Menu. Named keys are matched here too. */
    static boolean shortcut(KeyEvent event) {
        if (bar == null || event.getAction() != KeyEvent.ACTION_DOWN || event.getRepeatCount() != 0) return false;
        String key;
        switch (event.getKeyCode()) {
            case KeyEvent.KEYCODE_PAGE_UP: key = "PageUp"; break;
            case KeyEvent.KEYCODE_PAGE_DOWN: key = "PageDown"; break;
            case KeyEvent.KEYCODE_ESCAPE: key = "Escape"; break;
            case KeyEvent.KEYCODE_ENTER: case KeyEvent.KEYCODE_NUMPAD_ENTER: key = "Enter"; break;
            case KeyEvent.KEYCODE_SPACE: key = "Space"; break;
            case KeyEvent.KEYCODE_TAB: key = "Tab"; break;
            case KeyEvent.KEYCODE_DEL: key = "Backspace"; break;
            case KeyEvent.KEYCODE_FORWARD_DEL: key = "Delete"; break;
            case KeyEvent.KEYCODE_DPAD_LEFT: key = "Left"; break;
            case KeyEvent.KEYCODE_DPAD_RIGHT: key = "Right"; break;
            case KeyEvent.KEYCODE_DPAD_UP: key = "Up"; break;
            case KeyEvent.KEYCODE_DPAD_DOWN: key = "Down"; break;
            case KeyEvent.KEYCODE_MOVE_HOME: key = "Home"; break;
            case KeyEvent.KEYCODE_MOVE_END: key = "End"; break;
            default: key = String.valueOf((char)event.getUnicodeChar(0)); break;
        }
        for (int i = 0; i < bar.fields.length / 6; i++) {
            int index = i * 6;
            int kind = bar.fields[index + 1];
            if ((kind != ACTION && kind != STANDARD_EDIT) || !bar.labels[i*3+1].equalsIgnoreCase(key)
                    || !event.hasModifiers(androidModifiers(bar.fields[index+5]))) continue;
            int row = i+1;
            while (row > 0 && bar.fields[(row-1)*6+3] != 0) row = bar.fields[(row-1)*6];
            if (row == 0) {
                if (kind == STANDARD_EDIT) {
                    dispatchStandardEdit(bar.fields[index + 2]);
                    return true;
                }
                bar.signal(CHOSEN, bar.fields[index+2]);
                return true;
            }
        }
        return false;
    }

    static void dismiss(ShimActivity activity, int token) {
        if (bar != null && bar.token == token) {
            bar = null;
            activity.invalidateOptionsMenu();
            activity.enableMenuBar(false);
        }
        if (context != null && context.token == token) {
            PopupMenu popup = context.popup;
            context = null;
            popup.dismiss();
        }
    }
}
