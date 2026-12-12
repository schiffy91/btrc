#ifndef BTRC_SHIM_VIEWS_H
#define BTRC_SHIM_VIEWS_H
/* Composite native views (docs/design/native-and-themed-ui.md, section
 * 8.7): hosts, toolbars, split views, tables, popovers, content dialogs and
 * tab views, and window backdrops. Each group is an optional family of
 * ShimToolkit.h; without it, its creators answer null and its queries zero,
 * false or an empty string.
 *
 * Every object made here is a BtrcShimControl made with the caller's `id`,
 * destroyed by btrcShimControlDestroy, and its events carry that id in
 * `control`. The rules of Shim.h hold: no callbacks, since BTRC polls
 * events; a setter raises no event; strings are UTF-8 and borrowed for the
 * call; everything runs on the thread that called btrcShimInit. Sizes and
 * positions are points.
 *
 * A `symbol` names a glyph of BTRC's symbol set (Library.UI.Icons), as
 * "play.fill"; a toolkit shows its own glyph for the name, or the label
 * alone where it has none. Null or "" means no symbol. */
#include <stdbool.h>
#include "Shim.h"
#include "ShimControls.h"
#include "Menu.h"

/* Hosts. A host is a control in which BTRC places controls absolutely, as
 * it places them in a window. Split panes, popovers, dialogs and tab pages
 * are hosts; a control placed in a host leaves the window or host it was
 * placed in before. BTRC_SHIM_EVENT_HOST_RESIZED reports a new size: its
 * `control` is the id of the view the host belongs to, data1 the pane or
 * tab (0 for a popover or a dialog), x and y the width and height. */
void btrcShimHostBeginPlacement(BtrcShimControl* host);
void btrcShimHostPlace(BtrcShimControl* host, BtrcShimControl* control, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight);
void btrcShimHostPlaceHole(BtrcShimControl* host, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight);
void btrcShimHostEndPlacement(BtrcShimControl* host);
double btrcShimHostWidth(BtrcShimControl* host);
double btrcShimHostHeight(BtrcShimControl* host);

/* A window's toolbar (command bar), one per window, across the top of its
 * content. Items have the caller's numbers. Events: TOOLBAR_ITEM (data1 the
 * item), TOOLBAR_TOGGLE (data1 the item, data2 1 when checked) and
 * TOOLBAR_SEARCH (data1 the item, `text` the search text). */
BtrcShimControl* btrcShimToolbarCreate(BtrcShimWindow* window, unsigned int id);
void btrcShimToolbarAddButton(BtrcShimControl* toolbar, int item, const char* label, const char* symbol, const char* toolTip);
void btrcShimToolbarAddToggle(BtrcShimControl* toolbar, int item, const char* label, const char* symbol, bool checked);
/* `menu` is shown from the item; it stays the caller's. */
void btrcShimToolbarAddMenu(BtrcShimControl* toolbar, int item, const char* label, const char* symbol, BtrcShimMenu* menu);
void btrcShimToolbarAddSearch(BtrcShimControl* toolbar, int item, const char* placeholder);
void btrcShimToolbarAddSpace(BtrcShimControl* toolbar, bool flexible);
void btrcShimToolbarAddSeparator(BtrcShimControl* toolbar);
void btrcShimToolbarSetItemEnabled(BtrcShimControl* toolbar, int item, bool enabled);
void btrcShimToolbarSetItemChecked(BtrcShimControl* toolbar, int item, bool checked);
void btrcShimToolbarSetItemLabel(BtrcShimControl* toolbar, int item, const char* label);
/* The points the bar takes from the top of the window's content. */
double btrcShimToolbarContentInset(BtrcShimControl* toolbar);

/* A split view filling a window's content, with 2 panes (sidebar, content)
 * or 3 (sidebar, content, inspector). Events: SPLIT_RESIZED (data1 the pane,
 * x its width), SPLIT_COLLAPSED (data1 the pane, data2 1 when collapsed) and
 * SPLIT_ITEM (data1 the sidebar item chosen). */
BtrcShimControl* btrcShimSplitCreate(BtrcShimWindow* window, unsigned int id, int panes);
/* The pane's host, owned by the split. */
BtrcShimControl* btrcShimSplitPane(BtrcShimControl* split, int pane);
void btrcShimSplitSetWidths(BtrcShimControl* split, int pane, double minimum, double preferred, double maximum);
void btrcShimSplitSetCollapsed(BtrcShimControl* split, int pane, bool collapsed);
bool btrcShimSplitCollapsed(BtrcShimControl* split, int pane);
double btrcShimSplitWidth(BtrcShimControl* split, int pane);
/* Makes the sidebar a navigation list in place of its host. `parent` is an
 * item added before, or -1 for the top level. */
void btrcShimSplitAddItem(BtrcShimControl* split, int item, int parent, const char* label, const char* symbol);
void btrcShimSplitSelectItem(BtrcShimControl* split, int item);

/* btrcShimTableAddColumn's flags. */
enum BtrcShimTableColumnFlag {
	BTRC_SHIM_TABLE_RESIZABLE = 1,
	BTRC_SHIM_TABLE_SORTABLE = 2,
	BTRC_SHIM_TABLE_EDITABLE = 4,
	BTRC_SHIM_TABLE_CHECK_BOX = 8
};

/* A table, list or outline whose rows BTRC keeps: the toolkit asks for the
 * rows it shows with TABLE_VISIBLE (data1 the first row, data2 the count),
 * and BTRC answers with btrcShimTableSetCell for those rows. Other events:
 * TABLE_SELECTION, TABLE_ACTIVATED (data1 the row), TABLE_SORT (data1 the
 * column, data2 1 when ascending), TABLE_EXPANDED (data1 the row, data2 1
 * when expanded), TABLE_EDITED (data1 the row, data2 the column, `text`)
 * and TABLE_TOGGLED (data1 the row, data2 the column, `down` 1 when
 * checked). */
