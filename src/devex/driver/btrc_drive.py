"""Fast CLI and stdio MCP live app driver for btrc applications.

Zero third-party dependencies: uses only Python's standard library for Unix
domain socket and TCP (`tcp://host:port`) JSON-RPC transport, pure-Python PNG
decoding and pixel-diff verification, process supervision under
``withlock.sh gui-capture``, game-dev telemetry budget enforcement, and stdio
MCP tool serving.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.devex.driver.command_channel import CommandChannel, CommandChannelError, CommandSpecView, outcome_is_done

# ---------------------------------------------------------------------------
# Pure-Python PNG decoder & before/after pixel-diff verification
# ---------------------------------------------------------------------------

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_rgba(path: str | Path) -> tuple[int, int, bytes]:
    """Decode a non-interlaced PNG file to straight 8-bit RGBA bytes."""
    raw = Path(path).read_bytes()
    if len(raw) < 33 or raw[:8] != _PNG_SIG:
        raise ValueError(f"Invalid PNG signature in {path}")

    pos = 8
    width = 0
    height = 0
    bit_depth = 0
    color_type = 0
    interlace = 0
    palette: bytes = b""
    trns: bytes = b""
    idat_parts: list[bytes] = []

    while pos + 8 <= len(raw):
        length, chunk_type = struct.unpack(">I4s", raw[pos : pos + 8])
        pos += 8
        chunk = raw[pos : pos + length]
        pos += length + 4  # skip CRC
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(">IIBBBBB", chunk)
        elif chunk_type == b"PLTE":
            palette = chunk
        elif chunk_type == b"tRNS":
            trns = chunk
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk)
        elif chunk_type == b"IEND":
            break

    if width <= 0 or height <= 0:
        raise ValueError(f"Missing or empty IHDR in {path}")
    if interlace != 0:
        raise ValueError(f"Interlaced PNG is not supported in {path}")
    if bit_depth not in (8, 16):
        raise ValueError(f"Unsupported PNG bit depth {bit_depth} in {path}")

    channels_by_type = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
    if color_type not in channels_by_type:
        raise ValueError(f"Unsupported PNG color type {color_type} in {path}")
    channels = channels_by_type[color_type]
    sample_bytes = bit_depth // 8
    bpp = channels * sample_bytes
    stride = width * bpp

    inflated = zlib.decompress(b"".join(idat_parts))
    expected = height * (stride + 1)
    if len(inflated) < expected:
        raise ValueError(f"Truncated PNG image data in {path}")

    prev_row = bytearray(stride)
    out = bytearray(width * height * 4)
    in_off = 0

    for y in range(height):
        filt = inflated[in_off]
        in_off += 1
        row = bytearray(inflated[in_off : in_off + stride])
        in_off += stride

        if filt == 1:  # Sub
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filt == 2:  # Up
            for i in range(stride):
                row[i] = (row[i] + prev_row[i]) & 0xFF
        elif filt == 3:  # Average
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif filt == 4:  # Paeth
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + _paeth(left, up, up_left)) & 0xFF
        elif filt != 0:
            raise ValueError(f"Unknown PNG filter {filt} in {path}")

        dst = y * width * 4
        if color_type == 6 and bit_depth == 8:
            out[dst : dst + width * 4] = row
        elif color_type == 2 and bit_depth == 8:
            src_i = 0
            dst_i = dst
            for _ in range(width):
                out[dst_i] = row[src_i]
                out[dst_i + 1] = row[src_i + 1]
                out[dst_i + 2] = row[src_i + 2]
                out[dst_i + 3] = 255
                src_i += 3
                dst_i += 4
        elif color_type == 0 and bit_depth == 8:
            dst_i = dst
            for v in row:
                out[dst_i] = v
                out[dst_i + 1] = v
                out[dst_i + 2] = v
                out[dst_i + 3] = 255
                dst_i += 4
        elif color_type == 4 and bit_depth == 8:
            src_i = 0
            dst_i = dst
            for _ in range(width):
                v = row[src_i]
                out[dst_i] = v
                out[dst_i + 1] = v
                out[dst_i + 2] = v
                out[dst_i + 3] = row[src_i + 1]
                src_i += 2
                dst_i += 4
        elif color_type == 3 and bit_depth == 8:
            dst_i = dst
            for idx in row:
                p_off = idx * 3
                out[dst_i] = palette[p_off] if p_off + 2 < len(palette) else 0
                out[dst_i + 1] = palette[p_off + 1] if p_off + 2 < len(palette) else 0
                out[dst_i + 2] = palette[p_off + 2] if p_off + 2 < len(palette) else 0
                out[dst_i + 3] = trns[idx] if idx < len(trns) else 255
                dst_i += 4
        else:
            # 16-bit fallback: take MSB of each sample.
            src_i = 0
            dst_i = dst
            for _ in range(width):
                if color_type == 6:
                    r, g, b, a = (
                        row[src_i],
                        row[src_i + 2],
                        row[src_i + 4],
                        row[src_i + 6],
                    )
                elif color_type == 2:
                    r, g, b, a = row[src_i], row[src_i + 2], row[src_i + 4], 255
                elif color_type == 4:
                    r = g = b = row[src_i]
                    a = row[src_i + 2]
                else:
                    r = g = b = row[src_i]
                    a = 255
                out[dst_i] = r
                out[dst_i + 1] = g
                out[dst_i + 2] = b
                out[dst_i + 3] = a
                src_i += bpp
                dst_i += 4

        prev_row = row

    return width, height, bytes(out)


def _normalize_roi(roi: Any, width: int, height: int) -> tuple[int, int, int, int]:
    if roi is None:
        return (0, 0, width, height)
    if isinstance(roi, dict):
        x = int(roi.get("x", 0))
        y = int(roi.get("y", 0))
        w = int(roi.get("w", roi.get("width", width)))
        h = int(roi.get("h", roi.get("height", height)))
    elif isinstance(roi, (list, tuple)) and len(roi) == 4:
        x, y, w, h = (int(roi[0]), int(roi[1]), int(roi[2]), int(roi[3]))
    else:
        raise ValueError(f"Invalid ROI specification: {roi!r}")
    x = max(0, min(x, width))
    y = max(0, min(y, height))
    w = max(0, min(w, width - x))
    h = max(0, min(h, height - y))
    return (x, y, w, h)


def compare_pngs(
    before_path: str | Path,
    after_path: str | Path,
    *,
    roi: Any = None,
    channel_tolerance: int = 2,
) -> dict[str, Any]:
    """Compare two PNG screenshots and report exact changed-pixel percentages."""
    w1, h1, px1 = decode_png_rgba(before_path)
    w2, h2, px2 = decode_png_rgba(after_path)
    sha1 = hashlib.sha256(px1).hexdigest()
    sha2 = hashlib.sha256(px2).hexdigest()
    if (w1, h1) != (w2, h2):
        return {
            "size_match": False,
            "before_size": [w1, h1],
            "after_size": [w2, h2],
            "total_pixels": max(w1 * h1, w2 * h2),
            "changed_pixels": max(w1 * h1, w2 * h2),
            "changed_pct": 100.0,
            "mean_abs_diff": 255.0,
            "max_abs_diff": 255,
            "rms_diff": 255.0,
            "sha256_before": sha1,
            "sha256_after": sha2,
        }

    rx, ry, rw, rh = _normalize_roi(roi, w1, h1)
    total_pixels = rw * rh
    if total_pixels == 0:
        return {
            "size_match": True,
            "width": w1,
            "height": h1,
            "roi": [rx, ry, rw, rh],
            "total_pixels": 0,
            "changed_pixels": 0,
            "changed_pct": 0.0,
            "mean_abs_diff": 0.0,
            "max_abs_diff": 0,
            "rms_diff": 0.0,
            "sha256_before": sha1,
            "sha256_after": sha2,
        }

    changed_pixels = 0
    abs_sum = 0
    sq_sum = 0
    max_diff = 0
    row_stride = w1 * 4
    tol = max(0, int(channel_tolerance))

    for y in range(ry, ry + rh):
        base = y * row_stride + rx * 4
        end = base + rw * 4
        b1 = px1[base:end]
        b2 = px2[base:end]
        if b1 == b2:
            continue
        for off in range(0, len(b1), 4):
            dr = abs(b1[off] - b2[off])
            dg = abs(b1[off + 1] - b2[off + 1])
            db = abs(b1[off + 2] - b2[off + 2])
            da = abs(b1[off + 3] - b2[off + 3])
            m = max(dr, dg, db, da)
            if m > tol:
                changed_pixels += 1
            if m > max_diff:
                max_diff = m
            abs_sum += dr + dg + db + da
            sq_sum += dr * dr + dg * dg + db * db + da * da

    channel_count = total_pixels * 4
    changed_pct = (changed_pixels * 100.0) / total_pixels
    mean_abs = abs_sum / channel_count
    rms = math.sqrt(sq_sum / channel_count)
    return {
        "size_match": True,
        "width": w1,
        "height": h1,
        "roi": [rx, ry, rw, rh],
        "total_pixels": total_pixels,
        "changed_pixels": changed_pixels,
        "changed_pct": round(changed_pct, 4),
        "mean_abs_diff": round(mean_abs, 4),
        "max_abs_diff": max_diff,
        "rms_diff": round(rms, 4),
        "sha256_before": sha1,
        "sha256_after": sha2,
    }


def assert_visual_change(
    before_png: str | Path,
    after_png: str | Path,
    *,
    roi: Any = None,
    min_changed_pct: float = 0.5,
    channel_tolerance: int = 2,
) -> dict[str, Any]:
    """Assert that at least ``min_changed_pct`` of pixels changed between screenshots."""
    metrics = compare_pngs(before_png, after_png, roi=roi, channel_tolerance=channel_tolerance)
    passed = metrics["changed_pct"] >= float(min_changed_pct)
    metrics["assertion"] = "assert_visual_change"
    metrics["min_changed_pct"] = float(min_changed_pct)
    metrics["passed"] = passed
    if not passed:
        metrics["error"] = (
            f"visual change {metrics['changed_pct']:.4f}% < min_changed_pct {float(min_changed_pct):.4f}%"
        )
    return metrics


def assert_no_jump(
    before_png: str | Path,
    after_png: str | Path,
    *,
    roi: Any = None,
    max_diff_pct: float = 5.0,
    channel_tolerance: int = 2,
) -> dict[str, Any]:
    """Assert that at most ``max_diff_pct`` of pixels changed between screenshots."""
    metrics = compare_pngs(before_png, after_png, roi=roi, channel_tolerance=channel_tolerance)
    passed = metrics["size_match"] and metrics["changed_pct"] <= float(max_diff_pct)
    metrics["assertion"] = "assert_no_jump"
    metrics["max_diff_pct"] = float(max_diff_pct)
    metrics["passed"] = passed
    if not passed:
        metrics["error"] = f"visual diff {metrics['changed_pct']:.4f}% > max_diff_pct {float(max_diff_pct):.4f}%"
    return metrics


# ---------------------------------------------------------------------------
# View selector lookup over `inspect` trees
# ---------------------------------------------------------------------------


def find_matching_view(inspect_result: dict[str, Any], selector: dict[str, Any]) -> dict[str, Any] | None:
    """Find the first view matching role/title/text/accessibilityLabel/className."""
    role = selector.get("role")
    title = selector.get("title")
    text = selector.get("text")
    text_contains = selector.get("textContains")
    acc = selector.get("accessibilityLabel")
    cls_name = selector.get("className")
    require_visible = selector.get("visible", True)
    win_index = selector.get("windowIndex")

    def matches(view: dict[str, Any]) -> bool:
        if require_visible is not None and bool(view.get("visible", True)) != bool(require_visible):
            return False
        if role is not None and view.get("role") != role and view.get("kind") != role:
            return False
        if title is not None and view.get("title") != title:
            return False
        if text is not None and view.get("text") != text:
            return False
        if text_contains is not None and str(text_contains) not in str(view.get("text", "")):
            return False
        if acc is not None and view.get("accessibilityLabel") != acc:
            return False
        return not (cls_name is not None and view.get("className") != cls_name)

    def walk(views: list[dict[str, Any]], w_idx: int) -> dict[str, Any] | None:
        for view in views:
            if matches(view):
                found = dict(view)
                found["windowIndex"] = w_idx
                return found
            hit = walk(view.get("children", []), w_idx)
            if hit is not None:
                return hit
        return None

    for window in inspect_result.get("windows", []):
        idx = int(window.get("index", 0))
        if win_index is not None and idx != int(win_index):
            continue
        hit = walk(window.get("views", []), idx)
        if hit is not None:
            return hit
    return None


# ---------------------------------------------------------------------------
# Unix domain socket & TCP (`tcp://host:port`) JSON-RPC client
# ---------------------------------------------------------------------------


def parse_driver_endpoint(endpoint: str | Path) -> tuple[str, Any]:
    """Parse a driver endpoint string into ``('tcp', (host, port))`` or ``('unix', path)``."""
    raw = str(endpoint).strip()
    if raw.startswith("tcp://"):
        rest = raw[6:]
        if rest.startswith("["):
            end_bracket = rest.find("]")
            if end_bracket < 0 or end_bracket + 2 > len(rest) or rest[end_bracket + 1] != ":":
                raise ValueError(f"Invalid IPv6 TCP driver endpoint: {raw!r}")
            host = rest[1:end_bracket]
            port_str = rest[end_bracket + 2 :]
        else:
            if ":" not in rest:
                raise ValueError(f"TCP driver endpoint must include :port: {raw!r}")
            host, port_str = rest.rsplit(":", 1)
        port = int(port_str)
        if not host or port <= 0 or port > 65535:
            raise ValueError(f"Invalid TCP driver endpoint host/port: {raw!r}")
        return ("tcp", (host, port))

    # Accept bare host:port (for example `127.0.0.1:4242` or `localhost:4242`),
    # avoiding filesystem paths and Windows drive letters like `C:\...`.
    if "/" not in raw and "\\" not in raw and ":" in raw:
        host, port_str = raw.rsplit(":", 1)
        if host and len(host) > 1 and port_str.isdigit():
            port = int(port_str)
            if 0 < port <= 65535:
                return ("tcp", (host, port))

    return ("unix", raw)


def _reserve_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class AppDriverClient:
    """Newline-delimited JSON-RPC client for BTRC_DRIVER_SOCK or tcp://host:port.

    When a token is set (by default from `BTRC_DRIVER_TOKEN`), every request
    carries it as a top-level `token` field. An app started with that variable
    refuses TCP requests without it; the Unix socket has file permissions.
    """

    def __init__(self, socket_path: str | Path, timeout: float = 30.0, token: str | None = None) -> None:
        self.socket_path = str(socket_path)
        self.token = os.environ.get("BTRC_DRIVER_TOKEN", "") if token is None else token
        self.endpoint = self.socket_path
        self.transport, self._target = parse_driver_endpoint(self.socket_path)
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buffer = bytearray()
        self._next_id = 1

    def close(self) -> None:
        if self._sock is not None:
            with contextlib.suppress(OSError):
                self._sock.close()
            self._sock = None
        self._buffer.clear()

    def _connect(self) -> socket.socket:
        if self._sock is not None:
            return self._sock
        if self.transport == "tcp":
            host, port = self._target
            sock = socket.create_connection((host, port), timeout=self.timeout)
            with contextlib.suppress(OSError):
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            sock.settimeout(self.timeout)
            self._sock = sock
            return sock
        if not hasattr(socket, "AF_UNIX"):
            raise OSError("Unix domain sockets are unavailable on this platform; use tcp://127.0.0.1:<port>")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(str(self._target))
        self._sock = sock
        return sock

    def wait_ready(self, timeout: float = 15.0, proc: subprocess.Popen[str] | None = None) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last_err = ""
        while time.monotonic() < deadline:
            if proc is not None and proc.poll() is not None:
                raise RuntimeError(f"App exited early with code {proc.returncode} before driver socket became ready")
            can_probe = self.transport == "tcp" or Path(self.socket_path).exists()
            if can_probe:
                try:
                    resp = self.call(
                        "ping",
                        {},
                        timeout=min(2.0, max(0.2, deadline - time.monotonic())),
                    )
                    if resp.get("ok"):
                        return resp
                    last_err = str(resp.get("error", "ping failed"))
                except OSError as exc:
                    last_err = str(exc)
                    self.close()
            time.sleep(0.02)
        raise TimeoutError(f"Timed out waiting for driver endpoint {self.socket_path}: {last_err}")

    def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        req_id = self._next_id
        self._next_id += 1
        request: dict[str, Any] = {"id": req_id, "method": method, "params": params or {}}
        if self.token:
            request["token"] = self.token
        payload = json.dumps(request, separators=(",", ":")) + "\n"
        encoded = payload.encode("utf-8")

        for attempt in range(2):
            try:
                sock = self._connect()
                sock.settimeout(timeout if timeout is not None else self.timeout)
                sock.sendall(encoded)
                while True:
                    nl = self._buffer.find(b"\n")
                    if nl >= 0:
                        line = bytes(self._buffer[:nl]).decode("utf-8")
                        del self._buffer[: nl + 1]
                        return json.loads(line)
                    chunk = sock.recv(65536)
                    if not chunk:
                        raise ConnectionError("Driver socket closed before sending response")
                    self._buffer.extend(chunk)
            except OSError:
                self.close()
                if attempt == 1:
                    raise
        raise RuntimeError("Unreachable")


# ---------------------------------------------------------------------------
# Process lifecycle & gui-capture lock detection
# ---------------------------------------------------------------------------


def _already_holds_gui_capture_lock() -> bool:
    if os.environ.get("BTRC_GUI_CAPTURE_LOCKED") == "1":
        return True
    pid = os.getpid()
    seen: set[int] = set()
    for _ in range(16):
        if pid <= 1 or pid in seen:
            break
        seen.add(pid)
        try:
            proc = subprocess.run(
                ["/bin/ps", "-o", "ppid=,args=", "-p", str(pid)],
                capture_output=True,
                text=True,
                check=False,
                timeout=2,
            )
        except OSError:
            break
        line = proc.stdout.strip()
        if not line:
            break
        parts = line.split(None, 1)
        if not parts:
            break
        args = parts[1] if len(parts) > 1 else ""
        if ("lockf" in args or "withlock.sh" in args) and "gui-capture" in args:
            return True
        try:
            pid = int(parts[0])
        except ValueError:
            break
    return False


def _withlock_command(cmd: list[str], use_lock: bool) -> tuple[list[str], dict[str, str]]:
    extra_env: dict[str, str] = {}
    if not use_lock or _already_holds_gui_capture_lock():
        return cmd, extra_env
    withlock = Path.home() / ".cache" / "btrc" / "tools" / "withlock.sh"
    if withlock.is_file() and os.access(withlock, os.X_OK):
        extra_env["BTRC_GUI_CAPTURE_LOCKED"] = "1"
        return [str(withlock), "gui-capture", *cmd], extra_env
    return cmd, extra_env


@dataclass
class ManagedAppSession:
    """Supervises one live btrc app binary wired to BTRC_DRIVER_SOCK + UITelemetry."""

    binary: str
    args: list[str] = field(default_factory=list)
    foreground: bool = False
    watchdog_fail: bool = True
    metal_debug: bool = False
    use_lock: bool = True
    transport: str = "auto"
    extra_env: dict[str, str] = field(default_factory=dict)
    startup_timeout: float = 20.0
    token: str = ""
    temp_dir: Path = field(default_factory=lambda: Path(tempfile.mkdtemp(prefix="btrc-drive-")))
    proc: subprocess.Popen[str] | None = None
    client: AppDriverClient | None = None
    socket_path: Path = field(init=False)
    driver_endpoint: str = field(init=False)
    telemetry_out: Path = field(init=False)
    exit_code: int | None = None
    stdout_text: str = ""
    stderr_text: str = ""

    def __post_init__(self) -> None:
        self.socket_path = self.temp_dir / "driver.sock"
        self.telemetry_out = self.temp_dir / "telemetry-exit.json"
        use_tcp = self.transport == "tcp" or (
            self.transport == "auto" and (os.name == "nt" or not hasattr(socket, "AF_UNIX"))
        )
        if use_tcp:
            port = _reserve_loopback_port()
            self.driver_endpoint = f"tcp://127.0.0.1:{port}"
            if not self.token:
                self.token = secrets.token_hex(16)
        else:
            self.driver_endpoint = str(self.socket_path)

    def start(self) -> dict[str, Any]:
        env = os.environ.copy()
        env.update(self.extra_env)
        env["BTRC_DRIVER_SOCK"] = self.driver_endpoint
        if self.driver_endpoint.startswith("tcp://"):
            env["BTRC_DRIVER_ADDR"] = self.driver_endpoint
        if self.token:
            env["BTRC_DRIVER_TOKEN"] = self.token
        else:
            env.pop("BTRC_DRIVER_TOKEN", None)
        env["BTRC_TELEMETRY"] = "1"
        env["BTRC_TELEMETRY_OUT"] = str(self.telemetry_out)
        if not self.foreground:
            env["BTRC_GUI_BACKGROUND"] = "1"
        else:
            env.pop("BTRC_GUI_BACKGROUND", None)
        if self.watchdog_fail:
            env["BTRC_UI_WATCHDOG_FAIL"] = "1"
        else:
            env.pop("BTRC_UI_WATCHDOG_FAIL", None)
        if self.metal_debug:
            env["MTL_DEBUG_LAYER"] = "1"

        cmd, lock_env = _withlock_command([self.binary, *self.args], self.use_lock)
        env.update(lock_env)
        self.proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.client = AppDriverClient(self.driver_endpoint, token=self.token)
        return self.client.wait_ready(timeout=self.startup_timeout, proc=self.proc)

    def read_exit_telemetry(self) -> dict[str, Any] | None:
        if self.telemetry_out.is_file():
            with contextlib.suppress(OSError, json.JSONDecodeError):
                return json.loads(self.telemetry_out.read_text(encoding="utf-8"))
        return None

    def stop(self, *, request_quit: bool = True, wait_timeout: float = 10.0) -> int:
        if request_quit and self.client is not None and self.proc is not None and self.proc.poll() is None:
            with contextlib.suppress(Exception):
                self.client.call("quit", {}, timeout=3.0)
        if self.client is not None:
            self.client.close()
        if self.proc is not None:
            try:
                out, err = self.proc.communicate(timeout=wait_timeout)
                self.stdout_text = out or ""
                self.stderr_text = err or ""
                self.exit_code = self.proc.returncode
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    out, err = self.proc.communicate(timeout=3.0)
                    self.stdout_text = out or ""
                    self.stderr_text = err or ""
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    out, err = self.proc.communicate(timeout=3.0)
                    self.stdout_text = out or ""
                    self.stderr_text = err or ""
                self.exit_code = self.proc.returncode
        return self.exit_code if self.exit_code is not None else -1

    def cleanup(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.stop(request_quit=True, wait_timeout=5.0)
        shutil.rmtree(self.temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Budget evaluator & CUJ scenario runner
# ---------------------------------------------------------------------------

DEFAULT_BUDGETS: dict[str, Any] = {
    "hitches_33ms": 0,
    "hitches_100ms": 0,
    "hitches_500ms": 0,
    "gpu_errors": 0,
    "exit_code": 0,
}


def evaluate_budgets(
    telemetry: dict[str, Any],
    exit_code: int,
    budgets: dict[str, Any] | None = None,
) -> list[str]:
    """Check game-dev telemetry metrics and process exit code against hard budgets."""
    merged = dict(DEFAULT_BUDGETS)
    if budgets:
        merged.update(budgets)
    failures: list[str] = []

    if merged.get("exit_code") is not None and exit_code != int(merged["exit_code"]):
        failures.append(f"exit_code {exit_code} != expected {int(merged['exit_code'])}")

    max_hitch = float(telemetry.get("max_hitch_ms", 0.0))
    if merged.get("max_hitch_ms") is not None and max_hitch > float(merged["max_hitch_ms"]):
        failures.append(f"max_hitch_ms {max_hitch:.2f} > budget {float(merged['max_hitch_ms']):.2f}")

    for key in (
        "hitches_16ms",
        "hitches_33ms",
        "hitches_100ms",
        "hitches_500ms",
        "gpu_errors",
        "drawable_retries",
    ):
        if merged.get(key) is not None:
            actual = int(telemetry.get(key, 0))
            limit = int(merged[key])
            if actual > limit:
                failures.append(f"{key} {actual} > budget {limit}")

    frame_count = int(telemetry.get("frame_count", 0))
    if merged.get("min_frame_count") is not None and frame_count < int(merged["min_frame_count"]):
        failures.append(f"frame_count {frame_count} < min_frame_count {int(merged['min_frame_count'])}")

    if frame_count > 1:
        if merged.get("present_p95_ms") is not None:
            p95 = float(telemetry.get("present_p95_ms", 0.0))
            if p95 > float(merged["present_p95_ms"]):
                failures.append(f"present_p95_ms {p95:.2f} > budget {float(merged['present_p95_ms']):.2f}")
        if merged.get("fps_1pct_low") is not None:
            fps1 = float(telemetry.get("fps_1pct_low", 0.0))
            if fps1 < float(merged["fps_1pct_low"]):
                failures.append(f"fps_1pct_low {fps1:.2f} < budget {float(merged['fps_1pct_low']):.2f}")

    if merged.get("phys_footprint_mb") is not None:
        phys = float(telemetry.get("phys_footprint_mb", 0.0))
        if phys > float(merged["phys_footprint_mb"]):
            failures.append(f"phys_footprint_mb {phys:.2f} > budget {float(merged['phys_footprint_mb']):.2f}")

    if merged.get("min_coalesce_ratio") is not None:
        ratio = float(telemetry.get("coalesce_ratio", 0.0))
        if ratio < float(merged["min_coalesce_ratio"]):
            failures.append(
                f"coalesce_ratio {ratio:.2f} < min_coalesce_ratio {float(merged['min_coalesce_ratio']):.2f}"
            )

    return failures


def _resolve_artifact_path(raw_path: str, artifacts_dir: Path) -> Path:
    p = Path(raw_path)
    if p.is_absolute():
        return p
    return artifacts_dir / p


def _maybe_resolve_selector_coords(client: AppDriverClient, params: dict[str, Any]) -> dict[str, Any]:
    selector_keys = (
        "selector",
        "role",
        "title",
        "text",
        "textContains",
        "accessibilityLabel",
        "className",
    )
    if "x" in params and "y" in params and not any(k in params for k in selector_keys):
        return params
    if not any(k in params for k in selector_keys):
        return params
    sel = dict(params["selector"]) if isinstance(params.get("selector"), dict) else {}
    for k in (
        "role",
        "title",
        "text",
        "textContains",
        "accessibilityLabel",
        "className",
        "windowIndex",
    ):
        if k in params and k not in sel:
            sel[k] = params[k]
    inspected = client.call("inspect", {})
    found = find_matching_view(inspected, sel)
    if found is None:
        raise RuntimeError(f"Selector did not match any visible view: {sel}")
    resolved = {k: v for k, v in params.items() if k not in selector_keys}
    frame = found.get("frame") if isinstance(found.get("frame"), dict) else found
    resolved["x"] = float(frame["x"]) + float(frame["w"]) * 0.5
    resolved["y"] = float(frame["y"]) + float(frame["h"]) * 0.5
    resolved["windowIndex"] = int(found.get("windowIndex", 0))
    return resolved


def step_action_and_params(step: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Split a scenario step into its driver method and parameters.

    Keys other than `action`, `method`, `params` and `name` become parameters,
    so `{"action": "click", "x": 4}` and `{"action": "click", "params": {"x": 4}}`
    mean the same thing.
    """
    action = str(step.get("action") or step.get("method") or "")
    params = dict(step.get("params", {})) if isinstance(step.get("params"), dict) else {}
    for k, v in step.items():
        if k not in ("action", "method", "params", "name"):
            params.setdefault(k, v)
    return action, params


