#ifndef BTRC_SHIM_TOOLKIT_H
#define BTRC_SHIM_TOOLKIT_H
/* The provider table a shim toolkit implements (docs/design/native-and-themed-ui.md,
 * section 8). Linux and Windows can each run one of several toolkits, chosen
 * when the program starts; the dispatcher (ShimDispatch.c) defines every
 * btrcShim* function BTRC calls by forwarding to the chosen toolkit's table.
 *
 * A toolkit is either linked into the program (the first-party Wayland
 * provider on Linux, Win32 on Windows) or a toolkit module: a shared library,
 * libbtrc-toolkit-<name>.so or btrc-toolkit-<name>.dll, that exports
 *
 *     const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);
 *
 * and returns null when it cannot serve that version.
 *
 * The contract of every function is the comment on its declaration in the
 * header each family names; this file only groups them. Every function runs
 * on the thread that called init, except pushWake. Strings passed in are
 * UTF-8 and borrowed for the call. A control's setter never queues an event;
 * only a person, or the automation functions, do.
 *
 * Families. A table points at one record per family; each record starts
 * with its size as the provider was built, then one function per member
 * in the order the lists below give. The required families must be present
 * with every member set. An optional family may be null, which makes what
 * it provides unavailable: its creators answer null and its queries answer
 * zero, false or an empty string, so the views built on it report that they
 * are not available (the design's Unavailable fallback). A present optional
 * family must set every member. Later versions only append families, never
 * members to a family, so a provider built against an older version keeps
 * working: its table ends before the families appended since, and the
 * dispatcher reads those as absent. A provider sets `size` to
 * sizeof(BtrcShimToolkit) as its header had it.
 *
 * The table grows only at its end. A toolkit built before a member was
 * appended has a shorter table; the dispatcher reads its size and treats
 * every member past it as an absent optional family. A family record grows
 * the same way, and a present family must be at least as long as this
 * program's record for it.
 * A module's table may also set `connect`, through which the program hands
 * it the services it offers modules (BtrcShimHostServices).
 *
 * Each list is an X-macro: F(return type, function, member, parameters,
 * arguments) for a function that returns a value and V(function, member,
 * parameters, arguments) for one that returns nothing. */
#include <stdbool.h>
#include <stddef.h>
#include "Shim.h"
#include "ShimControls.h"
#include "ShimSurface.h"
#include "Canvas2D.h"
#include "Material.h"
#include "SharedFrame.h"
#include "Menu.h"
#include "ShimAccessibility.h"
#include "ShimExternal.h"
#include "ShimPortal.h"
#include "ShimViews.h"

#define BTRC_SHIM_TOOLKIT_ABI 1u

/* The window system: start-up, events and wakes, windows, text input,
 * clipboard, dialogs, menus and test automation (Shim.h, Menu.h). Required. */
