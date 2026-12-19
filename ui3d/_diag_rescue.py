"""临时诊断：逐项打印"描边补全"触发条件（bbox 填充率、凸包内非掩码区面积、与边框背景色的中位差）。"""
import os
import sys
import json
import numpy as np
import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import segment                      # noqa: E402
from main import load_image         # noqa: E402

UI3D = os.path.join(ROOT, "ui3d")
man = json.load(open(os.path.join(UI3D, "images", "manifest.json"), encoding="utf-8"))
rows = []
for it in man["items"]:
    iid = it["id"]
    rgb, alpha = load_image(os.path.join(UI3D, "images", iid + ".png"))
    rgb = np.ascontiguousarray(rgb)
    if alpha is not None and 0.005 < (alpha > 24).mean() < 0.97:
        continue
    raw, seg = segment.segment_ui(rgb, alpha, fill_holes=False)
    ys, xs = np.where(raw)
    bb = (xs.max() - xs.min() + 1) * (ys.max() - ys.min() + 1)
    hull = cv2.convexHull(np.column_stack([xs, ys]).astype(np.int32))
    hm = np.zeros(raw.shape, np.uint8)
    cv2.fillPoly(hm, [hull.reshape(-1, 1, 2)], 1)
    inter = hm.astype(bool) & ~raw
    b = max(6, int(0.02 * min(raw.shape)))
    band = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
                           rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
    bg = np.median(band.astype(np.float32), axis=0)
    d = float(np.median(np.linalg.norm(rgb[inter].astype(np.float32) - bg, axis=1))) if inter.any() else -1
    rows.append((iid, seg["mode"], float(raw.mean()), raw.sum() / bb, float(inter.mean()), d))
print("%-26s %-22s %6s %6s %6s %6s" % ("id", "mode", "cov", "fill", "intf", "d"))
for r in sorted(rows, key=lambda r: r[3]):
    print("%-26s %-22s %6.3f %6.3f %6.3f %6.1f%s" % (r[0], r[1], r[2], r[3], r[4], r[5],
                                                    "  <= thin" if r[3] < 0.5 else ""), flush=True)
