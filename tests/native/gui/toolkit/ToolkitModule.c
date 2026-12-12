/* A toolkit module for the dispatcher test, built once per variant:
 * -DMODULE_NAME="\"name\"" and -DMODULE_VARIANT=<one of the values below>. */
#include <stdio.h>
#include "FakeToolkit.h"

enum { MODULE_GOOD, MODULE_UNSET_MEMBER, MODULE_OLD_ABI, MODULE_REFUSES, MODULE_NO_TABLE, MODULE_SHORT_FAMILY, MODULE_FIRST_LAYOUT };

static unsigned int moduleWindowId(BtrcShimWindow* window) {
	(void)window;
	return 42u;
}

static int externalMark;

static void* moduleExternalState(BtrcShimControl* control) {
	(void)control;
	return &externalMark;
}

static bool probe(char* reason, unsigned int reasonSize) {
	if (MODULE_VARIANT == MODULE_REFUSES) {
		snprintf(reason, reasonSize, "no display here");
		return false;
	}
	return true;
}

static BtrcShimToolkit table = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = MODULE_NAME,
	.probe = probe,
	.core = &fakeCore,
	.controls = &fakeControls,
	.surface = &fakeSurface,
	.canvas = NULL,
	.material = &fakeMaterial,
	.sharedFrame = NULL,
	.external = &fakeExternal,
	.portal = NULL,
};

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion) {
	if (abiVersion != BTRC_SHIM_TOOLKIT_ABI || MODULE_VARIANT == MODULE_NO_TABLE) { return NULL; }
	fakeCore.windowId = moduleWindowId;
	fakeExternal.externalState = moduleExternalState;
	if (MODULE_VARIANT == MODULE_UNSET_MEMBER) { fakeControls.buttonSetTitle = NULL; }
	if (MODULE_VARIANT == MODULE_OLD_ABI) { table.abiVersion = BTRC_SHIM_TOOLKIT_ABI + 1u; }
	if (MODULE_VARIANT == MODULE_SHORT_FAMILY) { fakeMaterial.size = sizeof(unsigned int); }
	/* Built before the external family was appended: its member is past the table. */
	if (MODULE_VARIANT == MODULE_FIRST_LAYOUT) { table.size = BTRC_SHIM_TOOLKIT_V1_SIZE; }
	(void)fakePortal;
	return &table;
}
