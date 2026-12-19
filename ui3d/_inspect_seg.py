"""ui3d / 分割结果目检：把 segment_ui 的掩码（绿）与真孔（红）叠在输入图上，拼成总览图。

用法: python ui3d/_inspect_seg.py
"""
import os
import sys
import json
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from segment import segment_ui, _fill_holes      # noqa: E402
import eval_game as EG                           # noqa: E402
from main import load_image                      # noqa: E402

CW, CH, LBL = 360, 300, 24


def main():
    man = json.load(open(os.path.join(HERE, "images", "manifest.json"), encoding="utf-8"))
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
    except Exception:      # noqa: BLE001
        font = ImageFont.load_default()
    cells, rows = [], []
    for it in man["items"]:
        iid = it["id"]
        rgb, alpha = load_image(os.path.join(HERE, "images", iid + ".png"))
        raw, seg = segment_ui(rgb, alpha, fill_holes=False)
        holes = EG.find_true_holes(rgb, raw, alpha)
        mask = _fill_holes(raw) & ~holes
        rows.append({"id": iid, "mode": seg["mode"], "coverage": round(float(mask.mean()), 4),
                     "n_holes": int(EG.ndimage.label(holes)[1])})
        ov = rgb.astype(np.float32).copy()
        ov[mask] = ov[mask] * 0.45 + np.array([0, 255, 0]) * 0.55
        if holes.any():
            ov[holes] = ov[holes] * 0.3 + np.array([255, 0, 0]) * 0.7
        o = Image.fromarray(ov.clip(0, 255).astype(np.uint8))
        o.thumbnail((CW - 12, CH - 12), Image.LANCZOS)
        cell = Image.new("RGB", (CW, CH), (128, 128, 128))
        cell.paste(o, ((CW - o.width) // 2, (CH - o.height) // 2))
        d = ImageDraw.Draw(cell)
        d.rectangle([0, 0, CW, LBL], fill=(20, 20, 20))
        d.text((4, 2), "%s %s" % (iid, seg["mode"][:14]), fill=(255, 255, 0), font=font)
        cells.append(cell)
        print("%-28s %-20s cov %.3f holes %d" % (iid, seg["mode"], mask.mean(), rows[-1]["n_holes"]), flush=True)
    os.makedirs(os.path.join(HERE, "_sheets"), exist_ok=True)
    for s in range(0, len(cells), 16):
        chunk = cells[s:s + 16]
        sheet = Image.new("RGB", (4 * CW, 4 * CH), (30, 30, 30))
        for k, c in enumerate(chunk):
            sheet.paste(c, ((k % 4) * CW, (k // 4) * CH))
        sheet.save(os.path.join(HERE, "_sheets", "seg_ui_%d.png" % (s // 16 + 1)))
    json.dump(rows, open(os.path.join(HERE, "_sheets", "seg_ui.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