#define BTRC_SHIM_CORE(F, V) \
	F(bool, btrcShimInit, init, (void), ()) \
	F(const char*, btrcShimError, error, (void), ()) \
	V(btrcShimSetDarkAppearance, setDarkAppearance, (bool dark), (dark)) \
	V(btrcShimSetLiveResizeCallback, setLiveResizeCallback, (BtrcShimLiveResizeFn callback), (callback)) \
	F(bool, btrcShimIsMainThread, isMainThread, (void), ()) \
	F(unsigned long long, btrcShimTicksNS, ticksNS, (void), ()) \
	F(BtrcShimWindow*, btrcShimWindowCreate, windowCreate, (const char* title, int width, int height), (title, width, height)) \
	V(btrcShimWindowDestroy, windowDestroy, (BtrcShimWindow* window), (window)) \
	F(unsigned int, btrcShimWindowId, windowId, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowShow, windowShow, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowPresentSheet, windowPresentSheet, (BtrcShimWindow* window, BtrcShimWindow* parent), (window, parent)) \
	F(bool, btrcShimWindowHide, windowHide, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowIsHidden, windowIsHidden, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowIsMinimized, windowIsMinimized, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowSetTitle, windowSetTitle, (BtrcShimWindow* window, const char* title), (window, title)) \
	V(btrcShimWindowSetSize, windowSetSize, (BtrcShimWindow* window, int width, int height), (window, width, height)) \
	V(btrcShimWindowSetMinimumSize, windowSetMinimumSize, (BtrcShimWindow* window, int width, int height), (window, width, height)) \
	V(btrcShimWindowSetDarkAppearance, windowSetDarkAppearance, (BtrcShimWindow* window, bool dark), (window, dark)) \
	V(btrcShimWindowInheritAppearance, windowInheritAppearance, (BtrcShimWindow* window), (window)) \
	F(int, btrcShimWindowWidth, windowWidth, (BtrcShimWindow* window), (window)) \
	F(int, btrcShimWindowHeight, windowHeight, (BtrcShimWindow* window), (window)) \
	F(int, btrcShimWindowPixelWidth, windowPixelWidth, (BtrcShimWindow* window), (window)) \
	F(int, btrcShimWindowPixelHeight, windowPixelHeight, (BtrcShimWindow* window), (window)) \
	F(double, btrcShimWindowPixelDensity, windowPixelDensity, (BtrcShimWindow* window), (window)) \
	F(int, btrcShimWindowRefreshRateMillihertz, windowRefreshRateMillihertz, (BtrcShimWindow* window), (window)) \
	F(long long, btrcShimWindowDisplayId, windowDisplayId, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowSafeAreaInsets, windowSafeAreaInsets, (BtrcShimWindow* window, double* top, double* bottom, double* left, double* right), (window, top, bottom, left, right)) \
	F(int, btrcShimInputModality, inputModality, (void), ()) \
	V(btrcShimWindowSetDisplayFrameActive, windowSetDisplayFrameActive, (BtrcShimWindow* window, bool active), (window, active)) \
	V(btrcShimWindowSetCursor, windowSetCursor, (BtrcShimWindow* window, int cursor), (window, cursor)) \
	F(bool, btrcShimWindowSetPixelCursor, windowSetPixelCursor, (BtrcShimWindow* window, const unsigned char* rgba, int width, int height, int hotX, int hotY, double scale), (window, rgba, width, height, hotX, hotY, scale)) \
	F(bool, btrcShimWindowSupportsMode, windowSupportsMode, (BtrcShimWindow* window, int mode), (window, mode)) \
	V(btrcShimWindowRequestMode, windowRequestMode, (BtrcShimWindow* window, int mode, bool on), (window, mode, on)) \
	F(bool, btrcShimWindowModeActive, windowModeActive, (BtrcShimWindow* window, int mode), (window, mode)) \
	V(btrcShimWindowShowMessage, windowShowMessage, (BtrcShimWindow* window, const char* title, const char* message), (window, title, message)) \
	F(int, btrcShimWindowConfirm, windowConfirm, (BtrcShimWindow* window, const char* title, const char* message, const char* packedButtons, int count), (window, title, message, packedButtons, count)) \
	F(char*, btrcShimWindowPrompt, windowPrompt, (BtrcShimWindow* window, const char* title, const char* message, const char* defaultValue, const char* placeholder, const char* confirmLabel, const char* cancelLabel), (window, title, message, defaultValue, placeholder, confirmLabel, cancelLabel)) \
	V(btrcShimWindowBeginBatchUpdates, windowBeginBatchUpdates, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowEndBatchUpdates, windowEndBatchUpdates, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowSetExtendedDynamicRange, windowSetExtendedDynamicRange, (BtrcShimWindow* window, bool enabled), (window, enabled)) \
	F(double, btrcShimWindowCurrentEdrHeadroom, windowCurrentEdrHeadroom, (BtrcShimWindow* window), (window)) \
	F(double, btrcShimWindowPotentialEdrHeadroom, windowPotentialEdrHeadroom, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowSetColorSpace, windowSetColorSpace, (BtrcShimWindow* window, int colorSpace), (window, colorSpace)) \
	F(bool, btrcShimWindowSupportsSoftware, windowSupportsSoftware, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowShowsPictures, windowShowsPictures, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowShowPicture, windowShowPicture, (BtrcShimWindow* window, const unsigned char* pixels, int pixelWidth, int pixelHeight), (window, pixels, pixelWidth, pixelHeight)) \
	V(btrcShimWindowStartTextInput, windowStartTextInput, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowStopTextInput, windowStopTextInput, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowTextInputActive, windowTextInputActive, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowClearComposition, windowClearComposition, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowSetTextInputArea, windowSetTextInputArea, (BtrcShimWindow* window, int x, int y, int width, int height), (window, x, y, width, height)) \
	F(bool, btrcShimHasMenuBar, hasMenuBar, (void), ()) \
	F(bool, btrcShimHasContextMenus, hasContextMenus, (void), ()) \
	F(bool, btrcShimMenuPresent, menuPresent, (BtrcShimMenu* menu, BtrcShimWindow* window, double x, double y), (menu, window, x, y)) \
	F(unsigned int, btrcShimModState, modState, (void), ()) \
	F(int, btrcShimTouchCapability, touchCapability, (void), ()) \
	F(const char*, btrcShimTouchLimitation, touchLimitation, (void), ()) \
	F(bool, btrcShimSetClipboardText, setClipboardText, (const char* text), (text)) \
	F(bool, btrcShimHasClipboardText, hasClipboardText, (void), ()) \
	F(unsigned char*, btrcShimRasterizeText, rasterizeText, (const char* text, double pixelSize, bool bold, int lineHeight, int* width, int* height), (text, pixelSize, bold, lineHeight, width, height)) \
	V(btrcShimFreePixels, freePixels, (unsigned char* pixels), (pixels)) \
	F(char*, btrcShimGetClipboardText, getClipboardText, (void), ()) \
	V(btrcShimFree, free, (char* text), (text)) \
	F(int, btrcShimPollEvent, pollEvent, (BtrcShimEvent* out), (out)) \
	F(int, btrcShimWaitEvent, waitEvent, (BtrcShimEvent* out, int timeoutMilliseconds), (out, timeoutMilliseconds)) \
	F(bool, btrcShimPushWake, pushWake, (void), ()) \
	F(BtrcShimFolderDialog*, btrcShimFolderDialogOpen, folderDialogOpen, (BtrcShimWindow* window, const char* initialDirectory, const char* title), (window, initialDirectory, title)) \
	F(int, btrcShimFolderDialogState, folderDialogState, (BtrcShimFolderDialog* dialog), (dialog)) \
	F(const char*, btrcShimFolderDialogPath, folderDialogPath, (const BtrcShimFolderDialog* dialog), (dialog)) \
	V(btrcShimFolderDialogRelease, folderDialogRelease, (BtrcShimFolderDialog* dialog), (dialog)) \
	F(BtrcShimFileDialog*, btrcShimFileDialogOpen, fileDialogOpen, (BtrcShimWindow* window, int mode, const char* title, const char* initialDirectory, const char* defaultName, const char* filters, bool canCreateDirectories), (window, mode, title, initialDirectory, defaultName, filters, canCreateDirectories)) \
	F(int, btrcShimFileDialogState, fileDialogState, (BtrcShimFileDialog* dialog), (dialog)) \
	F(int, btrcShimFileDialogPathCount, fileDialogPathCount, (const BtrcShimFileDialog* dialog), (dialog)) \
	F(const char*, btrcShimFileDialogPathAt, fileDialogPathAt, (const BtrcShimFileDialog* dialog, int index), (dialog, index)) \
	V(btrcShimFileDialogRelease, fileDialogRelease, (BtrcShimFileDialog* dialog), (dialog)) \
	F(int, btrcShimAutomationDisplay, automationDisplay, (void), ()) \
	F(unsigned int, btrcShimWindowNamed, windowNamed, (const char* title), (title)) \
	F(unsigned long, btrcShimAutomationSerial, automationSerial, (void), ()) \
	F(int, btrcShimAutomationAwait, automationAwait, (unsigned long serial, int timeoutMilliseconds), (serial, timeoutMilliseconds)) \
	F(int, btrcShimAutomationPointer, automationPointer, (unsigned int window, double* x, double* y), (window, x, y)) \
	F(int, btrcShimAutomationWindows, automationWindows, (void), ()) \
	F(int, btrcShimAutomationTextFocused, automationTextFocused, (unsigned int window), (window)) \
	F(bool, btrcShimInjectClick, injectClick, (unsigned int windowId, double x, double y, int button, int clickCount), (windowId, x, y, button, clickCount)) \
	F(bool, btrcShimInjectDrag, injectDrag, (unsigned int windowId, double fromX, double fromY, double toX, double toY, int steps), (windowId, fromX, fromY, toX, toY, steps)) \
	F(bool, btrcShimInjectScroll, injectScroll, (unsigned int windowId, double x, double y, double dx, double dy, bool momentum), (windowId, x, y, dx, dy, momentum)) \
	F(bool, btrcShimInjectTwoFingerSwipe, injectTwoFingerSwipe, (unsigned int windowId, double x, double y, double dx, double dy, int steps), (windowId, x, y, dx, dy, steps)) \
	F(bool, btrcShimInjectPinch, injectPinch, (unsigned int windowId, double x, double y, double magnification, int steps), (windowId, x, y, magnification, steps)) \
	F(bool, btrcShimInjectKey, injectKey, (unsigned int windowId, const char* keyName, const char* text, unsigned int modifiers), (windowId, keyName, text, modifiers)) \
	F(unsigned char*, btrcShimCaptureWindowRgba, captureWindowRgba, (unsigned int windowId, int* outWidth, int* outHeight), (windowId, outWidth, outHeight)) \
	V(btrcShimMenuDismiss, menuDismiss, (BtrcShimMenu* menu), (menu))

