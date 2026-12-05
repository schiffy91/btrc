#include "Win32ShimPrivate.h"
#include <hidsdi.h>
#include <hidpi.h>
#include <stddef.h>
#include <stdint.h>

/* The digitizer/contact usages in Windows Precision Touchpad Collection.
 * A hybrid device starts a scan with its total count and continues the same
 * scan in later HID reports whose count is zero. */
enum { DIGITIZER = 0x0d, PAD = 0x05, FINGER = 0x22, TIP = 0x42, CONTACT_ID = 0x51,
       CONTACT_COUNT = 0x54, SCAN_TIME = 0x56, DESKTOP = 1, AXIS_X = 0x30, AXIS_Y = 0x31 };
typedef struct {
    USHORT link;
    HIDP_VALUE_CAPS x, y;
} FingerCollection;

typedef struct {
    ULONG id;
    bool down;
    double x, y;
} PadContact;

typedef struct BtrcWinPad {
    struct BtrcWinPad *next;
    HANDLE device;
    unsigned serial;
    PHIDP_PREPARSED_DATA descriptor;
    FingerCollection *fingers;
    int fingerCount;
    USAGE *buttons;
    ULONG buttonCapacity;
    PadContact *pending, *previous;
    unsigned wanted, received, previousCount;
    ULONG scan;
    double width, height;
    bool delivered;
} BtrcWinPad;

typedef BOOL (WINAPI *RegisterPad)(HWND, BOOL);
typedef BOOL (WINAPI *PadFrame)(UINT32, UINT32 *, POINTER_TOUCH_INFO *);
static RegisterPad registerPad;
static PadFrame padFrame;
static bool rawRegistered;
static unsigned nextDevice = 1;

static FARPROC userFunction(HMODULE user, const char *name, WORD ordinal) {
    FARPROC function = GetProcAddress(user, name);
    return function ? function : GetProcAddress(user, MAKEINTRESOURCEA(ordinal));
}

void btrcWinTouchInit(void) {
    HMODULE user = GetModuleHandleW(L"user32.dll");
    FARPROC registration = userFunction(user, "RegisterTouchpadCapableWindow", 2689);
    FARPROC frame = userFunction(user, "GetPointerFrameTouchpadInfo", 2693);
    memcpy(&registerPad, &registration, sizeof registerPad);
    memcpy(&padFrame, &frame, sizeof padFrame);
    RAWINPUTDEVICE digitizer = {DIGITIZER, PAD, RIDEV_DEVNOTIFY, NULL};
    rawRegistered = RegisterRawInputDevices(&digitizer, 1, sizeof digitizer) != FALSE;
}

void btrcWinTouchAttach(BtrcShimWindow *window) {
    /* Touchscreen WM_POINTER is enabled by default. RegisterTouchWindow would
     * switch it to the legacy WM_TOUCH protocol. */
    if (registerPad && padFrame) registerPad(window->handle, TRUE);
}

int btrcShimTouchCapability(void) {
    return BTRC_SHIM_TOUCH_SUPPORTS_DIRECT | ((rawRegistered || (registerPad && padFrame)) ? BTRC_SHIM_TOUCH_SUPPORTS_INDIRECT : 0);
}
const char *btrcShimTouchLimitation(void) {
    return rawRegistered || (registerPad && padFrame) ? "" : "Neither precision touchpad pointer frames nor digitizer raw input is available";
}

static double dimension(const HIDP_VALUE_CAPS *axis) {
    double size = (double)axis->PhysicalMax - axis->PhysicalMin;
    unsigned unit = axis->Units & 0xffu;
    if (size <= 0 || (unit != 0x11 && unit != 0x13)) return (double)axis->LogicalMax - axis->LogicalMin;
    int exponent = (int)(axis->UnitsExp & 15u);
    if (exponent >= 8) exponent -= 16;
    while (exponent < 0) { size /= 10; exponent++; }
    while (exponent > 0) { size *= 10; exponent--; }
    return size * (unit == 0x13 ? 96.0 : 96.0 / 2.54);
}

static void freePad(BtrcWinPad *pad) {
    free(pad->pending); free(pad->previous); free(pad->descriptor);
    free(pad->buttons); free(pad->fingers); free(pad);
}

