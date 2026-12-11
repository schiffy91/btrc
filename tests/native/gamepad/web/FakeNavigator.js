// A stand-in for the browser's Gamepad API under Node, for WebGamepadHarness.c.
// The harness fills globalThis.fakePads; navigator.getGamepads() returns it.
globalThis.fakePads = [];
globalThis.fakeRumble = [];
Object.defineProperty(globalThis, "navigator", {
    value: { getGamepads: function () { return globalThis.fakePads; } },
    configurable: true,
    writable: true
});
globalThis.fakePad = function (id, mapping, buttons, motors) {
    var pad = { id: id, mapping: mapping, connected: true, buttons: [], axes: [0, 0, 0, 0] };
    for (var index = 0; index < buttons; index++) pad.buttons.push({ pressed: false, value: 0 });
    if (motors) {
        pad.vibrationActuator = {
            playEffect: function (kind, effect) {
                globalThis.fakeRumble.push([kind, effect.duration, effect.strongMagnitude, effect.weakMagnitude]);
                return Promise.resolve("complete");
            },
            reset: function () { globalThis.fakeRumble.push(["reset", 0, 0, 0]); }
        };
    }
    return pad;
};
// The steps of WebGamepadHarness.c, by number.
globalThis.fakeStep = function (step) {
    var pads = globalThis.fakePads;
    if (step === 1) {
        pads[0] = fakePad("Xbox 360 Controller (STANDARD GAMEPAD Vendor: 045e Product: 028e)", "standard", 17, true);
    } else if (step === 2) {
        pads[0].buttons[0] = { pressed: true, value: 1 };
        pads[0].buttons[10] = { pressed: true, value: 1 };
        pads[0].buttons[12] = { pressed: true, value: 1 };
        pads[0].buttons[16] = { pressed: true, value: 1 };
        pads[0].buttons[6] = { pressed: true, value: 0.3 };
        pads[0].buttons[7] = { pressed: true, value: 0.8 };
        pads[0].axes = [0.25, -1, -0.5, 1];
    } else if (step === 3) {
        pads[1] = fakePad("054c-0ce6-DualSense Wireless Controller", "standard", 18, false);
        pads[1].buttons[17] = { pressed: true, value: 1 };
        pads[2] = fakePad("Unknown Pad", "", 12, false);
        pads[3] = null;
    } else if (step === 4) {
        pads[0] = null;
        pads[1] = fakePad("045e-0b13-Xbox Wireless Controller", "standard", 17, true);
    } else if (step === 5) {
        pads[1].connected = false;
    }
};
// What the actuator was last asked to do: 1 for the 200 ms dual-rumble of the harness, 2 for a reset, 0 otherwise.
globalThis.fakeLastRumble = function () {
    var last = globalThis.fakeRumble[globalThis.fakeRumble.length - 1];
    if (!last) return 0;
    if (last[0] === "reset") return 2;
    return last[0] === "dual-rumble" && last[1] === 200 && Math.abs(last[2] - 0.5) < 1e-6 && last[3] === 1 ? 1 : 0;
};
