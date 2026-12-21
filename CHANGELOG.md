# Changelog

All notable changes to **Kyrbis** are documented in this file.

## [v0.9.1] — 2026-12-21

- **Your signing key can come back with Android's backup (Android 9 and later)**, but only encrypted with your screen lock, or straight to a new phone. Built programs and APKs are now kept out of the backup, and from Android 12 on nothing is backed up without that encryption.
  - **Do not go back to 0.9.0 without uninstalling Kyrbis; copy your key and projects first.** It does not find the key, makes another one, and its backup is not told to encrypt the key.
- **A key is never lost by replacing it.** RESTORE and the choice between two keys keep the key they replace; RESTORE > PREVIOUS KEY brings it back. NEW KEY keeps the damaged file that it replaces. Nothing is replaced when the old key cannot be kept or a key file cannot be read.
- **A key is never replaced silently.** When there are two, Kyrbis asks which one signed your apps. When the key is missing but an earlier one was kept, no new one is made unasked. The notice about a new key shows its fingerprint, and now also comes when the first program had an error: before, the key was made all the same, and nothing was said. If Kyrbis is stopped before the notice is shown, the next export shows it.
- FILES marks the key, and an export reminds you, until you have copied it with BACK UP. The key window says when your projects are too big for Android's backup.
- **An export never replaces a file in Downloads/Kyrbis.** On Android 5.1–9 it used to write over a file of the same name, also one of your own: now it saves `MyApp (1).apk` … `MyApp (99).apk`, and says so when all 100 names are taken. A name in another letter case (`myapp.apk`) counts as taken too: Android 5.1 replaced such a file even when asked for a new one. The console names the file that was really saved; on Android 10 and later, where Android numbers a copy itself, it named the older APK.
- Messages of the key window are shown after a run too. They were hidden until CLR was pressed.
- `make apk` works without `keys/kyrbis.key`: it signs with krc's own key of this computer. A key file that was named and is not there stays an error. An APK without the backup rules is refused, so `make apk` needs krc 2.13.0 or later, the first with the `--apk-backup-*` options, and `python3`; it says so when krc is older.
- Built with KernRift v2.13.0 (was v2.12.1).

## [v0.9.0] — 2026-12-14

