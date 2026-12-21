#!/usr/bin/env python3
"""Host checks: `make check` (Linux x86_64; needs krc, and qemu-aarch64 for the Android parts)."""
import concurrent.futures, ctypes, hashlib, os, re, shutil, struct, subprocess, sys, tempfile, threading, zipfile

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
    shell = open(os.path.join(ROOT, "src/main_linux.kr")).read()
    check("build: the Linux shell has its main", shell.count("\nfn main() -> u64 {"), 1)
    shell = shell.replace("\nfn main() -> u64 {", "\nfn shell_main() -> u64 {")
    for n, text in ((name, None), ("host_steps.kr", None), ("main_linux.kr", re.sub(r'import "(?=\w+\.kr")', f'import "{ROOT}/src/', shell))):
        text = text or open(os.path.join(ROOT, "tests", n)).read()
        text = text.replace('"../src/main_linux.kr"', '"main_linux.kr"').replace('"std/', f'"{STD}/').replace('"../src/', f'"{ROOT}/src/')
        open(os.path.join(BUILD_TMP[0], n), "w").write(text)
    src = os.path.join(BUILD_TMP[0], name)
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
        shells(tmp)
        linux_files(tmp)
        elf(tmp, run)
        app(tmp)
        making(tmp)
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

    check("key path", path("/data/user/0/p/files", "no_backup/k"), (1, "/data/user/0/p/no_backup/k"))
    check("key path: slash at the end", path("/data/p/files/", "signing/k"), (1, "/data/p/signing/k"))
    check("key path: just fits", path("/" + "d" * 26 + "/files", "no_backup/k"), (1, "/" + "d" * 26 + "/no_backup/k"))
    for d in ("", "/", "files", "/files", "/" + "d" * 40 + "/files", "/" + "d" * 27 + "/files"):
        check(f"key path: refused {d!r}", path(d, "no_backup/k"), (0, ""))
    for w, h in (("480", "1280"), ("540", "1280"), ("599", "1280"), ("600", "1280"), ("720", "1280"), ("1280", "1280"), ("2400", "1280"),
                 ("320", "480"), ("800", "480"), ("720", "800"), ("720", "864"), ("1280", "720"), ("720", "1600")):
        r = run("ui", w, h)
        check(f"key panel, {w} x {h}", (r.stdout, r.returncode), (b"ok\n", 0))
    panel_texts(run)


def panel_texts(run):
    """What the first window of the signing key says, by state."""
    A, B = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa1111111111111111111111111111111b", "cccccccccccccccccccccccccccccccc2222222222222222222222222222222d"
    rows = {tuple(map(int, l.split("|")[0].split())): l.split("|")[1:] for l in run("texts").stdout.decode().splitlines()}
    check("texts: every state", (len(rows), all(len(t) == 12 for t in rows.values())), (288, True))
    for two in range(4):
        t = rows[(6, two, 0, 0, 0)]
        k1 = [A[:32], A[32:]] if two & 1 else ["this file is damaged", ""]
        k2 = [B[:32], B[32:]] if two & 2 else ["this file is damaged", ""]
        check(f"texts: two keys, good ones {two}", t[3:10], ["KEY 1:", *k1, "", "KEY 2:", *k2])
    for may in (0, 1):
        for copied in (0, 1):
            t = rows[(2, 0, may, copied, 0)]
            want = ["", ""] if copied else ["If Android's backup is on, it may hold this key, encrypted.", "Kyrbis cannot see whether it does. Keep a copy."] if may else ["Not backed up. Copy this key now.", ""]
            check(f"texts: a key, may {may}, copied {copied}", (t[4:7], t[8:10]), (["Certificate SHA-256:", A[:32], A[32:]], want))
    for two in range(4):
        t = rows[(5, two, 0, 0, 0)]
        check(f"texts: a file cannot be read, good ones {two}", t[4:8], ["A key file cannot be read, so nothing is changed.", "Restart the phone and try again.",
              "BACK UP copies the key file that can be read." if two else "", "Reinstalling Kyrbis deletes the key: do it only with a copy."])
    check("texts: nowhere a reinstall without a copy", [k for k, t in rows.items() if any("reinstall" in x.lower() for x in t) and not any("only with a copy" in x for x in t)], [])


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

    def copy(self, name):
        """Another one, with a folder of its own: to run beside this one."""
        b = object.__new__(App)
        b.__dict__.update(self.__dict__)
        b.dir = os.path.join(os.path.dirname(self.dir), name)
        b.files, b.nb, b.out = (os.path.join(b.dir, d) for d in ("files", "no_backup", "out"))
        b.reset()
        return b

    def clip(self, text):
        open(os.path.join(self.dir, "clip"), "w").write(text)

    def key_files(self):
        """What is in the key files; None for one that cannot be read."""
        return {n: open(os.path.join(self.dir, n)).read() if os.path.isfile(os.path.join(self.dir, n)) else None for n in self.keys()}

    def keys(self):
        """The key files, wherever they are."""
        return sorted(os.path.relpath(os.path.join(d, n), self.dir) for d, subs, names in os.walk(self.dir) for n in subs + names if n.startswith("apk-signing") and n not in ("apk-signing.copied", "apk-signing.made"))

    def copied(self):
        return os.path.exists(os.path.join(self.dir, MARK))

    def get(self, name):
        p = os.path.join(self.files, name)
        return open(p).read() if os.path.exists(p) else None


RUN, SAVE, APK, MAKE, BACKUP, RESTORE, INFO, NEWKEY, PICK = "act=1", "act=2", "act=1024", "act=4096", "act=8192", "act=16384", "act=32768", "act=65536", "act=131072"
MARK = "no_backup/apk-signing.copied"
MADE = "no_backup/apk-signing.made"          # a new key whose notice was not shown yet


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
    export_names(a)
    key_store(tmp, a)
    key_places(a)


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
          ([">main.kr 2200 1", "COULD NOT SAVE main.kr", "error: COULD NOT SAVE main.kr", "Nothing was started. Is the disk full, or the folder read-only?",
            "run 3 exit 1", "job 0 busy 0"], "// edited\n", ["apk_wrapper.kr", "main.kr"]))

    # KernRift's own source in the app's folder on the shared storage: its main.kr is too large for a tab, and RUN compiles it
    ext = os.path.join(a.dir, "ext")
    check("start: no folder there", a.go("begin=" + ext, "tabs"), [">main.kr 10 0"])
    src = ext + "/kr/src/"
    os.makedirs(src)
    for n, text in (("lexer.kr", "// lex\n"), ("bcj.kr", "// bcj\n"), ("other.kr", "fn main() { }\n")): a.put(src + n, text)
    check("start: there, but no main.kr", a.go("begin=" + ext, "tabs"), [">main.kr 10 0"])
    a.put(src + "main.kr", "fn main() { }\n" + "// more\n" * 70000)
    check("start: KernRift's source", a.go("begin=" + ext, "tabs", "entry", "open=other.kr", "entry", "quit"), ["lexer.kr 7 0", ">bcj.kr 7 0", "main.kr", "other.kr", "quit 1"])
    check("start: it says which folder that is, and KYRBIS FOLDER goes back", a.go("begin=" + ext, "status", "home=4=720", "at=60", "tabs", "status"),
          ["OPENED DIR " + src[:-1], "prompt 0", ">main.kr 10 0", "OPENED DIR " + a.files])
    a.put(src + "bcj.kr", "//" + "x" * 524288)
    check("start: a file that does not open is named", a.go("begin=" + ext, "tabs", "status"), [">lexer.kr 7 0", "TOO LARGE (512 KIB IS THE MOST): bcj.kr"])
    os.rename(src + "main.kr", ext + "/big"); os.mkdir(src + "main.kr"); a.put(src + "bcj.kr", "// bcj\n")
    r = a.go("begin=" + ext, "tabs", "files")
    check("start: main.kr is a folder", (r[0], sorted(r[1:])), (">main.kr 10 0", ["apk_wrapper.kr", "main.kr"]))
    os.rmdir(src + "main.kr"); os.rename(ext + "/big", src + "main.kr")
    check("start: and nothing was written there", (sorted(os.listdir(src)), a.get("main.kr")), (["bcj.kr", "lexer.kr", "main.kr", "other.kr"], "// edited\n"))
    check("dirs: KYRBIS FOLDER after another folder", a.go("start", "dir=" + src[:-1], "status", "home=4=720", "at=60", "tabs", "status"),
          ["TOO LARGE (512 KIB IS THE MOST): main.kr", "prompt 0", ">main.kr 10 0", "OPENED DIR " + a.files])
    check("dirs: that button on narrow screens, and nowhere else", (a.go("start", "dir=" + src[:-1], "home=4=320", "at=66", "at=60", "tabs"),
          a.go("start", "home=4=318", "at=30", "home=1=720", "at=60", "home=3=720", "at=60")), (["prompt 4", "prompt 0", ">main.kr 10 0"], ["prompt 4", "prompt 1", "prompt 3"]))
    mine = [(n, a.get(n)) for n in sorted(os.listdir(a.files))]
    for n, t in mine: os.remove(os.path.join(a.files, n))
    check("start: the private project is there, also when KernRift's source came first", a.go("begin=" + ext, "tabs", "status", "home=4=720", "at=60")[:3] + sorted(os.listdir(a.files)),
          ["lexer.kr 7 0", ">bcj.kr 7 0", "OPENED DIR " + src[:-1], "apk_wrapper.kr", "main.kr", "math_utils.kr"])
    os.remove(os.path.join(a.files, "math_utils.kr"))
    for n, t in mine: a.put(n, t)
    for gone, n in (("lexer.kr", "bcj.kr"), ("bcj.kr", "lexer.kr")):
        os.rename(src + gone, ext + "/gone")
        check(f"start: without {gone}", a.go("begin=" + ext, "tabs", "status"), [f">{n} 7 0", "OPENED DIR " + src[:-1]])
        os.rename(ext + "/gone", src + gone)
    os.unlink(src + "lexer.kr"); os.unlink(src + "bcj.kr"); a.put(src + "main.kr", "// kr\n")
    check("start: without those two", a.go("begin=" + ext, "tabs"), [">main.kr 6 0"])
    shutil.rmtree(ext)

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
    project_names(a)
    project_dirs(a)
    a.put("main.kr", "// edited\n")
    check("project: a saved file is on the disk", a.go("start", "log", "type=ab", SAVE), ["@open files/main.kr.kyrbis-tmp", "@write files/main.kr.kyrbis-tmp", "@fsync files/main.kr.kyrbis-tmp", "@rename files/main.kr.kyrbis-tmp files/main.kr"])
    a.reset()


def project_names(a):
    """NEW and RENAME against files that the list does not show."""
    a.reset()
    a.put("main.kr", "// mine\n"); a.put("lib.kr", "// lib\n"); a.put("data.csv", "1,2\n"); a.put("std/alloc.kr", "// std\n")
    for i in range(140): a.put(f"f{i:03}.kr", f"// {i}\n")
    files = lambda: {os.path.relpath(os.path.join(d, n), a.files): open(os.path.join(d, n)).read() for d, _, ns in os.walk(a.files) for n in ns}
    was = files()
    for n in ("data.csv", "std/alloc.kr", "lib.kr", "std\\alloc.kr", *(f"f{i:03}.kr" for i in range(0, 140, 10))):
        r = a.go("start", "new=" + n, "tabs", SAVE)
        check(f"names: NEW {n} shows the file", (r[1:], files() == was), ([f">{n.replace(chr(92), '/')} {len(was[n.replace(chr(92), '/')])} 0"], True))
        r = a.go("start", "open=lib.kr", "rename=" + n, "status", SAVE)
        check(f"names: RENAME to {n} is refused", (r == ["THERE IS A FILE OF THAT NAME ALREADY"] or n == "lib.kr", files() == was), (True, True))
    for n in ("./main.kr", "../x.kr", "/x.kr", "a//b.kr", "lib/", ".", "..", "a/../main.kr", "x.", "x ", "lib./x.kr", "C:x.kr", "main.kr::$DATA",
              "_kyrbis_apk_entry.kr", "std\\..\\main.kr", "a\tb.kr", "nul.kr", "NUL", "con.x.kr", "lib/Aux.kr", "prn .kr", "com1.kr", "LPT9", "conin$", "nul/x.kr"):
        want = ["THAT IS NOT A NAME FOR A FILE IN THE PROJECT"]
        r = a.go("start", "new=" + n, "status", SAVE), a.go("start", "open=lib.kr", "rename=" + n, "status", SAVE)
        check(f"names: {n} is refused", (r, files() == was, os.path.exists(os.path.join(a.dir, "x.kr"))), ((want, want), True, False))
    r = a.go("start", "new=nulx.kr", "new=com.kr", "new=com10.kr", "new=cons.kr", "new=lpt.kr", "files")
    check("names: not every name that begins so", [n for n in ("nulx.kr", "com.kr", "com10.kr", "cons.kr", "lpt.kr") if a.get(n) is None], [])
    for n in ("nulx.kr", "com.kr", "com10.kr", "cons.kr", "lpt.kr"): os.remove(os.path.join(a.files, n))
    os.mkdir(os.path.join(a.files, "Lib.KR"))          # taken on the disk, and listed in another case only
    check("names: the same name in another case", a.go("start", "open=lib.kr", "open=main.kr", "new=Lib.KR", "tabs"), ["main.kr 8 0", ">lib.kr 7 0"])
    os.rmdir(os.path.join(a.files, "Lib.KR"))
    os.mkdir(os.path.join(a.files, "folder"))
    r = a.go("start", "new=folder", "tabs", "status", SAVE)
    check("names: a folder", (r[0], len(r), r[1][-6:], files() == was), (">main.kr 8 0", 2, "folder", True))
    r = a.go("start", "new=lib/deep/x.kr", "tabs", "status", "rename=other/y.kr", "tabs")
    check("names: folders are made", (r[0], a.get("lib/deep/x.kr"), a.get("other/y.kr")), ("main.kr 8 0", None, "// KernRift module\n\n"))
    r = a.go("start", "new=n.kr", "rename=main.kr/m.kr", "tabs", "status")
    check("names: a rename that fails changes nothing", (r[1], r[2]), (">n.kr 20 0", "COULD NOT RENAME n.kr"))
    for n in ("/sys/devices/system/cpu/online", "/sys/kernel/uevent_seqnum"):        # 4096 bytes, says lseek, but fewer come
        if os.path.exists(n):
            os.symlink(n, os.path.join(a.files, "short.txt"))
            r = a.go("start", "open=short.txt", "tabs", "status")
            check("names: a file that cannot be read completely is not opened", r, [">main.kr 8 0", "COULD NOT OPEN short.txt"])
            os.remove(os.path.join(a.files, "short.txt"))
            break
    a.reset()


