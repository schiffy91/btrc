"""Dual-compiler tests for pure-BTRC HTTPProxy IPv4/IPv6 CIDR matching."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from tests.harness.toolchains import C_COMPILE_TIMEOUT, TOOL_TIMEOUT, configured_c_compiler

REPO = Path(__file__).resolve().parents[3]

TEST_SOURCE = r"""
import "./HTTPProxy.btrc";
import Library.Net.HTTP.HTTPExchange;
import Library.Testing.Expect;

#include <stdlib.h>

int main() {
	// IPv4 exact and CIDR prefix matching
	Expect.intEq(HTTPProxy.matchNetwork("127.0.0.1", "127.0.0.1"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("127.0.0.1", "127.0.0.2"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("127.1.2.3", "127.0.0.0/8"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("128.0.0.1", "127.0.0.0/8"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("10.20.30.40", "10.20.0.0/16"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.250", "192.168.1.128/25"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.127", "192.168.1.128/25"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.1", "0.0.0.0/0"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.1", "192.168.1.1/32"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.1", "192.168.1.1/33"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.1", "192.168.1.1/"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("192.168.1.1", "192.168.1.1/abc"), 0);

	// Reject leading zeros and out-of-range octets (inet_pton semantics)
	Expect.intEq(HTTPProxy.matchNetwork("0127.0.0.1", "127.0.0.0/8"), -1);
	Expect.intEq(HTTPProxy.matchNetwork("256.0.0.1", "256.0.0.1"), -1);
	Expect.intEq(HTTPProxy.matchNetwork("127.0.0.1", "0127.0.0.1"), 0);

	// IPv6 exact, compressed ::, trailing ::, IPv4-mapped, and CIDR
	Expect.intEq(HTTPProxy.matchNetwork("::1", "::1"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("::1", "0:0:0:0:0:0:0:1"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("::1", "::/127"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("::2", "::/127"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("fe80::1234:5678", "fe80::/10"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("fec0::1", "fe80::/10"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("2001:db8:abcd:0012::1", "2001:0db8:abcd::/48"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("2001:db8:abce::1", "2001:db8:abcd::/48"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("::ffff:192.0.2.128", "::ffff:192.0.2.0/120"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("::ffff:192.0.3.1", "::ffff:192.0.2.0/120"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("::", "::/0"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("::1", "::1/128"), 1);
	Expect.intEq(HTTPProxy.matchNetwork("::1", "::1/129"), 0);

	// Cross-family never matches
	Expect.intEq(HTTPProxy.matchNetwork("127.0.0.1", "::1"), 0);
	Expect.intEq(HTTPProxy.matchNetwork("::1", "127.0.0.1"), 0);

	// Invalid IPv6 syntax falls through as non-numeric (-1) for host or 0 for entry
	Expect.intEq(HTTPProxy.matchNetwork("1::2::3", "::/0"), -1);
	Expect.intEq(HTTPProxy.matchNetwork("1:2:3:4:5:6:7::8", "::/0"), -1);
	Expect.intEq(HTTPProxy.matchNetwork(":1", "::/0"), -1);
	Expect.intEq(HTTPProxy.matchNetwork("1:", "::/0"), -1);
	Expect.intEq(HTTPProxy.matchNetwork(":::", "::/0"), -1);
	Expect.intEq(HTTPProxy.matchNetwork("example.com", "127.0.0.0/8"), -1);
	Expect.intEq(HTTPProxy.matchNetwork("localhost", "localhost"), -1);

	// End-to-end HTTPProxy.bypasses()
	Expect.intEq(setenv("no_proxy", "127.0.0.0/8, fe80::/10, .internal.example", 1), 0);
	Expect.isTrue(HTTPProxy.bypasses(HTTPClientAddress(false, "", "127.42.0.1", 8080, "/")));
	Expect.isTrue(HTTPProxy.bypasses(HTTPClientAddress(true, "", "[fe80::1]", 443, "/")));
	Expect.isTrue(HTTPProxy.bypasses(HTTPClientAddress(true, "", "api.internal.example", 443, "/")));
	Expect.isTrue(!HTTPProxy.bypasses(HTTPClientAddress(true, "", "192.168.1.5", 443, "/")));
	Expect.isTrue(!HTTPProxy.bypasses(HTTPClientAddress(true, "", "example.org", 443, "/")));

	print("PASS HTTPProxyBypass");
	return 0;
}
"""


def test_http_proxy_bypass_pure_btrc_both_compilers(tmp_path: Path, semantic_btrcc: Path) -> None:
    shutil.copy2(REPO / "src/stdlib/Net/HTTP/Unix/HTTPProxy.btrc", tmp_path / "HTTPProxy.btrc")
    source = tmp_path / "ProxyBypassTest.btrc"
    source.write_text(TEST_SOURCE, encoding="utf-8")
    cc = configured_c_compiler()

    for name in ("python", "selfhost"):
        c_out = tmp_path / f"proxy_{name}.c"
        exe = tmp_path / f"proxy_{name}"
        if name == "selfhost":
            res = subprocess.run(
                [str(semantic_btrcc), str(source)],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
            )
            assert res.returncode == 0, f"{name} transpile failed:\n{res.stderr}"
            c_out.write_text(res.stdout, encoding="utf-8")
        else:
            res = subprocess.run(
                [sys.executable, "-m", "src.compiler.python.main", str(source), "-o", str(c_out)],
                cwd=REPO,
                capture_output=True,
                text=True,
                timeout=TOOL_TIMEOUT,
            )
            assert res.returncode == 0, f"{name} transpile failed:\n{res.stderr}"
        comp = subprocess.run(
            [
                *cc,
                "-std=c11",
                "-pedantic-errors",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                str(c_out),
                "-lm",
                "-o",
                str(exe),
            ],
            capture_output=True,
            text=True,
            timeout=C_COMPILE_TIMEOUT,
        )
        assert comp.returncode == 0, f"{name} C11 compile failed:\n{comp.stderr}"
        ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=TOOL_TIMEOUT)
        assert ran.returncode == 0 and ran.stdout.strip() == "PASS HTTPProxyBypass", (
            ran.returncode,
            ran.stdout,
            ran.stderr,
        )