/* Native controls placed over a window's content (ShimControls.h). Required. */
#define BTRC_SHIM_CONTROLS(F, V) \
	V(btrcShimControlDestroy, controlDestroy, (BtrcShimControl* control), (control)) \
	V(btrcShimControlSetEnabled, controlSetEnabled, (BtrcShimControl* control, bool enabled), (control, enabled)) \
	V(btrcShimControlSetToolTip, controlSetToolTip, (BtrcShimControl* control, const char* text), (control, text)) \
	V(btrcShimControlSetAccessibilityLabel, controlSetAccessibilityLabel, (BtrcShimControl* control, const char* label), (control, label)) \
	V(btrcShimControlFocus, controlFocus, (BtrcShimControl* control), (control)) \
	V(btrcShimControlSetFont, controlSetFont, (BtrcShimControl* control, double size, bool bold), (control, size, bold)) \
	F(int, btrcShimControlNaturalWidth, controlNaturalWidth, (BtrcShimControl* control), (control)) \
	F(int, btrcShimControlNaturalHeight, controlNaturalHeight, (BtrcShimControl* control), (control)) \
	F(int, btrcShimControlNaturalHeightFor, controlNaturalHeightFor, (BtrcShimControl* control, int width), (control, width)) \
	V(btrcShimWindowBeginPlacement, windowBeginPlacement, (BtrcShimWindow* window), (window)) \
	V(btrcShimWindowPlace, windowPlace, (BtrcShimWindow* window, BtrcShimControl* control, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight), (window, control, x, y, width, height, clipX, clipY, clipWidth, clipHeight)) \
	V(btrcShimWindowPlaceHole, windowPlaceHole, (BtrcShimWindow* window, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight), (window, x, y, width, height, clipX, clipY, clipWidth, clipHeight)) \
	V(btrcShimWindowEndPlacement, windowEndPlacement, (BtrcShimWindow* window), (window)) \
	F(bool, btrcShimWindowDrawControls, windowDrawControls, (BtrcShimWindow* window, unsigned char* pixels, int pixelWidth, int pixelHeight), (window, pixels, pixelWidth, pixelHeight)) \
	F(BtrcShimControl*, btrcShimButtonCreate, buttonCreate, (unsigned int id, const char* title), (id, title)) \
	V(btrcShimButtonSetTitle, buttonSetTitle, (BtrcShimControl* button, const char* title), (button, title)) \
	V(btrcShimButtonSetCentered, buttonSetCentered, (BtrcShimControl* button, bool centered), (button, centered)) \
	V(btrcShimButtonBeginSymbol, buttonBeginSymbol, (BtrcShimControl* button, double size), (button, size)) \
	V(btrcShimButtonSymbolLine, buttonSymbolLine, (BtrcShimControl* button, double x0, double y0, double x1, double y1, double width), (button, x0, y0, x1, y1, width)) \
	V(btrcShimButtonSymbolTriangle, buttonSymbolTriangle, (BtrcShimControl* button, double x0, double y0, double x1, double y1, double x2, double y2), (button, x0, y0, x1, y1, x2, y2)) \
	V(btrcShimButtonSymbolRectangle, buttonSymbolRectangle, (BtrcShimControl* button, double x, double y, double width, double height, double radius, double stroke), (button, x, y, width, height, radius, stroke)) \
	V(btrcShimButtonSymbolCircle, buttonSymbolCircle, (BtrcShimControl* button, double centerX, double centerY, double radius, double stroke), (button, centerX, centerY, radius, stroke)) \
	V(btrcShimButtonSetBordered, buttonSetBordered, (BtrcShimControl* button, bool bordered), (button, bordered)) \
	V(btrcShimButtonSetSelected, buttonSetSelected, (BtrcShimControl* button, bool selected), (button, selected)) \
	V(btrcShimButtonSetTransparent, buttonSetTransparent, (BtrcShimControl* button, bool transparent), (button, transparent)) \
	V(btrcShimButtonSetRole, buttonSetRole, (BtrcShimControl* button, int role), (button, role)) \
	F(BtrcShimControl*, btrcShimLabelCreate, labelCreate, (unsigned int id, const char* text), (id, text)) \
	V(btrcShimLabelSetText, labelSetText, (BtrcShimControl* label, const char* text), (label, text)) \
	V(btrcShimLabelSetSecondary, labelSetSecondary, (BtrcShimControl* label, bool secondary), (label, secondary)) \
	V(btrcShimLabelSetCentered, labelSetCentered, (BtrcShimControl* label, bool centered), (label, centered)) \
	V(btrcShimLabelSetWrapping, labelSetWrapping, (BtrcShimControl* label, bool wrapping), (label, wrapping)) \
	V(btrcShimLabelSetMonospacedDigits, labelSetMonospacedDigits, (BtrcShimControl* label, bool enabled), (label, enabled)) \
	V(btrcShimLabelSetColor, labelSetColor, (BtrcShimControl* label, bool custom, int red, int green, int blue, int alpha), (label, custom, red, green, blue, alpha)) \
	V(btrcShimLabelSetAlignment, labelSetAlignment, (BtrcShimControl* label, int alignment), (label, alignment)) \
	F(BtrcShimControl*, btrcShimSpinnerCreate, spinnerCreate, (unsigned int id), (id)) \
	V(btrcShimSpinnerSetRunning, spinnerSetRunning, (BtrcShimControl* spinner, bool running), (spinner, running)) \
	V(btrcShimSpinnerSetColor, spinnerSetColor, (BtrcShimControl* spinner, bool custom, int red, int green, int blue, int alpha), (spinner, custom, red, green, blue, alpha)) \
	F(BtrcShimControl*, btrcShimLevelCreate, levelCreate, (unsigned int id, double warning, double critical), (id, warning, critical)) \
	V(btrcShimLevelSetValue, levelSetValue, (BtrcShimControl* level, double value), (level, value)) \
	F(BtrcShimControl*, btrcShimSliderCreate, sliderCreate, (unsigned int id), (id)) \
	V(btrcShimSliderSet, sliderSet, (BtrcShimControl* slider, double minimum, double maximum, double step, double value), (slider, minimum, maximum, step, value)) \
	V(btrcShimSliderSetAccentColor, sliderSetAccentColor, (BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha), (slider, custom, red, green, blue, alpha)) \
	V(btrcShimSliderSetTrackColor, sliderSetTrackColor, (BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha), (slider, custom, red, green, blue, alpha)) \
	F(BtrcShimControl*, btrcShimSelectCreate, selectCreate, (unsigned int id), (id)) \
	V(btrcShimSelectClear, selectClear, (BtrcShimControl* select), (select)) \
	V(btrcShimSelectAppend, selectAppend, (BtrcShimControl* select, const char* title, bool enabled), (select, title, enabled)) \
	V(btrcShimSelectShow, selectShow, (BtrcShimControl* select, int selected, const char* shown, bool available), (select, selected, shown, available)) \
	V(btrcShimSelectDismiss, selectDismiss, (BtrcShimControl* select), (select)) \
	F(int, btrcShimSelectNaturalWidth, selectNaturalWidth, (BtrcShimControl* select), (select)) \
	F(BtrcShimControl*, btrcShimTextCreate, textCreate, (unsigned int id, const char* text, const char* placeholder), (id, text, placeholder)) \
	V(btrcShimTextSet, textSet, (BtrcShimControl* field, const char* text), (field, text)) \
	V(btrcShimTextSetPlaceholder, textSetPlaceholder, (BtrcShimControl* field, const char* placeholder), (field, placeholder)) \
	V(btrcShimTextSetAlignment, textSetAlignment, (BtrcShimControl* field, int alignment), (field, alignment)) \
	V(btrcShimTextSetBorderless, textSetBorderless, (BtrcShimControl* field, bool borderless), (field, borderless)) \
	F(BtrcShimControl*, btrcShimPictureCreate, pictureCreate, (unsigned int id), (id)) \
	V(btrcShimPictureSet, pictureSet, (BtrcShimControl* picture, const unsigned char* pixels, int width, int height), (picture, pixels, width, height)) \
	F(BtrcShimControl*, btrcShimFillCreate, fillCreate, (unsigned int id), (id)) \
	V(btrcShimFillSet, fillSet, (BtrcShimControl* fill, int red, int green, int blue, int alpha, double radius), (fill, red, green, blue, alpha, radius)) \
	V(btrcShimFillSetBorder, fillSetBorder, (BtrcShimControl* fill, int red, int green, int blue, int alpha, double width), (fill, red, green, blue, alpha, width)) \
	F(BtrcShimControl*, btrcShimScrollbarCreate, scrollbarCreate, (unsigned int id, bool vertical), (id, vertical)) \
	V(btrcShimScrollbarSet, scrollbarSet, (BtrcShimControl* bar, double offset, double viewport, double content), (bar, offset, viewport, content))

