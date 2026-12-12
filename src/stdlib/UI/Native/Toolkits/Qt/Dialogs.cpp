/* Alerts and file choosers: Qt's message box and input dialog, modal over
 * their window, and Qt's file dialog, which the platform theme shows as the
 * desktop's own chooser: KDE's on Plasma, the desktop portal's where Qt is
 * set to use it. An alert runs the loop until it is answered, as the shim's
 * contract says; a file dialog is a transaction BTRC polls. */
#include "Qt.h"
#include <QtWidgets/QFileDialog>
#include <QtWidgets/QInputDialog>
#include <QtWidgets/QLineEdit>
#include <QtWidgets/QMessageBox>
#include <QtWidgets/QPushButton>

namespace {

QWidget* parentOf(BtrcShimWindow* window) { return window == nullptr ? nullptr : window->window; }

QString text(const char* utf8) { return QString::fromUtf8(utf8 == nullptr ? "" : utf8); }

enum { OPEN_FILE = 1, OPEN_FILES, OPEN_DIRECTORY, OPEN_DIRECTORIES, OPEN_FILES_AND_DIRECTORIES, SAVE_FILE };

} // namespace

void btrcShimWindowShowMessage(BtrcShimWindow* window, const char* title, const char* message) {
	QMessageBox box(QMessageBox::Information, text(title), text(message), QMessageBox::Ok, parentOf(window));
	box.setWindowModality(Qt::WindowModal);
	box.exec();
}

/* The buttons in the order given, the first the default; a box closed
 * another way answers -1. */
int btrcShimWindowConfirm(BtrcShimWindow* window, const char* title, const char* message, const char* packedButtons, int count) {
	QMessageBox box(QMessageBox::Question, text(title), text(message), QMessageBox::NoButton, parentOf(window));
	box.setWindowModality(Qt::WindowModal);
	QStringList labels = text(packedButtons).split(QChar(0x1f));
	QList<QAbstractButton*> buttons;
	for (int index = 0; index < count && index < labels.size(); index++) { buttons.append(box.addButton(labels[index], index == 0 ? QMessageBox::AcceptRole : QMessageBox::ActionRole)); }
	if (buttons.isEmpty()) { buttons.append(box.addButton(QMessageBox::Ok)); }
	box.setDefaultButton(qobject_cast<QPushButton*>(buttons.first()));
	box.exec();
	return (int)buttons.indexOf(box.clickedButton());
}

char* btrcShimWindowPrompt(BtrcShimWindow* window, const char* title, const char* message, const char* defaultValue, const char* placeholder, const char* confirmLabel, const char* cancelLabel) {
	QInputDialog dialog(parentOf(window));
	dialog.setWindowModality(Qt::WindowModal);
	dialog.setWindowTitle(text(title));
	dialog.setLabelText(text(message));
	dialog.setInputMode(QInputDialog::TextInput);
	dialog.setTextValue(text(defaultValue));
	if (confirmLabel != nullptr && confirmLabel[0] != '\0') { dialog.setOkButtonText(text(confirmLabel)); }
	if (cancelLabel != nullptr && cancelLabel[0] != '\0') { dialog.setCancelButtonText(text(cancelLabel)); }
	if (auto* field = dialog.findChild<QLineEdit*>()) { field->setPlaceholderText(text(placeholder)); }
	if (dialog.exec() != QDialog::Accepted) { return nullptr; }
	return strdup(dialog.textValue().toUtf8().constData());
}

/* One file dialog: 0 while it is open, then 1 chosen, 2 cancelled,
 * 3 failed, 4 unavailable. The dialog holds a reference while it is open,
 * and BTRC the other. */
struct BtrcShimFileDialog {
	int state = 0;
	int owners = 1;
	QStringList paths;
	QList<QByteArray> encoded;
};

struct BtrcShimFolderDialog {
	BtrcShimFileDialog* dialog = nullptr;
};

static void releaseDialog(BtrcShimFileDialog* dialog) {
	if (--dialog->owners == 0) { delete dialog; }
}

/* Filters arrive as lines of a label, a tab and extensions separated by commas. */
static QStringList filtersOf(const char* filters) {
	QStringList named;
	for (const QString& line : text(filters).split(QChar('\n'), Qt::SkipEmptyParts)) {
		QStringList parts = line.split(QChar('\t'));
		if (parts.size() != 2) { continue; }
		QStringList patterns;
		for (QString extension : parts[1].split(QChar(','), Qt::SkipEmptyParts)) {
			if (extension.startsWith(QChar('.'))) { extension.remove(0, 1); }
			patterns.append(extension == QLatin1String("*") ? QStringLiteral("*") : QStringLiteral("*.") + extension);
		}
		if (!patterns.isEmpty()) { named.append(parts[0] + QStringLiteral(" (") + patterns.join(QChar(' ')) + QChar(')')); }
	}
	return named;
}

