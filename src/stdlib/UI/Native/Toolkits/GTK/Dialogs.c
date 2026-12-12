/* Alerts and file choosers: libadwaita's alert dialog, attached to its
 * window as GNOME shows one, and GTK's file dialog, which goes through the
 * desktop portal where there is one. An alert runs the loop until it is
 * answered, as the shim's contract says; a file dialog is a transaction BTRC
 * polls. */
#include "Gtk.h"

typedef struct Answer {
	bool done;
	char* response;
} Answer;

static void onChosen(GObject* source, GAsyncResult* result, gpointer data) {
	Answer* answer = data;
	answer->response = g_strdup(adw_alert_dialog_choose_finish(ADW_ALERT_DIALOG(source), result));
	answer->done = true;
}

/* Show the dialog over the window and turn the loop until it is answered. */
static char* ask(BtrcShimWindow* window, AdwAlertDialog* dialog) {
	Answer answer = {false, NULL};
	g_object_ref_sink(dialog);
	adw_alert_dialog_choose(dialog, window == NULL ? NULL : window->window, NULL, onChosen, &answer);
	while (!answer.done) { g_main_context_iteration(NULL, TRUE); }
	g_object_unref(dialog);
	return answer.response;
}

static AdwAlertDialog* alertOf(const char* title, const char* message) {
	return ADW_ALERT_DIALOG(adw_alert_dialog_new(title == NULL || title[0] == '\0' ? NULL : title, message == NULL || message[0] == '\0' ? NULL : message));
}

void btrcShimWindowShowMessage(BtrcShimWindow* window, const char* title, const char* message) {
	AdwAlertDialog* dialog = alertOf(title, message);
	adw_alert_dialog_add_response(dialog, "close", "_OK");
	adw_alert_dialog_set_default_response(dialog, "close");
	adw_alert_dialog_set_close_response(dialog, "close");
	g_free(ask(window, dialog));
}

/* The buttons in the order given, the first the default; Escape dismisses. */
int btrcShimWindowConfirm(BtrcShimWindow* window, const char* title, const char* message, const char* packedButtons, int count) {
	AdwAlertDialog* dialog = alertOf(title, message);
	char** labels = g_strsplit(packedButtons == NULL ? "" : packedButtons, "\x1f", count > 0 ? count : 1);
	int added = 0;
	for (int index = 0; index < count && labels[index] != NULL; index++) {
		char id[16];
		g_snprintf(id, sizeof id, "%d", index);
		adw_alert_dialog_add_response(dialog, id, labels[index]);
		added++;
	}
	g_strfreev(labels);
	if (added == 0) { adw_alert_dialog_add_response(dialog, "0", "_OK"); }
	adw_alert_dialog_set_default_response(dialog, "0");
	adw_alert_dialog_set_close_response(dialog, "dismissed");
	char* response = ask(window, dialog);
	int chosen = -1;
	if (response != NULL && g_ascii_isdigit(response[0])) { chosen = atoi(response); }
	g_free(response);
	return chosen;
}

char* btrcShimWindowPrompt(BtrcShimWindow* window, const char* title, const char* message, const char* defaultValue, const char* placeholder, const char* confirmLabel, const char* cancelLabel) {
	AdwAlertDialog* dialog = alertOf(title, message);
	GtkWidget* entry = gtk_entry_new();
	gtk_editable_set_text(GTK_EDITABLE(entry), defaultValue == NULL ? "" : defaultValue);
	if (placeholder != NULL) { gtk_entry_set_placeholder_text(GTK_ENTRY(entry), placeholder); }
	gtk_entry_set_activates_default(GTK_ENTRY(entry), TRUE);
	adw_alert_dialog_set_extra_child(dialog, entry);
	adw_alert_dialog_add_response(dialog, "cancel", cancelLabel == NULL || cancelLabel[0] == '\0' ? "_Cancel" : cancelLabel);
	adw_alert_dialog_add_response(dialog, "confirm", confirmLabel == NULL || confirmLabel[0] == '\0' ? "_OK" : confirmLabel);
	adw_alert_dialog_set_response_appearance(dialog, "confirm", ADW_RESPONSE_SUGGESTED);
	adw_alert_dialog_set_default_response(dialog, "confirm");
	adw_alert_dialog_set_close_response(dialog, "cancel");
	g_object_ref(entry);
	char* response = ask(window, dialog);
	char* text = response != NULL && strcmp(response, "confirm") == 0 ? strdup(gtk_editable_get_text(GTK_EDITABLE(entry))) : NULL;
	g_object_unref(entry);
	g_free(response);
	return text;
}

