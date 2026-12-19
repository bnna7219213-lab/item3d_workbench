"""item3d / 游戏可用性评估：符合度 + 游戏 3D 模型要求

符合度（模型 vs 设计图，全部在"参考掩码外接框"对齐后的工作分辨率下计算）：
    iou          正面剪影 IoU
    bfscore      轮廓 F1（容差 = 工作图长边的 1%）
    hole_iou     真孔保留 IoU（设计图无真孔时为 None）
    tex_mae      正面贴图与原图的平均色差（0-255，越低越忠实）
    wall_bleed   侧壁面片采到的贴图颜色与原图轮廓内侧边缘带颜色的平均色差
                 （0-255；贴图边缘扩边、侧壁单独取色时接近 0，侧壁直接采样轮廓像素则很大）

游戏 3D 模型要求（布尔）：
    watertight        水密（无开放边、无非流形边）
    winding           法线朝向一致且朝外（有向体积为正）
    no_degenerate     退化面 / 重复面 / 游离点比例 < 0.1%
    tri_budget        三角面数 <= budget（LOD0）
    uv_valid          UV 全部落在 [0,1]
    uv_no_overlap     UV 岛互不重叠（重叠像素比例 < 1%）
    uv_no_degenerate  侧壁等面片 UV 面积不退化（退化面比例 < 1%）
    tex_pot           贴图边长为 2 的幂
    normalized        导出模型：最大边 = 1、XY 居中、背面贴 z=0、Y 轴向上
    holes_kept        设计图的真孔在模型中保留（召回 >= 0.9；无真孔时为 None）

形状合理性（单独给出，不混入技术指标）：
    thickness_ratio   厚度 / 最大边；UI 板件 > 0.35 视为"气球鼓包"
"""
import numpy as np
import cv2
from scipy import ndimage

WORK = 512          # 工作分辨率（长边）
DEFAULT_BUDGET = 5000