/* The surface a window's drawn content is presented on (ShimSurface.h).
 * Required. */
#define BTRC_SHIM_SURFACE(F, V) \
	F(bool, btrcShimWindowSurfaceSource, windowSurfaceSource, (BtrcShimWindow* window, BtrcGpuSurfaceSource* source), (window, source))

/* Recorded 2D drawing redrawn by the toolkit (Canvas2D.h). Optional. */
#define BTRC_SHIM_CANVAS(F, V) \
	F(BtrcShimControl*, btrcShimCanvasCreate, canvasCreate, (unsigned int id), (id)) \
	V(btrcShimCanvasBegin, canvasBegin, (BtrcShimControl* canvas), (canvas)) \
	V(btrcShimCanvasNumber, canvasNumber, (BtrcShimControl* canvas, double value), (canvas, value)) \
	V(btrcShimCanvasImage, canvasImage, (BtrcShimControl* canvas, const unsigned char* rgba, int width, int height), (canvas, rgba, width, height)) \
	F(bool, btrcShimCanvasEnd, canvasEnd, (BtrcShimControl* canvas), (canvas))

/* Blurred material views behind content (Material.h). Optional. */
#define BTRC_SHIM_MATERIAL(F, V) \
	F(const char*, btrcShimMaterialLimitation, materialLimitation, (void), ()) \
	F(BtrcShimControl*, btrcShimMaterialCreate, materialCreate, (unsigned int id, int kind), (id, kind)) \
	F(bool, btrcShimMaterialIsGlass, materialIsGlass, (BtrcShimControl* material), (material)) \
	F(bool, btrcShimMaterialSetTint, materialSetTint, (BtrcShimControl* material, double red, double green, double blue, double alpha), (material, red, green, blue, alpha)) \
	V(btrcShimMaterialSetCornerRadius, materialSetCornerRadius, (BtrcShimControl* material, double radius), (material, radius))

/* Frames another process renders, shown in a view (SharedFrame.h).
 * Optional. */