def execute_driver_step(
    client: AppDriverClient,
    action: str,
    params: dict[str, Any],
    *,
    label: str,
    index: int,
    artifacts_dir: Path,
    timeout: float,
) -> tuple[dict[str, Any], str | None, dict[str, Any] | None]:
    """Run one input, capture or assertion step and return its record, failure and visual check.

    `wait`/`sleep`, the pixel assertions and `assert_view` run here; every other
    action is sent to the app as a driver method. Selector parameters on pointer
    actions resolve to the matched view's centre first.
    """
    step_t0 = time.monotonic()
    params = dict(params)
    try:
        if action in ("wait", "sleep"):
            ms = float(params.get("ms", params.get("durationMs", 50.0)))
            time.sleep(max(0.0, ms / 1000.0))
            return {"step": label, "action": action, "ok": True, "ms": ms}, None, None

        if action in ("assert_visual_change", "assert_no_jump"):
            before_p = _resolve_artifact_path(str(params["beforePng"]), artifacts_dir)
            after_p = _resolve_artifact_path(str(params["afterPng"]), artifacts_dir)
            if action == "assert_visual_change":
                res = assert_visual_change(
                    before_p,
                    after_p,
                    roi=params.get("roi"),
                    min_changed_pct=float(params.get("minChangedPct", 0.5)),
                    channel_tolerance=int(params.get("channelTolerance", 2)),
                )
            else:
                res = assert_no_jump(
                    before_p,
                    after_p,
                    roi=params.get("roi"),
                    max_diff_pct=float(params.get("maxDiffPct", 5.0)),
                    channel_tolerance=int(params.get("channelTolerance", 2)),
                )
            failure = None if res["passed"] else f"step {label}: {res['error']}"
            return (
                {"step": label, "action": action, "ok": res["passed"], "result": res},
                failure,
                res,
            )

        if action == "assert_view":
            inspected = client.call("inspect", {}, timeout=timeout)
            found = find_matching_view(inspected, params)
            ok = found is not None
            failure = None if ok else f"step {label}: view not found matching {params}"
            return (
                {"step": label, "action": action, "ok": ok, "matched": found},
                failure,
                None,
            )

        if action == "screenshot":
            raw_path = str(params.get("path", f"shot_{index}.png"))
            resolved_path = _resolve_artifact_path(raw_path, artifacts_dir)
            resolved_path.parent.mkdir(parents=True, exist_ok=True)
            params["path"] = str(resolved_path)

        if action in (
            "click",
            "double_click",
            "trackpad_scroll",
            "trackpad_two_finger_swipe",
            "trackpad_pinch",
        ):
            params = _maybe_resolve_selector_coords(client, params)

        resp = client.call(action, params, timeout=timeout)
        ok = bool(resp.get("ok", False))
        record = {
            "step": label,
            "action": action,
            "ok": ok,
            "elapsed_ms": round((time.monotonic() - step_t0) * 1000.0, 2),
            "response": resp,
        }
        return (
            record,
            None if ok else f"step {label} failed: {resp.get('error', resp)}",
            None,
        )
    except Exception as exc:
        return (
            {"step": label, "action": action, "ok": False, "error": str(exc)},
            f"step {label} raised: {exc}",
            None,
        )