# ---------------- 参考掩码与真孔 ----------------
def find_true_holes(rgb, mask, alpha=None, color_tol=24.0, min_area=0.0004, struct_ratio=0.6):
    """在未填孔的原始掩码里找"被前景包围、但其实是背景"的真孔。

    两类候选：
      A) 掩码内部的背景块（环孔、框内、提手孔）；
      B) 掩码里与主体不连通、颜色却与外侧背景一致的块
         （边框泛洪爬不进被细环围住的中心，会把它误判成前景）。
    判据（两条同时满足）：
      1) 颜色：候选区域颜色接近其附近的外侧背景色；
      2) 结构：候选的最大内切半径 >= struct_ratio * 候选到外侧背景的距离
         （环、框、提手这类"壁比孔薄"的结构才算孔；按钮上的白色图标壁厚，不算）。
    alpha 输入时，透明区域直接视为背景色。
    返回 bool HxW（孔区域）。
    """
    H, W = mask.shape
    f = rgb.astype(np.float32)
    inv = ~mask
    lab, n = ndimage.label(inv)
    if n == 0:
        return np.zeros_like(mask)
    border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    border.discard(0)
    ext = np.isin(lab, list(border))                 # 外侧背景
    if ext.sum() == 0:
        return np.zeros_like(mask)
    dist_to_ext = ndimage.distance_transform_edt(~ext)
    holes = np.zeros_like(mask)

    def near_bg_color(sl, region):
        y0, y1, x0, x1 = sl[0].start, sl[0].stop, sl[1].start, sl[1].stop
        pad = int(max(12, 0.2 * max(y1 - y0, x1 - x0)))
        wy0, wy1 = max(0, y0 - pad), min(H, y1 + pad)
        wx0, wx1 = max(0, x0 - pad), min(W, x1 + pad)
        near = ext[wy0:wy1, wx0:wx1]
        if near.sum() >= 20:
            bg = np.median(f[wy0:wy1, wx0:wx1][near], axis=0)
        else:
            bg = np.median(f[ext], axis=0)
        d = np.linalg.norm(f[sl][region] - bg, axis=1)
        return float(np.median(d)) <= color_tol

    # A) 掩码内部的背景块
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if i in border:
            continue
        region = lab[sl] == i
        if int(region.sum()) < min_area * H * W:
            continue
        r_in = float(ndimage.distance_transform_edt(region).max())
        wall = float(dist_to_ext[sl][region].min())
        if wall > 0 and r_in < struct_ratio * wall:
            continue
        if alpha is not None:
            if float(np.median(alpha[sl][region])) > 24:
                continue
        elif not near_bg_color(sl, region):
            continue
        holes[sl][region] = True

    # B) 颜色与外侧背景一致的前景块（边框泛洪爬不进被细环围住的中心，会把它误判成前景）。
    #    只挖掉其中与背景同色的像素，块内与背景不同色的部分（如中央文字）仍保留为前景。
    mlab, mn = ndimage.label(mask)
    if mn > 0:
        sizes = ndimage.sum(mask, mlab, range(1, mn + 1))
        total = float(sizes.sum())
        for i, sl in enumerate(ndimage.find_objects(mlab), start=1):
            region = mlab[sl] == i
            if int(region.sum()) < min_area * H * W or sizes[i - 1] > 0.7 * total:
                continue
            r_in = float(ndimage.distance_transform_edt(region).max())
            wall = float(dist_to_ext[sl][region].min())
            if wall <= 0 or r_in < struct_ratio * wall:
                continue
            y0, y1, x0, x1 = sl[0].start, sl[0].stop, sl[1].start, sl[1].stop
            pad = int(max(12, 0.2 * max(y1 - y0, x1 - x0)))
            wy0, wy1 = max(0, y0 - pad), min(H, y1 + pad)
            wx0, wx1 = max(0, x0 - pad), min(W, x1 + pad)
            near = ext[wy0:wy1, wx0:wx1]
            bg = np.median(f[wy0:wy1, wx0:wx1][near], axis=0) if near.sum() >= 20 \
                else np.median(f[ext], axis=0)
            d = np.linalg.norm(f[sl] - bg, axis=2)
            if float(np.median(d[region])) > color_tol:
                continue
            holes[sl][region & (d < color_tol)] = True
    return holes


# ---------------- 对齐工作图 ----------------
def make_crop(mask, work=WORK):
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return None
    x0, y0 = int(xs.min()), int(ys.min())
    w, h = int(xs.max()) + 1 - x0, int(ys.max()) + 1 - y0
    s = work / float(max(w, h))
    W2, H2 = max(8, int(round(w * s))), max(8, int(round(h * s)))
    return {"x0": x0, "y0": y0, "w": w, "h": h, "s": s, "W": W2, "H": H2}


def warp_ref(arr, crop, nearest=False):
    """把原图/掩码按 crop 映射到工作分辨率。"""
    x0, y0, w, h = crop["x0"], crop["y0"], crop["w"], crop["h"]
    sub = arr[y0:y0 + h, x0:x0 + w]
    if sub.ndim == 3:
        return cv2.resize(sub, (crop["W"], crop["H"]), interpolation=cv2.INTER_AREA)
    a = sub.astype(np.float32)
    r = cv2.resize(a, (crop["W"], crop["H"]),
                   interpolation=cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR)
    return r > 0.5


def raster_silhouette(verts, faces, crop):
    """模型正交投影到工作图，返回 bool 剪影。

    逐三角填充取并集：cv2.fillPoly 一次传入多个轮廓时按奇偶规则合并，正反面重叠处会互相抵消。
    每个三角形先沿离心方向外推 0.75px，补掉共享边上的细缝；外推量远小于轮廓 F1 的容差。
    """
    p = np.empty((len(verts), 2), np.float64)
    p[:, 0] = (verts[:, 0] - crop["x0"]) * crop["s"]
    p[:, 1] = (verts[:, 1] - crop["y0"]) * crop["s"]
    tri = p[faces]
    cen = tri.mean(1, keepdims=True)
    d = tri - cen
    nrm = np.linalg.norm(d, axis=2, keepdims=True)
    nrm[nrm == 0] = 1.0
    tri = cen + d * (1.0 + 0.75 / nrm)
    polys = np.round(tri * 16.0).astype(np.int32)
    img = np.zeros((crop["H"], crop["W"]), np.uint8)
    for t in polys:
        cv2.fillConvexPoly(img, t.reshape(-1, 1, 2), 255, shift=4)
    return img > 0


