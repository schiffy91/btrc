#ifndef BTRC_WINUI_CONTROLS_H
#define BTRC_WINUI_CONTROLS_H
/* The WinUI toolkit's controls family (WinUIControls.c): the members of
 * ../../Shim/ShimToolkit.h's BTRC_SHIM_CONTROLS that are XAML elements. Each
 * has the contract of the btrcShim function of the same member, and the
 * ones that apply to every control pass a control of the Win32 window
 * system's own (a canvas, a shared frame) to its Win32 function. */
#include "../../Shim/ShimControls.h"

void btrcXamlControlSetEnabled(BtrcShimControl* control, bool enabled);
void btrcXamlControlSetToolTip(BtrcShimControl* control, const char* text);
void btrcXamlControlSetAccessibilityLabel(BtrcShimControl* control, const char* label);
void btrcXamlControlFocus(BtrcShimControl* control);
void btrcXamlControlSetFont(BtrcShimControl* control, double size, bool bold);
int btrcXamlControlNaturalWidth(BtrcShimControl* control);
int btrcXamlControlNaturalHeight(BtrcShimControl* control);
int btrcXamlControlNaturalHeightFor(BtrcShimControl* control, int width);
BtrcShimControl* btrcXamlButtonCreate(unsigned int id, const char* title);
void btrcXamlButtonSetTitle(BtrcShimControl* button, const char* title);
void btrcXamlButtonSetCentered(BtrcShimControl* button, bool centered);
void btrcXamlButtonBeginSymbol(BtrcShimControl* button, double size);
void btrcXamlButtonSymbolLine(BtrcShimControl* button, double x0, double y0, double x1, double y1, double width);
void btrcXamlButtonSymbolTriangle(BtrcShimControl* button, double x0, double y0, double x1, double y1, double x2, double y2);
void btrcXamlButtonSymbolRectangle(BtrcShimControl* button, double x, double y, double width, double height, double radius, double stroke);
void btrcXamlButtonSymbolCircle(BtrcShimControl* button, double centerX, double centerY, double radius, double stroke);
void btrcXamlButtonSetBordered(BtrcShimControl* button, bool bordered);
void btrcXamlButtonSetSelected(BtrcShimControl* button, bool selected);
void btrcXamlButtonSetTransparent(BtrcShimControl* button, bool transparent);
void btrcXamlButtonSetRole(BtrcShimControl* button, int role);
BtrcShimControl* btrcXamlLabelCreate(unsigned int id, const char* text);
void btrcXamlLabelSetText(BtrcShimControl* label, const char* text);
void btrcXamlLabelSetSecondary(BtrcShimControl* label, bool secondary);
void btrcXamlLabelSetAlignment(BtrcShimControl* label, int alignment);
void btrcXamlLabelSetCentered(BtrcShimControl* label, bool centered);
void btrcXamlLabelSetWrapping(BtrcShimControl* label, bool wrapping);
void btrcXamlLabelSetMonospacedDigits(BtrcShimControl* label, bool enabled);
void btrcXamlLabelSetColor(BtrcShimControl* label, bool custom, int red, int green, int blue, int alpha);
BtrcShimControl* btrcXamlSpinnerCreate(unsigned int id);
void btrcXamlSpinnerSetRunning(BtrcShimControl* spinner, bool running);
void btrcXamlSpinnerSetColor(BtrcShimControl* spinner, bool custom, int red, int green, int blue, int alpha);
BtrcShimControl* btrcXamlLevelCreate(unsigned int id, double warning, double critical);
void btrcXamlLevelSetValue(BtrcShimControl* level, double value);
BtrcShimControl* btrcXamlSliderCreate(unsigned int id);
void btrcXamlSliderSet(BtrcShimControl* slider, double minimum, double maximum, double step, double value);
void btrcXamlSliderSetAccentColor(BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha);
void btrcXamlSliderSetTrackColor(BtrcShimControl* slider, bool custom, int red, int green, int blue, int alpha);
BtrcShimControl* btrcXamlSelectCreate(unsigned int id);
void btrcXamlSelectClear(BtrcShimControl* select);
void btrcXamlSelectAppend(BtrcShimControl* select, const char* title, bool enabled);
void btrcXamlSelectShow(BtrcShimControl* select, int selected, const char* shown, bool available);
void btrcXamlSelectDismiss(BtrcShimControl* select);
int btrcXamlSelectNaturalWidth(BtrcShimControl* select);
BtrcShimControl* btrcXamlTextCreate(unsigned int id, const char* text, const char* placeholder);
void btrcXamlTextSet(BtrcShimControl* field, const char* text);
void btrcXamlTextSetPlaceholder(BtrcShimControl* field, const char* placeholder);
void btrcXamlTextSetAlignment(BtrcShimControl* field, int alignment);
void btrcXamlTextSetBorderless(BtrcShimControl* field, bool borderless);
BtrcShimControl* btrcXamlPictureCreate(unsigned int id);
void btrcXamlPictureSet(BtrcShimControl* picture, const unsigned char* pixels, int width, int height);
BtrcShimControl* btrcXamlFillCreate(unsigned int id);
void btrcXamlFillSet(BtrcShimControl* fill, int red, int green, int blue, int alpha, double radius);
void btrcXamlFillSetBorder(BtrcShimControl* fill, int red, int green, int blue, int alpha, double width);
BtrcShimControl* btrcXamlScrollbarCreate(unsigned int id, bool vertical);
void btrcXamlScrollbarSet(BtrcShimControl* bar, double offset, double viewport, double content);
#endif
