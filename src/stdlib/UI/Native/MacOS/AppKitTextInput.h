#ifndef BTRC_APPKIT_TEXT_INPUT_H
#define BTRC_APPKIT_TEXT_INPUT_H
/* Text input for a view that draws its own text. The input view is a
 * transparent subview that conforms to NSTextInputClient: while active it
 * is the window's first responder, runs key events through the input
 * method (interpretKeyEvents:), and reports committed text, marked
 * (composing) text and editing commands. The program says where the caret
 * is so the input method places its candidate window there.
 *
 * Each report waits here until the program takes it, and sends `action`
 * to `target` on the main thread, as a control does; with no target it is
 * not kept. */
#import <AppKit/AppKit.h>
#include <stdint.h>

NS_ASSUME_NONNULL_BEGIN

typedef NS_ENUM(NSInteger, BtrcTextInputKind) {
	BtrcTextInputNone = 0,
	/* Text to insert, ending any composition. */
	BtrcTextInputInsert = 1,
	/* The composition's text and its selection; empty text ends it. */
	BtrcTextInputMarked = 2,
	/* An editing command; its text is the AppKit selector, as "deleteBackward:". */
	BtrcTextInputCommand = 3
};

@interface BtrcTextInputView : NSView <NSTextInputClient>
@property(nonatomic, assign, nullable) id target;
@property(nonatomic, assign, nullable) SEL action;
+ (instancetype)new;
/* Adds the input view over a host view. */
- (void)attachToView:(NSView *)host;
- (void)detach;
/* Makes the input view the window's first responder, or gives that up. */
- (BOOL)activate;
- (void)deactivate;
- (BOOL)isActive;
/* The caret in host view points from the top left. */
- (void)setCaretX:(double)x y:(double)y width:(double)width height:(double)height;
- (BOOL)takeEvent;
- (NSInteger)eventKind;
- (NSString *)eventText;
- (NSInteger)eventSelectionStart;
- (NSInteger)eventSelectionLength;

/* Drives the NSTextInputClient protocol the way the input method does. */
- (void)sendInsert:(NSString *)text;
- (void)sendMarked:(NSString *)text selectionStart:(NSInteger)start length:(NSInteger)length;
- (void)sendUnmark;
- (void)sendCommand:(NSString *)selector;
/* Runs a key with these characters through interpretKeyEvents:, as keyDown: does. */
- (void)sendKeyCharacters:(NSString *)characters keyCode:(NSInteger)keyCode;
/* The caret rectangle the input method asks for, in screen points. */
- (double)caretScreenX;
- (double)caretScreenY;
- (double)caretScreenHeight;
@end

NS_ASSUME_NONNULL_END

#endif
