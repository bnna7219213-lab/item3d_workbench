"""item3d / 批量一致性测试

对 samples/ 下所有物品图标跑同一套重建管线，汇总：
  - 每张的分割覆盖率、几何指标(顶点/面/体积/bbox)、正面轮廓 IoU、耗时
  - OBJ 是否含 usemtl+vt+vn、MTL 是否引用贴图、贴图文件是否存在
  - trimesh 水密性 is_watertight / is_winding_consistent
输出 consistency/consistency.json 与一张对比拼图。
"""
import os
import sys
import glob
import json
import time
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from segment import segment_foreground          # noqa: E402
from reconstruct import reconstruct             # noqa: E402
import render_item as RI                        # noqa: E402
from main import load_image, ARTIFACTS          # noqa: E402

SAMPLES = os.path.join(HERE, "..", "samples")
OUT = os.path.join(HERE, "..", "consistency")
os.makedirs(OUT, exist_ok=True)


def check_obj(obj_path):
    txt = open(obj_path, encoding="utf-8").read().splitlines()
    has_usemtl = any(l.startswith("usemtl") for l in txt)
    has_vt = any(l.startswith("vt ") for l in txt)
    has_vn = any(l.startswith("vn ") for l in txt)
    nv = sum(1 for l in txt if l.startswith("v "))
    nf = sum(1 for l in txt if l.startswith("f "))
    return {"usemtl": has_usemtl, "vt": has_vt, "vn": has_vn, "n_v": nv, "n_f": nf}


def check_mtl(mtl_path):
    txt = open(mtl_path, encoding="utf-8").read()
    return {"map_Kd": "map_Kd item_texture.png" in txt}


def check_mesh(obj_path):
    try:
        import trimesh
        m = trimesh.load(obj_path, force="mesh")
        return {"watertight": bool(m.is_watertight),
                "winding_consistent": bool(m.is_winding_consistent),
                "euler": int(m.euler_number), "trimesh_verts": int(len(m.vertices))}
    except Exception as e:
        return {"watertight": None, "error": str(e)}


def main():
    files = sorted(glob.glob(os.path.join(SAMPLES, "I*.png")))
    results = []
    for f in files:
        name = os.path.splitext(os.path.basename(f))[0]
        rgb, alpha = load_image(f)
        t0 = time.time()
        mask, seg = segment_foreground(rgb, alpha)
        rec = reconstruct(rgb, mask)
        el = time.time() - t0
        if not rec.get("ok"):
            results.append({"name": name, "ok": False, "reason": rec.get("reason")})
            continue
        v, fc = rec["verts"], rec["faces"]
        sil = RI.eval_silhouette(v, fc, rec["uv"], rec["tex"], rec["normals"])
        iou = RI.silhouette_iou(sil, mask)
        # 落盘检查用产物
        objp = os.path.join(OUT, name, "item_model.obj")
        os.makedirs(os.path.dirname(objp), exist_ok=True)
        RI.export_obj(objp, v, fc, rec["normals"], rec["uv"])
        RI.save_texture(os.path.join(OUT, name, "item_texture.png"), rec["tex"])
        oc = check_obj(objp)
        mc = check_mtl(os.path.join(OUT, name, "item_model.mtl"))
        wc = check_mesh(objp)
        results.append({
            "name": name, "ok": True,
            "bg": seg.get("mode"), "seg_coverage": round(seg.get("coverage", 0), 4),
            "verts": rec["metrics"]["verts"], "faces": rec["metrics"]["faces"],
            "volume_px3": round(rec["metrics"]["volume_px3_abs"], 1),
            "bbox": [round(b, 1) for b in rec["metrics"]["bbox"]],
            "silhouette_iou_front": round(iou, 4),
            "obj": oc, "mtl": mc, "mesh": wc,
            "tex_saved": os.path.exists(os.path.join(OUT, name, "item_texture.png")),
            "elapsed_sec": round(el, 3),
        })
        print(f"{name:16s} ok iou={iou:.3f} v={oc['n_v']} f={oc['n_f']} "
              f"watertight={wc.get('watertight')} el={el:.2f}s")

    # 汇总统计
    ok = [r for r in results if r.get("ok")]
    summary = {}
    if ok:
        for key in ["verts", "faces", "silhouette_iou_front", "volume_px3", "elapsed_sec"]:
            vals = np.array([r[key] for r in ok], float)
            summary[key] = {"min": round(vals.min(), 4), "max": round(vals.max(), 4),
                            "mean": round(vals.mean(), 4), "std": round(vals.std(), 4),
                            "cv_pct": round(100 * vals.std() / max(vals.mean(), 1e-9), 2)}
    out = {"n_total": len(results), "n_ok": len(ok), "per_item": results, "summary": summary}
    with open(os.path.join(OUT, "consistency.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\n=== 一致性汇总 (n=%d) ===" % len(ok))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())