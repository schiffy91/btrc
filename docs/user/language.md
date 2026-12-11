# The language

btrc reads like Java, C# or TypeScript and compiles to C11. C syntax is also
accepted in the same file: structs, pointers, `#include`, `malloc`. This page
covers the btrc side. [C compatibility](../compiler/c-compat-and-ffi.md) and
[the known gaps](../specs/known-language-gaps.md) cover the C side.

Every complete program on this page compiles with the reference compiler.

## Values, variables and functions

```btrc
int add(int a, int b) { return a + b; }

string greet(string name, string prefix = "Hello") {
    return f"{prefix}, {name}!";
}

int main() {
    int count = 3;
    double ratio = 0.75;
    bool ready = true;
    string name = "btrc";
    var total = add(count, 4);          // int
    var names = ["Ada", "Grace"];       // Vector<string>
    var ages = {"Ada": 36};             // Map<string, int>

    for i in range(3) { print(f"{i}"); }
    for person in names { print(greet(person)); }
    for key, value in ages { print(f"{key} is {value}"); }
    if (ready && ratio > 0.5) { print(greet(name, prefix="Hi")); }

    var twice = (int x) => x * 2;
    print(f"{twice(total)} {names.length} {0xFF} {0b101} {0o17}");
    return 0;
}
```

The primitive types are C's (`int`, `long`, `float`, `double`, `char`, `bool`,
the sized and unsigned integers) plus `string`. `var` infers a type from the
initializer. Integer literals may be decimal, `0x` hexadecimal, `0b` binary or
`0o` octal.

`f"..."` strings interpolate expressions. `print` writes a line to standard
output.

Control flow is C's `if`, `for`, `while`, `do` and `switch`, plus `for x in`
over a collection, a string, a map (`for key, value in`) or `range`.
`range(n)` counts from zero, `range(a, b)` from `a` up to but excluding `b`,
and `range(a, b, step)` by `step`.

Parameters can have defaults, and a call can name its arguments
(`prefix="Hi"`). A lambda is written `(int x) => x * 2`, with a block body
`(int x) => { ... }`, or in the long form `int function(int x) { ... }`.

## Classes

```btrc
interface Shape {
    double area();
}

abstract class Named {
    public string name;
    public abstract string describe();
    public string label() { return f"[{self.name}]"; }
}

class Rect extends Named implements Shape {
    private double w;
    private double h;

    public Rect(string name, double w, double h) {
        self.name = name;
        self.w = w;
        self.h = h;
    }

    public double area() { return self.w * self.h; }
    public string describe() { return f"{self.label()} {self.area()}"; }

    public double width {
        get { return self.w; }
        set { self.w = value; }
    }

    class Rect square(string name, double side) { return Rect(name, side, side); }

    public Rect __add__(Rect other) { return Rect(self.name, self.w + other.w, self.h); }
    public bool __eq__(Rect other) { return self.w == other.w && self.h == other.h; }
}

int main() {
    Rect a = Rect("a", 2.0, 3.0);
    Rect b = Rect.square("b", 3.0);
    a.width = 4.0;
    Rect wide = a + b;
    print(a.describe());
    print(f"{wide.width} {a == b}");
    return 0;
}
```

```text
[a] 12.000000
7.000000 false
```

A member is `public`, `private` or `class`, which means static. The
constructor has the class's name, and methods reach the instance through
`self`. `Rect(...)` constructs an instance; no `new` is needed. A class
extends at most one class and implements any number of interfaces, and the
compiler checks that overrides and implementations have compatible signatures.

A property has a `get` and optionally a `set`, whose argument is named
`value`. `public int x { get; set; }` declares an auto-property.

Operators are methods with reserved names: `__add__`, `__sub__`, `__mul__`,
`__div__`, `__mod__`, `__neg__`, and the comparisons `__eq__`, `__ne__`,
`__lt__`, `__gt__`, `__le__`, `__ge__`. A class may also define `toString()`
and the destructor `__del__()`.

Class instances are reference counted.
[Memory and concurrency](memory-and-concurrency.md) explains when they are
released.

## Generics

```btrc
class Stack<T> {
    private Vector<T> items = [];

    public void push(T item) { self.items.push(item); }
    public T pop() { return self.items.pop(); }
    public bool isEmpty() { return self.items.length == 0; }
}

class Pick {
    public Pick() {}

    public T largest<T>(Vector<T> values) {
        T best = values[0];
        for value in values {
            if (value > best) { best = value; }
        }
        return best;
    }
}

int main() {
    Stack<string> words = Stack();
    words.push("first");
    words.push("second");
    print(words.pop());

    Pick pick = Pick();
    Vector<int> ints = [3, 9, 4];
    Vector<double> doubles = [1.5, 0.5];
    print(f"{pick.largest(ints)} {pick.largest(doubles)}");
    return 0;
}
```

Classes, interfaces and methods can take type parameters. The compiler
generates separate C for each combination of type arguments a program uses,
so a generic call costs the same as a plain one and each new combination adds
code. Type parameters belong to classes and methods; a free function cannot
declare its own.

Some combinations are refused today: a generic class that extends another
class, static fields and static methods on a generic class, and a lambda or
`spawn` written inside a generic body. Specialization that would never end is
refused too ([translation limits](../specs/translation-limits.md)).

## Collections and strings

