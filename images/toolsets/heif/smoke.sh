#!/bin/bash
# The heif toolset's smoke test (specs/gcp.md, m4): python3 writes a HEIC and
# Pillow opens it again, at its size and close to its colors (HEVC is lossy).
set -euo pipefail

python3 - <<'PY'
from PIL import Image
import pillow_heif

pillow_heif.register_heif_opener()
Image.new("RGB", (320, 240), (200, 60, 40)).save("photo.heic", quality=90)
with Image.open("photo.heic") as photo:
    assert (photo.format, photo.size) == ("HEIF", (320, 240)), (photo.format, photo.size)
    pixel = photo.convert("RGB").getpixel((160, 120))
assert all(abs(got - want) < 12 for got, want in zip(pixel, (200, 60, 40))), pixel
print(f"heif: Pillow read back a HEIC with pillow-heif {pillow_heif.__version__}")
PY
