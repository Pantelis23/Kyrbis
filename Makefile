KRC ?= krc
KERNRIFT_DIR ?= ../KernRift
KRC_SRC ?= $(KERNRIFT_DIR)/src/main.kr
KRC_STD ?= $(KERNRIFT_DIR)/std
# The key that signs Kyrbis.apk. keys/ is not in the repository and must not be: who has the key can make updates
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
	@if [ ! -f "$(KYRBIS_APK_KEY)" ]; then echo "error: no signing key $(KYRBIS_APK_KEY); another one: make apk KYRBIS_APK_KEY=<file>"; \
		echo "  make one for your own builds with: mkdir -p keys && krc --apk-keygen=keys/kyrbis.key"; exit 1; fi
	$(KRC) --emit=apk --arch=arm64 --target=android --apk-min-sdk=21 --apk-v1 \
		--apk-key="$(KYRBIS_APK_KEY)" \
		--apk-pkg=org.heniokhos.kyrbis \
		--apk-label="Kyrbis" \
		--apk-version-code=9 \
		--apk-version-name=0.9.0 \
		--apk-icon=assets/icon.png \
		--apk-perm=WRITE_EXTERNAL_STORAGE \
		--apk-asset=build/krc_arm64.elf:assets/krc_arm64.elf \
		--apk-asset=$(KRC_STD)/android.kr:assets/std/android.kr \
		--apk-asset=$(KRC_STD)/sha256.kr:assets/std/sha256.kr \
		--apk-asset=$(KRC_STD)/cstr.kr:assets/std/cstr.kr \
		--apk-asset=$(KRC_STD)/fmt.kr:assets/std/fmt.kr \
		--apk-asset=$(KRC_STD)/color.kr:assets/std/color.kr \
		--apk-asset=$(KRC_STD)/fixedpoint.kr:assets/std/fixedpoint.kr \
		--apk-asset=$(KRC_STD)/alloc.kr:assets/std/alloc.kr \
		--apk-asset=$(KRC_STD)/args.kr:assets/std/args.kr \
		src/main_ide_apk.kr -o Kyrbis.apk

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
