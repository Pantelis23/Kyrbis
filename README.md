<p align="center">
  <img src="assets/banner.jpg" alt="Kyrbis" width="760">
</p>

# Kyrbis

**Kyrbis** (*κύρβις* — ancient Athenian inscribed law tablet) is a zero-dependency, native cross-platform IDE written in 100% pure [KernRift](https://github.com/Heniokhos-Systems/KernRift).

No Electron, no Qt, no GTK, no `libX11`, no MSVC/MinGW, no Gradle, no Java, no Android SDK/NDK, no Xcode. Every platform shell is compiled directly from a single `krc` binary.

## Targets & Binary Sizes

| Target | Output | Size | Backend |
| :--- | :--- | :--- | :--- |
| Linux x86_64 | `kyrbis` | ~192 KB | Raw X11 wire protocol + native X11 `CLIPBOARD` (zero `libX11`, zero `xclip`/`xsel`) + scaled ApexSans rasterizer |
| Linux ARM64 | `kyrbis_arm64` | ~173 KB | Raw X11 wire protocol + native X11 `CLIPBOARD` + scaled ApexSans rasterizer |
| Windows x86_64 | `kyrbis.exe` | ~194 KB | Direct Win32 GDI + OS clipboard (`--minimal-imports`: `kernel32.dll` only, zero CRT/SDK) |
| macOS Apple Silicon (ARM64) | `kyrbis_macos_arm64` | ~178 KB | Self-signed Mach-O (`LC_CODE_SIGNATURE` + `DYLD_CHAINED_FIXUPS`) + `Cocoa`/`CALayer` via `objc_msgSend` |
| Android ARM64 | `Kyrbis.apk` | ~1.1 MB | `ANativeWindow` (`libandroid.so` + `libc.so` only) + DEFLATE-compressed `krc_arm64.elf` & `std/*.kr` + SELinux-compliant PIE sandbox + on-device APK export |

## Features

- **Workspace & Layout:** Multi-file tabs (up to 12 open tabs, 512 KiB each), recursive project explorer (`.kr`, `Makefile`, `.md`, `.sh`, `.txt`, `.json`, `.toml`, `.yml`, `.c`, `.h`, up to 128 files), Git sidebar badges (`M`/`?`) + gutter diff bars, mouse-draggable sidebar & console splitters, draggable scrollbar with diagnostic tick marks, persistent settings (`~/.config/kyrbis.conf`)
- **File Management:** Create named file (`Ctrl+N`), rename (`F2`), delete, open project directory (`Ctrl+O`), save all (`Ctrl+S`), fuzzy Quick Open (`Ctrl+P`), tab switch (`Ctrl+Tab`)
- **Editing:** Syntax highlighting, inline autocomplete (`Ctrl+Space`), auto-close pairs (`()`, `{}`, `[]`, `""`) + smart indent & matching bracket highlight, editor zoom (`Ctrl+=` / `Ctrl+-` / `Ctrl+0` / `Ctrl+Wheel`), word-wrap toggle (`Alt+Z`), block indent/outdent (`Tab`/`Shift+Tab`), comment toggle (`Ctrl+/`), duplicate line (`Ctrl+Shift+D`), delete line (`Ctrl+Shift+K`), move line (`Alt+Up`/`Alt+Down`), word jump/delete (`Ctrl+Left`/`Right`/`Backspace`), `PageUp`/`PageDown`, `Ctrl+Home`/`End`, double/triple-click select, undo/redo (`Ctrl+Z`/`Ctrl+Y`), OS clipboard (`Ctrl+A`/`C`/`X`/`V`)
- **Navigation & Diagnostics:** Symbol Outline (`Ctrl+Shift+O`), Find (`Ctrl+F`) with live viewport match highlights + `F3`/`Shift+F3` stepping, Find & Replace All (`Ctrl+H`, `old->new`), Project-wide Search (`Ctrl+Shift+F`), Go-to-Line (`Ctrl+G`), Go-to-Definition (`F12` / `Ctrl+D`), multi-diagnostic error/warning gutter markers + underlines (`F8` / `Shift+F8`), clickable `<file>:<line>:` console rows
- **Build & On-Device Android Export:** One-click compile & run (`Ctrl+R`), `Makefile` build (`Ctrl+Shift+R`), toolbar Target Switcher (`Ctrl+T`), and standalone signed APK export (`Ctrl+B` / `[APK]`). On Android, Kyrbis includes a mobile edit action bar (`SEL`/`ALL`/`CPY`/`CUT`/`PST`/`UND`/`RDO`/`FND`/`Z-`/`Z+`), auto-wraps CLI `fn main()` programs in an interactive stdin/stdout `NativeActivity` terminal, publishes built APKs to `Downloads/Kyrbis/<AppName>.apk` via `MediaStore`, and reads `u64 app_name = "..."` for the APK label, package ID, filename, and terminal title (defaulting to `MyApp`)

## Build

Requires `krc` ([KernRift](https://github.com/Heniokhos-Systems/KernRift) `main` / `v2.12.0+` with `--emit=apk`, `--apk-asset=`, and macOS `LC_CODE_SIGNATURE`) in `PATH`:

```bash
make linux        # Linux x86_64 -> ./kyrbis
make linux-arm64  # Linux ARM64  -> ./kyrbis_arm64
make win          # Windows x64  -> ./kyrbis.exe
make macos        # macOS ARM64  -> ./kyrbis_macos_arm64
make apk          # Android APK  -> ./Kyrbis.apk (set KERNRIFT_DIR=../KernRift)
make all          # All 5 targets
```

## License

Licensed under the **Apache License, Version 2.0** — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
