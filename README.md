<p align="center">
  <img src="assets/banner.jpg" alt="Kyrbis" width="760">
</p>

# Kyrbis

**Kyrbis** (*κύρβις* — ancient Athenian inscribed law tablet) is a zero-dependency, native cross-platform IDE written in 100% pure [KernRift](https://github.com/Heniokhos-Systems/KernRift).

No Electron, no Qt, no GTK, no `libX11`, no MSVC/MinGW, no Gradle, no Java, no Android SDK/NDK, no Xcode. Every platform shell is compiled directly from a single `krc` binary.

## Targets & Binary Sizes

| Target | Output | Size | Backend |
| :--- | :--- | :--- | :--- |
| Linux x86_64 | `kyrbis` | ~161 KB | Raw X11 wire protocol (zero `libX11`) + ApexSans software rasterizer |
| Linux ARM64 | `kyrbis_arm64` | ~148 KB | Raw X11 wire protocol + ApexSans software rasterizer |
| Windows x86_64 | `kyrbis.exe` | ~162 KB | Direct Win32 GDI + OS clipboard (zero CRT/SDK) |
| macOS Apple Silicon (ARM64) | `kyrbis_macos_arm64` | ~146 KB | Self-signed Mach-O (`LC_CODE_SIGNATURE` + `DYLD_CHAINED_FIXUPS`) + `Cocoa`/`CALayer` via `objc_msgSend` |
| Android ARM64 | `Kyrbis.apk` | ~1.8 MB | `ANativeWindow` + bundled `krc_arm64.elf` + `std/*.kr` + SELinux-compliant PIE sandbox + on-device APK export |

## Features

- Multi-file tabs (up to 12 open tabs, 512 KiB each) + recursive project explorer (`.kr`, `Makefile`, `.md`, `.sh`, `.txt`, `.json`, `.toml`, `.yml`, `.c`, `.h`, up to 128 files) + mouse-draggable sidebar & console splitters + draggable scrollbar with diagnostic tick marks
- File management: create named file (`Ctrl+N`), rename (`F2`), delete, open project directory (`Ctrl+O`), save all (`Ctrl+S`), fuzzy Quick Open (`Ctrl+P`)
- Editing: syntax highlighting, inline autocomplete (`Ctrl+Space`), auto-close pairs (`()`, `{}`, `[]`, `""`) + smart indent & matching bracket highlight, editor zoom (`Ctrl+=` / `Ctrl+-` / `Ctrl+0` / `Ctrl+Wheel`), comment toggle (`Ctrl+/`), duplicate line (`Ctrl+Shift+D`), delete line (`Ctrl+Shift+K`), move line (`Alt+Up`/`Alt+Down`), word jump/delete (`Ctrl+Left`/`Right`/`Backspace`), `PageUp`/`PageDown`, `Ctrl+Home`/`End`, undo/redo (`Ctrl+Z`/`Ctrl+Y`), selection + OS clipboard (`Ctrl+A`/`C`/`X`/`V`)
- Navigation & Diagnostics: Symbol Outline (`Ctrl+Shift+O`), Find (`Ctrl+F`) with live viewport match highlights + `F3`/`Shift+F3` stepping, Find & Replace All (`Ctrl+H`, `old->new`), Project-wide Search (`Ctrl+Shift+F`), Go-to-Line (`Ctrl+G`), Go-to-Definition (`F12` / `Ctrl+D`), multi-diagnostic error/warning gutter markers + underlines (`F8` / `Shift+F8`), clickable `<file>:<line>:` console rows
- One-click compile & run (`Ctrl+R`), `Makefile` build (`Ctrl+Shift+R`), and standalone APK export (`Ctrl+B` / `[APK]`)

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
