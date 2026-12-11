package dev.btrc.shim;

import android.content.Context;
import android.graphics.Matrix;
import android.graphics.Rect;
import android.os.Bundle;
import android.text.InputType;
import android.view.KeyEvent;
import android.view.View;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityNodeProvider;
import android.view.inputmethod.BaseInputConnection;
import android.view.inputmethod.CursorAnchorInfo;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;

/** Drawn views of one window: their elements as virtual views of an
 * AccessibilityNodeProvider, and an InputConnection for a drawn text field.
 *
 * AndroidDrawn.c publishes the elements the window's drawn views committed
 * (ShimAccessibility.h) after each commit; this class keeps them on the UI
 * thread, gives each a virtual view id and tells the accessibility service
 * what changed. What the service asks of an element, and what the input
 * method sends, goes onto the program's queue (Shim.push) as the events
 * ACCESSIBILITY_ACTION, TEXT_INPUT, TEXT_EDITING and TEXT_COMMAND.
 *
 * The apps run from API 29, so events, node infos and range infos are made
 * with obtain() and announcements go through announceForAccessibility: the
 * replacements of those deprecated calls start at later API levels. */
@SuppressWarnings("deprecation")
final class ShimDrawn {
    /* Shim.h's drawn-view events: AndroidShim.c asserts each value. */
    static final int ACCESSIBILITY_ACTION = 49, TEXT_COMMAND = 50, TEXT_EDITING = 18;
    /* ShimAccessibility.h's roles, actions and states. */
    static final int GROUP = 0, BUTTON = 1, CHECKBOX = 2, RADIO = 3, SWITCH = 4, SLIDER = 5, TEXT = 6, TEXT_FIELD = 7, LINK = 8, IMAGE = 9;
    static final int LIST = 10, LIST_ITEM = 11, HEADING = 12, TAB = 13, TAB_LIST = 14, MENU_ITEM = 15, SCROLL_AREA = 16, PROGRESS = 17, DIALOG = 18;
    static final int PRESS = 1, INCREMENT = 2, DECREMENT = 3, FOCUS = 4, CANCEL = 5;
    private static final int NO_ELEMENT = Integer.MIN_VALUE;
    static final int DISABLED = 1, FOCUSED = 2, SELECTED = 4, CHECKED = 8, MIXED = 16, EXPANDED = 32, COLLAPSED = 64;

    private static final String[] CLASSES = {
        "android.view.ViewGroup", "android.widget.Button", "android.widget.CheckBox", "android.widget.RadioButton", "android.widget.Switch",
        "android.widget.SeekBar", "android.widget.TextView", "android.widget.EditText", "android.widget.TextView", "android.widget.ImageView",
        "android.widget.ListView", "android.view.View", "android.widget.TextView", "android.view.View", "android.widget.TabWidget",
        "android.view.MenuItem", "android.widget.ScrollView", "android.widget.ProgressBar", "android.app.Dialog"
    };

    /** One element as the last commit left it. */
    static final class Element {
        int virtualId;
        int view;
        long key;
        long parent;
        int role;
        int state;
        String label;
        String value;
        String hint;
        float x, y, width, height;
        double minimum, maximum, current;
        Element parentElement;
        final ArrayList<Element> children = new ArrayList<>();
    }

    private final Shim.Window window;
    private ArrayList<Element> elements = new ArrayList<>();
    private final HashMap<String, Integer> ids = new HashMap<>();
    private int nextId = 1;
    private int focusedId = NO_ELEMENT;
    boolean textInput;
    private final Rect caret = new Rect();
    private Connection connection;

    private ShimDrawn(Shim.Window window) {
        this.window = window;
        window.setAccessibilityDelegate(new View.AccessibilityDelegate() {
            @Override
            public AccessibilityNodeProvider getAccessibilityNodeProvider(View host) {
                return elements.isEmpty() ? null : provider;
            }
        });
    }

    static ShimDrawn of(Shim.Window window) {
        if (window.drawn == null) {
            window.drawn = new ShimDrawn(window);
        }
        return window.drawn;
    }

    private static Shim.Window window(int id) {
        Shim.Window found = Shim.windowOf(id);
        if (found == null) {
            throw new IllegalStateException("no window " + id);
        }
        return found;
    }