#define BTRC_SHIM_SHARED_FRAME(F, V) \
	F(const char*, btrcShimFrameTransport, frameTransport, (void), ()) \
	F(BtrcShimControl*, btrcShimFrameCreate, frameCreate, (unsigned int id), (id)) \
	F(const char*, btrcShimFrameListen, frameListen, (BtrcShimControl* control, int producerPid), (control, producerPid)) \
	V(btrcShimFrameDisconnect, frameDisconnect, (BtrcShimControl* control), (control)) \
	F(bool, btrcShimFramePresent, framePresent, (BtrcShimControl* control), (control)) \
	V(btrcShimFrameAnnounce, frameAnnounce, (BtrcShimControl* control, bool announcing, unsigned int window), (control, announcing, window)) \
	F(bool, btrcShimFrameTakeAnnouncement, frameTakeAnnouncement, (BtrcShimControl* control), (control)) \
	F(int, btrcShimFrameWidth, frameWidth, (BtrcShimControl* control), (control)) \
	F(int, btrcShimFrameHeight, frameHeight, (BtrcShimControl* control), (control))

/* Accessibility and text input of views that draw their own elements
 * (ShimAccessibility.h): the elements are handed over per view and
 * published to the platform's accessibility API, assistive actions come
 * back as BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION, and the test drivers run
 * the input-method path. ShimAccessibility.c implements the element store
 * over a toolkit's publishing hooks, and a toolkit may build it in.
 * Optional; appended to ABI 1. */
#define BTRC_SHIM_ACCESSIBILITY(F, V) \
	V(btrcShimAccessibilityBegin, accessibilityBegin, (BtrcShimWindow* window, unsigned int view, float x, float y, float width, float height), (window, view, x, y, width, height)) \
	V(btrcShimAccessibilityAdd, accessibilityAdd, (BtrcShimWindow* window, unsigned int view, long long key, long long parent, int role, const char* label, const char* value, const char* hint, float x, float y, float width, float height, unsigned int state, double minimum, double maximum, double current), (window, view, key, parent, role, label, value, hint, x, y, width, height, state, minimum, maximum, current)) \
	F(bool, btrcShimAccessibilityCommit, accessibilityCommit, (BtrcShimWindow* window, unsigned int view), (window, view)) \
	V(btrcShimAccessibilityAnnounce, accessibilityAnnounce, (BtrcShimWindow* window, const char* text, bool assertive), (window, text, assertive)) \
	V(btrcShimAccessibilityRemove, accessibilityRemove, (BtrcShimWindow* window, unsigned int view), (window, view)) \
	F(const char*, btrcShimAccessibilityPlatformName, accessibilityPlatformName, (void), ()) \
	F(int, btrcShimAccessibilityExposedCount, accessibilityExposedCount, (BtrcShimWindow* window, unsigned int view), (window, view)) \
	F(bool, btrcShimAccessibilityRead, accessibilityRead, (BtrcShimWindow* window, unsigned int view, int index), (window, view, index)) \
	F(const char*, btrcShimAccessibilityReadRole, accessibilityReadRole, (void), ()) \
	F(const char*, btrcShimAccessibilityReadSubrole, accessibilityReadSubrole, (void), ()) \
	F(const char*, btrcShimAccessibilityReadLabel, accessibilityReadLabel, (void), ()) \
	F(const char*, btrcShimAccessibilityReadValue, accessibilityReadValue, (void), ()) \
	F(int, btrcShimAccessibilityReadDepth, accessibilityReadDepth, (void), ()) \
	F(bool, btrcShimAccessibilityReadEnabled, accessibilityReadEnabled, (void), ()) \
	F(bool, btrcShimAccessibilityReadFocused, accessibilityReadFocused, (void), ()) \
	F(double, btrcShimAccessibilityReadX, accessibilityReadX, (void), ()) \
	F(double, btrcShimAccessibilityReadY, accessibilityReadY, (void), ()) \
	F(double, btrcShimAccessibilityReadWidth, accessibilityReadWidth, (void), ()) \
	F(double, btrcShimAccessibilityReadHeight, accessibilityReadHeight, (void), ()) \
	F(bool, btrcShimAccessibilityPerform, accessibilityPerform, (BtrcShimWindow* window, unsigned int view, int index, int action), (window, view, index, action)) \
	F(long long, btrcShimAccessibilityKeyAt, accessibilityKeyAt, (BtrcShimWindow* window, unsigned int view, double x, double y), (window, view, x, y)) \
	F(bool, btrcShimWindowDeliverText, windowDeliverText, (BtrcShimWindow* window, const char* text), (window, text)) \
	F(bool, btrcShimWindowDeliverComposition, windowDeliverComposition, (BtrcShimWindow* window, const char* text, int start, int length), (window, text, start, length)) \
	F(bool, btrcShimWindowDeliverCommand, windowDeliverCommand, (BtrcShimWindow* window, const char* name), (window, name)) \
	F(bool, btrcShimWindowDeliverKey, windowDeliverKey, (BtrcShimWindow* window, const char* characters, int keyCode), (window, characters, keyCode)) \
	F(double, btrcShimWindowTextInputCaret, windowTextInputCaret, (BtrcShimWindow* window, int component), (window, component)) \
	F(const char*, btrcShimTextInputPlatformName, textInputPlatformName, (void), ())

/* Controls another library draws, such as the embedded web engine
 * (ShimExternal.h). Optional; appended to ABI 1. */
#define BTRC_SHIM_EXTERNAL(F, V) \
	F(BtrcShimControl*, btrcShimExternalCreate, externalCreate, (unsigned int id, void* state, const BtrcShimExternalMethods* methods), (id, state, methods)) \
	F(void*, btrcShimExternalState, externalState, (BtrcShimControl* control), (control)) \
	V(btrcShimExternalMarkDirty, externalMarkDirty, (BtrcShimControl* control), (control)) \
	V(btrcShimExternalPushText, externalPushText, (BtrcShimControl* control, unsigned int type, int data, const char* text), (control, type, data, text)) \
	V(btrcShimExternalRegisterPoller, externalRegisterPoller, (int (*poll)(void* context), void* context), (poll, context)) \
	F(bool, btrcShimExternalAdoptWidget, externalAdoptWidget, (BtrcShimControl* control, void* widget), (control, widget))