def _fit_affine_uv(verts, uv, iters=300, seed=0):
    """拟合 uv = A·[x,y,1]（正面平面投影）。返回 (A, inlier_ratio)。

    图集贴图的模型里正面/背面/侧壁是三套不同的仿射关系，混在一起做最小二乘会谁也拟合不上；
    这里用 RANSAC 找内点最多的那套，并以"内点覆盖的 UV 面积"为准则（正面区域最大）。
    """
    A_ = np.concatenate([verts[:, :2], np.ones((len(verts), 1))], 1)
    n = len(verts)

    def score(c):
        res = np.abs(A_ @ c - uv).max(1)
        inl = res < 2e-3
        if inl.sum() < 10:
            return -1.0, inl
        u, v = uv[inl, 0], uv[inl, 1]
        # 内点数为主、覆盖面积为辅：只穿过零星几个点但跨得很大的偶然解不算
        return float(inl.sum() + 1000.0 * (u.max() - u.min()) * (v.max() - v.min())), inl

    coef, *_ = np.linalg.lstsq(A_, uv, rcond=None)       # 单一投影的模型（整图贴图）一次就全中
    best, best_s = coef, score(coef)[0]
    rng = np.random.default_rng(seed)
    for _ in range(iters):
        i = rng.choice(n, 3, replace=False)
        M = A_[i]
        if abs(np.linalg.det(M)) < 1e-9:
            continue
        try:
            c = np.linalg.solve(M, uv[i])
        except np.linalg.LinAlgError:
            continue
        s = score(c)[0]
        if s > best_s:
            best, best_s = c, s
    inl = score(best)[1]
    return best, float(inl.mean())


def render_front(verts, faces, uv, tex, crop):
    """正面贴图渲染（工作图坐标）。平面投影 UV 用仿射拟合，避免逐三角光栅化。"""
    coef, inl = _fit_affine_uv(verts, uv)
    sil = raster_silhouette(verts, faces, crop)
    H, W = sil.shape
    ys, xs = np.nonzero(sil)
    P = np.stack([(xs + 0.5) / crop["s"] + crop["x0"], (ys + 0.5) / crop["s"] + crop["y0"],
                  np.ones(len(xs))], 1)
    uvw = P @ coef
    TH, TW = tex.shape[:2]
    u = np.clip(uvw[:, 0], 0, 1)
    v = np.clip(uvw[:, 1], 0, 1)
    # UV 按 OBJ 约定 v 向上：贴图行号 = (1 - v) * (TH - 1)
    col = tex[np.clip(((1.0 - v) * (TH - 1)).round().astype(int), 0, TH - 1),
              np.clip((u * (TW - 1)).round().astype(int), 0, TW - 1)]
    out = np.zeros((H, W, 3), np.uint8)
    out[ys, xs] = col
    return out, sil, inl


def boundary_fscore(A, B, tau):
    k = np.ones((3, 3), np.uint8)
    ba = A & ~cv2.erode(A.astype(np.uint8), k).astype(bool)
    bb = B & ~cv2.erode(B.astype(np.uint8), k).astype(bool)
    if ba.sum() == 0 or bb.sum() == 0:
        return 0.0
    da = ndimage.distance_transform_edt(~ba)
    db = ndimage.distance_transform_edt(~bb)
    prec = float((db[ba] <= tau).mean())
    rec = float((da[bb] <= tau).mean())
    return 2 * prec * rec / (prec + rec) if prec + rec > 0 else 0.0


