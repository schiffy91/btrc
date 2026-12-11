"""Drawn elements reach Chrome's accessibility tree through the ARIA mirror, and text input arrives through a textarea.

The page is a C probe (tests/native/gui/web/aria_probe.c) built with emcc
against src/stdlib/UI/Native/Web/WebAccessibility.c. This test reads the
mirror the way assistive technology does, from outside the page: Chrome's
own accessibility tree over the DevTools protocol (`Accessibility.getFullAXTree`).
It then acts as a screen reader and an input method would: focus, a click,
an arrow key and Space on the mirrored elements, and a composition, a commit
and Backspace through `Input.imeSetComposition`, `Input.insertText` and
`Input.dispatchKeyEvent`. Those are the browser's own input paths, inside the
headless page; nothing reaches the system's input.
"""

import subprocess
from pathlib import Path

from tests.harness.webgpu_browser import WebToolchain, run_script

REPO = Path(__file__).resolve().parents[3]
WEB = REPO / "src/stdlib/UI/Native/Web"
PROBE = REPO / "tests/native/gui/web/aria_probe.c"
CANVAS = '<canvas data-btrc-id="1" width="360" height="240" style="position:absolute;left:0;top:0"></canvas>'
STRICT = ["-std=c11", "-Wall", "-Wextra", "-Werror"]


def value(node, name):
    """A property of an accessibility node, by name, or None. Chrome gives a range's current value as the node's value."""
    if name == "valuenow":
        found = node.get("value", {}).get("value")
        return None if found is None else float(found)
    for item in node.get("properties", []):
        if item["name"] == name:
            return item["value"].get("value")
    return None


class Tree:
    """Chrome's full accessibility tree of the page, by role and name."""

    def __init__(self, devtools):
        self.nodes = devtools.send("Accessibility.getFullAXTree")["nodes"]
        self.by_id = {node["nodeId"]: node for node in self.nodes}

    def find(self, role, name):
        found = [
            node
            for node in self.nodes
            if not node.get("ignored")
            and node.get("role", {}).get("value") == role
            and node.get("name", {}).get("value") == name
        ]
        assert len(found) == 1, (
            role,
            name,
            [(n.get("role"), n.get("name")) for n in self.nodes if not n.get("ignored")],
        )
        return found[0]

    def text(self):
        """Every name and static text in the tree."""
        return [node.get("name", {}).get("value", "") for node in self.nodes if not node.get("ignored")]


def build(directory):
    toolchain = WebToolchain.require()
    command = [
        toolchain.emcc,
        *STRICT,
        f"-I{WEB}",
        str(PROBE),
        str(WEB / "WebAccessibility.c"),
        "-sEXPORTED_RUNTIME_METHODS=UTF8ToString,stringToNewUTF8",
        "-o",
        str(directory / "probe.js"),
    ]
    built = subprocess.run(command, capture_output=True, text=True, timeout=600, check=False)
    assert built.returncode == 0, built.stderr
    return toolchain


def test_drawn_elements_reach_chromes_accessibility_tree_and_text_input_arrives(tmp_path):
    toolchain = build(tmp_path)
    seen = {}

    def drive(devtools, url):
        devtools.open(url)
        # A page opened by navigation is not focused until something focuses
        # it; focus emulation makes DOM.focus fire focus events from the start.
        devtools.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
        devtools.send("Accessibility.enable")
        devtools.send("DOM.enable")
        devtools.wait_for("window.btrcReady === true")
        tree = Tree(devtools)
        group = tree.find("group", "Player")
        play = tree.find("button", "Play")
        volume = tree.find("slider", "Volume")
        mute = tree.find("checkbox", "Mute")
        assert value(play, "focusable") is True
        assert play.get("description", {}).get("value") == "Starts playback"
        assert (value(volume, "valuemin"), value(volume, "valuenow"), value(volume, "valuemax")) == (0, 5, 10)
        assert value(mute, "checked") == "false"
        assert "Ready" in tree.text()
        children = {
            tree.by_id[child]["name"]["value"] for child in group.get("childIds", []) if "name" in tree.by_id[child]
        }
        assert {"Play", "Volume", "Mute"} <= children, children
        seen["roles"] = [node["role"]["value"] for node in (group, play, volume, mute)]

        def element(node):
            return devtools.send("DOM.resolveNode", {"backendNodeId": node["backendDOMNodeId"]})["object"]["objectId"]

        def key(name, code):
            for kind in ("keyDown", "keyUp"):
                devtools.send(
                    "Input.dispatchKeyEvent", {"type": kind, "key": name, "code": name, "windowsVirtualKeyCode": code}
                )

        # What a screen reader does: move focus to an element, activate it,
        # step a slider with the arrow keys, toggle a check box, dismiss a group.
        devtools.send("DOM.focus", {"backendNodeId": play["backendDOMNodeId"]})
        devtools.send(
            "Runtime.callFunctionOn", {"objectId": element(play), "functionDeclaration": "function() { this.click(); }"}
        )
        devtools.send("DOM.focus", {"backendNodeId": volume["backendDOMNodeId"]})
        key("ArrowUp", 38)
        devtools.send("DOM.focus", {"backendNodeId": mute["backendDOMNodeId"]})
        key(" ", 32)
        devtools.wait_for("document.querySelector('[aria-label=Volume]').getAttribute('aria-valuenow') === '6'")
        tree = Tree(devtools)
        assert value(tree.find("slider", "Volume"), "valuenow") == 6
        assert value(tree.find("checkbox", "Mute"), "checked") == "true"
        assert "Status Playing" in tree.text(), tree.text()
        assert "Playing" in tree.text()

        # What an input method does in the hidden textarea.
        area = devtools.send("Runtime.evaluate", {"expression": "document.querySelector('[data-btrc-text-input]')"})[
            "result"
        ]
        devtools.send("DOM.focus", {"objectId": area["objectId"]})
        devtools.send("Input.insertText", {"text": "café"})
        devtools.send("Input.imeSetComposition", {"text": "に", "selectionStart": 1, "selectionEnd": 1})
        devtools.send("Input.insertText", {"text": "日本"})
        key("Backspace", 8)
        key("Enter", 13)
        devtools.wait_for("window.__btrcAria && window.__btrcAria.texts.length === 0")
        devtools.evaluate("window.btrcDone = true")

    report = run_script(toolchain, tmp_path, "probe.js", body=CANVAS, timeout=120, devtools=drive)
    assert report.error is None, (report.error, report.output)
    assert report.status == 0, report.output
    assert seen["roles"] == ["group", "button", "slider", "checkbox"]
    assert report.line("exposed") == "5"
    assert report.line("text input") == "active"
    state = report.line("STATE")
    assert "presses=1 " in state and "volume=6 " in state and "muted=1 " in state, state
    heard = report.line("HEARD").split(" | ")
    assert (
        "action 4 on 2" in heard and "action 1 on 2" in heard and "action 2 on 3" in heard and "action 1 on 4" in heard
    ), heard
    text = [line for line in heard if not line.startswith("action ")]
    assert text == [
        "insert café",
        "compose に 3 0",
        "compose 日本 6 0",
        "compose  0 0",
        "insert 日本",
        "command deleteBackward:",
        "command insertNewline:",
    ], text