/* A window named for the desktop portal's dialogs (ShimPortal.h). Optional;
 * appended to ABI 1. */
#define BTRC_SHIM_PORTAL(F, V) \
	F(BtrcShimWindowExport*, btrcShimPortalExport, portalExport, (BtrcShimWindow* window), (window)) \
	F(const char*, btrcShimPortalIdentifier, portalIdentifier, (BtrcShimWindowExport* exported), (exported)) \
	V(btrcShimPortalRelease, portalRelease, (BtrcShimWindowExport* exported), (exported))

/* Hosts: controls BTRC places others in, as in a window (ShimViews.h).
 * Optional; appended to ABI 1, as are the families after it. */
#define BTRC_SHIM_HOST(F, V) \
	V(btrcShimHostBeginPlacement, hostBeginPlacement, (BtrcShimControl* host), (host)) \
	V(btrcShimHostPlace, hostPlace, (BtrcShimControl* host, BtrcShimControl* control, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight), (host, control, x, y, width, height, clipX, clipY, clipWidth, clipHeight)) \
	V(btrcShimHostPlaceHole, hostPlaceHole, (BtrcShimControl* host, double x, double y, double width, double height, double clipX, double clipY, double clipWidth, double clipHeight), (host, x, y, width, height, clipX, clipY, clipWidth, clipHeight)) \
	V(btrcShimHostEndPlacement, hostEndPlacement, (BtrcShimControl* host), (host)) \
	F(double, btrcShimHostWidth, hostWidth, (BtrcShimControl* host), (host)) \
	F(double, btrcShimHostHeight, hostHeight, (BtrcShimControl* host), (host))

/* A window's toolbar (ShimViews.h). Optional. */
#define BTRC_SHIM_TOOLBAR(F, V) \
	F(BtrcShimControl*, btrcShimToolbarCreate, toolbarCreate, (BtrcShimWindow* window, unsigned int id), (window, id)) \
	V(btrcShimToolbarAddButton, toolbarAddButton, (BtrcShimControl* toolbar, int item, const char* label, const char* symbol, const char* toolTip), (toolbar, item, label, symbol, toolTip)) \
	V(btrcShimToolbarAddToggle, toolbarAddToggle, (BtrcShimControl* toolbar, int item, const char* label, const char* symbol, bool checked), (toolbar, item, label, symbol, checked)) \
	V(btrcShimToolbarAddMenu, toolbarAddMenu, (BtrcShimControl* toolbar, int item, const char* label, const char* symbol, BtrcShimMenu* menu), (toolbar, item, label, symbol, menu)) \
	V(btrcShimToolbarAddSearch, toolbarAddSearch, (BtrcShimControl* toolbar, int item, const char* placeholder), (toolbar, item, placeholder)) \
	V(btrcShimToolbarAddSpace, toolbarAddSpace, (BtrcShimControl* toolbar, bool flexible), (toolbar, flexible)) \
	V(btrcShimToolbarAddSeparator, toolbarAddSeparator, (BtrcShimControl* toolbar), (toolbar)) \
	V(btrcShimToolbarSetItemEnabled, toolbarSetItemEnabled, (BtrcShimControl* toolbar, int item, bool enabled), (toolbar, item, enabled)) \
	V(btrcShimToolbarSetItemChecked, toolbarSetItemChecked, (BtrcShimControl* toolbar, int item, bool checked), (toolbar, item, checked)) \
	V(btrcShimToolbarSetItemLabel, toolbarSetItemLabel, (BtrcShimControl* toolbar, int item, const char* label), (toolbar, item, label)) \
	F(double, btrcShimToolbarContentInset, toolbarContentInset, (BtrcShimControl* toolbar), (toolbar))

/* Split and navigation views (ShimViews.h). Optional. */
#define BTRC_SHIM_SPLIT(F, V) \
	F(BtrcShimControl*, btrcShimSplitCreate, splitCreate, (BtrcShimWindow* window, unsigned int id, int panes), (window, id, panes)) \
	F(BtrcShimControl*, btrcShimSplitPane, splitPane, (BtrcShimControl* split, int pane), (split, pane)) \
	V(btrcShimSplitSetWidths, splitSetWidths, (BtrcShimControl* split, int pane, double minimum, double preferred, double maximum), (split, pane, minimum, preferred, maximum)) \
	V(btrcShimSplitSetCollapsed, splitSetCollapsed, (BtrcShimControl* split, int pane, bool collapsed), (split, pane, collapsed)) \
	F(bool, btrcShimSplitCollapsed, splitCollapsed, (BtrcShimControl* split, int pane), (split, pane)) \
	F(double, btrcShimSplitWidth, splitWidth, (BtrcShimControl* split, int pane), (split, pane)) \
	V(btrcShimSplitAddItem, splitAddItem, (BtrcShimControl* split, int item, int parent, const char* label, const char* symbol), (split, item, parent, label, symbol)) \
	V(btrcShimSplitSelectItem, splitSelectItem, (BtrcShimControl* split, int item), (split, item))

/* Tables, lists and outlines whose rows BTRC keeps (ShimViews.h).
 * Optional. */
#define BTRC_SHIM_TABLE(F, V) \
	F(BtrcShimControl*, btrcShimTableCreate, tableCreate, (unsigned int id, bool outline), (id, outline)) \
	V(btrcShimTableAddColumn, tableAddColumn, (BtrcShimControl* table, int column, const char* title, double width, unsigned int flags), (table, column, title, width, flags)) \
	V(btrcShimTableSetRowCount, tableSetRowCount, (BtrcShimControl* table, int rows), (table, rows)) \
	V(btrcShimTableSetCell, tableSetCell, (BtrcShimControl* table, int row, int column, const char* text, const char* symbol, bool checked), (table, row, column, text, symbol, checked)) \
	V(btrcShimTableReloadRows, tableReloadRows, (BtrcShimControl* table, int first, int count), (table, first, count)) \
	V(btrcShimTableSetOutline, tableSetOutline, (BtrcShimControl* table, int row, int depth, bool expandable, bool expanded), (table, row, depth, expandable, expanded)) \
	V(btrcShimTableSetSelection, tableSetSelection, (BtrcShimControl* table, int first, int count, bool extend), (table, first, count, extend)) \
	F(int, btrcShimTableSelectedCount, tableSelectedCount, (BtrcShimControl* table), (table)) \
	F(int, btrcShimTableSelected, tableSelected, (BtrcShimControl* table, int index), (table, index)) \
	V(btrcShimTableScrollToRow, tableScrollToRow, (BtrcShimControl* table, int row), (table, row)) \
	V(btrcShimTableSetSort, tableSetSort, (BtrcShimControl* table, int column, bool ascending), (table, column, ascending))

