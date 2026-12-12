"""Rejected frame packets must release every fd installed by recvmsg, and their release points."""

import ctypes
import fcntl
import os
import socket
import struct
import subprocess
import sys
from array import array
from pathlib import Path

import pytest

from tests.harness.toolchains import C_COMPILE_TIMEOUT


def descriptors():
    """This process's open descriptors, the render node a receiver opens for syncobjs included."""
    return os.listdir("/proc/self/fd")


def load_receiver(tmp_path):
    source = Path(__file__).resolve().parents[3] / "src/stdlib/UI/Native/Linux/DmaBufReceiver.c"
    so = tmp_path / "receiver.so"
    subprocess.run(
        ["cc", "-std=c11", "-pedantic-errors", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", source, "-o", so],
        check=True,
        timeout=C_COMPILE_TIMEOUT,
    )
    receiver = ctypes.CDLL(str(so))
    receiver.btrcDmaBufListen.argtypes = [ctypes.c_int]
    receiver.btrcDmaBufListen.restype = ctypes.c_void_p
    receiver.btrcDmaBufAddress.argtypes = [ctypes.c_void_p]
    receiver.btrcDmaBufAddress.restype = ctypes.c_char_p
    receiver.btrcDmaBufReceive.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    receiver.btrcDmaBufReceive.restype = ctypes.c_bool
    receiver.btrcDmaBufDisconnect.argtypes = [ctypes.c_void_p]
    receiver.btrcDmaBufDisconnect.restype = None
    return receiver


# A header for a 16 by 16 XRGB8888 image in one linear plane.
HEADER = struct.pack("<4sIIIQII8I", b"BTF1", 16, 16, 0x34325258, 0, 1, 0, 64, *([0] * 7))


def extension(sync=0, acquire=0, release=None, encoding=0, value_range=0, reserved=0):
    """BTF2's 24 bytes, or BTF3's 32 with a release point."""
    packed = struct.pack("<IIIIQ", encoding, value_range, sync, reserved, acquire)
    return packed if release is None else packed + struct.pack("<Q", release)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux DMA-BUF socket")
def test_discard_malformed_dma_bufs_without_leaking_fds(tmp_path):
    receiver = load_receiver(tmp_path)
    endpoint = receiver.btrcDmaBufListen(os.getpid())
    assert endpoint
    try:
        address = receiver.btrcDmaBufAddress(endpoint)
        header = HEADER
        second = b"BTF2" + header[4:]
        third = b"BTF3" + header[4:]
        synced = second + extension(sync=1, acquire=1)
        released = third + extension(sync=2, release=2)
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender, (tmp_path / "regular").open("w+b") as file:
            file.truncate(4096)
            initial = len(descriptors())
            for payload, count in [
                (header, 1),
                (header, 0),
                (header, 2),
                (header, 30),
                (header[:-1], 1),
                (header + b"!", 1),
                # A BTF2 header without its extension, or with values it does not define.
                (second, 1),
                (second + extension(encoding=7), 1),
                (second + extension(value_range=2), 1),
                (second + extension(reserved=9), 1),
                # An acquire point without its syncobj, and a syncobj that is not one.
                (synced, 1),
                (synced, 2),
                (synced, 5),
                # BTF2 has no release point; BTF3 is BTF2 with one, and nothing else.
                (second + extension(sync=2), 2),
                (third + extension(), 1),
                (third + extension(sync=4, release=0), 1),
                (third + extension(sync=2, release=0), 2),
                (third + extension(release=3), 1),
                (released, 1),
                (released, 3),
                (released, 2),
                (synced + struct.pack("<Q", 0), 2),
            ]:
                rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", [file.fileno()] * count))] if count else []
                sender.sendmsg([payload], rights, 0, address)
                frame = ctypes.create_string_buffer(256)
                assert not receiver.btrcDmaBufReceive(endpoint, frame)
                assert len(descriptors()) == initial
    finally:
        receiver.btrcDmaBufDisconnect(endpoint)
    assert not Path(os.fsdecode(address)).parent.exists()


# The DRM syncobj ioctls of include/uapi/drm/drm.h: _IOWR('d', number, size).
def drm_ioctl(number, size):
    return 3 << 30 | size << 16 | ord("d") << 8 | number


GET_CAP = drm_ioctl(0x0C, 16)
SYNCOBJ_CREATE = drm_ioctl(0xBF, 8)
SYNCOBJ_DESTROY = drm_ioctl(0xC0, 8)
SYNCOBJ_HANDLE_TO_FD = drm_ioctl(0xC1, 16)
SYNCOBJ_QUERY = drm_ioctl(0xCB, 24)


def timeline_node():
    """A render node whose driver has timeline syncobjs, opened, or None."""
    for node in sorted(Path("/dev/dri").glob("renderD*")):
        try:
            fd = os.open(node, os.O_RDWR | os.O_CLOEXEC)
        except OSError:
            continue
        cap = bytearray(struct.pack("<QQ", 0x14, 0))
        try:
            fcntl.ioctl(fd, GET_CAP, cap)
            if struct.unpack("<QQ", cap)[1]:
                return fd
        except OSError:
            pass
        os.close(fd)
    return None


@pytest.mark.skipif(sys.platform != "linux", reason="Linux DMA-BUF socket")
def test_refused_frames_signal_their_release_point(tmp_path):
    """A BTF3 frame the receiver refuses is released at once, and the render node it
    opened for the stream's syncobjs is closed when the stream ends."""
    if not sorted(Path("/dev/dri").glob("renderD*")):
        pytest.skip("requires a GPU render node")
    drm = timeline_node()
    assert drm is not None, "no render node has timeline syncobjs"
    receiver = load_receiver(tmp_path)
    endpoint = receiver.btrcDmaBufListen(os.getpid())
    assert endpoint
    created = bytearray(8)
    try:
        fcntl.ioctl(drm, SYNCOBJ_CREATE, created)
        handle = struct.unpack("<II", created)[0]
        exported = bytearray(struct.pack("<IIiI", handle, 0, -1, 0))
        fcntl.ioctl(drm, SYNCOBJ_HANDLE_TO_FD, exported)
        syncobj = struct.unpack("<IIiI", exported)[2]
        address = receiver.btrcDmaBufAddress(endpoint)
        packet = b"BTF3" + HEADER[4:] + extension(sync=2, release=7)
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender, (tmp_path / "regular").open("w+b") as file:
            file.truncate(4096)
            initial = len(descriptors())
            # A regular file is no DMA-BUF: the frame is refused after its syncobj is imported.
            rights = [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array("i", [file.fileno(), syncobj]))]
            sender.sendmsg([packet], rights, 0, address)
            frame = ctypes.create_string_buffer(256)
            assert not receiver.btrcDmaBufReceive(endpoint, frame)
            receiver.btrcDmaBufDisconnect(endpoint)
            endpoint = None
            # Less the endpoint's socket and epoll set.
            assert len(descriptors()) == initial - 2
        handles, points = array("I", [handle]), array("Q", [0])
        query = bytearray(struct.pack("<QQII", handles.buffer_info()[0], points.buffer_info()[0], 1, 0))
        fcntl.ioctl(drm, SYNCOBJ_QUERY, query)
        assert points[0] >= 7, f"the timeline reached {points[0]}, not the release point 7"
        os.close(syncobj)
    finally:
        if endpoint:
            receiver.btrcDmaBufDisconnect(endpoint)
        fcntl.ioctl(drm, SYNCOBJ_DESTROY, bytearray(struct.pack("<II", struct.unpack("<II", created)[0], 0)))
        os.close(drm)
