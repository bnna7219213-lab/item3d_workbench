"""item3d / 主入口：单张物品图 -> 3D 模型(OBJ/MTL/贴图) + 六视图 + 质量指标

用法:
    python main.py INPUT_IMAGE OUTPUT_DIR [--res 128] [--inflate 0.45]
输出到 OUTPUT_DIR:
    item_model.obj / item_model.mtl / item_texture.png
    preview_{front,back,three_quarter_L,three_quarter_R,top_tilt,profile_R}.png
    preview_grid.png
    report.json
退出码 0 成功；2 输入不可用。
"""
import os
import sys
import json
import argparse
import time
import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from segment import segment_foreground            # noqa: E402
from reconstruct import reconstruct               # noqa: E402
import render_item as RI                          # noqa: E402
import scope as SCOPE                             # noqa: E402

ARTIFACTS = [
    "item_model.obj", "item_model.mtl", "item_texture.png",
    "preview_front.png", "preview_back.png",
    "preview_three_quarter_L.png", "preview_three_quarter_R.png",
    "preview_top_tilt.png", "preview_profile_R.png",
    "preview_grid.png", "report.json",
]


def load_image(path):
    im = Image.open(path)
    alpha = None
    if im.mode in ("RGBA", "LA"):
        im = im.convert("RGBA")
        alpha = np.array(im)[:, :, 3]
        rgb = np.array(im.convert("RGB"))
    else:
        im = im.convert("RGB")
        rgb = np.array(im)
    return rgb, alpha


