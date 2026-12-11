/* Drawn elements in UI Automation and drawn text input through IMM32.
 *
 * A window answers WM_GETOBJECT for UiaRootObjectId with a fragment root
 * whose fragments are the elements its drawn views committed
 * (ShimAccessibility.h). A fragment is a small object naming its window,
 * view and key; every call looks the element up again, so a fragment for an
 * element that is gone answers UIA_E_ELEMENTNOTAVAILABLE. UIAMapping.h says
 * which control type and patterns an element has. Pattern calls queue an
 * ACCESSIBILITY_ACTION event, as every other assistive request does.
 *
 * While a drawn field takes text input the window keeps its input context:
 * WM_IME_COMPOSITION reports the composition (TEXT_EDITING) and the result
 * (TEXT_INPUT), and the candidate window is placed at the drawn caret. */
#include "../Shim/ShimBuiltinNames.h"
#include "Win32ShimPrivate.h"
#include "UIAMapping.h"

#include <initguid.h>
#include <imm.h>
#include <oleauto.h>
#include <stddef.h>
#include <stdio.h>
#include <uiautomation.h>

_Static_assert(BTRC_UIA_BUTTON == UIA_ButtonControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_CHECK_BOX == UIA_CheckBoxControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_EDIT == UIA_EditControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_HYPERLINK == UIA_HyperlinkControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_IMAGE == UIA_ImageControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_LIST_ITEM == UIA_ListItemControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_LIST == UIA_ListControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_MENU_ITEM == UIA_MenuItemControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_PROGRESS_BAR == UIA_ProgressBarControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_RADIO_BUTTON == UIA_RadioButtonControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_SLIDER == UIA_SliderControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_TAB == UIA_TabControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_TAB_ITEM == UIA_TabItemControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_TEXT == UIA_TextControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_GROUP == UIA_GroupControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_WINDOW == UIA_WindowControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_PANE == UIA_PaneControlTypeId, "UIA control type");
_Static_assert(BTRC_UIA_INVOKE_PATTERN == UIA_InvokePatternId, "UIA pattern");
_Static_assert(BTRC_UIA_VALUE_PATTERN == UIA_ValuePatternId, "UIA pattern");
_Static_assert(BTRC_UIA_RANGE_VALUE_PATTERN == UIA_RangeValuePatternId, "UIA pattern");
_Static_assert(BTRC_UIA_TOGGLE_PATTERN == UIA_TogglePatternId, "UIA pattern");
_Static_assert(BTRC_UIA_TOGGLE_ON == ToggleState_On && BTRC_UIA_TOGGLE_OFF == ToggleState_Off && BTRC_UIA_TOGGLE_INDETERMINATE == ToggleState_Indeterminate, "UIA toggle state");

enum { BTRC_UIA_HEADING_LEVEL_2 = 80052, BTRC_UIA_ELEMENT_NOT_AVAILABLE = (int)0x80040201 };

/* One drawn element, or the window's root when `root` is set. */
typedef struct BtrcUiaNode {
	IRawElementProviderSimple simple;
	IRawElementProviderFragment fragment;
	IRawElementProviderFragmentRoot fragmentRoot;
	IInvokeProvider invoke;
	IToggleProvider toggle;
	IRangeValueProvider range;
	IValueProvider value;
	LONG references;
	HWND handle;
	bool root;
	unsigned int view;
	long long key;
} BtrcUiaNode;

#define BTRC_UIA_OF(pointer, member) ((BtrcUiaNode *)((char *)(pointer) - offsetof(BtrcUiaNode, member)))

static BtrcUiaNode *btrcUiaMake(HWND handle, bool root, unsigned int view, long long key);

/* The element a fragment names, or NULL when it is gone. */
static BtrcShimAccessible *btrcUiaElement(BtrcUiaNode *node, BtrcShimWindow **window, BtrcShimAccessibleView **view) {
	BtrcShimWindow *owner = btrcWinWindowOf(node->handle);
	if (owner == NULL) { return NULL; }
	if (window != NULL) { *window = owner; }
	if (node->root) { return NULL; }
	BtrcShimAccessibleView *found = btrcShimAccessibleViewOf(owner, node->view);
	if (view != NULL) { *view = found; }
	return found == NULL ? NULL : btrcShimAccessibleNode(found, node->key);
}

static bool btrcUiaGone(BtrcUiaNode *node) {
	if (node->root) { return btrcWinWindowOf(node->handle) == NULL; }
	return btrcUiaElement(node, NULL, NULL) == NULL;
}

/* Whether `element` sits at the top of its view: no parent among the view's elements. */
static bool btrcUiaTop(BtrcShimAccessibleView *view, const BtrcShimAccessible *element) {
	return element->parent < 0 || btrcShimAccessibleNode(view, element->parent) == NULL;
}

/* The children of the root (parent NULL) or of an element, in order. */
typedef struct BtrcUiaChild {
	BtrcShimAccessibleView *view;
	int index;
} BtrcUiaChild;

static int btrcUiaChildren(BtrcShimWindow *window, BtrcShimAccessibleView *parentView, const BtrcShimAccessible *parent, BtrcUiaChild *out, int capacity) {
	int count = 0;
	for (BtrcShimAccessibleView *view = btrcShimAccessibleViews(window); view != NULL; view = view->next) {
		if (view->window != window || (parentView != NULL && view != parentView)) { continue; }
		for (int index = 0; index < view->count; index++) {
			const BtrcShimAccessible *element = &view->nodes[index];
			bool under = parent == NULL ? btrcUiaTop(view, element) : (element->parent == parent->key && element != parent);
			if (!under) { continue; }
			if (count < capacity) { out[count] = (BtrcUiaChild){view, index}; }
			count++;
		}
	}
	return count;
}

static IRawElementProviderFragment *btrcUiaFragmentOf(HWND handle, BtrcShimAccessibleView *view, int index) {
	BtrcUiaNode *made = btrcUiaMake(handle, false, view->view, view->nodes[index].key);
	return made == NULL ? NULL : &made->fragment;
}