_PEAK_TELEMETRY_KEYS = (
    "max_hitch_ms",
    "hitches_16ms",
    "hitches_33ms",
    "hitches_100ms",
    "hitches_500ms",
    "frame_count",
    "frames_presented",
    "gpu_errors",
    "input_events_received",
)


def finish_session(
    session: ManagedAppSession,
    *,
    live_telemetry: dict[str, Any],
    sent_quit: bool,
    budgets: dict[str, Any] | None,
) -> tuple[int, dict[str, Any], list[str]]:
    """Quit the app, merge live and exit telemetry, and check budgets.

    Returns the exit code, the merged telemetry and the budget failures. The
    exit telemetry wins, except that peak counters keep the live snapshot's
    value when it is higher.
    """
    if not sent_quit and session.client is not None and session.proc is not None and session.proc.poll() is None:
        with contextlib.suppress(Exception):
            tel_resp = session.client.call("telemetry", {}, timeout=5.0)
            if tel_resp.get("ok") and isinstance(tel_resp.get("telemetry"), dict):
                live_telemetry = tel_resp["telemetry"]
    exit_code = session.stop(request_quit=not sent_quit, wait_timeout=10.0)
    exit_telemetry = session.read_exit_telemetry()
    final_telemetry = exit_telemetry if isinstance(exit_telemetry, dict) else live_telemetry
    if isinstance(live_telemetry, dict) and isinstance(exit_telemetry, dict):
        for peak_key in _PEAK_TELEMETRY_KEYS:
            if float(live_telemetry.get(peak_key, 0)) > float(final_telemetry.get(peak_key, 0)):
                final_telemetry[peak_key] = live_telemetry[peak_key]
    return (
        exit_code,
        final_telemetry,
        evaluate_budgets(final_telemetry, exit_code, budgets),
    )