def project_dirs(a):
    """OPEN DIR, full tabs and closing, when a folder or file cannot be used."""
    new, big = a.put(os.path.join(a.dir, "new"), "// edited\n"), a.put(os.path.join(a.dir, "big"), "// longer than it was\n" * 100)
    a.put("main.kr", "// mine\n")
    other, nowhere = os.path.join(a.dir, "other2"), os.path.join(a.dir, "nowhere")
    a.put(other + "/main.kr", "// other\n")
    r = a.go("start", "dir=" + nowhere, "status", "tabs", "type=ab", SAVE, "dir=" + other, "tabs", "status")
    check("dirs: one that is not there changes nothing", (r, a.get("main.kr"), os.path.exists(nowhere)),
          (["CANNOT OPEN THE FOLDER " + nowhere, ">main.kr 8 0", ">main.kr 9 0", "OPENED DIR " + other], "ab// mine\n", False))
    a.put("main.kr", "// mine\n")
    if os.getuid() != 0:
        os.chmod(other, 0o300)
        r = a.go("start", "dir=" + other, "status", "tabs", SAVE)
        check("dirs: one that cannot be listed is not an empty one", (r, open(other + "/main.kr").read()), (["CANNOT OPEN THE FOLDER " + other, ">main.kr 8 0"], "// other\n"))
        os.chmod(other, 0o700)
        os.chmod(a.files, 0o300)
        r = a.go("start", "status", SAVE, "status")
        check("dirs: nor at the start", (r, a.get("main.kr")), (["THE PROJECT FOLDER CANNOT BE READ", "COULD NOT SAVE main.kr: THAT FILE EXISTS, RENAME THIS ONE"], "// mine\n"))
        os.chmod(a.files, 0o700)
        for n in ("math_utils.kr", "apk_wrapper.kr"): os.remove(os.path.join(a.files, n))
        empty = os.path.join(a.dir, "empty")
        os.mkdir(empty, 0o500)
        r = a.go("start", "dir=" + empty, "status", "tabs", "type=ab", SAVE)
        check("dirs: an empty one that cannot be written", (r, a.get("main.kr"), os.listdir(empty)),
              (["COULD NOT SAVE main.kr THERE; THE FOLDER WAS NOT CHANGED", ">main.kr 8 0"], "ab// mine\n", []))
        os.chmod(empty, 0o700)
    r = a.go("start", "dir=" + other, "del=main.kr", "new=main.kr", "dir=" + a.files, "tabs")
    check("dirs: there and back", r[-1], f">main.kr {len(a.get('main.kr'))} 0")
    a.put("main.kr", "// mine\n")
    csv = a.put(os.path.join(a.dir, "csv", "data.csv"), "precious\n")                       # a folder without listed files
    r = a.go("start", "new=data.csv", "dir=" + os.path.dirname(csv), "status", "tabs")
    check("dirs: a file that is not listed is not replaced", (r[0], open(csv).read()),
          ("COULD NOT SAVE data.csv: THAT FILE EXISTS, RENAME THIS ONE THERE; THE FOLDER WAS NOT CHANGED", "precious\n"))
    check("dirs: an empty one gets the open tabs", (a.go("start", "dir=" + a.put(os.path.join(a.dir, "fill", ".x"), "")[:-3], "tabs"), os.listdir(os.path.join(a.dir, "fill"))),
          ([">main.kr 8 0"], [".x", "main.kr"]) if os.listdir(os.path.join(a.dir, "fill"))[0] == ".x" else ([">main.kr 8 0"], ["main.kr", ".x"]))
    a.put(other + "/main.kr", "// other\n")
    r = a.go("start", f"tab=main.kr={big}", "full", "dir=" + other, "status", "tabs", "dir=" + a.dir, "tabs", "dir=" + other, "dir=" + other, "tabs")
    check("dirs: unsaved changes are dropped only when asked twice", (r, a.get("main.kr")),
          (["COULD NOT SAVE main.kr. OPEN DIR AGAIN TO DROP IT", ">main.kr 2200 1", ">main.kr 2200 1", ">main.kr 9 0"], "// mine\n"))

    for n in ("main.kr", "z.kr"): a.put(n, "// mine\n")
    drop = [f"tab=z.kr={big}", f"tab=main.kr={big}", "full", "dir=" + other]
    r = a.go("start", *drop, "close=z.kr", "close=z.kr", "dir=" + other, "status", "tabs")
    check("dirs: closing a tab in between starts the asking again", r, ["COULD NOT SAVE main.kr. OPEN DIR AGAIN TO DROP IT", ">main.kr 2200 1"])
    os.remove(os.path.join(a.files, "z.kr"))
    a.put("main.kr", "// mine\n")
    r = []
    for u in ([], ["undo"]):
        for n in os.listdir(a.files): os.remove(os.path.join(a.files, n))
        a.put("main.kr", "// mine\n")
        r.append(a.go("start", "type=a b c", SAVE, "del=main.kr", *u, "tabs"))
    check("dirs: undo does not bring back a deleted file's text", r[0], r[1])
    for n in os.listdir(a.files): os.remove(os.path.join(a.files, n))
    a.put("main.kr", "// mine\n")

    # all twelve tabs in use
    for i in range(13): a.put(f"t{i}.kr", "// t\n")
    opened = [f"tab=t{i}.kr={new}" for i in range(11)]
    r = a.go("start", f"tab=main.kr={new}", *opened, "open=t12.kr", "tabs")
    check("tabs: the twelfth is saved before another takes its place", (len(r), r[-1], a.get("t10.kr"), a.get("t9.kr")), (12, ">t12.kr 5 0", "// edited\n", "// t\n"))
    r = a.go("start", f"tab=main.kr={new}", *opened, "full", "open=t12.kr", "status", "new=u.kr", "tabs")
    check("tabs: nothing takes its place when that fails", (len(r), r[0], r[-1]), (13, "COULD NOT SAVE t10.kr", ">t10.kr 10 1"))
    r = a.go("start", *(f"open=t{i}.kr" for i in range(10)), f"tab=t10.kr={new}", "open=t12.kr", "tabs")
    check("tabs: one without changes goes first", (len(r), "t10.kr 10 1" in r, ">t12.kr 5 0" in r, a.get("t10.kr")), (12, True, True, "// edited\n"))
    r = a.go("start", "full", "new=u.kr", "status")
    check("tabs: a new file that cannot be written leaves nothing behind", (r, [n for n in os.listdir(a.files) if n[0] == "u"]), (["COULD NOT SAVE u.kr"], []))
    a.put("t1.kr", "// t\n")
    check("tabs: closing one saves it", (a.go("start", f"tab=t1.kr={new}", "close=t1.kr", "tabs"), a.get("t1.kr")), ([">main.kr 8 0"], "// edited\n"))
    r = a.go("start", f"tab=t1.kr={big}", "full", "close=t1.kr", "status", "type=a", "close=t1.kr", "tabs", "close=t1.kr", "tabs")
    check("tabs: one that cannot be saved is closed only when asked twice", (r, a.get("t1.kr")),
          (["COULD NOT SAVE t1.kr. CLOSE AGAIN TO DROP IT", "main.kr 8 0", ">t1.kr 2201 1", ">main.kr 8 0"], "// edited\n"))

    # a path that would be cut short
    deep = App.__new__(App)
    deep.host, deep.kelf = a.host, a.kelf
    deep.dir = os.path.join(a.dir, *["d" * 100] * 4)
    deep.files, deep.nb, deep.out = (os.path.join(deep.dir, d) for d in ("files", "no_backup", "out"))
    deep.dir = deep.dir + "/" + "e" * max(1, 470 - len(deep.dir))
    deep.files = deep.dir + "/files"
    if len(deep.files) < 490:
        deep.reset()
        cut = "x" * (510 - len(deep.files))
        open(os.path.join(deep.files, cut), "w").write("precious")
        check("dirs: nor is the file deleted that it would then name", (deep.go("del=" + cut + "yy.kr"), os.listdir(deep.files)), ([], [cut]))
        os.remove(os.path.join(deep.files, cut))
        n = "x" * 30 + ".kr"
        r = deep.go("start", "new=" + n, "status")
        check("dirs: a path that does not fit is not cut short", (r, n[:20] in "".join(os.listdir(deep.files))), (["COULD NOT SAVE " + n], False))
    a.reset()


    closing(a)
    deleting(a)
    folders(a)
    console(a.go, a.files, a.reset)


def closing(a):
    """Closing tabs and the program, and the second request that drops what cannot be saved."""
    a.put("main.kr", "// mine\n"); a.put("b.kr", "// b\n")
    f = a.put(os.path.join(a.dir, "f"), "// edited\n")
    x, y = f"tab=x.kr={f}", f"tab=y.kr={f}"
    drop = lambda n: f"COULD NOT SAVE {n}. CLOSE AGAIN TO DROP IT"
    for how in ("x", "ctrl=119", "close=main.kr"):
        a.put("main.kr", "// mine\n")
        r = a.go("start", "open=b.kr", f"tab=main.kr={f}", how, "tabs")
        check(f"closing: {how} saves the tab", (r, a.get("main.kr")), ([">b.kr 5 0"], "// edited\n"))
        r = a.go("start", "open=b.kr", "open=main.kr", "type=a", "full", how, "status", how, "tabs")
        check(f"closing: {how} twice drops it", (r, a.get("main.kr")), ([drop("main.kr"), ">b.kr 5 0"], "// edited\n"))
    r = a.go("start", x, y, "full", "close=x.kr", "close=y.kr", "status", "tabs")
    check("closing: twice is for one tab only", (r[0], len(r)), (drop("y.kr"), 4))
    r = a.go("start", x, y, "full", "close=x.kr", "close=x.kr", "close=y.kr", "status", "tabs")
    check("closing: nor for the one that takes its place", (r[0], r[1:]), (drop("y.kr"), ["main.kr 10 0", ">y.kr 10 1"]))
    check("closing: a new file is listed then", a.go("start", x, "files", "close=x.kr", "files").count("x.kr"), 1)
    os.remove(os.path.join(a.files, "x.kr"))
    check("closing: the program saves", (a.go("start", x, "quit", "quit"), a.get("x.kr")), (["quit 1", "quit 1"], "// edited\n"))
    os.remove(os.path.join(a.files, "x.kr"))
    r = a.go("start", x, "full", "quit", "status", "type=a", "quit", "close=x.kr", "quit", "quit")
    check("closing: the program asks twice", (r, a.get("x.kr")), (["quit 0", drop("x.kr"), "quit 0", "quit 0", "quit 1"], None))
    check("closing: a template's request to be saved ends with it", a.go("flag=2", "start", "flags"), ["flags 0"])
    check("closing: the tab that is never shown has an end", a.go("scratch"), ["scratch 1"])
    for i in range(12): a.put(f"t{i}.kr", "// t\n")
    r = a.go("start", *(f"open=t{i}.kr" for i in range(11)), "type=a b", SAVE, "open=t11.kr", "undo", "tabs")
    check("closing: no undo when a tab is used again", (len(r), ">t11.kr 5 0" in r), (12, True))
    a.reset()
    a.put("main.kr", "// mine\n"); a.put(os.path.join(a.dir, "f"), "// edited\n")
    r = a.go("start", x, "rename=w.kr", "tabs", "status")
    check("closing: a new file gets another name before it is written", (r, a.get("w.kr")), (["main.kr 8 0", ">w.kr 10 0", "SAVED ALL OPEN TABS"], "// edited\n"))
    os.chmod(os.path.join(a.files, "w.kr"), 0o444)
    if os.getuid() != 0:
        r = a.go("start", "open=w.kr", "type=a", SAVE, "status")
        check("closing: a read-only file is not replaced", (r, a.get("w.kr")), (["COULD NOT SAVE w.kr"], "// edited\n"))
    a.reset()


def deleting(a):
    a.put("main.kr", "// mine\n"); a.put("lib/x.kr", "// x\n")
    r = a.go("start", "open=lib/x.kr", "type=a", "del=lib/x.kr", "tabs", "files")
    check("deleting: the tab goes too", (r, a.get("lib/x.kr")), ([">main.kr 8 0", "main.kr"], None))
    r = a.go("start", "del=main.kr", "tabs", "files", SAVE, "quit")
    check("deleting: the only open file does not come back", (r, a.get("main.kr")), ([">new_1.kr 0 0", "quit 1"], None))
    a.put("main.kr", "// mine\n"); a.put("lib/x.kr", "// x\n")
    if os.getuid() != 0:
        r = a.go("start", "open=lib/x.kr", "type=a", f"chmod={0o500}={a.files}/lib", "del=lib/x.kr", "status", "tabs", f"chmod={0o700}={a.files}/lib")
        check("deleting: a file that cannot be deleted keeps its tab", (r, a.get("lib/x.kr")), (["COULD NOT DELETE lib/x.kr", "main.kr 8 0", ">lib/x.kr 6 1"], "// x\n"))
    a.reset()


def folders(a):
    """OPEN DIR and back."""
    a.put("main.kr", "// mine\n"); a.put("a.kr", "// a\n")
    f = a.put(os.path.join(a.dir, "f"), "// edited\n")
    other, csv = os.path.join(a.dir, "other"), a.put(os.path.join(a.dir, "csv", "data.csv"), "precious\n")
    a.put(other + "/main.kr", "// other\n")
    there = os.path.dirname(csv)
    back = "COULD NOT SAVE data.csv: THAT FILE EXISTS, RENAME THIS ONE THERE; THE FOLDER WAS NOT CHANGED"
    r = a.go("start", "open=a.kr", "new=data.csv", "dir=" + there, "status", "tabs", "type=b", SAVE, "status")
    check("folders: one that cannot take all tabs keeps none", (r, sorted(os.listdir(there)), open(csv).read(), a.get("data.csv")),
          ([back, "main.kr 8 0", "a.kr 5 0", ">data.csv 20 0", "SAVED ALL OPEN TABS"], ["data.csv"], "precious\n", "// KernRift module\n\nb"))
    os.remove(os.path.join(a.files, "data.csv"))
    if os.getuid() != 0:
        r = a.go("start", "new=data.csv", f"chmod={0o300}={a.files}", "dir=" + there, "type=b", SAVE, "status", f"chmod={0o700}={a.files}")
        check("folders: the way back works also when the old one cannot be listed", (r, open(csv).read(), a.get("data.csv")),
              (["SAVED ALL OPEN TABS"], "precious\n", "// KernRift module\n\nb"))
    r = a.go("start", f"tab=main.kr={f}", "full", "dir=" + other, "type=ab", "dir=" + other, "status", "tabs", "dir=" + other, "tabs")
    check("folders: what was typed since is not dropped unasked", r, ["COULD NOT SAVE main.kr. OPEN DIR AGAIN TO DROP IT", ">main.kr 12 1", ">main.kr 9 0"])
    r = a.go("start", "badlist", "dir=" + other, "status")
    check("folders: one that cannot be read to its end", r, ["CANNOT OPEN THE FOLDER " + other])
    long = os.path.join(a.dir, *["l" * 60] * 5)
    a.put(long + "/main.kr", "// long\n")
    if len(long) < 500:
        check("folders: one whose name is longer than the line", a.go("start", "enter=" + long, "files"), ["enter 0", *a.go("start", "files")])
    os.mkdir(os.path.join(a.files, "sub"))
    r = a.go("start", "open=sub", "status", "tabs")
    check("folders: a folder is not a file", (r[0][-3:], r[1:]), ("sub", [">main.kr 8 0"]))
    if os.path.isdir("/sys/kernel"):                                       # a folder that says it is 0 bytes long
        os.symlink("/sys/kernel", os.path.join(a.files, "sys"))
        check("folders: nor is an empty one", a.go("start", "open=sys", "status", "tabs"), ["COULD NOT OPEN sys", ">main.kr 8 0"])
        os.remove(os.path.join(a.files, "sys"))
    a.put("n" * 130 + ".kr", "")
    check("folders: a name that is too long is not listed", [n for n in a.go("start", "files") if n[0] == "n"], [])
    check("folders: a rename replaces nothing", (a.go("start", "mv=a.kr=main.kr"), a.get("main.kr")), (["mv 0"], "// mine\n"))
    a.reset()


def console(go, files, reset):
    """A click on a line of krc's output: the file is one tab, however krc names it."""
    reset()
    for n in ("main.kr", "lib.kr", "src/x.kr"):
        os.makedirs(os.path.dirname(os.path.join(files, n)), exist_ok=True)
        open(os.path.join(files, n), "w").write("// 1\n// 2\n// 3\n")
    for n in (files + "/main.kr", "main.kr", "./main.kr"):
        check(f"console: main.kr as {'the folder + ' if n[0] == '/' else ''}{os.path.basename(n)}", go("start", "open=lib.kr", f"line={n}:2:4: error: x", "where", "tabs"),
              ["line 2", ">main.kr 15 0", "lib.kr 15 0"])
    check("console: a file that is not open", go("start", f"line={files}/src/x.kr:3: error", "where", "tabs"), ["line 3", "main.kr 15 0", ">src/x.kr 15 0"])
    for n in ("/etc/passwd", "../x.kr", files + "/../x.kr", files + "x/main.kr", files + "src/x.kr", "none.kr", "note", "/main.kr"):
        check(f"console: {n[-12:]} is not a file of the project", go("start", f"line={n}:2: error", "where", "tabs", "status"), ["line 1", ">main.kr 15 0", *go("start", "status")])
    reset()


def linux_files(tmp):
    """src/main_linux.kr's files, with the real functions: what is on the disk when a save fails."""
    if sys.platform != "linux": return skip("the checks of the Linux program need Linux")
    for arch, machine in (("x86_64", "x86_64"), ("arm64", "aarch64")):
        own = os.uname().machine == machine
        if own or shutil.which("qemu-" + machine): linux_on(tmp, arch, [] if own else ["qemu-" + machine])
        else: skip(f"the checks of the Linux program for {arch} need qemu-{machine}")


