# Cookbook

Short programs for common tasks. Each one compiles with the reference
compiler, and each one except the HTTP request was also built and run. Compile
them as in [Getting started](getting-started.md):

```bash
./bin/btrcpy recipe.btrc -o recipe.c && cc -std=c11 recipe.c -o recipe -lm -lpthread
```

## Read and write a file

```btrc
import Library.System.FileSystem.IO;

int main() {
    string path = "/tmp/btrc-cookbook-notes.txt";
    if (!Path.writeAll(path, "first\nsecond\n")) { throw "cannot write " + path; }

    File file = File(path, "r");
    if (!file.ok()) { throw "cannot open " + path; }
    Vector<string> lines = file.readLines();
    file.close();

    print(f"{lines.length} lines, last is {lines[lines.length - 1]}");
    print(f"{Path.exists(path)} {Path.readAll(path).length}");
    return 0;
}
```

```text
2 lines, last is second
true 13
```

`Path` has one-call helpers. `File` is a handle with `read`, `readLine`,
`readLines`, `readBytes`, `write`, `writeLine`, `writeBytes` and `flush`.
Directories, file trees and recursive removal are in
`Library.System.FileSystem`.

## Parse and build JSON

`JSONValue` is in the prelude.

```btrc
int main() {
    JSONValue config = JSONValue.parse("{\"name\": \"demo\", \"ports\": [80, 443]}");
    if (config.isError()) { throw "bad JSON"; }

    string name = config.get("name").asString();
    int first = config.get("ports").at(0).asInt();
    print(f"{name} {first} {config.has("missing")}");

    JSONValue reply = JSONValue.makeObject();
    reply.set("ok", JSONValue.makeBool(true));
    reply.set("count", JSONValue.makeInt(2));
    print(reply.stringify());
    return 0;
}
```

```text
demo 80 false
{"ok":true,"count":2}
```

`stringifyPretty()` indents the output. `Path.readJSON(path)` reads and parses
a file.

## Read command-line arguments

```btrc
import Library.System.CLI;

int main(Vector<string> args) {
    var parsed = CLICommandLine.parse(CLIArgs.from(args));
    if (!parsed.ok()) { throw "bad arguments"; }

    string name = parsed.option("--name", "world");
    int times = parsed.option("--times", "1").toInt();
    for i in range(times) {
        print(parsed.flag("--shout") ? f"HELLO, {name.toUpper()}" : f"hello, {name}");
    }
    return 0;
}
```

```text
$ ./recipe --name Ada --times 2 --shout
HELLO, ADA
HELLO, ADA
```

`main` may take `Vector<string> args`. `option` returns the value of
`--name value` or `--name=value`, `flag` reads a switch, and `operand(i)`
returns the arguments that are not options.

## Run another program

```btrc
import Library.System.Process;

int main() {
    ExecResult result = Process.run("echo", ["built", "by", "btrc"]);
    if (result.code != 0) { throw f"echo failed: {result.err}"; }
    print(result.out.trim());
    return 0;
}
```

```text
built by btrc
```

`Process.run` passes the arguments as a list, without a shell. Its other
parameters set the working directory, the environment and a timeout.
`Process.shell` runs a shell command line, and `Process.start` starts a
process without waiting for it.

## Match text with a regular expression

```btrc
import Library.Core.Text.Regex;

int main() {
    string line = "error at 10:42, retry at 10:57";
    print(f"{Regex.matches("[0-9]+:[0-9]+", line)}");
    print(Regex.first("[0-9]+:[0-9]+", line));
    print(f"{Regex.findAll("[0-9]+:[0-9]+", line).length}");
    print(Regex.replaceAll("[0-9]+:[0-9]+", line, "<time>"));
    return 0;
}
```

```text
true
10:42
2
error at <time>, retry at <time>
```

`CompiledRegex` compiles a pattern once for repeated use.
`Library.Core.Text.Glob` matches shell-style patterns.

## Hash data

```btrc
import Library.Crypto.Hash.SHA256;

int main() {
    print(SHA256.digest("abc"));

    SHA256 hash = SHA256();
    hash.appendText("a");
    hash.appendText("bc");
    print(hash.finish());
    return 0;
}
```

```text
ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
```

## Time a block of code

`Timer` is in the prelude.

```btrc
int main() {
    Timer timer = Timer();
    timer.start();
    long long total = 0;
    for i in range(1000000) { total += i; }
    timer.stop();
    print(f"{total}");
    print(timer.elapsedMillis() >= 0.0 ? "timed" : "clock went backwards");
    return 0;
}
```

`elapsed()` returns seconds and `elapsedMillis()` milliseconds.
`MonotonicClock.deadlineAfter(ms)` and `MonotonicClock.remaining(deadline)`
handle timeouts.

## Fetch a URL

```btrc
import Library.Net.HTTP.HTTPClient;

int main() {
    HTTPClient client = HTTPClient();
    HTTPClientResponse response = client.timeout(10).get("https://example.com/", []);
    if (!response.ok()) { throw f"request failed: {response.status} {response.error}"; }
    print(f"{response.body.length} bytes");
    return 0;
}
```

The second argument is a list of request headers. `Library.Net.HTTP` has
native parts, so build this one through a link plan
([Packages and interop](packages-and-interop.md#building-with-native-code)).

## Write tests

```btrc
import Library.Testing;

int clamp(int value, int low, int high) {
    if (value < low) { return low; }
    if (value > high) { return high; }
    return value;
}

void clampsBelow() { Expect.intEq(clamp(-5, 0, 10), 0); }
void clampsAbove() { Expect.intEq(clamp(50, 0, 10), 10); }
void keepsInside() { Expect.intEq(clamp(7, 0, 10), 7); }

int main() {
    TestSuite suite = TestSuite("clamp");
    suite.add("below the range", clampsBelow);
    suite.add("above the range", clampsAbove);
    suite.add("inside the range", keepsInside);
    return suite.run();
}
```

```text
PASS: clamp (3 cases)
```

A failed expectation throws, and `run()` returns a nonzero status when any
case fails. `Expect` also has `isTrue`, `strEq`, `bytesEq`, `contains` and
`throws`, and `TestDir` creates a temporary directory for a test's files.