static IRawElementProviderFragment *btrcUiaRootFragment(HWND handle) {
	BtrcUiaNode *made = btrcUiaMake(handle, true, 0u, -1);
	return made == NULL ? NULL : &made->fragment;
}

/* IUnknown, shared by every interface of a node. */
static HRESULT btrcUiaQuery(BtrcUiaNode *node, REFIID identity, void **object) {
	*object = NULL;
	if (IsEqualIID(identity, &IID_IUnknown) || IsEqualIID(identity, &IID_IRawElementProviderSimple)) { *object = &node->simple; }
	else if (IsEqualIID(identity, &IID_IRawElementProviderFragment)) { *object = &node->fragment; }
	else if (node->root && IsEqualIID(identity, &IID_IRawElementProviderFragmentRoot)) { *object = &node->fragmentRoot; }
	else if (!node->root) {
		BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
		int role = element == NULL ? -1 : element->role;
		if (IsEqualIID(identity, &IID_IInvokeProvider) && btrcUiaSupports(role, BTRC_UIA_INVOKE_PATTERN)) { *object = &node->invoke; }
		else if (IsEqualIID(identity, &IID_IToggleProvider) && btrcUiaSupports(role, BTRC_UIA_TOGGLE_PATTERN)) { *object = &node->toggle; }
		else if (IsEqualIID(identity, &IID_IRangeValueProvider) && btrcUiaSupports(role, BTRC_UIA_RANGE_VALUE_PATTERN)) { *object = &node->range; }
		else if (IsEqualIID(identity, &IID_IValueProvider) && btrcUiaSupports(role, BTRC_UIA_VALUE_PATTERN)) { *object = &node->value; }
	}
	if (*object == NULL) { return E_NOINTERFACE; }
	InterlockedIncrement(&node->references);
	return S_OK;
}

static ULONG btrcUiaAddRef(BtrcUiaNode *node) { return (ULONG)InterlockedIncrement(&node->references); }

static ULONG btrcUiaRelease(BtrcUiaNode *node) {
	LONG left = InterlockedDecrement(&node->references);
	if (left == 0) { free(node); }
	return (ULONG)left;
}

#define BTRC_UIA_UNKNOWN(prefix, type, member) \
	static HRESULT STDMETHODCALLTYPE prefix##Query(type *self, REFIID identity, void **object) { return btrcUiaQuery(BTRC_UIA_OF(self, member), identity, object); } \
	static ULONG STDMETHODCALLTYPE prefix##AddRef(type *self) { return btrcUiaAddRef(BTRC_UIA_OF(self, member)); } \
	static ULONG STDMETHODCALLTYPE prefix##Release(type *self) { return btrcUiaRelease(BTRC_UIA_OF(self, member)); }

BTRC_UIA_UNKNOWN(btrcUiaSimple, IRawElementProviderSimple, simple)
BTRC_UIA_UNKNOWN(btrcUiaFragment, IRawElementProviderFragment, fragment)
BTRC_UIA_UNKNOWN(btrcUiaFragmentRoot, IRawElementProviderFragmentRoot, fragmentRoot)
BTRC_UIA_UNKNOWN(btrcUiaInvoke, IInvokeProvider, invoke)
BTRC_UIA_UNKNOWN(btrcUiaToggle, IToggleProvider, toggle)
BTRC_UIA_UNKNOWN(btrcUiaRange, IRangeValueProvider, range)
BTRC_UIA_UNKNOWN(btrcUiaValue, IValueProvider, value)

/* IRawElementProviderSimple. */
static HRESULT STDMETHODCALLTYPE btrcUiaOptions(IRawElementProviderSimple *self, enum ProviderOptions *options) {
	(void)self;
	*options = ProviderOptions_ServerSideProvider;
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaPattern(IRawElementProviderSimple *self, PATTERNID pattern, IUnknown **provider) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, simple);
	*provider = NULL;
	if (node->root) { return S_OK; }
	BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	if (!btrcUiaSupports(element->role, (int)pattern)) { return S_OK; }
	if (pattern == UIA_InvokePatternId) { *provider = (IUnknown *)&node->invoke; }
	else if (pattern == UIA_TogglePatternId) { *provider = (IUnknown *)&node->toggle; }
	else if (pattern == UIA_RangeValuePatternId) { *provider = (IUnknown *)&node->range; }
	else { *provider = (IUnknown *)&node->value; }
	btrcUiaAddRef(node);
	return S_OK;
}

static void btrcUiaString(VARIANT *out, const char *text) {
	wchar_t *wide = btrcWinWide(text);
	out->vt = VT_BSTR;
	out->bstrVal = SysAllocString(wide != NULL ? wide : L"");
	free(wide);
	if (out->bstrVal == NULL) { out->vt = VT_EMPTY; }
}

