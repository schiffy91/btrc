#ifndef BTRC_UI_NATIVE_DRIVER_KEYS_H
#define BTRC_UI_NATIVE_DRIVER_KEYS_H
/* The app driver's key names as physical keys. Each row is one key of a US
 * ANSI keyboard: its USB HID usage on the keyboard page (0x07) and the scan
 * code the same key has in each platform's own namespace, so a key the driver
 * injects carries the AppScanCode a real key press would:
 *
 *   evdev       Linux input event code (KEY_*); XKB keycodes are evdev + 8
 *   atSet1      AT set 1 make code, with 0xE0 or 0xE1 in the high byte for
 *               extended keys, as Win32 reports it
 *   macVirtual  macOS virtual key code (kVK_*), BTRC_DRIVER_KEY_NO_CODE for
 *               keys a Mac keyboard does not have
 *
 * Names are matched without regard to case; see btrcDriverKeyCanonicalName
 * for the aliases. */
#include <stdbool.h>
#include <stddef.h>

#define BTRC_DRIVER_KEY_NO_CODE 0xffffu

typedef struct BtrcDriverKey {
	const char* name;
	unsigned short usage;
	unsigned short evdev;
	unsigned short atSet1;
	unsigned short macVirtual;
} BtrcDriverKey;

static inline bool btrcDriverKeyNameEquals(const char* a, const char* b) {
	if (a == NULL || b == NULL) {
		return false;
	}
	for (; *a != '\0' && *b != '\0'; a++, b++) {
		char ca = *a >= 'A' && *a <= 'Z' ? (char)(*a - 'A' + 'a') : *a;
		char cb = *b >= 'A' && *b <= 'Z' ? (char)(*b - 'A' + 'a') : *b;
		if (ca != cb) {
			return false;
		}
	}
	return *a == '\0' && *b == '\0';
}

