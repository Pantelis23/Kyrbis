<p align="center">
  <img src="assets/banner.jpg" alt="Kyrbis" width="760">
</p>

# Kyrbis

**Kyrbis** (*κύρβις* — ancient Athenian inscribed law tablet) is a zero-dependency, native cross-platform IDE written in 100% pure [KernRift](https://github.com/Heniokhos-Systems/KernRift).

No Electron, no Qt, no GTK, no `libX11`, no MSVC/MinGW, no Gradle, no Java, no Android SDK/NDK, no Xcode. Every platform shell is compiled directly from a single `krc` binary.

## Targets & Binary Sizes

| Target | Output | Size | Backend |
| :--- | :--- | :--- | :--- |
| Linux x86_64 | `kyrbis` | ~218 KB | Raw X11 wire protocol + native X11 `CLIPBOARD` (zero `libX11`, zero `xclip`/`xsel`) + scaled ApexSans rasterizer |
| Linux ARM64 | `kyrbis_arm64` | ~201 KB | Raw X11 wire protocol + native X11 `CLIPBOARD` + scaled ApexSans rasterizer |
| Windows x86_64 | `kyrbis.exe` | ~220 KB | Direct Win32 GDI + OS clipboard (`--minimal-imports`: `kernel32.dll` only, zero CRT/SDK) |
| macOS Apple Silicon (ARM64) | `kyrbis_macos_arm64` | ~211 KB | Self-signed Mach-O (`LC_CODE_SIGNATURE` + `DYLD_CHAINED_FIXUPS`) + `Cocoa`/`CALayer` via `objc_msgSend` |
| Android ARM64 | `Kyrbis.apk` | ~1.1 MB | Stride-aware zero-copy `ANativeWindow` (`6.7 MB` total PSS / `2.5 MB` native heap on Android 5.1.1; `libandroid.so` + `libc.so` only) + bundled `krc_arm64.elf` & `std/*.kr` + interactive program runner (a child process, not a sandbox) + on-device APK export (Android 5.1–17) |

## Features

- **Workspace & Layout:** Multi-file tabs (up to 12 open tabs, 512 KiB each), recursive project explorer (`.kr`, `Makefile`, `.md`, `.sh`, `.txt`, `.json`, `.toml`, `.yml`, `.c`, `.h`, up to 128 files), Git sidebar badges (`M`/`?`) + gutter diff bars, mouse-draggable sidebar & console splitters, draggable scrollbar with diagnostic tick marks, persistent settings (`~/.config/kyrbis.conf`)
- **File Management:** Create named file (`Ctrl+N`), rename (`F2`), delete, open project directory (`Ctrl+O`), save all (`Ctrl+S`), fuzzy Quick Open (`Ctrl+P`), tab switch (`Ctrl+Tab`)
- **Editing:** Syntax highlighting, inline autocomplete (`Ctrl+Space`), auto-close pairs (`()`, `{}`, `[]`, `""`) + smart indent & matching bracket highlight, editor zoom (`Ctrl+=` / `Ctrl+-` / `Ctrl+0` / `Ctrl+Wheel`), word-wrap toggle (`Alt+Z`), block indent/outdent (`Tab`/`Shift+Tab`), comment toggle (`Ctrl+/`), duplicate line (`Ctrl+Shift+D`), delete line (`Ctrl+Shift+K`), move line (`Alt+Up`/`Alt+Down`), word jump/delete (`Ctrl+Left`/`Right`/`Backspace`), `PageUp`/`PageDown`, `Ctrl+Home`/`End`, double/triple-click select, undo/redo (`Ctrl+Z`/`Ctrl+Y`), OS clipboard (`Ctrl+A`/`C`/`X`/`V`)
- **Navigation & Diagnostics:** Symbol Outline (`Ctrl+Shift+O`), Find (`Ctrl+F`) with live viewport match highlights + `F3`/`Shift+F3` stepping, Find & Replace All (`Ctrl+H`, `old->new`), Project-wide Search (`Ctrl+Shift+F`), Go-to-Line (`Ctrl+G`), Go-to-Definition (`F12` / `Ctrl+D`), multi-diagnostic error/warning gutter markers + underlines (`F8` / `Shift+F8`), clickable `<file>:<line>:` console rows
- **Interactive Terminal & On-Device Android Export:** One-click compile & run (`Ctrl+R` / `[RUN >]`) with a live bidirectional stdin/stdout bottom terminal (`STOP` / `Ctrl+C` + mobile keyboard-aware terminal lift), `Makefile` build (`Ctrl+Shift+R`), toolbar Target Switcher (`Ctrl+T`), and standalone v1+v2 signed APK export (`Ctrl+B` / `[APK]`). On Android, Kyrbis includes a mobile edit action bar (`SEL`/`ALL`/`CPY`/`CUT`/`PST`/`UND`/`RDO`/`FND`/`Z-`/`Z+`), exposes an editable `apk_wrapper.kr` tab controlled by `const u64 apk_wrapper = 1|0`, publishes built APKs to `Downloads/Kyrbis/<AppName>.apk` (`MediaStore` on Android 10+, `/sdcard/Download/Kyrbis/` on Android 5.1–9), or `<AppName> (n).apk` if that name is taken; Kyrbis never replaces a file, and reads `u64 app_name = "..."` for the APK label, package ID, filename, and terminal title (defaulting to `MyApp`)

### Your signing key

Android installs an update only when it is signed with the same key as the app on the phone. The apps you export are signed with your own key:

- **On Android** Kyrbis makes it with your first APK and keeps it in its private storage. **FILES > SIGNING KEY** shows the fingerprint; **BACK UP** copies the key to the clipboard and **RESTORE** takes one from there. Uninstalling Kyrbis or clearing its data deletes the key, so use **BACK UP**; FILES marks the key until you did.
  - *Android's own backup:* Android 9 and later may put the key into Google's backup, but only encrypted with your screen lock. A new phone that is set up directly from the old one gets it too. Removing the screen lock takes the key out of the backup. The projects in Kyrbis's own folder are backed up from Android 6 on (a folder opened with DIR is not, and does not count); on Android 6 to 11 that does not depend on the encryption, and from Android 12 on nothing of Kyrbis is backed up without it. Kyrbis cannot see whether a backup was made. A phone maker's own transfer app may ignore these rules.
  - *Not in that backup:* the copy of KernRift's source in `Android/data/org.heniokhos.kyrbis/files`, `std`, and everything if your projects are over 25 MB; the window says so from 24 MB on.
  - *Replaced keys* stay on the phone (**RESTORE > PREVIOUS KEY**) until Kyrbis is uninstalled. If the file is damaged and you have no copy, **NEW KEY** makes another key and keeps the damaged file. If there are two keys, Kyrbis asks which one signed your apps. If a key file cannot be read, **BACK UP** copies the one that can.
  - *Do not go back to version 0.9.0* without uninstalling Kyrbis; copy your key and your projects first. That version does not know where the key is now, makes another one, and has no rules that keep the key out of a backup that is not encrypted.
- **On Linux and Windows** `krc` makes it and says where it is (`~/.config/kernrift/apk-signing.key`, `%APPDATA%\KernRift\apk-signing.key`). The file holds the same 64 characters that BACK UP and RESTORE use, so one key can serve all your machines.

A program that you run in Kyrbis has Kyrbis's own permissions: it can read your projects **and your signing key**. Run only code you trust.

See [`CHANGELOG.md`](CHANGELOG.md) for full release history.

## Build

Requires `krc` ([KernRift](https://github.com/Heniokhos-Systems/KernRift)) in `PATH`: `v2.13.0` or later, the first with the `--apk-backup-*` options that `make apk` and `make check` need (the desktop builds alone still work with `v2.12.1`). `make apk` also needs `python3`, which checks that the APK has its backup rules:

```bash
make linux        # Linux x86_64 -> ./kyrbis
make linux-arm64  # Linux ARM64  -> ./kyrbis_arm64
make win          # Windows x64  -> ./kyrbis.exe
make macos        # macOS ARM64  -> ./kyrbis_macos_arm64
make apk          # Android APK  -> ./Kyrbis.apk (needs the KernRift source: KERNRIFT_DIR=../KernRift)
make all          # All 5 targets
make check        # tests (Linux; some need qemu-aarch64)
```

The APK is signed with `keys/kyrbis.key`, or the file in `KYRBIS_APK_KEY`; git ignores the folder `keys/`. Without `keys/kyrbis.key`, `make apk` signs with krc's own key of this computer (`~/.config/kernrift/apk-signing.key`). Such an APK does not install over the published Kyrbis. Do not uninstall Kyrbis for it: that deletes your projects and your key.

## License

Licensed under the **Apache License, Version 2.0** — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
