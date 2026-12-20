"""item3d / 立体 UI 验证集批量评估（符合度 + 游戏 3D 模型要求）

用法:
    python pipeline/batch_ui3d.py --mode legacy            # 旧管线（剪影鼓包）基线
    python pipeline/batch_ui3d.py --mode relief            # 浮雕板件管线
    python pipeline/batch_ui3d.py --mode relief --only D01,D15 --force
输出（ui3d/<mode>/）:
    <id>/item_model.obj|.mtl|item_texture.png|item_normal.png  模型产物
    <id>/sheet.png        单项对比条：原图 | 参考掩码 | 正面 | 3/4 | 侧视
    report.json           逐项指标 + 汇总
    report.md             可读汇总表
    _sheet_*.png          汇总拼图
参考掩码与真孔在两种模式下共用（缓存在 ui3d/ref/），保证前后对比可比。
"""
import os
import sys
import json
import time
import argparse
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from segment import segment_foreground          # noqa: E402
from reconstruct import reconstruct             # noqa: E402
import render_item as RI                        # noqa: E402
import eval_game as EG                          # noqa: E402
from main import load_image                     # noqa: E402

UI3D = os.path.join(ROOT, "ui3d")
IMG = os.path.join(UI3D, "images")
REF = os.path.join(UI3D, "ref_v2")   # 分割/真孔逻辑改过就换目录，避免复用旧参考掩码
KNOWN = os.path.join(UI3D, "known_failures.json")   # 人工判定的已知失败 / 域外样本


def load_known(mode):
    """读取人工判定清单，只返回与当前 mode 匹配的项。"""
    if not os.path.exists(KNOWN):
        return {}
    items = json.load(open(KNOWN, encoding="utf-8")).get("items", {})
    return {k: v for k, v in items.items() if v.get("mode", "relief") == mode}


# ---------------- 参考掩码（两种模式共用） ----------------
def get_reference(item_id, rgb, alpha, refresh=False):
    """参考掩码（元素区域，已填孔）与真孔区域。两种模式共用，结果缓存。

    真孔只能在"未填孔"的原始掩码上找：颜色接近附近外侧背景、且壁比孔薄。
    """
    os.makedirs(REF, exist_ok=True)
    p = os.path.join(REF, item_id + ".npz")
    if os.path.exists(p) and not refresh:
        d = np.load(p)
        return d["mask"], d["holes"]
    from segment import _fill_holes, segment_ui
    raw, _seg = segment_ui(rgb, alpha, fill_holes=False)
    holes = EG.find_true_holes(rgb, raw, alpha)
    mask = _fill_holes(raw) & ~holes
    np.savez_compressed(p, mask=mask, holes=holes)
    return mask, holes


# ---------------- 两种管线 ----------------
def run_legacy(rgb, alpha, out_dir, res=160, budget=EG.DEFAULT_BUDGET):
    """旧管线：分割 -> 剪影鼓包 -> marching cubes -> 整图贴图。"""
    mask, seg = segment_foreground(rgb, alpha)
    rec = reconstruct(rgb, mask, res=res)
    if not rec.get("ok"):
        return {"ok": False, "reason": rec.get("reason"), "seg": seg, "mask": mask}
    obj = os.path.join(out_dir, "item_model.obj")
    RI.export_obj(obj, rec["verts"], rec["faces"], rec["normals"], rec["uv"])
    RI.save_texture(os.path.join(out_dir, "item_texture.png"), rec["tex"])
    rec.update(obj_path=obj, seg=seg, mask=mask, params={"mode": "legacy", "res": res})
    return rec


def run_relief(rgb, alpha, out_dir, res=160, budget=EG.DEFAULT_BUDGET):
    """新管线：孔洞感知分割 -> 浮雕高度场 -> 板件网格 -> 减面 -> 图集贴图 + 法线贴图。"""
    import relief
    rec = relief.reconstruct_relief(rgb, alpha, out_dir, budget=budget)
    if not rec.get("ok"):
        return rec
    rec.setdefault("params", {}).update({"mode": "relief", "budget": budget})
    # 每级 LOD 相对 LOD0 的轮廓 IoU（质量门控预算的依据），随 extra 一起进 report.json
    rec.setdefault("extra", {})["lod_iou"] = (rec.get("metrics") or {}).get("lod_iou")
    rec["extra"]["lod_src"] = (rec.get("metrics") or {}).get("lod_src")
    return rec


# ---------------- 单项对比条 ----------------
def _font(sz=16):
    try:
        return ImageFont.truetype("C:/Windows/Fonts/arial.ttf", sz)
    except Exception:      # noqa: BLE001
        return ImageFont.load_default()