static inline const BtrcDriverKey* btrcDriverKeyTable(size_t* outCount) {
	static const BtrcDriverKey table[] = {
		{"a", 0x04u, 30u, 0x1Eu, 0x00u},
		{"b", 0x05u, 48u, 0x30u, 0x0Bu},
		{"c", 0x06u, 46u, 0x2Eu, 0x08u},
		{"d", 0x07u, 32u, 0x20u, 0x02u},
		{"e", 0x08u, 18u, 0x12u, 0x0Eu},
		{"f", 0x09u, 33u, 0x21u, 0x03u},
		{"g", 0x0Au, 34u, 0x22u, 0x05u},
		{"h", 0x0Bu, 35u, 0x23u, 0x04u},
		{"i", 0x0Cu, 23u, 0x17u, 0x22u},
		{"j", 0x0Du, 36u, 0x24u, 0x26u},
		{"k", 0x0Eu, 37u, 0x25u, 0x28u},
		{"l", 0x0Fu, 38u, 0x26u, 0x25u},
		{"m", 0x10u, 50u, 0x32u, 0x2Eu},
		{"n", 0x11u, 49u, 0x31u, 0x2Du},
		{"o", 0x12u, 24u, 0x18u, 0x1Fu},
		{"p", 0x13u, 25u, 0x19u, 0x23u},
		{"q", 0x14u, 16u, 0x10u, 0x0Cu},
		{"r", 0x15u, 19u, 0x13u, 0x0Fu},
		{"s", 0x16u, 31u, 0x1Fu, 0x01u},
		{"t", 0x17u, 20u, 0x14u, 0x11u},
		{"u", 0x18u, 22u, 0x16u, 0x20u},
		{"v", 0x19u, 47u, 0x2Fu, 0x09u},
		{"w", 0x1Au, 17u, 0x11u, 0x0Du},
		{"x", 0x1Bu, 45u, 0x2Du, 0x07u},
		{"y", 0x1Cu, 21u, 0x15u, 0x10u},
		{"z", 0x1Du, 44u, 0x2Cu, 0x06u},
		{"1", 0x1Eu, 2u, 0x02u, 0x12u},
		{"2", 0x1Fu, 3u, 0x03u, 0x13u},
		{"3", 0x20u, 4u, 0x04u, 0x14u},
		{"4", 0x21u, 5u, 0x05u, 0x15u},
		{"5", 0x22u, 6u, 0x06u, 0x17u},
		{"6", 0x23u, 7u, 0x07u, 0x16u},
		{"7", 0x24u, 8u, 0x08u, 0x1Au},
		{"8", 0x25u, 9u, 0x09u, 0x1Cu},
		{"9", 0x26u, 10u, 0x0Au, 0x19u},
		{"0", 0x27u, 11u, 0x0Bu, 0x1Du},
		{"return", 0x28u, 28u, 0x1Cu, 0x24u},
		{"escape", 0x29u, 1u, 0x01u, 0x35u},
		{"backspace", 0x2Au, 14u, 0x0Eu, 0x33u},
		{"tab", 0x2Bu, 15u, 0x0Fu, 0x30u},
		{"space", 0x2Cu, 57u, 0x39u, 0x31u},
		{"minus", 0x2Du, 12u, 0x0Cu, 0x1Bu},
		{"equal", 0x2Eu, 13u, 0x0Du, 0x18u},
		{"left_bracket", 0x2Fu, 26u, 0x1Au, 0x21u},
		{"right_bracket", 0x30u, 27u, 0x1Bu, 0x1Eu},
		{"backslash", 0x31u, 43u, 0x2Bu, 0x2Au},
		{"semicolon", 0x33u, 39u, 0x27u, 0x29u},
		{"quote", 0x34u, 40u, 0x28u, 0x27u},
		{"grave", 0x35u, 41u, 0x29u, 0x32u},
		{"comma", 0x36u, 51u, 0x33u, 0x2Bu},
		{"period", 0x37u, 52u, 0x34u, 0x2Fu},
		{"slash", 0x38u, 53u, 0x35u, 0x2Cu},
		{"capslock", 0x39u, 58u, 0x3Au, 0x39u},
		{"f1", 0x3Au, 59u, 0x3Bu, 0x7Au},
		{"f2", 0x3Bu, 60u, 0x3Cu, 0x78u},
		{"f3", 0x3Cu, 61u, 0x3Du, 0x63u},
		{"f4", 0x3Du, 62u, 0x3Eu, 0x76u},
		{"f5", 0x3Eu, 63u, 0x3Fu, 0x60u},
		{"f6", 0x3Fu, 64u, 0x40u, 0x61u},
		{"f7", 0x40u, 65u, 0x41u, 0x62u},
		{"f8", 0x41u, 66u, 0x42u, 0x64u},
		{"f9", 0x42u, 67u, 0x43u, 0x65u},
		{"f10", 0x43u, 68u, 0x44u, 0x6Du},
		{"f11", 0x44u, 87u, 0x57u, 0x67u},
		{"f12", 0x45u, 88u, 0x58u, 0x6Fu},
		{"printscreen", 0x46u, 99u, 0xE037u, BTRC_DRIVER_KEY_NO_CODE},
		{"scrolllock", 0x47u, 70u, 0x46u, BTRC_DRIVER_KEY_NO_CODE},
		{"pause", 0x48u, 119u, 0xE145u, BTRC_DRIVER_KEY_NO_CODE},
		{"insert", 0x49u, 110u, 0xE052u, 0x72u},
		{"home", 0x4Au, 102u, 0xE047u, 0x73u},
		{"pageup", 0x4Bu, 104u, 0xE049u, 0x74u},
		{"delete", 0x4Cu, 111u, 0xE053u, 0x75u},
		{"end", 0x4Du, 107u, 0xE04Fu, 0x77u},
		{"pagedown", 0x4Eu, 109u, 0xE051u, 0x79u},
		{"right", 0x4Fu, 106u, 0xE04Du, 0x7Cu},
		{"left", 0x50u, 105u, 0xE04Bu, 0x7Bu},
		{"down", 0x51u, 108u, 0xE050u, 0x7Du},
		{"up", 0x52u, 103u, 0xE048u, 0x7Eu},
		{"kp_enter", 0x58u, 96u, 0xE01Cu, 0x4Cu},
		{"menu", 0x65u, 127u, 0xE05Du, 0x6Eu},
		{"leftctrl", 0xE0u, 29u, 0x1Du, 0x3Bu},
		{"leftshift", 0xE1u, 42u, 0x2Au, 0x38u},
		{"leftalt", 0xE2u, 56u, 0x38u, 0x3Au},
		{"leftgui", 0xE3u, 125u, 0xE05Bu, 0x37u},
		{"rightctrl", 0xE4u, 97u, 0xE01Du, 0x3Eu},
		{"rightshift", 0xE5u, 54u, 0x36u, 0x3Cu},
		{"rightalt", 0xE6u, 100u, 0xE038u, 0x3Du},
		{"rightgui", 0xE7u, 126u, 0xE05Cu, 0x36u},
	};
	*outCount = sizeof(table) / sizeof(table[0]);
	return table;
}