- **Programs are checked before they run (Android).** The loader used to look at little more than the ELF magic. It now checks the whole file before mapping any of it: class, machine, program header table, every segment's file and memory range (without integer overflow), overlaps, page sharing, W+X, the entry point, and that the program needs no library or relocation. A refused program gives the reason in the console.
- The program's pages get exactly the access the file asks for, gaps get none, and the kernel's real page size is used (16 KiB devices). The child process no longer inherits the Android runtime's signal handlers or open files.
- Compiled programs and APKs are built in the app's private storage, never in a project folder on shared storage, where another app could replace them before they run.
- A program that does not read its input can no longer block the STOP button.
- **APK export finds `main` with a token scanner** instead of searching for the bytes `fn main(`. Comments and strings are left alone; any spacing works; calls to `main` and `fn_addr("main")` are renamed too. Compiler errors now have the right line numbers. Clear errors replace silent failures: no `main`, more than one, parameters, a full disk, an `import` in `apk_wrapper.kr`.
- **Your files are no longer replaced at the start.** On Android and Windows every start wrote the example project over `main.kr`, `math_utils.kr` and `apk_wrapper.kr`; on macOS the first save or run did. Kyrbis now opens the project that is there and writes the examples only into an empty folder.
- **Saving cannot lose a file quietly.** A file that could not be written completely stays marked as unsaved, the status line names it, and nothing is compiled. The old file stays until the new one is complete; a read-only file is not replaced. On Linux, macOS and Windows, a file's permissions, links and other names stay, and on Linux and macOS its owner. Only files with changes are written. A file over 512 KiB, or one that cannot be read completely, is not opened; before, saving could have cut it short.
- **Templates, NEW and RENAME never replace a file**, also one that the list does not show (another kind of file, a folder with more than 128 files, another letter case on Windows and macOS): they show it, or refuse. A new file is created only where there is none. `lib/x.kr` makes the folder `lib`. A template that was tapped twice used to be added to the file twice.
- OPEN DIR stays where it is when the new folder cannot be read or written, and says so. Before, it treated such a folder as an empty project. When the open tabs do not all fit into an empty folder, none of them stays there.
- Closing a tab saves it. With twelve unsaved tabs open, opening another file saves one instead of dropping its changes. On Android, unsaved files are saved when Kyrbis goes to the background. Closing Kyrbis saves too, also with Quit in the Dock of macOS or when Windows logs off. If a file cannot be saved, closing the tab or Kyrbis, or opening the folder, a second time right away drops the changes.
- **FILES has a DIR button (Android)** that opens another project folder; KYRBIS FOLDER in its window goes back to the app's own. OPEN DIR was only reachable with a keyboard.
- RUN and the APK export build the folder's `main.kr` also when it is in no tab, unless the active tab has a `main` of its own. With RUN, and with the export on Android, it may be larger than 512 KiB. The status bar names the program that RUN builds. The export builds it too, unless the open tab is an app by itself (`ANativeActivity_onCreate` is in that file): then that one.
- On Android, KernRift's source is opened at the start when its folders `src` and `std` were copied to `kr/src` and `kr/std` in Kyrbis's folder on the shared storage (`Android/data/org.heniokhos.kyrbis/files`). Kyrbis writes nothing there by itself.
- DELETE closes the tab only when the file is gone, and says so when it is not. The only open file used to stay in its tab and was written again at the next save.
- A click on an error of `krc` opens that file at that line. It did not find the file, and in the folder `.` it opened the file a second time.
- **Linux on ARM64 reads the project folder.** It could not open any folder, so a project was never shown.
- **The macOS window is a real one.** It had no title bar and no buttons, and did not take the keyboard. It can now be moved, resized, minimised, hidden and closed, and fits a screen that is smaller than it.
- Names that Windows takes for a device (`nul.kr`, `com1.kr`) are refused.
- On Android, a project without an `apk_wrapper.kr` is exported with the wrapper that comes with Kyrbis.
- Opening a file that is open with unsaved changes keeps the changes, opening another folder saves them first, and UNDO after closing a tab no longer puts one file's text into another.
- Android may close and recreate Kyrbis's window at any time. Its two threads went on using the old window and folder names, which could crash it.
- When an APK cannot be copied to Downloads, Kyrbis says so, leaves no half APK there and keeps an earlier one.
- The documentation no longer calls the child process a sandbox: a program you run has the same permissions as Kyrbis.
- **Apps you export on the phone are signed with your own key.** Until now every exported app was signed with one key that is public in KernRift's source, so anyone could make an "update" for it. Kyrbis now makes a key with your first APK and keeps it in its private storage. The new panel FILES > SIGNING KEY shows its fingerprint, copies the key to the clipboard (BACK UP), marked so that Android does not show it, and takes one back (RESTORE). A key file that was damaged can be replaced by a new key; one that cannot be read for the moment is left alone.
  - An app you exported with an earlier version cannot be updated by one exported now: uninstall it first. Uninstalling deletes the app's data.
  - Uninstalling Kyrbis deletes the key. Back it up.
- `app_name` may have any letters (`"Καφές"`), not only ASCII. Such an app gets a package name with a hash at its end, so two apps do not replace each other.
- The console shows letters outside ASCII instead of dropping them.
- On Linux, programs started by Kyrbis get your environment. `krc` needs `HOME` to find your signing key.
- On Linux and Windows the console shows what `krc` says about the signing key after an APK export.
- **Kyrbis itself is signed with a new key, which is not public.** Android will not install this version over an older one: uninstall the old one first. Save your projects before you do; those in the app's own storage are deleted with it.
- `make apk` signs with `keys/kyrbis.key`, which is not in the repository, or with `KYRBIS_APK_KEY=<file>`. The APK of a release is built and signed on the maintainer's machine; GitHub never has the key.
- `make install` installs the APK that is there and no longer builds one.
- `make check` tests the scanner, the loader, projects, APK export and the key store on Linux.

## [v0.8.0] — 2026-12-07

### Added
- **Live Interactive Bottom Terminal (Android):**
  - Replaced blocking stdout-only execution with a two-pipe `fork()` PIE sandbox (`kr_run_pie_elf_interactive`) featuring non-blocking live stdout/stderr streaming and live stdin line forwarding on Enter.
  - Added live `> ..._` terminal input bar, red `STOP` button (`kill(pid, 9)` / `Ctrl+C`), and mobile keyboard-aware terminal lift (moves the terminal into the upper visible half above the soft keyboard while running, with hit-test isolation so taps never leak into the editor).
