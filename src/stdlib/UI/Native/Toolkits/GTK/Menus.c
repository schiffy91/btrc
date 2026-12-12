/* Menus as GNOME has them: the application's menu bar is the primary menu
 * behind the header bar's menu button, and a context menu is a
 * GtkPopoverMenu at the pointer. Both are GMenu models whose items are
 * actions; choosing one queues BTRC_SHIM_EVENT_MENU_CHOSEN (Menu.h). */
#include "Gtk.h"

/* What a chosen item reports. */
typedef struct Choice {
	unsigned int window;
	int token;
	int id;
	int kind;
} Choice;

/* The menu bar: the tree, kept until BTRC dismisses it. */
static BtrcShimMenu* applicationBar;

static void pushMenu(unsigned int window, int token, int id, bool chosen) {
	BtrcShimEvent event = {0};
	event.type = chosen ? BTRC_SHIM_EVENT_MENU_CHOSEN : BTRC_SHIM_EVENT_MENU_DISMISSED;
	event.window = window;
	event.data1 = token;
	event.data2 = id;
	btrcGtkPush(&event, NULL);
}

/* The standard edit items act on the widget with the keyboard, as GTK's own
 * context menus do. */
static void standardEdit(unsigned int windowId, int action) {
	static const char* const actions[] = {NULL, "clipboard.cut", "clipboard.copy", "clipboard.paste", "selection.select-all"};
	BtrcShimWindow* window = btrcGtkWindowWithId(windowId);
	GtkWidget* focus = window == NULL ? NULL : gtk_window_get_focus(GTK_WINDOW(window->window));
	if (focus != NULL && action > 0 && action < 5) { gtk_widget_activate_action(focus, actions[action], NULL); }
}

static void freeClosureData(gpointer data, GClosure* closure) {
	(void)closure;
	g_free(data);
}

static void onActivate(GSimpleAction* action, GVariant* parameter, gpointer data) {
	const Choice* choice = data;
	(void)action;
	(void)parameter;
	if (choice->kind == BTRC_MENU_STANDARD_EDIT) { standardEdit(choice->window, choice->id); }
	else { pushMenu(choice->window, choice->token, choice->id, true); }
}

/* A key chord's name (KeyChord.keyName) as GDK's key. */
static guint keyvalOf(const char* key) {
	static const struct {
		const char* name;
		guint keyval;
	} keys[] = {
		{"PageDown", GDK_KEY_Page_Down}, {"PageUp", GDK_KEY_Page_Up}, {"Enter", GDK_KEY_Return}, {"Return", GDK_KEY_Return},
		{"Escape", GDK_KEY_Escape}, {"Delete", GDK_KEY_Delete}, {"Backspace", GDK_KEY_BackSpace}, {"Tab", GDK_KEY_Tab},
		{"Space", GDK_KEY_space}, {"Left", GDK_KEY_Left}, {"Right", GDK_KEY_Right}, {"Up", GDK_KEY_Up}, {"Down", GDK_KEY_Down},
		{"Home", GDK_KEY_Home}, {"End", GDK_KEY_End}, {"Plus", GDK_KEY_plus}, {"Minus", GDK_KEY_minus}, {"Comma", GDK_KEY_comma},
		{"Period", GDK_KEY_period}, {"Slash", GDK_KEY_slash}, {"Equal", GDK_KEY_equal},
	};
	if (key == NULL || key[0] == '\0') { return 0; }
	if (key[1] == '\0') { return gdk_keyval_to_lower(gdk_unicode_to_keyval((guint)(unsigned char)key[0])); }
	for (size_t index = 0; index < G_N_ELEMENTS(keys); index++) {
		if (g_ascii_strcasecmp(keys[index].name, key) == 0) { return keys[index].keyval; }
	}
	guint keyval = gdk_keyval_from_name(key);
	return keyval == GDK_KEY_VoidSymbol ? 0 : keyval;
}

static GdkModifierType gdkModifiersOf(unsigned int modifiers) {
	GdkModifierType mask = 0;
	if (modifiers & BTRC_SHIM_MOD_SHIFT) { mask |= GDK_SHIFT_MASK; }
	if (modifiers & BTRC_SHIM_MOD_CTRL) { mask |= GDK_CONTROL_MASK; }
	if (modifiers & BTRC_SHIM_MOD_ALT) { mask |= GDK_ALT_MASK; }
	if (modifiers & BTRC_SHIM_MOD_GUI) { mask |= GDK_SUPER_MASK; }
	return mask;
}