def enclosed_regions(sil, min_area=6):
    """剪影内部被包围的背景块（模型上的孔）。"""
    inv = ~sil
    lab, n = ndimage.label(inv)
    if n == 0:
        return np.zeros_like(sil)
    border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    border.discard(0)
    out = np.zeros_like(sil)
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if i in border:
            continue
        reg = lab[sl] == i
        if reg.sum() >= min_area:
            out[sl][reg] = True
    return out


def conformity(verts, faces, uv, tex, rgb, mask_ref, holes_ref):
    """符合度指标。mask_ref: 元素区域（已填孔）；holes_ref: 真孔区域。"""
    crop = make_crop(mask_ref)
    if crop is None:
        return {"ok": False, "reason": "空参考掩码"}
    ref = warp_ref(mask_ref, crop)
    src = warp_ref(rgb, crop)
    front, sil, inl = render_front(verts, faces, uv, tex, crop)
    inter = (ref & sil).sum()
    union = (ref | sil).sum()
    iou = float(inter / union) if union else 0.0
    tau = 0.01 * max(crop["W"], crop["H"])
    bf = boundary_fscore(ref, sil, tau)
    res = {"ok": True, "iou": round(iou, 4), "bfscore": round(bf, 4),
           "uv_affine_inlier": round(inl, 4)}
    # 真孔
    if holes_ref is not None and holes_ref.any():
        href = warp_ref(holes_ref, crop)
        hmod = enclosed_regions(sil)
        hi = (href & hmod).sum()
        hu = (href | hmod).sum()
        res["hole_iou"] = round(float(hi / hu), 4) if hu else 0.0
        res["hole_recall"] = round(float(hi / href.sum()), 4)
        res["n_holes_ref"] = int(ndimage.label(href)[1])
    else:
        res["hole_iou"] = None
        res["hole_recall"] = None
        res["n_holes_ref"] = 0
    # 贴图忠实度
    k2 = np.ones((5, 5), np.uint8)
    core = cv2.erode((ref & sil).astype(np.uint8), k2).astype(bool)
    if core.sum() > 0:
        d = np.abs(front[core].astype(np.float32) - src[core].astype(np.float32))
        res["tex_mae"] = round(float(d.mean()), 2)
    else:
        res["tex_mae"] = None
    # 侧壁贴图色差：侧壁面片采到的贴图颜色 vs 原图轮廓内侧 1-4px 边缘带的颜色。
    # 贴图未做边缘扩边、侧壁又直接采样轮廓像素时，侧壁会带上抗锯齿混进来的背景色。
    fn, _fa = _face_normals(verts, faces)
    side = np.abs(fn[:, 2]) < 0.35
    d_in = ndimage.distance_transform_edt(mask_ref)
    band = mask_ref & (d_in >= 1) & (d_in <= 4)
    if side.sum() >= 5 and band.sum() >= 20:
        cen = verts[faces][side].mean(1)
        uvc = uv[faces][side].mean(1)
        TH, TW = tex.shape[:2]
        col = tex[np.clip(((1.0 - uvc[:, 1]) * (TH - 1)).round().astype(int), 0, TH - 1),
                  np.clip((uvc[:, 0] * (TW - 1)).round().astype(int), 0, TW - 1)].astype(np.float32)
        H, W = mask_ref.shape
        cy = np.clip(np.round(cen[:, 1]).astype(int), 0, H - 1)
        cx = np.clip(np.round(cen[:, 0]).astype(int), 0, W - 1)
        _, idx_b = ndimage.distance_transform_edt(~band, return_indices=True)
        near = rgb[idx_b[0][cy, cx], idx_b[1][cy, cx]].astype(np.float32)
        res["wall_bleed"] = round(float(np.linalg.norm(col - near, axis=1).mean()), 2)
    else:
        res["wall_bleed"] = None
    return res