/* Popovers (ShimViews.h). Optional. */
#define BTRC_SHIM_POPOVER(F, V) \
	F(BtrcShimControl*, btrcShimPopoverCreate, popoverCreate, (unsigned int id), (id)) \
	V(btrcShimPopoverSetSize, popoverSetSize, (BtrcShimControl* popover, double width, double height), (popover, width, height)) \
	F(bool, btrcShimPopoverShow, popoverShow, (BtrcShimControl* popover, BtrcShimControl* anchor, BtrcShimWindow* window, double x, double y, double width, double height, int edge), (popover, anchor, window, x, y, width, height, edge)) \
	V(btrcShimPopoverClose, popoverClose, (BtrcShimControl* popover), (popover))

/* Content dialogs, modal without a nested loop (ShimViews.h). Optional. */
#define BTRC_SHIM_DIALOG(F, V) \
	F(BtrcShimControl*, btrcShimDialogCreate, dialogCreate, (BtrcShimWindow* window, unsigned int id, const char* title), (window, id, title)) \
	V(btrcShimDialogSetButtons, dialogSetButtons, (BtrcShimControl* dialog, const char* primary, const char* secondary, const char* close, int defaultButton), (dialog, primary, secondary, close, defaultButton)) \
	F(BtrcShimControl*, btrcShimDialogContent, dialogContent, (BtrcShimControl* dialog), (dialog)) \
	F(bool, btrcShimDialogShow, dialogShow, (BtrcShimControl* dialog), (dialog)) \
	V(btrcShimDialogClose, dialogClose, (BtrcShimControl* dialog), (dialog))

/* Tab views (ShimViews.h). Optional. */
#define BTRC_SHIM_TABS(F, V) \
	F(BtrcShimControl*, btrcShimTabsCreate, tabsCreate, (unsigned int id, int style), (id, style)) \
	F(BtrcShimControl*, btrcShimTabsInsert, tabsInsert, (BtrcShimControl* tabs, int index, int tab, const char* label, const char* symbol, bool closable), (tabs, index, tab, label, symbol, closable)) \
	V(btrcShimTabsRemove, tabsRemove, (BtrcShimControl* tabs, int tab), (tabs, tab)) \
	V(btrcShimTabsSelect, tabsSelect, (BtrcShimControl* tabs, int tab), (tabs, tab)) \
	V(btrcShimTabsSetLabel, tabsSetLabel, (BtrcShimControl* tabs, int tab, const char* label), (tabs, tab, label)) \
	V(btrcShimTabsSetAddButton, tabsSetAddButton, (BtrcShimControl* tabs, bool shown), (tabs, shown))

/* Window backdrops (ShimViews.h). Optional. */
#define BTRC_SHIM_BACKDROP(F, V) \
	F(bool, btrcShimWindowSetBackdrop, windowSetBackdrop, (BtrcShimWindow* window, int kind), (window, kind)) \
	F(const char*, btrcShimBackdropLimitation, backdropLimitation, (void), ())

/* The publishing hooks of the element store (ShimAccessibility.h). The
 * store keeps what BTRC hands over and calls these to publish it to the
 * platform, read it back and push assistive actions. A toolkit module that
 * publishes drawn content through the program's store, which the host
 * services below hand it, sets this family; the linked-in toolkits set it
 * for the store they are built with. Optional. */
#define BTRC_SHIM_ACCESSIBILITY_HOOKS(F, V) \
	V(btrcShimAccessibilityPublished, accessibilityPublished, (BtrcShimWindow* window, BtrcShimAccessibleView* view, bool removed), (window, view, removed)) \
	V(btrcShimAccessibilitySpeak, accessibilitySpeak, (BtrcShimWindow* window, const char* text, bool assertive), (window, text, assertive)) \
	F(bool, btrcShimAccessibilityPushAction, accessibilityPushAction, (BtrcShimWindow* window, unsigned int view, long long key, int action), (window, view, key, action)) \
	F(int, btrcShimAccessibilityPlatformCount, accessibilityPlatformCount, (BtrcShimWindow* window, BtrcShimAccessibleView* view), (window, view)) \
	F(bool, btrcShimAccessibilityPlatformRead, accessibilityPlatformRead, (BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, BtrcShimExposed* out), (window, view, index, out)) \
	F(bool, btrcShimAccessibilityPlatformPerform, accessibilityPlatformPerform, (BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, int action), (window, view, index, action)) \
	F(long long, btrcShimAccessibilityPlatformKeyAt, accessibilityPlatformKeyAt, (BtrcShimWindow* window, BtrcShimAccessibleView* view, double x, double y), (window, view, x, y))

#define BTRC_SHIM_MEMBER(type, function, member, parameters, arguments) type (*member) parameters;
#define BTRC_SHIM_VOID_MEMBER(function, member, parameters, arguments) void (*member) parameters;