- **Editable `apk_wrapper.kr` Tab & `apk_wrapper` Toggle:**
  - Exposed the CLI-to-APK `NativeActivity` terminal wrapper directly as an editable `apk_wrapper.kr` tab in the default project.
  - Added `const u64 apk_wrapper = 1` (`1` = wrap with `apk_wrapper.kr`, `0` = raw/custom APK entry) so users can customize or disable the wrapper without touching Kyrbis itself.
- **Standalone On-Device APK Export Upgrades:**
  - Auto-wraps CLI `fn main()` programs in an interactive stdin/stdout `NativeActivity` terminal APK with `ALooper` + JNI `NativeContentView` soft-keyboard focus, clean `ANativeActivity_finish` on exit, and input lockout.
  - Reads `u64 app_name = "..."` from source to set the APK label, package ID (`org.heniokhos.<slug>`), output filename (`<AppName>.apk`), and terminal title.
  - Publishes built APKs to public `Downloads/Kyrbis/<AppName>.apk` via `MediaStore` on Android 10+ and `/sdcard/Download/Kyrbis/` on Android 5.1–9.
  - Enabled `--apk-v1` (v1 JAR + v2 APK Signature Scheme) for full Android 5.1–17 install compatibility.
- **Validated Interactive Default Project:**
  - Updated default `math_utils.kr` to iterative `O(n)` `fib(n)` supporting the full `u64` Fibonacci range (`1..93`) and updated `main.kr` with explicit per-case input validation (empty input, negative values, invalid characters, out-of-range) that re-prompts without exiting.
- **Mobile Edit Action Bar:**
  - Added `SEL` / `ALL` / `CPY` / `CUT` / `PST` / `UND` / `RDO` / `FND` / `Z-` / `Z+` action strip and touch drag-selection mode on Android.

### Performance & Memory
- **Stride-Aware Zero-Copy `ANativeWindow` Rendering:**
  - Switched `fb_renderer.kr` to emit native Android `RGBA_8888` (`0xAABBGGRR`) directly on `arch == android-arm64` with a fast solid-fill path in `kr_fb_rect`.
  - Propagated `ANativeWindow_Buffer.stride` into `ide_core.kr` so 1:1 displays render directly into `ANativeWindow_Buffer.bits` with zero `g_fb_buf` allocation and zero per-frame blit/R↔B swap loop — dropping Kyrbis Android 5.1.1 footprint from **10.1 MB → 6.7 MB TOTAL PSS** (**6.1 MB → 2.5 MB Native Heap**, `-59%`).
- **Leaner Binaries & Zero External Helpers:**
  - Native X11 `CLIPBOARD` support on Linux (dropped `xclip`/`xsel`).
  - Enabled `--minimal-imports` (`kernel32.dll`-only PE on Windows), single scaled ApexSans font table, dropped `liblog.so` from `Kyrbis.apk`, and optimized APK icon.

### Fixed
- Fixed Android landscape rotation/resize loop across Android 5.1–17 by configuring `ANativeWindow_setBuffersGeometry(win, 0, 0, 1)` once per window handle and driving layout directly from locked `(nw, nh)`.
- Fixed `ANativeActivityCallbacks` struct offsets (`+56` `onNativeWindowCreated`, `+72` `onNativeWindowRedrawNeeded`) and `fn main()` → `fn _user_main()` renaming in emitted CLI APKs.
- Included `LICENSE` and `NOTICE` in CI GitHub Release artifacts.

---

## [v0.7.0] — 2026-12-05

- Added standalone on-device Android APK builder (`[APK]` / `Ctrl+B`), `Makefile` target, toolbar target switcher (`Ctrl+T`), project-wide search (`Ctrl+Shift+F`), symbol outline (`Ctrl+Shift+O`), multi-diagnostic gutter markers, and Apple Silicon Mach-O `LC_CODE_SIGNATURE` CI verification.

## [v0.6.0] — 2026-12-04

- Initial public cross-platform release of Kyrbis (Linux x86_64/ARM64, Windows x64, macOS Apple Silicon, Android ARM64) written in 100% pure KernRift.