def _save_previews(out_dir, views):
    for name, img in views.items():
        Image.fromarray(img).save(os.path.join(out_dir, f"preview_{name}.png"))
    order = ["front", "three_quarter_L", "three_quarter_R", "back", "top_tilt", "profile_R"]
    tiles = [Image.fromarray(views[k]) for k in order]
    w, h = tiles[0].size
    grid = Image.new("RGB", (w * 3, h * 2), (24, 26, 32))
    for i, tl in enumerate(tiles):
        grid.paste(tl, ((i % 3) * w, (i // 3) * h))
    grid.save(os.path.join(out_dir, "preview_grid.png"))


def _print_scope(sc):
    for r in sc.get("reasons", []):
        print("[范围提示]", r)
    for h in sc.get("hints", []):
        print("          ", h)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("input"); ap.add_argument("output")
    ap.add_argument("--mode", choices=["legacy", "relief", "scene"], default="relief",
                    help="relief=浮雕板件（默认，适合 UI/图标）；scene=景物景深浮雕（需 depth_est 模型）；legacy=剪影鼓包（旧行为）")
    ap.add_argument("--res", type=int, default=128)
    ap.add_argument("--inflate", type=float, default=0.45)
    ap.add_argument("--back-ratio", type=float, default=0.35)
    ap.add_argument("--tex", type=int, default=1024)
    ap.add_argument("--budget", type=int, default=5000, help="relief 模式的 LOD0 三角面预算")
    args = ap.parse_args(argv)

    os.makedirs(args.output, exist_ok=True)
    t0 = time.time()
    if not os.path.exists(args.input):
        print("input not found:", args.input); return 2
    try:
        rgb, alpha = load_image(args.input)
    except Exception as e:
        print("cannot read image:", e); return 2

    if args.mode == "scene":
        import relief
        import depth_est as DE
        import eval_game as EG
        if not DE.is_available():
            print("scene 模式需要深度模型：先运行 python pipeline/fetch_depth_model.py"); return 2
        depth = DE.estimate_depth(rgb)
        rec = relief.reconstruct_scene(rgb, depth, args.output, budget=args.budget, tex=args.tex)
        if not rec.get("ok"):
            print("reconstruct failed:", rec.get("reason")); return 2
        pv, pf, puv, ptex, pn = RI.preview_arrays(rec)
        _save_previews(args.output, RI.render_views(pv, pf, puv, ptex, pn))
        Image.fromarray((DE.normalize_depth(depth) * 255.0).astype(np.uint8)).save(
            os.path.join(args.output, "item_depth.png"))
        wv, wf = rec["mesh_welded"]
        checks, info = EG.mesh_checks(wv, wf, rec["uv"], rec["tex"], budget=args.budget,
                                      obj_path=rec["obj_path"], uv_faces=rec["uv_faces"])
        summ = EG.summarize({}, checks, info)          # 无真值掩码：不算 IoU 类指标
        report = {
            "input": os.path.basename(args.input),
            "mode": "scene",
            "seg": rec["seg"],
            "scope": {"level": "ok", "reasons": [], "hints": [], "mode": "scene",
                      "note": "scene 模式：整幅景深浮雕板（2.5D），不是真正的 3D 场景"},
            "geometry": rec["metrics"],
            "conformity": None,
            "checks": checks,
            "mesh": info,
            "summary": summ,
            "extra": rec["extra"],
            "params": rec["params"],
            "elapsed_sec": round(time.time() - t0, 3),
            "artifacts": ARTIFACTS + ["item_normal.png", "item_model.glb",
                                     "item_model_lod1.obj", "item_model_lod2.obj", "item_depth.png"],
        }
        with open(os.path.join(args.output, "report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("done. faces=%d usable=%s (scene; 无真值掩码，不算 IoU)" % (info["faces"], summ["usable"]))
        return 0

    if args.mode == "relief":
        import relief
        import eval_game as EG
        rec = relief.reconstruct_relief(rgb, alpha, args.output, budget=args.budget, tex=args.tex)
        if not rec.get("ok"):
            print("reconstruct failed:", rec.get("reason")); return 2
        pv, pf, puv, ptex, pn = RI.preview_arrays(rec)
        _save_previews(args.output, RI.render_views(pv, pf, puv, ptex, pn))
        conf = EG.conformity(rec["verts"], rec["faces"], rec["uv"], rec["tex"],
                             rgb, rec["mask"], rec["holes"])
        wv, wf = rec["mesh_welded"]
        checks, info = EG.mesh_checks(wv, wf, rec["uv"], rec["tex"], budget=args.budget,
                                      obj_path=rec["obj_path"], uv_faces=rec["uv_faces"])
        summ = EG.summarize(conf, checks, info)
        sc = SCOPE.assess_scope(rec["mask"], rec["seg"])
        _print_scope(sc)
        report = {
            "input": os.path.basename(args.input),
            "mode": "relief",
            "seg": rec["seg"],
            "scope": sc,
            "geometry": rec["metrics"],
            "conformity": conf,
            "checks": checks,
            "mesh": info,
            "summary": summ,
            "extra": rec["extra"],
            "params": rec["params"],
            "elapsed_sec": round(time.time() - t0, 3),
            "artifacts": ARTIFACTS + ["item_normal.png", "item_model.glb",
                                     "item_model_lod1.obj", "item_model_lod2.obj"],
        }
        with open(os.path.join(args.output, "report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("done. iou=%.4f faces=%d usable=%s" % (conf["iou"], info["faces"], summ["usable"]))
        return 0

    mask, seg_info = segment_foreground(rgb, alpha)
    sc = SCOPE.assess_scope(mask, seg_info)
    _print_scope(sc)
    rec = reconstruct(rgb, mask, res=args.res, inflate=args.inflate,
                      back_ratio=args.back_ratio, tex_size=args.tex)
    if not rec.get("ok"):
        print("reconstruct failed:", rec.get("reason")); return 2

    verts, faces = rec["verts"], rec["faces"]
    normals, uv, tex = rec["normals"], rec["uv"], rec["tex"]

    # 导出
    obj_path = os.path.join(args.output, "item_model.obj")
    RI.export_obj(obj_path, verts, faces, normals, uv)
    RI.save_texture(os.path.join(args.output, "item_texture.png"), tex)

    # 渲染六视图
    _save_previews(args.output, RI.render_views(verts, faces, uv, tex, normals))

    # 质量指标：正面轮廓 vs 输入 mask 的 IoU（重建忠实度）
    # 用品红专色背景单独渲染，避免背景色与物体色冲突
    sil = RI.eval_silhouette(verts, faces, uv, tex, normals)
    iou = RI.silhouette_iou(sil, mask)

    report = {
        "input": os.path.basename(args.input),
        "seg": seg_info,
        "scope": sc,
        "geometry": rec["metrics"],
        "silhouette_iou_front": round(iou, 4),
        "params": {"res": args.res, "inflate": args.inflate,
                   "back_ratio": args.back_ratio, "tex": args.tex},
        "elapsed_sec": round(time.time() - t0, 3),
        "artifacts": ARTIFACTS,
    }
    with open(os.path.join(args.output, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print("done. iou=%.4f verts=%d faces=%d" % (iou, len(verts), len(faces)))
    return 0


if __name__ == "__main__":
    sys.exit(main())