def _face_normals(verts, faces):
    tri = verts[faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    a = np.linalg.norm(n, axis=1, keepdims=True)
    a[a == 0] = 1.0
    return n / a, a[:, 0] * 0.5


# ---------------- 网格 / UV / 导出检查 ----------------
def _uv_overlap_ratio(uvf, n=256, shrink=1.0):
    """UV 空间重叠像素比例（不同面片覆盖同一纹素）。uvf: (F,3,2)。

    每个三角形先向重心收缩 shrink 个纹素再填充：相邻三角形共享边时栅格化会互相压到
    同一个纹素，那是计数假象；收缩后仍重叠的才是真的 UV 重叠。
    """
    tri = np.asarray(uvf, np.float64) * (n - 1)
    # 以内心为中心按内切半径等距内缩 shrink 个纹素：相邻三角形之间留出 2*shrink 的缝，
    # 栅格化时共享边不再互相压到同一个纹素。内切半径不足的三角形不参与计数。
    A_, B_, C_ = tri[:, 0], tri[:, 1], tri[:, 2]
    la = np.linalg.norm(C_ - B_, axis=1)
    lb = np.linalg.norm(A_ - C_, axis=1)
    lc = np.linalg.norm(B_ - A_, axis=1)
    per = la + lb + lc
    area = 0.5 * np.abs((B_[:, 0] - A_[:, 0]) * (C_[:, 1] - A_[:, 1])
                        - (B_[:, 1] - A_[:, 1]) * (C_[:, 0] - A_[:, 0]))
    rho = 2.0 * area / np.maximum(per, 1e-12)
    keep = rho > shrink + 0.5
    per_k = per[keep][:, None]
    inc = (la[keep][:, None] * A_[keep] + lb[keep][:, None] * B_[keep]
           + lc[keep][:, None] * C_[keep]) / per_k
    tri = inc[:, None, :] + (tri[keep] - inc[:, None, :]) * ((rho[keep] - shrink) / rho[keep])[:, None, None]
    cnt = np.zeros((n, n), np.int32)
    for t in np.round(tri).astype(np.int32):
        m = np.zeros((n, n), np.uint8)
        cv2.fillConvexPoly(m, t.reshape(-1, 1, 2), 1)
        cnt += m
    cov = (cnt > 0).sum()
    return float((cnt > 1).sum() / cov) if cov else 0.0


def mesh_checks(verts, faces, uv, tex, budget=DEFAULT_BUDGET, obj_path=None, uv_faces=None):
    """游戏 3D 模型要求检查。返回 (checks dict, info dict)。

    verts/faces 为焊接后的索引网格（拓扑检查用）；uv_faces (F,3,2) 给出时按逐角 UV 检查。
    """
    import trimesh
    v = np.asarray(verts, np.float64)
    f = np.asarray(faces, np.int64)
    m = trimesh.Trimesh(vertices=v, faces=f, process=False)
    checks, info = {}, {}
    info["verts"] = int(len(v))
    info["faces"] = int(len(f))
    ext = v.max(0) - v.min(0)
    info["bbox"] = [round(float(e), 3) for e in ext]
    info["thickness_ratio"] = round(float(ext[2] / max(ext[0], ext[1], 1e-9)), 4)
    # 水密 / 绕向
    edges = m.edges_sorted
    if len(edges):
        uniq, cnt = np.unique(edges, axis=0, return_counts=True)
        info["boundary_edges"] = int((cnt == 1).sum())
        info["nonmanifold_edges"] = int((cnt > 2).sum())
    else:
        info["boundary_edges"] = info["nonmanifold_edges"] = 0
    checks["watertight"] = bool(m.is_watertight and info["boundary_edges"] == 0
                                and info["nonmanifold_edges"] == 0)
    vol = float(m.volume) if m.is_watertight else float("nan")
    info["volume"] = round(vol, 3) if vol == vol else None
    checks["winding"] = bool(m.is_winding_consistent and (not np.isnan(vol)) and vol > 0)
    # 退化 / 重复 / 游离
    area = m.area_faces
    deg = float((area <= 1e-12).mean()) if len(area) else 1.0
    dup = float(1.0 - len(np.unique(np.sort(f, axis=1), axis=0)) / max(len(f), 1))
    used = np.zeros(len(v), bool)
    used[f.ravel()] = True
    loose = float(1.0 - used.mean())
    info["degenerate_ratio"] = round(deg, 6)
    info["duplicate_ratio"] = round(dup, 6)
    info["loose_ratio"] = round(loose, 6)
    checks["no_degenerate"] = bool(deg < 1e-3 and dup < 1e-3 and loose < 1e-3)
    checks["tri_budget"] = bool(len(f) <= budget)
    # UV
    uvf = np.asarray(uv_faces, np.float64) if uv_faces is not None else np.asarray(uv, np.float64)[f]
    checks["uv_valid"] = bool(np.isfinite(uvf).all() and uvf.min() >= -1e-6 and uvf.max() <= 1 + 1e-6)
    e1 = uvf[:, 1] - uvf[:, 0]
    e2 = uvf[:, 2] - uvf[:, 0]
    uva = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    info["uv_degenerate_ratio"] = round(float((uva <= 1e-10).mean()), 4)
    checks["uv_no_degenerate"] = bool(info["uv_degenerate_ratio"] < 0.01)
    ov = _uv_overlap_ratio(uvf)
    info["uv_overlap_ratio"] = round(ov, 4)
    checks["uv_no_overlap"] = bool(ov < 0.01)
    # 贴图
    TH, TW = tex.shape[:2]
    checks["tex_pot"] = bool((TH & (TH - 1)) == 0 and (TW & (TW - 1)) == 0)
    # 导出规范
    if obj_path:
        try:
            vv, ff = read_obj_positions(obj_path)
            lo, hi = vv.min(0), vv.max(0)
            e = hi - lo
            c = (lo + hi) / 2
            info["export_bbox"] = [round(float(x), 4) for x in e]
            info["export_center"] = [round(float(x), 4) for x in c]
            info["export_zmin"] = round(float(lo[2]), 4)
            info["export_faces"] = int(len(ff))
            checks["normalized"] = bool(
                abs(max(e) - 1.0) < 0.01 and abs(c[0]) < 0.005 and abs(c[1]) < 0.005
                and abs(lo[2]) < 0.005)
            # 导出文件按位置焊接后应仍然水密、法线朝外（UV/硬边拆点不应破坏拓扑）
            key = np.round(vv * 1e8).astype(np.int64)
            _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
            inv = inv.reshape(-1)
            me = trimesh.Trimesh(vertices=vv[first], faces=inv[ff], process=False)
            checks["export_valid"] = bool(me.is_watertight and me.is_winding_consistent
                                          and me.volume > 0 and len(ff) == len(f))
        except Exception as ex:      # noqa: BLE001
            checks["normalized"] = False
            checks["export_valid"] = False
            info["export_error"] = str(ex)
    else:
        checks["normalized"] = False
        checks["export_valid"] = False
    return checks, info


def read_obj_positions(path):
    """读 OBJ 的 v / f 行，返回 (位置数组, 面索引[按位置重编号])。"""
    vs, fs = [], []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                vs.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                p = line.split()
                fs.append([int(tok.split("/")[0]) - 1 for tok in p[1:4]])
    return np.array(vs, np.float64), np.array(fs, np.int64)


MANDATORY = ["watertight", "winding", "no_degenerate", "tri_budget", "uv_valid",
             "uv_no_overlap", "uv_no_degenerate", "tex_pot", "normalized", "export_valid"]


def summarize(conf, checks, info, hole_tol=0.9):
    """汇总：技术可用 / 形状合理 / 综合。holes_kept 直接写入 checks（无真孔时为 None）。"""
    if conf.get("hole_recall") is not None:
        checks["holes_kept"] = bool(conf["hole_recall"] >= hole_tol)
    else:
        checks["holes_kept"] = None
    tech = all(checks.get(k, False) for k in MANDATORY) and checks.get("holes_kept") is not False
    shape = bool(info.get("thickness_ratio", 1.0) <= 0.35)
    failed = [k for k in MANDATORY if not checks.get(k, False)]
    if checks.get("holes_kept") is False:
        failed.append("holes_kept")
    return {"game_ready_tech": bool(tech), "shape_plausible": shape,
            "usable": bool(tech and shape), "failed": failed}
