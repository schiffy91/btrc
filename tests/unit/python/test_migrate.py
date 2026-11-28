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


def test_prelude_stripping_braced_imports_and_strings() -> None:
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
    # Strings and UTF8 resolve through the Core prelude with no import.
    assert migrated_strings == (
        'import Library.System.FileSystem;\nint main() { return Strings.startsWith("abc", "a") ? 0 : 1; }\n'
    )

    uses_utf8 = "import Library.{Map, Strings};\nint main() { return UTF8.runeLength(65); }\n"
    migrated_utf8, _ = _migrate(uses_utf8)
    assert migrated_utf8 == "int main() { return UTF8.runeLength(65); }\n"

    # A tree transpiled with --no-stdlib has no prelude, so it keeps every import.
    kept = BtrcMigrator(keep_prelude_imports=True).migrate_source(uses_strings, filename="Kept.btrc")
    assert kept.migrated.startswith("import Library.{Core.Collections.Vector, Core.Text.Strings, System.FileSystem};\n")
    assert kept.prelude_imports_removed == 0
    assert BtrcMigrator().migrate_source(uses_strings, filename="Kept.btrc").prelude_imports_removed == 2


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


def test_length_rewrite_preserves_project_fields_and_methods() -> None:
    source = (
        "class Header { public int len; public int countBytes() { return self.len; } }\n"
        "class Packet extends Header {}\n"
        "class Record { public int len() { return 7; } }\n"
        "int sum(Packet packet, Record record, Vector<int> values) {\n"
        "    return packet.len + record.len() + values.len();\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "return self.len;" in migrated
    assert "return packet.len + record.len() + values.length;" in migrated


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
        "        + request.outputChannels().length + mixer.channels().count() + parsed.length + inputChannels().count() + (int)bytes;"
        in migrated
    )
    assert "snapshot.size()" in migrated
    # UIStyle.parse is typed through the stdlib's declarations. The two it cannot
    # resolve are reported, and the file size is not.
    assert codes.count("BTRC-MIG005") == 2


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
    assert "JSONValue? cfg = Path.readJSON(path);" in migrated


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
    # A package's own exports are its own modules, whatever their names.
    assert 'exports = ["App", "Result", "Steam"]' in result.migrated
    # A dependency on the retired stdlib module is dropped.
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


def test_private_file_read_predicates_keep_their_pre_restructure_meaning() -> None:
    # nixos RootSecretFile.read and SunshineCredentials.read: `ok()` meant the read did not fail,
    # and a missing secret is not a failure, so it must not become the narrower `isRead()`.
    source = (
        "class RootSecretFile {\n"
        "    public PrivateFileReadOutcome read(int maximumBytes) {\n"
        "        var result = self.lease.readRegularChild(PathTools.basename(self.path), maximumBytes);\n"
        '        if (!result.ok()) { throw "Cannot safely read secret storage"; }\n'
        "        return result;\n"
        "    }\n"
        "    public JSONValue credentials() {\n"
        '        var read = self.lease.readRegularChild("credentials.json", 4 * 1024 * 1024);\n'
        '        if (!read.ok()) { throw "Unsafe credential file ownership, type, or permissions"; }\n'
        "        if (!read.found()) { return JSONValue.makeNull(); }\n"
        '        return self.lease.readRegularChild("other", 8).ok() ? JSONValue.makeNull() : read.json();\n'
        "    }\n"
        "    public PrivateFileReadOutcome refuse(FileSystemError error, PrivateFileReadOutcome previous) {\n"
        "        if (previous.kind() == PRIVATE_FILE_READ_FAILED) { return PrivateFileReadOutcome.missing(); }\n"
        "        return PrivateFileReadOutcome.failed(error);\n"
        "    }\n"
        "}\n"
        "bool restructured(PrivateFileRead fresh) { return fresh.ok(); }\n"
    )
    migrated, codes = _migrate(source)
    assert migrated == (
        "class RootSecretFile {\n"
        "    public PrivateFileRead read(int maximumBytes) {\n"
        "        var result = self.lease.readRegularChild(PathTools.basename(self.path), maximumBytes);\n"
        '        if (result.isFailed()) { throw "Cannot safely read secret storage"; }\n'
        "        return result;\n"
        "    }\n"
        "    public JSONValue credentials() {\n"
        '        var read = self.lease.readRegularChild("credentials.json", 4 * 1024 * 1024);\n'
        '        if (read.isFailed()) { throw "Unsafe credential file ownership, type, or permissions"; }\n'
        "        if (!read.isRead()) { return JSONValue.makeNull(); }\n"
        '        return !self.lease.readRegularChild("other", 8).isFailed() ? JSONValue.makeNull() : read.json();\n'
        "    }\n"
        "    public PrivateFileRead refuse(FileSystemError error, PrivateFileRead previous) {\n"
        "        if (previous.kind() == PRIVATE_FILE_FAILED) { return PrivateFileRead.Missing(); }\n"
        "        return PrivateFileRead.Failed(error);\n"
        "    }\n"
        "}\n"
        # Written against the restructured stdlib, where ok() meant data was read.
        "bool restructured(PrivateFileRead fresh) { return fresh.isRead(); }\n"
    )
    # Every removed ok() is reported, and the renamed bag type is not a manual-review flag.
    assert codes.count("BTRC-MIG007") == 4
    assert "BTRC-MIG003" not in codes
    assert _migrate(migrated)[0] == migrated