def run_scenario(
    scenario: dict[str, Any],
    *,
    binary: str,
    extra_args: list[str] | None = None,
    report_path: str | Path | None = None,
    artifacts_dir: str | Path | None = None,
    timeout_sec: float | None = None,
    metal_debug: bool | None = None,
    use_lock: bool = True,
    watchdog_fail: bool | None = None,
    foreground: bool | None = None,
    transport: str = "auto",
) -> dict[str, Any]:
    """Run a CUJ scenario against a real btrc binary and enforce telemetry budgets."""
    t0 = time.monotonic()
    scen_args = list(scenario.get("args", []))
    if extra_args:
        scen_args.extend(extra_args)

    eff_timeout = float(timeout_sec if timeout_sec is not None else scenario.get("timeout_sec", 90.0))
    eff_metal_debug = bool(metal_debug if metal_debug is not None else scenario.get("metal_debug", False))
    eff_watchdog_fail = bool(watchdog_fail if watchdog_fail is not None else scenario.get("watchdog_fail", True))
    eff_foreground = bool(foreground if foreground is not None else scenario.get("foreground", False))
    env_overrides = {str(k): str(v) for k, v in scenario.get("env", {}).items()}

    session = ManagedAppSession(
        binary=binary,
        args=scen_args,
        foreground=eff_foreground,
        watchdog_fail=eff_watchdog_fail,
        metal_debug=eff_metal_debug,
        use_lock=use_lock,
        transport=transport,
        extra_env=env_overrides,
        startup_timeout=min(20.0, eff_timeout),
    )

    art_dir = Path(artifacts_dir) if artifacts_dir is not None else (session.temp_dir / "artifacts")
    art_dir.mkdir(parents=True, exist_ok=True)

    step_results: list[dict[str, Any]] = []
    visual_checks: list[dict[str, Any]] = []
    failures: list[str] = []
    live_telemetry: dict[str, Any] = {}
    sent_quit = False
    deadline = t0 + eff_timeout

    try:
        ping_resp = session.start()
        assert session.client is not None
        step_results.append({"step": "startup_ping", "ok": True, "response": ping_resp})

        for idx, step in enumerate(scenario.get("steps", [])):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failures.append(f"Scenario timed out at step #{idx} ({step.get('action', step.get('method', '?'))})")
                break

            action, params = step_action_and_params(step)
            step_label = str(step.get("name") or f"{idx}:{action}")
            record, failure, visual = execute_driver_step(
                session.client,
                action,
                params,
                label=step_label,
                index=idx,
                artifacts_dir=art_dir,
                timeout=remaining,
            )
            step_results.append(record)
            if visual is not None:
                visual_checks.append(visual)
            if failure is not None:
                failures.append(failure)
            response = record.get("response")
            if action == "telemetry" and record["ok"] and isinstance(response, dict):
                if isinstance(response.get("telemetry"), dict):
                    live_telemetry = response["telemetry"]
            if action == "quit" and response is not None:
                sent_quit = True
    except Exception as exc:
        failures.append(f"driver session failed: {exc}")
    finally:
        exit_code, final_telemetry, budget_failures = finish_session(
            session,
            live_telemetry=live_telemetry,
            sent_quit=sent_quit,
            budgets=scenario.get("budgets"),
        )
        failures.extend(budget_failures)

        report = {
            "scenario": scenario.get("name", Path(binary).name),
            "binary": binary,
            "passed": len(failures) == 0,
            "verdict": "PASS" if len(failures) == 0 else "FAIL",
            "exit_code": exit_code,
            "duration_ms": round((time.monotonic() - t0) * 1000.0, 2),
            "telemetry": final_telemetry,
            "visual_checks": visual_checks,
            "steps": step_results,
            "failures": failures,
            "stdout": session.stdout_text,
            "stderr": session.stderr_text,
        }
        if report_path is not None:
            rp = Path(report_path)
            rp.parent.mkdir(parents=True, exist_ok=True)
            rp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        session.cleanup()

    return report