    private int idOf(int view, long key) {
        String name = view + ":" + key;
        Integer known = ids.get(name);
        if (known == null) {
            known = nextId++;
            ids.put(name, known);
        }
        return known;
    }

    private Element element(int virtualId) {
        for (Element element : elements) {
            if (element.virtualId == virtualId) {
                return element;
            }
        }
        return null;
    }

    /** Every drawn element of a window, from AndroidDrawn.c after a commit. */
    static void publish(final int windowId, final int[] views, final long[] keys, final long[] parents, final int[] roles, final int[] states,
            final String[] labels, final String[] values, final String[] hints, final float[] frames, final double[] ranges) {
        Shim.onUi(new Runnable() {
            @Override
            public void run() {
                of(window(windowId)).replace(views, keys, parents, roles, states, labels, values, hints, frames, ranges);
            }
        });
    }

    private void replace(int[] views, long[] keys, long[] parents, int[] roles, int[] states, String[] labels, String[] values, String[] hints,
            float[] frames, double[] ranges) {
        ArrayList<Element> before = elements;
        ArrayList<Element> now = new ArrayList<>();
        HashMap<String, Element> byKey = new HashMap<>();
        for (int index = 0; index < keys.length; index++) {
            Element element = new Element();
            element.view = views[index];
            element.key = keys[index];
            element.parent = parents[index];
            element.virtualId = idOf(views[index], keys[index]);
            element.role = roles[index];
            element.state = states[index];
            element.label = labels[index];
            element.value = values[index];
            element.hint = hints[index];
            element.x = frames[index * 4];
            element.y = frames[index * 4 + 1];
            element.width = frames[index * 4 + 2];
            element.height = frames[index * 4 + 3];
            element.minimum = ranges[index * 3];
            element.maximum = ranges[index * 3 + 1];
            element.current = ranges[index * 3 + 2];
            now.add(element);
            byKey.put(element.view + ":" + element.key, element);
        }
        for (Element element : now) {
            element.parentElement = byKey.get(element.view + ":" + element.parent);
            if (element.parentElement != null) {
                element.parentElement.children.add(element);
            }
        }
        elements = now;
        boolean structure = before.size() != now.size();
        for (Element element : now) {
            Element old = null;
            for (Element candidate : before) {
                if (candidate.virtualId == element.virtualId) {
                    old = candidate;
                    break;
                }
            }
            if (old == null) {
                structure = true;
                continue;
            }
            if (old.state != element.state || old.current != element.current || !old.label.equals(element.label) || !old.value.equals(element.value)) {
                send(element.virtualId, AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED);
            }
            if ((element.state & FOCUSED) != 0 && (old.state & FOCUSED) == 0) {
                focusedId = element.virtualId;
                send(element.virtualId, AccessibilityEvent.TYPE_VIEW_FOCUSED);
            }
        }
        if (structure) {
            AccessibilityEvent event = AccessibilityEvent.obtain(AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED);
            event.setContentChangeTypes(AccessibilityEvent.CONTENT_CHANGE_TYPE_SUBTREE);
            event.setSource(window);
            sendEvent(event);
        }
    }

    private void send(int virtualId, int type) {
        AccessibilityEvent event = AccessibilityEvent.obtain(type);
        event.setSource(window, virtualId);
        event.setPackageName(window.getContext().getPackageName());
        sendEvent(event);
    }

    private void sendEvent(AccessibilityEvent event) {
        if (window.getParent() != null && window.isAttachedToWindow()) {
            window.getParent().requestSendAccessibilityEvent(window, event);
        }
    }

    /** An announcement from a drawn view. */
    static void announce(final int windowId, final String text) {
        Shim.onUi(new Runnable() {
            @Override
            public void run() {
                window(windowId).announceForAccessibility(text);
            }
        });
    }

    static boolean takes(Element element, int action) {
        if ((element.state & DISABLED) != 0) {
            return false;
        }
        switch (action) {
            case PRESS: return element.role == BUTTON || element.role == CHECKBOX || element.role == RADIO || element.role == SWITCH || element.role == LINK
                || element.role == LIST_ITEM || element.role == TAB || element.role == MENU_ITEM;
            case INCREMENT:
            case DECREMENT: return element.role == SLIDER;
            case FOCUS: return true;
            case CANCEL: return element.role == DIALOG || element.role == GROUP;
            default: return false;
        }
    }