BtrcShimFileDialog* btrcShimFileDialogOpen(BtrcShimWindow* window, int mode, const char* title, const char* initialDirectory, const char* defaultName, const char* filters, bool canCreateDirectories) {
	auto* dialog = new BtrcShimFileDialog;
	if (mode < OPEN_FILE || mode > SAVE_FILE) {
		btrcQtFail("invalid file picker mode");
		dialog->state = 3;
		return dialog;
	}
	if (mode == OPEN_FILES_AND_DIRECTORIES || mode == OPEN_DIRECTORIES) {
		btrcQtFail("Qt's file dialog cannot choose several folders, or files and folders together");
		dialog->state = 4;
		return dialog;
	}
	auto* chooser = new QFileDialog(parentOf(window), text(title), text(initialDirectory));
	chooser->setAttribute(Qt::WA_DeleteOnClose);
	chooser->setWindowModality(Qt::WindowModal);
	chooser->setOption(QFileDialog::ReadOnly, !canCreateDirectories && mode != SAVE_FILE);
	if (mode == SAVE_FILE) {
		chooser->setAcceptMode(QFileDialog::AcceptSave);
		chooser->setFileMode(QFileDialog::AnyFile);
		if (defaultName != nullptr && defaultName[0] != '\0') { chooser->selectFile(text(defaultName)); }
	} else if (mode == OPEN_DIRECTORY) {
		chooser->setFileMode(QFileDialog::Directory);
		chooser->setOption(QFileDialog::ShowDirsOnly, true);
	} else {
		chooser->setFileMode(mode == OPEN_FILES ? QFileDialog::ExistingFiles : QFileDialog::ExistingFile);
	}
	QStringList named = filtersOf(filters);
	if (mode != OPEN_DIRECTORY && !named.isEmpty()) { chooser->setNameFilters(named); }
	dialog->owners = 2;
	QObject::connect(chooser, &QDialog::finished, chooser, [dialog, chooser](int result) {
		if (result == QDialog::Accepted) {
			for (const QUrl& url : chooser->selectedUrls()) {
				if (url.isLocalFile()) { dialog->paths.append(url.toLocalFile()); }
			}
			dialog->state = dialog->paths.isEmpty() ? 3 : 1;
			if (dialog->paths.isEmpty()) { btrcQtFail("the file dialog chose no local file"); }
		} else {
			dialog->state = 2;
		}
		for (const QString& path : dialog->paths) { dialog->encoded.append(path.toUtf8()); }
		releaseDialog(dialog);
	});
	chooser->open();
	return dialog;
}

int btrcShimFileDialogState(BtrcShimFileDialog* dialog) { return dialog == nullptr ? 3 : dialog->state; }

int btrcShimFileDialogPathCount(const BtrcShimFileDialog* dialog) { return dialog == nullptr || dialog->state != 1 ? 0 : (int)dialog->encoded.size(); }

const char* btrcShimFileDialogPathAt(const BtrcShimFileDialog* dialog, int index) {
	if (dialog == nullptr || dialog->state != 1 || index < 0 || index >= dialog->encoded.size()) { return ""; }
	return dialog->encoded[index].constData();
}

void btrcShimFileDialogRelease(BtrcShimFileDialog* dialog) {
	if (dialog != nullptr) { releaseDialog(dialog); }
}

BtrcShimFolderDialog* btrcShimFolderDialogOpen(BtrcShimWindow* window, const char* initialDirectory, const char* title) {
	auto* folder = new BtrcShimFolderDialog;
	folder->dialog = btrcShimFileDialogOpen(window, OPEN_DIRECTORY, title, initialDirectory, "", "", true);
	return folder;
}

int btrcShimFolderDialogState(BtrcShimFolderDialog* folder) { return folder == nullptr ? 3 : btrcShimFileDialogState(folder->dialog); }

const char* btrcShimFolderDialogPath(const BtrcShimFolderDialog* folder) { return folder == nullptr ? "" : btrcShimFileDialogPathAt(folder->dialog, 0); }

void btrcShimFolderDialogRelease(BtrcShimFolderDialog* folder) {
	if (folder == nullptr) { return; }
	btrcShimFileDialogRelease(folder->dialog);
	delete folder;
}
