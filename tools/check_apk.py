#!/usr/bin/env python3
"""Stops a Kyrbis.apk whose backup rules are missing or wrong: Android would back up the signing key without encryption.
A krc that does not know the options for them may leave them out without a word."""
import sys, zipfile

KEY = "signing/apk-signing.key"
# file: the strings it must have, and what must not be in any of them
WANT = {
    "AndroidManifest.xml": (["fullBackupContent", "dataExtractionRules"], []),
    "res/xml/backup.xml": (["full-backup-content"], ["signing"]),                    # Android 6 to 8 cannot be told "only encrypted"
    "res/xml-v28/backup.xml": ([KEY, "clientSideEncryption"], []),
    "res/xml/extraction.xml": ([KEY, "disableIfNoEncryptionCapabilities"], []),
}
try: apk = zipfile.ZipFile(sys.argv[1])
except (OSError, zipfile.BadZipFile) as e: sys.exit(f"error: {sys.argv[1]}: {e}")
bad = []
for name, (want, never) in WANT.items():
    if name not in apk.namelist():
        bad.append(f"{name} is missing")
        continue
    data = apk.read(name)
    has = lambda s: len(s).to_bytes(2, "little") + s.encode("utf-16-le") + b"\0\0" in data
    bad += [f"{name} has no {s}" for s in want if not has(s)] + [f"{name} names {s}" for s in never if s.encode("utf-16-le") in data]
for b in bad: print(f"error: {sys.argv[1]}: {b}; krc is too old?", file=sys.stderr)
sys.exit(bool(bad))