/* One file dialog: 0 while it is open, then 1 chosen, 2 cancelled,
 * 3 failed, 4 unavailable. The dialog's callback holds one reference and
 * BTRC the other. */
struct BtrcShimFileDialog {
	int state;
	int owners;
	int mode;
	GPtrArray* paths;
};

struct BtrcShimFolderDialog {
	BtrcShimFileDialog* dialog;
};

enum { OPEN_FILE = 1, OPEN_FILES, OPEN_DIRECTORY, OPEN_DIRECTORIES, OPEN_FILES_AND_DIRECTORIES, SAVE_FILE };

static void releaseDialog(BtrcShimFileDialog* dialog) {
	if (--dialog->owners > 0) { return; }
	g_ptr_array_unref(dialog->paths);
	free(dialog);
}

static void addPath(BtrcShimFileDialog* dialog, GFile* file) {
	char* path = g_file_get_path(file);
	if (path != NULL) { g_ptr_array_add(dialog->paths, path); }
}

static void onFilesChosen(GObject* source, GAsyncResult* result, gpointer data) {
	BtrcShimFileDialog* dialog = data;
	GtkFileDialog* chooser = GTK_FILE_DIALOG(source);
	GError* error = NULL;
	if (dialog->mode == OPEN_FILES || dialog->mode == OPEN_DIRECTORIES) {
		GListModel* files = dialog->mode == OPEN_FILES ? gtk_file_dialog_open_multiple_finish(chooser, result, &error) : gtk_file_dialog_select_multiple_folders_finish(chooser, result, &error);
		for (guint index = 0; files != NULL && index < g_list_model_get_n_items(files); index++) {
			GFile* file = g_list_model_get_item(files, index);
			addPath(dialog, file);
			g_object_unref(file);
		}
		if (files != NULL) { g_object_unref(files); }
	} else {
		GFile* file = dialog->mode == OPEN_FILE ? gtk_file_dialog_open_finish(chooser, result, &error) : dialog->mode == SAVE_FILE ? gtk_file_dialog_save_finish(chooser, result, &error) : gtk_file_dialog_select_folder_finish(chooser, result, &error);
		if (file != NULL) {
			addPath(dialog, file);
			g_object_unref(file);
		}
	}
	if (dialog->paths->len > 0) { dialog->state = 1; }
	else if (error != NULL && g_error_matches(error, GTK_DIALOG_ERROR, GTK_DIALOG_ERROR_DISMISSED)) { dialog->state = 2; }
	else {
		btrcGtkFail(error != NULL ? error->message : "the file dialog chose no local file");
		dialog->state = 3;
	}
	g_clear_error(&error);
	releaseDialog(dialog);
}

/* Filters arrive as lines of a label, a tab and extensions separated by commas. */
static void applyFilters(GtkFileDialog* chooser, const char* filters) {
	if (filters == NULL || filters[0] == '\0') { return; }
	GListStore* store = g_list_store_new(GTK_TYPE_FILE_FILTER);
	char** lines = g_strsplit(filters, "\n", -1);
	for (char** line = lines; *line != NULL; line++) {
		char** parts = g_strsplit(*line, "\t", 2);
		if (parts[0] != NULL && parts[1] != NULL) {
			GtkFileFilter* filter = gtk_file_filter_new();
			gtk_file_filter_set_name(filter, parts[0]);
			char** extensions = g_strsplit(parts[1], ",", -1);
			for (char** extension = extensions; *extension != NULL; extension++) {
				const char* suffix = (*extension)[0] == '.' ? *extension + 1 : *extension;
				if (strcmp(suffix, "*") == 0 || suffix[0] == '\0') { gtk_file_filter_add_pattern(filter, "*"); }
				else { gtk_file_filter_add_suffix(filter, suffix); }
			}
			g_strfreev(extensions);
			g_list_store_append(store, filter);
			g_object_unref(filter);
		}
		g_strfreev(parts);
	}
	g_strfreev(lines);
	if (g_list_model_get_n_items(G_LIST_MODEL(store)) > 0) { gtk_file_dialog_set_filters(chooser, G_LIST_MODEL(store)); }
	g_object_unref(store);
}

