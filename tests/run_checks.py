#!/usr/bin/env python3
"""Host checks for the token scanner and the ELF check: `make check` (Linux x86_64, needs only krc)."""
import os, shutil, struct, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KRC = os.environ.get("KRC", "krc")
STD = os.path.abspath(os.environ.get("KRC_STD", os.path.join(ROOT, "../KernRift/std")))
fails = 0
total = 0


def check(name, got, want):
    global fails, total
    total += 1
    if got != want:
        fails += 1
        print(f"FAIL {name}\n  want {want!r}\n  got  {got!r}")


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
        elf(tmp, run)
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
    key_store(tmp)


def loader(tmp, out, good):
    """The whole loader, as an ARM64 program under qemu: it starts the program above and catches its output."""
    if not shutil.which("qemu-aarch64"):
        print("SKIPPED: the loader rows need qemu-aarch64")
        return
    host = os.path.join(tmp, "host")
    build("loader_host.kr", "arm64", host)
    go = lambda f, *a: subprocess.run(["qemu-aarch64", host, f, *a], capture_output=True, timeout=60)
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
    for n, want in ((b"a\xffb", b"ab"), (b"a\xce", b"a"), (b"\xe5\x86", b"MyApp"), (b"a\x7f/\\b\tc", b"abc")):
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
    for w in ("720", "1280", "2400"):
        r = run("ui", w)
        check(f"key panel, {w} wide", (r.stdout, r.returncode), (b"ok\n", 0))


def key_store(tmp):
    """Making, checking, replacing and copying the key, with krc itself as an ARM64 program."""
    src = os.path.join(os.path.dirname(STD), "src/main.kr")
    if not shutil.which("qemu-aarch64") or not os.path.exists(src):
        print("SKIPPED: the key file rows need qemu-aarch64 and the KernRift source beside std/")
        return
    host, kelf = os.path.join(tmp, "khost"), os.path.join(tmp, "krc.elf")
    build("key_host.kr", "arm64", host)
    krc("--arch=arm64", "--target=android", src, "-o", kelf)
    app = os.path.join(tmp, "app")
    files, nb = os.path.join(app, "files"), os.path.join(app, "no_backup")
    os.makedirs(files)
    key, new = os.path.join(nb, "apk-signing.key"), os.path.join(nb, "apk-signing.new")

    def go(*steps, elf=kelf):
        r = subprocess.run(["qemu-aarch64", host, elf, files, *steps], capture_output=True, timeout=120)
        return r.stdout.decode().splitlines() if r.returncode == 0 else [r.returncode]

    def info(path):                            # what the krc of this machine says about the key
        r = subprocess.run([KRC, "--apk-key-info=" + path], capture_output=True, timeout=60)
        return r.stdout.decode().strip()

    def clip(text):
        open(os.path.join(files, "clip"), "w").write(text)

    check("key store: no key", go("x", "b"), ["exists 0", "none"])
    fp = go("m")
    first = open(key).read()
    check("key store: made", (fp, len(first), os.listdir(nb)), ([info(key)], 65, ["apk-signing.key"]))
    check("key store: only for the user", (os.stat(key).st_mode & 0o777, os.stat(nb).st_mode & 0o777), (0o600, 0o700))
    check("key store: used again", go("x", "i", "b"), ["exists 1", "state 2", *fp, first.strip()])

    other = "%064X" % 0x1234567890ABCDEF
    for what, bad in (("zero", "0" * 64), ("too large", "f" * 64)):
        clip(bad)
        r = go("i", "t", "i")
        check(f"key store: {what} refused, fingerprint kept", (r[2], r[3][:37], r[-1]),
              ("run state 3", "error: this is not a usable signing k", *fp))
        check(f"key store: {what}: the old key is untouched", (open(key).read(), os.listdir(nb)), (first, ["apk-signing.key"]))
    clip(other)
    r = go("t", "i", "b")
    ofp = info(key)
    check("key store: restored", (r[:4], r[-1], open(key).read(), os.listdir(nb)),
          (["run state 2", "SIGNING KEY RESTORED", "Certificate SHA-256:", ofp], other, other + "\n", ["apk-signing.key"]))
    check("key store: another key, another identity", ofp != fp[0] and len(ofp) == 64, True)

    open(new, "w").write("left from a crash")
    os.remove(key)
    check("key store: a half-written file from a crash does no harm", (go("x", "m")[0], os.listdir(nb)), ("exists 0", ["apk-signing.key"]))
    saved = open(key).read()
    open(key, "w").write(saved[:40])
    check("key store: a damaged key is not used", go("i", "b"), ["state 3", "", "none"])
    open(key, "w").write(saved)
    if os.getuid() != 0:
        os.chmod(key, 0)
        check("key store: an unreadable key is not a missing one", go("x"), ["exists 2"])
        os.chmod(key, 0o600)
        os.chmod(nb, 0o500)
        check("key store: folder not writable", (go("t"), open(key).read()), (["not staged"], saved))
        os.chmod(nb, 0o700)
    broken = os.path.join(tmp, "broken.elf")
    open(broken, "wb").write(open(kelf, "rb").read()[:5000])
    os.remove(key)
    r = go("m", "x", elf=broken)
    check("key store: krc does not start", (r[0][:36], r[-1], os.listdir(nb)), ("error: this program was not started:", "exists 0", []))


def fork_build(tmp):
    """The Android shell still compiles with the loader and the wrapper code in it."""
    krc("--emit=so", "--arch=arm64", "--target=android", os.path.join(ROOT, "src/main_ide_apk.kr"),
        "-o", os.path.join(tmp, "ide.so"))


main()