# ---------------------------------------------------------------------------
# Standard JSON-RPC 2.0 stdio MCP server (`btrc-drive mcp`)
# ---------------------------------------------------------------------------

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "launch_app",
        "description": "Launch a compiled btrc app with live driver socket and game-dev telemetry enabled.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "binary": {"type": "string"},
                "args": {"type": "array", "items": {"type": "string"}},
                "foreground": {"type": "boolean"},
                "watchdog_fail": {"type": "boolean"},
                "metal_debug": {"type": "boolean"},
                "use_lock": {"type": "boolean"},
                "transport": {"type": "string", "enum": ["auto", "unix", "tcp"]},
            },
            "required": ["binary"],
        },
    },
    {
        "name": "inspect",
        "description": "Inspect open windows and live view hierarchy with top-left logical bounds and titles/values.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "click",
        "description": "Click a coordinate or view selector on the live app window.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "button": {"type": "string"},
                "clickCount": {"type": "integer"},
                "windowIndex": {"type": "integer"},
                "role": {"type": "string"},
                "title": {"type": "string"},
                "text": {"type": "string"},
            },
        },
    },
    {
        "name": "double_click",
        "description": "Double-click a coordinate or view selector on the live app window.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "windowIndex": {"type": "integer"},
                "role": {"type": "string"},
                "title": {"type": "string"},
            },
        },
    },
    {
        "name": "drag",
        "description": "Drag pointer smoothly from (x1, y1) to (x2, y2) with configurable steps, durationMs, and inputHz.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x1": {"type": "number"},
                "y1": {"type": "number"},
                "x2": {"type": "number"},
                "y2": {"type": "number"},
                "steps": {"type": "integer"},
                "durationMs": {"type": "number"},
                "inputHz": {"type": "number"},
                "button": {"type": "string"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["x1", "y1", "x2", "y2"],
        },
    },
    {
        "name": "mouse_burst",
        "description": "Inject a high-polling-rate (e.g. 1000-8000 Hz) high-DPI pointer stream to verify input coalescing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x1": {"type": "number"},
                "y1": {"type": "number"},
                "x2": {"type": "number"},
                "y2": {"type": "number"},
                "durationMs": {"type": "number"},
                "inputHz": {"type": "number"},
                "drag": {"type": "boolean"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["x1", "y1", "x2", "y2"],
        },
    },
    {
        "name": "trackpad_scroll",
        "description": "Inject a precise trackpad scroll stream (BEGAN->CHANGED->ENDED + decaying momentum) at inputHz.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "dx": {"type": "number"},
                "dy": {"type": "number"},
                "steps": {"type": "integer"},
                "durationMs": {"type": "number"},
                "momentumSteps": {"type": "integer"},
                "inputHz": {"type": "number"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["x", "y", "dx", "dy"],
        },
    },
    {
        "name": "trackpad_two_finger_swipe",
        "description": "Inject paired two-finger indirect touch contacts + precise scroll phases at inputHz.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "dx": {"type": "number"},
                "dy": {"type": "number"},
                "steps": {"type": "integer"},
                "durationMs": {"type": "number"},
                "momentumSteps": {"type": "integer"},
                "inputHz": {"type": "number"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["x", "y", "dx", "dy"],
        },
    },
    {
        "name": "trackpad_pinch",
        "description": "Inject a trackpad pinch magnification gesture (BEGAN->CHANGED->ENDED) at inputHz.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "magnification": {"type": "number"},
                "steps": {"type": "integer"},
                "durationMs": {"type": "number"},
                "inputHz": {"type": "number"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["x", "y", "magnification"],
        },
    },
    {
        "name": "key",
        "description": "Send a keyboard event with optional modifiers and text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "modifiers": {"type": "array", "items": {"type": "string"}},
                "text": {"type": "string"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["key"],
        },
    },
    {
        "name": "resize_sweep",
        "description": "Smoothly sweep window content dimensions across steps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "startW": {"type": "number"},
                "startH": {"type": "number"},
                "endW": {"type": "number"},
                "endH": {"type": "number"},
                "steps": {"type": "integer"},
                "durationMs": {"type": "number"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["startW", "startH", "endW", "endH"],
        },
    },
    {
        "name": "screenshot",
        "description": "Capture live window RGBA pixels to a PNG file and return dimensions and pixel hash.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "windowIndex": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "compare_screenshots",
        "description": "Compare two PNG screenshots and optionally enforce minChangedPct / maxDiffPct.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "beforePng": {"type": "string"},
                "afterPng": {"type": "string"},
                "roi": {"type": "array", "items": {"type": "integer"}},
                "minChangedPct": {"type": "number"},
                "maxDiffPct": {"type": "number"},
                "channelTolerance": {"type": "integer"},
            },
            "required": ["beforePng", "afterPng"],
        },
    },
    {
        "name": "telemetry",
        "description": "Return current game-dev telemetry snapshot (hitches, Metal pacing, refresh rate, memory, coalescing).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "telemetry_reset",
        "description": "Reset all telemetry ring buffers and hitch counters.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "quit",
        "description": "Cleanly quit the active app session and return exit code and final telemetry.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "commands",
        "description": "List the app's registered commands and queries with kinds, argument schemas and state.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "command",
        "description": "Invoke an app command with JSON arguments; returns the outcome, history position and revision.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "arguments": {"type": "object"},
                "expectRevision": {"type": "integer"},
                "confirm": {"type": "string"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "query",
        "description": "Run an app query with JSON arguments; queries never change the document revision.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "arguments": {"type": "object"}},
            "required": ["name"],
        },
    },
    {
        "name": "undo",
        "description": "Undo one step of the app's document history.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "redo",
        "description": "Redo one step of the app's document history.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "history",
        "description": "List the app's history steps, position, save point and dirty flag.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "digest",
        "description": "Return the app document's digest and revision.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "revision",
        "description": "Return the app document's revision and history position.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "journal",
        "description": "Return command journal entries ({seq, name, args, source, position}) from seq `since` on.",
        "inputSchema": {"type": "object", "properties": {"since": {"type": "integer"}}},
    },
]

