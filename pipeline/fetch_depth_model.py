"""下载 Depth Anything V2 Small（ONNX，Apache-2.0）到 models/depth_anything_v2_small/

用法:
    python pipeline/fetch_depth_model.py                # fp32  model.onnx（≈99 MB）+ preprocessor_config.json
    python pipeline/fetch_depth_model.py --quantized    # int8  model_quantized.onnx（≈27 MB）
    python pipeline/fetch_depth_model.py --force        # 已存在也重下
    python pipeline/fetch_depth_model.py --endpoint https://huggingface.co

默认依次尝试 hf-mirror.com → huggingface.co（也可用环境变量 HF_ENDPOINT 指定单个源）。
下载后写 meta.json：来源 URL、字节数、sha256、许可（Apache-2.0，仅 Small 可商用）。
已存在且大小与 meta.json 一致的文件会跳过。
"""
import os
import sys
import json
import time
import hashlib
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MODEL_DIR = os.path.join(ROOT, "models", "depth_anything_v2_small")

REPO = "onnx-community/depth-anything-v2-small"
ENDPOINTS = ["https://hf-mirror.com", "https://huggingface.co"]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) item3d_workbench/fetch_depth_model"

# 远端路径 -> 本地文件名
FILES_FP32 = {"onnx/model.onnx": "model.onnx", "preprocessor_config.json": "preprocessor_config.json"}
FILES_Q8 = {"onnx/model_quantized.onnx": "model_quantized.onnx", "preprocessor_config.json": "preprocessor_config.json"}


def _human(n):
    return "%.1f MB" % (n / 1e6) if n >= 1e6 else "%d B" % n


def _download(url, dst, timeout=120, chunk=1 << 20):
    """流式下载到 dst；返回写入字节数。失败抛异常。"""
    import requests
    part = dst + ".part"
    n = 0
    t0 = time.time()
    with requests.get(url, headers={"User-Agent": UA}, stream=True, timeout=timeout) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length") or 0)
        last = -1
        with open(part, "wb") as f:
            for b in r.iter_content(chunk_size=chunk):
                if not b:
                    continue
                f.write(b)
                n += len(b)
                if total:
                    pct = int(n * 100 / total)
                    if pct // 20 != last // 20:
                        last = pct
                        print("    %3d%%  %s / %s  (%.0f KB/s)" %
                              (pct, _human(n), _human(total), n / 1024.0 / max(time.time() - t0, 1e-3)), flush=True)
    if total and n != total:
        os.remove(part)
        raise IOError("short read: %d / %d" % (n, total))
    os.replace(part, dst)
    return n


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description="下载 Depth Anything V2 Small ONNX 权重")
    ap.add_argument("--quantized", action="store_true", help="下载 int8 量化版 model_quantized.onnx（≈27 MB）")
    ap.add_argument("--force", action="store_true", help="已存在也重新下载")
    ap.add_argument("--out", default=MODEL_DIR, help="输出目录（默认 %(default)s）")
    ap.add_argument("--endpoint", default=None,
                    help="指定下载源（默认：HF_ENDPOINT 或 hf-mirror.com → huggingface.co）")
    args = ap.parse_args(argv)

    out = args.out
    os.makedirs(out, exist_ok=True)
    files = FILES_Q8 if args.quantized else FILES_FP32
    meta_path = os.path.join(out, "meta.json")
    meta = {}
    if os.path.isfile(meta_path):
        try:
            meta = json.load(open(meta_path, encoding="utf-8"))
        except Exception:
            meta = {}
    saved = meta.setdefault("files", {})

    if args.endpoint:
        endpoints = [args.endpoint.rstrip("/")]
    elif os.environ.get("HF_ENDPOINT"):
        endpoints = [os.environ["HF_ENDPOINT"].rstrip("/")]
    else:
        endpoints = ENDPOINTS

    rc = 0
    for remote, local in files.items():
        dst = os.path.join(out, local)
        if os.path.isfile(dst) and not args.force and local in saved and saved[local].get("bytes") == os.path.getsize(dst):
            print("skip %-28s %s (exists)" % (local, _human(os.path.getsize(dst))))
            continue
        ok = False
        for ep in endpoints:
            url = "%s/%s/resolve/main/%s" % (ep.rstrip("/"), REPO, remote)
            try:
                print("get  %s  <- %s" % (local, url), flush=True)
                t0 = time.time()
                n = _download(url, dst)
                saved[local] = {"repo": REPO, "remote": remote, "url": url, "bytes": n,
                                "sha256": _sha256(dst), "license": "Apache-2.0"}
                print("ok   %-28s %s  %.1fs" % (local, _human(n), time.time() - t0), flush=True)
                ok = True
                break
            except Exception as e:  # noqa: BLE001
                print("FAIL %s : %s" % (url, e), flush=True)
        if not ok:
            rc = 1
    meta.update({"model": "Depth Anything V2 Small (ONNX)", "repo": REPO,
                 "license": "Apache-2.0 (仅 Small 可商用; Base/Large 为 CC-BY-NC-4.0)",
                 "input": "NCHW float32, 长边 518, 宽高为 14 的倍数, ImageNet mean/std",
                 "output": "predicted_depth 同输入 HxW, 相对逆深度(越大越近)",
                 "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"), "files": saved})
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print("done -> %s" % out)
    return rc


if __name__ == "__main__":
    sys.exit(main())
