/* The dispatcher (Shim/ShimDispatch.c) against a fake linked-in toolkit and
 * the modules ToolkitModule.c builds, found through BTRC_UI_TOOLKIT_PATH.
 * Run as `ToolkitDispatch <mode>`, one of the modes main names. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "FakeToolkit.h"
#include "Shim/ShimSelection.h"

const BtrcShimToolkit btrcShimBuiltinToolkit = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = "fake",
	.probe = NULL,
	.core = &fakeCore,
	.controls = &fakeControls,
	.surface = &fakeSurface,
	.canvas = &fakeCanvas,
	.material = NULL,
	.sharedFrame = &fakeSharedFrame,
	.accessibility = NULL,
	.external = NULL,
	.portal = &fakePortal,
};

static int failures = 0;

static void expect(bool condition, const char* what) {
	if (!condition) {
		fprintf(stderr, "FAIL: %s (error: %s)\n", what, btrcShimToolkitError());
		failures++;
	}
}

static bool refused(const char* name, const char* reason) {
	return !btrcShimToolkitUse(name) && strstr(btrcShimToolkitError(), reason) != NULL && btrcShimToolkitName()[0] == '\0';
}

static int choose(void) {
	int before = fakeCalls;
	expect(btrcShimToolkitName()[0] == '\0' && strcmp(btrcShimToolkitBuiltin(), "fake") == 0, "nothing is chosen at first");
	expect(btrcShimWindowId(NULL) == 0u && fakeCalls == before + 1, "an early call reaches the linked-in toolkit");
	expect(btrcShimToolkitName()[0] == '\0', "an early call does not choose");
	puts("PASS: calls before a choice reach the linked-in toolkit");

	expect(refused("Qt", "is not a toolkit name"), "names are lowercase");
	expect(refused("../fake", "is not a toolkit name"), "names are not paths");
	expect(refused("", "is not a toolkit name"), "names are not empty");
	expect(refused("missing", "no missing toolkit is linked in and no module for it was found"), "a missing module is reported");
	expect(refused("unset", "controls.buttonSetTitle is not set"), "a table must set every member");
	expect(refused("newer", "has another ABI version"), "a table must match the ABI");
	expect(refused("refuses", "refuses cannot start here: no display here"), "a probe can refuse");
	expect(refused("notable", "cannot serve this program's ABI"), "an entry can decline the ABI");
	expect(refused("short", "material is older than this program's ABI"), "a short family is refused");
	expect(refused("renamed", "the module for renamed names itself good"), "a module must carry its own name");
	expect(refused("nohost", "has views with hosts but no host family"), "views with hosts need the host family");
	puts("PASS: bad names and bad modules are refused with a reason");

	expect(btrcShimToolkitUse("good"), "a valid module is chosen");
	expect(strcmp(btrcShimToolkitName(), "good") == 0 && btrcShimToolkitError()[0] == '\0', "the choice is reported");
	expect(btrcShimWindowId(NULL) == 42u, "calls reach the module");
	expect(!btrcShimToolkitUse("fake") && strstr(btrcShimToolkitError(), "the good toolkit is already chosen") != NULL, "the choice is final");
	expect(!btrcShimInit() && strcmp(btrcShimToolkitName(), "good") == 0, "init keeps the choice");
	puts("PASS: a module is loaded, chosen once, and serves every call");

	expect(!btrcShimToolkitHas("canvas") && btrcShimToolkitHas("material") && !btrcShimToolkitHas("sharedFrame") && !btrcShimToolkitHas("core"), "families are reported");
	expect(btrcShimCanvasCreate(1u) == NULL && !btrcShimCanvasEnd(NULL), "an absent canvas family creates nothing");
	btrcShimCanvasBegin(NULL);
	expect(btrcShimFrameCreate(1u) == NULL && strcmp(btrcShimFrameTransport(), "") == 0, "an absent shared frame family creates nothing");
	expect(btrcShimMaterialLimitation() == NULL, "a present family forwards");
	expect(btrcShimToolkitHas("external") && !btrcShimToolkitHas("portal"), "appended families are reported");
	expect(btrcShimPortalExport(NULL) == NULL && btrcShimPortalIdentifier(NULL) == NULL, "an absent portal family names no window");
	btrcShimPortalRelease(NULL);
	expect(btrcShimExternalState(NULL) != NULL, "a present appended family forwards");
	expect(!btrcShimToolkitHas("toolbar") && !btrcShimToolkitHas("host") && !btrcShimToolkitHas("backdrop"), "the good module has no composite views");
	expect(btrcShimToolbarCreate(NULL, 1u) == NULL && btrcShimSplitPane(NULL, 0) == NULL && btrcShimHostWidth(NULL) == 0.0 && btrcShimTableSelected(NULL, 0) == 0 && !btrcShimDialogShow(NULL), "absent composite views create nothing and answer zero");
	btrcShimTabsSelect(NULL, 1);
	expect(!btrcShimWindowSetBackdrop(NULL, BTRC_SHIM_BACKDROP_BASE) && strstr(btrcShimBackdropLimitation(), "the good toolkit has no window backdrops") != NULL, "an absent backdrop says why");
	puts("PASS: absent optional families answer null, false or empty");
	expect(btrcShimToolkitHas("accessibility") && btrcShimAccessibilityPlatformName() == NULL, "the good module's accessibility forwards");
	return failures == 0 ? 0 : 1;
}

static int first(void) {
	expect(btrcShimToolkitUse("first"), "a table from the first ABI 1 release is chosen");
	expect(btrcShimWindowId(NULL) == 42u && btrcShimToolkitHas("material"), "its families serve calls");
	expect(!btrcShimToolkitHas("accessibility") && !btrcShimToolkitHas("external") && !btrcShimToolkitHas("portal"), "the families appended after it are absent");
	expect(strcmp(btrcShimAccessibilityPlatformName(), "none") == 0 && !btrcShimAccessibilityCommit(NULL, 1u) && btrcShimAccessibilityKeyAt(NULL, 1u, 0.0, 0.0) == -1LL && !btrcShimWindowDeliverText(NULL, "a"), "absent accessibility publishes nothing and refuses input");
	int before = fakeCalls;
	expect(btrcShimExternalCreate(1u, NULL, NULL) == NULL && !btrcShimExternalAdoptWidget(NULL, NULL) && btrcShimPortalExport(NULL) == NULL && fakeCalls == before, "absent external and portal families create nothing");
	puts("PASS: a table from before a family was appended lacks only that family");
	return failures == 0 ? 0 : 1;
}

static int views(void) {
	expect(btrcShimToolkitUse("views"), "a module with composite views is chosen");
	expect(btrcShimToolkitHas("host") && btrcShimToolkitHas("toolbar") && btrcShimToolkitHas("split") && btrcShimToolkitHas("table") && btrcShimToolkitHas("popover") && btrcShimToolkitHas("dialog") && btrcShimToolkitHas("tabs") && btrcShimToolkitHas("backdrop"), "its families are reported");
	expect(btrcShimToolbarCreate(NULL, 1u) != NULL && strcmp(btrcShimBackdropLimitation(), "module backdrop") == 0, "calls reach its families");
	puts("PASS: composite view families forward to the module");
	return failures == 0 ? 0 : 1;
}

static int accessible(void) {
	expect(btrcShimToolkitUse("accessible"), "a table from before the composite views is chosen");
	expect(btrcShimToolkitHas("accessibility") && !btrcShimToolkitHas("toolbar") && !btrcShimToolkitHas("host"), "families past its end are absent");
	expect(btrcShimToolbarCreate(NULL, 1u) == NULL, "what lies past its end is not read");
	puts("PASS: a table from before the composite views lacks only them");
	return failures == 0 ? 0 : 1;
}

static int store(void) {
	static int window;
	BtrcShimWindow* handle = (BtrcShimWindow*)&window;
	expect(btrcShimToolkitUse("store"), "a module publishing through the program's store is chosen");
	expect(btrcShimToolkitHas("accessibility") && btrcShimToolkitHas("accessibilityHooks"), "it has accessibility from the host services");
	expect(strcmp(btrcShimAccessibilityPlatformName(), "module platform") == 0, "it keeps its own platform name");
	btrcShimAccessibilityBegin(handle, 7u, 10.0f, 20.0f, 100.0f, 50.0f);
	btrcShimAccessibilityAdd(handle, 7u, 1, -1, BTRC_SHIM_ACCESSIBLE_GROUP, "Group", "", "", 0.0f, 0.0f, 100.0f, 50.0f, 0u, 0.0, 0.0, 0.0);
	btrcShimAccessibilityAdd(handle, 7u, 2, 1, BTRC_SHIM_ACCESSIBLE_BUTTON, "Play", "", "", 5.0f, 5.0f, 20.0f, 10.0f, 0u, 0.0, 0.0, 0.0);
	expect(btrcShimAccessibilityCommit(handle, 7u), "the program's store commits");
	expect(btrcShimAccessibilityExposedCount(handle, 7u) == 20, "the store calls the module's hooks with what it kept");
	expect(btrcShimAccessibilityKeyAt(handle, 7u, 10.0, 10.0) == 2 && btrcShimAccessibilityKeyAt(handle, 7u, 60.0, 30.0) == 1, "the module reads the program's store");
	btrcShimAccessibilityRemove(handle, 7u);
	expect(btrcShimAccessibilityExposedCount(handle, 7u) == 0, "a removed view is gone");
	puts("PASS: a module publishes drawn content through the program's element store");
	return failures == 0 ? 0 : 1;
}

static int initialize(void) {
	expect(!btrcShimInit(), "init forwards to the linked-in toolkit");
	expect(strcmp(btrcShimToolkitName(), "fake") == 0, "init without a choice takes the linked-in toolkit");
	expect(btrcShimToolkitHas("canvas") && !btrcShimToolkitHas("material"), "the linked-in toolkit's families are reported");
	expect(strstr(btrcShimMaterialLimitation(), "the fake toolkit has no material views") != NULL, "an absent family names what is missing");
	expect(!btrcShimToolkitUse("fake") && strstr(btrcShimToolkitError(), "already chosen") != NULL, "init fixes the choice");
	puts("PASS: init without a choice takes the linked-in toolkit");
	return failures == 0 ? 0 : 1;
}

int main(int argc, char** argv) {
	if (argc == 2 && strcmp(argv[1], "choose") == 0) { return choose(); }
	if (argc == 2 && strcmp(argv[1], "first") == 0) { return first(); }
	if (argc == 2 && strcmp(argv[1], "init") == 0) { return initialize(); }
	if (argc == 2 && strcmp(argv[1], "views") == 0) { return views(); }
	if (argc == 2 && strcmp(argv[1], "accessible") == 0) { return accessible(); }
	if (argc == 2 && strcmp(argv[1], "store") == 0) { return store(); }
	fprintf(stderr, "usage: ToolkitDispatch choose|first|init|views|accessible|store\n");
	return 2;
}
