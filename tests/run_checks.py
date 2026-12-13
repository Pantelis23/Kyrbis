#!/usr/bin/env python3
"""Host checks: `make check` (Linux x86_64; needs krc, and qemu-aarch64 for the Android parts)."""
import ctypes, hashlib, os, re, shutil, struct, subprocess, sys, tempfile, threading, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KRC = os.environ.get("KRC", "krc")
STD = os.path.abspath(os.environ.get("KRC_STD", os.path.join(ROOT, "../KernRift/std")))
fails = 0
total = 0


def check(name, got, want=True):
    global fails, total
    total += 1
    if got != want:
        fails += 1
        print(f"FAIL {name}\n  want {want!r}\n  got  {got!r}")


def skip(what):
    """A missing tool skips checks on a developer's machine; in CI it is a failure."""
    print("SKIPPED: " + what)
    if os.environ.get("CI"): check("nothing is skipped in CI", what, "")


def krc(*args):
    r = subprocess.run([KRC, *args], capture_output=True, timeout=120)
    if r.returncode != 0:
        sys.exit(f"krc {' '.join(args)} failed:\n{(r.stdout + r.stderr).decode(errors='replace')}")


BUILD_TMP = []


def build(name, arch, out):
    text = open(os.path.join(ROOT, "tests", name)).read()
    text = text.replace('"std/', f'"{STD}/').replace('"../src/', f'"{ROOT}/src/')
    src = os.path.join(BUILD_TMP[0], name)
    open(src, "w").write(text)
    krc("--arch=" + arch, "--target=linux", src, "-o", out)


def main():
    with tempfile.TemporaryDirectory(dir=os.environ.get("CHECK_TMP")) as tmp:
        tool = os.path.join(tmp, "tool")
        BUILD_TMP.append(tmp)
        build("host_tool.kr", "x86_64", tool)
        run = lambda *a: subprocess.run([tool, *a], capture_output=True, timeout=120)
        scan(tmp, run)
        names(tmp, run)
        keys(tmp, run)
        threads(tmp)
        jni()
        elf(tmp, run)
        app(tmp)
        fork_build(tmp)
    print(f"{total - fails}/{total} checks passed")
    sys.exit(1 if fails else 0)


# ---- renaming `main` ----
SAME = object()
U = "_user_main"
RENAME = [
    ("plain", "fn main() { }", 0, f"fn {U}() {{ }}"),
    ("return type", "fn main() -> u64 { return 0 }", 0, f"fn {U}() -> u64 {{ return 0 }}"),
    ("two blanks", "fn  main () { }", 0, f"fn  {U} () {{ }}"),
    ("tab and newline", "fn\tmain\n(\n) { }", 0, f"fn\t{U}\n(\n) {{ }}"),
    ("comment between", "fn // main(\n main // x\n () { }", 0, f"fn // main(\n {U} // x\n () {{ }}"),
    ("in a comment", "// fn main(\nfn main() { }", 0, f"// fn main(\nfn {U}() {{ }}"),
    ("in a string", 'fn main() { println("fn main() main(") }', 0, f'fn {U}() {{ println("fn main() main(") }}'),
    ("escaped quote", r'fn main() { println("\" fn main(") }', 0, rf'fn {U}() {{ println("\" fn main(") }}'),
    ("backslash at the end of a string", r'fn main() { f("\\") main() }', 0, rf'fn {U}() {{ f("\\") {U}() }}'),
    ("char literals", "fn main() { f('\"', '\\'') main() }", 0, f"fn {U}() {{ f('\"', '\\'') {U}() }}"),
    ("call", "fn f() { main() }\nfn main() { }", 0, f"fn f() {{ {U}() }}\nfn {U}() {{ }}"),
    ("f-string text and code", 'fn main() -> u64 { println(f"main( {main()} {{main()}} \\" {1} main(") }', 0,
     f'fn {U}() -> u64 {{ println(f"main( {{{U}()}} {{{{main()}}}} \\" {{1}} main(") }}'),
    ("f-string in an f-string", 'fn main() { println(f"a{f"{main()}"}b") main() }', 0,
     f'fn {U}() {{ println(f"a{{f"{{{U}()}}"}}b") {U}() }}'),
    ("longer names", "fn main2() { }\nfn xmain() { }\nfn main() { main2() xmain() domain() }", 0,
     f"fn main2() {{ }}\nfn xmain() {{ }}\nfn {U}() {{ main2() xmain() domain() }}"),
    ("field and variable", "fn main() { u64 main = 1; x.main(main) }", 0, f"fn {U}() {{ u64 main = 1; x.main(main) }}"),
    ("no newline after a last comment", "fn main() { }\n// end", 0, f"fn {U}() {{ }}\n// end"),
    ("none", "fn other() { }", 1, ""),
    ("empty", "", 1, ""),
    ("only in a comment", "// fn main()", 1, ""),
    ("only in a string", 'fn f() { g("fn main()") }', 1, ""),
    ("only a call", "fn f() { main() }", 1, ""),
    ("two", "fn main() { }\nfn main() { }", 2, ""),
    ("address", 'fn main() { f(fn_addr( "main" ), "main", fn_addr("main2")) }', 0,
     f'fn {U}() {{ f(fn_addr( "{U}" ), "main", fn_addr("main2")) }}'),
    ("parameters", "fn main(u64 n) { }", 7, ""),
    ("comment for parameters", "fn main( // none\n ) { }", 0, f"fn {U}( // none\n ) {{ }}"),
    ("recursive call with arguments is not the definition", "fn main() { main(1) }", 0, f"fn {U}() {{ {U}(1) }}"),
    ("name taken", "fn _user_main() { }\nfn main() { }", 3, ""),
    ("unterminated string", 'fn main() { f("', 0, f'fn {U}() {{ f("'),
    ("unterminated f-string", 'fn main() { f(f"{', 0, f'fn {U}() {{ f(f"{{'),
    ("trailing backslash", 'fn main() { f("\\', 0, f'fn {U}() {{ f("\\'),
    ("UTF-8", 'fn main() { f("Καλημέρα") }', 0, f'fn {U}() {{ f("Καλημέρα") }}'),
]


