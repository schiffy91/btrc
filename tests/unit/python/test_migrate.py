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
