#!/usr/bin/env python3
"""Guard: push manifest must include EVERY tracked UTF-8 file.

Usage: python3 scripts/check_push_manifest.py <manifest.bin> [root]
Manifest format: NUL-separated relative paths (as used by push-files).
Exits 1 listing missing files. Binary files (png/pdf/ttf/db) are excluded
because snapshot push is UTF-8 only; vendor assets may be pushed in
separate batches but must still appear in SOME manifest checked here.
"""
import os, sys
root = sys.argv[2] if len(sys.argv) > 2 else "."
manifest = open(sys.argv[1], "rb").read().decode().split("\0")
manifest = {p for p in manifest if p}
missing = []
for dp, dn, fn in os.walk(root):
    dn[:] = [d for d in dn if d not in ("__pycache__", ".venv", ".git", ".pytest_cache")]
    for f in fn:
        p = os.path.relpath(os.path.join(dp, f), root)
        if p.endswith((".db", ".sqlite", ".pyc", ".png", ".pdf", ".ttf", ".jpg")):
            continue
        try:
            open(os.path.join(root, p), "rb").read().decode("utf-8")
        except UnicodeDecodeError:
            continue
        if p not in manifest:
            missing.append(p)
if missing:
    print("MISSING FROM MANIFEST:"); [print(" ", m) for m in sorted(missing)]; sys.exit(1)
print(f"OK: manifest covers all tracked UTF-8 files ({len(manifest)} paths)")
