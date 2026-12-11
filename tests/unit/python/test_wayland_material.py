"""The blur requests behind a Wayland window's materials, read off the wire.

No compositor this suite can start as its own process offers a blur protocol
(labwc offers neither), so the requests are checked as a compositor would
receive them: the probe speaks to one end of a socket pair and this test
decodes every message on the other.
"""

import os
import socket
import struct
import subprocess
import sys

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT
from tests.unit.python.test_first_party_wayland_window import CLIENT_SOURCES, NATIVE, PROVIDER

# Object ids in the order the probe makes them.
COMPOSITOR, SURFACE, MANAGER, REGION, EFFECT = 3, 4, 5, 6, 7
BAR = 30


def frames(probe, protocol):
    parent, child = socket.socketpair()
    with parent, child:
        subprocess.run(
            [probe, str(protocol)],
            env={**os.environ, "WAYLAND_SOCKET": str(child.fileno())},
            pass_fds=(child.fileno(),),
            check=True,
            timeout=3,
        )
        child.close()
        sent = []
        with parent.makefile("rb") as peer:
            while header := peer.read(8):
                target, word = struct.unpack("=II", header)
                sent.append((target, word & 0xFFFF, peer.read((word >> 16) - 8)))
        return sent


def region():
    return [
        (COMPOSITOR, 1, struct.pack("=I", REGION)),  # wl_compositor.create_region
        (REGION, 1, struct.pack("=iiii", 10, 20 + BAR, 100, 1)),  # wl_region.add, below the title bar
        (REGION, 1, struct.pack("=iiii", 0, 21 + BAR, 120, 40)),
    ]


@pytest.mark.skipif(sys.platform != "linux", reason="the native Wayland client requires Linux")
def test_blur_requests_follow_the_protocol_the_compositor_offers(tmp_path):
    probe = tmp_path / "blur-protocol"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-pedantic",
            "-pthread",
            f"-I{PROVIDER}",
            NATIVE / "WaylandBlurProtocol.c",
            *CLIENT_SOURCES,
            "-lm",
            "-o",
            probe,
        ],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    # A compositor with neither protocol hears nothing.
    assert frames(probe, 0) == []
    commit = (SURFACE, 6, b"")
    assert frames(probe, 2) == [
        *region(),
        (MANAGER, 1, struct.pack("=II", EFFECT, SURFACE)),  # get_background_effect
        (EFFECT, 1, struct.pack("=I", REGION)),  # set_blur_region
        (REGION, 0, b""),  # wl_region.destroy
        commit,
        # The same region is not sent twice; none removes the effect.
        (EFFECT, 0, b""),  # ext_background_effect_surface_v1.destroy
        commit,
    ]
    assert frames(probe, 1) == [
        *region(),
        (MANAGER, 0, struct.pack("=II", EFFECT, SURFACE)),  # org_kde_kwin_blur_manager.create
        (EFFECT, 1, struct.pack("=I", REGION)),  # org_kde_kwin_blur.set_region
        (EFFECT, 0, b""),  # org_kde_kwin_blur.commit
        (REGION, 0, b""),
        commit,
        (MANAGER, 1, struct.pack("=I", SURFACE)),  # unset: KWin keeps a released blur otherwise
        (EFFECT, 2, b""),  # org_kde_kwin_blur.release
        commit,
    ]