BtrcShimControl* btrcShimTableCreate(unsigned int id, bool outline);
void btrcShimTableAddColumn(BtrcShimControl* table, int column, const char* title, double width, unsigned int flags);
void btrcShimTableSetRowCount(BtrcShimControl* table, int rows);
void btrcShimTableSetCell(BtrcShimControl* table, int row, int column, const char* text, const char* symbol, bool checked);
/* Asks again for rows whose cells changed. */
void btrcShimTableReloadRows(BtrcShimControl* table, int first, int count);
void btrcShimTableSetOutline(BtrcShimControl* table, int row, int depth, bool expandable, bool expanded);
/* Selects `count` rows from `first`, or adds them when `extend`; a count of
 * 0 without `extend` clears the selection. */
void btrcShimTableSetSelection(BtrcShimControl* table, int first, int count, bool extend);
int btrcShimTableSelectedCount(BtrcShimControl* table);
/* The selected row at `index`, in ascending order; -1 past the end. */
int btrcShimTableSelected(BtrcShimControl* table, int index);
void btrcShimTableScrollToRow(BtrcShimControl* table, int row);
void btrcShimTableSetSort(BtrcShimControl* table, int column, bool ascending);

/* btrcShimPopoverShow's preferred edge. */
enum BtrcShimEdge {
	BTRC_SHIM_EDGE_BOTTOM = 0,
	BTRC_SHIM_EDGE_TOP,
	BTRC_SHIM_EDGE_LEADING,
	BTRC_SHIM_EDGE_TRAILING
};

/* A popover (flyout): a host shown next to a control or a rectangle of a
 * window. POPOVER_CLOSED reports that it closed, data1 1 when the person
 * dismissed it. */
BtrcShimControl* btrcShimPopoverCreate(unsigned int id);
void btrcShimPopoverSetSize(BtrcShimControl* popover, double width, double height);
/* Anchors to `anchor`, or to the rectangle of `window` when `anchor` is
 * null. False when it cannot show. */
bool btrcShimPopoverShow(BtrcShimControl* popover, BtrcShimControl* anchor, BtrcShimWindow* window, double x, double y, double width, double height, int edge);
void btrcShimPopoverClose(BtrcShimControl* popover);

/* DIALOG_CLOSED's data1: the button that closed the dialog. */
enum BtrcShimDialogButton {
	BTRC_SHIM_DIALOG_CLOSE = 0,
	BTRC_SHIM_DIALOG_PRIMARY,
	BTRC_SHIM_DIALOG_SECONDARY
};

/* A content dialog, modal to its window without a nested event loop: the
 * window takes no input while it is shown. DIALOG_CLOSED reports the
 * button (BtrcShimDialogButton); dismissing it is CLOSE. */
BtrcShimControl* btrcShimDialogCreate(BtrcShimWindow* window, unsigned int id, const char* title);
/* A null label omits that button. `defaultButton` is a BtrcShimDialogButton. */
void btrcShimDialogSetButtons(BtrcShimControl* dialog, const char* primary, const char* secondary, const char* close, int defaultButton);
/* The dialog's content host, owned by the dialog. */
BtrcShimControl* btrcShimDialogContent(BtrcShimControl* dialog);
bool btrcShimDialogShow(BtrcShimControl* dialog);
void btrcShimDialogClose(BtrcShimControl* dialog);

/* btrcShimTabsCreate's style. */
enum BtrcShimTabsStyle {
	/* Closable, reorderable document tabs. */
	BTRC_SHIM_TABS_DOCUMENTS = 0,
	/* Fixed pages. */
	BTRC_SHIM_TABS_PAGES
};

/* A tab view: a bar of tabs over the selected tab's host. Tabs have the
 * caller's numbers. Events: TAB_SELECTED (data1 the tab),
 * TAB_CLOSE_REQUESTED (data1 the tab), TAB_MOVED (data1 the tab, data2 its
 * new index) and TAB_ADD_REQUESTED. */
BtrcShimControl* btrcShimTabsCreate(unsigned int id, int style);
/* The tab's host, owned by the tab view. */
BtrcShimControl* btrcShimTabsInsert(BtrcShimControl* tabs, int index, int tab, const char* label, const char* symbol, bool closable);
void btrcShimTabsRemove(BtrcShimControl* tabs, int tab);
void btrcShimTabsSelect(BtrcShimControl* tabs, int tab);
void btrcShimTabsSetLabel(BtrcShimControl* tabs, int tab, const char* label);
void btrcShimTabsSetAddButton(BtrcShimControl* tabs, bool shown);

/* A window's system backdrop. */
enum BtrcShimBackdrop {
	BTRC_SHIM_BACKDROP_NONE = 0,
	/* The window's base material (Mica on Windows). */
	BTRC_SHIM_BACKDROP_BASE,
	/* The base material for tabbed windows (Mica Alt). */
	BTRC_SHIM_BACKDROP_ALTERNATE,
	/* The material of transient surfaces (acrylic). */
	BTRC_SHIM_BACKDROP_TRANSIENT
};

/* Sets a window's backdrop (BtrcShimBackdrop). False where the toolkit
 * cannot, and btrcShimBackdropLimitation says why. */
bool btrcShimWindowSetBackdrop(BtrcShimWindow* window, int kind);
const char* btrcShimBackdropLimitation(void);
#endif