BtrcShimFileDialog* btrcShimFileDialogOpen(BtrcShimWindow* window, int mode, const char* title, const char* initialDirectory, const char* defaultName, const char* filters, bool canCreateDirectories) {
	(void)canCreateDirectories;
	BtrcShimFileDialog* dialog = calloc(1, sizeof *dialog);
	if (dialog == NULL) { return NULL; }
	dialog->owners = 1;
	dialog->mode = mode;
	dialog->paths = g_ptr_array_new_with_free_func(g_free);
	if (mode < OPEN_FILE || mode > SAVE_FILE) {
		btrcGtkFail("invalid file picker mode");
		dialog->state = 3;
		return dialog;
	}
	if (mode == OPEN_FILES_AND_DIRECTORIES) {
		btrcGtkFail("GTK's file dialog cannot choose files and folders together");
		dialog->state = 4;
		return dialog;
	}
	GtkFileDialog* chooser = gtk_file_dialog_new();
	if (title != NULL && title[0] != '\0') { gtk_file_dialog_set_title(chooser, title); }
	gtk_file_dialog_set_modal(chooser, TRUE);
	if (initialDirectory != NULL && initialDirectory[0] != '\0') {
		GFile* folder = g_file_new_for_path(initialDirectory);
		gtk_file_dialog_set_initial_folder(chooser, folder);
		g_object_unref(folder);
	}
	if (mode == SAVE_FILE && defaultName != NULL && defaultName[0] != '\0') { gtk_file_dialog_set_initial_name(chooser, defaultName); }
	if (mode != OPEN_DIRECTORY && mode != OPEN_DIRECTORIES) { applyFilters(chooser, filters); }
	GtkWindow* parent = window == NULL ? NULL : GTK_WINDOW(window->window);
	dialog->owners = 2;
	switch (mode) {
	case OPEN_FILE: gtk_file_dialog_open(chooser, parent, NULL, onFilesChosen, dialog); break;
	case OPEN_FILES: gtk_file_dialog_open_multiple(chooser, parent, NULL, onFilesChosen, dialog); break;
	case OPEN_DIRECTORY: gtk_file_dialog_select_folder(chooser, parent, NULL, onFilesChosen, dialog); break;
	case OPEN_DIRECTORIES: gtk_file_dialog_select_multiple_folders(chooser, parent, NULL, onFilesChosen, dialog); break;
	default: gtk_file_dialog_save(chooser, parent, NULL, onFilesChosen, dialog); break;
	}
	g_object_unref(chooser);
	return dialog;
}

int btrcShimFileDialogState(BtrcShimFileDialog* dialog) { return dialog == NULL ? 3 : dialog->state; }

int btrcShimFileDialogPathCount(const BtrcShimFileDialog* dialog) { return dialog == NULL ? 0 : (int)dialog->paths->len; }

const char* btrcShimFileDialogPathAt(const BtrcShimFileDialog* dialog, int index) {
	if (dialog == NULL || index < 0 || (guint)index >= dialog->paths->len) { return ""; }
	return g_ptr_array_index(dialog->paths, (guint)index);
}

void btrcShimFileDialogRelease(BtrcShimFileDialog* dialog) {
	if (dialog != NULL) { releaseDialog(dialog); }
}

BtrcShimFolderDialog* btrcShimFolderDialogOpen(BtrcShimWindow* window, const char* initialDirectory, const char* title) {
	BtrcShimFolderDialog* folder = calloc(1, sizeof *folder);
	if (folder == NULL) { return NULL; }
	folder->dialog = btrcShimFileDialogOpen(window, OPEN_DIRECTORY, title, initialDirectory, "", "", true);
	if (folder->dialog == NULL) {
		free(folder);
		return NULL;
	}
	return folder;
}

int btrcShimFolderDialogState(BtrcShimFolderDialog* folder) { return folder == NULL ? 3 : btrcShimFileDialogState(folder->dialog); }

const char* btrcShimFolderDialogPath(const BtrcShimFolderDialog* folder) { return folder == NULL ? "" : btrcShimFileDialogPathAt(folder->dialog, 0); }

void btrcShimFolderDialogRelease(BtrcShimFolderDialog* folder) {
	if (folder == NULL) { return; }
	btrcShimFileDialogRelease(folder->dialog);
	free(folder);
}
