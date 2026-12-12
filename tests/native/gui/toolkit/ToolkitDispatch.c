/* The dispatcher (Shim/ShimDispatch.c) against a fake linked-in toolkit and
 * the modules ToolkitModule.c builds, found through BTRC_UI_TOOLKIT_PATH.
 * Run as `ToolkitDispatch choose`, `ToolkitDispatch first` or
 * `ToolkitDispatch init`. */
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
	fprintf(stderr, "usage: ToolkitDispatch choose|first|init\n");
	return 2;
}
