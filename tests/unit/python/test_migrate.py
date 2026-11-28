"""Unit tests for the token-aware Wave 10 migration codemod (`src.devex.migrate`)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from src.devex.migrate import BtrcMigrator, ManifestMigrator, main
from tests.harness.process_limits import TOOL_TIMEOUT

REPO = Path(__file__).resolve().parents[3]


def _migrate(source: str, filename: str = "Sample.btrc") -> tuple[str, list[str]]:
    result = BtrcMigrator().migrate_source(source, filename=filename)
    codes = [diag.code for diag in result.diagnostics]
    return result.migrated, codes


def test_preserves_comments_and_string_literals_while_migrating_fstring_exprs() -> None:
    source = (
        "// import Library.Vector; items.len() a.equals(b) 0755\n"
        "/* new Vector<int>() Platform.isMac() JSONValue.readFile(p) */\n"
        "import Library.Vector;\n"
        "void demo(Vector<int> items, string a, string b) {\n"
        '    string s = "items.len a.equals(b) 0600 Library.FileSystem";\n'
        '    string m = """new Vector<int>() Platform.isMac()""";\n'
        '    string f = f"raw=items.len() count={items.len()} eq={!a.equals(b)}";\n'
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "// import Library.Vector; items.len() a.equals(b) 0755" in migrated
    assert "/* new Vector<int>() Platform.isMac() JSONValue.readFile(p) */" in migrated
    assert 'string s = "items.len a.equals(b) 0600 Library.FileSystem";' in migrated
    assert 'string m = """new Vector<int>() Platform.isMac()""";' in migrated
    assert 'string f = f"raw=items.len() count={items.length} eq={a != b}";' in migrated
    assert "\nimport Library.Vector;\n" not in migrated


def test_import_rewrites_cover_all_domains_and_are_idempotent() -> None:
    source = (
        "import Library.Platform;\n"
        "import Library.CLI;\n"
        "import Library.Console;\n"
        "import Library.IO;\n"
        "import Library.FileSystem.Userspace;\n"
        "import Library.FileSystem.FileWatcher;\n"
        "import Library.Process;\n"
        "import Library.Daemon.DaemonControl;\n"
        "import Library.Terminal.PTYProcess;\n"
        "import Library.BackgroundJobs.WorkerPools;\n"
        "import Library.Graph;\n"
        "import Library.Compression.Gzip;\n"
        "import Library.Regex;\n"
        "import Library.Pattern;\n"
        "import Library.BitPattern;\n"
        "import Library.Crypto.Base64;\n"
        "import Library.TOML;\n"
        "import Library.Random;\n"
        "import Library.GUI.OpenType.Brotli.Decoder;\n"
        "import Library.GUI.Text.Grapheme;\n"
        "import Library.GUI.FreeType;\n"
        "import Library.GUI.Font;\n"
        "import Library.GUI.Shim;\n"
        "import Library.App;\n"
        "import Library.Tray.TrayModel;\n"
        "import Library.UI;\n"
        "import Library.UI.Element;\n"
        "import Library.Network.TCPStream;\n"
        "import Library.TLS.TLSStream;\n"
        "import Library.HTTP.HTTPClient;\n"
        "import Library.LocalApplicationChannel;\n"
        "import Library.Digest.SHA256;\n"
        "import Library.Crypto.SigningKey;\n"
        "import Library.Crypto.TrustedKeys;\n"
        "import Library.Crypto.SecureChannel;\n"
        "import Library.OwnedBuffer;\n"
        "import Library.SPSC;\n"
        "import Library.TLS.Linux.ClientStream;\n"
        "import Library.Realtime.RealtimeClock;\n"
        "import Library.Realtime.RealtimeClipTransport;\n"
        "import Library.Audio.AudioDevice;\n"
        "import Library.Image.PNG;\n"
        "import Library.HID;\n"
        "import Library.USB.USBHost;\n"
        "import Library.Bluetooth.BluetoothAdapter;\n"
        "import Library.Callback;\n"
        "import Library.DBus.DBusConnection;\n"
        "import Library.COM.COMApartment;\n"
        "import Library.Java.JavaVirtualMachine;\n"
        "import Library.GPU.GPUDevice;\n"
        "import Library.Testing;\n"
        "import ./LocalHelper.btrc;\n"
    )
    expected = (
        "import Library.System.Platform;\n"
        "import Library.System.CLI;\n"
        "import Library.System.Terminal.Console;\n"
        "import Library.System.FileSystem.IO;\n"
        "import Library.System.FUSE.Userspace;\n"
        "import Library.System.FileSystem.FileWatcher;\n"
        "import Library.System.Process;\n"
        "import Library.System.Daemon.DaemonControl;\n"
        "import Library.System.Terminal.PTYProcess;\n"
        "import Library.System.Concurrency.WorkerPools;\n"
        "import Library.System.Graph;\n"
        "import Library.Core.Compression.Gzip;\n"
        "import Library.Core.Text.Regex;\n"
        "import Library.Core.Text.Glob;\n"
        "import Library.Core.Bytes.BitPattern;\n"
        "import Library.Core.Bytes.Base64;\n"
        "import Library.Core.Data.TOML;\n"
        "import Library.Core.Math.Random;\n"
        "import Library.Core.Compression.Brotli.Decoder;\n"
        "import Library.Core.Text.Grapheme;\n"
        "import Library.UI.Fonts;\n"
        "import Library.UI.Fonts.Font;\n"
        "import Library.UI.Native.Shim;\n"
        "import Library.UI.Native;\n"
        "import Library.UI.Native.Tray.TrayModel;\n"
        "import Library.UI.Canvas;\n"
        "import Library.UI.Canvas.Element;\n"
        "import Library.Net.Sockets.TCPStream;\n"
        "import Library.Net.TLS.TLSStream;\n"
        "import Library.Net.HTTP.HTTPClient;\n"
        "import Library.Net.IPC;\n"
        "import Library.Crypto.Hash.SHA256;\n"
        "import Library.Crypto.Keys;\n"
        "import Library.Crypto.Keys.TrustedKeys;\n"
        "import Library.Crypto.Channel;\n"
        "import Library.Media.Realtime.OwnedBuffer;\n"
        "import Library.Media.Realtime.SPSC;\n"
        "import Library.Net.TLS.ClientStream;\n"
        "import Library.Media.Realtime.RealtimeClock;\n"
        "import Library.Media.Transport.RealtimeClipTransport;\n"
        "import Library.Media.Audio.AudioDevice;\n"
        "import Library.Media.Image.PNG;\n"
        "import Library.Hardware.HID;\n"
        "import Library.Hardware.USB.USBHost;\n"
        "import Library.Hardware.Bluetooth.BluetoothAdapter;\n"
        "import Library.Interop.Callback;\n"
        "import Library.Interop.DBus.DBusConnection;\n"
        "import Library.Interop.COM.COMApartment;\n"
        "import Library.Interop.Java.JavaVirtualMachine;\n"
        "import Library.GPU.GPUDevice;\n"
        "import Library.Testing;\n"
        "import ./LocalHelper.btrc;\n"
    )
    migrated, _ = _migrate(source)
    assert migrated == expected
    # Idempotency check
    second, _ = _migrate(migrated)
    assert second == expected


def test_prelude_stripping_braced_imports_and_strings_retention() -> None:
    only_builder = (
        "import Library.{Vector, Map, Strings,};\n"
        "import Library.{Set, Array, List, Iterable, Bytes, Math, JSON, DateTime, Timer};\n"
        "void main() { StringBuilder sb = StringBuilder(); }\n"
    )
    migrated_builder, _ = _migrate(only_builder)
    assert migrated_builder == "void main() { StringBuilder sb = StringBuilder(); }\n"

    uses_strings = (
        'import Library.{Vector, Strings, FileSystem};\nint main() { return Strings.startsWith("abc", "a") ? 0 : 1; }\n'
    )
    migrated_strings, _ = _migrate(uses_strings)
    assert migrated_strings == (
        "import Library.{Core.Text.Strings, System.FileSystem};\n"
        'int main() { return Strings.startsWith("abc", "a") ? 0 : 1; }\n'
    )

    uses_utf8 = "import Library.{Map, Strings};\nint main() { return UTF8.runeLength(65); }\n"
    migrated_utf8, _ = _migrate(uses_utf8)
    assert migrated_utf8 == ("import Library.Core.Text.Strings;\nint main() { return UTF8.runeLength(65); }\n")


def test_removed_modules_emit_warnings_and_stay_flagged() -> None:
    source = "import Library.Steam;\nimport Library.Result;\nimport Library.Crypto.Sodium;\nvoid main() {}\n"
    result = BtrcMigrator().migrate_source(source, filename="Removed.btrc")
    assert len(result.unmigrated_issues) == 3
    assert all(diag.code == "BTRC-MIG001" for diag in result.unmigrated_issues)


def test_length_rewrites_distinguish_collections_from_files_and_mutations() -> None:
    source = (
        "class Box {\n"
        "    public Vector<int> items = new Vector<int>();\n"
        "    public void reset() { self.len = 0; }\n"
        "}\n"
        "int measure(Vector<string> v, Array<int> a, CLIArgs args, OwnedBuffer buf, File f, string s) {\n"
        "    var dyn = [];\n"
        '    int hits = s.count("a");\n'
        "    long bytes = f.size();\n"
        "    int threads = ProcessThreads.count();\n"
        "    return v.len + v.len() + s.length() + a.size() + args.count() + buf.count() + dyn.size() + Box().items.size() + hits + (int)bytes + threads;\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "self.len = 0;" in migrated
    assert 's.count("a")' in migrated
    assert "f.size()" in migrated
    assert "ProcessThreads.count()" in migrated
    assert (
        "return v.length + v.length + s.length + a.length + args.length + buf.length + dyn.length + Box().items.length + hits + (int)bytes + threads;"
        in migrated
    )


def test_length_rewrites_cover_stdlib_classes_that_replaced_count() -> None:
    source = (
        "int measure(TrustedKeys keys, PollSet polls, UIStyleCache cache, RegularFileSnapshot snapshot, DuplexAudioOpenRequest request, Mixer mixer) {\n"
        '    var parsed = UIStyle.parse("gap: 4px");\n'
        "    AudioChannelSelection chosen = AudioChannelSelection.leading(2);\n"
        "    long bytes = snapshot.size();\n"
        "    return keys.count() + polls.count() + cache.count() + chosen.count() + request.inputChannels().count()\n"
        "        + request.outputChannels().count() + mixer.channels().count() + parsed.count() + inputChannels().count() + (int)bytes;\n"
        "}\n"
    )
    migrated, codes = _migrate(source)
    assert (
        "return keys.length + polls.length + cache.length + chosen.length + request.inputChannels().length\n"
        "        + request.outputChannels().length + mixer.channels().count() + parsed.count() + inputChannels().count() + (int)bytes;"
        in migrated
    )
    assert "snapshot.size()" in migrated
    # The three it cannot resolve are reported, and the file size is not.
    assert codes.count("BTRC-MIG005") == 3


def test_equals_rewrites_handle_negation_precedence_and_nested_calls() -> None:
    source = (
        "class Tag {\n"
        "    public string name;\n"
        "    public bool equals(Tag other) { return self.name.equals(other.name); }\n"
        "}\n"
        "bool check(Vector<string> a, Vector<string> b, string x, bool flag) {\n"
        '    bool same = a.get(b.len()).equals("ok");\n'
        "    bool diff = !a.get(0).equals(b.get(0));\n"
        "    bool rhsParen = x.equals(flag ? a.get(0) : b.get(0));\n"
        '    string txt = x.equals("y").toString();\n'
        '    assert(x.equals("ok"));\n'
        '    return same && diff && rhsParen && !txt.equals("");\n'
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "public bool equals(Tag other) { return self.name == other.name; }" in migrated
    assert 'bool same = a.get(b.length) == "ok";' in migrated
    assert "bool diff = a.get(0) != b.get(0);" in migrated
    assert "bool rhsParen = x == (flag ? a.get(0) : b.get(0));" in migrated
    assert 'string txt = (x == "y").toString();' in migrated
    assert 'assert(x == "ok");' in migrated
    assert 'txt != ""' in migrated


def test_new_collection_rewrites_respect_target_typing() -> None:
    source = (
        "class Holder {\n"
        "    public Vector<Vector<int>> grid = new Vector<Vector<int>>();\n"
        "    public Map<string, Vector<(int, string)>> index;\n"
        "    public Holder() { self.index = new Map<string, Vector<(int, string)>>(); }\n"
        "}\n"
        "Vector<int> build(bool empty) {\n"
        "    var inferred = new Vector<int>();\n"
        "    Vector<int> typed = new Vector<int>();\n"
        "    if (empty) { return new Vector<int>(); }\n"
        "    return typed;\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "public Vector<Vector<int>> grid = [];" in migrated
    assert "self.index = {};" in migrated
    assert "var inferred = new Vector<int>();" in migrated
    assert "Vector<int> typed = [];" in migrated
    assert "if (empty) { return []; }" in migrated


def test_modes_platform_and_json_read_file_rewrites() -> None:
    source = (
        "import Library.Platform;\n"
        "import Library.JSON;\n"
        "void setup(string path) {\n"
        "    int mode = 448;\n"
        "    chmod(path, 384);\n"
        "    mkdir(path, 493);\n"
        "    open(path, 0, (mode_t)420);\n"
        "    int perm = 0755;\n"
        "    int mask = 0600;\n"
        "    int width = 420;\n"
        "    if (Platform.isMac()) {\n"
        "        JSONValue? cfg = JSONValue.readFile(path);\n"
        "    }\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "import Library.System.Platform;" in migrated
    assert "import Library.System.FileSystem;" in migrated
    assert "import Library.JSON;" not in migrated
    assert "int mode = 0o700;" in migrated
    assert "chmod(path, 0o600);" in migrated
    assert "mkdir(path, 0o755);" in migrated
    assert "open(path, 0, (mode_t)0o644);" in migrated
    assert "int perm = 0o755;" in migrated
    assert "int mask = 0o600;" in migrated
    assert "int width = 420;" in migrated
    assert "if (Platform.isMacOS())" in migrated
    assert "JSONValue? cfg = JSONValue.parse(Path.readAll(path));" in migrated


def test_summary_flags_data_outcome_and_exit() -> None:
    source = (
        "FileOutcome readIt(Bytes buf) {\n"
        "    var ptr = buf.data;\n"
        "    if (ptr == null) { exit(1); }\n"
        "    return FileOutcome();\n"
        "}\n"
    )
    _, codes = _migrate(source)
    assert "BTRC-MIG002" in codes
    assert "BTRC-MIG003" in codes
    assert "BTRC-MIG004" in codes


# --- GPU stdlib migration (docs/design/gpu-native.md, section 6.5) ---


def _migrate_gpu(source: str, filename: str = "Sample.btrc") -> tuple[str, list[str]]:
    """The migrated text and the hand-port flags, after checking that a second run changes nothing."""
    result = BtrcMigrator().migrate_source(source, filename=filename)
    again = BtrcMigrator().migrate_source(result.migrated, filename=filename)
    assert again.migrated == result.migrated
    return result.migrated, [diag.message for diag in result.diagnostics if diag.code == "BTRC-MIG020"]


def test_gpu_imports_drop_webgpu_and_follow_the_buffer_and_texture_modules() -> None:
    source = (
        "import Library.GPU.GPUComputeProgram;\n"
        "import Library.GPU.GPUImageTexture;\n"
        "import Library.GPU.GPUStorageBuffer;\n"
        "import Library.GPU.GPUTexture;\n"
        "import Library.GPU.GPUUniformBuffer;\n"
        "import Library.GPU.WebGPU;\n"
        "void demo(GPUBuffer<float> weights, GPUTexture2D logo) {}\n"
    )
    migrated, flags = _migrate_gpu(source)
    assert migrated == (
        "import Library.GPU.GPUComputeProgram;\n"
        "import Library.GPU.GPUBuffer;\n"
        "import Library.GPU.GPUTexture;\n"
        "import Library.GPU.GPUUniformBuffer;\n"
        "void demo(GPUBuffer<float> weights, GPUTexture2D logo) {}\n"
    )
    assert flags == []

    braced, flags = _migrate_gpu(
        "import Library.{GPU.GPUDevice, GPU.WebGPU, GPU.GPUStorageBuffer};\nvoid demo(GPUDevice d) {}\n"
    )
    assert braced == "import Library.{GPU.GPUDevice, GPU.GPUBuffer};\nvoid demo(GPUDevice d) {}\n"
    assert flags == []


def test_gpu_imports_stay_while_the_file_still_names_what_they_provide() -> None:
    source = (
        "import Library.GPU.GPUImageTexture;\n"
        "import Library.GPU.GPUStorageBuffer;\n"
        "import Library.GPU.WebGPU;\n"
        "void demo(GPUStorageBuffer buffer, GPUImageTexture logo, WGPUTextureView view) {\n"
        "    logo.updateRegion(image, 0, 0, 4, 4);\n"
        "    wgpuTextureViewRelease(view);\n"
        "}\n"
    )
    migrated, flags = _migrate_gpu(source)
    # The declaration is retyped, so the texture import follows it; the other two have hand work left.
    assert migrated == (
        "import Library.GPU.GPUTexture;\n"
        "import Library.GPU.GPUStorageBuffer;\n"
        "import Library.GPU.WebGPU;\n"
        "void demo(GPUStorageBuffer buffer, GPUTexture2D logo, WGPUTextureView view) {\n"
        "    logo.updateRegion(image, 0, 0, 4, 4);\n"
        "    wgpuTextureViewRelease(view);\n"
        "}\n"
    )
    assert any("`updateRegion` has no mechanical port" in flag for flag in flags)
    assert any("`import Library.GPU.GPUStorageBuffer;` stays" in flag for flag in flags)
    assert any("`import Library.GPU.WebGPU;` stays" in flag for flag in flags)


def test_gpu_buffer_writes_and_readbacks_need_a_declared_typed_buffer() -> None:
    source = (
        "class Model {\n"
        "    private GPUBuffer<float> _weights;\n"
        "    private GPUBuffer<unsigned int> _ids;\n"
        "    private GPUStorageBuffer _legacy;\n"
        "    private GPUTexture2D _target;\n"
        "    void step(Array<float> data, Array<unsigned int> ids, GPUBuffer<int> counts, Array<int> ints) {\n"
        "        self._weights.writeFloats(data, 16);\n"
        "        self._weights.writeFloats(data);\n"
        "        self._weights.writeFloats(data, 0);\n"
        "        self._ids.writeUints(ids, base + 4);\n"
        "        counts.writeInts(ints, 2);\n"
        "        self._ids.writeFloats(data, 4);\n"
        "        self._legacy.writeFloats(data, 4);\n"
        "        other.writeFloats(data, 4);\n"
        "        var local = new GPUBuffer<float>(device, 4);\n"
        "        local.writeFloats(data, 1);\n"
        "        Array<float> a = self._weights.readbackFloats();\n"
        "        Array<unsigned int> b = self._ids.readbackUints();\n"
        "        Array<int> c = counts.readbackInts();\n"
        "        Array<float> pixels = self._target.readbackFloats();\n"
        "        Array<float> old = self._legacy.readbackFloats();\n"
        "    }\n"
        "}\n"
    )
    migrated, flags = _migrate_gpu(source)
    assert "self._weights.write(data, 0, 16);" in migrated
    assert migrated.count("self._weights.write(data);") == 2
    assert "self._ids.write(ids, 0, base + 4);" in migrated
    assert "counts.write(ints, 0, 2);" in migrated
    assert "local.write(data, 0, 1);" in migrated
    # A float write into a uint buffer, an untyped buffer and an undeclared receiver are not guessed.
    assert "self._ids.writeFloats(data, 4);" in migrated
    assert "self._legacy.writeFloats(data, 4);" in migrated
    assert "other.writeFloats(data, 4);" in migrated
    assert "Array<float> a = self._weights.toArray();" in migrated
    assert "Array<unsigned int> b = self._ids.toArray();" in migrated
    assert "Array<int> c = counts.toArray();" in migrated
    # Texture readbacks keep their name.
    assert "Array<float> pixels = self._target.readbackFloats();" in migrated
    assert "Array<float> old = self._legacy.readbackFloats();" in migrated
    assert sum("on a GPUStorageBuffer" in flag for flag in flags) == 2


def test_gpu_receivers_resolve_by_scope_not_by_name_alone() -> None:
    source = (
        "class First {\n"
        "    private GPUBuffer<float> buffer;\n"
        "    void run(Array<float> data) { self.buffer.writeFloats(data, 2); buffer.writeFloats(data, 3); }\n"
        "    void shadow(Array<float> data, Vector<Other> buffers) {\n"
        "        for buffer in buffers { buffer.writeFloats(data, 4); }\n"
        "        var buffer = self.lookup();\n"
        "        buffer.writeFloats(data, 5);\n"
        "    }\n"
        "}\n"
        "class Second {\n"
        "    private Other buffer;\n"
        "    void run(Array<float> data) { self.buffer.writeFloats(data, 6); }\n"
        "}\n"
    )
    migrated, _ = _migrate_gpu(source)
    assert "self.buffer.write(data, 0, 2); buffer.write(data, 0, 3);" in migrated
    assert "for buffer in buffers { buffer.writeFloats(data, 4); }" in migrated
    assert "buffer.writeFloats(data, 5);" in migrated
    assert "self.buffer.writeFloats(data, 6);" in migrated


def test_gpu_batch_noop_calls_are_deleted_only_as_statements() -> None:
    source = (
        "void demo(GPUDevice device, Other other, bool flush) {\n"
        "    var batch = GPUCommandBatch.begin(device);\n"
        "    batch.computeBarrier();\n"
        "    batch.endComputePass();\n"
        "    { batch.computeBarrier(); batch.submit(); }\n"
        "    if (flush) batch.computeBarrier();\n"
        "    other.computeBarrier();\n"
        "    batch.submitAndWait();\n"
        "}\n"
    )
    migrated, flags = _migrate_gpu(source)
    assert migrated == (
        "void demo(GPUDevice device, Other other, bool flush) {\n"
        "    var batch = GPUCommandBatch.begin(device);\n"
        "    { batch.submit(); }\n"
        "    if (flush) batch.computeBarrier();\n"
        "    other.computeBarrier();\n"
        "    batch.submitAndWait();\n"
        "}\n"
    )
    assert flags == []


def test_gpu_begin_render_pass_takes_render_targets() -> None:
    source = (
        "import Library.GPU.GPUCommandBatch;\n"
        "import Library.GPU.GPUTexture;\n"
        "import Library.System.CLI;\n"
        "void demo(GPUCommandBatch batch, GPUTexture2D target, GPUTexture2DArray atlas, GPURenderTargets ready, Other other) {\n"
        "    batch.beginRenderPass(target, 0.1, 0.2, 0.3, 1.0);\n"
        "    batch.beginRenderPass(target, (double)red(), 0.0, 0.0, 1.0, 0);\n"
        "    batch.beginRenderPass(target, 0.5);\n"
        "    batch.beginRenderPass(target);\n"
        "    batch.beginRenderPass(atlas, 0.0, 0.0, 0.0, 1.0, 3);\n"
        "    batch.beginRenderPass(ready);\n"
        "    batch.beginRenderPass(GPURenderTargets().color(target));\n"
        "    other.beginRenderPass(target, 0.0, 0.0, 0.0, 1.0);\n"
        "}\n"
    )
    migrated, flags = _migrate_gpu(source)
    assert migrated == (
        "import Library.GPU.GPUCommandBatch;\n"
        "import Library.GPU.GPUTexture;\n"
        "import Library.GPU.GPURenderPass;\n"
        "import Library.System.CLI;\n"
        "void demo(GPUCommandBatch batch, GPUTexture2D target, GPUTexture2DArray atlas, GPURenderTargets ready, Other other) {\n"
        "    batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, 0.1, 0.2, 0.3, 1.0));\n"
        "    batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, (double)red(), 0.0, 0.0, 1.0));\n"
        "    batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, 0.5, 0.0, 0.0, 1.0));\n"
        "    batch.beginRenderPass(GPURenderTargets().color(target, GPU_LOAD_CLEAR, 0.0, 0.0, 0.0, 1.0));\n"
        "    batch.beginRenderPass(atlas, 0.0, 0.0, 0.0, 1.0, 3);\n"
        "    batch.beginRenderPass(ready);\n"
        "    batch.beginRenderPass(GPURenderTargets().color(target));\n"
        "    other.beginRenderPass(target, 0.0, 0.0, 0.0, 1.0);\n"
        "}\n"
    )
    assert flags == [
        "`beginRenderPass` into an array layer: pass `GPURenderTargets().colorLayer(target, layer, ...)` by hand"
    ]

    # An import the file already has is not added again, and a file with no rewrite gains none.
    kept, _ = _migrate_gpu(
        "import Library.GPU.GPURenderPass;\nvoid demo(GPUCommandBatch batch, GPUTexture2D t) { batch.beginRenderPass(t, 0.0); }\n"
    )
    assert kept.count("import Library.GPU.GPURenderPass;") == 1
    untouched, _ = _migrate_gpu("void demo(GPUCommandBatch batch, GPURenderTargets t) { batch.beginRenderPass(t); }\n")
    assert "import" not in untouched


def test_gpu_texture_factories_fold_flags_into_usage() -> None:
    source = (
        "void demo(GPUDevice device, bool wantStorage, bool smooth) {\n"
        "    var a = GPUTexture.create2D(device, 4, 4, GPU_FORMAT_RGBA8_UNORM);\n"
        "    var b = GPUTexture.create2D(device, 4, 4, GPU_FORMAT_RGBA8_UNORM, true, false, true);\n"
        "    var c = GPUTexture.create2D(device, 4, 4, GPU_FORMAT_RGBA8_UNORM, false, false, false, false);\n"
        "    var d = GPUTexture.create2D(device, size.x, max(1, size.y), GPU_FORMAT_R8_UNORM, wantStorage, true, !smooth, smooth);\n"
        "    var e = GPUTexture.createArray(device, 4, 4, 8, GPU_FORMAT_RGBA8_UNORM, true, true, true);\n"
        "    var f = GPUTexture.createArray(device, 4, 4, 8, GPU_FORMAT_RGBA8_UNORM);\n"
        "    var g = GPUTexture.create3D(device, 4, 4, 4, GPU_FORMAT_RGBA16_FLOAT, true);\n"
        "    var h = GPUTexture.create3D(device, 4, 4, 4, GPU_FORMAT_RGBA16_FLOAT, false, false);\n"
        "    var i = GPUTexture.create2D(device, 4, 4);\n"
        "}\n"
    )
    migrated, _ = _migrate_gpu(source)
    assert "var a = GPUTexture2D.create(device, 4, 4, GPU_FORMAT_RGBA8_UNORM);" in migrated
    assert (
        "var b = GPUTexture2D.create(device, 4, 4, GPU_FORMAT_RGBA8_UNORM, "
        "GPU_TEXTURE_USE_SAMPLED | GPU_TEXTURE_USE_STORAGE | GPU_TEXTURE_USE_COPY_SOURCE);"
    ) in migrated
    assert (
        "var c = GPUTexture2D.create(device, 4, 4, GPU_FORMAT_RGBA8_UNORM, GPU_TEXTURE_USE_SAMPLED, false);" in migrated
    )
    assert (
        "var d = GPUTexture2D.create(device, size.x, max(1, size.y), GPU_FORMAT_R8_UNORM, "
        "GPU_TEXTURE_USE_SAMPLED | (wantStorage ? GPU_TEXTURE_USE_STORAGE : 0) | GPU_TEXTURE_USE_RENDER_TARGET"
        " | (!smooth ? GPU_TEXTURE_USE_COPY_SOURCE : 0), smooth);"
    ) in migrated
    assert (
        "var e = GPUTexture2DArray.create(device, 4, 4, 8, GPU_FORMAT_RGBA8_UNORM, "
        "GPU_TEXTURE_USE_SAMPLED | GPU_TEXTURE_USE_STORAGE | GPU_TEXTURE_USE_COPY_SOURCE, true);"
    ) in migrated
    assert "var f = GPUTexture2DArray.create(device, 4, 4, 8, GPU_FORMAT_RGBA8_UNORM);" in migrated
    assert (
        "var g = GPUTexture3D.create(device, 4, 4, 4, GPU_FORMAT_RGBA16_FLOAT, "
        "GPU_TEXTURE_USE_SAMPLED | GPU_TEXTURE_USE_COPY_SOURCE);"
    ) in migrated
    assert (
        "var h = GPUTexture3D.create(device, 4, 4, 4, GPU_FORMAT_RGBA16_FLOAT, GPU_TEXTURE_USE_SAMPLED, false);"
        in migrated
    )
    # Too few arguments to be the old factory: left for a human.
    assert "var i = GPUTexture.create2D(device, 4, 4);" in migrated


def test_gpu_texture_declarations_take_the_class_their_factory_makes() -> None:
    source = (
        "class Atlas {\n"
        "    public GPUTexture texture;\n"
        "    private GPUTexture? _volume = null;\n"
        "    private GPUTexture _adopted;\n"
        "    private GPUTexture _either;\n"
        "    public Atlas(GPUDevice device, GPUTexture given, bool flat) {\n"
        "        self.texture = GPUTexture.createArray(device, 8, 8, 4, GPU_FORMAT_RGBA8_UNORM);\n"
        "        self._volume = GPUTexture.create3D(device, 8, 8, 8, GPU_FORMAT_RGBA8_UNORM);\n"
        "        self._adopted = given;\n"
        "        if (flat) { self._either = GPUTexture.create2D(device, 8, 8, GPU_FORMAT_RGBA8_UNORM); }\n"
        "        else { self._either = self._volume; }\n"
        "    }\n"
        "    public GPUTexture layers() { return self.texture; }\n"
        "    public GPUTexture? volume() { if (self._volume == null) { return null; } return self._volume; }\n"
        "    public GPUTexture any(bool first) { if (first) { return self.texture; } return self._adopted; }\n"
        "    public GPUTexture fresh(GPUDevice device, Image image) {\n"
        "        GPUTexture made = GPUTexture.create2D(device, 2, 2, GPU_FORMAT_R8_UNORM);\n"
        "        GPUTexture alias = made;\n"
        "        made = GPUTexture2D.fromImage(device, image);\n"
        "        return alias;\n"
        "    }\n"
        "}\n"
        "class Preview {\n"
        "    public GPUTexture texture;\n"
        "    public Preview(GPUDevice device) { self.texture = GPUTexture.create2D(device, 1, 1, GPU_FORMAT_R8_UNORM); }\n"
        "}\n"
        "interface ITextureSink { void accept(GPUTexture texture); }\n"
    )
    migrated, flags = _migrate_gpu(source)
    assert "    public GPUTexture2DArray texture;\n    private GPUTexture3D? _volume = null;" in migrated
    assert "public GPUTexture2DArray layers()" in migrated
    assert "public GPUTexture3D? volume()" in migrated
    assert "GPUTexture2D made = GPUTexture2D.create(device, 2, 2, GPU_FORMAT_R8_UNORM);" in migrated
    assert "GPUTexture2D alias = made;" in migrated
    assert "public GPUTexture2D fresh(GPUDevice device, Image image)" in migrated
    # The same field name in another class is its own declaration.
    assert "class Preview {\n    public GPUTexture2D texture;" in migrated
    # A parameter, a field fed by one, a field with two kinds and a mixed return need a human.
    assert "private GPUTexture _adopted;" in migrated
    assert "private GPUTexture _either;" in migrated
    assert "GPUTexture given, bool flat" in migrated
    assert "public GPUTexture any(bool first)" in migrated
    assert "void accept(GPUTexture texture);" in migrated
    assert sum("choose GPUTexture2D, GPUTexture2DArray or GPUTexture3D by hand" in flag for flag in flags) == 4
    assert flags.count("`GPUTexture any(...)`: choose the returned texture class by hand") == 1


def test_gpu_texture_format_helpers_move_to_gpu_texture_formats() -> None:
    source = (
        "int demo(GPUTextureFormat f, unsigned short bits, Other other) {\n"
        "    float one = GPUTexture.halfToFloat(bits);\n"
        "    if (!GPUTexture.isFilterableFormat(f)) { return other.GPUTexture.bytesPerPixel(f); }\n"
        "    return GPUTexture.bytesPerPixel(f);\n"
        "}\n"
    )
    migrated, _ = _migrate_gpu(source)
    assert "float one = GPUTextureFormats.halfToFloat(bits);" in migrated
    assert "if (!GPUTextureFormats.isFilterable(f)) { return other.GPUTexture.bytesPerPixel(f); }" in migrated
    assert "return GPUTextureFormats.bytesPerPixel(f);" in migrated


def test_gpu_image_texture_becomes_a_texture_2d_from_an_image() -> None:
    source = (
        "import Library.GPU.GPUImageTexture;\n"
        "class Logo {\n"
        "    private GPUImageTexture? _texture = null;\n"
        "    private Counter _counter;\n"
        "    void load(GPUDevice device, Image image) {\n"
        "        self._texture = GPUImageTexture(device, image);\n"
        "        var extra = new GPUImageTexture(device, image);\n"
        "        extra.update(image);\n"
        "        self._texture.update(image);\n"
        "        self._counter.update(image);\n"
        "    }\n"
        "}\n"
    )
    migrated, flags = _migrate_gpu(source)
    assert migrated == (
        "import Library.GPU.GPUTexture;\n"
        "class Logo {\n"
        "    private GPUTexture2D? _texture = null;\n"
        "    private Counter _counter;\n"
        "    void load(GPUDevice device, Image image) {\n"
        "        self._texture = GPUTexture2D.fromImage(device, image);\n"
        "        var extra = GPUTexture2D.fromImage(device, image);\n"
        "        extra.uploadImage(image);\n"
        "        self._texture.uploadImage(image);\n"
        "        self._counter.update(image);\n"
        "    }\n"
        "}\n"
    )
    assert flags == []


def test_gpu_surface_native_accessors_take_their_new_names() -> None:
    source = (
        "class View {\n"
        "    private GPUSurfaceRenderer _surface;\n"
        "    private GPUTexture2D _target;\n"
        "    void draw(GPUSurfaceRenderer given, GPUDevice device, GPUTexture2D backing) {\n"
        "        var format = self._surface.nativeFormat();\n"
        "        var pass = given.nativePass();\n"
        "        var encoder = given.nativeEncoder();\n"
        "        var frame = self._surface.nativeTexture();\n"
        "        var offscreen = GPUSurfaceRenderer.offscreen(device, backing);\n"
        "        var other = offscreen.nativeFormat();\n"
        "        var raw = self._target.nativeTexture();\n"
        "        var nested = self.view().frameRenderer().nativeFormat();\n"
        "    }\n"
        "}\n"
    )
    migrated, _ = _migrate_gpu(source)
    assert "var format = self._surface.format();" in migrated
    assert "var pass = given.pass();" in migrated
    assert "var encoder = given.batch();" in migrated
    assert "var frame = self._surface.frameTexture();" in migrated
    assert "var other = offscreen.format();" in migrated
    # Another class's method of the same name, and a receiver the file does not declare, stay.
    assert "var raw = self._target.nativeTexture();" in migrated
    assert "var nested = self.view().frameRenderer().nativeFormat();" in migrated


def test_gpu_migration_leaves_the_gpu_stdlib_itself_alone() -> None:
    source = (
        "import Library.GPU.WebGPU;\n"
        "class GPUTexture {\n"
        "    class GPUTexture create2D(GPUDevice device, int width, int height, GPUTextureFormat format) {\n"
        "        return GPUTexture(device, width, height, format);\n"
        "    }\n"
        "    class int bytesPerPixel(GPUTextureFormat format) { return 4; }\n"
        "    int rowBytes() { return self._width * GPUTexture.bytesPerPixel(self._format); }\n"
        "}\n"
    )
    assert _migrate_gpu(source) == (source, [])
    caller = "void demo(GPUSurfaceRenderer surface) { var f = surface.nativeFormat(); }\n"
    assert _migrate_gpu(caller, filename="src/stdlib/GPU/GPUProgram.btrc") == (
        caller,
        [],
    )
    # A static method that returns a GPU class does not make its file the stdlib.
    factory = (
        "class Loader {\n"
        "    class GPUTexture load(GPUDevice device) { return GPUTexture.create2D(device, 1, 1, GPU_FORMAT_R8_UNORM); }\n"
        "}\n"
    )
    migrated, _ = _migrate_gpu(factory)
    assert (
        "class GPUTexture2D load(GPUDevice device) { return GPUTexture2D.create(device, 1, 1, GPU_FORMAT_R8_UNORM); }"
        in migrated
    )


def test_btrc_toml_manifest_updates_and_warnings(tmp_path: Path) -> None:
    manifest = tmp_path / "btrc.toml"
    manifest.write_text(
        "manifest-version = 1\n\n"
        "[package]\n"
        'name = "demo"\n'
        'exports = ["App", "Result", "Steam"]\n\n'
        "[dependencies]\n"
        'Steam = { path = "../stdlib/Steam" }\n'
        'GUI = { path = "../btrc/src/stdlib/GUI" }\n'
        'WebView = { path = "../btrc/packages/embedded-web" }\n',
        encoding="utf-8",
    )
    result = BtrcMigrator().migrate_file(manifest)
    assert 'exports = ["App"]' in result.migrated
    assert "Steam =" not in result.migrated
    assert "../btrc/src/stdlib/UI/Native" in result.migrated
    assert "../btrc/src/stdlib/UI/Native/WebView" in result.migrated
    assert any(diag.code == "BTRC-MIG001" for diag in result.diagnostics)
    # Manifest migration must be idempotent.
    second = ManifestMigrator.migrate(result.migrated, manifest)
    assert not second.changed


def test_cli_modes_c_compat_skip_diff_check_and_in_place(tmp_path: Path, capsys) -> None:
    c_compat_dir = tmp_path / "tests" / "corpus" / "c_compat"
    c_compat_dir.mkdir(parents=True)
    c_compat_file = c_compat_dir / "LegacyC.btrc"
    c_compat_orig = "import Library.Vector;\nint main() { return 0755; }\n"
    c_compat_file.write_text(c_compat_orig, encoding="utf-8")

    app_file = tmp_path / "App.btrc"
    app_file.write_text(
        "import Library.Vector;\nimport Library.Platform;\nbool main() { return Platform.isMac(); }\n",
        encoding="utf-8",
    )

    assert main(["--check", "--diff", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "--- " in captured.out
    assert "+import Library.System.Platform;" in captured.out
    assert "skipped 1 c_compat file(s)" in captured.err

    assert main(["--dry-run", str(tmp_path)]) == 0
    assert "Library.Platform" in app_file.read_text(encoding="utf-8")

    assert main(["--in-place", str(tmp_path)]) == 0
    assert c_compat_file.read_text(encoding="utf-8") == c_compat_orig
    assert app_file.read_text(encoding="utf-8") == (
        "import Library.System.Platform;\nbool main() { return Platform.isMacOS(); }\n"
    )
    assert main(["--check", str(tmp_path)]) == 0


def test_module_cli_invocation_works(tmp_path: Path) -> None:
    sample = tmp_path / "Sample.btrc"
    sample.write_text(
        "import Library.CLI;\nint main(CLIArgs a) { return a.count(); }\n",
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, "-m", "src.devex.migrate", "--dry-run", "--diff", str(sample)],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
        timeout=TOOL_TIMEOUT,
    )
    assert proc.returncode == 0, proc.stderr
    assert "+import Library.System.CLI;" in proc.stdout
    assert "+int main(CLIArgs a) { return a.length; }" in proc.stdout