static BtrcWinPad *openPad(HANDLE device) {
    UINT size = 0;
    if (GetRawInputDeviceInfoW(device, RIDI_PREPARSEDDATA, NULL, &size) == (UINT)-1 || !size) return NULL;
    BtrcWinPad *p = calloc(1, sizeof *p);
    if (!p) return NULL;
    p->descriptor = malloc(size);
    HIDP_CAPS caps;
    if (!p->descriptor || GetRawInputDeviceInfoW(device, RIDI_PREPARSEDDATA, p->descriptor, &size) == (UINT)-1 ||
        HidP_GetCaps(p->descriptor, &caps) != HIDP_STATUS_SUCCESS || caps.UsagePage != DIGITIZER || caps.Usage != PAD) goto failed;
    ULONG links = caps.NumberLinkCollectionNodes;
    HIDP_LINK_COLLECTION_NODE *nodes = calloc(links, sizeof *nodes);
    p->fingers = calloc(links, sizeof *p->fingers);
    if (!nodes || !p->fingers || HidP_GetLinkCollectionNodes(nodes, &links, p->descriptor) != HIDP_STATUS_SUCCESS) {
        free(nodes); goto failed;
    }
    for (ULONG i = 1; i < links; i++) {
        if (nodes[i].LinkUsagePage != DIGITIZER || nodes[i].LinkUsage != FINGER || nodes[i].IsAlias) continue;
        FingerCollection *f = &p->fingers[p->fingerCount];
        f->link = (USHORT)i;
        USHORT nx = 1, ny = 1;
        if (HidP_GetSpecificValueCaps(HidP_Input, DESKTOP, f->link, AXIS_X, &f->x, &nx, p->descriptor) != HIDP_STATUS_SUCCESS ||
            HidP_GetSpecificValueCaps(HidP_Input, DESKTOP, f->link, AXIS_Y, &f->y, &ny, p->descriptor) != HIDP_STATUS_SUCCESS ||
            f->x.LogicalMax <= f->x.LogicalMin || f->y.LogicalMax <= f->y.LogicalMin) continue;
        p->fingerCount++;
    }
    free(nodes);
    p->buttonCapacity = HidP_MaxUsageListLength(HidP_Input, DIGITIZER, p->descriptor);
    p->buttons = calloc(p->buttonCapacity, sizeof *p->buttons);
    if (!p->fingerCount || !p->buttons || !p->buttonCapacity) goto failed;
    p->device = device; p->serial = nextDevice++;
    p->width = dimension(&p->fingers[0].x); p->height = dimension(&p->fingers[0].y);
    return p;
failed:
    freePad(p); return NULL;
}

static const PadContact *findContact(const PadContact *contacts, unsigned count, ULONG id) {
    for (unsigned i = 0; i < count; i++) if (contacts[i].id == id) return &contacts[i];
    return NULL;
}

static void emitPad(BtrcShimWindow *window, BtrcWinPad *pad, bool cancel) {
    unsigned n = cancel ? 0 : pad->received;
    unsigned missing = 0;
    for (unsigned i = 0; i < pad->previousCount; i++)
        if (pad->previous[i].down && !findContact(pad->pending,n,pad->previous[i].id)) missing++;
    unsigned remaining = n + missing;
    BtrcShimEvent *events = calloc(remaining, sizeof *events);
    if (remaining && !events) return;
    unsigned used = 0;
    double now = btrcShimTicksNS() / 1.0e9;
    for (unsigned i = 0; i < n + pad->previousCount; i++) {
        bool departed = i >= n;
        const PadContact *c = departed ? &pad->previous[i-n] : &pad->pending[i];
        if (departed && (!c->down || findContact(pad->pending,n,c->id))) continue;
        const PadContact *old = findContact(pad->previous,pad->previousCount,c->id);
        unsigned phase = cancel ? BTRC_SHIM_TOUCH_CANCELLED : (departed || !c->down) ? BTRC_SHIM_TOUCH_ENDED :
            !old || !old->down ? BTRC_SHIM_TOUCH_BEGAN : (old->x == c->x && old->y == c->y) ? BTRC_SHIM_TOUCH_STATIONARY : BTRC_SHIM_TOUCH_MOVED;
        BtrcShimEvent event = {.type = BTRC_SHIM_EVENT_TOUCH, .window = window->id, .modifiers = btrcShimModState(),
            .touchKind = BTRC_SHIM_TOUCH_INDIRECT, .touchPhase = phase,
            .touchId = (long long)(((uint64_t)pad->serial << 32) | c->id),
            .touchX = c->x, .touchY = c->y, .touchWidth = pad->width, .touchHeight = pad->height,
            .touchTime = now, .touchRemaining = --remaining};
        events[used++] = event;
    }
    btrcWinPushTouchFrame(events, used);
    free(events);
    if (used) pad->delivered = true;
    free(pad->previous); pad->previous = pad->pending; pad->pending = NULL;
    pad->previousCount = n;
    pad->wanted = pad->received = 0;
}