`Vector<T>`, `Map<K, V>`, `Set<T>`, `List<T>` and `Array<T>` come from the
prelude. `[...]` builds a vector and `{...}` a map or, where the type says so,
a set. Every collection and every string reports its size as `.length`.

```btrc
int main() {
    Vector<int> nums = [5, 3, 8];
    nums.push(1);
    nums.sort();
    Vector<int> evens = nums.filter(bool function(int x) { return x % 2 == 0; });
    Vector<int> doubled = nums.map(int function(int x) { return x * 2; });
    print(f"{nums.length} {nums[0]} {evens.length} {doubled.sum()} {nums.contains(8)}");

    Map<string, int> stock = {"apples": 3};
    stock.put("pears", 7);
    print(f"{stock.get("pears")} {stock.has("plums")} {stock.getOrDefault("plums", 0)} {stock.length}");

    Set<string> seen = {};
    seen.add("a");
    seen.add("a");
    print(f"{seen.length} {seen.contains("a")}");

    string s = "  Hello, world  ".trim();
    Vector<string> parts = Strings.split(s, ", ");
    print(f"{s.length} {s.toUpper()} {parts[1]} {s.startsWith("Hello")} {s.replace("world", "btrc")}");
    print("42".toInt() + 1);
    return 0;
}
```

```text
4 1 1 34 true
7 false 0 2
1 true
12 HELLO, WORLD world true Hello, btrc
43
```

Strings compare with `==` and concatenate with `+`. Any class with
`iterLen()` and `iterGet(int i)` methods works in `for x in`.

## Enums and tuples

```btrc
enum class Shape {
    Circle(double radius),
    Rect(double w, double h),
    Point
}

double area(Shape s) {
    if (s.tag == Shape.Circle) { return 3.14159 * s.data.Circle.radius * s.data.Circle.radius; }
    if (s.tag == Shape.Rect) { return s.data.Rect.w * s.data.Rect.h; }
    return 0.0;
}

(int, int) divmod(int a, int b) { return (a / b, a % b); }

int main() {
    Shape s = Shape.Rect(2.0, 3.0);
    print(f"{area(s)} {s.toString()}");
    (int, int) qr = divmod(17, 5);
    print(f"{qr._0} {qr._1}");
    return 0;
}
```

```text
6.000000 Rect
3 2
```

`enum` declares C-style constants. `enum class` declares a tagged union whose
cases can carry fields. A tuple type is written `(A, B)` and its elements are
`._0`, `._1` and so on.

## Null

A type followed by `?` may hold `null`. `?.` reads a member only when the
receiver is not null, and `??` supplies a fallback:

```btrc
class Box {
    public int value;
    public Box(int value) { self.value = value; }
}

Box? find(int id) {
    if (id == 1) { return Box(41); }
    return null;
}

int main() {
    Box? hit = find(1);
    Box? miss = find(2);
    int a = hit?.value ?? -1;
    int b = miss?.value ?? -1;
    print(f"{a} {b}");
    if (hit != null) { print(f"{hit.value + 1}"); }
    return 0;
}
```

The compilers follow null checks along each path and warn when a nullable
value is used as if it could not be null. These are warnings: they do not fail
a compile.

## Errors

`throw` raises an error, and `try`, `catch` and `finally` handle it. An error
is a string.

```btrc
int parsePort(string text) {
    int port = text.toInt();
    if (port <= 0 || port > 65535) {
        throw f"bad port: {text}";
    }
    return port;
}

int main() {
    try {
        print(f"{parsePort("8080")}");
        print(f"{parsePort("99999")}");
    } catch (string e) {
        print(f"caught: {e}");
    } finally {
        print("done");
    }
    return 0;
}
```

```text
8080
caught: bad port: 99999
done
```

An error nobody catches prints `Unhandled exception: <message>` and exits with
status 1. Objects that go out of scope while an error propagates are released
as on a normal return. For a value that may be absent, return `T?`; for one of
several outcomes, return an `enum class`.

## Imports

Strict imports are the default: a file may use a top-level name only if it
imports the file that declares it, directly or through that file's own
imports. The prelude is the exception (see
[Getting started](getting-started.md#imports)).

```btrc
import Library.System.FileSystem;                    // a package's facade module
import Library.Net.HTTP.HTTPClient;                  // one module of a package
import Library.{Core.Text.Regex, System.Platform};   // several at once
import ./Model.btrc;                                 // a file beside this one
import ./commands/*;                                 // every file in a directory
import mathx.Stats;                                  // a module of a dependency
```

An import is one-directional: the imported file does not see its importer.
`#include "file.btrc"` still works and joins files into one unit that shares
visibility both ways. `--relaxed-imports` turns the per-file check off for old
code. [The import contract](../specs/imports.md) is normative.

Two packages may declare a class, an interface or an `enum class` with the
same name. Each file gets the one it imports, and the generated C calls them
`<package>__<Name>`. A file that imports both says which it means with that
same name: `audio__Clock`, or `Library__Clock` for the standard library's.

## Annotations

`@realtime` marks a function that must not allocate, lock or block
([Memory and concurrency](memory-and-concurrency.md#realtime-functions)).
`@gpu(compute)`, `@gpu(vertex)`, `@gpu(pixel)` and `@gpu(stage)` mark functions that run on the
GPU ([GPU and ML](gpu-and-ml.md)).
