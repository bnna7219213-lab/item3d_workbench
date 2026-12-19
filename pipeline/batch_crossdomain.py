"""item3d / 跨域重建测试：游戏UI、植被、建筑 各3张

对 gen/ 下 9 张生成图跑同一套重建管线，按域分组汇总：
  分割覆盖率、几何指标(顶点/面/体积/bbox)、正面轮廓 IoU、水密性、耗时。
输出 gen/跨域重建报告.json 与对比拼图 _gen_recon_sheet.png。
"""
import os
import sys
import glob
import json
import time
import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from segment import segment_foreground          # noqa: E402
from reconstruct import reconstruct             # noqa: E402
import render_item as RI                        # noqa: E402
from main import load_image                     # noqa: E402

GEN = os.path.join(HERE, "..", "gen")
DOMAINS = {"ui": "游戏UI", "veg": "植被", "bld": "建筑"}


def check_mesh(obj_path):
    try:
        import trimesh
        m = trimesh.load(obj_path, force="mesh")
        return {"watertight": bool(m.is_watertight),
                "winding_consistent": bool(m.is_winding_consistent)}
    except Exception as e:
        return {"watertight": None, "error": str(e)}


def main():
    files = sorted(glob.glob(os.path.join(GEN, "*.png")))
    files = [f for f in files if not os.path.basename(f).startswith("_")]
    results = []
    for f in files:
        name = os.path.splitext(os.path.basename(f))[0]
        dom = name.split("_")[0]
        rgb, alpha = load_image(f)
        t0 = time.time()
        mask, seg = segment_foreground(rgb, alpha)
        rec = reconstruct(rgb, mask, res=160)
        el = time.time() - t0
        if not rec.get("ok"):
            results.append({"name": name, "domain": dom, "ok": False,
                            "reason": rec.get("reason")})
            print(f"{name:18s} FAIL {rec.get('reason')}")
            continue
        v, fc = rec["verts"], rec["faces"]
        sil = RI.eval_silhouette(v, fc, rec["uv"], rec["tex"], rec["normals"])
        iou = RI.silhouette_iou(sil, mask)
        outd = os.path.join(GEN, "recon", name)
        os.makedirs(outd, exist_ok=True)
        RI.export_obj(os.path.join(outd, "item_model.obj"), v, fc, rec["normals"], rec["uv"])
        RI.save_texture(os.path.join(outd, "item_texture.png"), rec["tex"])
        views = RI.render_views(v, fc, rec["uv"], rec["tex"], rec["normals"], W=384, H=384)
        for vn, im in views.items():
            Image.fromarray(im).save(os.path.join(outd, f"preview_{vn}.png"))
        wc = check_mesh(os.path.join(outd, "item_model.obj"))
        results.append({
            "name": name, "domain": dom, "domain_cn": DOMAINS[dom], "ok": True,
            "seg_mode": seg.get("mode"), "seg_coverage": round(seg.get("coverage", 0), 4),
            "verts": rec["metrics"]["verts"], "faces": rec["metrics"]["faces"],
            "volume_px3": round(rec["metrics"]["volume_px3_abs"], 1),
            "bbox": [round(b, 1) for b in rec["metrics"]["bbox"]],
            "silhouette_iou_front": round(iou, 4),
            "watertight": wc.get("watertight"),
            "elapsed_sec": round(el, 3),
        })
        print(f"{name:18s} {DOMAINS[dom]:5s} iou={iou:.3f} v={rec['metrics']['verts']:6d} "
              f"cov={seg.get('coverage'):.3f} watertight={wc.get('watertight')} el={el:.2f}s")

    # 按域分组汇总
    by_dom = {}
    for r in results:
        if not r.get("ok"):
            continue
        by_dom.setdefault(r["domain_cn"], []).append(r["silhouette_iou_front"])
    summary = {}
    for dom, ious in by_dom.items():
        a = np.array(ious)
        summary[dom] = {"n": len(a), "iou_mean": round(a.mean(), 4),
                        "iou_min": round(a.min(), 4), "iou_max": round(a.max(), 4)}
    out = {"n_total": len(results), "per_item": results, "by_domain": summary}
    with open(os.path.join(GEN, "跨域重建报告.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\n=== 跨域汇总 ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())