_OWN_TOOL_NAMES = frozenset(tool["name"] for tool in MCP_TOOLS)
_CHANNEL_VERBS = (
    "commands",
    "command",
    "query",
    "undo",
    "redo",
    "history",
    "digest",
    "revision",
    "journal",
)


def call_channel_verb(channel: CommandChannel, verb: str, args: dict[str, Any]) -> dict[str, Any]:
    """Run one command-channel verb with MCP-style arguments and return its reply."""
    if verb == "commands":
        return channel.listing()
    if verb == "command":
        expect = args.get("expectRevision")
        return channel.invoke(
            str(args["name"]),
            _json_object(args.get("arguments", {}), "arguments"),
            expect_revision=None if expect is None else int(expect),
            confirm=None if args.get("confirm") is None else str(args["confirm"]),
        )
    if verb == "query":
        return channel.query(str(args["name"]), _json_object(args.get("arguments", {}), "arguments"))
    if verb == "journal":
        return channel.journal(int(args.get("since", 0)))
    method = {
        "undo": channel.undo,
        "redo": channel.redo,
        "history": channel.history,
        "digest": channel.digest,
        "revision": channel.revision,
    }[verb]
    return method()


def _json_object(value: Any, what: str) -> dict[str, Any]:
    if isinstance(value, str):
        value = json.loads(value) if value.strip() else {}
    if not isinstance(value, dict):
        raise ValueError(f"{what} must be a JSON object")
    return value


def app_tool_entries(
    specs: list[CommandSpecView],
) -> tuple[list[dict[str, Any]], dict[str, CommandSpecView]]:
    """MCP tool entries for an app's commands and queries, beside btrc-drive's own tools.

    An app tool whose name collides with one of btrc-drive's tools gets an
    `app.` prefix. Returns the entries and a map from tool name to spec.
    """
    tools: list[dict[str, Any]] = []
    by_tool: dict[str, CommandSpecView] = {}
    for spec in specs:
        tool_name = f"app.{spec.name}" if spec.name in _OWN_TOOL_NAMES else spec.name
        raw = spec.raw
        schema = raw.get("inputSchema") if isinstance(raw.get("inputSchema"), dict) else None
        annotations: dict[str, Any] = {"readOnlyHint": spec.is_query}
        if spec.kind == "DESTRUCTIVE":
            annotations["destructiveHint"] = True
        if isinstance(raw.get("idempotent"), bool):
            annotations["idempotentHint"] = raw["idempotent"]
        tools.append(
            {
                "name": tool_name,
                "description": str(raw.get("summary") or raw.get("title") or spec.name),
                "inputSchema": schema or {"type": "object", "properties": {}},
                "annotations": annotations,
            }
        )
        by_tool[tool_name] = spec
    return tools, by_tool