/* The items under `parent` (its one-based index; zero is the root), with
 * separators turned into sections as GNOME draws them. Each item's action
 * is `prefix`.item<index> in `group`. A shortcut goes into `shortcuts`. */
static GMenu* build(const BtrcShimMenu* tree, int parent, unsigned int window, const char* prefix, GSimpleActionGroup* group, GtkShortcutController* shortcuts) {
	GMenu* menu = g_menu_new();
	GMenu* section = g_menu_new();
	for (int index = 0; index < tree->count; index++) {
		const BtrcShimMenuItem* row = &tree->items[index];
		if (row->parent != parent) { continue; }
		if (row->kind == BTRC_MENU_SEPARATOR) {
			if (g_menu_model_get_n_items(G_MENU_MODEL(section)) > 0) {
				g_menu_append_section(menu, NULL, G_MENU_MODEL(section));
				g_object_unref(section);
				section = g_menu_new();
			}
			continue;
		}
		if (row->kind == BTRC_MENU_SUBMENU) {
			GMenu* submenu = build(tree, index + 1, window, prefix, group, shortcuts);
			g_menu_append_submenu(section, row->title, G_MENU_MODEL(submenu));
			g_object_unref(submenu);
			continue;
		}
		char name[32];
		g_snprintf(name, sizeof name, "item%d", index);
		GSimpleAction* action = row->checked ? g_simple_action_new_stateful(name, NULL, g_variant_new_boolean(TRUE)) : g_simple_action_new(name, NULL);
		g_simple_action_set_enabled(action, row->enabled);
		Choice* choice = g_new0(Choice, 1);
		*choice = (Choice){window, tree->token, row->id, row->kind};
		g_signal_connect_data(action, "activate", G_CALLBACK(onActivate), choice, freeClosureData, 0);
		g_action_map_add_action(G_ACTION_MAP(group), G_ACTION(action));
		g_object_unref(action);
		char* detailed = g_strdup_printf("%s.%s", prefix, name);
		GMenuItem* item = g_menu_item_new(row->title, detailed);
		guint keyval = keyvalOf(row->key);
		if (keyval != 0) {
			GdkModifierType mask = gdkModifiersOf(row->modifiers);
			char* accel = gtk_accelerator_name(keyval, mask);
			g_menu_item_set_attribute(item, "accel", "s", accel);
			g_free(accel);
			if (shortcuts != NULL) { gtk_shortcut_controller_add_shortcut(shortcuts, gtk_shortcut_new(gtk_keyval_trigger_new(keyval, mask), gtk_named_action_new(detailed))); }
		}
		g_menu_append_item(section, item);
		g_object_unref(item);
		g_free(detailed);
	}
	if (g_menu_model_get_n_items(G_MENU_MODEL(section)) > 0) { g_menu_append_section(menu, NULL, G_MENU_MODEL(section)); }
	g_object_unref(section);
	return menu;
}

bool btrcShimHasMenuBar(void) { return true; }

bool btrcShimHasContextMenus(void) { return true; }

/* The primary menu in one window's header bar, and its shortcuts. */
void btrcGtkAttachMenuBar(BtrcShimWindow* window) {
	if (window->primaryMenu != NULL) {
		adw_header_bar_remove(ADW_HEADER_BAR(window->header), window->primaryMenu);
		window->primaryMenu = NULL;
	}
	if (window->shortcuts != NULL) {
		gtk_widget_remove_controller(window->window, window->shortcuts);
		window->shortcuts = NULL;
	}
	gtk_widget_insert_action_group(window->window, "btrcbar", NULL);
	if (applicationBar == NULL) { return; }
	GSimpleActionGroup* group = g_simple_action_group_new();
	GtkEventController* shortcuts = gtk_shortcut_controller_new();
	gtk_event_controller_set_propagation_phase(shortcuts, GTK_PHASE_CAPTURE);
	GMenu* model = build(applicationBar, 0, window->id, "btrcbar", group, GTK_SHORTCUT_CONTROLLER(shortcuts));
	gtk_widget_insert_action_group(window->window, "btrcbar", G_ACTION_GROUP(group));
	g_object_unref(group);
	gtk_widget_add_controller(window->window, shortcuts);
	window->shortcuts = shortcuts;
	GtkWidget* button = gtk_menu_button_new();
	gtk_menu_button_set_icon_name(GTK_MENU_BUTTON(button), "open-menu-symbolic");
	gtk_menu_button_set_primary(GTK_MENU_BUTTON(button), TRUE);
	gtk_widget_set_tooltip_text(button, "Main Menu");
	gtk_menu_button_set_menu_model(GTK_MENU_BUTTON(button), G_MENU_MODEL(model));
	g_object_unref(model);
	adw_header_bar_pack_end(ADW_HEADER_BAR(window->header), button);
	window->primaryMenu = button;
}