static double normalize(ULONG raw, const HIDP_VALUE_CAPS *axis) {
    double value = raw;
    if (axis->LogicalMin < 0 && axis->BitSize && axis->BitSize <= 32 && ((uint64_t)raw & ((uint64_t)1 << (axis->BitSize-1))))
        value -= (double)((uint64_t)1 << axis->BitSize);
    return (value - axis->LogicalMin) / ((double)axis->LogicalMax - axis->LogicalMin);
}

static void readReport(BtrcShimWindow *window, BtrcWinPad *p, char *report, ULONG length) {
    ULONG count = 0, scan = 0;
    if (HidP_GetUsageValue(HidP_Input,DIGITIZER,0,CONTACT_COUNT,&count,p->descriptor,report,length) != HIDP_STATUS_SUCCESS) return;
    HidP_GetUsageValue(HidP_Input,DIGITIZER,0,SCAN_TIME,&scan,p->descriptor,report,length);
    if (count) {
        /* Contact Count is one byte in a Windows Precision Touchpad report. */
        if (count > 255) return;
        free(p->pending); p->pending = calloc(count, sizeof *p->pending);
        p->received = 0; p->wanted = p->pending ? count : 0; p->scan = scan;
    } else if (scan != p->scan) {
        p->wanted = p->received = 0;
    }
    if (!p->wanted) return;
    for (int i = 0; i < p->fingerCount && p->received < p->wanted; i++) {
        FingerCollection *f = &p->fingers[i];
        ULONG id=0, x=0, y=0, buttons=p->buttonCapacity;
        if (HidP_GetUsageValue(HidP_Input,DIGITIZER,f->link,CONTACT_ID,&id,p->descriptor,report,length) != HIDP_STATUS_SUCCESS ||
            HidP_GetUsageValue(HidP_Input,DESKTOP,f->link,AXIS_X,&x,p->descriptor,report,length) != HIDP_STATUS_SUCCESS ||
            HidP_GetUsageValue(HidP_Input,DESKTOP,f->link,AXIS_Y,&y,p->descriptor,report,length) != HIDP_STATUS_SUCCESS ||
            HidP_GetUsages(HidP_Input,DIGITIZER,f->link,p->buttons,&buttons,p->descriptor,report,length) != HIDP_STATUS_SUCCESS) continue;
        bool down = false;
        for (ULONG j = 0; j < buttons; j++) if (p->buttons[j] == TIP) down = true;
        p->pending[p->received++] = (PadContact){id,down,normalize(x,&f->x),normalize(y,&f->y)};
    }
    if (p->received == p->wanted) emitPad(window,p,false);
}

static void rawInput(BtrcShimWindow *window, HRAWINPUT input) {
    UINT size = 0;
    if (GetRawInputData(input,RID_INPUT,NULL,&size,sizeof(RAWINPUTHEADER)) != 0 || size < offsetof(RAWINPUT,data.hid.bRawData)) return;
    RAWINPUT *raw = malloc(size);
    if (!raw) return;
    UINT capacity = size;
    UINT bytes = GetRawInputData(input,RID_INPUT,raw,&size,sizeof(RAWINPUTHEADER));
    if (bytes > capacity || bytes < offsetof(RAWINPUT,data.hid.bRawData) || raw->header.dwType != RIM_TYPEHID) goto done;
    RAWHID *hid = &raw->data.hid;
    if (!hid->dwSizeHid || (uint64_t)hid->dwSizeHid * hid->dwCount > bytes - offsetof(RAWINPUT,data.hid.bRawData)) goto done;
    BtrcWinPad *p = window->pads;
    while (p && p->device != raw->header.hDevice) p = p->next;
    if (!p) {
        p = openPad(raw->header.hDevice);
        if (!p) goto done;
        p->next = window->pads; window->pads = p;
    }
    /* A pointer-delivered gesture that started before the HID collection was
     * seen keeps that source until its last contact lifts. */
    if (!window->pointerPadActive) {
        for (ULONG i = 0; i < hid->dwCount; i++) readReport(window,p,(char *)hid->bRawData+(size_t)i*hid->dwSizeHid,hid->dwSizeHid);
    }
done:
    free(raw);
}

void btrcWinTouchReset(BtrcShimWindow *window) {
    while (window->pads) {
        BtrcWinPad *p = window->pads;
        window->pads = p->next; freePad(p);
    }
    window->pointerPadActive = false;
    window->hasLastPointerFrame = false;
    window->lastPointerDevice = NULL;
}