static HRESULT STDMETHODCALLTYPE btrcUiaProperty(IRawElementProviderSimple *self, PROPERTYID property, VARIANT *out) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, simple);
	VariantInit(out);
	if (node->root) { return S_OK; }
	BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	bool enabled = (element->state & BTRC_SHIM_ACCESSIBLE_DISABLED) == 0;
	switch (property) {
	case UIA_ControlTypePropertyId: out->vt = VT_I4; out->lVal = btrcUiaControlType(element->role); break;
	case UIA_LocalizedControlTypePropertyId:
		if (btrcUiaLocalizedType(element->role) != NULL) { btrcUiaString(out, btrcUiaLocalizedType(element->role)); }
		break;
	case UIA_NamePropertyId: btrcUiaString(out, element->label); break;
	case UIA_HelpTextPropertyId: if (element->hint[0] != '\0') { btrcUiaString(out, element->hint); } break;
	case UIA_AutomationIdPropertyId: {
		char identity[64];
		snprintf(identity, sizeof identity, "drawn-%u-%lld", node->view, element->key);
		btrcUiaString(out, identity);
		break;
	}
	case UIA_IsEnabledPropertyId: out->vt = VT_BOOL; out->boolVal = enabled ? VARIANT_TRUE : VARIANT_FALSE; break;
	case UIA_IsKeyboardFocusablePropertyId: out->vt = VT_BOOL; out->boolVal = btrcUiaFocusable(element) ? VARIANT_TRUE : VARIANT_FALSE; break;
	case UIA_HasKeyboardFocusPropertyId: out->vt = VT_BOOL; out->boolVal = (element->state & BTRC_SHIM_ACCESSIBLE_FOCUSED) ? VARIANT_TRUE : VARIANT_FALSE; break;
	case UIA_IsControlElementPropertyId:
	case UIA_IsContentElementPropertyId: out->vt = VT_BOOL; out->boolVal = VARIANT_TRUE; break;
	case UIA_IsDialogPropertyId: out->vt = VT_BOOL; out->boolVal = element->role == BTRC_SHIM_ACCESSIBLE_DIALOG ? VARIANT_TRUE : VARIANT_FALSE; break;
	case UIA_HeadingLevelPropertyId:
		if (element->role == BTRC_SHIM_ACCESSIBLE_HEADING) { out->vt = VT_I4; out->lVal = BTRC_UIA_HEADING_LEVEL_2; }
		break;
	case UIA_ProviderDescriptionPropertyId: btrcUiaString(out, "btrc drawn element"); break;
	default: break;
	}
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaHost(IRawElementProviderSimple *self, IRawElementProviderSimple **host) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, simple);
	*host = NULL;
	return node->root ? UiaHostProviderFromHwnd(node->handle, host) : S_OK;
}

/* IRawElementProviderFragment. */
static HRESULT STDMETHODCALLTYPE btrcUiaNavigate(IRawElementProviderFragment *self, enum NavigateDirection direction, IRawElementProviderFragment **found) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragment);
	*found = NULL;
	BtrcShimWindow *window = NULL;
	BtrcShimAccessibleView *view = NULL;
	BtrcShimAccessible *element = btrcUiaElement(node, &window, &view);
	if (window == NULL || (!node->root && element == NULL)) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	enum { CAPACITY = 1024 };
	static BtrcUiaChild children[CAPACITY];
	if (direction == NavigateDirection_FirstChild || direction == NavigateDirection_LastChild) {
		int count = btrcUiaChildren(window, node->root ? NULL : view, node->root ? NULL : element, children, CAPACITY);
		if (count > CAPACITY) { count = CAPACITY; }
		if (count > 0) {
			BtrcUiaChild pick = children[direction == NavigateDirection_FirstChild ? 0 : count - 1];
			*found = btrcUiaFragmentOf(node->handle, pick.view, pick.index);
		}
		return S_OK;
	}
	if (node->root) { return S_OK; }
	BtrcShimAccessible *parent = btrcUiaTop(view, element) ? NULL : btrcShimAccessibleNode(view, element->parent);
	if (direction == NavigateDirection_Parent) {
		if (parent == NULL) { *found = btrcUiaRootFragment(node->handle); }
		else { *found = btrcUiaFragmentOf(node->handle, view, (int)(parent - view->nodes)); }
		return S_OK;
	}
	int count = btrcUiaChildren(window, parent == NULL ? NULL : view, parent, children, CAPACITY);
	if (count > CAPACITY) { count = CAPACITY; }
	for (int at = 0; at < count; at++) {
		if (children[at].view != view || &view->nodes[children[at].index] != element) { continue; }
		int next = direction == NavigateDirection_NextSibling ? at + 1 : at - 1;
		if (next >= 0 && next < count) { *found = btrcUiaFragmentOf(node->handle, children[next].view, children[next].index); }
		break;
	}
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaRuntimeId(IRawElementProviderFragment *self, SAFEARRAY **identity) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragment);
	*identity = NULL;
	if (node->root) { return S_OK; }
	if (btrcUiaGone(node)) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	int parts[4] = {UiaAppendRuntimeId, (int)node->view, (int)(unsigned int)((unsigned long long)node->key & 0xffffffffu), (int)(unsigned int)((unsigned long long)node->key >> 32)};
	SAFEARRAY *array = SafeArrayCreateVector(VT_I4, 0, 4);
	if (array == NULL) { return E_OUTOFMEMORY; }
	for (LONG index = 0; index < 4; index++) { SafeArrayPutElement(array, &index, &parts[index]); }
	*identity = array;
	return S_OK;
}

/* A rectangle in window points, on the screen in pixels. */
static struct UiaRect btrcUiaScreenRect(HWND handle, double x, double y, double width, double height) {
	double scale = btrcWinScale(handle);
	POINT origin = {0, 0};
	ClientToScreen(handle, &origin);
	struct UiaRect rect = {(double)origin.x + x * scale, (double)origin.y + y * scale, width * scale, height * scale};
	return rect;
}

static HRESULT STDMETHODCALLTYPE btrcUiaBounds(IRawElementProviderFragment *self, struct UiaRect *rect) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragment);
	memset(rect, 0, sizeof *rect);
	if (node->root) { return S_OK; }
	BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	*rect = btrcUiaScreenRect(node->handle, element->x, element->y, element->width, element->height);
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaEmbedded(IRawElementProviderFragment *self, SAFEARRAY **roots) {
	(void)self;
	*roots = NULL;
	return S_OK;
}

static HRESULT btrcUiaRequest(BtrcUiaNode *node, int action) {
	BtrcShimWindow *window = NULL;
	BtrcShimAccessible *element = btrcUiaElement(node, &window, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	if (action == BTRC_SHIM_ACCESSIBLE_ACTION_NONE) { return (element->state & BTRC_SHIM_ACCESSIBLE_DISABLED) ? (HRESULT)UIA_E_ELEMENTNOTENABLED : (HRESULT)UIA_E_INVALIDOPERATION; }
	return btrcShimAccessibilityRequest(window, node->view, node->key, action) ? S_OK : (HRESULT)UIA_E_ELEMENTNOTENABLED;
}

static HRESULT STDMETHODCALLTYPE btrcUiaSetFocus(IRawElementProviderFragment *self) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragment);
	if (node->root) { return S_OK; }
	return btrcUiaRequest(node, BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS);
}