typedef struct Popup {
	BtrcShimWindow* window;
	unsigned int windowId;
	int token;
	GtkWidget* popover;
} Popup;

static void dropPopup(BtrcShimWindow* window) {
	GtkWidget* popover = window->popup;
	if (popover == NULL) { return; }
	window->popup = NULL;
	if (window->popupMenu != NULL) {
		window->popupMenu->platform = NULL;
		window->popupMenu = NULL;
	}
	g_signal_handler_disconnect(popover, window->popupClosed);
	gtk_popover_popdown(GTK_POPOVER(popover));
	gtk_widget_unparent(popover);
	gtk_widget_insert_action_group(window->content, "btrcpopup", NULL);
}

/* A choice is queued as the item is activated, which may be after the
 * popover closes: the dismissal waits for the loop's next idle turn, so it
 * always follows. */
static gboolean afterClose(gpointer data) {
	Popup* popup = data;
	BtrcShimWindow* window = btrcGtkWindowWithId(popup->windowId);
	if (window != NULL && window->popup == popup->popover) {
		dropPopup(window);
		pushMenu(popup->windowId, popup->token, 0, false);
	}
	g_object_unref(popup->popover);
	g_free(popup);
	return G_SOURCE_REMOVE;
}

static void onPopupClosed(GtkPopover* popover, gpointer data) {
	(void)popover;
	Popup* popup = g_new0(Popup, 1);
	*popup = *(Popup*)data;
	g_object_ref(popup->popover);
	g_idle_add(afterClose, popup);
}

bool btrcShimMenuPresent(BtrcShimMenu* tree, BtrcShimWindow* window, double x, double y) {
	if (tree == NULL) { return false; }
	if (tree->bar) {
		if (applicationBar != NULL && applicationBar != tree) { btrcShimMenuDismiss(applicationBar); }
		applicationBar = tree;
		for (GList* link = btrcGtkWindowList(); link != NULL; link = link->next) { btrcGtkAttachMenuBar(link->data); }
		return true;
	}
	if (window == NULL || !isfinite(x) || !isfinite(y)) { return false; }
	dropPopup(window);
	GSimpleActionGroup* group = g_simple_action_group_new();
	GMenu* model = build(tree, 0, window->id, "btrcpopup", group, NULL);
	gtk_widget_insert_action_group(window->content, "btrcpopup", G_ACTION_GROUP(group));
	g_object_unref(group);
	GtkWidget* popover = gtk_popover_menu_new_from_model(G_MENU_MODEL(model));
	g_object_unref(model);
	gtk_widget_set_parent(popover, window->content);
	gtk_popover_set_has_arrow(GTK_POPOVER(popover), FALSE);
	gtk_widget_set_halign(popover, GTK_ALIGN_START);
	GdkRectangle at = {(int)fmax(0.0, x), (int)fmax(0.0, y), 1, 1};
	gtk_popover_set_pointing_to(GTK_POPOVER(popover), &at);
	gtk_popover_set_position(GTK_POPOVER(popover), GTK_POS_BOTTOM);
	Popup* popup = g_new0(Popup, 1);
	*popup = (Popup){window, window->id, tree->token, popover};
	window->popupClosed = g_signal_connect_data(popover, "closed", G_CALLBACK(onPopupClosed), popup, freeClosureData, 0);
	window->popup = popover;
	window->popupMenu = tree;
	tree->platform = window;
	gtk_popover_popup(GTK_POPOVER(popover));
	return true;
}

/* Every native reference to the tree goes before this returns. */
void btrcShimMenuDismiss(BtrcShimMenu* tree) {
	if (tree == NULL) { return; }
	if (tree == applicationBar) {
		applicationBar = NULL;
		for (GList* link = btrcGtkWindowList(); link != NULL; link = link->next) { btrcGtkAttachMenuBar(link->data); }
		return;
	}
	BtrcShimWindow* window = tree->platform;
	if (window != NULL && window->popupMenu == tree) { dropPopup(window); }
	tree->platform = NULL;
}

void btrcGtkForgetWindowMenus(BtrcShimWindow* window) { dropPopup(window); }
