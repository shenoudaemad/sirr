"""Render captured terminal output from tools/demo.sh into PNG images.

    python3 tools/make_shots.py /tmp/sirr-demo docs/screenshots

The images are renders of real captured stdout - not hand-written mockups.
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SCALE = 2
SIZE = 15 * SCALE
LINE_H = 21 * SCALE
PAD = 26 * SCALE

BG = (13, 17, 23)
BAR = (22, 27, 34)
FG = (201, 209, 217)
DIM = (110, 118, 129)
GREEN = (63, 185, 80)
RED = (248, 81, 73)
YELLOW = (210, 153, 34)
CYAN = (86, 182, 194)
MAGENTA = (188, 140, 255)
BLUE = (88, 166, 255)
WHITE = (230, 237, 243)


def colour_for(line):
    stripped = line.strip()
    if stripped.startswith("$ "):
        return GREEN
    if stripped.startswith("+"):
        return GREEN
    if stripped.startswith("-"):
        return YELLOW
    if stripped.startswith("x "):
        return RED
    if stripped.startswith("!"):
        return RED
    if stripped.startswith("{"):
        return DIM
    if stripped.startswith("interpreted:"):
        return MAGENTA
    if stripped.startswith("VERIFIED"):
        return GREEN
    if "UNREACHABLE" in stripped or "FAILED" in stripped or "NOT reachable" in stripped:
        return RED
    if stripped.startswith("sirr ") or stripped.startswith("index:") or stripped.startswith("crawl finished"):
        return CYAN
    if stripped.startswith("visited ") or stripped.startswith("v1") or stripped.startswith("v2"):
        return DIM
    if stripped.startswith("http://"):
        return BLUE
    if stripped[:3] == "  +":
        return GREEN
    return FG


MAX_COLS = 168


def render(text, title, out_path, width=None):
    lines = []
    for raw in text.rstrip("\n").split("\n"):
        lines.append(raw if len(raw) <= MAX_COLS else raw[:MAX_COLS - 1] + "\u2026")
    font = ImageFont.truetype(FONT, SIZE)
    bold = ImageFont.truetype(FONT_BOLD, SIZE)
    probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))

    def measure(s):
        box = probe.textbbox((0, 0), s, font=font)
        return box[2] - box[0]

    content_w = max(measure(line) for line in lines) if lines else 400
    width = width or max(760 * SCALE, content_w + PAD * 2)
    bar_h = 34 * SCALE
    height = bar_h + PAD + LINE_H * len(lines) + PAD

    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, bar_h], fill=BAR)
    for i, dot in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        cx = (20 + i * 20) * SCALE
        r = 6 * SCALE
        draw.ellipse([cx - r, bar_h // 2 - r, cx + r, bar_h // 2 + r], fill=dot)
    draw.text((width // 2 - measure(title) // 2, bar_h // 2 - 8 * SCALE),
              title, font=font, fill=DIM)

    y = bar_h + PAD
    for line in lines:
        if line.startswith("$ "):
            draw.text((PAD, y), "$", font=bold, fill=GREEN)
            draw.text((PAD + measure("$ "), y), line[2:], font=bold, fill=WHITE)
        else:
            draw.text((PAD, y), line, font=font, fill=colour_for(line))
        y += LINE_H

    img.save(out_path, "PNG", optimize=True)
    return out_path


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "/tmp/sirr-demo"
    out = sys.argv[2] if len(sys.argv) > 2 else "docs/screenshots"
    os.makedirs(out, exist_ok=True)
    jobs = [
        ("01-crawl.txt", "sirr crawl — local SOCKS5 proxy", "01-crawl.png"),
        ("02-search.txt", "sirr search — synonyms, spelling, stats", "02-search.png"),
        ("03-changes.txt", "sirr changes / alerts / export", "03-changes.png"),
        ("04-verify.txt", "sirr verify / sirr doctor", "04-verify.png"),
    ]
    for source, title, name in jobs:
        path = os.path.join(src, source)
        if not os.path.exists(path):
            print("missing %s" % path)
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        print(render(text, title, os.path.join(out, name)))


if __name__ == "__main__":
    main()
