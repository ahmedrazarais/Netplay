#!/usr/bin/env python3
"""
Generate the HTTP/1.1 vs 2 vs 3 test page: index.html + N small PNG images.

* Pure Python (only zlib + struct from the standard library), so it runs in
  the plain python:3.12-slim image with no pip install.
* Images are 48x48 random-noise PNGs (~7 KB each). Noise does not compress,
  so every image is a real, non-trivial download.
* index.html shows, after loading, how long the page took and which protocol
  the browser used for each image (h1.1 / h2 / h3) via the Resource Timing API.

Usage: python gen_images.py --out /site --count 100
"""
import argparse
import random
import struct
import zlib
from pathlib import Path


def png_bytes(width: int, height: int, seed: int) -> bytes:
    """Build a valid RGB PNG file in memory."""
    rnd = random.Random(seed)
    # Each row starts with a filter byte (0 = none) followed by RGB pixels.
    raw = bytearray()
    for _ in range(height):
        raw.append(0)
        raw.extend(rnd.getrandbits(8) for _ in range(width * 3))

    def chunk(tag: bytes, data: bytes) -> bytes:
        # PNG chunk = length + type + data + CRC32(type + data).
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    # IHDR: width, height, bit depth 8, colour type 2 (RGB), no interlace.
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


INDEX_TEMPLATE = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>NetPlay protocol test page</title>
<style>body{{font-family:Arial,sans-serif}} img{{width:48px;height:48px;margin:1px}}</style>
</head><body>
<h2>NetPlay HTTP/1.1 vs HTTP/2 vs HTTP/3 test page ({count} images)</h2>
<p id="result">Loading...</p>
<div>{images}</div>
<script>
// After everything loaded: total load time + protocol used for the images.
window.addEventListener('load', () => {{
  const nav = performance.getEntriesByType('navigation')[0];
  const res = performance.getEntriesByType('resource');
  const protos = {{}};
  res.forEach(r => {{ protos[r.nextHopProtocol || 'unknown'] = (protos[r.nextHopProtocol || 'unknown'] || 0) + 1; }});
  document.getElementById('result').textContent =
    'Page load time: ' + Math.round(nav.loadEventStart) + ' ms. ' +
    'Page protocol: ' + nav.nextHopProtocol + '. Image protocols: ' + JSON.stringify(protos) +
    '  (reload once: the first visit uses TCP, then Alt-Svc tells the browser to try h3)';
}});
</script>
</body></html>
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="site", help="output folder")
    ap.add_argument("--count", type=int, default=100, help="number of images")
    ap.add_argument("--size", type=int, default=48, help="image width/height in pixels")
    args = ap.parse_args()

    out = Path(args.out)
    img_dir = out / "img"
    img_dir.mkdir(parents=True, exist_ok=True)

    # Write img/001.png ... img/100.png (fixed names; the benchmark relies on them).
    for i in range(1, args.count + 1):
        (img_dir / f"{i:03d}.png").write_bytes(png_bytes(args.size, args.size, seed=i))

    images = "\n".join(f'<img src="img/{i:03d}.png" alt="{i}">' for i in range(1, args.count + 1))
    (out / "index.html").write_text(INDEX_TEMPLATE.format(count=args.count, images=images), encoding="utf-8")
    print(f"[web-prep] wrote {args.count} images + index.html to {out.resolve()}")


if __name__ == "__main__":
    main()