static HRESULT STDMETHODCALLTYPE btrcUiaRootOf(IRawElementProviderFragment *self, IRawElementProviderFragmentRoot **root) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragment);
	BtrcUiaNode *made = btrcUiaMake(node->handle, true, 0u, -1);
	*root = made == NULL ? NULL : &made->fragmentRoot;
	return made == NULL ? E_OUTOFMEMORY : S_OK;
}

/* IRawElementProviderFragmentRoot: x and y are screen pixels. */
static HRESULT STDMETHODCALLTYPE btrcUiaFromPoint(IRawElementProviderFragmentRoot *self, double x, double y, IRawElementProviderFragment **found) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragmentRoot);
	*found = NULL;
	BtrcShimWindow *window = btrcWinWindowOf(node->handle);
	if (window == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	POINT origin = {0, 0};
	ClientToScreen(node->handle, &origin);
	double scale = btrcWinScale(node->handle);
	double pointX = (x - (double)origin.x) / scale, pointY = (y - (double)origin.y) / scale;
	for (BtrcShimAccessibleView *view = btrcShimAccessibleViews(window); view != NULL; view = view->next) {
		if (view->window != window) { continue; }
		BtrcShimAccessible *hit = btrcShimAccessibleHit(view, pointX, pointY);
		if (hit != NULL) {
			*found = btrcUiaFragmentOf(node->handle, view, (int)(hit - view->nodes));
			return S_OK;
		}
	}
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaGetFocus(IRawElementProviderFragmentRoot *self, IRawElementProviderFragment **found) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, fragmentRoot);
	*found = NULL;
	BtrcShimWindow *window = btrcWinWindowOf(node->handle);
	if (window == NULL) { return S_OK; }
	for (BtrcShimAccessibleView *view = btrcShimAccessibleViews(window); view != NULL; view = view->next) {
		if (view->window != window) { continue; }
		for (int index = 0; index < view->count; index++) {
			if (view->nodes[index].state & BTRC_SHIM_ACCESSIBLE_FOCUSED) {
				*found = btrcUiaFragmentOf(node->handle, view, index);
				return S_OK;
			}
		}
	}
	return S_OK;
}

/* The patterns. */
static HRESULT STDMETHODCALLTYPE btrcUiaInvokeCall(IInvokeProvider *self) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, invoke);
	BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
	return element == NULL ? (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE : btrcUiaRequest(node, btrcUiaInvokeAction(element));
}

static HRESULT STDMETHODCALLTYPE btrcUiaToggleCall(IToggleProvider *self) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, toggle);
	BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
	return element == NULL ? (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE : btrcUiaRequest(node, btrcUiaInvokeAction(element));
}