static void pointerFrame(BtrcShimWindow *window, UINT32 id) {
    POINTER_INFO info;
    memset(&info, 0, sizeof info);
    if (!GetPointerInfo(id,&info) || (info.pointerType != PT_TOUCH && info.pointerType != PT_TOUCHPAD)) return;
    bool pad = info.pointerType == PT_TOUCHPAD;
    if (pad && !window->pointerPadActive) {
        for (BtrcWinPad *device = window->pads; device; device = device->next) if (device->delivered) return;
    }
    if (window->hasLastPointerFrame && window->lastPointerDevice == info.sourceDevice && window->lastPointerFrame == info.frameId) return;
    UINT32 count = 0;
    SetLastError(0);
    BOOL ok = pad ? padFrame && padFrame(id,&count,NULL) : GetPointerFrameTouchInfo(id,&count,NULL);
    if ((!ok && GetLastError() != ERROR_INSUFFICIENT_BUFFER) || !count) return;
    POINTER_TOUCH_INFO *contacts = calloc(count,sizeof *contacts);
    if (!contacts) return;
    UINT32 capacity = count;
    ok = pad ? padFrame(id,&count,contacts) : GetPointerFrameTouchInfo(id,&count,contacts);
    RECT device = {0}, display;
    if (!ok || count > capacity || (pad && (!GetPointerDeviceRects(info.sourceDevice,&device,&display) || device.right <= device.left || device.bottom <= device.top))) {
        free(contacts); return;
    }
    BtrcShimEvent *events = calloc(count, sizeof *events);
    if (!events) { free(contacts); return; }
    ULONGLONG now = GetTickCount64();
    window->hasLastPointerFrame = true;
    window->lastPointerDevice = info.sourceDevice; window->lastPointerFrame = info.frameId;
    unsigned active = 0;
    double scale = btrcWinScale(window->handle);
    for (UINT32 i = 0; i < count; i++) {
        POINTER_INFO *p = &contacts[i].pointerInfo;
        unsigned phase = (p->pointerFlags & POINTER_FLAG_CANCELED) ? BTRC_SHIM_TOUCH_CANCELLED :
            (p->pointerFlags & POINTER_FLAG_UP) ? BTRC_SHIM_TOUCH_ENDED : (p->pointerFlags & POINTER_FLAG_DOWN) ? BTRC_SHIM_TOUCH_BEGAN : BTRC_SHIM_TOUCH_MOVED;
        if (phase != BTRC_SHIM_TOUCH_CANCELLED && phase != BTRC_SHIM_TOUCH_ENDED) active++;
        POINT location = p->ptPixelLocation;
        ScreenToClient(window->handle,&location);
        BtrcShimEvent event = {.type = BTRC_SHIM_EVENT_TOUCH, .window = window->id, .modifiers = btrcShimModState(),
            .touchKind = pad ? BTRC_SHIM_TOUCH_INDIRECT : BTRC_SHIM_TOUCH_DIRECT, .touchPhase = phase,
            .touchId = p->pointerId, .x = (float)(location.x/scale), .y = (float)(location.y/scale),
            .touchWidth = window->width, .touchHeight = window->height, .touchTime = (now - (DWORD)((DWORD)now - p->dwTime))/1000.0, .touchRemaining = count-i-1};
        if (pad) {
            event.touchX = ((double)p->ptHimetricLocation.x-device.left)/(device.right-device.left);
            event.touchY = ((double)p->ptHimetricLocation.y-device.top)/(device.bottom-device.top);
            event.touchWidth = (device.right-device.left) * (96.0/2540.0);
            event.touchHeight = (device.bottom-device.top) * (96.0/2540.0);
        }
        events[i] = event;
    }
    btrcWinPushTouchFrame(events, count);
    free(events);
    if (pad) window->pointerPadActive = active != 0;
    free(contacts);
}

void btrcWinObserveTouch(BtrcShimWindow *window, UINT message, WPARAM w, LPARAM l) {
    if (message == WM_INPUT) rawInput(window,(HRAWINPUT)l);
    else if (message == WM_POINTERDOWN || message == WM_POINTERUPDATE || message == WM_POINTERUP) pointerFrame(window,GET_POINTERID_WPARAM(w));
    else if (message == WM_INPUT_DEVICE_CHANGE && w == GIDC_REMOVAL) {
        for (BtrcWinPad **at = &window->pads; *at; at = &(*at)->next) {
            BtrcWinPad *p = *at;
            if (p->device == (HANDLE)l) {
                emitPad(window,p,true); *at = p->next; freePad(p); break;
            }
        }
    }
}