def _migrate_tree(tmp_path: Path, files: dict[str, str]) -> dict[str, tuple[str, list[str]]]:
    """Migrate a small project in place, as `btrc-migrate -i`: every file types the others."""
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    summary = BtrcMigrator().run([str(tmp_path)])
    return {
        str(result.path.relative_to(tmp_path)): (result.migrated, [diag.code for diag in result.diagnostics])
        for result in summary.results
    }


def test_steam_cli_keeps_its_own_steam_export_and_dependency(tmp_path: Path) -> None:
    # schiffy91/steam-cli is the package named Steam; only a path into the stdlib is the retired module.
    (tmp_path / "tests").mkdir()
    package = tmp_path / "btrc.toml"
    package.write_text(
        'manifest-version = 1\n\n[package]\nname = "Steam"\nexports = ["Steam", "SteamShortcuts"]\n', encoding="utf-8"
    )
    tests = tmp_path / "tests" / "btrc.toml"
    tests.write_text(
        'manifest-version = 1\n\n[package]\nname = "steam_cli_tests"\n\n[dependencies]\nSteam = { path = ".." }\n',
        encoding="utf-8",
    )
    for manifest in (package, tests):
        result = BtrcMigrator().migrate_file(manifest)
        assert not result.changed
        assert result.diagnostics == []
    stdlib = tmp_path / "old" / "btrc.toml"
    stdlib.parent.mkdir()
    stdlib.write_text(
        'manifest-version = 1\n\n[package]\nname = "btrc_stdlib_runtime"\nexports = ["Vector", "Steam"]\n\n'
        '[dependencies]\nSteam = { path = "src/stdlib/Steam" }\n',
        encoding="utf-8",
    )
    retired = BtrcMigrator().migrate_file(stdlib)
    assert 'exports = ["Vector"]' in retired.migrated and "Steam =" not in retired.migrated


