"""Verify the hosted Vulkan driver's collected cases and adapter in the lane's JUnit report."""

from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

DRIVER_SUITE = "tests/unit/python/test_gpu_vulkan_driver.py"


def check_report(collection: Path, junit: Path, icd: str) -> int:
    """Require every case from the driver suite. Other suites have their own skip policy."""
    prefix = DRIVER_SUITE + "::"
    expected = [line.removeprefix(prefix) for line in collection.read_text().splitlines() if line.startswith(prefix)]
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("Vulkan driver collection is empty or has duplicate node IDs")

    report = ET.parse(junit)
    classname = DRIVER_SUITE.removesuffix(".py").replace("/", ".")
    cases = report.findall(f".//testcase[@classname='{classname}']")
    if Counter(case.get("name") for case in cases) != Counter(expected):
        raise ValueError("Vulkan driver JUnit cases differ from the collected driver suite")
    for case in cases:
        for outcome in ("skipped", "failure", "error"):
            if case.find(outcome) is not None:
                raise ValueError(f"{case.get('name')} recorded {outcome}")

    properties = report.findall(".//testsuite/properties/property")
    devices = [item.get("value", "") for item in properties if item.get("name") == "vulkan.device"]
    manifests = [item.get("value") for item in properties if item.get("name") == "vulkan.icd"]
    if not icd or manifests != [icd] or len(devices) != 1 or not devices[0].startswith("llvmpipe ("):
        raise ValueError(f"expected lavapipe ICD {icd!r}, got {manifests!r} and adapter {devices!r}")
    return len(cases)


if __name__ == "__main__":
    collection, junit = map(Path, sys.argv[1:])
    passed = check_report(collection, junit, os.environ["BTRC_LAVAPIPE_ICD"])
    print(f"{passed} Vulkan driver cases passed on lavapipe")
