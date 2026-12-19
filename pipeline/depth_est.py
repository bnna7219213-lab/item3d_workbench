"""Depth Anything V2 Small（ONNX）单目深度推理封装 —— 给「景物 → 3D 浮雕」场景模式用

- 模型：models/depth_anything_v2_small/model.onnx（或 model_quantized.onnx）
        由 `python pipeline/fetch_depth_model.py` 下载（Apache-2.0，仅 Small 可商用）
- 依赖：onnxruntime（已装）；不需要 torch / transformers
- 输入：uint8 RGB HxWx3（4 通道会丢 alpha，灰度会复制成 3 通道）
- 输出：float32 HxW 相对逆深度（越大越近，无绝对尺度），已插值回原图尺寸
- 预处理：长边缩到 518、宽高取 14 的倍数（与 HF 的 keep_aspect_ratio + ensure_multiple_of 14 一致）、
          /255、ImageNet mean/std、NCHW；输出尺寸为 14 的倍数，再双线性插值回原尺寸

用法（冒烟）:
    python pipeline/depth_est.py IMAGE [--long-side 518] [--repeat 3] [--json]
"""
import os
import sys
import json
import time
import argparse
from functools import lru_cache

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODEL_DIR = os.path.join(ROOT, "models", "depth_anything_v2_small")
MODEL_FILES = ("model.onnx", "model_quantized.onnx")   # 优先 fp32
LONG_SIDE = 518
DIV = 14                                               # DINOv2/DPT 的 patch 倍数
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


def find_model(model_dir=None, path=None):
    """找不到返回 None。path 显式给了就只认它。"""
    if path:
        return path if os.path.isfile(path) else None
    d = model_dir or MODEL_DIR
    for fn in MODEL_FILES:
        p = os.path.join(d, fn)
        if os.path.isfile(p):
            return p
    return None


def is_available(model_dir=None, path=None):
    if find_model(model_dir, path) is None:
        return False
    try:
        import onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


@lru_cache(maxsize=2)
def get_session(model_path):
    """按路径缓存 InferenceSession（onnxruntime CPU）。"""
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.log_severity_level = 3
    return ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])


def prep_size(h, w, long_side=LONG_SIDE):
    """长边缩到 long_side，宽高各自取 14 的倍数（最小 14）。"""
    s = float(long_side) / float(max(h, w))
    nh = max(DIV, int(round(h * s / DIV)) * DIV)
    nw = max(DIV, int(round(w * s / DIV)) * DIV)
    return nh, nw


def _as_rgb_uint8(rgb):
    a = np.asarray(rgb)
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    if a.ndim == 2:
        a = np.stack([a] * 3, -1)
    if a.ndim == 3 and a.shape[2] == 4:
        a = a[:, :, :3]
    if a.ndim != 3 or a.shape[2] != 3:
        raise ValueError("expected HxWx3 RGB, got %r" % (a.shape,))
    return np.ascontiguousarray(a)


def preprocess(rgb, long_side=LONG_SIDE):
    """返回 (NCHW float32 [1,3,nh,nw], (nh, nw))。"""
    import cv2
    rgb = _as_rgb_uint8(rgb)
    H, W = rgb.shape[:2]
    nh, nw = prep_size(H, W, long_side)
    if (nh, nw) != (H, W):
        interp = cv2.INTER_AREA if nh < H else cv2.INTER_LINEAR
        rgb = cv2.resize(rgb, (nw, nh), interpolation=interp)
    x = rgb.astype(np.float32) / 255.0
    x = (x - MEAN) / STD
    x = np.ascontiguousarray(x.transpose(2, 0, 1)[None], dtype=np.float32)
    return x, (nh, nw)


def postprocess(depth, size_hw):
    """depth: (nh,nw) 或 (1,nh,nw)；返回原图 (H,W) float32。size_hw=(H,W)。"""
    import cv2
    d = np.asarray(depth, dtype=np.float32)
    if d.ndim == 3:
        d = d[0]
    H, W = int(size_hw[0]), int(size_hw[1])
    if d.shape[:2] != (H, W):
        d = cv2.resize(d, (W, H), interpolation=cv2.INTER_LINEAR)
    return d.astype(np.float32)


def normalize_depth(depth, lo=2.0, hi=98.0):
    """按图内百分位把相对逆深度归一到 [0,1]（0=最远，1=最近）。"""
    d = np.asarray(depth, dtype=np.float32)
    a, b = np.percentile(d, [lo, hi])
    if not np.isfinite(a) or not np.isfinite(b) or b - a < 1e-6:
        return np.zeros_like(d, dtype=np.float32)
    return np.clip((d - a) / (b - a), 0.0, 1.0).astype(np.float32)


def estimate_depth(rgb, model_path=None, long_side=LONG_SIDE):
    """单张 RGB -> float32 HxW 相对逆深度（越大越近）。"""
    p = find_model(path=model_path)
    if p is None:
        raise RuntimeError("深度模型不存在：%s（先跑 python pipeline/fetch_depth_model.py）" % (model_path or MODEL_DIR))
    rgb = _as_rgb_uint8(rgb)
    H, W = rgb.shape[:2]
    x, _sz = preprocess(rgb, long_side)
    sess = get_session(p)
    name = sess.get_inputs()[0].name
    out = sess.run(None, {name: x})[0]
    return postprocess(out, (H, W))


def model_info(model_dir=None, path=None):
    p = find_model(model_dir, path)
    if p is None:
        return {"available": False, "path": None}
    return {"available": is_available(path=p), "path": p, "bytes": os.path.getsize(p),
            "source": "models/depth_anything_v2_small"}


def main(argv=None):
    from PIL import Image
    ap = argparse.ArgumentParser(description="Depth Anything V2 Small ONNX 单张深度推理冒烟")
    ap.add_argument("image")
    ap.add_argument("--long-side", type=int, default=LONG_SIDE)
    ap.add_argument("--repeat", type=int, default=1, help="重复次数（取中位耗时）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    im = Image.open(args.image).convert("RGB")
    rgb = np.asarray(im)
    t0 = time.perf_counter()
    d = estimate_depth(rgb, long_side=args.long_side)
    first = time.perf_counter() - t0
    ts = [first]
    for _ in range(max(0, args.repeat - 1)):
        t0 = time.perf_counter()
        d = estimate_depth(rgb, long_side=args.long_side)
        ts.append(time.perf_counter() - t0)
    info = model_info()
    res = {"image": os.path.basename(args.image), "input_hw": list(rgb.shape[:2]),
           "prep_hw": list(prep_size(rgb.shape[0], rgb.shape[1], args.long_side)),
           "output_hw": list(d.shape), "min": float(d.min()), "median": float(np.median(d)),
           "max": float(d.max()), "elapsed_first_s": round(first, 3),
           "elapsed_median_s": round(float(np.median(ts)), 3), "model": info["path"],
           "model_mb": round(info.get("bytes", 0) / 1e6, 1)}
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("input %dx%d -> prep %dx%d -> output %dx%d | min %.2f median %.2f max %.2f | %.2f s (median %.2f s, n=%d)"
              % (res["input_hw"][1], res["input_hw"][0], res["prep_hw"][1], res["prep_hw"][0],
                 res["output_hw"][1], res["output_hw"][0], res["min"], res["median"], res["max"],
                 res["elapsed_first_s"], res["elapsed_median_s"], len(ts)))
        print("model: %s (%.1f MB)" % (res["model"], res["model_mb"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
