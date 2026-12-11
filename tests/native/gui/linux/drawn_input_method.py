"""Run an input method in another process against a drawn text field over text-input-v3.

Runs inside a private session (.github/ci/headless-session.sh --wayland),
whose labwc relays between zwp_input_method_v2 and zwp_text_input_v3. The
input method is tests/native/gui/linux/WaylandInputMethod.c; the program is
tests/native/gui/TextInputLive.btrc in `method` mode. Exits 77 when the
compositor has no input method manager.
"""

import subprocess
import sys


def main(program, method, *extra):
    with subprocess.Popen([method], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as im:
        ready = im.stdout.readline().strip()
        if ready == "IM unavailable":
            im.wait(timeout=10)
            print("the compositor has no input method manager")
            return 77
        assert ready == "IM ready", ready
        app = subprocess.Popen([program, "method", *extra], stdout=subprocess.PIPE, text=True)
        # The method composes once the field takes text, then commits after this line.
        im.stdin.write("\n")
        im.stdin.flush()
        output, _ = app.communicate(timeout=40)
        im.wait(timeout=10)
        print(output, end="")
        assert app.returncode == 0, output
        assert im.returncode == 0, im.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