def preview_arrays(rec):
    """转成预览渲染器的约定：模型 y 向上、贴图 v 向下。

    管线内部是图像空间（y 向下）+ OBJ 的 v 向上；渲染器两者都按相反方向处理，
    对"整图即贴图"的旧管线恰好抵消，对图集贴图的新管线会采样错行，所以这里统一转换。
    """
    v = np.array(rec["verts"], np.float64)
    n = np.array(rec["normals"], np.float64)
    uv = np.array(rec["uv"], np.float64)
    if rec.get("params", {}).get("mode") == "relief":
        v = v.copy(); v[:, 1] *= -1.0
        n = n.copy(); n[:, 1] *= -1.0
        uv = uv.copy(); uv[:, 1] = 1.0 - uv[:, 1]
    return v, np.asarray(rec["faces"]), uv, rec["tex"], n


def item_sheet(item_id, rgb, mask_ref, holes_ref, rec, conf, checks, summ, path, cell=300):
    font = _font(15)
    tiles = []
    # 1) 原图
    src = Image.fromarray(rgb)
    src.thumbnail((cell, cell), Image.LANCZOS)
    t = Image.new("RGB", (cell, cell), (40, 40, 40))
    t.paste(src, ((cell - src.width) // 2, (cell - src.height) // 2), src if src.mode == "RGBA" else None)
    tiles.append(("input", t))
    # 2) 参考掩码叠加（绿=元素，红=真孔）
    ov = rgb.astype(np.float32).copy()
    ov[mask_ref] = ov[mask_ref] * 0.45 + np.array([0, 255, 0]) * 0.55
    if holes_ref.any():
        ov[holes_ref] = ov[holes_ref] * 0.3 + np.array([255, 0, 0]) * 0.7
    o = Image.fromarray(ov.clip(0, 255).astype(np.uint8))
    o.thumbnail((cell, cell), Image.LANCZOS)
    t = Image.new("RGB", (cell, cell), (40, 40, 40))
    t.paste(o, ((cell - o.width) // 2, (cell - o.height) // 2))
    tiles.append(("ref mask (G) / holes (R)", t))
    if rec.get("ok"):
        pv, pf, puv, ptex, pn = RI.preview_arrays(rec)
        views = RI.render_views_fast(pv, pf, puv, ptex, pn, W=cell, H=cell)
        for vn in ("front", "three_quarter_R", "profile_R"):
            tiles.append((vn, Image.fromarray(views[vn])))
    else:
        for vn in ("front", "three_quarter_R", "profile_R"):
            t = Image.new("RGB", (cell, cell), (60, 20, 20))
            ImageDraw.Draw(t).text((10, 10), "FAILED: " + str(rec.get("reason")), fill=(255, 255, 255), font=font)
            tiles.append((vn, t))
    W = cell * len(tiles)
    H = cell + 44
    sheet = Image.new("RGB", (W, H), (24, 26, 32))
    d = ImageDraw.Draw(sheet)
    for i, (name, im) in enumerate(tiles):
        sheet.paste(im, (i * cell, 44))
        d.text((i * cell + 4, 2), name, fill=(200, 200, 200), font=font)
    ok = summ.get("usable")
    col = (120, 255, 120) if ok else ((255, 200, 80) if summ.get("game_ready_tech") else (255, 110, 110))
    txt = "%s  IoU %.3f  BF %.3f  holes %s  tris %s  %s" % (
        item_id, conf.get("iou", 0), conf.get("bfscore", 0),
        "-" if conf.get("hole_iou") is None else "%.2f" % conf["hole_iou"],
        rec.get("metrics", {}).get("faces", "-"),
        "USABLE" if ok else ("tech-ok/shape?" if summ.get("game_ready_tech") else "FAIL: " + ",".join(summ.get("failed", []))))
    d.text((4, 22), txt, fill=col, font=font)
    sheet.save(path)
    return sheet


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["legacy", "relief"], default="relief")
    ap.add_argument("--only", default="", help="逗号分隔的 id 前缀")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--res", type=int, default=160)
    ap.add_argument("--budget", type=int, default=EG.DEFAULT_BUDGET)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--refresh-ref", action="store_true", help="重算参考掩码与真孔缓存")
    ap.add_argument("--no-sheet", action="store_true")
    args = ap.parse_args(argv)

    man = json.load(open(os.path.join(IMG, "manifest.json"), encoding="utf-8"))
    items = man["items"]
    if args.only:
        keys = [k for k in args.only.split(",") if k]
        items = [it for it in items if any(it["id"].startswith(k) for k in keys)]
    if args.limit:
        items = items[:args.limit]
    out_root = os.path.join(UI3D, args.mode)
    os.makedirs(out_root, exist_ok=True)
    runner = run_legacy if args.mode == "legacy" else run_relief

    results = []
    sheets = []
    t_all = time.time()
    for n, it in enumerate(items, 1):
        iid = it["id"]
        out_dir = os.path.join(out_root, iid)
        os.makedirs(out_dir, exist_ok=True)
        rp = os.path.join(out_root, iid, "result.json")
        if os.path.exists(rp) and not args.force:
            results.append(json.load(open(rp, encoding="utf-8")))
            print("[%2d/%d] %-28s cached" % (n, len(items), iid))
            continue
        rgb, alpha = load_image(os.path.join(IMG, iid + ".png"))
        mask_ref, holes_ref = get_reference(iid, rgb, alpha, refresh=args.refresh_ref)
        t0 = time.time()
        try:
            rec = runner(rgb, alpha, out_dir, res=args.res, budget=args.budget)
        except Exception as e:      # noqa: BLE001
            rec = {"ok": False, "reason": "%s: %s" % (type(e).__name__, e)}
        el = time.time() - t0
        res = {"id": iid, "category": it["category"], "note": it.get("note", ""),
               "source_page": it.get("source_page", ""), "license": it.get("license", ""),
               "size": list(rgb.shape[:2][::-1]),
               "ref_coverage": round(float(mask_ref.mean()), 4),
               "n_holes_ref": int(ndimage_label(holes_ref)),
               "ok": bool(rec.get("ok")), "elapsed_sec": round(el, 2)}
        if rec.get("ok"):
            conf = EG.conformity(rec["verts"], rec["faces"], rec["uv"], rec["tex"],
                                 rgb, mask_ref, holes_ref)
            if "mesh_welded" in rec:
                wv, wf = rec["mesh_welded"]
                checks, info = EG.mesh_checks(wv, wf, rec["uv"], rec["tex"], budget=args.budget,
                                              obj_path=rec.get("obj_path"), uv_faces=rec.get("uv_faces"))
            else:
                checks, info = EG.mesh_checks(rec["verts"], rec["faces"], rec["uv"], rec["tex"],
                                              budget=args.budget, obj_path=rec.get("obj_path"))
            summ = EG.summarize(conf, checks, info)
            res.update({"seg": {k: v for k, v in rec.get("seg", {}).items()},
                       "params": rec.get("params", {}), "conformity": conf,
                       "checks": checks, "mesh": info, "summary": summ,
                       "extra": rec.get("extra", {})})
            print("[%2d/%d] %-28s IoU %.3f BF %.3f tris %6d %s  %.1fs" % (
                n, len(items), iid, conf["iou"], conf["bfscore"], info["faces"],
                "USABLE" if summ["usable"] else "FAIL " + ",".join(summ["failed"]), el))
        else:
            res.update({"reason": rec.get("reason")})
            print("[%2d/%d] %-28s FAILED %s" % (n, len(items), iid, rec.get("reason")))
        with open(rp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        results.append(res)
        if not args.no_sheet:
            try:
                sheets.append(item_sheet(iid, rgb, mask_ref, holes_ref, rec,
                                         res.get("conformity", {}), res.get("checks", {}),
                                         res.get("summary", {}), os.path.join(out_dir, "sheet.png")))
            except Exception as e:      # noqa: BLE001
                print("   sheet failed:", e)

    # 汇总
    ok = [r for r in results if r.get("ok")]
    def mean(key, sub=None):
        vals = [r["conformity"].get(key) for r in ok
                if r["conformity"].get(key) is not None and (sub is None or sub(r))]
        return round(float(np.mean(vals)), 4) if vals else None
    # 人工判定的已知失败 / 域外样本：只打标记，不改自动检查结果；只统计本次运行包含的项
    known = load_known(args.mode)
    _ids = {r["id"] for r in results}
    known = {k: v for k, v in known.items() if k in _ids}
    for r in results:
        k = known.get(r["id"])
        if k:
            r["known"] = k["kind"]
            r["known_reason"] = k["reason"]
    summary = {
        "mode": args.mode, "n_total": len(results), "n_ok": len(ok),
        "iou_mean": mean("iou"), "bfscore_mean": mean("bfscore"),
        "hole_iou_mean": mean("hole_iou", lambda r: r["conformity"].get("hole_iou") is not None),
        "tex_mae_mean": mean("tex_mae"), "wall_bleed_mean": mean("wall_bleed"),
        "tris_mean": round(float(np.mean([r["mesh"]["faces"] for r in ok])), 1) if ok else None,
        "thickness_ratio_mean": round(float(np.mean([r["mesh"]["thickness_ratio"] for r in ok])), 4) if ok else None,
        "check_pass": {k: int(sum(1 for r in ok if r["checks"].get(k))) for k in EG.MANDATORY + ["holes_kept"]},
        "n_items_with_holes": int(sum(1 for r in ok if r["conformity"].get("hole_recall") is not None)),
        "n_iou_ge_0.9": int(sum(1 for r in ok if r["conformity"]["iou"] >= 0.9)),
        "n_game_ready_tech": int(sum(1 for r in ok if r["summary"]["game_ready_tech"])),
        "n_shape_plausible": int(sum(1 for r in ok if r["summary"]["shape_plausible"])),
        "n_usable": int(sum(1 for r in ok if r["summary"]["usable"])),
        "known_failures": sorted(i for i, v in known.items() if v["kind"] == "known_failure"),
        "out_of_domain": sorted(i for i, v in known.items() if v["kind"] == "out_of_domain"),
        "n_usable_visual": int(sum(1 for r in ok if r["summary"]["usable"] and r["id"] not in known)),
        "elapsed_sec": round(time.time() - t_all, 1),
    }
    with open(os.path.join(out_root, "report.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "per_item": results}, f, ensure_ascii=False, indent=2)
    write_md(results, summary, os.path.join(out_root, "report.md"))
    if sheets:
        make_pages(sheets, out_root)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def ndimage_label(m):
    from scipy import ndimage
    return ndimage.label(m)[1]


def write_md(results, summary, path):
    known = {r["id"]: r for r in results if r.get("known")}
    L = ["# 立体 UI 验证集报告（mode=%s）" % summary["mode"], "",
         "- 样本 %d，成功 %d；技术可用 %d，形状合理 %d，综合可用 %d（数值）" % (
             summary["n_total"], summary["n_ok"], summary["n_game_ready_tech"],
             summary["n_shape_plausible"], summary["n_usable"])]
    if known:
        L.append("- 视觉可用 %d：已扣除人工判定的已知失败 %d 张（%s）与域外样本 %d 张（%s），"
                 "自动检查结果不受影响，明细见 `ui3d/REPORT.md` 第 5 节" % (
                     summary.get("n_usable_visual", summary["n_usable"]),
                     len(summary.get("known_failures", [])), "、".join(summary.get("known_failures", [])) or "-",
                     len(summary.get("out_of_domain", [])), "、".join(summary.get("out_of_domain", [])) or "-"))
    L += ["- 平均 IoU %s，轮廓 F1 %s，真孔 IoU %s，贴图色差 %s，侧壁色差 %s" % (
              summary["iou_mean"], summary["bfscore_mean"], summary["hole_iou_mean"],
              summary["tex_mae_mean"], summary["wall_bleed_mean"]),
          "- 平均面数 %s，平均厚宽比 %s" % (summary["tris_mean"], summary["thickness_ratio_mean"]),
          "", "| id | 类别 | IoU | 轮廓F1 | 真孔IoU | 贴图色差 | 侧壁色差 | 面数 | 厚宽比 | 技术 | 形状 | 未通过 | 备注 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        note = {"known_failure": "已知失败", "out_of_domain": "域外样本"}.get(r.get("known"), "-")
        if not r.get("ok"):
            L.append("| %s | %s | - | - | - | - | - | - | - | - | - | %s | %s |" % (
                r["id"], r["category"], r.get("reason"), note))
            continue
        c, m, s = r["conformity"], r["mesh"], r["summary"]
        L.append("| %s | %s | %.3f | %.3f | %s | %s | %s | %d | %.3f | %s | %s | %s | %s |" % (
            r["id"], r["category"], c["iou"], c["bfscore"],
            "-" if c["hole_iou"] is None else "%.2f" % c["hole_iou"],
            c["tex_mae"], c["wall_bleed"], m["faces"], m["thickness_ratio"],
            "✓" if s["game_ready_tech"] else "✗", "✓" if s["shape_plausible"] else "✗",
            ", ".join(s["failed"]) or "-", note))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def make_pages(sheets, out_root, rows=5):
    per = rows
    for i in range(0, len(sheets), per):
        chunk = sheets[i:i + per]
        W = max(s.width for s in chunk)
        H = sum(s.height for s in chunk)
        page = Image.new("RGB", (W, H), (24, 26, 32))
        y = 0
        for s in chunk:
            page.paste(s, (0, y))
            y += s.height
        page.save(os.path.join(out_root, "_sheet_%d.png" % (i // per + 1)))


if __name__ == "__main__":
    sys.exit(main())