    private void request(Element element, int action) {
        Shim.push(ACCESSIBILITY_ACTION, window.id, element.view, 0, 0, 0, 0, action, 0, 0, 0, 0, (int) element.key, (int) (element.key >>> 32), 0, 0.0, null);
    }

    private final AccessibilityNodeProvider provider = new AccessibilityNodeProvider() {
        @Override
        public AccessibilityNodeInfo createAccessibilityNodeInfo(int virtualId) {
            if (virtualId == View.NO_ID) {
                AccessibilityNodeInfo info = AccessibilityNodeInfo.obtain(window);
                window.onInitializeAccessibilityNodeInfo(info);
                for (Element element : elements) {
                    if (element.parentElement == null) {
                        info.addChild(window, element.virtualId);
                    }
                }
                return info;
            }
            Element element = element(virtualId);
            if (element == null) {
                return null;
            }
            AccessibilityNodeInfo info = AccessibilityNodeInfo.obtain(window, virtualId);
            info.setPackageName(window.getContext().getPackageName());
            info.setClassName(CLASSES[Math.max(0, Math.min(CLASSES.length - 1, element.role))]);
            info.setParent(window, element.parentElement == null ? View.NO_ID : element.parentElement.virtualId);
            for (Element child : element.children) {
                info.addChild(window, child.virtualId);
            }
            int[] origin = new int[2];
            window.getLocationOnScreen(origin);
            Rect bounds = new Rect(origin[0] + Shim.pixels(element.x), origin[1] + Shim.pixels(element.y),
                origin[0] + Shim.pixels(element.x + element.width), origin[1] + Shim.pixels(element.y + element.height));
            info.setBoundsInScreen(bounds);
            info.setVisibleToUser(true);
            boolean enabled = (element.state & DISABLED) == 0;
            info.setEnabled(enabled);
            if (element.role == TEXT || element.role == HEADING) {
                info.setText(element.value.isEmpty() ? element.label : element.value);
                if (!element.value.isEmpty()) {
                    info.setContentDescription(element.label);
                }
            } else if (element.role == TEXT_FIELD) {
                info.setText(element.value);
                info.setHintText(element.label);
                info.setEditable(true);
            } else {
                info.setContentDescription(element.label);
            }
            if (!element.hint.isEmpty()) {
                info.setTooltipText(element.hint);
            }
            info.setHeading(element.role == HEADING);
            boolean checkable = element.role == CHECKBOX || element.role == RADIO || element.role == SWITCH;
            info.setCheckable(checkable);
            info.setChecked(checkable && (element.state & CHECKED) != 0);
            info.setSelected((element.state & SELECTED) != 0);
            info.setFocusable(enabled && element.role != GROUP && element.role != TEXT && element.role != IMAGE);
            info.setFocused(virtualId == focusedId || (element.state & FOCUSED) != 0);
            info.setAccessibilityFocused(virtualId == accessibilityFocusedId);
            if (element.role == SLIDER || element.role == PROGRESS) {
                info.setRangeInfo(AccessibilityNodeInfo.RangeInfo.obtain(AccessibilityNodeInfo.RangeInfo.RANGE_TYPE_FLOAT,
                    (float) element.minimum, (float) element.maximum, (float) element.current));
                if (!element.value.isEmpty() && android.os.Build.VERSION.SDK_INT >= 30) {
                    info.setStateDescription(element.value);
                }
            }
            if ((element.state & (EXPANDED | COLLAPSED)) != 0) {
                info.addAction((element.state & EXPANDED) != 0 ? AccessibilityNodeInfo.AccessibilityAction.ACTION_COLLAPSE
                    : AccessibilityNodeInfo.AccessibilityAction.ACTION_EXPAND);
            }
            if (takes(element, PRESS)) {
                info.setClickable(true);
                info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_CLICK);
            }
            if (takes(element, INCREMENT)) {
                info.setScrollable(true);
                info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_FORWARD);
                info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_BACKWARD);
            }
            if (takes(element, CANCEL)) {
                info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_DISMISS);
            }
            if (info.isFocusable()) {
                info.addAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_FOCUS);
            }
            info.addAction(virtualId == accessibilityFocusedId ? AccessibilityNodeInfo.AccessibilityAction.ACTION_CLEAR_ACCESSIBILITY_FOCUS
                : AccessibilityNodeInfo.AccessibilityAction.ACTION_ACCESSIBILITY_FOCUS);
            return info;
        }

        @Override
        public boolean performAction(int virtualId, int action, Bundle arguments) {
            if (virtualId == View.NO_ID) {
                return window.performAccessibilityAction(action, arguments);
            }
            Element element = element(virtualId);
            if (element == null) {
                return false;
            }
            if (action == AccessibilityNodeInfo.ACTION_ACCESSIBILITY_FOCUS) {
                accessibilityFocusedId = virtualId;
                send(virtualId, AccessibilityEvent.TYPE_VIEW_ACCESSIBILITY_FOCUSED);
                return true;
            }
            if (action == AccessibilityNodeInfo.ACTION_CLEAR_ACCESSIBILITY_FOCUS) {
                if (accessibilityFocusedId == virtualId) {
                    accessibilityFocusedId = NO_ELEMENT;
                }
                send(virtualId, AccessibilityEvent.TYPE_VIEW_ACCESSIBILITY_FOCUS_CLEARED);
                return true;
            }
            int wanted = action == AccessibilityNodeInfo.ACTION_CLICK ? PRESS
                : action == AccessibilityNodeInfo.ACTION_SCROLL_FORWARD ? INCREMENT
                : action == AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD ? DECREMENT
                : action == AccessibilityNodeInfo.ACTION_FOCUS ? FOCUS
                : action == AccessibilityNodeInfo.ACTION_DISMISS ? CANCEL : 0;
            if (wanted == 0 || !takes(element, wanted)) {
                return false;
            }
            request(element, wanted);
            if (wanted == PRESS) {
                send(virtualId, AccessibilityEvent.TYPE_VIEW_CLICKED);
            }
            return true;
        }
    };

    private int accessibilityFocusedId = NO_ELEMENT;

    /** What the provider says of element `index` in publish order, for
     * AndroidDrawn.c to read back: class, name, value, depth, enabled,
     * focused and the frame in points from the window's top left, joined
     * by U+001F; null when there is no such element. */
    static String read(final int windowId, final int index) {
        return Shim.onUi(() -> of(window(windowId)).readNode(index));
    }

    private String readNode(int index) {
        if (index < 0 || index >= elements.size()) {
            return null;
        }
        Element element = elements.get(index);
        AccessibilityNodeInfo info = provider.createAccessibilityNodeInfo(element.virtualId);
        if (info == null) {
            return null;
        }
        String value;
        if (info.getRangeInfo() != null) {
            float current = info.getRangeInfo().getCurrent();
            value = current == Math.rint(current) ? String.valueOf((long) current) : String.valueOf(current);
        } else if (info.isCheckable()) {
            value = info.isChecked() ? "1" : "0";
        } else {
            value = info.getText() == null ? "" : info.getText().toString();
        }
        CharSequence name = info.getContentDescription() != null ? info.getContentDescription() : info.getText();
        int depth = 0;
        for (Element up = element.parentElement; up != null; up = up.parentElement) {
            depth++;
        }
        Rect bounds = new Rect();
        info.getBoundsInScreen(bounds);
        int[] origin = new int[2];
        window.getLocationOnScreen(origin);
        String separator = "\u001f";
        return info.getClassName() + separator + (name == null ? "" : name) + separator + value + separator + depth + separator
            + (info.isEnabled() ? 1 : 0) + separator + (info.isFocused() ? 1 : 0) + separator + Shim.points(bounds.left - origin[0]) + separator
            + Shim.points(bounds.top - origin[1]) + separator + Shim.points(bounds.width()) + separator + Shim.points(bounds.height());
    }

    /** Performs an AccessibilityNodeInfo action on element `index`, as the accessibility service would. */
    static boolean perform(final int windowId, final int index, final int action) {
        return Shim.onUi(() -> {
            ShimDrawn drawn = of(window(windowId));
            if (index < 0 || index >= drawn.elements.size()) {
                return false;
            }
            int platform = action == PRESS ? AccessibilityNodeInfo.ACTION_CLICK
                : action == INCREMENT ? AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
                : action == DECREMENT ? AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                : action == FOCUS ? AccessibilityNodeInfo.ACTION_FOCUS
                : AccessibilityNodeInfo.ACTION_DISMISS;
            AccessibilityNodeProvider provider = window(windowId).getAccessibilityNodeProvider();
            return provider != null && provider.performAction(drawn.elements.get(index).virtualId, platform, null);
        });
    }

    /* Text input. */

    /** Starts or stops text input for a drawn field, with the caret in points. */
    static void textInput(final int windowId, final boolean active, final float x, final float y, final float width, final float height) {
        Shim.onUi(new Runnable() {
            @Override
            public void run() {
                of(window(windowId)).setTextInput(active, x, y, width, height);
            }
        });
    }

    private void setTextInput(boolean active, float x, float y, float width, float height) {
        InputMethodManager manager = (InputMethodManager) window.getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
        caret.set(Shim.pixels(x), Shim.pixels(y), Shim.pixels(x + width), Shim.pixels(y + height));
        if (active != textInput) {
            textInput = active;
            if (manager != null) {
                manager.restartInput(window);
            }
            if (active) {
                window.requestFocus();
                if (manager != null) {
                    manager.showSoftInput(window, 0);
                }
            } else if (manager != null) {
                manager.hideSoftInputFromWindow(window.getWindowToken(), 0);
            }
        }
        if (active && manager != null) {
            int[] origin = new int[2];
            window.getLocationOnScreen(origin);
            Matrix matrix = new Matrix();
            matrix.setTranslate(origin[0], origin[1]);
            CursorAnchorInfo anchor = new CursorAnchorInfo.Builder().setMatrix(matrix)
                .setInsertionMarkerLocation(caret.left, caret.top, caret.bottom, caret.bottom, CursorAnchorInfo.FLAG_HAS_VISIBLE_REGION).build();
            manager.updateCursorAnchorInfo(window, anchor);
        }
    }

    /** The caret given the input method, on the screen in pixels: 0 x, 1 y, 2 width, 3 height. */
    static float caret(final int windowId, final int component) {
        return Shim.onUi(() -> {
            ShimDrawn drawn = of(window(windowId));
            int[] origin = new int[2];
            drawn.window.getLocationOnScreen(origin);
            Rect at = drawn.caret;
            return (float) (component == 0 ? origin[0] + at.left : component == 1 ? origin[1] + at.top : component == 2 ? at.width() : at.height());
        });
    }

    /** Drops the composition. */
    static void clearComposition(final int windowId) {
        Shim.onUi(new Runnable() {
            @Override
            public void run() {
                ShimDrawn drawn = of(window(windowId));
                if (drawn.connection != null) {
                    drawn.connection.cancel();
                }
                InputMethodManager manager = (InputMethodManager) drawn.window.getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
                if (manager != null && drawn.textInput) {
                    manager.restartInput(drawn.window);
                }
            }
        });
    }

    /** The window's InputConnection while a drawn field takes text, else null. */
    InputConnection connect(EditorInfo info) {
        if (!textInput) {
            return null;
        }
        info.inputType = InputType.TYPE_CLASS_TEXT;
        info.imeOptions = EditorInfo.IME_FLAG_NO_FULLSCREEN | EditorInfo.IME_FLAG_NO_EXTRACT_UI | EditorInfo.IME_ACTION_NONE;
        info.initialSelStart = 0;
        info.initialSelEnd = 0;
        connection = new Connection(window, this);
        return connection;
    }

    /** Drives the window's InputConnection as the input method does. kind: 1 commit, 2 compose, 3 command. */
    static boolean deliver(final int windowId, final int kind, final String text, final int start, final int length) {
        return Shim.onUi(() -> {
            ShimDrawn drawn = of(window(windowId));
            if (!drawn.textInput) {
                return false;
            }
            Connection target = drawn.connection != null ? drawn.connection : new Connection(drawn.window, drawn);
            drawn.connection = target;
            if (kind == 1) {
                return target.commitText(text, 1);
            }
            if (kind == 2) {
                if (text.isEmpty()) {
                    target.cancel();
                    return true;
                }
                target.selection = new int[] {start, length};
                return target.setComposingText(text, 1);
            }
            Shim.push(TEXT_COMMAND, drawn.window.id, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.0, text);
            return true;
        });
    }

    /** Sends a key through the activity, as a hardware key would arrive. */
    static boolean deliverKey(final int windowId, final int keyCode) {
        return Shim.onUi(() -> {
            Shim.Window target = window(windowId);
            if (!(target.getContext() instanceof android.app.Activity)) {
                return false;
            }
            android.app.Activity activity = (android.app.Activity) target.getContext();
            boolean down = activity.dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_DOWN, keyCode));
            boolean up = activity.dispatchKeyEvent(new KeyEvent(KeyEvent.ACTION_UP, keyCode));
            return down || up || true;
        });
    }

    /** Characters (code points) in the first `units` UTF-16 units: the shim's TEXT_EDITING offsets. */
    private static int characters(String text, int units) {
        return text.codePointCount(0, Math.max(0, Math.min(units, text.length())));
    }

    /** What the input method sends, as the program's TEXT_ events. Nothing
     * is kept in an editable here: the drawn field owns its text, so the
     * connection reports and forgets. */
    static final class Connection extends BaseInputConnection {
        private final ShimDrawn drawn;
        private String composing = "";
        int[] selection;

        Connection(View view, ShimDrawn drawn) {
            super(view, false);
            this.drawn = drawn;
        }

        private void push(int type, String text, int data1, int data2) {
            Shim.push(type, drawn.window.id, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, data1, data2, 0, 0.0, text);
        }

        private void compose(String text, int cursor) {
            composing = text;
            if (selection != null) {
                String units = text;
                int begin = Math.min(selection[0], units.length());
                int end = Math.min(selection[0] + selection[1], units.length());
                push(TEXT_EDITING, text, characters(text, begin), characters(text, end) - characters(text, begin));
                selection = null;
            } else {
                push(TEXT_EDITING, text, characters(text, cursor), 0);
            }
        }

        void cancel() {
            if (!composing.isEmpty()) {
                compose("", 0);
            }
        }

        @Override
        public boolean commitText(CharSequence text, int newCursorPosition) {
            if (!composing.isEmpty()) {
                compose("", 0);
            }
            if (text.length() > 0) {
                push(Shim.TEXT_INPUT, text.toString(), 0, 0);
            }
            return true;
        }

        @Override
        public boolean setComposingText(CharSequence text, int newCursorPosition) {
            String value = text.toString();
            int cursor = newCursorPosition > 0 ? value.length() + newCursorPosition - 1 : value.length() + newCursorPosition;
            compose(value, Math.max(0, Math.min(value.length(), cursor)));
            return true;
        }

        @Override
        public boolean finishComposingText() {
            String done = composing;
            if (!done.isEmpty()) {
                compose("", 0);
                push(Shim.TEXT_INPUT, done, 0, 0);
            }
            return true;
        }

        @Override
        public boolean deleteSurroundingText(int beforeLength, int afterLength) {
            for (int count = 0; count < beforeLength; count++) {
                push(TEXT_COMMAND, "deleteBackward:", 0, 0);
            }
            for (int count = 0; count < afterLength; count++) {
                push(TEXT_COMMAND, "deleteForward:", 0, 0);
            }
            return true;
        }

        @Override
        public boolean performEditorAction(int action) {
            push(TEXT_COMMAND, "insertNewline:", 0, 0);
            return true;
        }

        @Override
        public boolean performContextMenuAction(int id) {
            if (id == android.R.id.selectAll) {
                push(TEXT_COMMAND, "selectAll:", 0, 0);
                return true;
            }
            return false;
        }

        @Override
        public CharSequence getTextBeforeCursor(int length, int flags) {
            return "";
        }

        @Override
        public CharSequence getTextAfterCursor(int length, int flags) {
            return "";
        }
    }

    static List<Element> elementsOf(Shim.Window window) {
        return window.drawn == null ? new ArrayList<>() : window.drawn.elements;
    }
}