def test_json_reads_use_path_read_json() -> None:
    # vpn src/Settings.btrc, and the codemod's own earlier output.
    source = (
        "import Library.JSON;\n"
        "class Settings {\n"
        "    public string path;\n"
        "    public JSONValue load() {\n"
        "        JSONValue stored = JSONValue.readFile(self.path);\n"
        '        return JSONValue.parse(Path.readAll(self.path + ".bak")).get("x") ?? stored;\n'
        "    }\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "JSONValue stored = Path.readJSON(self.path);" in migrated
    assert 'return Path.readJSON(self.path + ".bak").get("x") ?? stored;' in migrated
    assert migrated.startswith("import Library.System.FileSystem;\n")


def test_cli_args_main_takes_a_vector_of_arguments() -> None:
    # vpn tests/Tunnel.btrc and the 76 nixos programs written the same way.
    source = (
        "import Library.CLI;\n"
        "int main(int argc, char** argv) {\n"
        "    try {\n"
        '        var lab = Lab(CLIArgs(argc, argv).require(0, "Supply the lab\'s descriptor"));\n'
        "        lab.startAll();\n"
        "    } catch (string error) { return 1; }\n"
        "    return 0;\n"
        "}\n"
    )
    migrated, codes = _migrate(source)
    assert "int main(Vector<string> args) {" in migrated
    assert 'var lab = Lab(CLIArgs.from(args).require(0, "Supply the lab\'s descriptor"));' in migrated
    assert "BTRC-MIG008" not in codes
    # argc used for something else: the signature stays, and the call is flagged with its replacement.
    other = "int main(int argc, char** argv) {\n    var cli = CLIArgs(argc, argv);\n    return argc > 3 ? 1 : cli.length;\n}\n"
    migrated_other, other_codes = _migrate(other)
    assert "int main(int argc, char** argv)" in migrated_other and "CLIArgs(argc, argv)" in migrated_other
    assert other_codes.count("BTRC-MIG008") == 1


def test_file_reads_and_provider_internals_move_to_public_forms() -> None:
    # proton-sge tools/Runtime.btrc.
    source = (
        "import Library.Process;\n"
        "import Library.FileSystem;\n"
        "class ProtonRuntime {\n"
        "    class void set(Vector<string> environment, string name, string value) {\n"
        "        for (int i = 0; i < environment.len; i++) {\n"
        '            if (ChildProcessEnvironment.assignmentHasName(environment.get(i), name)) { environment.set(i, name + "=" + value); return; }\n'
        "        }\n"
        "    }\n"
        "    class Bytes procBytes(string path) {\n"
        "        var data = Bytes();\n"
        "        var opened = FileHandle.openExact(path);\n"
        "        if (!opened.ok()) { return data; }\n"
        "        var file = opened.value();\n"
        "        while (data.length() < 1048576) {\n"
        "            var chunk = file.readAt(data.length(), 8192);\n"
        "            if (!chunk.ok() && protonIsInterrupted(chunk.error().nativeCode())) { continue; }\n"
        "            if (chunk.kind() != FILE_READ_DATA) { break; }\n"
        "            data.appendBytes(chunk.bytes());\n"
        "        }\n"
        "        return data;\n"
        "    }\n"
        "    public void prepare(string prefix) {\n"
        '        var wrapper = ChildProcessExecutable.resolve("battlenet", "", [], []);\n'
        "        int bound = ChildProcess.descriptorCloseBound();\n"
        "        FileSystem.removeRecursivePath(prefix);\n"
        "    }\n"
        "}\n"
    )
    migrated, codes = _migrate(source)
    assert "if (ChildProcess.assignmentHasName(environment.get(i), name))" in migrated
    assert "if (chunk.isFailed() && protonIsInterrupted(chunk.error().nativeCode())) { continue; }" in migrated
    assert "if (chunk.kind() != FS_READ_DATA) { break; }" in migrated
    # The open result keeps its own ok(): FileHandleOpen still declares it.
    assert "if (!opened.ok()) { return data; }" in migrated
    assert 'var wrapper = (ChildProcess.findExecutable("battlenet", "", [], []) ?? "");' in migrated
    assert "int bound = ChildProcess.descriptorCloseBound();" in migrated
    assert "FileSystem.removeRecursive(prefix);" in migrated
    assert codes.count("BTRC-MIG007") == 1


def test_pattern_calls_follow_the_glob_import() -> None:
    # immutability src/lib/DiffScanner.btrc.
    source = (
        "import Library.Pattern;\n"
        "bool matchesPath(string pattern, string path) { return Pattern.matches(pattern.toLower(), path.toLower()); }\n"
        "bool any(Vector<string> patterns, string path) { return Pattern.anyMatches(patterns, path); }\n"
    )
    migrated, _ = _migrate(source)
    assert migrated == (
        "import Library.Core.Text.Glob;\n"
        "bool matchesPath(string pattern, string path) { return Glob.matches(pattern.toLower(), path.toLower()); }\n"
        "bool any(Vector<string> patterns, string path) { return Glob.anyMatches(patterns, path); }\n"
    )
    # Without the old import, a Pattern is the program's own.
    assert (
        _migrate("bool m(Pattern p) { return Pattern.matches(p); }\n")[0]
        == "bool m(Pattern p) { return Pattern.matches(p); }\n"
    )


def test_size_on_receivers_typed_in_other_files(tmp_path: Path) -> None:
    # semu: a JSONValue from a helper module, a Vector field of an imported class, a call result.
    migrated = _migrate_tree(
        tmp_path,
        {
            "lib/Json.btrc": (
                "class SemuJson {\n"
                "    class Vector<string> strings(JSONValue value) { return []; }\n"
                "    class JSONValue read(string path) { return Path.readJSON(path); }\n"
                "}\n"
                "class LaunchChoice { public Vector<string> ids = []; public int launched = 0; }\n"
            ),
            "Main.btrc": (
                "import ./lib/Json.btrc;\n"
                "int count(LaunchChoice choice, string path) {\n"
                "    var value = SemuJson.read(path);\n"
                "    for (int index = 0; index < value.size(); index++) { print(index); }\n"
                "    if (choice.launched >= choice.ids.size()) { return 0; }\n"
                '    var places = value.get("places");\n'
                "    bool valid = SemuJson.strings(places).size() == places.size();\n"
                "    return valid ? 1 : 0;\n"
                "}\n"
            ),
        },
    )
    text, codes = migrated["Main.btrc"]
    assert "index < value.length;" in text
    assert "choice.launched >= choice.ids.length" in text
    assert "bool valid = SemuJson.strings(places).length == places.length;" in text
    assert "BTRC-MIG005" not in codes


def test_size_of_a_project_class_that_declares_size_stays(tmp_path: Path) -> None:
    # drive declares its own size(); its JSONValue sizes are still collections.
    migrated = _migrate_tree(
        tmp_path,
        {
            "Plan.btrc": "class Plan {\n    public int size() { return 3; }\n}\n",
            "Push.btrc": (
                "bool ready(Plan plan, JSONValue json, Mystery other) {\n"
                '    var parents = json.get("parents");\n'
                "    return parents.isArray() && parents.size() > 0 && plan.size() > 0 && other.size() > 0;\n"
                "}\n"
            ),
        },
    )
    text, codes = migrated["Push.btrc"]
    assert "parents.isArray() && parents.length > 0 && plan.size() > 0 && other.size() > 0;" in text
    # Only the receiver nothing types is left for review.
    assert codes.count("BTRC-MIG005") == 1


def test_untyped_size_becomes_length_when_no_project_class_declares_size() -> None:
    migrated, codes = _migrate("int n(Mystery m, FileSnapshot s) { return m.size() + (int)s.size(); }\n")
    assert migrated == "int n(Mystery m, FileSnapshot s) { return m.length + (int)s.size(); }\n"
    assert codes == ["BTRC-MIG005"]


def test_console_fatal_statements_throw() -> None:
    # semu tests/contracts/support.btrc.
    source = (
        "void need(string? value, string message) {\n"
        "    if (value == null) { Console.fatal(message); }\n"
        '    if (value.isEmpty()) Console.fatal(f"empty: {message}");\n'
        "    bool ok = check(Console.fatal(message));\n"
        "}\n"
    )
    migrated, codes = _migrate(source)
    assert "if (value == null) { throw message; }" in migrated
    assert 'if (value.isEmpty()) throw f"empty: {message}";' in migrated
    assert "bool ok = check(Console.fatal(message));" in migrated
    assert codes.count("BTRC-MIG007") == 2 and codes.count("BTRC-MIG008") == 1
    assert "BTRC-MIG004" not in codes


def test_durable_replace_and_temporary_directory_names() -> None:
    # nixos: DurableReplaceOutcome accessors, and wow/Install.btrc's reservePath.
    source = (
        "class Store {\n"
        "    public DurableReplaceOutcome save(ExclusiveFileLease lease, Bytes data) {\n"
        '        DurableReplaceOutcome written = lease.replaceRegularChildDurably("state", data);\n'
        "        if (!written.committed() && written.mayHaveCommitted()) { return DurableReplaceOutcome.succeeded(); }\n"
        "        return written;\n"
        "    }\n"
        "    private string temporary(string prefix) {\n"
        '        var path = TemporaryDirectory.reservePath(f"{self.directory}/{prefix}XXXXXX");\n'
        "        return path;\n"
        "    }\n"
        "}\n"
    )
    migrated, codes = _migrate(source)
    assert "public DurableReplaceResult save(" in migrated
    assert "if (!written.ok() && !written.isFailed()) { return DurableReplaceResult.Committed(); }" in migrated
    assert "TemporaryDirectory.reservePath(" in migrated
    assert codes.count("BTRC-MIG008") == 1


def test_new_collections_as_call_arguments_become_literals() -> None:
    # nixos config/pkgs/utils/chrome-launchers/Launchers.btrc.
    source = (
        "void index(Map<string, Vector<string>> installed, string title) {\n"
        "    installed.put(title, new Vector<string>());\n"
        "    record(new Map<string, int>(), title);\n"
        "    var holder = Holder(new Vector<int>());\n"
        "}\n"
    )
    migrated, _ = _migrate(source)
    assert "installed.put(title, []);" in migrated
    assert "record({}, title);" in migrated
    # A constructor's parameter may be a type variable, so its argument stays.
    assert "var holder = Holder(new Vector<int>());" in migrated


def test_crypto_domain_sodium_and_http_server_descriptor(tmp_path: Path) -> None:
    # deckpad src/Control.btrc and tests/UnitTests.btrc.
    migrated = _migrate_tree(
        tmp_path,
        {
            "Trust.btrc": 'class Pairing {\n    public TrustedKeys trusted() { return TrustedKeys("/tmp/k"); }\n}\n',
            "Control.btrc": (
                "import Library.Bytes;\n"
                "import Library.Crypto;\n"
                "import Library.HTTP;\n"
                "import ./Trust.btrc;\n"
                "class ControlInterface {\n"
                "    private HTTPServer server;\n"
                "    private SigningKey identity;\n"
                "    private string token;\n"
                "    public ControlInterface(int port) {\n"
                "        self.server = HTTPServer(port);\n"
                "        Sodium.require();\n"
                '        self.token = Base64.encode(Sodium.randomBytes(24), false).replace("+", "-");\n'
                "    }\n"
                "    public void watchIn(PollSet polls) {\n"
                "        if (self.server.fd >= 0) { polls.addReadable(self.server.fd); }\n"
                "    }\n"
                "    public void step(Pairing pairing) {\n"
                "        if (self.server.fd < 0 || !PollSet.waitReadable(self.server.fd, 0)) { return; }\n"
                "        if (pairing.trusted().count() == 0) { return; }\n"
                "    }\n"
                "}\n"
            ),
        },
    )
    text, codes = migrated["Control.btrc"]
    assert "import Library.{Crypto.Keys, Core.Bytes.Base64, Crypto.Primitives.SystemRandom};" in text
    assert "import Library.Net.HTTP;" in text
    assert "Sodium.require();" not in text
    assert 'self.token = Base64.encode(SystemRandom.bytes(24), false).replace("+", "-");' in text
    assert "if (self.server.isListening()) { polls.addReadable(self.server.handle()); }" in text
    assert "if (!self.server.isListening() || !PollSet.waitReadable(self.server.handle(), 0)) { return; }" in text
    assert "if (pairing.trusted().length == 0) { return; }" in text
    assert "BTRC-MIG001" not in codes and "BTRC-MIG005" not in codes


def test_svm_names_background_jobs_picker_and_native_errors() -> None:
    # SVM src/DesktopFrameStream.btrc, src/DesktopLibrary.btrc, src/LinuxDevices.btrc, src/QemuMonitor.btrc.
    source = (
        "import Library.FileSystem;\n"
        "void probe(BackgroundJobsClose result, LocalChannelSocket control, string path, long long deadline) {\n"
        "    if (result.kind != BACKGROUND_JOBS_CLOSED && result.kind != BACKGROUND_JOBS_ALREADY_CLOSED) { return; }\n"
        '    var picked = GUI.chooseDirectory(DirectoryPickerRequest("Open a Linux VM", path));\n'
        "    if (picked.kind == DIRECTORY_PICKER_SELECTED) { print(picked.directory); }\n"
        '    var reason = FileSystemError.fromNative("query KVM API", path, 2);\n'
        "    if (!control.connectTo(path, deadline)) { throw reason.message(); }\n"
        "}\n"
    )
    migrated, codes = _migrate(source)
    assert "result.kind != BACKGROUND_JOBS_CLOSE_ALREADY_CLOSED" in migrated
    assert "picked.kind == DIRECTORY_PICKER_SELECTED" in migrated
    assert 'var reason = FileSystem.nativeError("query KVM API", path, 2);' in migrated
    # The socket's error pointer is optional again, so the call stays as written.
    assert "if (!control.connectTo(path, deadline))" in migrated
    assert codes.count("BTRC-MIG008") == 1


def test_found_on_an_untyped_receiver_is_the_old_private_read(tmp_path: Path) -> None:
    # nixos PasswordHashFile.read: the receiver comes from a method of another project file.
    migrated = _migrate_tree(
        tmp_path,
        {
            "RootSecretFile.btrc": "class RootSecretFile {\n    public PrivateFileReadOutcome read(int maximumBytes) { return PrivateFileReadOutcome.missing(); }\n}\n",
            "PasswordHashFile.btrc": (
                "class PasswordHashFile {\n"
                "    private RootSecretFile storage;\n"
                "    public string read() {\n"
                "        var result = self.storage.read(4096);\n"
                '        if (!result.found()) { return ""; }\n'
                "        return result.bytes().toString();\n"
                "    }\n"
                "}\n"
            ),
        },
    )
    assert 'if (!result.isRead()) { return ""; }' in migrated["PasswordHashFile.btrc"][0]
    assert (
        "public PrivateFileRead read(int maximumBytes) { return PrivateFileRead.Missing(); }"
        in migrated["RootSecretFile.btrc"][0]
    )


def test_rewritten_lines_quoted_in_other_files_are_reported(tmp_path: Path, capsys) -> None:
    # drive tests/mutations/default.nix cuts exact lines out of the sources.
    (tmp_path / "engine").mkdir()
    (tmp_path / "engine" / "Readers.btrc").write_text(
        "class Readers {\n"
        "    public string verdict(Use use) {\n"
        '        return use.files.len > self.budgetFiles || use.bytes > self.budgetBytes ? "ask" : "ok";\n'
        "    }\n"
        "}\n",
        encoding="utf-8",
    )
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "default.nix").write_text(
        'mutation = cut "engine/Readers.btrc" '
        "''return use.files.len > self.budgetFiles || use.bytes > self.budgetBytes ? \"ask\" : \"ok\";'' ''return \"ok\";'';\n",
        encoding="utf-8",
    )
    assert main(["--check", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "BTRC-MIG009" in err and "default.nix:1" in err
    assert "1 rewritten line(s) are quoted verbatim in other files" in err


def test_summary_names_the_removed_prelude_imports(tmp_path: Path, capsys) -> None:
    (tmp_path / "Report.btrc").write_text(
        "import Library.Vector;\nimport Library.Strings;\nint main() { Vector<string> v = []; return v.len; }\n",
        encoding="utf-8",
    )
    assert main(["--dry-run", str(tmp_path)]) == 0
    assert "removed 2 import(s) the Core prelude supplies; transpile these programs without --no-stdlib" in (
        capsys.readouterr().err
    )
    assert main(["--dry-run", "--keep-prelude-imports", str(tmp_path)]) == 0
    assert "Core prelude supplies" not in capsys.readouterr().err


def test_steam_imports_name_the_steam_cli_package() -> None:
    # semu src/steam/*.btrc: the module moved to schiffy91/steam-cli's package `Steam`.
    result = BtrcMigrator().migrate_source(
        "import Library.Steam.SteamShortcuts;\nimport Library.Vector;\nvoid main() {}\n", filename="Shortcuts.btrc"
    )
    assert result.migrated == "import Steam.SteamShortcuts;\nvoid main() {}\n"
    assert [diag.code for diag in result.unmigrated_issues] == ["BTRC-MIG001"]
    assert "btrc.toml must declare as a dependency" in result.unmigrated_issues[0].message


def test_a_rerun_over_a_migrated_tree_reads_ok_as_is_read(tmp_path: Path) -> None:
    # Gap 24, nixos btrc-wave10: the tree already spells PrivateFileRead, and its ok() was
    # written when ok() meant data was read, whether a project method or readRegularChild
    # types the receiver. A missing secret is not data.
    files = {
        "RootSecretFile.btrc": (
            "class RootSecretFile {\n"
            "    public PrivateFileRead read(int maximumBytes) { return PrivateFileRead.Missing(); }\n"
            "}\n"
        ),
        "Installer.btrc": (
            "class Installer {\n"
            "    private RootSecretFile installerPassword;\n"
            "    public string password() {\n"
            "        var existing = self.installerPassword.read(4096);\n"
            "        bool missingPlaintext = !existing.ok();\n"
            "        if (existing.ok()) { return existing.bytes().toString(); }\n"
            '        var direct = self.lease.readRegularChild("other", 16);\n'
            '        return direct.ok() && !missingPlaintext ? "read" : "";\n'
            "    }\n"
            "}\n"
        ),
    }
    migrated = _migrate_tree(tmp_path, files)
    text, codes = migrated["Installer.btrc"]
    assert "bool missingPlaintext = !existing.isRead();" in text
    assert "if (existing.isRead()) { return existing.bytes().toString(); }" in text
    assert 'return direct.isRead() && !missingPlaintext ? "read" : "";' in text
    assert "isFailed" not in text
    assert codes.count("BTRC-MIG007") == 3
    rerun = _migrate_tree(tmp_path, {name: migrated[name][0] for name in files})
    assert rerun["Installer.btrc"][0] == text


def test_variable_types_hold_only_inside_their_function() -> None:
    # Gap 25, nixos RootSecretFile: the second `result` is a DurableReplaceResult, whose ok()
    # stays; the first one's PrivateFileReadOutcome type must not reach it.
    source = (
        "class RootSecretFile {\n"
        "    public PrivateFileReadOutcome read(int maximumBytes) {\n"
        "        var result = self.lease.readRegularChild(PathTools.basename(self.path), maximumBytes);\n"
        '        if (!result.ok()) { throw "Cannot safely read secret storage"; }\n'
        "        return result;\n"
        "    }\n"
        "    public void write(Bytes bytes) {\n"
        "        var result = self.lease.replaceRegularChildDurably(PathTools.basename(self.path), bytes);\n"
        '        if (!result.ok()) { throw "Secret could not be durably stored"; }\n'
        "    }\n"
        "}\n"
        "int sizeOf(Vector<int> items) { return items.size(); }\n"
        "long long bytesOf(FileSnapshot items) { return items.size(); }\n"
    )
    migrated, codes = _migrate(source)
    assert '        if (result.isFailed()) { throw "Cannot safely read secret storage"; }\n' in migrated
    assert '        if (!result.ok()) { throw "Secret could not be durably stored"; }\n' in migrated
    assert "int sizeOf(Vector<int> items) { return items.length; }" in migrated
    assert "long long bytesOf(FileSnapshot items) { return items.size(); }" in migrated
    assert codes.count("BTRC-MIG007") == 1


def test_data_flags_only_storage_a_collection_hid() -> None:
    # Gap 26, steam-cli's cursor and drive's FUSE reply: a project field named data, and a
    # method named data, are not a collection's storage.
    source = (
        "class ShortcutCursor {\n"
        "    public Bytes data;\n"
        "    private int at = 0;\n"
        "    public int next() { return self.data.readU32LE(self.at); }\n"
        "}\n"
        "int parse(ShortcutCursor cursor) { return cursor.data.readU32LE(0); }\n"
        "void answer(FuseReply reply) { reply.data(Bytes()); }\n"
        "int raw(Bytes buffer) {\n"
        "    var pointer = buffer.data;\n"
        "    return 0;\n"
        "}\n"
    )
    result = BtrcMigrator().migrate_source(source, filename="SteamShortcuts.btrc")
    flagged = [diag.line for diag in result.diagnostics if diag.code == "BTRC-MIG002"]
    assert flagged == [9]
