/* Menus as KDE has them: the application's menu bar is each window's
 * QMenuBar, which Plasma may show in its global menu, and a context menu is
 * a QMenu at the pointer. Choosing an item queues
 * BTRC_SHIM_EVENT_MENU_CHOSEN (Menu.h). */
#include "Qt.h"
#include <QtCore/QTimer>
#include <QtGui/QAction>
#include <QtGui/QKeySequence>
#include <QtWidgets/QApplication>
#include <QtWidgets/QMenu>
#include <QtWidgets/QMenuBar>

namespace {

/* The menu bar: the tree, kept until BTRC dismisses it. */
BtrcShimMenu* applicationBar;

void pushMenu(unsigned int window, int token, int id, bool chosen) {
	BtrcShimEvent event = {};
	event.type = chosen ? BTRC_SHIM_EVENT_MENU_CHOSEN : BTRC_SHIM_EVENT_MENU_DISMISSED;
	event.window = window;
	event.data1 = token;
	event.data2 = id;
	btrcQtPush(event);
}

/* The standard edit items act on the widget with the keyboard, as Qt's own
 * context menus do. */
void standardEdit(int action) {
	static const char* const methods[] = {nullptr, "cut", "copy", "paste", "selectAll"};
	QWidget* focus = QApplication::focusWidget();
	if (focus != nullptr && action > 0 && action < 5) { QMetaObject::invokeMethod(focus, methods[action]); }
}

/* A key chord's name (KeyChord.keyName) as Qt's key. */
int keyOf(const char* key) {
	static const struct {
		const char* name;
		int key;
	} keys[] = {
		{"PageDown", Qt::Key_PageDown}, {"PageUp", Qt::Key_PageUp}, {"Enter", Qt::Key_Return}, {"Return", Qt::Key_Return}, {"Escape", Qt::Key_Escape},
		{"Delete", Qt::Key_Delete}, {"Backspace", Qt::Key_Backspace}, {"Tab", Qt::Key_Tab}, {"Space", Qt::Key_Space}, {"Left", Qt::Key_Left},
		{"Right", Qt::Key_Right}, {"Up", Qt::Key_Up}, {"Down", Qt::Key_Down}, {"Home", Qt::Key_Home}, {"End", Qt::Key_End}, {"Plus", Qt::Key_Plus},
		{"Minus", Qt::Key_Minus}, {"Comma", Qt::Key_Comma}, {"Period", Qt::Key_Period}, {"Slash", Qt::Key_Slash}, {"Equal", Qt::Key_Equal},
	};
	if (key == nullptr || key[0] == '\0') { return 0; }
	for (const auto& known : keys) {
		if (qstricmp(known.name, key) == 0) { return known.key; }
	}
	QKeySequence parsed = QKeySequence::fromString(QString::fromUtf8(key), QKeySequence::PortableText);
	return parsed.isEmpty() ? 0 : parsed[0].key();
}

Qt::KeyboardModifiers qtModifiersOf(unsigned int modifiers) {
	Qt::KeyboardModifiers mask;
	if (modifiers & BTRC_SHIM_MOD_SHIFT) { mask |= Qt::ShiftModifier; }
	if (modifiers & BTRC_SHIM_MOD_CTRL) { mask |= Qt::ControlModifier; }
	if (modifiers & BTRC_SHIM_MOD_ALT) { mask |= Qt::AltModifier; }
	if (modifiers & BTRC_SHIM_MOD_GUI) { mask |= Qt::MetaModifier; }
	return mask;
}

/* The items under `parent` (its one-based index; zero is the root) into
 * `menu`, each reporting to `window`. */
void build(QMenu* menu, const BtrcShimMenu* tree, int parent, unsigned int window) {
	for (int index = 0; index < tree->count; index++) {
		const BtrcShimMenuItem& row = tree->items[index];
		if (row.parent != parent) { continue; }
		QString title = QString::fromUtf8(row.title == nullptr ? "" : row.title);
		if (row.kind == BTRC_MENU_SEPARATOR) {
			menu->addSeparator();
			continue;
		}
		if (row.kind == BTRC_MENU_SUBMENU) {
			QMenu* submenu = menu->addMenu(title);
			submenu->setEnabled(row.enabled);
			build(submenu, tree, index + 1, window);
			continue;
		}
		QAction* action = menu->addAction(title);
		action->setEnabled(row.enabled);
		if (row.checked) {
			action->setCheckable(true);
			action->setChecked(true);
		}
		int key = keyOf(row.key);
		if (key != 0) { action->setShortcut(QKeySequence(QKeyCombination(qtModifiersOf(row.modifiers), (Qt::Key)key))); }
		int token = tree->token;
		int id = row.id;
		int kind = row.kind;
		QObject::connect(action, &QAction::triggered, action, [window, token, id, kind] {
			if (kind == BTRC_MENU_STANDARD_EDIT) { standardEdit(id); }
			else { pushMenu(window, token, id, true); }
		});
	}
}

/* A context menu being shown, by the window it belongs to. */
QHash<unsigned int, QPointer<QMenu>> popups;

void dropPopup(BtrcShimWindow* window) {
	QPointer<QMenu> menu = popups.take(window->id);
	if (window->popupMenu != nullptr) {
		window->popupMenu->platform = nullptr;
		window->popupMenu = nullptr;
	}
	if (menu != nullptr) {
		menu->disconnect();
		menu->hide();
		menu->deleteLater();
	}
}

} // namespace