class StdioMcpServer:
    """Zero-dep JSON-RPC 2.0 stdio MCP server exposing all live app-driver tools."""

    def __init__(self, *, socket_path: str | None = None) -> None:
        self._session: ManagedAppSession | None = None
        self._attached_client: AppDriverClient | None = AppDriverClient(socket_path) if socket_path else None
        self._framed_mode = False
        self._app_tool_map: dict[str, CommandSpecView] = {}

    def _active_client(self) -> AppDriverClient:
        if self._session is not None and self._session.client is not None:
            return self._session.client
        if self._attached_client is not None:
            return self._attached_client
        raise RuntimeError("No active app session; call launch_app first")

    def _app_tools(self) -> list[dict[str, Any]]:
        """The attached app's commands and queries as tools; empty without an app or a channel."""
        try:
            client = self._active_client()
            tools, self._app_tool_map = app_tool_entries(CommandChannel(client).specs())
        except RuntimeError, OSError, ValueError:
            self._app_tool_map = {}
            return []
        return tools

    def _app_tool_spec(self, name: str) -> CommandSpecView | None:
        if name not in self._app_tool_map:
            self._app_tools()
        return self._app_tool_map.get(name)

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "launch_app":
            if self._session is not None:
                self._session.cleanup()
                self._session = None
            session = ManagedAppSession(
                binary=str(args["binary"]),
                args=[str(a) for a in args.get("args", [])],
                foreground=bool(args.get("foreground", False)),
                watchdog_fail=bool(args.get("watchdog_fail", True)),
                metal_debug=bool(args.get("metal_debug", False)),
                use_lock=bool(args.get("use_lock", True)),
                transport=str(args.get("transport", "auto")),
            )
            ping = session.start()
            self._session = session
            return {
                "ok": True,
                "socket": session.driver_endpoint,
                "endpoint": session.driver_endpoint,
                "ping": ping,
            }

        if name == "compare_screenshots":
            before = args["beforePng"]
            after = args["afterPng"]
            roi = args.get("roi")
            tol = int(args.get("channelTolerance", 2))
            if "minChangedPct" in args:
                return assert_visual_change(
                    before,
                    after,
                    roi=roi,
                    min_changed_pct=float(args["minChangedPct"]),
                    channel_tolerance=tol,
                )
            if "maxDiffPct" in args:
                return assert_no_jump(
                    before,
                    after,
                    roi=roi,
                    max_diff_pct=float(args["maxDiffPct"]),
                    channel_tolerance=tol,
                )
            return compare_pngs(before, after, roi=roi, channel_tolerance=tol)

        if name == "quit":
            if self._session is not None:
                code = self._session.stop(request_quit=True)
                final_tel = self._session.read_exit_telemetry()
                self._session.cleanup()
                self._session = None
                return {"ok": True, "exit_code": code, "telemetry": final_tel}
            client = self._active_client()
            resp = client.call("quit", {})
            client.close()
            return resp

        client = self._active_client()
        if name in _CHANNEL_VERBS:
            return call_channel_verb(CommandChannel(client), name, args)
        if name not in _OWN_TOOL_NAMES:
            spec = self._app_tool_spec(name)
            if spec is not None:
                channel = CommandChannel(client)
                if spec.is_query:
                    return channel.query(spec.name, dict(args))
                return channel.invoke(spec.name, dict(args))
        params = dict(args)
        if name in (
            "click",
            "double_click",
            "trackpad_scroll",
            "trackpad_two_finger_swipe",
            "trackpad_pinch",
        ):
            params = _maybe_resolve_selector_coords(client, params)
        return client.call(name, params)

    def handle_message(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        method = msg.get("method")
        req_id = msg.get("id")
        if method == "notifications/initialized":
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "btrc-drive", "version": "1.0.0"},
                },
            }
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": [*MCP_TOOLS, *self._app_tools()]},
            }
        if method == "tools/call":
            params = msg.get("params") or {}
            tool_name = str(params.get("name", ""))
            tool_args = params.get("arguments") or {}
            try:
                result = self._call_tool(tool_name, tool_args)
                not_done = isinstance(result, dict) and result.get("outcome") not in (
                    None,
                    "done",
                )
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(result)}],
                        "isError": not_done,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps({"ok": False, "error": str(exc)}),
                            }
                        ],
                        "isError": True,
                    },
                }
        if req_id is None:
            return None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _read_message(self) -> dict[str, Any] | None:
        stream = sys.stdin.buffer
        while True:
            line = stream.readline()
            if not line:
                return None
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(b"content-length:"):
                self._framed_mode = True
                length = int(stripped.split(b":", 1)[1].strip())
                while True:
                    hdr = stream.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                body = stream.read(length)
                return json.loads(body.decode("utf-8"))
            return json.loads(stripped.decode("utf-8"))

    def _write_message(self, payload: dict[str, Any]) -> None:
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        out = sys.stdout.buffer
        if self._framed_mode:
            out.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii"))
            out.write(encoded)
        else:
            out.write(encoded + b"\n")
        out.flush()

    def serve(self) -> int:
        try:
            while True:
                msg = self._read_message()
                if msg is None:
                    break
                reply = self.handle_message(msg)
                if reply is not None:
                    self._write_message(reply)
        finally:
            if self._session is not None:
                self._session.cleanup()
                self._session = None
            if self._attached_client is not None:
                self._attached_client.close()
        return 0


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="btrc-drive", description="Live CLI & MCP driver for btrc apps")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_run = sub.add_parser("run", help="Run a CUJ JSON scenario against a live btrc binary")
    p_run.add_argument("scenario", help="Path to scenario JSON file")
    p_run.add_argument("--binary", required=True, help="Compiled btrc app executable")
    p_run.add_argument("--args", nargs="*", default=[], help="Extra arguments passed to the app")
    p_run.add_argument("--report", help="Write full JSON report to this path")
    p_run.add_argument("--artifacts-dir", help="Directory for relative screenshot outputs")
    p_run.add_argument("--timeout", type=float, default=None, help="Hard scenario timeout in seconds")
    p_run.add_argument("--metal-debug", action="store_true", help="Enable MTL_DEBUG_LAYER=1")
    p_run.add_argument("--foreground", action="store_true", help="Run without BTRC_GUI_BACKGROUND=1")
    p_run.add_argument(
        "--no-watchdog-fail",
        action="store_true",
        help="Disable BTRC_UI_WATCHDOG_FAIL=1",
    )
    p_run.add_argument(
        "--no-lock",
        action="store_true",
        help="Do not wrap with withlock.sh gui-capture",
    )
    p_run.add_argument(
        "--transport",
        choices=("auto", "unix", "tcp"),
        default="auto",
        help="Driver transport: auto (Unix on POSIX, TCP on Windows), unix, or tcp",
    )

    p_cmd = sub.add_parser("cmd", help="Send one live JSON-RPC command to a Unix socket or tcp://host:port")
    p_cmd.add_argument("socket", help="Path to BTRC_DRIVER_SOCK or tcp://host:port endpoint")
    p_cmd.add_argument("method", help="Driver method name (ping, inspect, click, mouse_burst, ...)")
    p_cmd.add_argument("params", nargs="?", default="{}", help="Optional JSON object of parameters")
    p_cmd.add_argument("--timeout", type=float, default=30.0)

    p_diff = sub.add_parser("diff", help="Compare two PNG screenshots and optionally enforce visual budgets")
    p_diff.add_argument("before_png")
    p_diff.add_argument("after_png")
    p_diff.add_argument("--roi", help="Optional x,y,w,h region of interest")
    p_diff.add_argument("--min-changed-pct", type=float, default=None)
    p_diff.add_argument("--max-diff-pct", type=float, default=None)
    p_diff.add_argument("--tolerance", type=int, default=2)

    endpoint = argparse.ArgumentParser(add_help=False)
    endpoint.add_argument(
        "--socket",
        "--addr",
        dest="socket",
        default=os.environ.get("BTRC_DRIVER_SOCK") or os.environ.get("BTRC_DRIVER_ADDR"),
        help="Unix socket path or tcp://127.0.0.1:<port> (default: BTRC_DRIVER_SOCK)",
    )
    endpoint.add_argument("--timeout", type=float, default=30.0)

    sub.add_parser("commands", parents=[endpoint], help="List the app's commands and queries")
    p_command = sub.add_parser(
        "command",
        parents=[endpoint],
        help="Invoke an app command; exit 1 unless it is done",
    )
    p_command.add_argument("name", help="Command name, for example clip.split")
    p_command.add_argument("arguments", nargs="?", default="{}", help="JSON object of arguments")
    p_command.add_argument(
        "--expect-revision",
        type=int,
        help="Answer stale unless the document is at this revision",
    )
    p_command.add_argument("--confirm", help="Confirmation token from a needs-confirmation outcome")
    p_query = sub.add_parser("query", parents=[endpoint], help="Run an app query")
    p_query.add_argument("name", help="Query name, for example clip.list")
    p_query.add_argument("arguments", nargs="?", default="{}", help="JSON object of arguments")
    sub.add_parser(
        "undo",
        parents=[endpoint],
        help="Undo one history step; exit 1 if nothing was undone",
    )
    sub.add_parser(
        "redo",
        parents=[endpoint],
        help="Redo one history step; exit 1 if nothing was redone",
    )
    sub.add_parser(
        "history",
        parents=[endpoint],
        help="Print the history steps, position and dirty flag",
    )
    sub.add_parser("digest", parents=[endpoint], help="Print the document digest and revision")
    sub.add_parser(
        "revision",
        parents=[endpoint],
        help="Print the document revision and history position",
    )
    p_journal = sub.add_parser("journal", parents=[endpoint], help="Print the command journal")
    p_journal.add_argument("--since", type=int, default=0, help="First journal seq to print")

    p_cuj = sub.add_parser(
        "cuj",
        help="Run a journey through commands and through real input, and compare the command journals",
    )
    p_cuj.add_argument("journey", help="Journey TOML (or .json) file")
    p_cuj.add_argument("--binary", required=True, help="Compiled btrc app executable")
    p_cuj.add_argument("--args", nargs="*", default=[], help="Extra arguments passed to the app")
    p_cuj.add_argument(
        "--pass",
        dest="passes",
        choices=("both", "commands", "input"),
        default="both",
        help="Run both passes (default) or only one; the journals are compared only after both",
    )
    p_cuj.add_argument("--report", help="Write the full JSON report to this path")
    p_cuj.add_argument("--artifacts-dir", help="Keep screenshots under <dir>/commands and <dir>/input")
    p_cuj.add_argument("--timeout", type=float, default=None, help="Timeout per pass in seconds")
    p_cuj.add_argument("--metal-debug", action="store_true", help="Enable MTL_DEBUG_LAYER=1")
    p_cuj.add_argument("--foreground", action="store_true", help="Run without BTRC_GUI_BACKGROUND=1")
    p_cuj.add_argument(
        "--no-watchdog-fail",
        action="store_true",
        help="Disable BTRC_UI_WATCHDOG_FAIL=1",
    )
    p_cuj.add_argument(
        "--no-lock",
        action="store_true",
        help="Do not wrap with withlock.sh gui-capture",
    )
    p_cuj.add_argument("--transport", choices=("auto", "unix", "tcp"), default="auto")

    p_mcp = sub.add_parser("mcp", help="Run as a standard JSON-RPC 2.0 stdio MCP server")
    p_mcp.add_argument(
        "--socket",
        "--addr",
        dest="socket",
        help="Optional Unix socket path or tcp://host:port to attach to",
    )
    return parser


