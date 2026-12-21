KRC ?= krc
KERNRIFT_DIR ?= ../KernRift
KRC_SRC ?= $(KERNRIFT_DIR)/src/main.kr
KRC_STD ?= $(KERNRIFT_DIR)/std
# The key that signs Kyrbis.apk. keys/ is not in the repository and must not be: who has the key can make updates. Without
# that file krc signs with its own key of this computer; a file that is named here and is not there is an error.
KYRBIS_APK_KEY ?= keys/kyrbis.key

SHARED = src/ide_core.kr src/kr_scan.kr src/fb_renderer.kr src/font_data_24.kr

.PHONY: all linux linux-arm64 win macos apk publish-apk clean install check FORCE

all: linux linux-arm64 win macos apk

kyrbis: src/main_linux.kr src/x11_wire.kr src/open_dir.kr $(SHARED)
	$(KRC) --arch=x86_64 --target=linux src/main_linux.kr -o kyrbis

linux: kyrbis

kyrbis_arm64: src/main_linux.kr src/x11_wire.kr src/open_dir.kr $(SHARED)
	$(KRC) --arch=arm64 --target=linux src/main_linux.kr -o kyrbis_arm64

linux-arm64: kyrbis_arm64

kyrbis.exe: src/main_win.kr src/win32_platform.kr $(SHARED)
	$(KRC) --arch=x86_64 --target=windows --minimal-imports src/main_win.kr -o kyrbis.exe

win: kyrbis.exe

kyrbis_macos_arm64: src/main_macos.kr $(SHARED)
	$(KRC) --arch=arm64 --target=macos src/main_macos.kr -o kyrbis_macos_arm64

macos: kyrbis_macos_arm64

build/krc_arm64.elf: $(KRC_SRC) $(wildcard $(KERNRIFT_DIR)/src/*.kr)
	@mkdir -p build
	$(KRC) --arch=arm64 --target=android $(KRC_SRC) -o build/krc_arm64.elf

# Always built: make cannot see that KYRBIS_APK_KEY names another key than the last time
Kyrbis.apk: FORCE build/krc_arm64.elf assets/icon.png src/main_ide_apk.kr src/pie_exec.kr src/elf_check.kr src/apk_key.kr src/key_store.kr src/own_files.kr src/project.kr src/open_dir.kr src/apk_job.kr src/jni_keyboard.kr $(SHARED)
	@key="$(KYRBIS_APK_KEY)"; \
	if [ ! -f "$$key" ]; then \
		if [ '$(origin KYRBIS_APK_KEY)' != file ] || [ -e "$$key" ] || [ -L "$$key" ]; then \
			echo "error: no signing key $$key"; exit 1; fi; \
		if { [ -e keys ] || [ -L keys ]; } && [ ! -x keys ]; then echo "error: cannot look into keys/"; exit 1; fi; \
		key=; \
	fi; \
	v=$$($(KRC) --version | sed -n 's/^krc \([0-9][0-9.]*\).*/\1/p'); \
	if ! printf '2.13.0\n%s\n' "$$v" | sort -C -V; then \
		if [ -z "$$key" ] && ! printf '2.12.1\n%s\n' "$$v" | sort -C -V; then \
			echo "error: krc $${v:-of an unknown version} has no --apk-backup-* options, and would sign with a key that everybody has; make apk needs krc 2.13.0 or later"; \
		else echo "error: krc $${v:-of an unknown version} has no --apk-backup-* options; make apk needs krc 2.13.0 or later"; fi; \
		exit 1; fi; \
	rm -f Kyrbis.apk; set -x; \
	$(KRC) --emit=apk --arch=arm64 --target=android --apk-min-sdk=21 --apk-v1 \
		$${key:+--apk-key="$$key"} \
		--apk-pkg=org.heniokhos.kyrbis \
		--apk-label="Kyrbis" \
		--apk-version-code=10 \
		--apk-version-name=0.9.1 \
		--apk-icon=assets/icon.png \
		--apk-perm=WRITE_EXTERNAL_STORAGE \
		--apk-backup-exclude=std --apk-backup-exclude=_kyrbis_apk_entry.kr \
		--apk-backup-secret=signing/apk-signing.key --apk-backup-secret-transfer \
		--apk-asset=build/krc_arm64.elf:assets/krc_arm64.elf \
		--apk-asset=$(KRC_STD)/android.kr:assets/std/android.kr \
		--apk-asset=$(KRC_STD)/sha256.kr:assets/std/sha256.kr \
		--apk-asset=$(KRC_STD)/cstr.kr:assets/std/cstr.kr \
		--apk-asset=$(KRC_STD)/fmt.kr:assets/std/fmt.kr \
		--apk-asset=$(KRC_STD)/color.kr:assets/std/color.kr \
		--apk-asset=$(KRC_STD)/fixedpoint.kr:assets/std/fixedpoint.kr \
		--apk-asset=$(KRC_STD)/alloc.kr:assets/std/alloc.kr \
		--apk-asset=$(KRC_STD)/args.kr:assets/std/args.kr \
		src/main_ide_apk.kr -o Kyrbis.apk || exit 1; \
	python3 tools/check_apk.py Kyrbis.apk || { rm -f Kyrbis.apk; exit 1; }; \
	{ set +x; } 2>/dev/null; \
	if [ -z "$$key" ]; then \
		echo "note: no keys/kyrbis.key: signed with krc's own key of this computer. This APK does not install over the published Kyrbis."; \
		echo "note: do not uninstall Kyrbis for it: that deletes your projects and your signing key."; fi

apk: Kyrbis.apk

publish-apk:
	KRC="$(KRC)" KERNRIFT_DIR="$(KERNRIFT_DIR)" KYRBIS_APK_KEY="$(KYRBIS_APK_KEY)" tools/publish_apk.sh "$(TAG)"

FORCE:

check:
	KRC="$(KRC)" KRC_STD="$(KRC_STD)" python3 tests/run_checks.py

install:
	@test -f Kyrbis.apk || { echo "error: no Kyrbis.apk yet: make apk"; exit 1; }
	adb install -r Kyrbis.apk

clean:
	rm -rf build Kyrbis.apk kyrbis kyrbis_arm64 kyrbis.exe kyrbis_macos_arm64 KernRift_IDE.apk kernrift_ide kernrift_ide_arm64 kernrift_ide.exe kernrift_ide_macos_arm64 workspace
