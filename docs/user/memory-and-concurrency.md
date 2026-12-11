# Memory and concurrency

btrc frees class instances by counting references. There is no garbage
collector and no pause: an object is destroyed at the point its last reference
goes away. Structs, tuples and C memory follow C's rules.

## Reference counting

Every class instance carries a count of the references to it. A local
variable, a field and a collection slot each hold one. When the count reaches
zero the object's `__del__()` runs, its fields are released and its memory is
freed.

```btrc
class Texture {
    public string name;
    public Texture(string name) { self.name = name; }
    public void __del__() { print(f"unloaded {self.name}"); }
}

class Cache {
    private Map<string, Texture> items = {};
    public void store(Texture texture) { self.items.put(texture.name, texture); }
    public void evict(string name) { self.items.remove(name); }
}

int main() {
    Cache cache = Cache();
    Texture grass = Texture("grass");
    cache.store(grass);
    release grass;
    print("released the local");
    cache.evict("grass");
    print("evicted");

    Texture scratch = new Texture("scratch");
    delete scratch;
    return 0;
}
```

```text
released the local
unloaded grass
evicted
unloaded scratch
```

The cache's map held its own reference, so releasing the local did not destroy
the texture. Evicting it did.

The rules the compiler applies:

- A local releases its object when its scope ends.
- Storing an object in a field, a property or a collection takes a reference
  for that slot. Overwriting or removing the slot releases it.
- A function that returns an object gives the caller one reference.
- An argument is borrowed for the length of the call.

Code that touches no class instance and no computed string does no counting.

### `release`, `delete` and `keep`

| Statement | Effect |
| --- | --- |
| `release p;` | Drops this variable's reference now and sets `p` to null. The object is destroyed if that was the last reference. |
| `delete p;` | Destroys the object now, whatever its count. Use it only when no other owner remains, because other references are left dangling. |
| `keep p;` | Adds a reference that no variable owns. Use it to pin an object across a boundary the compiler cannot see, such as a pointer handed to a C callback, and pair it with a `release` on the other side. |

`keep` on a parameter (`void store(keep Node n)`) keeps the argument alive
until the call returns.

### Cycles

Two objects that refer to each other never reach a count of zero by
themselves. The runtime has a cycle collector for that case: it finds groups
of objects that are held only by each other and destroys them.

```btrc
class Node {
    public string name;
    public Node? next = null;
    public Node(string name) { self.name = name; }
    public void __del__() { print(f"freed {self.name}"); }
}

void scope() {
    Node a = Node("a");
    Node b = Node("b");
    a.next = b;
    b.next = a;
    print("leaving scope");
}

int main() {
    scope();
    print("end of main");
    return 0;
}
```

```text
leaving scope
freed a
freed b
end of main
```

A class whose fields cannot lead back to it is never a candidate and skips the
cycle bookkeeping.

### What it costs

Each heap instance has a 48-byte header, and counts are atomic so that objects
can cross threads. For millions of small values, use a `struct`: it is stored
inline, has no header and is copied by value.

## Structs, tuples and raw memory

A `struct` is a C struct. Tuples, structs, fixed arrays and the payload of an
`enum class` are value aggregates: a class reference stored inside one is
borrowed, not counted. Keep another owner of that object alive for as long as
the aggregate is in use.

Pointers, `malloc` and `free` work as in C, and memory you allocate yourself
is yours to free.

```btrc
#include <math.h>

struct Vec2 { float x; float y; };

float length(struct Vec2* v) {
    return sqrtf(v->x * v->x + v->y * v->y);
}

int main() {
    struct Vec2 v = {3.0f, 4.0f};
    int* counts = (int*)malloc((size_t)4 * sizeof(int));
    counts[0] = 7;
    printf("%.1f %d\n", length(&v), counts[0]);
    free(counts);
    return 0;
}
```

The `(size_t)4` is required. Mixing `int` and `size_t` in arithmetic is a
compile error in btrc.

## Strings

A `string` is a `char*` in the generated C. Literals and strings that come
from C are borrowed and never freed by btrc. A string that btrc code computes
(a concatenation, an f-string, `toUpper()`) is counted like an object and
freed when its last owner lets go.

## Errors and cleanup

A `throw` releases the locals of every function it leaves, in the same order
as a normal return, and runs their destructors:

```btrc
class Logger {
    public void __del__() { print("logger closed"); }
}

void load(string path) {
    Logger logger = Logger();
    if (path.isEmpty()) { throw "empty path"; }
    print(f"loading {path}");
}

int main() {
    try {
        load("config.toml");
        load("");
        print("not reached");
    } catch (string message) {
        print(f"failed: {message}");
    } finally {
        print("finished");
    }
    return 0;
}
```

```text
loading config.toml
logger closed
logger closed
failed: empty path
finished
```

Two rules apply at the edges. This paragraph describes the error-return design
in [`docs/design/error-return-exceptions.md`](../design/error-return-exceptions.md)
until its implementation lands.

- An error that escapes a destructor is fatal: the program prints
  `Unhandled exception: <message>` and exits with status 1. Catch inside
  `__del__()` anything it can recover from.
- An error never unwinds through C code. If a btrc function called back from
  C throws, the error is stopped at the boundary instead of jumping across the
  C frames.

## Threads

`spawn` runs a lambda on a new thread and returns a `Thread<T>`, where `T` is
the lambda's return type. `join()` waits for the thread and returns its value.

```btrc
int sumTo(int limit) {
    int total = 0;
    for i in range(limit + 1) { total += i; }
    return total;
}

int main() {
    int small = 10;
    int large = 100;
    Thread<int> first = spawn(() => { return sumTo(small); });
    Thread<int> second = spawn(() => { return sumTo(large); });

    Mutex<int> total = Mutex(0);
    total.set(total.get() + first.join());
    total.set(total.get() + second.join());
    print(f"{total.get()}");
    return 0;
}
```

```text
5105
```

Variables the lambda uses are copied into the thread. A captured class
instance is retained when the thread starts and released when it finishes.

A `Thread<T>` is a unique handle. It must be the direct type of a variable: it
cannot be stored in a collection or passed as an argument. Join it, or return
it to a caller who will.

`Mutex<T>` guards one value behind `get()` and `set()`.

For queued work that the owning loop polls instead of joining, use
`BackgroundJobExecutor` from `Library.System.Concurrency`
([its README](../../src/stdlib/System/Concurrency/README.md)).

## Realtime functions

`@realtime` is a compile-time contract for code that runs on an audio thread
or another thread that must never wait. The compilers follow every call the
function makes and reject it if any reachable path allocates, counts
references, throws, uses strings or collections, takes a lock, blocks, does
I/O or calls something whose behavior is unknown. The diagnostic names the
operation and the call path that reaches it.

```btrc
@realtime void applyGain(float* samples, int count, float gain) {
    for (int index = 0; index < count; index++) {
        samples[index] = samples[index] * gain;
    }
}

int main() {
    float block[4] = {1.0f, 2.0f, 3.0f, 4.0f};
    applyGain(block, 4, 0.5f);
    printf("%.1f %.1f\n", block[0], block[3]);
    return 0;
}
```

Floating-point `/` is plain IEEE division everywhere, so a zero divisor gives
an infinity or a NaN and realtime code may divide floats freely. Integer `/`
and every `%` exit the program on a zero divisor, so realtime code rejects
them.

Realtime code is built from a small set of fixed-size types: fixed arrays,
`OwnedBuffer<T>`, `Span<T>`, `Atomic<T>` and `SPSCQueue<T>`. They are
specified in [realtime primitives](../specs/realtime-primitives.md).