def scan(tmp, run):
    src, out = os.path.join(tmp, "in.kr"), os.path.join(tmp, "out.kr")
    for name, text, rc, want in RENAME:
        open(src, "wb").write(text.encode())
        r = run("rename", src, out)
        check(f"rename: {name}: code", r.returncode, rc)
        check(f"rename: {name}: text", open(out, "rb").read().decode(), want)
    for name, text, want in [
        ("native entry", "@export\nfn ANativeActivity_onCreate(u64 a) { }", 1),
        ("native entry in a comment", "// ANativeActivity_onCreate(\nfn main() { }", 0),
        ("native entry in a string", 'fn main() { f("fn ANativeActivity_onCreate(") }', 0),
    ]:
        open(src, "wb").write(text.encode())
        check(f"count: {name}", run("count", src, "ANativeActivity_onCreate").returncode, want)

    for name, text, want in [
        ("import", 'fn a() { }\nimport "x.kr"', 1),
        ("import inside a function", 'fn f() { import "x" }', 0),
        ("no import", '// import "x"\nfn f() { g("import") }\nfn important() { }', 0),
    ]:
        open(src, "wb").write(text.encode())
        check(f"import: {name}", run("import", src).returncode, want)


# ---- the ELF check ----
PH = 64


def put(fmt, off, val):
    return lambda b: struct.pack_into(fmt, b, off, val)


def ph(i, field, val):
    off, fmt = {"type": (0, "<I"), "flags": (4, "<I"), "off": (8, "<Q"), "vaddr": (16, "<Q"),
                "filesz": (32, "<Q"), "memsz": (40, "<Q"), "align": (48, "<Q")}[field]
    return put(fmt, PH + i * 56 + off, val)


def both(*fs):
    def go(b):
        for f in fs:
            f(b)
    return go


def mutants(good):
    """(name, change, code); program header 2 = RX, 3 = DYNAMIC, 4 = RW, as krc writes them."""
    n = len(good)
    dyn = struct.unpack_from("<Q", good, PH + 3 * 56 + 8)[0]
    rx = struct.unpack_from("<Q", good, PH + 2 * 56 + 32)[0]
    B = 1 << 64
    return [
        ("magic", put("B", 1, 0), 1),
        ("32-bit class", put("B", 4, 1), 2),
        ("big-endian", put("B", 5, 2), 2),
        ("x86_64", put("<H", 18, 62), 3),
        ("ET_EXEC", put("<H", 16, 2), 4),
        ("version", put("<I", 20, 2), 5),
        ("header size", put("<H", 52, 60), 5),
        ("phentsize 57", put("<H", 54, 57), 6),
        ("phentsize 0", put("<H", 54, 0), 6),
        ("phnum 0", put("<H", 56, 0), 6),
        ("phnum 65535", put("<H", 56, 65535), 6),
        ("phnum 64 past the end", both(put("<H", 56, 64), put("<Q", 32, (n - 64) & ~7)), 6),
        ("phoff past the end", put("<Q", 32, (n + 8) & ~7), 6),
        ("phoff wraps", put("<Q", 32, B - 8), 6),
        ("phoff unaligned", put("<Q", 32, 65), 6),
        ("phoff in the header", put("<Q", 32, 8), 6),
        ("offset past the end", ph(2, "off", n + 0x10000), 7),
        ("offset wraps", ph(2, "off", B - 0x10000), 7),
        ("filesz past the end", both(ph(2, "filesz", n + 1), ph(2, "memsz", n + 1)), 7),
        ("filesz wraps", both(ph(2, "filesz", B - 1), ph(2, "memsz", B - 1)), 7),
        ("offset + filesz wraps to a small number", both(ph(4, "filesz", B - 0x100), ph(4, "memsz", B - 1)), 7),
        ("memsz below filesz", ph(2, "memsz", rx - 1), 8),
        ("memsz wraps", ph(4, "memsz", B - 0x10000), 9),
        ("memsz huge", ph(4, "memsz", 1 << 40), 9),
        ("vaddr huge", ph(4, "vaddr", B - 0x10000), 9),
        ("align 3", ph(2, "align", 3), 10),
        ("vaddr and offset disagree", ph(2, "vaddr", 8), 10),
        ("W+X", ph(2, "flags", 7), 11),
        ("overlap", ph(4, "vaddr", 0), 12),
        ("shared page", both(ph(4, "align", 1), ph(4, "vaddr", (rx + 15) & ~15)), 12),
        ("entry in no segment", put("<Q", 24, 0x9000000), 13),
        ("entry in data", put("<Q", 24, struct.unpack_from("<Q", good, PH + 4 * 56 + 16)[0]), 13),
        ("entry past the code", put("<Q", 24, (rx + 3) & ~3), 13),
        ("entry unaligned", put("<Q", 24, struct.unpack_from("<Q", good, 24)[0] + 2), 13),
        ("code not executable", ph(2, "flags", 4), 13),
        ("dynamic past the end", ph(3, "off", (n + 15) & ~15), 14),
        ("dynamic size", ph(3, "filesz", 24), 14),
        ("dynamic without an end", ph(3, "filesz", 16), 14),
        ("needs a library", put("<Q", dyn, 1), 15),
        ("has relocations", put("<Q", dyn, 7), 15),
        ("has REL relocations", put("<Q", dyn, 17), 15),
        ("has PLT relocations", put("<Q", dyn, 23), 15),
        ("has RELR relocations", put("<Q", dyn, 36), 15),
        ("has an init function", put("<Q", dyn, 12), 15),
        ("has init functions", put("<Q", dyn, 25), 15),
        ("thread-local storage", ph(1, "type", 7), 16),
        ("no segment", both(ph(2, "type", 0), ph(4, "type", 0)), 17),
    ]


