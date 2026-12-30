#!/bin/bash
# smoke: live (needs a GPU)
# The spirula toolset's smoke test (specs/gcp.md, m4): Spirula trains splats on a
# tiny synthetic COLMAP dataset, and SAM 2.1 and SAM 3 each segment a disc of
# known area, all through Vulkan on the NVIDIA GPU. The device is checked because
# Vulkan falls back to Mesa's llvmpipe, which passes everything else, slowly.
# The images are written with the standard library: linux-gpu has no numpy.
set -euo pipefail

python3 - <<'PY'
import pathlib, random, struct, zlib


def png(path, width, height, pixel):
    rows = b"".join(b"\0" + bytes(c for x in range(width) for c in pixel(x, y)) for y in range(height))
    chunk = lambda tag, data: struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


# Eight pinhole views of 400 colored points, with their exact poses.
rng = random.Random(0)
W, H, F = 160, 120, 160.0
points = [(rng.uniform(-1, 1), rng.uniform(-.8, .8), rng.uniform(3.5, 4.5),
           tuple(rng.randrange(40, 255) for _ in range(3))) for _ in range(400)]
images, sparse = pathlib.Path("scene/images"), pathlib.Path("scene/sparse/0")
images.mkdir(parents=True)
sparse.mkdir(parents=True)
poses = []
for i in range(8):
    tx, ty = (i - 3.5) * .12, (i % 2) * .1
    canvas = {}
    for x, y, z, color in sorted(points, key=lambda p: -p[2]):
        u, v = round(F * (x + tx) / z + W / 2), round(F * (y + ty) / z + H / 2)
        canvas.update({(u + a, v + b): color for a in range(-3, 4) for b in range(-3, 4) if a * a + b * b < 9})
    png(images / f"{i}.png", W, H, lambda x, y: canvas.get((x, y), (0, 0, 0)))
    poses.append(f"{i + 1} 1 0 0 0 {tx} {ty} 0 1 {i}.png\n\n")
(sparse / "cameras.txt").write_text(f"1 PINHOLE {W} {H} {F} {F} {W / 2} {H / 2}\n")
(sparse / "images.txt").write_text("".join(poses))
(sparse / "points3D.txt").write_text("".join(
    f"{n} {x} {y} {z} {r} {g} {b} 0\n" for n, (x, y, z, (r, g, b)) in enumerate(points, 1)))

# A red disc of radius 100 (31,416 pixels) on green.
png(pathlib.Path("disc.png"), 512, 384,
    lambda x, y: (220, 40, 30) if (x - 256) ** 2 + (y - 192) ** 2 <= 10000 else (90, 140, 90))
PY

# fail <log> <why>: the reason last, since a failure's last lines are what's kept.
fail() {
	tail -n 4 "$1"
	echo "spirula: $2"
	exit 1
}

spirula train --data scene --num-iterations 200 --cap-max 5000 --output-dir-prefix out \
	--disable-viewer 1 --keep-viewer-alive 0 >train.log 2>&1 || fail train.log "training failed"
gpu="$(sed -n 's/^ *\* \[[0-9]*\] //p' train.log | head -n 1)"
[[ "${gpu^^}" == *NVIDIA* ]] || fail train.log "trained on ${gpu:-no device}, not the NVIDIA GPU"
compgen -G 'out/*/*.ply' >/dev/null || fail train.log "training wrote no splats"
psnr="$(sed -n 's/^step  *200\/200 .* psnr=\([0-9.]*\).*/\1/p' train.log | tail -n 1)"
awk -v psnr="${psnr:-0}" 'BEGIN {exit !(psnr > 15)}' || fail train.log "PSNR ${psnr:-missing} after 200 steps, expected over 15"

# segment <name> <weights> <prompt>...: one mask, within 5% of the disc's area.
segment() {
	local name="$1" model="/opt/spirula/models/$2" area
	shift 2
	spirula sam segment --model "$model" --image disc.png --out "mask-$name" "$@" >"$name.log" 2>&1 ||
		fail "$name.log" "$name failed"
	grep -qiE '^\[vk\] device: .*nvidia' "$name.log" || fail "$name.log" "$name didn't run on the NVIDIA GPU"
	area="$(awk '/^#\tid\t/ {table = 1; next} table && /^0\t/ {print $NF; exit}' "$name.log")"
	((${area:-0} > 29845 && ${area:-0} < 32987)) || fail "$name.log" "$name's mask is ${area:-0} pixels, expected about 31416"
}
segment sam2.1 sam2.1_hiera_large_f16.ggml --point 256,192
segment sam3 sam3-q4_0.ggml --text "red circle"

echo "spirula: trained splats on $gpu (PSNR $psnr); SAM 2.1 and SAM 3 segmented on it"