static HRESULT STDMETHODCALLTYPE btrcUiaToggleGet(IToggleProvider *self, enum ToggleState *state) {
	BtrcShimAccessible *element = btrcUiaElement(BTRC_UIA_OF(self, toggle), NULL, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	*state = (enum ToggleState)btrcUiaToggleState(element->state);
	return S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaRangeSet(IRangeValueProvider *self, double value) {
	BtrcUiaNode *node = BTRC_UIA_OF(self, range);
	BtrcShimAccessible *element = btrcUiaElement(node, NULL, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	if (value < element->minimum || value > element->maximum) { return E_INVALIDARG; }
	return btrcUiaRequest(node, btrcUiaRangeAction(element, value));
}

#define BTRC_UIA_RANGE_GETTER(name, expression) \
	static HRESULT STDMETHODCALLTYPE name(IRangeValueProvider *self, double *out) { \
		BtrcShimAccessible *element = btrcUiaElement(BTRC_UIA_OF(self, range), NULL, NULL); \
		if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; } \
		*out = (expression); \
		return S_OK; \
	}

BTRC_UIA_RANGE_GETTER(btrcUiaRangeValue, element->current)
BTRC_UIA_RANGE_GETTER(btrcUiaRangeMaximum, element->maximum)
BTRC_UIA_RANGE_GETTER(btrcUiaRangeMinimum, element->minimum)
BTRC_UIA_RANGE_GETTER(btrcUiaRangeLarge, btrcUiaRangeStep(element))
BTRC_UIA_RANGE_GETTER(btrcUiaRangeSmall, btrcUiaRangeStep(element))

static HRESULT STDMETHODCALLTYPE btrcUiaRangeReadOnlyGet(IRangeValueProvider *self, WINBOOL *readOnly) {
	BtrcShimAccessible *element = btrcUiaElement(BTRC_UIA_OF(self, range), NULL, NULL);
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	*readOnly = btrcUiaRangeReadOnly(element) ? TRUE : FALSE;
	return S_OK;
}

/* A drawn field's text is the field's to change, through text input. */
static HRESULT STDMETHODCALLTYPE btrcUiaValueSet(IValueProvider *self, LPCWSTR value) {
	(void)self;
	(void)value;
	return (HRESULT)UIA_E_INVALIDOPERATION;
}

static HRESULT STDMETHODCALLTYPE btrcUiaValueGet(IValueProvider *self, BSTR *value) {
	BtrcShimAccessible *element = btrcUiaElement(BTRC_UIA_OF(self, value), NULL, NULL);
	*value = NULL;
	if (element == NULL) { return (HRESULT)BTRC_UIA_ELEMENT_NOT_AVAILABLE; }
	wchar_t *wide = btrcWinWide(element->value);
	*value = SysAllocString(wide != NULL ? wide : L"");
	free(wide);
	return *value == NULL ? E_OUTOFMEMORY : S_OK;
}

static HRESULT STDMETHODCALLTYPE btrcUiaValueReadOnly(IValueProvider *self, WINBOOL *readOnly) {
	(void)self;
	*readOnly = TRUE;
	return S_OK;
}

static const IRawElementProviderSimpleVtbl btrcUiaSimpleTable = {btrcUiaSimpleQuery, btrcUiaSimpleAddRef, btrcUiaSimpleRelease, btrcUiaOptions, btrcUiaPattern, btrcUiaProperty, btrcUiaHost};
static const IRawElementProviderFragmentVtbl btrcUiaFragmentTable = {btrcUiaFragmentQuery, btrcUiaFragmentAddRef, btrcUiaFragmentRelease, btrcUiaNavigate, btrcUiaRuntimeId, btrcUiaBounds, btrcUiaEmbedded, btrcUiaSetFocus, btrcUiaRootOf};
static const IRawElementProviderFragmentRootVtbl btrcUiaFragmentRootTable = {btrcUiaFragmentRootQuery, btrcUiaFragmentRootAddRef, btrcUiaFragmentRootRelease, btrcUiaFromPoint, btrcUiaGetFocus};
static const IInvokeProviderVtbl btrcUiaInvokeTable = {btrcUiaInvokeQuery, btrcUiaInvokeAddRef, btrcUiaInvokeRelease, btrcUiaInvokeCall};
static const IToggleProviderVtbl btrcUiaToggleTable = {btrcUiaToggleQuery, btrcUiaToggleAddRef, btrcUiaToggleRelease, btrcUiaToggleCall, btrcUiaToggleGet};
static const IRangeValueProviderVtbl btrcUiaRangeTable = {btrcUiaRangeQuery, btrcUiaRangeAddRef, btrcUiaRangeRelease, btrcUiaRangeSet, btrcUiaRangeValue, btrcUiaRangeReadOnlyGet, btrcUiaRangeMaximum, btrcUiaRangeMinimum, btrcUiaRangeLarge, btrcUiaRangeSmall};
static const IValueProviderVtbl btrcUiaValueTable = {btrcUiaValueQuery, btrcUiaValueAddRef, btrcUiaValueRelease, btrcUiaValueSet, btrcUiaValueGet, btrcUiaValueReadOnly};

static BtrcUiaNode *btrcUiaMake(HWND handle, bool root, unsigned int view, long long key) {
	BtrcUiaNode *node = (BtrcUiaNode *)calloc(1, sizeof *node);
	if (node == NULL) { return NULL; }
	node->simple.lpVtbl = (IRawElementProviderSimpleVtbl *)&btrcUiaSimpleTable;
	node->fragment.lpVtbl = (IRawElementProviderFragmentVtbl *)&btrcUiaFragmentTable;
	node->fragmentRoot.lpVtbl = (IRawElementProviderFragmentRootVtbl *)&btrcUiaFragmentRootTable;
	node->invoke.lpVtbl = (IInvokeProviderVtbl *)&btrcUiaInvokeTable;
	node->toggle.lpVtbl = (IToggleProviderVtbl *)&btrcUiaToggleTable;
	node->range.lpVtbl = (IRangeValueProviderVtbl *)&btrcUiaRangeTable;
	node->value.lpVtbl = (IValueProviderVtbl *)&btrcUiaValueTable;
	node->references = 1;
	node->handle = handle;
	node->root = root;
	node->view = view;
	node->key = key;
	return node;
}

/* WM_GETOBJECT on a window: its fragment root for UI Automation. */
bool btrcWinAccessibilityObject(BtrcShimWindow *window, WPARAM wide, LPARAM value, LRESULT *result) {
	if ((LONG)value != UiaRootObjectId || btrcShimAccessibleViews(window) == NULL) { return false; }
	BtrcUiaNode *root = btrcUiaMake(window->handle, true, 0u, -1);
	if (root == NULL) { return false; }
	*result = UiaReturnRawElementProvider(window->handle, wide, value, &root->simple);
	btrcUiaRelease(root);
	return true;
}

/* The backend side of ShimAccessibility.h. */
static void btrcUiaRaise(HWND handle, BtrcShimAccessibleView *view, int index, PROPERTYID property, VARIANT before, VARIANT after) {
	BtrcUiaNode *node = btrcUiaMake(handle, false, view->view, view->nodes[index].key);
	if (node == NULL) { return; }
	UiaRaiseAutomationPropertyChangedEvent(&node->simple, property, before, after);
	btrcUiaRelease(node);
}

void btrcShimAccessibilityPublished(BtrcShimWindow *window, BtrcShimAccessibleView *view, bool removed) {
	if (!UiaClientsAreListening()) { return; }
	BtrcUiaNode *root = btrcUiaMake(window->handle, true, 0u, -1);
	if (root == NULL) { return; }
	int identity[1] = {0};
	UiaRaiseStructureChangedEvent(&root->simple, StructureChangeType_ChildrenInvalidated, identity, 0);
	btrcUiaRelease(root);
	if (removed) { return; }
	/* The elements the last commit replaced wait in `pending` until the next Begin. */
	for (int index = 0; index < view->count; index++) {
		BtrcShimAccessible *now = &view->nodes[index];
		BtrcShimAccessible *was = NULL;
		for (int old = 0; old < view->pendingCount; old++) {
			if (view->pending[old].key == now->key) { was = &view->pending[old]; break; }
		}
		if ((now->state & BTRC_SHIM_ACCESSIBLE_FOCUSED) && (was == NULL || !(was->state & BTRC_SHIM_ACCESSIBLE_FOCUSED))) {
			BtrcUiaNode *focused = btrcUiaMake(window->handle, false, view->view, now->key);
			if (focused != NULL) {
				UiaRaiseAutomationEvent(&focused->simple, UIA_AutomationFocusChangedEventId);
				btrcUiaRelease(focused);
			}
		}
		if (was == NULL) { continue; }
		VARIANT before, after;
		if (btrcUiaSupports(now->role, BTRC_UIA_TOGGLE_PATTERN) && btrcUiaToggleState(now->state) != btrcUiaToggleState(was->state)) {
			before.vt = VT_I4; before.lVal = btrcUiaToggleState(was->state);
			after.vt = VT_I4; after.lVal = btrcUiaToggleState(now->state);
			btrcUiaRaise(window->handle, view, index, UIA_ToggleToggleStatePropertyId, before, after);
		}
		if (btrcUiaSupports(now->role, BTRC_UIA_RANGE_VALUE_PATTERN) && now->current != was->current) {
			before.vt = VT_R8; before.dblVal = was->current;
			after.vt = VT_R8; after.dblVal = now->current;
			btrcUiaRaise(window->handle, view, index, UIA_RangeValueValuePropertyId, before, after);
		}
		if (strcmp(now->label, was->label) != 0) {
			VariantInit(&before);
			VariantInit(&after);
			btrcUiaString(&before, was->label);
			btrcUiaString(&after, now->label);
			btrcUiaRaise(window->handle, view, index, UIA_NamePropertyId, before, after);
			VariantClear(&before);
			VariantClear(&after);
		}
	}
}

void btrcShimAccessibilitySpeak(BtrcShimWindow *window, const char *text, bool assertive) {
	if (!UiaClientsAreListening()) { return; }
	BtrcUiaNode *root = btrcUiaMake(window->handle, true, 0u, -1);
	wchar_t *wide = btrcWinWide(text);
	BSTR spoken = SysAllocString(wide != NULL ? wide : L"");
	BSTR activity = SysAllocString(L"btrc.announcement");
	if (root != NULL && spoken != NULL && activity != NULL) {
		UiaRaiseNotificationEvent(&root->simple, NotificationKind_Other, assertive ? NotificationProcessing_ImportantMostRecent : NotificationProcessing_MostRecent, spoken, activity);
	}
	SysFreeString(spoken);
	SysFreeString(activity);
	free(wide);
	if (root != NULL) { btrcUiaRelease(root); }
}

bool btrcShimAccessibilityPushAction(BtrcShimWindow *window, unsigned int view, long long key, int action) {
	unsigned long long bits = (unsigned long long)key;
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION;
	event.window = window->id;
	event.control = view;
	event.data1 = (int)(unsigned int)(bits & 0xffffffffu);
	event.data2 = (int)(unsigned int)(bits >> 32);
	event.button = (unsigned int)action;
	return btrcWinPush(&event, NULL);
}

const char *btrcShimAccessibilityPlatformName(void) { return "UI Automation"; }

int btrcShimAccessibilityPlatformCount(BtrcShimWindow *window, BtrcShimAccessibleView *view) {
	(void)window;
	return view->count;
}

/* Reads the element back through its provider's own interfaces. */
bool btrcShimAccessibilityPlatformRead(BtrcShimWindow *window, BtrcShimAccessibleView *view, int index, BtrcShimExposed *out) {
	if (index < 0 || index >= view->count) { return false; }
	BtrcUiaNode *node = btrcUiaMake(window->handle, false, view->view, view->nodes[index].key);
	if (node == NULL) { return false; }
	IRawElementProviderSimple *simple = &node->simple;
	VARIANT value;
	bool read = SUCCEEDED(simple->lpVtbl->GetPropertyValue(simple, UIA_ControlTypePropertyId, &value)) && value.vt == VT_I4;
	if (read) { btrcShimAccessibleCopy(out->role, sizeof out->role, btrcUiaControlTypeName((int)value.lVal)); }
	if (read && SUCCEEDED(simple->lpVtbl->GetPropertyValue(simple, UIA_LocalizedControlTypePropertyId, &value)) && value.vt == VT_BSTR) {
		char *narrow = btrcWinNarrow(value.bstrVal);
		btrcShimAccessibleCopy(out->subrole, sizeof out->subrole, narrow != NULL ? narrow : "");
		free(narrow);
		VariantClear(&value);
	}
	if (read && SUCCEEDED(simple->lpVtbl->GetPropertyValue(simple, UIA_NamePropertyId, &value)) && value.vt == VT_BSTR) {
		char *narrow = btrcWinNarrow(value.bstrVal);
		btrcShimAccessibleCopy(out->label, sizeof out->label, narrow != NULL ? narrow : "");
		free(narrow);
		VariantClear(&value);
	}
	if (read && SUCCEEDED(simple->lpVtbl->GetPropertyValue(simple, UIA_IsEnabledPropertyId, &value))) { out->enabled = value.vt == VT_BOOL && value.boolVal == VARIANT_TRUE; }
	if (read && SUCCEEDED(simple->lpVtbl->GetPropertyValue(simple, UIA_HasKeyboardFocusPropertyId, &value))) { out->focused = value.vt == VT_BOOL && value.boolVal == VARIANT_TRUE; }
	IUnknown *pattern = NULL;
	out->value[0] = '\0';
	if (read && SUCCEEDED(simple->lpVtbl->GetPatternProvider(simple, UIA_RangeValuePatternId, &pattern)) && pattern != NULL) {
		IRangeValueProvider *range = (IRangeValueProvider *)pattern;
		double current = 0.0;
		range->lpVtbl->get_Value(range, &current);
		snprintf(out->value, sizeof out->value, "%g", current);
		range->lpVtbl->Release(range);
	} else if (read && SUCCEEDED(simple->lpVtbl->GetPatternProvider(simple, UIA_TogglePatternId, &pattern)) && pattern != NULL) {
		IToggleProvider *toggle = (IToggleProvider *)pattern;
		enum ToggleState state = ToggleState_Off;
		toggle->lpVtbl->get_ToggleState(toggle, &state);
		snprintf(out->value, sizeof out->value, "%d", (int)state);
		toggle->lpVtbl->Release(toggle);
	} else if (read && SUCCEEDED(simple->lpVtbl->GetPatternProvider(simple, UIA_ValuePatternId, &pattern)) && pattern != NULL) {
		IValueProvider *field = (IValueProvider *)pattern;
		BSTR text = NULL;
		if (SUCCEEDED(field->lpVtbl->get_Value(field, &text)) && text != NULL) {
			char *narrow = btrcWinNarrow(text);
			btrcShimAccessibleCopy(out->value, sizeof out->value, narrow != NULL ? narrow : "");
			free(narrow);
			SysFreeString(text);
		}
		field->lpVtbl->Release(field);
	} else if (read) {
		btrcShimAccessibleCopy(out->value, sizeof out->value, view->nodes[index].value);
	}
	struct UiaRect rect;
	if (read && SUCCEEDED(node->fragment.lpVtbl->get_BoundingRectangle(&node->fragment, &rect))) {
		POINT origin = {0, 0};
		ClientToScreen(window->handle, &origin);
		double scale = btrcWinScale(window->handle);
		out->x = (rect.left - (double)origin.x) / scale;
		out->y = (rect.top - (double)origin.y) / scale;
		out->width = rect.width / scale;
		out->height = rect.height / scale;
	}
	int depth = 0;
	IRawElementProviderFragment *walk = &node->fragment;
	walk->lpVtbl->AddRef(walk);
	while (read && depth < 64) {
		IRawElementProviderFragment *parent = NULL;
		if (FAILED(walk->lpVtbl->Navigate(walk, NavigateDirection_Parent, &parent)) || parent == NULL) { break; }
		walk->lpVtbl->Release(walk);
		walk = parent;
		if (BTRC_UIA_OF(walk, fragment)->root) { break; }
		depth++;
	}
	walk->lpVtbl->Release(walk);
	out->depth = depth;
	btrcUiaRelease(node);
	return read;
}

/* Acts through the pattern a client would use. */
bool btrcShimAccessibilityPlatformPerform(BtrcShimWindow *window, BtrcShimAccessibleView *view, int index, int action) {
	if (index < 0 || index >= view->count) { return false; }
	BtrcShimAccessible *element = &view->nodes[index];
	BtrcUiaNode *node = btrcUiaMake(window->handle, false, view->view, element->key);
	if (node == NULL) { return false; }
	HRESULT done = E_FAIL;
	if (action == BTRC_SHIM_ACCESSIBLE_ACTION_PRESS && btrcUiaSupports(element->role, BTRC_UIA_INVOKE_PATTERN)) { done = node->invoke.lpVtbl->Invoke(&node->invoke); }
	else if (action == BTRC_SHIM_ACCESSIBLE_ACTION_PRESS && btrcUiaSupports(element->role, BTRC_UIA_TOGGLE_PATTERN)) { done = node->toggle.lpVtbl->Toggle(&node->toggle); }
	else if ((action == BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT || action == BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT) && btrcUiaSupports(element->role, BTRC_UIA_RANGE_VALUE_PATTERN)) {
		double step = btrcUiaRangeStep(element);
		double target = action == BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT ? element->current + step : element->current - step;
		if (target > element->maximum) { target = element->maximum; }
		if (target < element->minimum) { target = element->minimum; }
		done = node->range.lpVtbl->SetValue(&node->range, target);
	} else if (action == BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS) { done = node->fragment.lpVtbl->SetFocus(&node->fragment); }
	/* UI Automation has no dismiss pattern: a screen reader sends Escape,
	 * which reaches the view as a key. The action goes to the queue as the
	 * view's own Escape handling would send it. */
	else if (action == BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL) { done = btrcShimAccessibilityRequest(window, view->view, element->key, action) ? S_OK : E_FAIL; }
	btrcUiaRelease(node);
	return SUCCEEDED(done);
}

long long btrcShimAccessibilityPlatformKeyAt(BtrcShimWindow *window, BtrcShimAccessibleView *view, double x, double y) {
	BtrcUiaNode *root = btrcUiaMake(window->handle, true, 0u, -1);
	if (root == NULL) { return -1; }
	struct UiaRect screen = btrcUiaScreenRect(window->handle, x, y, 0.0, 0.0);
	IRawElementProviderFragment *found = NULL;
	long long key = -1;
	if (SUCCEEDED(root->fragmentRoot.lpVtbl->ElementProviderFromPoint(&root->fragmentRoot, screen.left + 0.5, screen.top + 0.5, &found)) && found != NULL) {
		BtrcUiaNode *hit = BTRC_UIA_OF(found, fragment);
		if (hit->view == view->view) { key = hit->key; }
		found->lpVtbl->Release(found);
	}
	btrcUiaRelease(root);
	return key;
}

/* Text input through IMM32. */
const char *btrcShimTextInputPlatformName(void) { return "IMM32"; }

static void btrcWinImePlace(BtrcShimWindow *window) {
	HIMC context = ImmGetContext(window->handle);
	if (context == NULL) { return; }
	RECT area = window->textArea;
	COMPOSITIONFORM composition = {CFS_POINT, {area.left, area.top}, {0, 0, 0, 0}};
	ImmSetCompositionWindow(context, &composition);
	CANDIDATEFORM candidate = {0, CFS_EXCLUDE, {area.left, area.bottom}, area};
	ImmSetCandidateWindow(context, &candidate);
	ImmReleaseContext(window->handle, context);
}

void btrcShimWindowStartTextInput(BtrcShimWindow *window) {
	window->textInput = true;
	ImmAssociateContextEx(window->handle, NULL, IACE_DEFAULT);
	btrcWinImePlace(window);
}

void btrcShimWindowStopTextInput(BtrcShimWindow *window) {
	btrcShimWindowClearComposition(window);
	window->textInput = false;
	ImmAssociateContextEx(window->handle, NULL, 0);
}

bool btrcShimWindowTextInputActive(BtrcShimWindow *window) { return window->textInput; }

void btrcShimWindowClearComposition(BtrcShimWindow *window) {
	HIMC context = ImmGetContext(window->handle);
	if (context != NULL) {
		ImmNotifyIME(context, NI_COMPOSITIONSTR, CPS_CANCEL, 0);
		ImmReleaseContext(window->handle, context);
	}
	if (window->composing) {
		window->composing = false;
		BtrcShimEvent event;
		memset(&event, 0, sizeof event);
		event.type = BTRC_SHIM_EVENT_TEXT_EDITING;
		event.window = window->id;
		btrcWinPush(&event, "");
	}
}

/* x, y, width and height in window points. */
void btrcShimWindowSetTextInputArea(BtrcShimWindow *window, int x, int y, int width, int height) {
	double scale = btrcWinScale(window->handle);
	window->textArea.left = (LONG)((double)x * scale);
	window->textArea.top = (LONG)((double)y * scale);
	window->textArea.right = (LONG)((double)(x + width) * scale);
	window->textArea.bottom = (LONG)((double)(y + height) * scale);
	if (window->textInput) { btrcWinImePlace(window); }
}

/* What the input method reported: the composition with its caret in
 * characters (code points), as the shim's TEXT_EDITING carries it, or the
 * committed result. */
static void btrcWinImeComposition(BtrcShimWindow *window, const wchar_t *text, int caret) {
	char *narrow = btrcWinNarrow(text);
	if (narrow == NULL) { return; }
	int characters = 0;
	for (int unit = 0; unit < caret && text[unit] != 0; unit++) {
		if (!IS_LOW_SURROGATE(text[unit])) { characters++; }
	}
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_TEXT_EDITING;
	event.window = window->id;
	event.data1 = characters;
	window->composing = narrow[0] != '\0';
	btrcWinPush(&event, narrow);
	free(narrow);
}

static void btrcWinImeResult(BtrcShimWindow *window, const wchar_t *text) {
	if (window->composing) { btrcWinImeComposition(window, L"", 0); }
	char *narrow = btrcWinNarrow(text);
	if (narrow == NULL || narrow[0] == '\0') { free(narrow); return; }
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_TEXT_INPUT;
	event.window = window->id;
	btrcWinPush(&event, narrow);
	free(narrow);
}

static wchar_t *btrcWinImeString(HIMC context, DWORD which) {
	LONG bytes = ImmGetCompositionStringW(context, which, NULL, 0);
	if (bytes < 0) { return NULL; }
	wchar_t *text = (wchar_t *)calloc((size_t)bytes / sizeof(wchar_t) + 1u, sizeof(wchar_t));
	if (text != NULL && bytes > 0) { ImmGetCompositionStringW(context, which, text, (DWORD)bytes); }
	return text;
}

/* The IME messages of a window taking drawn text input; true when handled. */
bool btrcWinImeMessage(BtrcShimWindow *window, UINT message, WPARAM wide, LPARAM value, LRESULT *result) {
	if (!window->textInput) { return false; }
	switch (message) {
	case WM_IME_STARTCOMPOSITION:
		btrcWinImePlace(window);
		*result = 0;
		return true;
	case WM_IME_COMPOSITION: {
		HIMC context = ImmGetContext(window->handle);
		if (context == NULL) { return false; }
		if (value & GCS_RESULTSTR) {
			wchar_t *text = btrcWinImeString(context, GCS_RESULTSTR);
			if (text != NULL) { btrcWinImeResult(window, text); }
			free(text);
		}
		if (value & GCS_COMPSTR) {
			wchar_t *text = btrcWinImeString(context, GCS_COMPSTR);
			LONG caret = (value & GCS_CURSORPOS) ? ImmGetCompositionStringW(context, GCS_CURSORPOS, NULL, 0) : -1;
			if (text != NULL) { btrcWinImeComposition(window, text, caret < 0 ? (int)wcslen(text) : (int)caret); }
			free(text);
		}
		ImmReleaseContext(window->handle, context);
		(void)wide;
		*result = 0;
		return true;
	}
	case WM_IME_ENDCOMPOSITION:
		if (window->composing) { btrcWinImeComposition(window, L"", 0); }
		*result = 0;
		return true;
	default: return false;
	}
}

/* The deliver calls: what WM_IME_COMPOSITION or a key would queue. */
bool btrcShimWindowDeliverText(BtrcShimWindow *window, const char *text) {
	if (window == NULL || !window->textInput) { return false; }
	wchar_t *wide = btrcWinWide(text);
	if (wide == NULL) { return false; }
	btrcWinImeResult(window, wide);
	free(wide);
	return true;
}

bool btrcShimWindowDeliverComposition(BtrcShimWindow *window, const char *text, int start, int length) {
	(void)length;
	if (window == NULL || !window->textInput) { return false; }
	wchar_t *wide = btrcWinWide(text);
	if (wide == NULL) { return false; }
	/* `start` counts characters. */
	int units = 0;
	for (int counted = 0; wide[units] != 0 && counted < start; counted++) { units += IS_HIGH_SURROGATE(wide[units]) && wide[units + 1] != 0 ? 2 : 1; }
	btrcWinImeComposition(window, wide, units);
	free(wide);
	return true;
}

bool btrcShimWindowDeliverCommand(BtrcShimWindow *window, const char *name) {
	if (window == NULL || !window->textInput) { return false; }
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_TEXT_COMMAND;
	event.window = window->id;
	return btrcWinPush(&event, name);
}

/* `keyCode` is a virtual-key code; the window procedure itself runs the
 * key down, the character it types and the key up. */
bool btrcShimWindowDeliverKey(BtrcShimWindow *window, const char *characters, int keyCode) {
	if (window == NULL || keyCode <= 0 || keyCode > 0xfe) { return false; }
	UINT scan = MapVirtualKeyW((UINT)keyCode, MAPVK_VK_TO_VSC);
	LPARAM down = 1 | ((LPARAM)scan << 16);
	SendMessageW(window->handle, WM_KEYDOWN, (WPARAM)keyCode, down);
	wchar_t *wide = btrcWinWide(characters);
	for (wchar_t *unit = wide; unit != NULL && *unit != 0; unit++) { SendMessageW(window->handle, WM_CHAR, (WPARAM)*unit, down); }
	free(wide);
	SendMessageW(window->handle, WM_KEYUP, (WPARAM)keyCode, down | (1L << 30) | (LPARAM)(1UL << 31));
	return true;
}

/* The candidate window's exclusion rectangle, on the screen in pixels. */
double btrcShimWindowTextInputCaret(BtrcShimWindow *window, int component) {
	POINT origin = {0, 0};
	ClientToScreen(window->handle, &origin);
	RECT area = window->textArea;
	switch (component) {
	case 0: return (double)(origin.x + area.left);
	case 1: return (double)(origin.y + area.top);
	case 2: return (double)(area.right - area.left);
	default: return (double)(area.bottom - area.top);
	}
}