def elf(tmp, run):
    src, out = os.path.join(tmp, "p.kr"), os.path.join(tmp, "p.elf")
    open(src, "w").write('static u64[100] g\nfn main() -> u64 { g[1] = 41; println("hi"); return g[1] + 1 }\n')
    krc("--arch=arm64", "--target=android", src, "-o", out)
    good = open(out, "rb").read()

    cases = [("a program", lambda b: None, 0)] + mutants(good)
    files = []
    for i, (name, change, _) in enumerate(cases):
        b = bytearray(good)
        change(b)
        assert i == 0 or b != good, name
        files.append(os.path.join(tmp, f"m{i}"))
        open(files[-1], "wb").write(b)
    got = run("elf", "4096", *files).stdout.decode().split()
    check("elf: one answer per file", len(got), len(cases))
    for (name, _, want), g in zip(cases, got):
        check(f"elf: {name}", int(g), want)
    for page in ("4096", "16384", "65536"):
        check(f"elf: a program, {page}-byte pages", run("elf", page, out).stdout.decode().split(), ["0"])

    # every file cut short inside its segments is refused, and nothing past the end is read
    cuts = []
    code_end = struct.unpack_from("<Q", good, PH + 2 * 56 + 32)[0]
    for n in range(0, code_end, 5):
        cuts.append(os.path.join(tmp, f"c{n}"))
        open(cuts[-1], "wb").write(good[:n])
    r = run("elf", "4096", *cuts)
    check("elf: truncated files: no crash", r.returncode, 0)
    check("elf: truncated files: all refused", "0" in r.stdout.decode().split(), False)

    r = run("fuzz", out, "200000")
    check("elf: 200000 random changes", (r.returncode, b"BAD" in r.stdout), (0, False))

    loader(tmp, out, good)


def loader(tmp, out, good):
    """The whole loader, as an ARM64 program under qemu: it starts the program above and catches its output."""
    if not shutil.which("qemu-aarch64"):
        skip("the loader checks need qemu-aarch64")
        return
    host = os.path.join(tmp, "host")
    build("loader_host.kr", "arm64", host)
    go = lambda f, *a: subprocess.run(["timeout", "60", "qemu-aarch64", host, f, *a], capture_output=True)
    src, p = os.path.join(tmp, "q.kr"), os.path.join(tmp, "q.elf")

    def prog(text):
        open(src, "w").write(text)
        krc("--arch=arm64", "--target=android", src, "-o", p)
        return p

    r = go(out)
    check("loader: output and exit code", (r.stdout, r.returncode), (b"hi\n", 42))
    r = go(prog('static u64[9000] z\nfn main() -> u64 { u64 i = 0; u64 s = 0; while i < 9000 { s = s + z[i]; i = i + 1 }\n'
                ' z[8999] = 5; return s + z[8999] }'))
    check("loader: zeroed, writable data", (r.stdout, r.returncode), (b"", 5))
    r = go(prog("fn main() -> u64 { store8(fn_addr(\"main\"), 0); return 0 }"))
    check("loader: code is not writable", r.returncode, 128 + 11)
    r = go(prog("fn main() -> u64 { u64 n = 0; u64 fd = 3; while fd < 64 {\n"
                " if syscall_raw(25, fd, 1, 0, 0, 0, 0) < 1024 { n = n + 1 } fd = fd + 1 } return n }"))
    check("loader: no inherited descriptors", r.returncode, 0)
    r = go(prog("fn main() -> u64 { u8[16] b; u64 n = read(0, b, 16); write(1, b, n); return n }"), "-i")
    check("loader: interactive: a typed line arrives", (r.stdout, r.returncode), (b"abc\n", 4))
    # rt_sigaction and rt_sigprocmask say what the program started with: nothing ignored, nothing blocked
    r = go(prog("fn main() -> u64 { u64 n = 0; u64 s = 1; u64[4] a\n while s <= 64 {\n"
                " if syscall_raw(134, s, 0, a, 8, 0, 0) == 0 { if a[0] != 0 { n = n + 1 } } s = s + 1 }\n"
                " a[0] = 1; syscall_raw(135, 0, 0, a, 8, 0, 0); if a[0] != 0 { n = n + 100 } return n }"))
    check("loader: no inherited signal handling", r.returncode, 0)
    late = lambda f, *a: subprocess.run(["timeout", "20", "qemu-aarch64", host, f, *a], capture_output=True)
    r = late(prog("fn main() -> u64 { u64[2] t; t[0] = 1; t[1] = 0; while 1 == 1 { syscall_raw(101, t, 0, 0, 0, 0, 0) } return 0 }"), "-f")
    check("loader: STOP ends a program that never reads its input", (r.stdout, r.returncode), (b"\n[Stopped]\n", 137))
    b = bytearray(good)
    ph(2, "flags", 7)(b)
    open(p, "wb").write(b)
    for mode in ([], ["-i"]):
        r = go(p, *mode)
        check(f"loader: refusal {mode}", (r.stdout, r.returncode),
              (b"error: this program was not started: a segment is both writable and executable\n", 126))


