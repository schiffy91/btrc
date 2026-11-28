"""GPUDevice reports the limits the driver granted (docs/design/gpu-native.md, 5.2, 6.5 and 9.2).

Against the recording fake, every limit accessor returns the fake's value
unchanged and a texture exactly at the 2D limit is created while one texel
more is refused before the driver is called. On a real device the limits are
the adapter's maxima, not WebGPU's defaults: at least 16384 texels on Apple
silicon, where a texture that wide is created.
"""

import os
import sys

import pytest

from tests.unit.python.gpu_library_fixtures import FRONTENDS, GpuLibraryProgram

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the fake GPU driver waits on POSIX threads")


@pytest.mark.parametrize("frontend", FRONTENDS)
def test_device_reports_the_fake_drivers_limits_unchanged(frontend: str, tmp_path, request) -> None:
    output = GpuLibraryProgram.create("Limits", tmp_path, fake=True).run(frontend, request)
    values = GpuLibraryProgram.values(output)
    assert values["maxTextureDimension2D"] == "20000"
    assert values["maxTextureDimension3D"] == "1500"
    assert values["maxTextureArrayLayers"] == "700"
    assert values["maxBufferSize"] == "5000000000"
    assert values["maxStorageBufferBindingSize"] == "3000000000"
    assert values["totalMemory"] == "34359738368"
    assert values["texture at the limit"] == "20000"
    assert "each edge must be between 1 and 20000" in values["past the limit"]
    assert values["buffer bytes"] == "4096"
    # The texture past the limit was refused by the front, not by the driver.
    assert values["texture creations that reached the driver"] == "1"
    assert output.rstrip().endswith("PASS: limits")


@pytest.mark.parametrize("frontend", FRONTENDS)
def test_real_device_grants_the_adapters_maxima(frontend: str, tmp_path, request) -> None:
    output = GpuLibraryProgram.create("RealLimits", tmp_path, fake=False).run(frontend, request)
    values = GpuLibraryProgram.values(output)
    limit = int(values["maxTextureDimension2D"])
    # WebGPU's default is 8192; every backend reports the adapter's maximum.
    assert limit >= 8192
    if sys.platform == "darwin" and os.uname().machine == "arm64":
        assert limit >= 16384
    assert values["texture at the limit"] == str(limit)
    assert output.rstrip().endswith("PASS: real limits")
