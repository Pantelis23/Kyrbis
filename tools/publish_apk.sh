#!/usr/bin/env bash
# Builds the release's Kyrbis.apk on the machine that has the signing key, adds it to the draft that CI made for the tag,
# and publishes that. The key is only read by krc here; it is not in the repository, and GitHub does not have it.
#   tools/publish_apk.sh v0.9.0        (make publish-apk TAG=v0.9.0)
set -euo pipefail
die() { echo "error: $*" >&2; exit 1; }
TAG=${1:?usage: tools/publish_apk.sh <tag>}
ROOT=$(cd "$(dirname "$0")/.." && pwd)
# names that are given are those from where it was started
KERNRIFT_DIR=$(realpath -m "${KERNRIFT_DIR:-$ROOT/../KernRift}")
KEY=$(realpath -m "${KYRBIS_APK_KEY:-$ROOT/keys/kyrbis.key}")
KRC=${KRC:-krc}
case $KRC in */*) KRC=$(realpath -m "$KRC");; esac
cd "$ROOT"

[ -f "$KEY" ] || die "no signing key $KEY"
[ -z "$(git status --porcelain)" ] || die "there are changes that are not committed"
[ "$(git rev-parse HEAD)" = "$(git rev-parse "$TAG^{commit}")" ] || die "this is not the commit of $TAG"
ON_GITHUB=$(git ls-remote origin "refs/tags/$TAG" "refs/tags/$TAG^{}" | sort -k2 | tail -1 | cut -f1)     # ^{}: an annotated tag's commit
[ "$ON_GITHUB" = "$(git rev-parse HEAD)" ] || die "$TAG is another commit on GitHub: ${ON_GITHUB:-it is not there}"
REF=$(sed -n 's/^  KERNRIFT_REF: \([0-9a-f]\{40\}\).*/\1/p' .github/workflows/*.yml)
[ -n "$REF" ] || die "KERNRIFT_REF is not a commit"
[ "$(git -C "$KERNRIFT_DIR" rev-parse HEAD)" = "$REF" ] || die "$KERNRIFT_DIR is not at $REF, with which CI built the rest"
[ -z "$(git -C "$KERNRIFT_DIR" status --porcelain --untracked-files=no)" ] || die "$KERNRIFT_DIR has changes"
[ "$(gh release view "$TAG" --json isDraft --jq .isDraft)" = true ] || die "there is no draft release $TAG"

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
# the compiler of that commit, not the one that happens to be installed
"$KRC" --arch=x86_64 --target=linux "$KERNRIFT_DIR/src/main.kr" -o "$T/krc1"
"$T/krc1" --arch=x86_64 --target=linux "$KERNRIFT_DIR/src/main.kr" -o "$T/krc"
[ "$("$T/krc" --apk-key-info="$KEY")" = "$(cat assets/apk-signing.sha256)" ] || die "$KEY is not the key of assets/apk-signing.sha256"
rm -rf build Kyrbis.apk          # the compiler in it is not one that was left from another build
make apk KRC="$T/krc" KERNRIFT_DIR="$KERNRIFT_DIR" KYRBIS_APK_KEY="$KEY"

gh release download "$TAG" --pattern SHA256SUMS.txt --dir "$T"
grep -v ' [ *]Kyrbis\.apk$' "$T/SHA256SUMS.txt" > "$T/sums"
sha256sum Kyrbis.apk >> "$T/sums"
mv "$T/sums" "$T/SHA256SUMS.txt"
gh release upload "$TAG" Kyrbis.apk "$T/SHA256SUMS.txt" --clobber
gh release edit "$TAG" --draft=false
