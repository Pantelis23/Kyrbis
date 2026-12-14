#!/usr/bin/env bash
# Builds the release's Kyrbis.apk on the machine that has the signing key, adds it to the draft that CI made for the tag,
# and publishes that. The key is only read by krc here; it is not in the repository, and GitHub does not have it.
#   tools/publish_apk.sh v0.9.0        (make publish-apk TAG=v0.9.0)
set -euo pipefail
cd "$(dirname "$0")/.."
TAG=${1:?usage: tools/publish_apk.sh <tag>}
KERNRIFT_DIR=${KERNRIFT_DIR:-../KernRift}
KEY=${KYRBIS_APK_KEY:-keys/kyrbis.key}
KRC=${KRC:-krc}
die() { echo "error: $*" >&2; exit 1; }

[ -f "$KEY" ] || die "no signing key $KEY"
[ -z "$(git status --porcelain)" ] || die "there are changes that are not committed"
[ "$(git rev-parse HEAD)" = "$(git rev-parse "$TAG^{commit}")" ] || die "this is not the commit of $TAG"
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
make apk KRC="$T/krc" KERNRIFT_DIR="$KERNRIFT_DIR" KYRBIS_APK_KEY="$KEY"

gh release download "$TAG" --pattern SHA256SUMS.txt --dir "$T"
grep -v ' Kyrbis\.apk$' "$T/SHA256SUMS.txt" > "$T/sums"
sha256sum Kyrbis.apk >> "$T/sums"
mv "$T/sums" "$T/SHA256SUMS.txt"
gh release upload "$TAG" Kyrbis.apk "$T/SHA256SUMS.txt" --clobber
gh release edit "$TAG" --draft=false