/* Maps an alias, or a key's character, to the name its table row uses. */
static inline const char* btrcDriverKeyCanonicalName(const char* name) {
	static const struct {
		const char* alias;
		const char* name;
	} aliases[] = {
		{"enter", "return"},
		{"esc", "escape"},
		{" ", "space"},
		{"del", "delete"},
		{"forwarddelete", "delete"},
		{"ins", "insert"},
		{"arrowleft", "left"},
		{"arrowright", "right"},
		{"arrowup", "up"},
		{"arrowdown", "down"},
		{"page_up", "pageup"},
		{"page_down", "pagedown"},
		{"caps_lock", "capslock"},
		{"scroll_lock", "scrolllock"},
		{"print", "printscreen"},
		{"kpenter", "kp_enter"},
		{"shift", "leftshift"},
		{"ctrl", "leftctrl"},
		{"control", "leftctrl"},
		{"leftcontrol", "leftctrl"},
		{"rightcontrol", "rightctrl"},
		{"alt", "leftalt"},
		{"option", "leftalt"},
		{"leftoption", "leftalt"},
		{"rightoption", "rightalt"},
		{"gui", "leftgui"},
		{"meta", "leftgui"},
		{"super", "leftgui"},
		{"cmd", "leftgui"},
		{"command", "leftgui"},
		{"leftmeta", "leftgui"},
		{"leftcommand", "leftgui"},
		{"rightmeta", "rightgui"},
		{"rightcommand", "rightgui"},
		{"-", "minus"},
		{"=", "equal"},
		{"[", "left_bracket"},
		{"]", "right_bracket"},
		{"\\", "backslash"},
		{";", "semicolon"},
		{"'", "quote"},
		{"apostrophe", "quote"},
		{"`", "grave"},
		{"backquote", "grave"},
		{",", "comma"},
		{".", "period"},
		{"/", "slash"},
	};
	for (size_t i = 0u; i < sizeof(aliases) / sizeof(aliases[0]); i++) {
		if (btrcDriverKeyNameEquals(name, aliases[i].alias)) {
			return aliases[i].name;
		}
	}
	return name;
}

/* The physical key a driver key name names, or NULL for an unknown name. */
static inline const BtrcDriverKey* btrcDriverKeyNamed(const char* name) {
	if (name == NULL || name[0] == '\0') {
		return NULL;
	}
	const char* canonical = btrcDriverKeyCanonicalName(name);
	size_t count = 0u;
	const BtrcDriverKey* table = btrcDriverKeyTable(&count);
	for (size_t i = 0u; i < count; i++) {
		if (btrcDriverKeyNameEquals(canonical, table[i].name)) {
			return &table[i];
		}
	}
	return NULL;
}

/* The physical key for a driver `key` request: its key name, or else a
 * one-character text. */
static inline const BtrcDriverKey* btrcDriverKeyFor(const char* keyName, const char* text) {
	if (keyName != NULL && keyName[0] != '\0') {
		return btrcDriverKeyNamed(keyName);
	}
	if (text != NULL && text[0] != '\0' && text[1] == '\0') {
		return btrcDriverKeyNamed(text);
	}
	return NULL;
}

#endif /* BTRC_UI_NATIVE_DRIVER_KEYS_H */