bool btrcShimHasMenuBar(void) { return true; }

bool btrcShimHasContextMenus(void) { return true; }

/* The menu bar of one window, with its shortcuts. The content keeps its size. */
void btrcQtAttachMenuBar(BtrcShimWindow* window) {
	QWidget* old = window->window->menuWidget();
	int width = window->width;
	int height = window->height;
	if (applicationBar == nullptr) {
		if (old != nullptr) {
			window->window->setMenuWidget(nullptr);
			delete old;
			btrcShimWindowSetSize(window, width, height);
		}
		return;
	}
	auto* bar = new QMenuBar;
	auto* root = new QMenu(bar);
	build(root, applicationBar, 0, window->id);
	for (QAction* action : root->actions()) { bar->addAction(action); }
	window->window->setMenuBar(bar);
	if (width > 0 && height > 0) { btrcShimWindowSetSize(window, width, height); }
}

bool btrcShimMenuPresent(BtrcShimMenu* tree, BtrcShimWindow* window, double x, double y) {
	if (tree == nullptr) { return false; }
	if (tree->bar) {
		if (applicationBar != nullptr && applicationBar != tree) { btrcShimMenuDismiss(applicationBar); }
		applicationBar = tree;
		for (BtrcShimWindow* each : btrcQtWindows()) { btrcQtAttachMenuBar(each); }
		return true;
	}
	if (window == nullptr || !qIsFinite(x) || !qIsFinite(y)) { return false; }
	dropPopup(window);
	auto* menu = new QMenu(window->content);
	build(menu, tree, 0, window->id);
	unsigned int windowId = window->id;
	int token = tree->token;
	/* A choice is reported as the item is triggered, after the menu hides:
	 * the dismissal waits for the loop's next turn, so it always follows. */
	QObject::connect(menu, &QMenu::aboutToHide, menu, [windowId, token, menu] {
		QTimer::singleShot(0, menu, [windowId, token, menu] {
			BtrcShimWindow* owner = btrcQtWindowWithId(windowId);
			if (owner == nullptr || popups.value(windowId) != menu) { return; }
			dropPopup(owner);
			pushMenu(windowId, token, 0, false);
		});
	});
	popups.insert(window->id, menu);
	window->popupMenu = tree;
	tree->platform = window;
	menu->popup(window->content->mapToGlobal(QPoint((int)qMax(0.0, x), (int)qMax(0.0, y))));
	return true;
}

/* Every native reference to the tree goes before this returns. */
void btrcShimMenuDismiss(BtrcShimMenu* tree) {
	if (tree == nullptr) { return; }
	if (tree == applicationBar) {
		applicationBar = nullptr;
		for (BtrcShimWindow* each : btrcQtWindows()) { btrcQtAttachMenuBar(each); }
		return;
	}
	auto* window = static_cast<BtrcShimWindow*>(tree->platform);
	if (window != nullptr && window->popupMenu == tree) { dropPopup(window); }
	tree->platform = nullptr;
}

void btrcQtForgetWindowMenus(BtrcShimWindow* window) { dropPopup(window); }