def _run_channel_verb(ns: argparse.Namespace) -> int:
    if not ns.socket:
        print(
            "btrc-drive: no driver endpoint; pass --socket or set BTRC_DRIVER_SOCK",
            file=sys.stderr,
        )
        return 2
    args: dict[str, Any] = {}
    if ns.subcommand in ("command", "query"):
        args = {"name": ns.name, "arguments": ns.arguments}
        if ns.subcommand == "command":
            args["expectRevision"] = ns.expect_revision
            args["confirm"] = ns.confirm
    elif ns.subcommand == "journal":
        args = {"since": ns.since}
    client = AppDriverClient(ns.socket, timeout=ns.timeout)
    try:
        reply = call_channel_verb(CommandChannel(client, timeout=ns.timeout), ns.subcommand, args)
    except (CommandChannelError, OSError, ValueError) as exc:
        print(f"btrc-drive {ns.subcommand}: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()
    print(json.dumps(reply, indent=2))
    if ns.subcommand in ("command", "undo", "redo"):
        return 0 if outcome_is_done(reply) else 1
    return 0


def _run_cuj(ns: argparse.Namespace) -> int:
    from src.devex.driver.cuj import PASSES, load_journey, run_journey

    report = run_journey(
        load_journey(ns.journey),
        binary=ns.binary,
        extra_args=ns.args,
        passes=PASSES if ns.passes == "both" else (ns.passes,),
        report_path=ns.report,
        artifacts_dir=ns.artifacts_dir,
        timeout_sec=ns.timeout,
        use_lock=not ns.no_lock,
        transport=ns.transport,
        foreground=True if ns.foreground else None,
        watchdog_fail=False if ns.no_watchdog_fail else None,
        metal_debug=True if ns.metal_debug else None,
    )
    matched = sum(1 for row in report["equivalence"] if row["matched"])
    runs = " ".join(f"{mode}={'PASS' if result['passed'] else 'FAIL'}" for mode, result in report["passes"].items())
    print(f"{report['verdict']}: {report['journey']} {runs} matched={matched}/{len(report['equivalence'])}")
    for reason in report["failures"]:
        print(f"  FAIL: {reason}", file=sys.stderr)
    return 0 if report["passed"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    ns = parser.parse_args(argv)

    if ns.subcommand == "run":
        scenario = json.loads(Path(ns.scenario).read_text(encoding="utf-8"))
        report = run_scenario(
            scenario,
            binary=ns.binary,
            extra_args=ns.args,
            report_path=ns.report,
            artifacts_dir=ns.artifacts_dir,
            timeout_sec=ns.timeout,
            metal_debug=True if ns.metal_debug else None,
            use_lock=not ns.no_lock,
            watchdog_fail=False if ns.no_watchdog_fail else None,
            foreground=True if ns.foreground else None,
            transport=ns.transport,
        )
        tel = report.get("telemetry") or {}
        print(
            f"{report['verdict']}: {report['scenario']} "
            f"exit={report['exit_code']} "
            f"max_hitch={tel.get('max_hitch_ms', 0.0):.2f}ms "
            f"h33={tel.get('hitches_33ms', 0)} h100={tel.get('hitches_100ms', 0)} "
            f"frames={tel.get('frame_count', 0)} gpu_err={tel.get('gpu_errors', 0)} "
            f"phys={tel.get('phys_footprint_mb', 0.0):.1f}MB "
            f"hz={tel.get('display_refresh_hz', 0.0):.0f}"
        )
        for reason in report.get("failures", []):
            print(f"  FAIL: {reason}", file=sys.stderr)
        return 0 if report["passed"] else 1

    if ns.subcommand == "cmd":
        params = json.loads(ns.params) if ns.params else {}
        client = AppDriverClient(ns.socket, timeout=ns.timeout)
        try:
            resp = client.call(ns.method, params, timeout=ns.timeout)
            print(json.dumps(resp, indent=2))
            return 0 if resp.get("ok") else 1
        finally:
            client.close()

    if ns.subcommand == "diff":
        roi = [int(x) for x in ns.roi.split(",")] if ns.roi else None
        if ns.min_changed_pct is not None:
            res = assert_visual_change(
                ns.before_png,
                ns.after_png,
                roi=roi,
                min_changed_pct=ns.min_changed_pct,
                channel_tolerance=ns.tolerance,
            )
            print(json.dumps(res, indent=2))
            return 0 if res["passed"] else 1
        if ns.max_diff_pct is not None:
            res = assert_no_jump(
                ns.before_png,
                ns.after_png,
                roi=roi,
                max_diff_pct=ns.max_diff_pct,
                channel_tolerance=ns.tolerance,
            )
            print(json.dumps(res, indent=2))
            return 0 if res["passed"] else 1
        res = compare_pngs(ns.before_png, ns.after_png, roi=roi, channel_tolerance=ns.tolerance)
        print(json.dumps(res, indent=2))
        return 0

    if ns.subcommand in _CHANNEL_VERBS:
        return _run_channel_verb(ns)

    if ns.subcommand == "cuj":
        return _run_cuj(ns)

    if ns.subcommand == "mcp":
        return StdioMcpServer(socket_path=ns.socket).serve()

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