def fnv(b):
    h = 0x811C9DC5
    for c in b:
        h = ((h ^ c) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def names(tmp, run):
    f = os.path.join(tmp, "n.kr")

    def got(text):
        open(f, "wb").write(text if isinstance(text, bytes) else text.encode())
        r = run("name", f)
        return r.stdout.split(b"\n")[:3] if r.returncode == 0 else [r.returncode]

    app = lambda n: got(b'static u64 app_name = "' + (n if isinstance(n, bytes) else n.encode()) + b'"\n')
    check("name: plain", app("My App 2"), [b"My App 2", b"MyApp2", b"myapp2"])
    check("name: digit first", app("3D"), [b"3D", b"3D", b"a3d"])
    check("name: none", got("fn main() { }"), [b"MyApp", b"MyApp", b"myapp"])
    check("name: commented out", got('// app_name = "x"\n'), [b"MyApp", b"MyApp", b"myapp"])
    for n in ("Καφές", "Café", "写真", "😀", "a😀b"):
        b = n.encode()
        a = "".join(c for c in n if c.isascii())
        check(f"name: {n}", app(n), [b, ((a or "app") + fnv(b)).encode(), ((a or "app").lower() + fnv(b)).encode()])
    check("name: two Greek names, two packages", app("Καφές")[2] != app("Τσάι")[2], True)
    for n, want in ((b"a\xe0\x80\x80b", b"ab"), (b"a\xed\xa0\x80b", b"ab"), (b"a\xf0\x80\x80\x80b", b"ab"),
                    (b"a\xf4\x90\x80\x80b", b"ab"), (b"\xed\x9f\xbf", b"\xed\x9f\xbf"), (b"\xf4\x8f\xbf\xbf", b"\xf4\x8f\xbf\xbf"),
                    (b"a\xffb", b"ab"), (b"a\xce", b"a"), (b"\xe5\x86", b"MyApp"), (b"a\x7f/\\b\tc", b"abc")):
        check(f"name: dropped bytes in {n}", app(n)[0], want)
    check("name: file ends inside a character", got(b'app_name = "ab\xce')[0], b"ab")
    for k in range(50, 70):
        name, slug, pkg = app("x" * k + "é" * 10)
        name.decode(), slug.decode()           # whole characters only
        check(f"name: long, {k}", (len(name) in (61, 62), len(slug) < 48, slug[-8:].decode()),
              (True, True, fnv(name) if k < 61 else "x" * 8))
    check("name: long ASCII", app("y" * 90), [b"y" * 62, b"y" * 47, b"y" * 47])


def keys(tmp, run):
    f = os.path.join(tmp, "key")
    k = "00ff" * 15 + "aBcD"

    def go(mode, text):
        open(f, "wb").write(text.encode())
        r = run(mode, f)
        return (r.returncode, r.stdout.decode().strip())

    for t in (k, k + "\n", f" \r\n\t{k} \r\n"):
        check(f"key: {t!r}", go("key", t), (1, k))
    for t in ("", " ", k[:-1], k + "0", k[:-1] + "g", k[:32] + " " + k[32:], "0x" + k, "key " + k, k + "\n" + k, k[:-1] + "\0"):
        check(f"key: refused {t!r}", go("key", t), (0, ""))
    for t in (k + "\n", "warning: x\n" + k + "\n", "a\nb\r\n" + k + "\r\n"):
        check(f"key: last line of {t!r}", go("sha", t), (1, k))
    for t in ("", "\n", "error: x\n", k + "\nerror: x\n", k + "x\n"):
        check(f"key: no fingerprint in {t!r}", go("sha", t), (0, ""))

    def path(d, n):
        r = run("path", d, n)
        return (r.returncode, r.stdout.decode().strip())

    check("key path", path("/data/user/0/p/files", "/k"), (1, "/data/user/0/p/no_backup/k"))
    check("key path: slash at the end", path("/data/p/files/", "/k"), (1, "/data/p/no_backup/k"))
    check("key path: just fits", path("/" + "d" * 26 + "/files", "/k"), (1, "/" + "d" * 26 + "/no_backup/k"))
    for d in ("", "/", "files", "/files", "/" + "d" * 40 + "/files", "/" + "d" * 27 + "/files"):
        check(f"key path: refused {d!r}", path(d, "/k"), (0, ""))
    for w in ("480", "540", "599", "600", "720", "1280", "2400"):
        r = run("ui", w)
        check(f"key panel, {w} wide", (r.stdout, r.returncode), (b"ok\n", 0))


class App:
    """tests/app_host.kr with krc itself as an ARM64 program, in a folder laid out as Android's."""
    def __init__(self, tmp, kelf):
        self.host, self.kelf = os.path.join(tmp, "ahost"), kelf
        self.dir = os.path.join(tmp, "app")
        self.files, self.nb, self.out = (os.path.join(self.dir, d) for d in ("files", "no_backup", "out"))
        self.reset()

    def reset(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.files)
        os.makedirs(self.out)

    def go(self, *steps, elf=None):
        r = subprocess.run(["timeout", "60", "qemu-aarch64", self.host, elf or self.kelf, self.files, *steps], capture_output=True)
        text = r.stdout.decode(errors="replace").splitlines()
        return text if r.returncode == 0 else [r.returncode, *text]

    def put(self, name, text):
        p = name if os.path.isabs(name) else os.path.join(self.files, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(text)
        return p

    def get(self, name):
        p = os.path.join(self.files, name)
        return open(p).read() if os.path.exists(p) else None


RUN, SAVE, APK, MAKE, BACKUP, RESTORE, INFO, NEWKEY = "act=1", "act=2", "act=1024", "act=4096", "act=8192", "act=16384", "act=32768", "act=65536"


def app(tmp):
    src = os.path.join(os.path.dirname(STD), "src/main.kr")
    if not shutil.which("qemu-aarch64") or not os.path.exists(src):
        skip("the project, export and key checks need qemu-aarch64 and the KernRift source beside std/")
        return
    kelf = os.path.join(tmp, "krc.elf")
    krc("--arch=arm64", "--target=android", src, "-o", kelf)
    a = App(tmp, kelf)
    build("app_host.kr", "arm64", a.host)
    project(a)
    jobs(a)
    key_store(tmp, a)


def project(a):
    """Opening, saving and naming files: nothing may overwrite what is on the disk unasked."""
    r = a.go("start", "tabs", "status")
    tpl = {n: a.get(n) for n in ("main.kr", "math_utils.kr", "apk_wrapper.kr")}
    check("project: an empty folder gets the template", ([len(v or "") > 100 for v in tpl.values()], len(r)), ([True] * 3, 4))
    a.put("main.kr", "// mine\nfn main() { }\n")
    os.remove(os.path.join(a.files, "math_utils.kr"))
    r = a.go("start", "tabs", SAVE, "files")
    check("project: a restart opens main.kr and changes nothing", (r, a.get("main.kr"), a.get("apk_wrapper.kr") == tpl["apk_wrapper.kr"]),
          ([">main.kr 22 0", *r[1:]], "// mine\nfn main() { }\n", True))
    check("project: the listing, in any order", sorted(r[1:]), ["apk_wrapper.kr", "main.kr"])

    new = a.put(os.path.join(a.dir, "new"), "// edited\n")
    check("project: an edit is saved", (a.go("start", f"tab=main.kr={new}", SAVE, "tabs", "status"), a.get("main.kr")),
          ([">main.kr 10 0", "SAVED ALL OPEN TABS"], "// edited\n"))
    check("project: no temporary file stays", sorted(os.listdir(a.files)), ["apk_wrapper.kr", "main.kr"])
    big = a.put(os.path.join(a.dir, "big"), "// longer than it was\n" * 100)
    r = a.go("start", f"tab=main.kr={big}", "full", SAVE, "tabs", "status", RUN, "con", "state", "do")
    check("project: a full disk leaves the old file, the tab stays unsaved, and nothing is compiled",
          (r, a.get("main.kr"), sorted(os.listdir(a.files))),
          ([">main.kr 2200 1", "COULD NOT SAVE main.kr", "error: COULD NOT SAVE main.kr (is the disk full?); nothing was started",
            "run 3 exit 1", "job 0 busy 0"], "// edited\n", ["apk_wrapper.kr", "main.kr"]))

    # a file that changed on the disk: only tabs with edits are written
    a.put("lib.kr", "// lib\n")
    r = a.go("start", "open=lib.kr", f"tab=main.kr={new}", "open=main.kr", "tabs", "open=lib.kr", SAVE)
    check("project: opening a file that has unsaved edits keeps them", r, [">main.kr 10 1", "lib.kr 7 0"][:2])
    r = a.go("start", "tpl=0", "tpl=0", "tabs", "status")
    check("project: a template does not touch files that exist", (r[0], r[-1], a.get("main.kr")),
          (">main.kr 10 0", "main.kr EXISTS ALREADY: NOT CHANGED", "// edited\n"))
    one = a.go("start", "tpl=1", "tabs")
    check("project: the same template twice is the same tab", (a.go("start", "tpl=1", "tpl=1", "tabs"), "primes.kr" in one[1]), (one, True))
    r = a.go("start", "new=lib.kr", "tabs")
    check("project: NEW with the name of a file opens it", (r, a.get("lib.kr")), (["main.kr 10 0", ">lib.kr 7 0"], "// lib\n"))
    r = a.go("start", "rename=lib.kr", "tabs", "status")
    check("project: a rename does not replace a file", (r, a.get("lib.kr")), ([">main.kr 10 0", "THERE IS A FILE OF THAT NAME ALREADY"], "// lib\n"))
    r = a.go("start", "open=lib.kr", "rename=sub.kr", "tabs")
    check("project: a rename", (r, a.get("lib.kr"), a.get("sub.kr")), (["main.kr 10 0", ">sub.kr 7 0"], None, "// lib\n"))
    check("project: delete", ("sub.kr" in a.go("start", "files"), a.go("start", "del=sub.kr", "files").count("sub.kr"), a.get("sub.kr")), (True, 0, None))

    a.put("huge.kr", "/" * 524287)
    r = a.go("start", "open=huge.kr", "tabs", "status", SAVE)
    check("project: a file that is too large is not opened", (r, len(a.get("huge.kr"))), ([">main.kr 10 0", "TOO LARGE (512 KIB IS THE MOST): huge.kr"], 524287))
    a.put("main.kr", "/" * 524287)
    r = a.go("start", "tabs", "status", SAVE)
    check("project: nor is it replaced at the start", (r, len(a.get("main.kr"))), ([">new_1.kr 0 0", "TOO LARGE (512 KIB IS THE MOST): main.kr"], 524287))
    a.put("main.kr", "// edited\n")

    # another folder
    other = os.path.join(a.dir, "other")
    a.put(other + "/src/main.kr", "// other\n")
    a.put(other + "/a.kr", "// a\n")
    r = a.go("start", f"tab=main.kr={big}", "dir=" + other, "tabs", SAVE)
    check("project: OPEN DIR saves here, then shows that folder", (r, len(a.get("main.kr")), open(other + "/src/main.kr").read(), os.path.exists(other + "/main.kr")),
          ([">src/main.kr 9 0"], 2200, "// other\n", False))
    long = os.path.join(a.dir, "d" * 250)
    check("project: a folder whose name is cut short is not written to", (a.go("start", "dir=" + long, "tabs")[-1][:1], os.path.exists(long)), (">", False))
    # undo after a tab was closed must not put one file's text into another
    r = a.go("start", "type=a b", "undo", "tabs", "type=a b", "new=z.kr", "close=main.kr", "undo", "tabs")
    size = len(a.get("main.kr"))
    check("project: undo, and none after a tab was closed", (r[0], [x.split()[:2] for x in r[1:]]), (f">main.kr {size - 3} 1", [[">z.kr", "20"]]))
    r = a.go("start", "type=a b", "dir=" + other, "undo", "tabs")
    check("project: nor after another folder was opened", r, [">src/main.kr 9 0"])
    a.put("main.kr", "// edited\n")
    check("project: a saved file is on the disk", a.go("start", "syncs", "type=ab", SAVE, "syncs"), ["syncs 0", "syncs 1"])
    a.reset()


def manifest(apk):
    """The strings of a binary AndroidManifest.xml."""
    x = zipfile.ZipFile(apk).read("AndroidManifest.xml")
    count, _, _, start, _ = struct.unpack_from("<IIIII", x, 16)
    out = []
    for o in struct.unpack_from(f"<{count}I", x, 36):
        n, = struct.unpack_from("<H", x, 8 + start + o)
        out.append(x[10 + start + o:10 + start + o + 2 * n].decode("utf-16-le"))
    return out


def jobs(a):
    """RUN and APK, from the tabs to the exported file."""
    a.go("start")
    prog = lambda t: a.put(os.path.join(a.dir, "prog"), t)
    p = prog('import "math_utils.kr"\nfn main() -> u64 { println(sum_squares(3)); return 7 }\n')
    r = a.go("start", f"tab=main.kr={p}", RUN, "do", "con", "state", "do")
    check("run: an edit that was not saved, with an import", r, ["job 1 busy 0", "14", "run 4 exit 7", "job 0 busy 0"])
    r = a.go("start", "tpl=1", f"tab=main.kr={p}", RUN, "close=main.kr", "do", "con")
    check("run: what was asked for, also when the tabs change meanwhile", r, ["job 1 busy 0", "14"])
    r = a.go("start", f"tab=main.kr={prog('fn main() { nope() }')}", RUN, "do", "state", "con")
    check("run: a compile error", (r[1], "undefined function" in "".join(r)), ("run 3 exit 1", True))
    check("run: only one job at a time", a.go("start", "busy=1", RUN, "busy=0", "do"), ["job 0 busy 0"])
    check("run: make", a.go("start", MAKE, "status"), ["THERE IS NO MAKE ON ANDROID"])
    r = a.go("start", RUN, "do", "state", elf=prog("not an ELF file" * 10))
    check("run: krc does not start", r[1], "run 3 exit 126")
    check("run: no krc", a.go("start", RUN, "con", "state", elf=prog("x")), ["error: bundled krc_arm64.elf asset not loaded", "run 3 exit 1"])

    cli = 'import "math_utils.kr"\nfn main() -> u64 { u64 app_name = "Καφές 2"; println(sum_squares(3)); return 0 }\n'
    r = a.go("start", f"tab=main.kr={prog(cli)}", APK, "do", "state", "con", "key")
    out = os.listdir(a.out)
    check("export: built, and the first key is announced", (r[:3], "BACK IT UP NOW: FILES > SIGNING KEY." in r, len(out)),
          (["job 2 busy 0", "run 2 exit 0", "SIGNED ANDROID APK BUILT ON DEVICE!"], True, 1))
    check("export: the file's name", out, ["2" + fnv("Καφές 2".encode()) + ".apk"])
    key = os.path.join(a.nb, "apk-signing.key")
    fp = subprocess.run([KRC, "--apk-key-info=" + key], capture_output=True, text=True).stdout.strip()
    check("export: the panel knows the new key", r[-1], fp)
    if out:
        apk = os.path.join(a.out, out[0])
        cert = signer(apk)
        check("export: the APK holds that certificate", hashlib.sha256(cert).hexdigest(), fp)
        m = manifest(apk)
        so = zipfile.ZipFile(apk).read("lib/arm64-v8a/libmain.so")
        check("export: name and package", (m[23], m[18]), ("Καφές 2", "org.heniokhos.a2" + fnv("Καφές 2".encode())))
        check("export: the wrapper is in it", b"ANativeActivity_onCreate" in so and "Καφές 2".encode() in so)
        check("export: v1 and v2 signatures", "META-INF/CERT.EC" in zipfile.ZipFile(apk).namelist() and b"APK Sig Block 42" in open(apk, "rb").read())
    check("export: the generated file is no project file", ("_kyrbis_apk_entry.kr" in a.go("start", "files"), a.get("main.kr")), (False, cli))
    before = open(key).read()
    r = a.go("start", APK, "do", "state", "con")
    check("export: the same key again, without the announcement", (r[1], "BACK IT UP" in "".join(r), open(key).read()), ("run 2 exit 0", False, before))
    r = a.go("start", "noexport", APK, "do", "state", "con")
    check("export: cannot be copied to Downloads", (r[1], r[2][:25]), ("run 3 exit 1", "error: the APK was built,"))
    r = a.go("start", "tpl=3", APK, "do", "state")
    native = [n for n in os.listdir(a.out) if n not in out]
    check("export: a NativeActivity is exported without the wrapper", (r[1], len(native), a.get("_kyrbis_apk_entry.kr") is not None), ("run 2 exit 0", 1, True))
    for what, text, msg in (("no main", "fn x() { }\n", "has no `fn main()`"), ("parameters", "fn main(u64 a) { }\n", "takes parameters")):
        r = a.go("start", f"tab=main.kr={prog(text)}", APK, "do", "state", "con")
        check(f"export: {what}", (r[1], msg in r[2]), ("run 3 exit 1", True))
    a.put("main.kr", cli)
    if os.getuid() != 0:
        os.chmod(key, 0)
        r = a.go("start", APK, "do", "state", "con")
        check("export: a key that cannot be read is not replaced", (r[1], "cannot be read" in r[2], os.listdir(a.nb)), ("run 3 exit 1", True, ["apk-signing.key"]))
        os.chmod(key, 0o600)
    check("export: the key is as it was", open(key).read(), before)
    os.remove(os.path.join(a.files, "apk_wrapper.kr"))
    r = a.go("start", APK, "do", "con")
    check("export: no wrapper file", "cannot read apk_wrapper.kr" in r[1], True)
    a.reset()


def signer(apk):
    b = open(apk, "rb").read()
    cd, = struct.unpack_from("<I", b, b.rfind(b"PK\5\6") + 16)
    size, = struct.unpack_from("<Q", b, cd - 24)
    v = b[cd - size - 8 + 20:]
    lp = lambda b, o=0: (b[o + 4:o + 4 + struct.unpack_from("<I", b, o)[0]], o + 4 + struct.unpack_from("<I", b, o)[0])
    sd = lp(lp(lp(v)[0])[0])[0]
    return lp(lp(sd, lp(sd)[1])[0])[0]


def key_store(tmp, a):
    """Making, checking, replacing and copying the key."""
    key, new, nb, go = os.path.join(a.nb, "apk-signing.key"), os.path.join(a.nb, "apk-signing.new"), a.nb, a.go
    clip = lambda text: open(os.path.join(a.dir, "clip"), "w").write(text)

    def info(path):                            # what the krc of this machine says about the key
        r = subprocess.run([KRC, "--apk-key-info=" + path], capture_output=True, timeout=60)
        return r.stdout.decode().strip()

    check("key: none yet", go(INFO, "key", BACKUP, "status", "do"), ["key 1 exists 0", "", "THE KEY COULD NOT BE COPIED", "job 0 busy 0"])
    fp = go("make")
    first = open(key).read()
    check("key: made", (fp, len(first), os.listdir(nb)), ([info(key)], 65, ["apk-signing.key"]))
    check("key: only for the user", (os.stat(key).st_mode & 0o777, os.stat(nb).st_mode & 0o777), (0o600, 0o700))
    check("key: looked at", go(INFO, "do", "key"), ["job 3 busy 0", "key 2 exists 1", *fp])
    check("key: looked at once", go(INFO, "do", INFO, "do"), ["job 3 busy 0", "job 0 busy 0"])
    check("key: copied, and marked as a secret", go(BACKUP, "status"), ["copied, secret 1", first.strip(), "KEY COPIED: PASTE IT INTO A SAFE PLACE NOW"])
    check("key: while a program runs", go("busy=1", INFO, "key", RESTORE, "status", NEWKEY, "status", "busy=0", "do", "panel=1", "act=0", "do", "key"),
          ["key 4 exists 1", "", *["BUSY: TRY AGAIN WHEN THE PROGRAM HAS ENDED"] * 2, "job 0 busy 0", "job 3 busy 0", "key 2 exists 1", *fp])
    r = go("make")
    check("key: one that exists is never made again", (r, open(key).read(), os.listdir(nb)),
          (["error: there is a signing key already; it was not replaced", ""], first, ["apk-signing.key"]))
    os.remove(key)
    r = go("intruder", "make")
    check("key: nor one that appeared while krc was making it", (r[0][:37], open(key).read(), os.listdir(nb)),
          ("error: there is a signing key already", "precious", ["apk-signing.key"]))
    open(key, "w").write(first)

    other = "%064X" % 0x1234567890ABCDEF
    for what, bad in (("zero", "0" * 64), ("too large", "f" * 64)):
        clip(bad)
        r = go(INFO, "do", RESTORE, "do", "state", "con", "key")
        check(f"key: {what} refused, fingerprint kept", (r[1:3], r[3][:37], r[-1]),
              (["job 4 busy 0", "run 3 exit 0"], "error: this is not a usable signing k", *fp))
        check(f"key: {what}: the old key is untouched", (open(key).read(), os.listdir(nb)), (first, ["apk-signing.key"]))
    for what, text in (("no key", "hello"), ("half a key", other[:40])):
        clip(text)
        check(f"key: {what} on the clipboard", (go(RESTORE, "status", "do"), open(key).read()),
              (["NO KEY ON THE CLIPBOARD (64 HEX CHARACTERS)", "job 0 busy 0"], first))
    clip(other)
    r = go(RESTORE, "do", "state", "con", INFO, "do", "key")
    ofp = info(key)
    check("key: restored", (r[:5], r[-1], open(key).read(), os.listdir(nb)),
          (["job 4 busy 0", "run 2 exit 0", "SIGNING KEY RESTORED", "Certificate SHA-256:", ofp], ofp, other + "\n", ["apk-signing.key"]))
    check("key: another key, another identity", ofp != fp[0] and len(ofp) == 64, True)
    check("key: on the disk, and so is its name", go("syncs", RESTORE, "syncs", "do", "syncs"), ["syncs 0", "syncs 1", "job 4 busy 0", "syncs 1"])
    check("key: nothing comes between the new key and the check", (go(RESTORE, RUN, "do", "do"), go(INFO, RUN, "do", "do"), go(NEWKEY, RUN, "do", "do")),
          (["job 4 busy 0", "job 0 busy 0"], ["job 3 busy 0", "job 0 busy 0"], ["job 5 busy 0", "job 0 busy 0"]))
    check("key: staged for the user only", (go(RESTORE), os.stat(new).st_mode & 0o777), ([], 0o600))

    open(new, "w").write("left from a crash")
    os.remove(key)
    check("key: a half-written file from a crash does no harm", (len(go("make")[0]), os.listdir(nb)), (64, ["apk-signing.key"]))
    saved = open(key).read()
    open(key, "w").write(saved[:40])
    r = go(INFO, "do", "key", BACKUP, "status")
    check("key: a damaged key is not used", r, ["job 3 busy 0", "key 3 exists 1", "", "THE KEY COULD NOT BE COPIED"])
    r = go(NEWKEY, "do", "state", "con", "key")
    made = open(key).read()
    check("key: a new one after damage, and the damaged file is kept", (r[:4], r[-1], open(os.path.join(nb, "apk-signing.bad01")).read(), sorted(os.listdir(nb))),
          (["job 5 busy 0", "run 2 exit 0", "NEW SIGNING KEY MADE", "Certificate SHA-256:"], info(key), saved[:40], ["apk-signing.bad01", "apk-signing.key"]))
    r = go(NEWKEY, "do", "con")
    check("key: a good key is not replaced by NEW KEY", (r[1], open(key).read()), ("The signing key is in order; it was not replaced.", made))
    open(key, "w").write("")
    check("key: an empty file too, under the next name", (go(NEWKEY, "do")[0], sorted(os.listdir(nb))),
          ("job 5 busy 0", ["apk-signing.bad01", "apk-signing.bad02", "apk-signing.key"]))
    for n in ("1", "2"): os.remove(os.path.join(nb, "apk-signing.bad0" + n))
    open(key, "w").write(saved)
    if os.getuid() != 0:
        os.chmod(key, 0)
        check("key: one that cannot be read is not a missing one", go(INFO, "key")[0], "key 3 exists 2")
        os.chmod(key, 0o600)
        clip(other)
        os.chmod(nb, 0o500)
        check("key: folder not writable", (go(RESTORE, "status", "do"), open(key).read()), (["THE KEY COULD NOT BE SAVED", "job 0 busy 0"], saved))
        os.chmod(nb, 0o700)
    check("key: full disk", (go("full", RESTORE, "status", "do"), open(key).read(), os.listdir(nb)),
          (["THE KEY COULD NOT BE SAVED", "job 0 busy 0"], saved, ["apk-signing.key"]))
    broken = os.path.join(tmp, "broken.elf")
    open(broken, "wb").write(open(a.kelf, "rb").read()[:5000])
    r = go(INFO, "do", "key", NEWKEY, "do", "con", elf=broken)
    check("key: krc does not start: a good key is not called damaged, nor put aside", (r[1], r[-1], open(key).read(), os.listdir(nb)),
          ("key 5 exists 1", "error: the signing key could not be checked; nothing was changed", saved, ["apk-signing.key"]))
    os.remove(key)
    r = go("make", "key", elf=broken)
    check("key: krc does not start", (r[0][:36], r[-2], os.listdir(nb)), ("error: this program was not started:", "key 0 exists 0", []))


def threads(tmp):
    """The render thread scans on every frame while the compile thread scans too."""
    text = open(os.path.join(ROOT, "src/kr_scan.kr")).read()
    for n in ("kr_count_fn", "kr_rename_main"): text = text.replace(f"fn {n}(", f"@export\nfn {n}(", 1)
    src, so = os.path.join(tmp, "scan.kr"), os.path.join(tmp, "scan.so")
    open(src, "w").write(text)
    krc("--emit=so", "--arch=x86_64", "--target=linux", src, "-o", so)
    lib = ctypes.CDLL(so)
    for f in (lib.kr_count_fn, lib.kr_rename_main): f.restype = ctypes.c_uint64
    prog = b'// x\nfn helper() { f"{main()}" }\nfn main() { helper() }\n' * 1 + b"fn f() { { } }\n" * 400
    want = ctypes.create_string_buffer(len(prog) * 3 + 64)
    n = ctypes.c_uint64()
    lib.kr_rename_main(prog, ctypes.c_uint64(len(prog)), want, ctypes.byref(n))
    want, stop, bad = want.raw[:n.value], threading.Event(), []

    def other():
        while not stop.is_set():
            if lib.kr_count_fn(prog, ctypes.c_uint64(len(prog)), b"main", ctypes.c_uint64(4)) != 1: bad.append("count")

    t = threading.Thread(target=other)
    t.start()
    for _ in range(3000):
        out, n = ctypes.create_string_buffer(len(prog) * 3 + 64), ctypes.c_uint64()
        rc = lib.kr_rename_main(prog, ctypes.c_uint64(len(prog)), out, ctypes.byref(n))
        if rc != 0 or out.raw[:n.value] != want: bad.append(rc)
    stop.set()
    t.join()
    check("scan: two threads at once", (bad[:5], b"_user_main" in want), ([], True))


# The places of JNI's functions in its table, from the JNI specification
JNI = dict(fn_find_cls=6, fn_exc_clear=17, fn_new_gref=21, fn_new_obj_a=30, fn_get_cls=31, fn_get_mid=33, fn_call_obj_a=36,
           fn_call_boo_a=39, fn_call_int_a=51, fn_call_voi_a=63, fn_get_smid=113, fn_call_so_a=116, fn_call_sv_a=143,
           fn_new_str=167, fn_get_utf=169, fn_rel_utf=170, fn_new_barr=176, fn_set_breg=208, fn_exc_check=228)


def jni():
    for name in ("main_ide_apk.kr", "jni_keyboard.kr"):
        text = open(os.path.join(ROOT, "src", name)).read()
        rows = re.findall(r"u64 (\w+)\s*= load64\(t \+ (\d+) \* 8\)", text)
        check(f"jni: {name}: every function at its place", [r for r in rows if JNI.get(r[0]) != int(r[1])], [])
        check(f"jni: {name}: nothing else reads the table", (len(rows) > 5, len(re.findall(r"load64\(t \+", text)) - len(rows)), (True, 0))
        check(f"jni: {name}: the VM's table", set(re.findall(r"load64\((?:vt|vm_tbl) \+ (\d+) \* 8\)", text)), {"4", "5"})


def fork_build(tmp):
    """The Android shell still compiles with the loader and the wrapper code in it."""
    krc("--emit=so", "--arch=arm64", "--target=android", os.path.join(ROOT, "src/main_ide_apk.kr"),
        "-o", os.path.join(tmp, "ide.so"))


main()
