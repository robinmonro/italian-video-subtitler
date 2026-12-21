"""Reference PNGs for the editor's caption-overlay pixel test (web/e2e/overlay.spec.ts).

Renders blocks of the mock caption doc (web/mock/fixtures/captions.json) with
subtitler_core.Renderer the way app/render.py make_renderer() maps the doc's style/export,
at the burn size of the 360x640 mock proxy (1080x1920: long edge 1920), over a solid
background, then shrinks it to 360x640 (area average) — the burn as seen at that size.
The overlay lays out at the burn size and scales the same way (web/src/lib/overlay.ts).

    .venv/bin/python tests/gen_overlay_reference.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import subtitler_core as core

W, H = 360, 640  # shown size
BW, BH = 1080, 1920  # burn size
BG = (128, 128, 128, 255)
DOC = ROOT / "web" / "mock" / "fixtures" / "captions.json"
OUT = ROOT / "web" / "e2e" / "fixtures"
# plain (speaker A), second speaker (B), corrections (added part, extra word, wrong>fix)
BLOCKS = ("b0001", "b0002", "b0003")
POSITIONS = {"bottom": None, "middle": 0.5, "top": 0.16}  # = app/render.py


def rgba(hex_color: str) -> tuple[int, int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), 255)


def main() -> None:
    from PIL import Image

    doc = json.loads(DOC.read_text())
    style, export = doc["style"], doc["export"]
    y = style["y"] if style["y"] is not None else POSITIONS[style["position"]]
    rend = core.Renderer(
        BW, BH, core.DEFAULT_FONT,
        scale=style["size"] * min(BW, BH) / BW,
        y=y,
        colors={s["id"]: rgba(s["color"]) for s in doc["speakers"]},
        show_it=export["captions"] in ("both", "it"),
        show_en=export["captions"] in ("both", "en"),
    )  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    blocks = {b["id"]: b for b in doc["blocks"]}
    for bid in BLOCKS:
        b = blocks[bid]
        line = {"speaker": b["speaker"], "tokens": core.parse_it(b["it"], bid), "en": b["en"]}
        cap = OUT / f"_{bid}.png"
        rend.render(line, cap)
        img = Image.new("RGBA", (BW, BH), BG)
        img.alpha_composite(Image.open(cap))
        cap.unlink()
        out = OUT / f"overlay-{bid}.png"
        img.convert("RGB").resize((W, H), Image.Resampling.BOX).save(out, optimize=True)
        print(out.relative_to(ROOT))


if __name__ == "__main__":
    main()