def linux_on(tmp, arch, emu):
    exe, d = os.path.join(tmp, "lhost_" + arch), os.path.join(tmp, "lproj")
    build("linux_host.kr", arch, exe)
    files = d + "/p"

    def reset():
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(files)

    def go(*steps, at=files, cwd=None, umask=0o22):
        r = subprocess.run(["timeout", "60", *emu, exe, at, *steps], capture_output=True, cwd=cwd, umask=umask)
        t = r.stdout.decode(errors="replace").splitlines()
        return t if r.returncode == 0 else [r.returncode, *t]

    def get(n):
        p = os.path.join(files, n)
        return open(p).read() if os.path.exists(p) else None

    def put(p, text):
        p = os.path.join(files, p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(text)
        return p
    reset()
    old, new = "// old\n" * 1200, "// new\n" * 1100                      # both longer than the 4096 bytes that `full` allows
    f = put("../new", new)
    put("main.kr", old)
    put("b.kr", "// b\n")
    r = go("start", "open=b.kr", f"tab=main.kr={f}", "full", "close=main.kr", "status", "close=main.kr", "tabs")
    check("linux: a save that fails leaves the old file whole", (r, get("main.kr") == old, sorted(os.listdir(files))),
          (["COULD NOT SAVE main.kr. CLOSE AGAIN TO DROP IT", ">b.kr 5 0"], True, ["b.kr", "main.kr"]))
    r = go("start", f"tab=z.kr={f}", "full", SAVE, "status")
    check("linux: and no half new one", (r, sorted(os.listdir(files))), (["COULD NOT SAVE z.kr"], ["b.kr", "main.kr"]))
    os.makedirs(d + "/real")
    os.replace(files + "/main.kr", d + "/real/m")
    os.chmod(d + "/real/m", 0o751)
    os.symlink("../real/m", files + "/main.kr")
    go("start", f"tab=main.kr={f}", SAVE)
    check("linux: a link stays one, and the permissions stay", (os.path.islink(files + "/main.kr"), get("main.kr") == new, oct(os.stat(files + "/main.kr").st_mode & 0o7777),
          os.listdir(d + "/real"), sorted(os.listdir(files))), (True, True, "0o751", ["m"], ["b.kr", "main.kr"]))
    if os.getuid() != 0:
        node = os.stat(d + "/real/m").st_ino
        os.chmod(files, 0o500)
        r = go("start", "type=a", SAVE, "status")
        os.chmod(files, 0o700)
        check("linux: the new file is made beside the one the link points to", (r, get("main.kr") == "a" + new, os.stat(d + "/real/m").st_ino != node), (["SAVED ALL OPEN TABS"], True, True))
        put("main.kr", new)
        os.chmod(d + "/real/m", 0o444)
        r = go("start", "type=a", SAVE, "status")
        check("linux: a read-only file is not replaced", (r, get("main.kr") == new), (["COULD NOT SAVE main.kr"], True))
        os.chmod(d + "/real/m", 0o644)
        open(d + "/real/m", "w").write(old)
        os.chmod(d + "/real", 0o500)                                      # no file can be made beside it
        r = go("start", f"tab=main.kr={f}", "full", SAVE, "status")
        check("linux: written inside, the old text comes back", (r, get("main.kr") == old), (["COULD NOT SAVE main.kr"], True))
        r = go("start", f"tab=main.kr={f}", SAVE, "status")
        check("linux: written inside, shorter than before", (r, get("main.kr") == new), (["SAVED ALL OPEN TABS"], True))
        os.chmod(d + "/real", 0o700)
    inside(go, get, put, files, new, f, filters=arch == "x86_64" and not emu)
    # The APK export: what is given to krc
    fake = put("../krc", '#!/bin/sh\necho "$@"\n')
    os.chmod(fake, 0o755)
    put("e/main.kr", 'fn main() { u64 app_name = "Pro" }\n')
    put("e/util.kr", "// u\n")
    put("e/nat.kr", 'fn ANativeActivity_onCreate(u64 a) { u64 app_name = "Nat" }\n')
    e = files + "/e"
    for what, steps, n, app in (("the program, from another tab", ("open=util.kr",), "main.kr", "Pro"), ("the program, in no tab", ("open=util.kr", "close=main.kr"), "main.kr", "Pro"),
                                ("an app in the active tab", ("open=nat.kr",), "nat.kr", "Nat")):
        r = go("start", *steps, "krc=" + fake, "apk", "con", at=e)
        check(f"linux: export: {what}", (r[0], f"--apk-label={app} {e}/{n} -o {e}/{app}.apk" in r[-1]), ("run 2 busy 0", True))
    put("e/main.kr", "fn main() { }\n" + "// more\n" * 70000)
    check("linux: export: the program is too large for a tab", go("start", "open=util.kr", "krc=" + fake, "apk", "con", at=e), ["run 3 busy 0", "error: APK export: TOO LARGE (512 KIB IS THE MOST): main.kr"])
    shutil.rmtree(e)
    check("linux: DIR has no KYRBIS FOLDER", go("start", "home=4=1280", "at=60"), ["prompt 4"])
    put("new2", "precious")
    check("linux: a new file replaces none", (go("start", "mv=b.kr=new2", "new=new2", SAVE, "tabs")[0], get("new2"), get("b.kr")), ("mv 0", "precious", "// b\n"))
    os.mkdir(files + "/sub")
    r = go("start", "open=sub", "status", "tabs")
    check("linux: a folder is not a file", (r[0][-3:], r[1:]), ("sub", [f">main.kr {len(new)} 0"]))        # some say it is large
    for n in ("/sys/devices/system/cpu/online", "/sys/kernel/uevent_seqnum"):
        if os.path.exists(n):
            os.symlink(n, files + "/short.txt")
            check("linux: nor half a file", go("start", "open=short.txt", "status"), ["COULD NOT OPEN short.txt"])
            break
    other = d + "/other"
    put(other + "/data.csv", "precious\n")
    r = go("start", "new=data.csv", "dir=" + other, "status", "type=b", SAVE)
    check("linux: OPEN DIR and back", (r, open(other + "/data.csv").read(), os.listdir(other), get("data.csv")),
          (["COULD NOT SAVE data.csv: THAT FILE EXISTS, RENAME THIS ONE THERE; THE FOLDER WAS NOT CHANGED"], "precious\n", ["data.csv"], "// KernRift module\n\nb"))
    put("drop/data.csv", "")
    os.makedirs(other + "/had")
    r = go("start", "new=data.csv", "new=lib/in/x.kr", "new=had/y.kr", "dir=" + other, "status")
    check("linux: OPEN DIR leaves no folders of its own behind", (r[0][-34:], sorted(os.listdir(other)), os.listdir(other + "/had")), (" THERE; THE FOLDER WAS NOT CHANGED", ["data.csv", "had"], []))
    os.rmdir(other + "/had")
    shutil.rmtree(files + "/drop")
    check("linux: one that is no folder", go("start", "dir=" + other + "/data.csv", "status", "tabs")[:1], ["CANNOT OPEN THE FOLDER " + other + "/data.csv"])
    check("linux: nor does it stay half entered", go("start", "enter=" + other + "/data.csv", "files"), ["enter 0", *go("start", "files")])
    r = go("start", "del=b.kr", "files")
    check("linux: delete", ("b.kr" in r, os.path.exists(files + "/b.kr")), (False, False))
    if os.access("/dev/shm", os.W_OK):                        # which lists the newest file first
        with tempfile.TemporaryDirectory(dir="/dev/shm") as many:
            for n in ["main.kr"] + [f"f{i}.kr" for i in range(140)]: open(os.path.join(many, n), "w").write("// " + n)
            check("linux: main.kr opens first, among more files than are listed", go("start", "tabs", at=many), [">main.kr 10 0"])
    console(go, files, reset)
    open(files + "/main.kr", "w").write("// 1\n// 2\n")
    for at, cwd, n in ((".", files, "./main.kr"), ("./p", d, "./p/main.kr"), ("p", d, "./p/main.kr"), ("./p/", d, "./p//main.kr"), ("p", d, "p\\main.kr"), ("./", files, ".//main.kr"), (".//", files, "./main.kr"), (".//p", d, ".//p/main.kr")):
        check(f"console: folder {at}, {n}", go("start", f"line={n}:2:1: error", "where", "tabs", at=at, cwd=cwd), ["line 2", ">main.kr 10 0"])
    put("p/x.kr", "// in\n")
    put("x.kr", "// the top one\n")
    for n, want in (("p/x.kr", "x.kr 15 0"), ("p/p/x.kr", "p/x.kr 6 0")):
        check(f"console: folder p with its own p, {n}", go("start", f"line={n}:1: error", "tabs", at="p", cwd=d), ["main.kr 10 0", ">" + want])
    os.unlink(files + "/x.kr")
    check("console: a name from make, without the folder", go("start", "line=p/x.kr:1: error", "tabs", at="p", cwd=d), ["main.kr 10 0", ">p/x.kr 6 0"])
    put("big.txt", "x\n" * 300000)
    check("console: a file that cannot be opened moves nothing", go("start", "line=big.txt:2: error", "where", "status"), ["line 1", "TOO LARGE (512 KIB IS THE MOST): big.txt"])


ACL_DEFAULT = bytes.fromhex("02000000" "01000700ffffffff" "02000700feff0000" "04000500ffffffff" "10000700ffffffff" "20000500ffffffff")   # a folder's: user 65534 rwx


def inside(go, get, put, files, new, f, filters):
    """src/save_over.kr: when the old file is written itself, and what each failure leaves."""
    save = lambda *a, **k: go("start", "open=s.kr", "type=a", *a, SAVE, "status", **k)
    ok, bad = ["SAVED ALL OPEN TABS"], ["COULD NOT SAVE s.kr"]
    s, left = os.path.join(files, "s.kr"), lambda: [n for n in os.listdir(files) if "tmp" in n]

    def fresh(text="// s\n"):
        for n in left(): os.unlink(os.path.join(files, n))
        if os.path.lexists(s): os.unlink(s)
        put("s.kr", text)
        return os.stat(s).st_ino
    for umask, mode in ((0o77, "0o600"), (0o22, "0o644")):
        go("start", "new=lib/u.kr", SAVE, umask=umask)
        check(f"save: a new file with umask {umask:o}, its folder made", oct(os.stat(files + "/lib/u.kr").st_mode & 0o777), mode)
        shutil.rmtree(files + "/lib")
    node = fresh()
    check("save: a new file in its place, and nothing beside it", (save(), get("s.kr"), left(), os.stat(s).st_ino != node), (ok, "a// s\n", [], True))
    long = "n" * 250
    put("long", "// l\n"); os.rename(files + "/long", files + "/" + long); os.unlink(s); os.symlink(long, s)
    node = os.stat(s).st_ino
    check("save: a name as long as they get", (save(), get("s.kr"), left(), os.stat(s).st_ino != node), (ok, "a// l\n", [], True))
    os.unlink(files + "/" + long)
    fresh()
    check("save: the names for the new file are taken, and those files stay", (save("taken=2=" + s), get("s.kr"), len(left()), sorted({os.path.getsize(os.path.join(files, n)) for n in left()})), (ok, "a// s\n", 2, [0]))
    node = fresh()
    check("save: another one each time", (go("start", "open=s.kr", "type=a", SAVE, "taken=1=" + s, "type=b", SAVE, "status"), get("s.kr"), len(left())), (ok, "ab// s\n", 1))
    node = fresh()
    try: os.setxattr(s, "user.x", b"1")
    except OSError: print("not checked: files with attributes (this disk has none)")
    else: check("save: a file with attributes, as access lists are, keeps them", (save(), get("s.kr"), os.listxattr(s), os.stat(s).st_ino == node, left()), (ok, "a// s\n", ["user.x"], True, []))
    fresh()
    try:
        for i in range(30): os.setxattr(s, f"user.{i}." + "y" * 100, b"1")
    except OSError: pass
    n = len(os.listxattr(s))
    check("save: a file with very many attributes", (save(), len(os.listxattr(s)), left()), (ok, n, []))
    node = fresh()
    try: os.setxattr(files, "system.posix_acl_default", ACL_DEFAULT)
    except OSError: print("not checked: folders with an access list for new files (this disk has none)")
    else:
        os.chmod(s, 0o660)
        check("save: a file does not get the access list of its folder", (save(), get("s.kr"), os.listxattr(s), os.stat(s).st_ino == node, left()), (ok, "a// s\n", [], True, []))
        os.removexattr(files, "system.posix_acl_default")
    fresh()
    os.link(s, files + "/twin")
    check("save: both names of a file stay the same file", (save(), get("s.kr"), get("twin"), left()), (ok, "a// s\n", "a// s\n", []))
    os.unlink(files + "/twin")
    groups = [g for g in os.getgroups() if g != os.getgid()]
    fresh()
    if groups:
        os.chown(s, -1, groups[0])
        check("save: a file of another group keeps it", (save(), get("s.kr"), os.stat(s).st_gid, left()), (ok, "a// s\n", groups[0], []))
    if not filters: return                                     # system calls that fail: not under qemu
    fresh()
    fchmod, rename, fsync, close, ftruncate, read = (f"deny={n}" for n in (91, 82, 74, 3, 77, 0))
    for what, deny in (("permissions", fchmod), ("the rename", rename)):
        node = fresh()
        check(f"save: a disk without {what}", (save(deny), get("s.kr"), os.stat(s).st_ino == node, left()), (ok, "a// s\n", True, []))
    for what, deny in (("fsync", fsync), ("close", close)):
        fresh()
        check(f"save: {what} fails", (save(deny), get("s.kr"), left()), (bad, "// s\n", []))
        check(f"save: {what} fails, for a new file", (go("start", deny, "new=n.kr", "status"), get("n.kr")), (["COULD NOT SAVE n.kr"], None))
    fresh("// old\n" * 100)
    r = go("start", f"tab=s.kr={f}", "full", rename, SAVE, "status")
    check("save: no room beside it", (r, get("s.kr") == "// old\n" * 100), (bad, True))
    os.link(s, files + "/twin")
    r = go("start", f"tab=s.kr={f}", "full", SAVE, "status")
    check("save: no room inside it, the old text comes back and no more", (r, get("s.kr") == "// old\n" * 100), (bad, True))
    check("save: it cannot be read first", (save(read), get("s.kr") == "// old\n" * 100), (bad, True))
    damaged = "COULD NOT SAVE s.kr: THE FILE IS DAMAGED, ONLY THIS TAB HAS THE TEXT"
    for what, deny in (("fsync", fsync), ("ftruncate", ftruncate), ("close", close)):
        check(f"save: {what} fails twice, inside", save(deny), [damaged])
    open(s, "w").write("// old\n" * 100)
    check("save: the old text cannot be put back", go("start", f"tab=s.kr={f}", "full", "deny=1=700", SAVE, "status"), [damaged])
    open(s, "w").write("// old\n" * 100)
    put("../short", "// short\n")
    check("save: shorter, and then fsync fails: all of the old text is put back", (go("start", "tab=s.kr=" + files + "/../short", fsync, SAVE, "status"), get("s.kr") == "// old\n" * 100), ([damaged], True))
    r = go("start", f"tab=s.kr={f}", ftruncate, "quit", "status", "quit")
    check("save: a damaged file, and closing", r, ["quit 0", damaged + ". CLOSE AGAIN TO DROP IT", "quit 1"])
    if os.getuid() != 0:                                                  # the message about a damaged file must not get lost
        put("ro.kr", "// ro\n"); os.chmod(files + "/ro.kr", 0o400)
        for a, b in (("ro.kr", "s.kr"), ("s.kr", "ro.kr")):
            r = go("start", f"tab={a}={f}", f"tab={b}={f}", ftruncate, "quit", "status", "quit")
            check(f"save: a damaged file and a read-only one, {a} first", r, ["quit 0", damaged + ". CLOSE AGAIN TO DROP IT", "quit 1"])
        r = go("start", f"tab=s.kr={f}", ftruncate, SAVE, "chmod=256=" + s, SAVE, "status", "chmod=384=" + s, "close=s.kr", "status")
        check("save: a damaged file that is then read-only is still damaged", r, [damaged, damaged + ". CLOSE AGAIN TO DROP IT"])
        r = go("start", f"tab=s.kr={f}", ftruncate, SAVE, "type=b", "chmod=256=" + s, SAVE, "status")
        check("save: nor does typing make it whole", r, [damaged])
        os.chmod(s, 0o600)
        os.chmod(files + "/ro.kr", 0o600); os.unlink(files + "/ro.kr")
    r = go("start", f"tab=s.kr={f}", "bad=0", "status", SAVE, "status", "type=b", "chmod=256=" + s, SAVE, "status", "chmod=384=" + s) if os.getuid() != 0 else None
    check("save: a file that was damaged and then saved is whole", r, None if r is None else [damaged] + ok + bad)
    for what, step in (("opened again", "open=s.kr"), ("in a tab that had another one", "reuse=s.kr")):
        r = go("start", "open=s.kr", "bad=1", step, "isbad")
        check(f"save: a file {what} is whole", r, ["bad 0"])
    greek = "\u03a9" * 40 + "a.kr"
    put(greek, "// g\n"); os.link(files + "/" + greek, files + "/twin2")
    r = go("start", f"tab={greek}={f}", ftruncate, SAVE, "status")
    check("save: a long name is not cut inside a letter", r, ["COULD NOT SAVE ..." + greek[-31:] + ": THE FILE IS DAMAGED, ONLY THIS TAB HAS THE TEXT"])
    os.unlink(files + "/twin2"); os.unlink(files + "/" + greek)
    long = "d" * 60 + "/" + "e" * 40 + ".kr"
    put(long, "// l\n"); os.link(files + "/" + long, files + "/twin2")
    r = go("start", f"tab={long}={f}", ftruncate, "quit", "status")
    check("save: a long name does not cut the message off", r, ["quit 0", "COULD NOT SAVE ..." + long[-59:] + ": THE FILE IS DAMAGED, ONLY THIS TAB HAS THE TEXT. CLOSE AGAIN TO DROP IT"])
    shutil.rmtree(files + "/" + "d" * 60); os.unlink(files + "/twin2")
    for n in ("twin", "s.kr"): os.unlink(os.path.join(files, n))


# What cannot be run here: these lines were read and tried once, and must not change unnoticed.
PINNED = [
    ("main_win.kr", "    i64 atab = ide_apk_tab()\n    if atab < 0 { return }\n"),
    ("apk_job.kr", "if g_job_src != 0 { free(g_job_src); g_job_src = 0 }"),
    ("apk_job.kr", "if g_job_src == 0 || g_job_len != sz { return 0 }"),
    ("main_linux.kr", "ic_strcat(src_path, p, ide_entry_name(), 500)"),
    ("main_macos.kr", "p = ic_strcat(cmd, p, ide_entry_name(), 460)"),
    ("main_win.kr", "p = ic_strcat(cmd, p, ide_entry_name(), 460)"),
    ("ide_core.kr", "sp = ic_strcat(sbar, sp, ide_entry_name(), 190)"),
    ("main_ide_apk.kr", "if proj_path(dst, g_int_dir, apath) == 0 { return }"),
    ("main_ide_apk.kr", 'if amgr == 0 || proj_path(sdir, g_int_dir, "std") == 0 { return }'),
    ("main_win.kr", "if (w64_c1(p_GetFileAttributesA, path) & 0xFFFFFFFF) != 0xFFFFFFFF { return 1 }"),
    ("win_files.kr", "if (how & 2) != 0 && (attr & 1) != 0 { return 0 - 1 }"),
    ("win_files.kr", 'return wf_bool("FlushFileBuffers", fd, 0, 0, 0, 0)'),
    ("win_files.kr", "a[0] = real; a[1] = tmp; a[2] = was; a[3] = 0;"),
    ("win_files.kr", "u64 how = 3 "),
    ("win_files.kr", "return wf_handle(path, access, 1, how)"),
    ("win_files.kr", "store32(was + n, 0x646C6F2E) "),
    ("main_linux.kr", "if n == 0 - 34 { return 0 }"),
    ("main_macos.kr", "if acl == 0 { acl = acl_get_file(tmp, 0x100) }"),
    ("main_macos.kr", "u64 pool = call_ptr(p_pool_push)"),
    ("main_macos.kr", "if scr[2] >= 480 && scr[2] < win_w { win_w = scr[2] }"),
    ("win_files.kr", "if (flags & 0x40) != 0 { how = 2; if (flags & 0x80) != 0 { how = 1 } }"),
    ("win_files.kr", "if r != 0 || n >= 1000 || (wf_attr(path) & 0x400) != 0 { return 0 }"),
    ("win_files.kr", "!= 0 { lx_unlink(was); return 0 }"),
    ("main_macos.kr", "copyfile(real, tmp, 0, 4) < 0 { return 0 }"),
    ("main_macos.kr", "if acl != 0 { acl_free(acl); return 0 }"),
    ("main_macos.kr", "call_ptr(p_pool_pop, pool)"),
    ("win_files.kr", 'if wf_attr(real) != 0xFFFFFFFF { return 0 - 1 }\n    if wf_bool("MoveFileA", was, real, 0, 0, 0) == 0 { return 0 - 1 }\n    if wf_bool("MoveFileA", tmp, real, 0, 0, 0) == 0 { return 0 }\n    return 0 - 2'),
    ("win_files.kr", "store64(out4 + 8, load32(info + 40))"),
    ("save_over.kr", "if r == 0 - 2 { return 3 }"),
    ("win32_platform.kr", "if msg == 0x0011 { return ide_quit() }"),
    ("main_win.kr", "if et == 4 { if ide_quit() != 0 { win_x11_close(xw); return 0 } }"),
    ("main_linux.kr", "if et == 4 { if ide_quit() != 0 { kr_x11_close(xw); return 0 } }"),
    ("main_linux.kr", "if (act & 128)  != 0 { ide_project_change(g_req_dir_path); lx_refresh_git() }"),
    ("main_macos.kr", "if access(p2, 0) == 0 { return 0 }"),
    ("main_macos.kr", "if ide_quit() != 0 { break }"),
    ("main_macos.kr", "fn mac_should_terminate(u64 self, u64 sel, u64 sender) -> u64 { return ide_quit() }"),
    ("main_macos.kr", 'mac_sel("applicationShouldTerminate:"), fn_addr("mac_should_terminate"), "Q@:@")'),
    ("main_macos.kr", "(win, sel_vis) & 0xFF) == 0".replace("(win", "(p_objc_msgSend, win") + " && (call_ptr(p_objc_msgSend, win, sel_mini) & 0xFF) == 0 && (call_ptr(p_objc_msgSend, app, sel_hide) & 0xFF) == 0 {"),
    ("main_macos.kr", 'mac_sel("setStyleMask:"), 15)'),
    ("main_macos.kr", "ide_core_pointer(0, load64(mxy + 0), load64(mxy + 8)) }\n                call_ptr(p_objc_msgSend, app, sel_send, ev)"),
    ("main_macos.kr", "win_w = rect[2]; win_h = rect[3]"),
    ("main_macos.kr", "if (flags & 0x80) != 0 { fl = fl | 0x800 }"),
    ("main_macos.kr", "extern fn open(u64 path, u64 flags, u64 mode) -> i32\n"),
    ("main_macos.kr", "fchmod(fd, mode & (0xFFF - (mask & 0xFFF)))"),
    ("main_macos.kr", 'win, mac_sel("setReleasedWhenClosed:"), 0)'),
    ("main_ide_apk.kr", 'store64(cbs + 24, fn_addr("on_pause"))'),
    ("main_ide_apk.kr", "if pausing != 0 { if ide_unsaved() != 0 { act = act | 2 } }"),
    ("main_ide_apk.kr", "if pausing != 0 { g_pausing = 0 }"),
    ("main_ide_apk.kr", "if g_iq_cur == q { AInputQueue_detachLooper(q); g_iq_cur = 0 }"),
    ("main_ide_apk.kr", "if g_iq_cur != 0 { AInputQueue_detachLooper(g_iq_cur) }"),
    # What the host checks cannot run: the copy before Android 10 is apk_export_file, which they do run; and MediaStore's name
    ("main_ide_apk.kr", 'mkdir("/sdcard/Download/Kyrbis", 0x1ED)\n        ok = apk_export_file("/sdcard/Download/Kyrbis", disp_name, fbuf, got, out_name, out_cap)\n    }\n    free(fbuf)\n    return ok'),
    ("main_ide_apk.kr", "if ok == 1 { apk_ms_display_name(env, cr, out_uri, out_name, out_cap) }\n                                    if ok == 0 {"),
    ("main_ide_apk.kr", "u64 fn_call_boo_a  = load64(t + 39 * 8)"),
    ("main_ide_apk.kr", "u64 fn_get_ulen    = load64(t + 168 * 8)"),
    ("main_ide_apk.kr", "u64 fn_get_utf     = load64(t + 169 * 8)"),
    ("main_ide_apk.kr", "u64 fn_rel_utf     = load64(t + 170 * 8)"),
    ("main_ide_apk.kr", 'call_ptr(fn_get_mid, env, cr_c, "query", "(Landroid/net/Uri;[Ljava/lang/String;Ljava/lang/String;[Ljava/lang/String;Ljava/lang/String;)Landroid/database/Cursor;")'),
    ("main_ide_apk.kr", "store64(args + 0, uri); store64(args + 8, 0); store64(args + 16, 0); store64(args + 24, 0); store64(args + 32, 0)\n    u64 cur = call_ptr(fn_call_obj_a, env, cr, m_query, args)"),
    ("main_ide_apk.kr", 'call_ptr(fn_get_mid, env, cur_c, "getColumnIndex", "(Ljava/lang/String;)I")'),
    ("main_ide_apk.kr", 'store64(args + 0, call_ptr(fn_new_str, env, "_display_name"))\n        if apk_jni_threw(env) == 0 && load64(args) != 0 {'),
    ("main_ide_apk.kr", "col = call_ptr(fn_call_int_a, env, cur, m_col, args) & 0xFFFFFFFF"),
    ("main_ide_apk.kr", "if col < 0x80000000 {\n        u64 first = call_ptr(fn_call_boo_a, env, cur, m_first, 0) & 0xFF"),
    ("main_ide_apk.kr", 'call_ptr(fn_get_mid, env, cur_c, "moveToFirst", "()Z")'),
    ("main_ide_apk.kr", 'call_ptr(fn_get_mid, env, cur_c, "getString", "(I)Ljava/lang/String;")'),
    ("main_ide_apk.kr", "if n < out_cap && cl < out_cap { ic_memcpy(out_name, chars, cl); store8(out_name + cl, 0) }"),
    ("main_ide_apk.kr", "if chars != 0 { call_ptr(fn_rel_utf, env, js, chars); apk_jni_threw(env) }"),
    ("main_ide_apk.kr", 'call_ptr(fn_get_mid, env, cur_c, "close", "()V")'),
    ("main_ide_apk.kr", "if m_close != 0 { call_ptr(fn_call_voi_a, env, cur, m_close, 0); apk_jni_threw(env) }\n}"),
    ("main_ide_apk.kr", "if m_del != 0 { call_ptr(fn_call_int_a, env, cr, m_del, args) }"),
    ("main_ide_apk.kr", "if g_activity == a { g_activity = 0 }"),
    ("main_ide_apk.kr", "if secret != 0 {"),
    ("apk_job.kr", "if load32(__errno()) != 2 || g_job_wrap == 0 { return 6 }"),
    ("main_ide_apk.kr", "g_sdk = load32(activity + 48)"),
    ("apk_job.kr", "fn job_give(u64 kind) { a64_dsb_ish(); g_job = kind }"),
]


def shells(tmp):
    """What the Android, Windows and macOS shells do with a project at the start, and what the render thread may touch."""
    for name, entry in (("main_ide_apk.kr", "ANativeActivity_onCreate"), ("main_win.kr", "main"), ("main_macos.kr", "main"), ("main_linux.kr", "main")):
        text = open(os.path.join(ROOT, "src", name)).read()
        text = re.sub(r"//.*", "", text)
        body = text[re.search(rf"^fn {entry}\(", text, re.M).start():]
        saves = [l.strip() for l in body.splitlines()[1:] if re.search(r"save|ide_project_show|ide_host_open|file_write|rename|unlink|Delete", l)
                 and not re.match(r"\s*(if \(act & \d+\)|(ide_host_open|unlink)\(|if g_cfg_dirty)", l)]
        check(f"shells: {name}: the start opens the project, and saves nothing", (saves, *(t.replace("apk_project_start(load64(activity + 40))", "ide_project_start()").count("ide_project_start()") for t in (body, text)),
              text.count("ide_save_tabs()")), ([], 1, 1, 0 if name == "main_ide_apk.kr" else 1))
    for name, make in (("main_win.kr", 'w64_c2(p_CreateDirA, "workspace", 0)'), ("main_macos.kr", "mkdir(g_mac_proj_dir, 0x1ED)"), ("main_linux.kr", "lx_mkdir(g_proj_dir, 0x1ED)")):
        check(f"shells: {name}: the folder is made first", re.search(re.escape(make) + r"[^}]*ide_project_start\(\)",
              open(os.path.join(ROOT, "src", name)).read()) is not None, True)
        for act, call in ((2, "save_all_tabs()"), (16, "ide_host_scan()"), (8, "ide_open_requested()"), (64, "ide_delete_requested()")):
            n = {"main_win.kr": "win_", "main_macos.kr": "mac_", "main_linux.kr": "lx_"}[name]
            check(f"shells: {name}: {call} is wired", len(re.findall(rf"if \(act & {act}\)\s+!= 0 \{{\s*{re.escape(n + call if act == 2 else call)}", open(os.path.join(ROOT, "src", name)).read())), 1)
    for name, line in PINNED:
        check(f"shells: {name}: {line[:60]}", re.sub(r"//.*", "", open(os.path.join(ROOT, "src", name)).read()).count(line), 1)
    copy = re.sub(r"//.*", "", open(os.path.join(ROOT, "src/apk_job.kr")).read()).split("fn apk_export_file(")[1].split("\n}\n")[0]
    check("shells: the copy to Downloads renames only to a name that it made, empty, itself, and leaves a file that is not empty",
          ([f for f in os.listdir(os.path.join(ROOT, "src")) if "rename(tmp, dst)" in open(os.path.join(ROOT, "src", f)).read()], re.findall(r"\brename\([^)]*\)", copy),
           re.search(r"i64 cfd = open\(cand, 0x800C1, 0x1A4\)\s+if cfd >= 0 \{\s+u8\[256\] st\s+if fstat\(cfd, st\) != 0 \|\| load64\(st \+ 48\) != 0 \{\s+close\(cfd\)\s+n = n \+ 1\s+continue\s+\}\s+rc = 0\s+if close\(cfd\) == 0 && rename\(tmp, cand\) == 0", copy) is not None),
          ([], ["rename(tmp, cand)"], True))
    # A file that appears after the folder was listed: a fresh file is made in a way that fails then
    save = open(os.path.join(ROOT, "src/project.kr")).read().split("fn ide_host_save(")[1].split("\n}\n")[0]
    check("shells: project.kr: a fresh file never replaces one", re.search(r"if fresh != 0 \{[^}]*0x800C1", save) is not None, True)
    for name in ("main_win.kr", "main_macos.kr", "main_linux.kr"):
        save = open(os.path.join(ROOT, "src", name)).read().split("fn ide_host_save(")[1].split("\n}\n")[0]
        check(f"shells: {name}: a fresh file never replaces one", re.search(r"if fresh == 0 && \w+_exists\(path\) != 0 \{ return save_over\(path, buf, len\) \}\n    return save_new\(path, buf, len\)$", save) is not None, True)
    text = re.sub(r"//.*", "", open(os.path.join(ROOT, "src/main_ide_apk.kr")).read())
    loop = text[text.index("fn apk_render_thread("):]
    check("shells: the render thread does what the editor asked for", (loop.count("apk_actions(act)"), loop.index("u64 act = g_act_flags") < loop.find("apk_actions(act)")), (1, True))
    start = text[text.index("fn ANativeActivity_onCreate("):]
    order = [start.find(t) for t in ("g_run_busy = 1", "g_job = JOB_START", "g_threads_started = 1", "pthread_create(")]
    check("shells: the first job is there before the threads, so that nothing comes between", (min(order) > 0, order == sorted(order)), (True, True))
    sets = [m for f in sorted(os.listdir(os.path.join(ROOT, "src"))) if f.endswith(".kr") for l in re.sub(r"//.*", "", open(os.path.join(ROOT, "src", f)).read()).splitlines()
            if not l.startswith("static") for m in re.findall(r"\bg_sdk\s*=(?!=)\s*(.*\S)", l)]
    check("shells: Android's version comes from the activity, before the first job", (sets, order[1] > start.find("g_sdk = load32(activity + 48)") > 0), (["load32(activity + 48)"], True))
    held, fn, bad = 0, "", []
    for l in text.splitlines():
        m = re.match(r"fn (\w+)\(", l)
        if m: held, fn = 0, m[1]
        touched = re.search(r"\bg_(win|iq|iq_cur|activity)\b", l) and not l.startswith("static")
        on, off = l.count("pthread_mutex_lock(g_ui_lock)"), l.count("pthread_mutex_unlock(g_ui_lock)")
        if touched and not held and not on and fn != "apk_poll_input": bad.append(f"{fn}: {l.strip()}")
        if "continue" not in l: held += on - off
    poll = [i for i, l in enumerate(text.splitlines()) if "apk_poll_input()" in l and not l.startswith("fn")]
    lines = text.splitlines()
    check("shells: the window, the queue and the activity only under the lock", bad, [])
    check("shells: the input is read under it too", (len(poll), "pthread_mutex_unlock(g_ui_lock)" in lines[poll[0] + 1]), (1, True))

    # The Linux program itself: it opens the project before it looks for a display, and here there is none
    arch = {"x86_64": "x86_64", "aarch64": "arm64"}.get(os.uname().machine)
    if arch is None or sys.platform != "linux":
        skip("the start of the Linux program needs Linux on x86_64 or arm64")
        return
    exe, work = os.path.join(tmp, "kyrbis"), os.path.join(tmp, "work")
    krc("--arch=" + arch, "--target=linux", os.path.join(ROOT, "src/main_linux.kr"), "-o", exe)
    env = {"DISPLAY": ":59999", "HOME": tmp, "PATH": os.environ["PATH"]}
    run = lambda *a: subprocess.run(["timeout", "20", exe, *a], capture_output=True, cwd=work, env=env).returncode
    os.makedirs(work)
    check("linux: a new folder gets the example", (run(), sorted(os.listdir(work + "/workspace"))), (1, ["apk_wrapper.kr", "main.kr", "math_utils.kr"]))
    open(work + "/workspace/main.kr", "w").write("// mine\n")
    os.remove(work + "/workspace/math_utils.kr")
    check("linux: a project is not changed", (run(), open(work + "/workspace/main.kr").read(), sorted(os.listdir(work + "/workspace"))), (1, "// mine\n", ["apk_wrapper.kr", "main.kr"]))
    os.makedirs(work + "/p")
    open(work + "/p/main.kr", "w").write("// p\n")
    if os.getuid() != 0:
        os.chmod(work + "/p", 0o300)
        rc = run("p")
        os.chmod(work + "/p", 0o700)
        check("linux: nor one that cannot be listed", (rc, open(work + "/p/main.kr").read(), os.listdir(work + "/p")), (1, "// p\n", ["main.kr"]))
    check("linux: a folder whose name is cut short", (run("q" * 250), os.path.exists(work + "/" + "q" * 250), [n for n in os.listdir(work) if n[0] == "q"]), (1, False, []))


def manifest(apk):
    """The strings of a binary AndroidManifest.xml."""
    x = zipfile.ZipFile(apk).read("AndroidManifest.xml")
    count, _, _, start, _ = struct.unpack_from("<IIIII", x, 16)
    out = []
    for o in struct.unpack_from(f"<{count}I", x, 36):
        n, = struct.unpack_from("<H", x, 8 + start + o)
        out.append(x[10 + start + o:10 + start + o + 2 * n].decode("utf-16-le"))
    return out


NOTICE = "This is your first APK here, so Kyrbis made a NEW signing key:"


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
    main, other = a.get("main.kr"), prog("fn main() { println(2) }\n")
    a.put("main.kr", "fn main() { println(1) }\n" + "// more\n" * 70000)
    r = a.go("start", "new=util.kr", "close=new_1.kr", "entry", RUN, "do", "con", f"tab=other.kr={other}", "open=util.kr", "entry", RUN, "do", "con", "open=other.kr", "entry", RUN, "do", "con")
    check("run: the program that the status bar names, also when it is in no tab", r, ["main.kr", "job 1 busy 0", "1"] * 2 + ["other.kr", "job 1 busy 0", "2"])
    for n in ("util.kr", "other.kr"): os.remove(os.path.join(a.files, n))
    a.put("main.kr", main)
    check("run: the program is built outside what Android backs up", ([n for n in os.listdir(a.files) if n.endswith(".elf")], os.listdir(a.nb + "/out"), os.stat(a.nb + "/out").st_mode & 0o777),
          ([], ["ide_out.elf"], 0o700))
    check("run: make", a.go("start", MAKE, "status"), ["THERE IS NO MAKE ON ANDROID"])
    r = a.go("start", RUN, "do", "state", elf=prog("not an ELF file" * 10))
    check("run: krc does not start", r[1], "run 3 exit 126")
    check("run: no krc", a.go("start", RUN, "con", "state", elf=prog("x")), ["error: bundled krc_arm64.elf asset not loaded", "run 3 exit 1"])

    cli = 'import "math_utils.kr"\nfn main() -> u64 { u64 app_name = "Καφές 2"; println(sum_squares(3)); return 0 }\n'
    r = a.go("start", f"tab=main.kr={prog(cli)}", APK, "do", "state", "con", "key")
    out = os.listdir(a.out)
    check("export: built, and the first key is announced", (r[:3], NOTICE in r, len(out)), (["job 2 busy 0", "run 2 exit 0", "SIGNED ANDROID APK BUILT ON DEVICE!"], True, 1))
    check("export: the file's name", out, ["2" + fnv("Καφές 2".encode()) + ".apk"])
    key = os.path.join(a.nb, "apk-signing.key")
    fp = subprocess.run([KRC, "--apk-key-info=" + key], capture_output=True, text=True).stdout.strip()
    check("export: the panel knows the new key, and the console has its fingerprint", (r[-2:], fp in r[:-1]), (["key 2 found 2", fp], True))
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
    again = out[0][:-4] + " (1).apk" if out else None
    check("export: the same key again, without the announcement; the first APK stays, this one is numbered",
          (r[1], NOTICE in r, open(key).read(), sorted(os.listdir(a.out)), [l for l in r if l.startswith("Saved to:")]), ("run 2 exit 0", False, before, sorted([*out, again]), [SAVED + str(again)]))
    r = a.go("start", "noexport", APK, "do", "state", "con")
    check("export: cannot be copied to Downloads", (r[1], r[2][:25]), ("run 3 exit 1", "error: the APK was built,"))
    check("export: nothing but the project is in its folder", (sorted(os.listdir(a.files)), sorted(os.listdir(a.nb + "/out"))),
          (["_kyrbis_apk_entry.kr", "apk_wrapper.kr", "main.kr", "math_utils.kr", "primes.kr"], [*out, "ide_out.elf"]))
    r = a.go("start", "tpl=3", APK, "do", "state")
    native = [n for n in os.listdir(a.out) if n not in (*out, again)]
    check("export: a NativeActivity is exported without the wrapper", (r[1], native, a.get("_kyrbis_apk_entry.kr") is not None), ("run 2 exit 0", ["MyApp.apk"], True))
    # main.kr in no tab, and another tab with a main
    app2 = lambda n: f'fn main() -> u64 {{ u64 app_name = "{n}"; return 0 }}\n'
    other = os.path.join(a.dir, "prog2"); a.put(other, app2("Second"))
    a.put("main.kr", app2("First") + "// more\n" * 70000)
    before2 = set(os.listdir(a.out))
    r = a.go("start", f"tab=other.kr={other}", "new=util.kr", "entry", APK, "do", "state")
    made = set(os.listdir(a.out)) - before2
    check("export: the program that the status bar names, also when it is in no tab", (r, made), (["main.kr", "job 2 busy 0", "run 2 exit 0"], {"First.apk"}))
    r = a.go("start", f"tab=other.kr={other}", "entry", APK, "do", "state")
    made = set(os.listdir(a.out)) - before2
    check("export: the active tab's own", (r, made), (["other.kr", "job 2 busy 0", "run 2 exit 0"], {"First.apk", "Second.apk"}))
    r = a.go("start", "open=apk_wrapper.kr", "entry", APK, "do", "state")
    made = set(os.listdir(a.out)) - before2
    check("export: from the wrapper's tab too", (r, made), (["main.kr", "job 2 busy 0", "run 2 exit 0"], {"First.apk", "Second.apk", "First (1).apk"}))
    if os.getuid() != 0:
        os.chmod(os.path.join(a.files, "main.kr"), 0)
        r = a.go("start", "open=util.kr", "entry", APK, "con", "state", "do")
        check("export: main.kr cannot be read", r, ["main.kr", "error: APK export: cannot read main.kr", "run 3 exit 1", "job 0 busy 0"])
        os.chmod(os.path.join(a.files, "main.kr"), 0o644)
    # main.kr as an app by itself, in no tab and in another tab than the active one
    nat = 'fn f() { u64 app_name = "Native" }\n@export\nfn ANativeActivity_onCreate(u64 a, u64 b, u64 c) { }\n'
    for what, text, steps in (("in no tab", nat + "// more\n" * 70000, ()), ("in another tab", nat, ("open=main.kr", "open=util.kr"))):
        a.put("main.kr", text)
        r = a.go("start", "open=util.kr", *steps, "entry", APK, "do", "state")
        check(f"export: main.kr is an app by itself, {what}", (r, os.path.exists(os.path.join(a.out, "Native.apk"))), (["main.kr", "job 2 busy 0", "run 2 exit 0"], True))
        if os.path.exists(os.path.join(a.out, "Native.apk")): os.remove(os.path.join(a.out, "Native.apk"))
    a.put("main.kr", cli)
    os.truncate(os.path.join(a.files, "main.kr"), 16777217)
    check("export: main.kr is too large", a.go("start", "open=util.kr", APK, "con", "do"), ["error: APK export: cannot read main.kr", "job 0 busy 0"])
    for n in ("util.kr", "other.kr"): os.remove(os.path.join(a.files, n))
    for n in ("First.apk", "Second.apk", "First (1).apk"): os.remove(os.path.join(a.out, n))
    a.put("main.kr", cli)
    for what, text, msg in (("no main", "fn x() { }\n", "has no `fn main()`"), ("parameters", "fn main(u64 a) { }\n", "takes parameters")):
        r = a.go("start", f"tab=main.kr={prog(text)}", APK, "do", "state", "con")
        check(f"export: {what}", (r[1], msg in r[2]), ("run 3 exit 1", True))
    a.put("main.kr", cli)
    tpl = a.get("apk_wrapper.kr")
    if os.getuid() != 0:
        os.chmod(key, 0)
        r = a.go("start", APK, "do", "state", "con")
        check("export: a key that cannot be read is not replaced", (r[1], "cannot be read" in r[2], a.keys()), ("run 3 exit 1", True, ["no_backup/apk-signing.key"]))
        os.chmod(key, 0o600)
    check("export: the key is as it was", open(key).read(), before)
    os.remove(os.path.join(a.files, "apk_wrapper.kr"))
    done = set(os.listdir(a.out))
    r = a.go("start", APK, "do", "state")
    again = out[0][:-4] + " (2).apk" if out else None
    check("export: no wrapper file: the one that comes with Kyrbis", (r[1], a.get("apk_wrapper.kr"), os.path.exists(os.path.join(a.out, str(again))) and b"ANativeActivity_onCreate" in zipfile.ZipFile(
        os.path.join(a.out, again)).read("lib/arm64-v8a/libmain.so"), set(os.listdir(a.out)) - done), ("run 2 exit 0", None, True, {again}))
    for what, text, msg in (("an import", 'import "x.kr"\n' + tpl, "apk_wrapper.kr has an import"), ("too much", tpl + "//" + "x" * 524288, "cannot read apk_wrapper.kr")):
        a.put("apk_wrapper.kr", text)
        r = a.go("start", APK, "do", "con")
        check(f"export: a wrapper file with {what}", msg in r[1], True)
    a.reset()


FULL = "error: the APK was built, but Downloads/Kyrbis already has 100 files named MyApp...; delete some and export again"
SAVED = "Saved to: Downloads/Kyrbis/"


def export_names(a):
    """Downloads/Kyrbis before Android 10 (KY-3): an export never replaces a file there, and the console names the file that
    it made (KY-2). app_host's export runs the real apk_export_file, into <app data>/out."""
    tmp = os.path.dirname(a.dir)
    prog = lambda n: a.put(os.path.join(tmp, "prog.kr"), f'fn main() -> u64 {{ u64 app_name = "MyApp"; return {n} }}\n')
    prog(1)
    built = lambda b=a: open(os.path.join(b.nb, "out", "MyApp.apk"), "rb").read()
    files = lambda b=a: {n: open(os.path.join(b.out, n), "rb").read() for n in os.listdir(b.out)}
    saved = lambda r: [l for l in r if l.startswith("Saved to:")]

    def setup(b, there):
        """A key in use and copied, the project made, and these files in Downloads/Kyrbis"""
        place(b, {OLD: KEY1, MARK: ""})
        b.go("start")
        for n, data in there.items(): open(os.path.join(b.out, n), "wb").write(data)

    def export(b, n, *s, after=()):
        return b.go("sdk=27", "start", f"tab=main.kr={os.path.join(tmp, 'prog.kr') if n is None else prog(n)}", *s, APK, "do", "state", "con", *after)

    setup(a, {})
    r = export(a, 1, "log")
    first = built()
    check("names: the first export", ([l for l in r if l[:1] != "@"][:2], saved(r), files()), (["job 2 busy 0", "run 2 exit 0"], [SAVED + "MyApp.apk"], {"MyApp.apk": first}))
    check("names: what is done in Downloads/Kyrbis, in this order", [l for l in r if l.startswith("@") and l[l.find(" ") + 1:].startswith("out/")],
          ["@open out/MyApp.apk.kyrbis-tmp", "@write out/MyApp.apk.kyrbis-tmp", "@fsync out/MyApp.apk.kyrbis-tmp", "@open out/MyApp.apk", "@rename out/MyApp.apk.kyrbis-tmp out/MyApp.apk"])
    r = export(a, 2)
    check("names: the same name again: a numbered copy, the first one is kept, and the console names the copy",
          (r[1], saved(r), files(), first != built()), ("run 2 exit 0", [SAVED + "MyApp (1).apk"], {"MyApp.apk": first, "MyApp (1).apk": built()}, True))
    r = export(a, 3)
    check("names: and the next number", (r[1], saved(r), sorted(files())), ("run 2 exit 0", [SAVED + "MyApp (2).apk"], ["MyApp (1).apk", "MyApp (2).apk", "MyApp.apk"]))

    setup(a, {"MyApp.apk": b"mine"})
    r = export(a, 1)
    check("names: a file of the user's with that name stays as it is", (r[1], saved(r), files()),
          ("run 2 exit 0", [SAVED + "MyApp (1).apk"], {"MyApp.apk": b"mine", "MyApp (1).apk": built()}))
    there = {"MyApp.apk": b"0", "MyApp (1).apk": b"1", "MyApp (3).apk": b"3", "MyApp (2)": b"x", "MyApp (2).apk.kyrbis-tmp": b"t"}
    setup(a, there)
    r = export(a, 1)
    check("names: the first free number", (r[1], saved(r), files()), ("run 2 exit 0", [SAVED + "MyApp (2).apk"], {**there, "MyApp (2).apk": built()}))
    full = {"MyApp.apk": b"0", **{f"MyApp ({n}).apk": b"%d" % n for n in range(1, 100)}}
    setup(a, full)
    r = export(a, 1)
    check("names: all 100 names taken: nothing is changed, and it says why", (r[1:3], files()), (["run 3 exit 1", FULL], full))
    del full["MyApp (99).apk"]
    setup(a, full)
    r = export(a, 1)
    check("names: (99) is the last one", (r[1], saved(r), files()), ("run 2 exit 0", [SAVED + "MyApp (99).apk"], {**full, "MyApp (99).apk": built()}))
    # Another letter case of a name is the same file on Android's FUSE (5.1: O_EXCL even opens it): such names are taken
    setup(a, {"myapp.apk": b"decoy"})
    r = export(a, 1)
    check("case: myapp.apk takes MyApp.apk", (r[1], saved(r), files()), ("run 2 exit 0", [SAVED + "MyApp (1).apk"], {"myapp.apk": b"decoy", "MyApp (1).apk": built()}))
    there = {"MYAPP (1).APK": b"1", "MyApp.apk": b"0", "MyApp (01).apk": b"01", "myapp (3).apk ": b"x", "MyApp (2)apk": b"y"}
    setup(a, there)
    r = export(a, 1)
    check("case: the candidates themselves, not a number in a name", (r[1], saved(r), files()), ("run 2 exit 0", [SAVED + "MyApp (2).apk"], {**there, "MyApp (2).apk": built()}))
    full = {"myapp.apk": b"0", **{f"{'MYAPP' if n % 2 else 'myApp'} ({n}).{'APK' if n % 3 else 'apk'}": b"%d" % n for n in range(1, 100)}}
    setup(a, full)
    r = export(a, 1)
    check("case: 100 names in other letter cases are all taken", (r[1:3], files()), (["run 3 exit 1", FULL], full))
    many = {**{f"other{n:03}.txt": b"o" for n in range(300)}, **{f"{'MYAPP' if n % 2 else 'myapp'}{f' ({n})' if n else ''}.apk": b"%d" % n for n in range(5)}}
    setup(a, many)
    r = export(a, 1, "dirbuf=200", after=("dirs",))
    check("case: a folder read in many parts, and closed", (r[1], saved(r), r[-1], files()), ("run 2 exit 0", [SAVED + "MyApp (5).apk"], "dirs 0", {**many, "MyApp (5).apk": built()}))
    setup(a, {"MyApp (1).apk": b"1"})
    r = export(a, 1, "badlist", after=("dirs",))
    check("case: the folder cannot be read to its end: nothing is saved, nothing left, the folder closed", (r[1:3], r[-1], files()), (["run 3 exit 1", "error: the APK was built, but it could not be copied to Downloads/Kyrbis"], "dirs 0", {"MyApp (1).apk": b"1"}))
    if os.getuid() != 0:
        setup(a, {"myapp.apk": b"decoy"})
        os.chmod(a.out, 0o300)
        r = export(a, 1)
        os.chmod(a.out, 0o700)
        check("case: a folder that cannot be listed", (r[1:3], files()), (["run 3 exit 1", "error: the APK was built, but it could not be copied to Downloads/Kyrbis"], {"myapp.apk": b"decoy"}))
    setup(a, {})
    r = export(a, 1, "race")
    check("case: the exclusive open lands on a file that is not empty: kept, and the next name", (r[1], saved(r), files()), ("run 2 exit 0", [SAVED + "MyApp (1).apk"], {"MyApp.apk": b"user", "MyApp (1).apk": built()}))

    setup(a, {"MyApp.apk": b"mine"})
    r = export(a, 4, "noname")
    check("names: the name that it got is not known", (r[1], saved(r), sorted(files())), ("run 2 exit 0", [SAVED + "MyApp.apk (or a numbered copy, if that name was taken)"], ["MyApp (1).apk", "MyApp.apk"]))
    setup(a, {})
    r = export(a, 1, "noexport")
    check("names: a copy that fails says so", (r[1:4], files()), (["run 3 exit 1", "error: the APK was built, but it could not be copied to Downloads/Kyrbis", "(is the phone full?)"], {}))

    # Every change of a file during the export fails once (EIO), or the process ends there
    def failing(b, there):
        rows, n = [], 0
        while n < 200:
            n += 1
            setup(b, there)
            r = export(b, None, f"fail={n}", after=("failed",))
            if r[-1:] != ["failed 1"]: break
            rows.append((n, r, files(b), os.path.exists(os.path.join(b.nb, "out", "MyApp.apk")) and built(b)))
        return n, rows

    def crashing(b, there):
        bad, n, rc = [], 0, 77
        while rc == 77 and n < 200:
            n += 1
            setup(b, there)
            r = export(b, None, f"crash={n}")
            rc = r[0] if r and isinstance(r[0], int) else 0
            mid = files(b)
            new = {k: v for k, v in mid.items() if k not in there}
            if {k: mid.get(k) for k in there} != there: bad.append((n, "changed", mid))
            if rc == 77:
                rest = [k for k in new if k != "MyApp.apk.kyrbis-tmp"]
                if len(rest) > 1 or any(new[k] != b"" for k in rest): bad.append((n, "left", new))
            elif (r[1], saved(r)) != ("run 2 exit 0", [SAVED + "MyApp (1).apk" if there else SAVED + "MyApp.apk"]): bad.append((n, "the run", r))
            r = export(b, None)
            now = files(b)
            made = [k for k in now if k not in mid]
            if (r[1], saved(r), made, made and now[made[0]] == built(b)) != ("run 2 exit 0", [SAVED + "".join(made)], made, True) or len(made) != 1: bad.append((n, "the next export", r[1:4], made))
            if {k: now.get(k) for k in mid if k != "MyApp.apk.kyrbis-tmp"} != {k: v for k, v in mid.items() if k != "MyApp.apk.kyrbis-tmp"} or "MyApp.apk.kyrbis-tmp" in now: bad.append((n, "after the next export", now))
        return n, rc, bad[:3]

    excl = 0
    states = (("none there", {}), ("the user's MyApp.apk there", {"MyApp.apk": b"mine"}))
    jobs = [(how, name, there) for how in ("fail", "crash") for name, there in states]
    for (how, name, there), res in zip(jobs, parallel(a, jobs, lambda b, j: (failing if j[0] == "fail" else crashing)(b, j[2]))):
        if how == "crash":
            n, rc, bad = res
            check(f"names: the process ends, {name}: at each of {n - 1} points", (rc, bad, n > 10), (0, [], True))
            continue
        n, rows = res
        target = "MyApp (1).apk" if there else "MyApp.apk"
        ok = lambda r, after, apk: (r[1], after) == ("run 3 exit 1", there) or (r[1], saved(r), after) == ("run 2 exit 0", [SAVED + target], {**there, target: apk})
        bad = [(m, r[1:3], sorted(after)) for m, r, after, apk in rows if not ok(r, after, apk)]
        check(f"names: each of {len(rows)} changes fails, {name}: an error and nothing changed or left, or the export as without it", (bad, n < 200), ([], True))
        copy = [(m, l) for m, r, after, apk in rows for l in r if l.startswith("error: the APK was built")]
        check(f"names: each change of the copy itself fails, {name}", [l for m, l in copy], ["error: the APK was built, but it could not be copied to Downloads/Kyrbis"] * 7)
        if not there and len(copy) == 7: excl = copy[4][0]                       # the tmp file's open, write, fsync, close; then the name's
    # EEXIST there, as when another app made that file meanwhile: the next name
    setup(a, {})
    r = export(a, 1, f"fail={excl},17", after=("failed",))
    check("names: the name taken meanwhile", (r[1], saved(r), r[-1], sorted(files())), ("run 2 exit 0", [SAVED + "MyApp (1).apk"], "failed 1", ["MyApp (1).apk"]))

    # Names that do not fit: 512 bytes for a path, and the caller's room for the name
    d = os.path.join(a.dir, "deep")
    while 390 - len(d) > 201: d += "/" + "x" * 200
    d += "/" + "y" * (390 - len(d) - 1)
    os.makedirs(d)
    ef = lambda cap, name: a.go(f"exportfile={cap}={d}={name}")
    longest = "a" * 100 + ".apk"
    r = ef(110, longest)
    check("names: the longest name that fits", (len(d), r, os.listdir(d), os.path.isfile(os.path.join(d, longest)) and open(os.path.join(d, longest), "rb").read()), (390, ["exported 1 " + longest], [longest], b"APK!"))
    check("names: one more byte for the path", (ef(111, "b" * 101 + ".apk"), os.listdir(d)), (["exported 0 "], [longest]))
    check("names: one byte less for the name", (ef(109, "c" * 100 + ".apk"), os.listdir(d)), (["exported 0 "], [longest]))
    check("names: the longest name again: (1)", (ef(110, longest), sorted(os.listdir(d))), (["exported 1 " + "a" * 100 + " (1).apk"], sorted([longest, "a" * 100 + " (1).apk"])))
    shutil.rmtree(os.path.join(a.dir, "deep"))
    d = os.path.join(a.dir, "plain")
    os.makedirs(d)
    open(os.path.join(d, "data"), "w").write("mine")
    check("names: a name without .apk", (ef(20, "data"), ef(20, ".apk"), ef(20, ".apk"), sorted(os.listdir(d)), open(os.path.join(d, "data")).read()),
          (["exported 1 data (1)"], ["exported 1 .apk"], ["exported 1  (1).apk"], [" (1).apk", ".apk", "data", "data (1)"], "mine"))
    check("names: no name", (ef(20, ""), len(os.listdir(d))), (["exported 0 "], 4))
    check("names: a folder that is not there", ef(20, "x/y.apk"), ["exported 0 "])
    # out_name stays "" unless the file was saved: the caller's "stale" text comes back empty
    d = os.path.join(a.dir, "full")
    os.makedirs(d)
    for n in ["data", *(f"data ({k})" for k in range(1, 100))]: open(os.path.join(d, n), "w").write(n)
    before = {n: open(os.path.join(d, n)).read() for n in os.listdir(d)}
    left = lambda: {n: open(os.path.join(d, n)).read() for n in os.listdir(d)}
    check("names: all 100 taken: no name", (ef(20, "data"), left()), (["exported 2 "], before))
    os.remove(os.path.join(d, "data (99)"))
    check("names: and with (99) free, (99)", (ef(20, "data"), sorted(set(left()) - set(before)) + sorted(set(before) - set(left()))), (["exported 1 data (99)"], []))
    e = os.path.join(a.dir, "empty")
    os.makedirs(e)
    efail = lambda n: a.go(f"fail={n}", f"exportfile=20={e}=data", "failed")
    # into an empty folder the points of apk_export_file are 1 open tmp, 2 write, 3 fsync, 4 close, 5 open of the name, 6 its close, 7 rename
    check("names: the rename fails: no name, and nothing left", (efail(7), os.listdir(e)), (["exported 0 ", "failed 1"], []))
    check("names: the open of the name fails: no name, and nothing left", (efail(5), os.listdir(e)), (["exported 0 ", "failed 1"], []))
    check("names: 7 points, and without a failure, the name", (efail(8), os.listdir(e)), (["exported 1 data", "failed 0"], ["data"]))
    # 1-4 the tmp file, 5 the open that lands on the file that appeared, 6 its close, 7 the next name's open, 8 its close, 9 rename
    os.remove(os.path.join(e, "data"))
    check("case: the rename to the next name fails: the file that the open landed on is not removed",
          (a.go("race", "fail=9", f"exportfile=20={e}=data", "failed"), {n: open(os.path.join(e, n)).read() for n in os.listdir(e)}), (["exported 0 ", "failed 1"], {"data": "user"}))
    a.reset()


def axml(data):
    """A binary XML file as (element, {attribute: value}, [children])."""
    count, _, _, start, _ = struct.unpack_from("<IIIII", data, 16)
    pool = []
    for o in struct.unpack_from(f"<{count}I", data, 36):
        n, = struct.unpack_from("<H", data, 8 + start + o)
        pool.append(data[10 + start + o:10 + start + o + 2 * n].decode("utf-16-le"))
    at, root = 8, ("", {}, [])
    open_ = [root]
    while at < len(data):
        kind, _, size = struct.unpack_from("<HHI", data, at)
        if kind == 0x102:
            name, astart, _, n = struct.unpack_from("<IHHH", data, at + 20)
            attrs = {}
            for i in range(n):
                _, key, raw, _, typ, val = struct.unpack_from("<IIIHxBI", data, at + 16 + astart + i * 20)
                attrs[pool[key]] = pool[val] if typ == 3 else (typ, val)
            e = (pool[name], attrs, [])
            open_[-1][2].append(e)
            open_.append(e)
        if kind == 0x103: open_.pop()
        at += size
    return root[2][0]


FAKE = """#!/bin/sh
echo "$@" >> "$LOG"
case "$1" in --version) echo "krc $V (KernRift self-hosted compiler)"; exit 0;; esac
for a; do case "$a" in --apk-key=*) [ -f "${a#--apk-key=}" ] || exit 9;; --emit=apk) [ -z "$NOAPK" ] || exit 1; cp "$APK" Kyrbis.apk;; build/*) : > "$a";; esac; done
exit 0
"""
NOTE = "note: no keys/kyrbis.key: signed with krc's own key"


def making(tmp):
    """`make apk`: which key signs, and that no APK without its backup rules is left."""
    top = os.path.join(tmp, "make")
    tree = os.path.join(top, "tree")
    for d in ("src", "tools", "assets"): shutil.copytree(os.path.join(ROOT, d), os.path.join(tree, d))
    shutil.copy(os.path.join(ROOT, "Makefile"), tree)
    env = dict(os.environ, HOME=top, XDG_CONFIG_HOME=top, LOG=os.path.join(top, "log"), V="2.13.0", NOAPK="")
    for n in ("KYRBIS_APK_KEY", "KRC_STD", "KERNRIFT_DIR", "MAKEFLAGS", "MAKELEVEL", "MFLAGS", "CI"): env.pop(n, None)   # make check passes them on, maybe relative to another folder
    own = os.path.join(top, "own.key")
    subprocess.run([KRC, "--apk-keygen=" + own], capture_output=True, env=env)

    def make(*args, **more):
        r = subprocess.run(["make", "-s", "apk", *args], cwd=tree, env=dict(env, **more), capture_output=True, text=True, timeout=300)
        return r.returncode, r.stdout + r.stderr

    apk = os.path.join(tree, "Kyrbis.apk")
    if os.path.exists(os.path.join(os.path.dirname(STD), "src/main.kr")):
        rc, text = make("KRC=" + KRC, "KERNRIFT_DIR=" + os.path.dirname(STD), "KYRBIS_APK_KEY=" + own)
        check("make: an APK with the key that was named", (rc, os.path.exists(apk), "note:" in text), (0, True, False))
        if rc != 0: print(text[-2000:]); return
        check("make: signed with it", hashlib.sha256(signer(apk)).hexdigest(), subprocess.run([KRC, "--apk-key-info=" + own], capture_output=True, text=True).stdout.strip())
    else:
        skip("make apk needs the KernRift source beside std/")
        return
    mk = open(os.path.join(ROOT, "Makefile")).read()
    heads = re.findall(r"^## \[v?([^\]]+)\]", open(os.path.join(ROOT, "CHANGELOG.md")).read(), re.M)
    check("make: the version is the changelog's newest, its code one above the last release's",
          (re.findall(r"--apk-version-name=(\S+)", mk), re.findall(r"--apk-version-code=(\d+)", mk), heads[:2]), (["0.9.1"], ["10"], ["0.9.1", "0.9.0"]))
    z = zipfile.ZipFile(apk)
    inc = lambda d, p, **f: ("include", {"domain": d, "path": p, **f}, [])
    key = "signing/apk-signing.key"
    out = [("exclude", {"domain": "file", "path": p}, []) for p in ("std", "_kyrbis_apk_entry.kr")]
    check("make: Android 6 to 8: no word of the key", axml(z.read("res/xml/backup.xml")), ("full-backup-content", {}, [inc("file", "."), *out]))
    check("make: Android 9 to 11: the key only encrypted, or straight to another phone", axml(z.read("res/xml-v28/backup.xml")),
          ("full-backup-content", {}, [inc("file", "."), inc("root", key, requireFlags="clientSideEncryption"), inc("root", key, requireFlags="deviceToDeviceTransfer"), *out]))
    check("make: Android 12 and later: no backup at all without encryption", axml(z.read("res/xml/extraction.xml")),
          ("data-extraction-rules", {}, [("cloud-backup", {"disableIfNoEncryptionCapabilities": "true"}, [inc("file", "."), inc("root", key), *out]), ("device-transfer", {}, [inc("file", "."), inc("root", key), *out])]))

    os.rename(apk, os.path.join(top, "good.apk"))
    rc, text = make("KRC=" + KRC, "KERNRIFT_DIR=" + os.path.dirname(STD), CI="1")
    check("make: with CI set krc makes no key", (rc, os.path.exists(apk), os.path.exists(top + "/kernrift/apk-signing.key")), (2, False, False))
    rc, text = make("KRC=" + KRC, "KERNRIFT_DIR=" + os.path.dirname(STD))
    check("make: without CI it does, outside this folder", (rc, os.path.exists(apk), os.listdir(top + "/kernrift"), os.path.exists(tree + "/keys")), (0, True, ["apk-signing.key"], False))

    # The rules of check_apk.py, one after the other
    good = os.path.join(top, "good.apk")

    def without(name, old=b"", new=b""):
        p = os.path.join(top, "bad.apk")
        with zipfile.ZipFile(p, "w") as w:
            for i in z.namelist():
                d = z.read(i)
                if i == name and not old: continue
                if i == name:
                    check(f"make: {old!r} is in {i}", old in d)
                    d = d.replace(old, new)
                w.writestr(i, d)
        return p

    u = lambda t: t.encode("utf-16-le")
    tool = lambda p: subprocess.run([sys.executable, os.path.join(tree, "tools/check_apk.py"), p], capture_output=True).returncode
    check("make: the check accepts it", tool(good), 0)
    for name, old, new in (("res/xml/backup.xml", b"", b""), ("res/xml-v28/backup.xml", b"", b""), ("res/xml/extraction.xml", b"", b""), ("AndroidManifest.xml", u("fullBackupContent"), u("fullBackupC0ntent")),
                           ("AndroidManifest.xml", u("dataExtractionRules"), u("dataExtracti0nRules")), ("res/xml/backup.xml", u("_kyrbis_apk_entry.kr"), u("signing/apk-signing.")),
                           ("res/xml-v28/backup.xml", u(key), u(key[:-1] + "x")), ("res/xml-v28/backup.xml", u("clientSideEncryption"), u("clientSideEncrypti0n")),
                           ("res/xml/extraction.xml", u(key), u(key[:-1] + "x")), ("res/xml/extraction.xml", u("disableIfNoEncryptionCapabilities"), u("disableIfNoEncrypti0nCapabilities"))):
        check(f"make: the check refuses {name} without {old.decode('utf-16-le') or 'being there'}", tool(without(name, old, new)), 1)

    # Which key: krc is a script here that writes down how it was called
    fake, kr = os.path.join(top, "krc"), os.path.join(top, "kr")
    os.makedirs(kr + "/src")
    open(kr + "/src/main.kr", "w").close()
    open(fake, "w").write(FAKE)
    os.chmod(fake, 0o755)
    rules = without("res/xml-v28/backup.xml")
    keys = os.path.join(tree, "keys")

    said = []

    def run(*args, **more):
        for p in (env["LOG"], apk): 
            if os.path.exists(p): os.remove(p)
        open(apk, "w").write("an older one")
        rc, text = make("KRC=" + fake, "KERNRIFT_DIR=" + kr, *args, **{"APK": good, **more})
        said[:] = [l for l in text.splitlines() if l.startswith("error:")]
        log = open(env["LOG"]).read() if os.path.exists(env["LOG"]) else ""
        signed = re.findall(r"--apk-key=(\S*)", log) if "--emit=apk" in log else None
        left = os.path.exists(apk) and open(apk, "rb").read(2) == b"PK"
        return rc, signed, left, NOTE in text, "error:" in text

    stop, plain = (2, None, False, False, True), (0, [], True, True, False)
    check("make: no key: krc's own, and a note", run(), plain)
    check("make: and no keys folder", os.path.exists(keys), False)
    # 2.13.0 is the first krc with the --apk-backup-* options; before 2.12.1, krc's own key was one that everybody has
    for v in ("2.13.0", "2.13.1", "2.14.0", "3.0", "2.13.10"): check(f"make: krc {v}", run(V=v), plain)
    for v in ("2.12.1", "2.12.2", "2.12.10"):
        check(f"make: krc {v} has no backup options", (run(V=v), said), (stop, [f"error: krc {v} has no --apk-backup-* options; make apk needs krc 2.13.0 or later"]))
    for v in ("2.11.0", "2.12.0", "2.9.9", "", "dev"):
        check(f"make: krc {v!r} would also sign with a public key", (run(V=v), said),
              (stop, [f"error: krc {v if v[:1].isdigit() else 'of an unknown version'} has no --apk-backup-* options, and would sign with a key that everybody has; make apk needs krc 2.13.0 or later"]))
    check("make: a key that was named and is not there: command line", run("KYRBIS_APK_KEY=/none.key"), stop)
    check("make: environment", run(KYRBIS_APK_KEY="/none.key"), stop)
    check("make: the default one, named", run("KYRBIS_APK_KEY=keys/kyrbis.key"), stop)
    check("make: an empty name", (run("KYRBIS_APK_KEY="), run(KYRBIS_APK_KEY="")), (stop, stop))
    os.makedirs(keys)
    check("make: an empty keys folder", run(), plain)
    os.symlink("/none.key", keys + "/kyrbis.key")
    check("make: the key is a link to nothing", run(), stop)
    os.remove(keys + "/kyrbis.key")
    os.makedirs(keys + "/kyrbis.key")
    check("make: or a folder", run(), stop)
    os.rmdir(keys + "/kyrbis.key")
    shutil.copy(own, keys + "/kyrbis.key")
    check("make: the key is there", run(), (0, ["keys/kyrbis.key"], True, False, False))
    check("make: the key is there, but krc has no backup options", (run(V="2.11.0"), said), (stop, ["error: krc 2.11.0 has no --apk-backup-* options; make apk needs krc 2.13.0 or later"]))
    if os.getuid() != 0:
        os.chmod(keys, 0)
        check("make: the keys folder is closed", run(), stop)
        os.chmod(keys, 0o700)
    shutil.rmtree(keys)
    os.symlink("/none", keys)
    check("make: or a link to nothing", run(), stop)
    os.remove(keys)
    check("make: no APK without the rules is left, nor an older one", run(APK=rules), (2, [], False, False, True))
    check("make: krc writes no APK", run(APK="/none"), (2, [], False, False, True))
    check("make: krc fails: no APK is left, nor an older one", (run(NOAPK="1")[:3], os.path.exists(apk)), ((2, [], False), False))
    odd = os.path.join(top, "it's.key")
    shutil.copy(own, odd)
    check("make: an apostrophe in the key's path", run("KYRBIS_APK_KEY=" + odd), (0, [odd], True, False, False))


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
    key, new, nb, go = os.path.join(a.nb, "apk-signing.key"), os.path.join(a.nb, "keys/apk-signing.new"), a.nb, a.go
    clip = lambda text: open(os.path.join(a.dir, "clip"), "w").write(text)

    def info(path):                            # what the krc of this machine says about the key
        r = subprocess.run([KRC, "--apk-key-info=" + path], capture_output=True, timeout=60)
        return r.stdout.decode().strip()

    check("key: none yet", go(INFO, "do", "key", BACKUP, "status", "do"), ["job 3 busy 0", "key 1 found 1", "", "THE KEY COULD NOT BE COPIED", "job 0 busy 0"])
    fp = go("make")
    first = open(key).read()
    check("key: made", (fp, len(first), a.keys()), ([info(key)], 65, ["no_backup/apk-signing.key"]))
    check("key: only for the user", (os.stat(key).st_mode & 0o777, os.stat(nb).st_mode & 0o777), (0o600, 0o700))
    check("key: looked at", go(INFO, "do", "key"), ["job 3 busy 0", "key 2 found 2", *fp])
    check("key: looked at again each time", go(INFO, "do", INFO, "do"), ["job 3 busy 0", "job 3 busy 0"])
    check("key: copied, and marked as a secret", go(BACKUP, "status"), ["copied, secret 1", first.strip(), "KEY COPIED TO THE CLIPBOARD: PASTE IT INTO A SAFE PLACE NOW"])
    note = "BUSY: TRY AGAIN IN A MOMENT"
    for what in (BACKUP, RESTORE, NEWKEY):
        check(f"key: while a program runs: {what}", go("busy=1", INFO, "key", "note", "panel=0", what, "status", "note", INFO, "note", "busy=0", "do", "act=0", "do", "key"),
              ["key 4 found 2", "", "panel 0 ", "", "panel 1 " + note, "panel 1 ", "job 0 busy 0", "job 3 busy 0", "key 2 found 2", *fp])
    r = go("start", "tab=main.kr=" + a.put(os.path.join(a.dir, "prog"), 'fn main() { println("out") }'), RUN, "do", "state", BACKUP, "state", "status", "con")
    check("key: the message is seen after a run, and the console stays", (r[1], r[4:]), ("run 2 exit 0", ["run 0 exit 0", "KEY COPIED TO THE CLIPBOARD: PASTE IT INTO A SAFE PLACE NOW", "out"]))
    r = go("make")
    check("key: one that exists is never made again", (r, open(key).read(), a.keys()),
          (["error: there is a signing key already; it was not replaced", ""], first, ["no_backup/apk-signing.key"]))
    os.remove(key)
    r = go("intruder", "make")
    check("key: nor one that appeared while krc was making it", (r[0][:37], open(key).read(), a.keys()),
          ("error: there is a signing key already", KEY2, ["no_backup/apk-signing.key"]))
    open(key, "w").write(first)

    other = "%064X" % 0x1234567890ABCDEF
    for what, bad in (("zero", "0" * 64), ("too large", "f" * 64)):
        clip(bad)
        r = go(INFO, "do", RESTORE, "do", "state", "con", "key")
        check(f"key: {what} refused, fingerprint kept", (r[1:3], r[3][:37], r[-1]),
              (["job 4 busy 0", "run 3 exit 0"], "error: this is not a usable signing k", *fp))
        check(f"key: {what}: the old key is untouched", (open(key).read(), a.keys()), (first, ["no_backup/apk-signing.key"]))
    for what, text in (("no key", "hello"), ("half a key", other[:40])):
        clip(text)
        check(f"key: {what} on the clipboard", (go(RESTORE, "status", "do"), open(key).read()),
              (["NO KEY ON THE CLIPBOARD (64 HEX CHARACTERS)", "job 0 busy 0"], first))
    clip(other)
    r = go(RESTORE, "do", "state", "con", INFO, "do", "key")
    ofp = info(key)
    check("key: restored", (r[:5], r[-1], open(key).read(), a.keys()),
          (["job 4 busy 0", "run 2 exit 0", "SIGNING KEY RESTORED", "Certificate SHA-256:", ofp], ofp, other + "\n", [OLD, KEPT + "old01"]))
    check("key: another key, another identity", ofp != fp[0] and len(ofp) == 64, True)
    check("key: nothing comes between the new key and the check", (go(RESTORE, RUN, "do", "do"), go(INFO, RUN, "do", "do"), go(NEWKEY, RUN, "do", "do")),
          (["job 4 busy 0", "job 0 busy 0"], ["job 3 busy 0", "job 0 busy 0"], ["job 5 busy 0", "job 0 busy 0"]))
    check("key: staged for the user only", (go(RESTORE), os.stat(new).st_mode & 0o777), ([], 0o600))

    os.remove(key)
    open(new, "w").write("left from a crash")
    place(a, {STAGE: "left from a crash"})
    check("key: a half-written file from a crash does no harm", (len(go("make")[0]), a.keys()), (64, [OLD]))
    saved = open(key).read()
    open(key, "w").write(saved[:40])
    r = go(INFO, "do", "key", BACKUP, "status")
    check("key: a damaged key is not used", r, ["job 3 busy 0", "key 3 found 3", "", "THE KEY COULD NOT BE COPIED"])
    r = go(NEWKEY, "do", "state", "con", "key")
    made = open(key).read()
    check("key: a new one after damage, and the damaged file is kept", (r[:5], r[-1], a.key_files()),
          (["job 5 busy 0", "run 2 exit 0", "NEW SIGNING KEY MADE", "Certificate SHA-256:", info(key)], info(key), {OLD: made, KEPT + "bad01": saved[:40]}))
    r = go(NEWKEY, "do", "con")
    check("key: a good key is not replaced by NEW KEY", (r[1], open(key).read()), ("The signing key is in order; it was not replaced.", made))
    open(key, "w").write("")
    check("key: an empty file too, under the next name", (go(NEWKEY, "do")[0], a.keys()), ("job 5 busy 0", [OLD, KEPT + "bad01", KEPT + "bad02"]))
    for p, mode, closed in ((OLD, 0, 0o600), ("no_backup", 0o500, 0o700)) if os.getuid() != 0 else ():
        place(a, {OLD: saved})
        clip(other)
        os.chmod(os.path.join(a.dir, p), mode)
        r = go(INFO, "do", "key")[1], go(RESTORE, "status", "do", "con"), go(NEWKEY, "do", "con")[-1]
        os.chmod(os.path.join(a.dir, p), closed)
        check(f"key: {p} is closed", (*r, a.key_files()), (*(("key 5 found 5", ["", "job 4 busy 0", "error: a key file cannot be read; nothing was changed"], "error: a key file cannot be read; nothing was changed") if p == OLD else
              ("key 2 found 2", ["THE KEY COULD NOT BE SAVED", "job 0 busy 0"], "The signing key is in order; it was not replaced.")), {OLD: saved}))
    place(a, {OLD: saved})
    clip(other)
    check("key: full disk", (go("full", RESTORE, "status", "do"), a.key_files()), (["THE KEY COULD NOT BE SAVED", "job 0 busy 0"], {OLD: saved}))
    r = go(RESTORE, "full", "do", "con")
    check("key: the disk is full when the old key is copied", (r[1], a.key_files()), ("error: the key that is here could not be kept; nothing was changed", {OLD: saved}))
    broken = os.path.join(tmp, "broken.elf")
    open(broken, "wb").write(open(a.kelf, "rb").read()[:5000])
    # krc also ends with 1 when it has no memory, say
    one = os.path.join(tmp, "one.elf")
    open(one + ".kr", "w").write('fn main() -> u64 { println("out of memory"); return 1 }\n')
    krc("--arch=arm64", "--target=android", one + ".kr", "-o", one)
    for what, elf in (("does not start", broken), ("fails", one)):
        place(a, {OLD: saved})
        clip(other)
        r = go(INFO, "do", "key", BACKUP, NEWKEY, "do", "con", RESTORE, "do", "con", elf=elf)
        check(f"key: krc {what}: a good key is not called damaged nor replaced, and can be copied", (r[1], r[3:5], r[6], r[8], a.key_files()),
              ("key 8 found 2", ["copied, secret 1", saved.strip()], "The signing key is in order; it was not replaced.", "error: this is not a usable signing key; nothing was changed", {OLD: saved}))
        r = go("start", APK, "do", "state", elf=elf)
        check(f"key: krc {what}: no export, the key stays", (r[1][:5], a.key_files()), ("run 3", {OLD: saved}))
        for text in (None, "f" * 64):
            place(a, {OLD: text} if text else {})
            r = go("start", NEWKEY if text else APK, "do", "key", elf=elf)
            check(f"key: krc {what}: no new key, what is there stays", (r[1:], a.key_files()), ([f"key 0 found {3 if text else 1}", ""], {OLD: text} if text else {}))
    for bad in ("f" * 64, "ffffffff00000001" + "0" * 48, "0" * 64, "FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551", saved + "x", "x" * 200):
        place(a, {OLD: bad})
        check(f"key: damaged ({bad[:8]}, {len(bad)})", go("key")[0], "key 0 found 3")
    place(a, {OLD: "ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632550"})
    check("key: the last one there is", go("key")[0], "key 0 found 2")
    clip(other)
    check("key: not left for the editor to paste", go(RESTORE, "clipbuf"), ["clip 0 0"])
    a.reset()


KEY1, KEY2 = "%064x" % 0xABCDEF0123456789, "%064x" % 0xFEDCBA9876543210
KEY3 = "%064x" % 0x1020304050607080
OLD, NEW, STAGE = "no_backup/apk-signing.key", "signing/apk-signing.key", "no_backup/keys/apk-signing.new"
KEPT = "no_backup/keys/apk-signing."


def place(a, files):
    """The key files: a text, or None for one that cannot be read (a folder, as a mode says nothing to root)."""
    a.reset()
    a.clip(KEY3)
    for name, text in files.items():
        p = os.path.join(a.dir, name)
        if text is None: os.makedirs(p)
        else: a.put(p, text)


def verdict(old, new, kept):
    """What apk_key_find must say, from the kinds of the two files: A none, G good, g good but another key, D damaged, U unreadable."""
    if "U" in old + new: return 5
    if old + new == "AA": return 7 if kept else 1
    if old + new in ("AG", "GA", "GG"): return 2
    return 6 if "G" in (old + new).upper() else 3


def cells():
    text = dict(G=KEY1 + "\n", g=KEY2 + "\n", D=KEY1[:40], U=None)
    for old in "AGDU":
        for new in "AGgDU":
            if new == "g" and old != "G": continue
            for kept in (None, KEPT + "old01", KEPT + "bad99", "no_backup/apk-signing.bad07"):
                files = {p: text[k] for p, k in ((OLD, old), (NEW, new)) if k != "A"}
                if kept: files[kept] = KEY2 + "\n" if "old" in kept else "damaged"
                yield old, new, kept, files


def key_places(a):
    """The two places of the key, and everything that can be in them."""
    for old, new, kept, files in cells():
        place(a, files)
        v = verdict(old, new, kept)
        check(f"places: old {old}, new {new}, kept {kept}", a.go("key")[0], f"key 0 found {v}")
    place(a, {OLD: KEY1.upper(), NEW: KEY1})
    check("places: the same key in capitals", a.go("key")[0], "key 0 found 2")
    place(a, {"signing": "a file"})
    check("places: the folder is a file: no telling", a.go("key")[0], "key 0 found 5")
    place(a, {KEPT + "old01": None})
    check("places: a kept file that cannot be read is there", a.go("key")[0], "key 0 found 7")
    place(a, {"no_backup/keys": "a file"})
    check("places: kept files, no telling", a.go("key")[0], "key 0 found 7")
    if os.getuid() != 0:
        for p, mode in ((OLD, 0), (NEW, 0), ("signing", 0), ("no_backup", 0)):
            place(a, {OLD: KEY1, NEW: KEY1})
            os.chmod(os.path.join(a.dir, p), mode)
            check(f"places: {p} is closed", a.go("key")[0], "key 0 found 5")
            os.chmod(os.path.join(a.dir, p), 0o700)
    a.reset()
    key_changes(a)
    key_kept(a)
    key_boot(a)
    key_crash(a)
    key_panel(a)
    key_room(a)
    old_outputs(a)


def good(text):
    return text is not None and re.fullmatch("[0-9a-fA-F]{64}", text.strip()) is not None


def in_order(log, sdk, marked=False):
    """What @log printed: whatever a rename or unlink of a key depends on was synced before it, in the same run, as an earlier
    one may have ended before its sync. Returns what was not."""
    live, synced, bad, kept, gone = (NEW if sdk >= 28 else OLD), set(), [], set(), not marked
    up = lambda p: os.path.dirname(p) or "."

    def need(when, *paths):
        bad.extend(f"{when}: {p}" for p in paths if p not in synced)

    for l in log:
        if not l.startswith("@"): continue
        op, *p = l[1:].split()
        if op == "krc": synced.discard(STAGE)
        elif op == "fsync": synced.add(p[0])
        else:
            if op in ("rename", "unlink") and p[-1] in (OLD, NEW):
                if op == "rename": need(l, p[0], up(up(live)))
                else: need(l, live, up(live))
                if not gone: bad.append(f"{l}: the mark is still there")
                if marked: need(l, "no_backup")
                for k in kept: need(l, k, "no_backup/keys", "no_backup", ".")
            if op == "rename": synced.discard(up(p[0])); synced.add(p[1])
            if op in ("open", "write"): synced.discard(p[-1])
            if op == "unlink" and p[0] == MARK: gone = True
            if op == "open" and re.search(r"\.(old|bad)\d\d$", p[0]): kept.add(p[0])
            if op != "write": synced.discard(up(p[-1]))
    if any(re.match(r"@(rename|unlink) .*apk-signing\.key$", l) for l in log): need("end", live, up(live))
    return bad


def info(text, tmp):
    """The fingerprint that the krc of this machine prints for a key."""
    f = os.path.join(tmp, "info-" + hashlib.sha256(text.encode()).hexdigest())
    if not os.path.exists(f):
        open(f, "w").write(text)
        os.chmod(f, 0o600)
    return subprocess.run([KRC, "--apk-key-info=" + f], capture_output=True, text=True, timeout=60).stdout.strip()


def parallel(a, jobs, fn):
    """fn(copy of a, job) for each job, on every processor; the results in order."""
    with concurrent.futures.ThreadPoolExecutor(min(os.cpu_count() or 1, 16)) as pool:
        out = list(pool.map(lambda n: fn(a.copy(f"app{n}"), jobs[n]), range(len(jobs))))
    for n in range(len(jobs)): shutil.rmtree(os.path.join(os.path.dirname(a.dir), f"app{n}"), ignore_errors=True)
    return out


def key_changes(a):
    """Every state of the files, and everything that can be done in it."""
    prog = a.put(os.path.join(os.path.dirname(a.dir), "prog.kr"), "fn main() { println(1) }\n")
    jobs = [(sdk, what, *c) for sdk in (27, 28) for c in cells() if c[2] != KEPT + "bad99" for what in (APK, BACKUP, NEWKEY, RESTORE, "use 1", "use 2", "previous")]

    def one(b, job):
        sdk, what, old, new, kept, files = job
        place(b, {**files, **({MARK: ""} if what != BACKUP else {})})
        steps = ("start", f"tab=main.kr={prog}") if what == APK else ()
        acts = {"use 1": ("req=1", PICK), "use 2": ("req=2", PICK), "previous": ("req=3", PICK, "do", "req=4", PICK)}.get(what, (what,))
        r = b.go(f"sdk={sdk}", *steps, "log", *acts, "do", "state", "con", "status", "key", "facts")
        return r[:-1], b.key_files(), b.copied(), {n: hashlib.sha256(signer(os.path.join(b.out, n))).hexdigest() for n in os.listdir(b.out)}

    done, tmp = {}, os.path.dirname(a.dir)
    for (sdk, what, old, new, kept, files), (r, after, copied, apks) in zip(jobs, parallel(a, jobs, one)):
        name = f"keys: API {sdk}, old {old}, new {new}, kept {kept}: { {APK: 'export', BACKUP: 'BACK UP', NEWKEY: 'NEW KEY', RESTORE: 'RESTORE'}.get(what, what)}"
        v, live = verdict(old, new, kept), NEW if sdk >= 28 else OLD
        was = files.get(live) if old == new == "G" else next((files.get(p) for p, k in ((OLD, old), (NEW, new)) if k == "G"), None)
        mine = {p: after.get(p) for p in (OLD, NEW) if p in after}
        ours = kept == KEPT + "old01"
        changes = {APK: v == 1, BACKUP: False, NEWKEY: v in (3, 7), RESTORE: v in (1, 2, 3, 7), "use 1": v == 6 and new in "Gg", "use 2": v == 6 and old == "G", "previous": ours and v in (2, 3, 7)}[what]
        key = {RESTORE: KEY3, "use 1": KEY2 if new == "g" else KEY1, "use 2": KEY1, "previous": KEY2}.get(what)
        check(name + ": the mark of a copied key", copied, {APK: v != 1, BACKUP: v == 2, RESTORE: True}.get(what, not changes))
        if not changes:
            check(name + ": nothing changed", after, files)
        else:
            here = after.get(live)
            check(name + ": one key, where it belongs", (list(mine), good(here), key is None or here.strip() == key), ([live], True, True))
            rest = [t for p, t in files.items() if p in (OLD, NEW)]
            if old == new == "G": rest = rest[1:]
            rest = [t for t in rest if t != here] if what.startswith("use") else rest
            stays = [files[kept]] if kept else []
            check(name + ": all that was there is kept", sorted(t for p, t in after.items() if p != live), sorted([*(t for t in rest if t not in stays or not good(t)), *stays]))
            check(name + ": on the disk in time", in_order(r, sdk, True), [])
            check(name + ": the panel knows it", (f"key 2 found 2" in r, r[-1]), (True, info(here, tmp)))
            check(name + ": the console shows it", r.count(info(here, tmp)), 2)
            if what not in (APK, NEWKEY):
                check(name + ": PREVIOUS KEY is named only when a good key was replaced", sum("PREVIOUS KEY" in l for l in r) > 0, any(good(t) for t in rest))
        if what == APK:
            signs = v in (1, 2)
            check(name + ": signed with the key in use", list(apks.values()), [info(after[live] if v == 1 else was, tmp)] if signs else [])
            check(name + ": the notice", NOTICE in r, v == 1)
            if not signs: check(name + ": refused", [l for l in r if l.startswith("error")], [{3: "error: the signing key is damaged; see FILES > SIGNING KEY", 5: "error: the signing key cannot be read; see FILES > SIGNING KEY",
                                6: "error: there are two signing keys; choose in FILES > SIGNING KEY",
                                7: "error: your key is gone, an earlier one is kept; see FILES > SIGNING KEY" if ours else "error: your key is gone; see FILES > SIGNING KEY"}[v]])
        if what in ("use 1", "use 2", "previous") and not changes:
            check(name + ": refused", [l for l in r if l.startswith("error")], ["error: a key file cannot be read; nothing was changed" if v == 5 else "error: this key cannot be used now; nothing was changed"])
        if what == BACKUP:
            can = v == 2 or (v == 5 and "G" in old + new)     # with a file that cannot be read: the one that can
            check(name + ": copied", (f"copied, secret 1" in r, was is not None and was.strip() in r), (can, can))
        if what in (NEWKEY, RESTORE) and not changes:
            check(name + ": refused", [l for l in r if re.match("error|The signing key|There is no key", l)], [{1: "There is no key yet. Kyrbis makes one with your first APK.", 2: "The signing key is in order; it was not replaced.",
                  5: "error: a key file cannot be read; nothing was changed", 6: "error: there are two signing keys; choose in FILES > SIGNING KEY"}[v]])
    # A program that cannot be compiled: no key yet, so that the notice comes with the first app
    bad = a.put(os.path.join(tmp, "bad.kr"), "fn main() { nope() }\n")
    a.reset()
    r = a.go("start", f"tab=main.kr={bad}", APK, "do", "state", "con", "key")
    check("keys: a program with an error makes no key", (r[1], a.keys(), r[-2:]), ("run 3 exit 1", [], ["key 0 found 1", ""]))
    r = a.go("start", f"tab=main.kr={prog}", APK, "do", "state", "con")
    check("keys: the next one does, and says so", (r[1], NOTICE in r, a.keys()), ("run 2 exit 0", True, [OLD]))
    for sdk in (27, 28):
        a.reset()
        r = a.go(f"sdk={sdk}", "start", f"tab=main.kr={prog}", "noexport", APK, "do", "state", "con")
        check(f"keys: API {sdk}: the notice also when the APK cannot be copied", (r[1], NOTICE in r, "No copy? Android's backup may still have the old key. Reinstall" in r), ("run 3 exit 1", True, sdk == 28))
        check(f"keys: API {sdk}: the key is in place before the APK leaves", a.keys(), [NEW if sdk == 28 else OLD])


def key_kept(a):
    """The copies of replaced keys."""
    take = lambda *s: a.go("sdk=28", *s, RESTORE, "do", "state", "con")
    k = KEPT + "old"
    place(a, {NEW: KEY1 + "\n", k + "01": KEY2, k + "03": KEY1[:30]})
    r = take()
    check("kept: the first free number", (r[1], a.key_files()), ("run 2 exit 0", {NEW: KEY3 + "\n", k + "01": KEY2, k + "02": KEY1 + "\n", k + "03": KEY1[:30]}))
    for text in (KEY1.upper(), KEY3, KEY1):
        a.clip(text)
        check(f"kept: a key is kept once ({text[-4:]})", (take()[1], sorted(a.keys())), ("run 2 exit 0", sorted([NEW, k + "01", k + "02", k + "03", k + "04"][:5 if text != KEY1.upper() else 5])))
    place(a, {NEW: KEY1, k + "07": KEY1 + "\n"})
    r = take("log")
    check("kept: a copy that was there already is synced too, before the key is replaced", (a.keys(), [l for l in r if l.startswith(("@fsync " + k, "@rename")) or l == "@fsync no_backup/keys"][:3]),
          ([k + "07", NEW], [f"@fsync {k}07", "@fsync no_backup/keys", f"@rename {STAGE} {NEW}"]))
    place(a, {})
    take(); a.clip(KEY1); take()
    check("kept: only for the user", [os.stat(os.path.join(a.dir, p)).st_mode & 0o777 for p in (k + "01", "no_backup/keys", NEW, "signing")], [0o600, 0o700, 0o600, 0o700])
    full = {NEW: KEY1, **{f"{k}{n:02}": f"short {n}" for n in range(1, 100)}}
    place(a, full)
    r = take()
    check("kept: 99 are the most, and then nothing changes", (r[1:], a.key_files()), (["run 3 exit 0", "error: the key that is here could not be kept; nothing was changed"], full))
    place(a, {NEW: "damaged" * 2000})
    check("kept: a long damaged file", (take()[1], a.key_files()), ("run 2 exit 0", {NEW: KEY3 + "\n", KEPT + "bad01": "damaged" * 2000}))
    # A key that appears while krc makes one
    place(a, {})
    r = a.go("sdk=28", "intruder", "make")
    check("kept: one that appeared meanwhile is not replaced by a first key", (r[0], a.key_files()), ("error: there is a signing key already; it was not replaced", {NEW: KEY2}))
    place(a, {OLD: "damaged"})
    r = a.go("sdk=28", "intruder", NEWKEY, "do", "con")
    check("kept: nor by NEW KEY", (r[-1], a.key_files()), ("error: there is a signing key already; it was not replaced", {OLD: "damaged", NEW: KEY2}))
    prog = a.put(os.path.join(os.path.dirname(a.dir), "prog.kr"), "fn main() { println(1) }\n")
    place(a, {})
    r = a.go("sdk=28", "intruder", "start", f"tab=main.kr={prog}", APK, "do", "state", "con")
    apks = [n for n in os.listdir(a.out) + os.listdir(a.nb + "/out") if n.endswith(".apk")]
    check("kept: nor by the first export, and its APK does not stay", (r[1:], apks, a.key_files(), os.path.exists(os.path.join(a.dir, MADE))),
          (["run 3 exit 1", "error: there is a signing key already; it was not replaced"], [], {NEW: KEY2}, False))
    a.reset()


def key_boot(a):
    """What the start does with the key: API 28 is the first that moves it."""
    jobs = [(sdk, *c) for sdk in (21, 27, 28, 37) for c in cells() if c[2] != KEPT + "bad99"]

    def one(b, job):
        place(b, {**job[4], STAGE: KEY3, "no_backup/apk-signing.new": KEY3})
        return b.go(f"sdk={job[0]}", "log", "boot", "do"), b.key_files()

    for (sdk, old, new, kept, files), (r, after) in zip(jobs, parallel(a, jobs, one)):
        want = dict(files)
        if sdk >= 28 and old == "G" and new in "AG": want[NEW] = want.pop(OLD)
        check(f"start: API {sdk}, old {old}, new {new}, kept {kept}", (r[-1], after), ("job 6 busy 0", want))
        check(f"start: API {sdk}, old {old}, new {new}, kept {kept}: on the disk in time", in_order(r, sdk), [])
    place(a, {OLD: KEY1.upper(), NEW: KEY1})
    a.go("sdk=28", "boot", "do")
    check("start: the same key twice, in capitals", a.key_files(), {NEW: KEY1})
    place(a, {NEW: KEY1, OLD: KEY2})                        # version 0.9.0 was put back for a while and made its own key
    r = a.go("sdk=28", "boot", "do", INFO, "do", "key")
    check("start: a key that version 0.9.0 made meanwhile: both stay", (r[2], a.key_files()), ("key 6 found 6", {NEW: KEY1, OLD: KEY2}))
    prog = a.put(os.path.join(os.path.dirname(a.dir), "prog.kr"), "fn main() { println(1) }\n")
    for what, files in (("a file in the way of the folder", {"signing": "x"}), ("closed", {"signing/x": "x"})):
        if what == "closed" and os.getuid() == 0: continue
        place(a, {OLD: KEY1, **files})
        if what == "closed": os.chmod(a.dir + "/signing", 0o500)
        r = a.go("sdk=28", "boot", "do", "start", f"tab=main.kr={prog}", APK, "do", "state", "con")
        left = a.key_files()
        if what == "closed": os.chmod(a.dir + "/signing", 0o700)
        check(f"start: {what}: the old key goes on signing", (r[2] if what == "closed" else "run 2 exit 0", left, NOTICE in r), ("run 2 exit 0", {OLD: KEY1}, False))
    check("start: nothing runs before it", a.go("boot", "start", RUN, APK, RESTORE, "do", "do"), ["job 6 busy 0", "job 0 busy 0"])
    a.reset()


def key_crash(a):
    """Ends the process at every single change of a file. No key value may be lost, and none made unasked."""
    prog = a.put(os.path.join(os.path.dirname(a.dir), "prog.kr"), "fn main() { println(1) }\n")
    start = ("start", f"tab=main.kr={prog}")
    k = KEPT + "old"
    cases = {
        "the move": ({OLD: KEY1}, ("boot", "do")),
        "both the same": ({OLD: KEY1, NEW: KEY1}, ("boot", "do")),
        "the first export": ({}, (*start, APK, "do")),
        "the first export, part of a key left": ({STAGE: KEY2[:20]}, (*start, APK, "do")),
        "RESTORE": ({NEW: KEY1}, (RESTORE, "do")),
        "RESTORE, not moved yet": ({OLD: KEY1}, (RESTORE, "do")),
        "RESTORE, the copy exists": ({NEW: KEY1, k + "01": KEY1[:9], k + "02": KEY1}, (RESTORE, "do")),
        "RESTORE, no key": ({}, (RESTORE, "do")),
        "RESTORE, a damaged key": ({NEW: KEY1[:20], k + "01": KEY2}, (RESTORE, "do")),
        "NEW KEY": ({OLD: KEY1[:20]}, (NEWKEY, "do")),
        "NEW KEY after one of version 0.9.0 that did not finish": ({"no_backup/apk-signing.bad01": KEY1[:20]}, (NEWKEY, "do")),
        "USE KEY 1": ({OLD: KEY1, NEW: KEY2}, ("req=1", PICK, "do")),
        "USE KEY 2": ({OLD: KEY1, NEW: KEY2}, ("req=2", PICK, "do")),
        "USE KEY 2, the other one damaged": ({OLD: KEY1, NEW: KEY2[:30]}, ("req=2", PICK, "do")),
        "PREVIOUS KEY": ({NEW: KEY1, k + "01": KEY2}, ("req=3", PICK, "do", "req=4", PICK, "do")),
        "PREVIOUS KEY, no key": ({k + "01": KEY2}, ("req=3", PICK, "do", "req=4", PICK, "do")),
        "the old outputs": ({OLD: KEY1}, ("boot", "do")),
    }
    vals = lambda b: {t.strip().lower() for p, t in b.key_files().items() if good(t) and p != STAGE}
    jobs = [(name, sdk) for name in cases for sdk in (27, 28)]

    def one(b, job):
        files, steps = cases[job[0]]
        sdk, bad, n, rc, lost = f"sdk={job[1]}", [], 0, 77, []
        while rc == 77 and n < 200:
            n += 1
            place(b, {**files, MARK: ""})
            if job[0] == "the old outputs": b.put("ide_out.elf", "x")
            before, was = vals(b), b.go("key")[0][-1]
            r = b.go(sdk, f"crash={n}", *steps)
            rc = r[0] if r and isinstance(r[0], int) else 0
            mid = vals(b)
            if not before <= mid: bad.append((n, "lost", before - mid))
            found = b.go(sdk, "key")[0][-1]
            now = {t.strip() for p, t in b.key_files().items() if p in (OLD, NEW)}
            if b.copied() and now - {t for p, t in files.items() if p in (OLD, NEW)} - ({KEY3} if job[0].startswith("RESTORE") else set()): bad.append((n, "marked as copied", now))
            r = b.go(sdk, "boot", "do", *start, APK, "do", "state", "con")
            if not mid <= vals(b): bad.append((n, "lost after the next start", b.key_files()))
            if was != "1" and (NOTICE in r or vals(b) != mid): bad.append((n, "a new key unasked", r))
            if found == "1" and NOTICE not in r: bad.append((n, "a new key without its notice", r))
            if rc == 77 and was == "1" and APK in steps and NOTICE not in r: lost.append(n)
            if os.path.exists(os.path.join(b.dir, MADE)) and NOTICE in r: bad.append((n, "the notice stays", MADE))
            if STAGE in b.key_files(): bad.append((n, "left", STAGE))
            if r[2] == "run 2 exit 0":
                if job[1] >= 28 and NEW not in b.keys(): bad.append((n, "not in its place", b.key_files()))
            elif found not in "367" : bad.append((n, "no export", r))
        # The last change of all removes the mark of the notice, after its text is out
        bad += [(m, "the notice of the new key is lost") for m in lost if m != n - 1]
        return n, rc, bad[:3]

    points = 0
    for (name, sdk), (n, rc, bad) in zip(jobs, parallel(a, jobs, one)):
        check(f"crash: {name}, API {sdk}: at each of {n - 1} points", (rc, bad), (0, []))
        points += n - 1
    check("crash: there were many points", points > 200)


def key_panel(a):
    """PREVIOUS KEY, the reminder, and what is left in memory."""
    k, tmp = KEPT + "old", os.path.dirname(a.dir)
    place(a, {NEW: KEY1, k + "02": KEY2, k + "05": KEY3, k + "07": KEY1.upper(), k + "08": KEY2[:20], k + "99": "%064x" % 77})
    look = ("req=3", PICK, "do", "earlier")
    r = [l for l in a.go("sdk=28", *look * 4) if not l.startswith("job")]
    check("previous: NEXT shows each one that is good and not in use, and begins again",
          r, [x for n, t in ((99, "%064x" % 77), (5, KEY3), (2, KEY2), (99, "%064x" % 77)) for x in (f"earlier {n}", info(t, tmp))])
    before = len(a.keys())
    for _ in range(3): r = a.go("sdk=28", *look, *look, "req=4", PICK, "do", "state", "con")
    check("previous: there and back adds one file at most", ("run 2 exit 0" in r, len(a.keys()) - before), (True, 0))
    for files, want in (({NEW: KEY1}, 0), ({NEW: KEY1, k + "01": KEY1[:20]}, 0), ({NEW: KEY1, KEPT + "bad01": KEY2}, 0), ({NEW: KEY1, OLD: KEY2, k + "01": KEY3}, 0), ({k + "01": KEY3}, 1)):
        place(a, files)
        check(f"previous: {list(files)}", a.go("sdk=28", *look)[1], f"earlier {want}")
    one = os.path.join(tmp, "one.elf")
    place(a, {NEW: KEY1, k + "01": KEY2})
    check("previous: krc fails", a.go("sdk=28", *look, elf=one)[1:], ["earlier 101", ""])

    # The two keys, as the panel gets them
    for files, two in (({OLD: KEY1, NEW: KEY2}, 3), ({OLD: KEY1, NEW: "x"}, 2), ({OLD: "x", NEW: KEY2}, 1)):
        place(a, files)
        r = a.go("sdk=28", INFO, "do", "facts", "key", "fp2")
        check(f"two keys: {two}", (r[1], r[2], r[3:]), (f"copied 0 may 0 big 0 mark 1 kept 0 two {two}", "key 6 found 6", [info(KEY2, tmp) if two & 1 else "", info(KEY1, tmp) if two & 2 else ""]))
    place(a, {OLD: KEY1, NEW: KEY2})
    r = a.go("sdk=28", "req=2", PICK, "do", "con")
    check("two keys: the console", r[1:], ["SIGNING KEY CHANGED", "Certificate SHA-256:", info(KEY1, tmp), "The other key is kept: RESTORE > PREVIOUS KEY.", "If an app does not update, go back with PREVIOUS KEY."])

    # The reminder: until the key in use was copied
    prog = a.put(os.path.join(tmp, "prog.kr"), "fn main() { println(1) }\n")
    export = ("start", f"tab=main.kr={prog}", APK, "do", "con")
    weak, strong = "Keep a copy of your signing key (FILES > SIGNING KEY).", "Not backed up: copy your signing key now (FILES > SIGNING KEY)."
    for sdk in (22, 27, 28):
        for backup in (0, 1):
            place(a, {NEW if sdk >= 28 else OLD: KEY1})
            r = a.go(f"sdk={sdk}", f"backup={backup}", "boot", "do", "facts", *export, "facts")
            may = int(sdk >= 28 and backup)
            check(f"reminder: API {sdk}, backup {backup}", (r[1][-len(" mark 1 kept 0 two 0"):], [l for l in r if l in (weak, strong)], r[-1]), (" mark 1 kept 0 two 0", [weak if may else strong], f"copied 0 may {may} big 0 mark 1 kept 0 two 0"))
    place(a, {NEW: KEY1})
    r = a.go("sdk=28", "noclip", BACKUP, "status")
    check("reminder: the clipboard refused", (r, a.copied()), (["THE KEY COULD NOT BE COPIED"], False))
    r = a.go("sdk=28", INFO, "do", BACKUP, "facts")
    check("reminder: BACK UP ends it", (r[-1], a.copied()), ("copied 1 may 0 big 0 mark 0 kept 0 two 0", True))
    r = a.go("sdk=28", "boot", "do", "facts", *export)
    check("reminder: and it stays away", (r[1], weak in r or strong in r), ("copied 1 may 0 big 0 mark 0 kept 0 two 0", False))
    r = a.go("sdk=28", RESTORE, "do", "facts")
    check("reminder: none after RESTORE", r[1], "copied 1 may 0 big 0 mark 0 kept 1 two 0")
    r = a.go("sdk=28", *look, "req=4", PICK, "do", "facts")
    check("reminder: again after PREVIOUS KEY", r[-1], "copied 0 may 0 big 0 mark 1 kept 1 two 0")
    check("reminder: the mark's permissions", (a.go("sdk=28", BACKUP)[0][:6], os.stat(os.path.join(a.dir, MARK)).st_mode & 0o777, os.path.getsize(os.path.join(a.dir, MARK))), ("copied", 0o600, 0))
    if os.getuid() != 0:
        for sdk in (28, 37):
            place(a, {OLD: KEY1})
            os.chmod(a.dir, 0o500)
            r = a.go(f"sdk={sdk}", "backup=1", "boot", "do", "facts", *export, "facts")
            os.chmod(a.dir, 0o700)
            check(f"reminder: API {sdk}: the key could not be moved: not in the backup", (a.keys(), r[1], strong in r, r[-1]),
                  ([OLD], "copied 0 may 0 big 0 mark 1 kept 0 two 0", True, "copied 0 may 0 big 0 mark 1 kept 0 two 0"))
    place(a, {OLD: KEY1, MARK: ""})
    a.go("sdk=28", "boot", "do")
    check("reminder: the move keeps the mark", (a.keys(), a.copied()), ([NEW], True))
    a.reset()
    check("reminder: no key, no mark", a.go("sdk=28", "boot", "do", "facts")[1], "copied 0 may 0 big 0 mark 0 kept 0 two 0")

    # The mark of a notice that was not shown: a key that the user chose afterwards was not made by the export
    for what, files, steps in (("RESTORE", {OLD: KEY1}, (RESTORE, "do")), ("NEW KEY", {OLD: "damaged"}, (NEWKEY, "do")), ("USE KEY 2", {OLD: KEY1, NEW: KEY2}, ("req=2", PICK, "do"))):
        place(a, {**files, MADE: ""})
        r = a.go("sdk=28", *steps, *export)
        check(f"notice: none after {what}", (NOTICE in r, os.path.exists(os.path.join(a.dir, MADE)), "SIGNED ANDROID APK BUILT ON DEVICE!" in r), (False, False, True))
    place(a, {OLD: KEY1, MADE: ""})
    r = a.go("sdk=28", *export)
    check("notice: a mark that is left shows it once, with the fingerprint", (NOTICE in r, info(KEY1, tmp) in r, os.path.exists(os.path.join(a.dir, MADE)), NOTICE in a.go("sdk=28", *export)), (True, True, False, False))

    # A file that cannot be read: BACK UP copies the one that can, and the reminder stays
    place(a, {OLD: KEY1, NEW: None})
    r = a.go("sdk=28", INFO, "do", "key", "facts", BACKUP, "status", "facts")
    check("unreadable: BACK UP copies the good file", r[1:], ["key 5 found 5", "", "copied 0 may 0 big 0 mark 1 kept 0 two 2", "copied, secret 1", KEY1, "COPIED THE KEY FILE THAT CAN BE READ: KEEP IT SAFE", "copied 0 may 0 big 0 mark 1 kept 0 two 2"])
    check("unreadable: and does not count as a copy of the key in use", a.copied(), False)
    place(a, {OLD: None, NEW: KEY2})
    check("unreadable: the other way round", a.go("sdk=28", INFO, "do", "facts", BACKUP)[1:4], ["copied 0 may 0 big 0 mark 1 kept 0 two 1", "copied, secret 1", KEY2])
    place(a, {OLD: None, NEW: "damaged"})
    check("unreadable: nothing good to copy", a.go("sdk=28", INFO, "do", "facts", BACKUP, "status")[1:], ["copied 0 may 0 big 0 mark 1 kept 0 two 0", "THE KEY COULD NOT BE COPIED"])

    # No key text is left in memory by what handles it
    for what, steps in (("look", (INFO, "do")), ("BACK UP", ("noclip", BACKUP)), ("RESTORE", (RESTORE,)), ("RESTORE, done", (RESTORE, "do")), ("start", ("boot", "do")),
                        ("export", (*export[:-1],)), ("PREVIOUS KEY", ("req=3", PICK, "do", "req=4", PICK, "do"))):
        for n, t in (("1", KEY1), ("2", KEY2), ("3", KEY3)):
            place(a, {OLD: KEY1, k + "01": KEY2})
            check(f"memory: {what} leaves no key ({n})", a.go("sdk=28", *steps, f"wiped={t}")[-1], "left 0")
    place(a, {STAGE: KEY3, OLD: KEY1[:20], **{KEPT + f"bad{n:02}": "x" for n in range(1, 100)}})
    check("memory: nor does a RESTORE that is refused", a.go("sdk=28", f"install={KEY3}"), ["left 0"])
    r = a.go("sdk=28", RESTORE, "do", "con")
    check("RESTORE: no number is free for the key that is here", r[1:], ["error: the key that is here could not be kept; nothing was changed"])
    place(a, {OLD: KEY1, NEW: KEY2})
    for t in (KEY1, KEY2): check("memory: nor does a look at the two places", a.go(f"find={t}")[-1], "left 0")
    for t in (KEY1, KEY2): check("memory: nor does the choice between two", a.go("sdk=28", "req=2", PICK, "do", f"wiped={t}")[-1], "left 0")
    a.reset()


def key_room(a):
    """The size that Android's backup would have."""
    size = lambda: a.go("size")[0]
    check("room: nothing", size(), "size 0")
    a.put("std/a.kr", "x" * 5000); a.put("_kyrbis_apk_entry.kr", "x" * 5000)
    check("room: what is not backed up", size(), "size 0")
    a.put("main.kr", "x" * 100); a.put("sub/std/b.kr", "x" * 10); a.put("sub/_kyrbis_apk_entry.kr", "y"); a.put(".hidden", "zz")
    check("room: the rest, and 1536 for each name", size(), f"size {113 + 6 * 1536}")
    big = os.path.join(a.dir, "big")
    open(big, "w").close()
    os.truncate(big, 1 << 30)
    os.symlink(big, os.path.join(a.files, "link"))
    check("room: a link is not followed", size(), f"size {113 + 7 * 1536}")
    d = "/".join("d" * 200 for _ in range(4))
    a.put(d + "/deep.kr", "12345")
    check("room: long paths", size(), f"size {118 + 12 * 1536}")
    prog = a.put(os.path.join(os.path.dirname(a.dir), "prog.kr"), "fn main() { println(1) }\n")
    for over in (0, 1):
        a.reset()
        a.put(os.path.join(a.dir, NEW), KEY1)
        a.put("d/data", "")
        os.truncate(os.path.join(a.files, "d/data"), 24 * 1024 * 1024 - 2 * 1536 + over)
        for sdk in (22, 23, 28):
            r = a.go(f"sdk={sdk}", "backup=1", INFO, "do", "facts")
            check(f"room: {'over' if over else 'just'} 24 MB, API {sdk}", r[1], f"copied 0 may {int(sdk == 28 and not over)} big {int(over and sdk >= 23)} mark 1 kept 0 two 0")
    a.put(os.path.join(a.dir, NEW), KEY1)
    r = a.go("sdk=28", "backup=1", "start", f"tab=main.kr={prog}", APK, "do", "con")
    check("room: said after an export", ("TOO BIG FOR ANDROID'S BACKUP: over 24 MB of projects." in r, "Not backed up: copy your signing key now (FILES > SIGNING KEY)." in r), (True, True))
    a.reset()


def old_outputs(a):
    """What version 0.9.0 left between the projects."""
    prog = lambda n: a.put(os.path.join(os.path.dirname(a.dir), "prog.kr"), f'fn main() -> u64 {{ u64 app_name = "{n}"; return 0 }}\n')
    place(a, {OLD: KEY1})
    for n in ("First App", "Second", "Third"): a.go("start", f"tab=main.kr={prog(n)}", APK, "do")
    names = sorted(os.listdir(a.out))
    made = {n: open(os.path.join(a.out, n), "rb").read() for n in names}
    put = lambda n, b: (os.makedirs(os.path.dirname(os.path.join(a.files, n)), exist_ok=True), open(os.path.join(a.files, n), "wb").write(b))
    first, second, third = names
    z = zipfile.ZipFile(os.path.join(a.out, first))
    for how, name in ((zipfile.ZIP_DEFLATED, "packed"), (zipfile.ZIP_STORED, "order")):
        with zipfile.ZipFile(os.path.join(a.dir, name), "w") as w:
            if name == "order": w.writestr("a", "x")
            w.writestr("AndroidManifest.xml", z.read("AndroidManifest.xml"), how, 0)     # level 0: its text is there as it is
    shutil.rmtree(a.nb + "/out")
    put(first, made[first]); put("ide_out.elf", b"x")
    put(third, made[third]); os.makedirs(a.nb + "/out"); open(a.nb + "/out/" + third, "w").write("another")
    stay = {"other.apk": made[first], "x.apk": b"PK\3\4", "sub/" + second: made[second], "Secant.apk": made[second], "notes.txt": b"x", third: made[third]}
    for n, b in stay.items(): put(n, b)
    os.symlink(os.path.join(a.files, "sub", second), os.path.join(a.files, second))
    a.go("boot", "do")
    here = sorted(os.path.relpath(os.path.join(d, n), a.files) for d, _, fs in os.walk(a.files) for n in fs if not n.endswith(".kr"))
    check("outputs: only Kyrbis's own APKs are moved, and only where there is none", (here, sorted(os.listdir(a.nb + "/out")), open(a.nb + "/out/" + third).read(), open(a.nb + "/out/" + first, "rb").read() == made[first]),
          (sorted([*stay, second]), [first, third], "another", True))
    for name in ("packed", "order"):
        put(first, open(os.path.join(a.dir, name), "rb").read())
        os.path.exists(a.nb + "/out/" + first) and os.remove(a.nb + "/out/" + first)
        a.go("boot", "do")
        check(f"outputs: an APK that krc did not write stays ({name})", (os.path.exists(os.path.join(a.files, first)), os.listdir(a.nb + "/out")), (True, [third]))
    a.reset()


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
           fn_new_str=167, fn_get_ulen=168, fn_get_utf=169, fn_rel_utf=170, fn_new_barr=176, fn_set_breg=208, fn_exc_check=228)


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