typedef struct BtrcShimCoreFamily {
	unsigned int size;
	BTRC_SHIM_CORE(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimCoreFamily;

typedef struct BtrcShimControlsFamily {
	unsigned int size;
	BTRC_SHIM_CONTROLS(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimControlsFamily;

typedef struct BtrcShimSurfaceFamily {
	unsigned int size;
	BTRC_SHIM_SURFACE(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimSurfaceFamily;

typedef struct BtrcShimCanvasFamily {
	unsigned int size;
	BTRC_SHIM_CANVAS(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimCanvasFamily;

typedef struct BtrcShimMaterialFamily {
	unsigned int size;
	BTRC_SHIM_MATERIAL(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimMaterialFamily;

typedef struct BtrcShimSharedFrameFamily {
	unsigned int size;
	BTRC_SHIM_SHARED_FRAME(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimSharedFrameFamily;

typedef struct BtrcShimAccessibilityFamily {
	unsigned int size;
	BTRC_SHIM_ACCESSIBILITY(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimAccessibilityFamily;

typedef struct BtrcShimExternalFamily {
	unsigned int size;
	BTRC_SHIM_EXTERNAL(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimExternalFamily;

typedef struct BtrcShimPortalFamily {
	unsigned int size;
	BTRC_SHIM_PORTAL(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimPortalFamily;

typedef struct BtrcShimHostFamily {
	unsigned int size;
	BTRC_SHIM_HOST(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimHostFamily;

typedef struct BtrcShimToolbarFamily {
	unsigned int size;
	BTRC_SHIM_TOOLBAR(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimToolbarFamily;

typedef struct BtrcShimSplitFamily {
	unsigned int size;
	BTRC_SHIM_SPLIT(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimSplitFamily;

typedef struct BtrcShimTableFamily {
	unsigned int size;
	BTRC_SHIM_TABLE(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimTableFamily;

typedef struct BtrcShimPopoverFamily {
	unsigned int size;
	BTRC_SHIM_POPOVER(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimPopoverFamily;

typedef struct BtrcShimDialogFamily {
	unsigned int size;
	BTRC_SHIM_DIALOG(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimDialogFamily;

typedef struct BtrcShimTabsFamily {
	unsigned int size;
	BTRC_SHIM_TABS(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimTabsFamily;

typedef struct BtrcShimBackdropFamily {
	unsigned int size;
	BTRC_SHIM_BACKDROP(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimBackdropFamily;

typedef struct BtrcShimAccessibilityHooksFamily {
	unsigned int size;
	BTRC_SHIM_ACCESSIBILITY_HOOKS(BTRC_SHIM_MEMBER, BTRC_SHIM_VOID_MEMBER)
} BtrcShimAccessibilityHooksFamily;

/* What the program offers a toolkit module, handed to the module's
 * `connect` before its table is checked and before init: the program's
 * element store (ShimAccessibility.c), so that a module answering the
 * platform's accessibility and input-method requests in its own window
 * procedure reads the elements BTRC handed over, without a store of its
 * own. Such a module points its accessibility family's store members
 * (begin, add, commit, announce, remove, exposedCount, read and the read
 * getters, perform, keyAt) at `store`'s, keeps its own platform name and
 * text input members, and sets the accessibilityHooks family, which the
 * store then calls. Later versions only append members. */
typedef struct BtrcShimHostServices {
	/* sizeof(BtrcShimHostServices) as the program was built. */
	unsigned int size;
	/* The store as an accessibility family whose platform name and text
	 * input members answer "none" and false; null where the program has no
	 * store. */
	const BtrcShimAccessibilityFamily* store;
	BtrcShimAccessibleView* (*accessibleViews)(BtrcShimWindow* window);
	BtrcShimAccessibleView* (*accessibleViewOf)(BtrcShimWindow* window, unsigned int view);
	BtrcShimAccessible* (*accessibleNode)(BtrcShimAccessibleView* view, long long key);
	BtrcShimAccessible* (*accessibleHit)(BtrcShimAccessibleView* view, double x, double y);
	bool (*accessibleTakes)(const BtrcShimAccessible* node, int action);
	void (*accessibilityForget)(BtrcShimWindow* window);
	int (*textBytes)(const char* text, int characters);
	int (*textCharacters)(const char* text, int bytes);
} BtrcShimHostServices;

/* One toolkit. */
typedef struct BtrcShimToolkit {
	/* sizeof(BtrcShimToolkit) as the provider was built. */
	unsigned int size;
	/* BTRC_SHIM_TOOLKIT_ABI. */
	unsigned int abiVersion;
	/* The name a program selects it by: lowercase ASCII letters and digits,
	 * the same as in the module's file name. */
	const char* name;
	/* Whether the toolkit can start in this session (its libraries load, a
	 * display it can use is reachable), without starting it. On false it
	 * writes why into reason, at most reasonSize bytes with the terminator.
	 * Runs before init, on the thread that will call init. */
	bool (*probe)(char* reason, unsigned int reasonSize);
	/* Required. */
	const BtrcShimCoreFamily* core;
	const BtrcShimControlsFamily* controls;
	const BtrcShimSurfaceFamily* surface;
	/* Optional. */
	const BtrcShimCanvasFamily* canvas;
	const BtrcShimMaterialFamily* material;
	const BtrcShimSharedFrameFamily* sharedFrame;
	/* Optional, appended to ABI 1: a table whose size ends before one of
	 * these was built without it, and the family counts as absent. */
	const BtrcShimAccessibilityFamily* accessibility;
	const BtrcShimExternalFamily* external;
	const BtrcShimPortalFamily* portal;
	const BtrcShimHostFamily* host;
	const BtrcShimToolbarFamily* toolbar;
	const BtrcShimSplitFamily* split;
	const BtrcShimTableFamily* table;
	const BtrcShimPopoverFamily* popover;
	const BtrcShimDialogFamily* dialog;
	const BtrcShimTabsFamily* tabs;
	const BtrcShimBackdropFamily* backdrop;
	const BtrcShimAccessibilityHooksFamily* accessibilityHooks;
	/* Called once on a module's table with the program's services, before
	 * the table is checked; may be null. The services outlive the module. */
	void (*connect)(const BtrcShimHostServices* services);
} BtrcShimToolkit;

/* The size of ABI 1's first table, which ended at sharedFrame: the
 * smallest the dispatcher takes. Members past a table's size are absent. */
#define BTRC_SHIM_TOOLKIT_FIRST_SIZE ((unsigned int)offsetof(BtrcShimToolkit, accessibility))

/* What a toolkit module exports. */
typedef const BtrcShimToolkit* (*BtrcShimToolkitEntryFn)(unsigned int abiVersion);

#if defined(_WIN32)
#define BTRC_SHIM_TOOLKIT_EXPORT __declspec(dllexport)
#else
#define BTRC_SHIM_TOOLKIT_EXPORT __attribute__((visibility("default")))
#endif

#endif
