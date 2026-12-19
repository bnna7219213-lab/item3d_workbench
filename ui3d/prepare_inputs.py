"""ui3d / 按 inputs.json 从 raw/ 裁出单个立体 UI 元素 -> images/<id>.png

用法:
    python ui3d/prepare_inputs.py
输出:
    ui3d/images/<id>.png        每个元素一张，长边限制在 [min_side, max_side]
    ui3d/images/manifest.json   每张输入的来源、许可、裁剪框、尺寸
规则:
    box   : 原件像素坐标 [x0,y0,x1,y1]，裁剪后四周再留 margin 比例的边
    trim  : 用边框泛洪找元素外接框（渐变底也能爬满背景），再留 margin
    透明底: 按 alpha 外接框裁剪
"""
import os
import sys
import json
import numpy as np
from PIL import Image
from scipy import ndimage

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from segment import _border_flood_bg   # noqa: E402

RAW = os.path.join(HERE, "raw")
OUT = os.path.join(HERE, "images")


def load_first_frame(path):
    im = Image.open(path)
    if getattr(im, "is_animated", False):
        im.seek(0)
    return im


def flood_bbox(rgb, margin):
    """边框泛洪背景 -> 前景外接框 (x0,y0,x1,y1)，失败返回 None。"""
    H, W = rgb.shape[:2]
    cands = []
    for tol in (6, 10, 16):
        fg = _border_flood_bg(np.ascontiguousarray(rgb), tol=tol)
        if 0.03 < fg.mean() < 0.90:
            cands.append(fg)
    if not cands:
        # 泛洪爬不满背景（噪点/径向渐变）时退回"离边框背景色足够远"的颜色距离法
        b = max(6, int(0.02 * min(H, W)))
        border = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
                                 rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
        bg = np.median(border, axis=0).astype(np.float32)
        dist = np.linalg.norm(rgb.astype(np.float32) - bg, axis=2)
        for thr in (40.0, 70.0):
            fg = dist > thr
            if 0.03 < fg.mean() < 0.90:
                cands.append(fg)
    if not cands:
        return None
    fg = max(cands, key=lambda m: int(m.sum()))      # 取覆盖最大的候选（背景最干净）
    fg = ndimage.binary_opening(fg, iterations=2)
    ys, xs = np.where(fg)
    if len(ys) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def alpha_bbox(alpha):
    ys, xs = np.where(alpha > 24)
    if len(ys) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def pad_box(box, margin, W, H):
    x0, y0, x1, y1 = box
    p = int(round(margin * max(x1 - x0, y1 - y0)))
    return max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p)


def main():
    os.makedirs(OUT, exist_ok=True)
    cfg = json.load(open(os.path.join(HERE, "inputs.json"), encoding="utf-8"))
    d = cfg["defaults"]
    srcs = {os.path.splitext(os.path.basename(i["image"]))[0]: i
            for i in json.load(open(os.path.join(HERE, "sources.json"), encoding="utf-8"))["items"]}
    # 3dicons 的原图 URL 带 front/premium 等后缀，id 与文件名一致，无需额外映射
    manifest = []
    for it in cfg["inputs"]:
        rel = it["src"]
        path = os.path.normpath(os.path.join(HERE, rel)) if rel.startswith("..") \
            else os.path.join(RAW, rel)
        im = load_first_frame(path)
        W, H = im.size
        has_alpha = im.mode in ("RGBA", "LA") and np.array(im.convert("RGBA"))[:, :, 3].min() < 250
        mg = it.get("margin", d["margin"])
        if "box" in it:
            box = pad_box(tuple(it["box"]), mg, W, H)
        elif has_alpha:
            box = alpha_bbox(np.array(im.convert("RGBA"))[:, :, 3])
            box = pad_box(box, mg, W, H) if box else (0, 0, W, H)
        elif it.get("trim"):
            rgb = np.array(im.convert("RGB"))
            b = flood_bbox(rgb, mg)
            box = pad_box(b, mg, W, H) if b else (0, 0, W, H)
        else:
            box = (0, 0, W, H)
        crop = im.convert("RGBA" if has_alpha else "RGB").crop(box)
        L = max(crop.size)
        target = min(max(L, d["min_side"]), d["max_side"])
        if target != L:
            s = target / float(L)
            crop = crop.resize((max(1, int(round(crop.width * s))),
                                max(1, int(round(crop.height * s)))), Image.LANCZOS)
        dst = os.path.join(OUT, it["id"] + ".png")
        crop.save(dst)
        sid = os.path.splitext(os.path.basename(it["src"]))[0]
        s = srcs.get(sid)
        manifest.append({
            "id": it["id"], "category": it["category"], "note": it.get("note", ""),
            "source_id": sid,
            "source_page": s["page"] if s else "本项目 gen/ 原有 AI 生成样本",
            "license": s["license"] if s else "AI 生成（本项目原有）",
            "src_size": [W, H], "box": [int(v) for v in box],
            "out_size": [crop.width, crop.height], "mode": crop.mode,
        })
        print("%-28s %4dx%-4d %s  <- %s %s" % (it["id"], crop.width, crop.height, crop.mode,
                                               os.path.basename(it["src"]), list(box)))
    with open(os.path.join(OUT, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"n": len(manifest), "items": manifest}, f, ensure_ascii=False, indent=2)
    print("n =", len(manifest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
