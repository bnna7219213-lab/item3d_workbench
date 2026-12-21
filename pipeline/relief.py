"""item3d / 浮雕板件重建（relief 模式）

单张立体 UI 设计图 -> 板件 + 浮雕 + 真孔 + 游戏可用网格。

流程：
  1. 孔洞感知分割：元素区域 mask + 真孔 holes（环孔、框内、提手孔都保留）
  2. 高度场：板厚 T、倒角半径 r；正面高度 zf = 侧壁高 + 圆弧倒角 + 亮度浮雕
  3. SDF 体素场 max(f2d, z - zf, -z) -> marching cubes 得到水密高模
  4. 二次误差减面到面数预算（fast-simplification；缺失时退化为直接建低分辨率网格）
  5. 图集：正面（边缘扩边）/ 背面（底色）/ 侧壁（边缘色带）三区 + 法线贴图
  6. 导出：OBJ/MTL/贴图/法线贴图/GLB + LOD1/LOD2；单位化、Y 轴向上、背面贴 z=0

坐标约定：
  内部与评估用"图像空间"——x 向右、y 向下、z 朝向观察者，单位为原图像素；
  导出时归一化为最大边 = 1、XY 居中、背面贴 z=0、Y 轴向上（镜像 y 并翻转绕向）。
"""
import os
import numpy as np
import cv2
from scipy import ndimage
from skimage import measure
from PIL import Image

from segment import segment_ui, _fill_holes   # noqa: F401
import eval_game as EG
import render_item as RI

DEFAULTS = {
    "thickness": 0.12,     # 板厚 / sqrt(宽*高)，并受 0.30*短边 限制
    "bevel": 0.5,          # 倒角半径 / 板厚
    "detail": 0.25,        # 浮雕幅度 / 板厚
    "geo_smooth": 0.008,   # 几何浮雕的平滑尺度 / 长边（细节交给法线贴图）
    "grid_res": 224,       # 高模体素分辨率（长边）
    "budget": 5000,        # LOD0 三角面预算
    "tex": 1024,           # 贴图边长
    "crease_deg": 45.0,    # 硬边夹角阈值
    "lods": (1.0, 0.33, 0.10),
}

LOD_IOU_MIN = 0.95     # LOD 轮廓 IoU 下限：粗体素兜底低于它时，允许该级放宽（普通 2× 目标 / 带真孔 3× 目标，且 ≤20% / 30% LOD0）


# ---------------- 1. 分割 ----------------
def segment_holes(rgb, alpha):
    """返回 (mask, holes, seg)。mask 为元素区域（已填孔并挖掉真孔）。"""
    raw, seg = segment_ui(rgb, alpha, fill_holes=False)
    holes = EG.find_true_holes(rgb, raw, alpha)
    mask = _fill_holes(raw) & ~holes
    seg = dict(seg)
    seg["n_holes"] = int(ndimage.label(holes)[1])
    seg["mode"] = seg.get("mode", "?") + "+holes"
    return mask, holes, seg


# ---------------- 2. 高度场 ----------------
def _luminance(rgb):
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(np.float32) / 255.0


def height_field(rgb, mask, p):
    """正面高度场 zf（像素单位）。背面在 z=0。

    zf = 侧壁高 wall + 圆弧倒角 bevel(d) + 亮度浮雕 detail * taper(d)
    d 为到轮廓的内侧距离；亮度浮雕在轮廓处收敛为 0，避免边缘起刺。
    """
    H, W = mask.shape
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return None
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    bw, bh = x1 - x0, y1 - y0
    T = min(p["thickness"] * np.sqrt(float(bw) * bh), 0.30 * min(bw, bh))
    T = max(T, 2.0)
    # 图集/UV 用的包围盒向四周扩 2px：轮廓平滑后网格可能比掩码外接框大 1px，
    # 扩边后所有顶点都落在 [0,1] 内，不会因为裁剪产生零面积 UV
    pad = max(2, int(round(0.004 * min(bw, bh))))
    bx0, by0 = max(0, x0 - pad), max(0, y0 - pad)
    bx1, by1 = min(W, x1 + pad), min(H, y1 + pad)
    r = p["bevel"] * T
    wall = T - r
    # 轻微平滑轮廓，去掉像素锯齿但不抹掉细结构
    sig = max(0.6, 0.0012 * max(H, W))
    ms = ndimage.gaussian_filter(mask.astype(np.float32), sig) > 0.5
    if ms.sum() < 16:
        ms = mask.copy()
    d_in = ndimage.distance_transform_edt(ms).astype(np.float32)
    t = np.clip(d_in / max(r, 1e-6), 0.0, 1.0)
    bevel = np.sqrt(np.clip(1.0 - (1.0 - t) ** 2, 0.0, 1.0)) * r
    # 亮度浮雕：亮 = 高。UI 设计里高光/浅色通常对应凸起
    L = _luminance(rgb)
    s2 = max(0.7, 0.0015 * max(H, W))
    Ls = ndimage.gaussian_filter(L, s2)
    v = Ls[ms]
    lo, hi = np.percentile(v, [5, 95])
    det = np.clip((Ls - 0.5 * (lo + hi)) / max(hi - lo, 0.10) * 2.0, -1.0, 1.0)
    det = ndimage.gaussian_filter(det, s2)
    tt = np.clip(d_in / max(1.2 * r, 1e-6), 0.0, 1.0)
    taper = tt * tt * (3.0 - 2.0 * tt)
    # 几何只承载大形体：浮雕先做强平滑，避免陡坎在减面后产生翻折；
    # 被平滑掉的细节由法线贴图补回（见 build_atlas）
    sg = max(2.0, p["geo_smooth"] * max(H, W))
    det_geo = ndimage.gaussian_filter(det, sg)
    amp = p["detail"] * T * taper
    zf_fine = wall + bevel + amp * det
    zf = wall + bevel + amp * det_geo
    zf = np.maximum(zf, 0.5 * wall).astype(np.float32)
    f2d = (ndimage.distance_transform_edt(~ms) - ndimage.distance_transform_edt(ms)).astype(np.float32)
    return {"zf": zf, "zf_fine": zf_fine.astype(np.float32), "geo_sigma": float(sg), "f2d": f2d,
            "d_in": d_in, "mask_s": ms, "T": float(T), "r": float(r),
            "wall": float(wall), "bbox": (bx0, by0, bx1 - bx0, by1 - by0)}


# ---------------- 3. 高模 ----------------
def build_volume(f2d, zf, res):
    """SDF 体素场。四周补 2 体素"外部"，保证网格恒为闭合。"""
    H, W = f2d.shape
    sp = max(H, W) / float(res)
    nx = max(8, int(round(W / sp)))
    ny = max(8, int(round(H / sp)))
    sx, sy = W / float(nx), H / float(ny)
    gy = (np.arange(ny) + 0.5) * sy + 0.37
    gx = (np.arange(nx) + 0.5) * sx + 0.37
    coords = np.stack(np.meshgrid(gy, gx, indexing="ij"), 0).reshape(2, -1)
    f2d_v = ndimage.map_coordinates(f2d, coords, order=1, mode="nearest").reshape(ny, nx)
    zf_v = ndimage.map_coordinates(zf, coords, order=1, mode="nearest").reshape(ny, nx)
    PAD = 2
    f2d_v = np.pad(f2d_v, PAD, constant_values=3.0 * max(sx, sy))
    zf_v = np.pad(zf_v, PAD, mode="edge")
    zmax = float(zf_v.max()) + 2.0 * sp
    zmin = -2.0 * sp
    nz = int(np.ceil((zmax - zmin) / sp)) + 1
    zs = zmin + (np.arange(nz) + 0.5) * sp        # 层中心；错开半格，避免等值面正好落在格点上
    Z = zs[:, None, None]
    sdf = np.maximum(f2d_v[None], Z - zf_v[None])
    sdf = np.maximum(sdf, -Z)
    sdf = np.where(np.abs(sdf) < 1e-6, 1e-6, sdf)   # 精确 0 会让 marching cubes 退化出裂缝
    sdf = np.transpose(sdf, (2, 1, 0))          # (x, y, z)
    origin = ((0.5 - PAD) * sx + 0.37, (0.5 - PAD) * sy + 0.37, zmin + 0.5 * sp)
    return sdf.astype(np.float32), origin, (sx, sy, sp)


def mc_mesh(vol, origin, spacing):
    verts, faces, _n, _v = measure.marching_cubes(vol, level=0.0, spacing=spacing,
                                                  gradient_direction="descent")
    return clean_mesh(verts + np.array(origin, np.float64), faces.astype(np.int64))


def clean_mesh(verts, faces):
    """去掉退化面与未引用顶点。"""
    tri = verts[faces]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    faces = faces[area > 1e-9]
    used = np.unique(faces)
    remap = -np.ones(len(verts), np.int64)
    remap[used] = np.arange(len(used))
    return verts[used], remap[faces]


# ---------------- 4. 减面 ----------------
def has_qem():
    try:
        import fast_simplification  # noqa: F401
        return True
    except Exception:      # noqa: BLE001
        return False


def qem(verts, faces, target, agg=7.0):
    """二次误差减面到 target 面数；失败返回 None。"""
    try:
        import fast_simplification
        v, f = fast_simplification.simplify(np.asarray(verts, np.float64),
                                            np.asarray(faces, np.int32),
                                            target_count=int(target), agg=float(agg))
        return clean_mesh(np.asarray(v, np.float64), np.asarray(f, np.int64))
    except Exception:      # noqa: BLE001
        return None


def is_manifold(verts, faces):
    import trimesh
    m = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    return bool(m.is_watertight and m.is_winding_consistent and m.volume > 0)


def weld_mesh(verts, faces, tol):
    """按位置焊接（tol 像素以内的顶点合并），去掉焊后的退化面、重复面与未引用顶点。"""
    verts = np.asarray(verts, np.float64)
    key = np.round(verts / float(tol)).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    f = inv[np.asarray(faces, np.int64)]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    if len(f) == 0:
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    _, uidx = np.unique(np.sort(f, axis=1), axis=0, return_index=True)
    f = f[np.sort(uidx)]
    used = np.unique(f)
    remap = -np.ones(len(first), np.int64)
    remap[used] = np.arange(len(used))
    return verts[first][used], remap[f]


def export_ok(verts, faces):
    """按导出规则（单位化 + 按位置焊接）检查导出文件是否仍水密、法线朝外。"""
    s, c = export_transform(verts)
    P = np.empty_like(verts)
    P[:, 0] = (verts[:, 0] - c[0]) * s
    P[:, 1] = -(verts[:, 1] - c[1]) * s
    P[:, 2] = (verts[:, 2] - verts[:, 2].min()) * s
    key = np.round(P * 1e8).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    import trimesh
    # 镜像 y 之后绕向要翻转（与 export_mesh 的 Fe = F[:, [0, 2, 1]] 保持一致）
    m = trimesh.Trimesh(vertices=P[first], faces=inv[faces][:, [0, 2, 1]], process=False)
    return bool(m.is_watertight and m.is_winding_consistent and m.volume > 0)


def finalize_mesh(verts, faces):
    """减面后处理：焊接重合顶点，直到"内存网格 + 导出文件"都水密。失败返回 None。

    减面可能留下位置重合但没有拓扑合并的顶点：内存网格的水密检查看不出来，
    导出文件按位置焊接后却会出现非流形边（D13 就属于这种情况）。
    """
    for tol in (1e-9, 1e-6, 1e-4, 1e-2, 0.1):
        v, f = weld_mesh(verts, faces, tol)
        if len(f) < 8:
            continue
        if is_manifold(v, f) and export_ok(v, f):
            return v, f, tol
    return None


def build_lowpoly(f2d, zf, budget, res_hi, p):
    """高模 -> LOD0。优先 QEM；不可用或结果不流形时退化为直接建低分辨率网格。"""
    vol, origin, sp = build_volume(f2d, zf, res_hi)
    hi_v, hi_f = mc_mesh(vol, origin, sp)
    info = {"high_tris": int(len(hi_f)), "decimator": None}
    if len(hi_f) <= budget:
        info["decimator"] = "none"
        return (hi_v, hi_f), info
    if has_qem():
        # 依次放宽减面力度与目标面数；每个结果都要通过"焊接后内存与导出都水密"
        for t, agg in ((budget, 7.0), (int(budget * 1.08), 6.0), (int(budget * 1.2), 5.0)):
            out = qem(hi_v, hi_f, t, agg=agg)
            if out is None:
                continue
            fin = finalize_mesh(*out)
            if fin is not None and len(fin[1]) <= budget * 1.05:
                info["decimator"] = "fast-simplification(weld %.0e)" % fin[2]
                info["weld_tol"] = fin[2]
                return (fin[0], fin[1]), info
    # 退化：逐级降低体素分辨率，直到面数进预算
    for res in (96, 80, 64, 56, 48, 40, 32, 24):
        vol, origin, sp = build_volume(f2d, zf, res)
        v, f = mc_mesh(vol, origin, sp)
        if len(f) <= budget:
            info["decimator"] = "lowres:%d" % res
            return (v, f), info
    info["decimator"] = "lowres:24(over)"
    return (v, f), info


# ---------------- 5. 图集 ----------------
def _layout(bw, bh, tex):
    """三区布局（像素坐标，左上原点）。正面最大，背面与侧壁色带放在底部条带。"""
    g = max(4, tex // 128)
    top_h = int(tex * 0.78)
    if bw >= bh:
        fw = tex - 2 * g
        fh = int(round(fw * bh / float(bw)))
        if fh > top_h:
            fh = top_h
            fw = int(round(fh * bw / float(bh)))
    else:
        fh = top_h
        fw = int(round(fh * bw / float(bh)))
    front = (g, g, fw, fh)
    strip_h = tex - g - (g + fh) - g          # 底部条带高度
    strip_h = max(strip_h, 0)
    bh_px = min(strip_h, int(tex * 0.16))
    bw_px = int(round(bh_px * bw / float(bh)))
    bw_px = min(bw_px, int(tex * 0.44))
    if bw_px < bh_px * bw / float(bh):
        bh_px = int(round(bw_px * bh / float(bw)))
    back = (g, tex - g - bh_px, bw_px, bh_px)
    rim_x = g + int(tex * 0.46)
    rim_w = tex - g - rim_x
    rim_h = min(strip_h, int(tex * 0.16))
    rim = (rim_x, tex - g - rim_h, rim_w, rim_h)
    return {"g": g, "front": front, "back": back, "rim": rim}


def _rect_uv(rect, fx, fy, tex):
    """区域内归一化坐标 (fx,fy ∈ [0,1]，fy 向下) -> UV。"""
    x, y, w, h = rect
    return (x + fx * w) / float(tex), 1.0 - (y + fy * h) / float(tex)


def build_atlas(rgb, hf, tex):
    """生成基础色贴图与法线贴图。返回 (tex_rgb, nrm_rgb, layout)。"""
    x0, y0, bw, bh = hf["bbox"]
    ms = hf["mask_s"][y0:y0 + bh, x0:x0 + bw]
    src = rgb[y0:y0 + bh, x0:x0 + bw]
    d = hf["d_in"][y0:y0 + bh, x0:x0 + bw]
    lay = _layout(bw, bh, tex)
    # 正面：掩码外用最近的内部像素扩边，杜绝背景色渗入边缘
    if ms.any():
        _, idx = ndimage.distance_transform_edt(~ms, return_indices=True)
        padded = src[idx[0], idx[1]]
    else:
        padded = src
    fx, fy, fw, fh = lay["front"]
    front = cv2.resize(padded, (fw, fh), interpolation=cv2.INTER_AREA)
    base = np.zeros((tex, tex, 3), np.uint8)
    base[:] = np.median(padded[ms], axis=0) if ms.any() else (128, 128, 128)
    base[fy:fy + fh, fx:fx + fw] = front
    # 边缘带颜色（背面底色 / 侧壁色带）：取最外 1~3px，侧壁紧贴轮廓，应与最外缘同色
    wband = max(1.5, 0.004 * max(bw, bh))
    band = ms & (d >= 1.0) & (d <= 1.0 + wband)
    edge_col = np.median(src[band], axis=0) if band.sum() >= 8 else base[0, 0]
    bx, by, bwid, bhei = lay["back"]
    base[by:by + bhei, bx:bx + bwid] = (edge_col * 0.82).astype(np.uint8)
    rx, ry, rw, rh = lay["rim"]
    strip = np.zeros((rh, rw, 3), np.float32)
    strip[:] = edge_col
    segw = rw / 8.0
    # 侧壁色带按外法线朝向分 4 段（上/右/下/左），内外壁各占一份（8 段互不重叠）
    msb = ndimage.gaussian_filter(ms.astype(np.float32), 2.0)
    gyy, gxx = np.gradient(msb)
    nrm = np.sqrt(gxx ** 2 + gyy ** 2)
    bsel = band & (nrm > 1e-3)
    if bsel.sum() >= 8:
        ox, oy = -gxx[bsel] / nrm[bsel], -gyy[bsel] / nrm[bsel]      # 外法线
        axis = (np.abs(oy) >= np.abs(ox)).astype(int)                  # 0: 上下壁，1: 左右壁
        sgn = np.where(axis == 0, oy, ox) > 0
        quad = np.where(axis == 0, np.where(sgn, 0, 2), np.where(sgn, 1, 3))
        bys, bxs = np.where(bsel)
        pos = np.where(axis == 0, bxs / float(bw), bys / float(bh))
        cols = src[bys, bxs].astype(np.float32)
        nbin = max(1, int(segw))
        for q in range(4):
            sq = quad == q
            if sq.sum() < 8:
                continue
            bins = np.clip((pos[sq] * nbin).astype(int), 0, nbin - 1)
            for b in range(nbin):
                c = cols[sq][np.abs(bins - b) <= 1]
                if len(c):
                    col = np.median(c, axis=0)
                    for k in (q, q + 4):
                        xs0 = int(round(k * segw)) + b
                        xs1 = int(round((k + 1) * segw)) if b == nbin - 1 else xs0 + 1
                        strip[:, xs0:xs1] = col
        strip = cv2.GaussianBlur(strip, (0, 0), max(1.0, segw / 24.0))
    elif hf.get("uv_strict_interior"):
        # scene（整幅矩形掩码）：掩码没有轮廓，法线梯度为 0 → 按像素所在画框边分 4 段取色
        bys, bxs = np.where(band)
        if len(bys) >= 8:
            hb, wb = ms.shape
            dist = np.stack([bys, hb - 1 - bys, bxs, wb - 1 - bxs], 0)
            quad = np.array([2, 0, 3, 1])[dist.argmin(0)]          # 上→2 下→0 左→3 右→1（与 corner_uvs 一致）
            pos = np.where((quad == 0) | (quad == 2), bxs / float(max(wb - 1, 1)),
                           bys / float(max(hb - 1, 1)))
            cols = src[bys, bxs].astype(np.float32)
            nbin = max(1, int(segw))
            for q in range(4):
                sq = quad == q
                if sq.sum() < 8:
                    continue
                bins = np.clip((pos[sq] * nbin).astype(int), 0, nbin - 1)
                for b in range(nbin):
                    c = cols[sq][np.abs(bins - b) <= 1]
                    if len(c):
                        col = np.median(c, axis=0)
                        for k in (q, q + 4):
                            xs0 = int(round(k * segw)) + b
                            xs1 = int(round((k + 1) * segw)) if b == nbin - 1 else xs0 + 1
                            strip[:, xs0:xs1] = col
            strip = cv2.GaussianBlur(strip, (0, 0), max(1.0, segw / 24.0))
    # 侧壁色带保持纯色（不做明暗渐变：光照交给引擎，贴图里只放固有色）
    base[ry:ry + rh, rx:rx + rw] = strip.clip(0, 255).astype(np.uint8)
    # 法线贴图：放"细浮雕 − 几何浮雕"的差值（几何已承载的部分不再重复），OpenGL 约定
    zf_f = hf["zf_fine"][y0:y0 + bh, x0:x0 + bw]
    hres = zf_f - ndimage.gaussian_filter(zf_f, hf["geo_sigma"])
    gy_, gx_ = np.gradient(hres)
    n = np.stack([-gx_, gy_, np.ones_like(gx_)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    nm = ((n * 0.5 + 0.5) * 255.0).astype(np.float32)
    nm[~ms] = (128, 128, 255)
    nm = cv2.resize(nm, (fw, fh), interpolation=cv2.INTER_AREA)
    nm /= np.linalg.norm(nm, axis=-1, keepdims=True)
    nrm = np.zeros((tex, tex, 3), np.uint8)
    nrm[:] = (128, 128, 255)
    nrm[fy:fy + fh, fx:fx + fw] = ((nm * 0.5 + 0.5) * 255.0).clip(0, 255).astype(np.uint8)
    return base, nrm, lay


# ---------------- 6. 法线 / UV / 导出 ----------------
def face_normals(verts, faces):
    tri = verts[faces]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    a = np.linalg.norm(n, axis=1, keepdims=True)
    a[a == 0] = 1.0
    return n / a, a[:, 0] * 0.5


def corner_normals(verts, faces, crease_deg):
    """逐角法线 (F,3,3)：默认平滑；与面法线夹角超过阈值的角改用面法线（硬边）。"""
    fn, fa = face_normals(verts, faces)
    vn = np.zeros_like(verts)
    for k in range(3):
        np.add.at(vn, faces[:, k], fn * fa[:, None])
    ln = np.linalg.norm(vn, axis=1, keepdims=True)
    ln[ln == 0] = 1.0
    vn /= ln
    cn = vn[faces].copy()
    dots = (cn * fn[:, None, :]).sum(-1)
    hard = dots < np.cos(np.radians(crease_deg))
    if hard.any():
        cn[hard] = np.repeat(fn[:, None, :], 3, axis=1)[hard]
    return cn


def corner_uvs(verts, faces, fn, hf, lay, tex):
    """逐角 UV (F,3,2)。面分三类：正面（平面投影）/ 背面 / 侧壁（侧壁色带）。"""
    x0, y0, bw, bh = hf["bbox"]
    tri = verts[faces]
    cen = tri.mean(1)
    dcen = ndimage.map_coordinates(hf["d_in"], [cen[:, 1], cen[:, 0]], order=1, mode="nearest")
    # 场景模式（hf["uv_strict_interior"]）：内部陡坡（景深断崖）不算正面——正面只认法线朝上，
    # 否则断崖面按正面做平面投影会退化成零面积 UV；陡坡走侧壁色带映射
    strict = bool(hf.get("uv_strict_interior", False))
    kind = np.where(fn[:, 2] < -0.25, 2,
                    np.where((fn[:, 2] > 0.35) | ((not strict) & (dcen > 1.5 * hf["r"])), 0, 1))
    zmax = max(float(verts[:, 2].max()), 1e-6)
    fx = np.clip((tri[..., 0] - x0) / float(bw), 0, 1)
    fy = np.clip((tri[..., 1] - y0) / float(bh), 0, 1)
    fz = np.clip(tri[..., 2] / zmax, 0, 1)
    uv = np.zeros((len(faces), 3, 2))
    for k, rect in ((0, lay["front"]), (2, lay["back"])):
        sel = kind == k
        u, v = _rect_uv(rect, fx[sel], fy[sel], tex)
        uv[sel, :, 0] = u
        uv[sel, :, 1] = v
    sel = kind == 1
    if sel.any():
        rx, ry, rw, rh = lay["rim"]
        segw = rw / 8.0
        nsel = fn[sel]
        # 0: 法线主要沿 ±y（上下壁，色带按 x 取色）；1: 主要沿 ±x（左右壁，按 y 取色）
        axis = (np.abs(nsel[:, 1]) < np.abs(nsel[:, 0])).astype(int)
        # 沿法线走 4px 落在孔里 -> 内壁
        n2 = nsel[:, :2] / np.maximum(np.linalg.norm(nsel[:, :2], axis=1, keepdims=True), 1e-6)
        H, W = hf["d_in"].shape
        px = np.clip(np.round(cen[sel, 0] + n2[:, 0] * 4.0).astype(int), 0, W - 1)
        py = np.clip(np.round(cen[sel, 1] + n2[:, 1] * 4.0).astype(int), 0, H - 1)
        inner = hf["holes"][py, px].astype(int)

        def _rim(axis_arr):
            sgn = np.where(axis_arr == 0, nsel[:, 1], nsel[:, 0]) > 0
            quad = np.where(axis_arr == 0, np.where(sgn, 0, 2), np.where(sgn, 1, 3))
            seg = quad + 4 * inner
            coord = np.where(axis_arr[:, None] == 0, fx[sel], fy[sel])
            out = np.empty((len(seg), 3, 2))
            out[:, :, 0] = (rx + (seg[:, None] + coord) * segw) / float(tex)
            out[:, :, 1] = 1.0 - (ry + (1.0 - fz[sel]) * rh) / float(tex)
            return out

        def _uv_area(u):
            return 0.5 * np.abs((u[:, 1, 0] - u[:, 0, 0]) * (u[:, 2, 1] - u[:, 0, 1])
                                - (u[:, 1, 1] - u[:, 0, 1]) * (u[:, 2, 0] - u[:, 0, 0]))

        uv_nat = _rim(axis)
        # 贴在轮廓极值处的壁面在"按 x 取色"下可能整面退化成一条线，
        # 这时逐面改用另一种投影（面积明显更大才换，避免正常面被换到别的色段）
        uv_alt = _rim(1 - axis)
        a_nat, a_alt = _uv_area(uv_nat), _uv_area(uv_alt)
        use_alt = (a_nat < 4e-9) & (a_alt > a_nat)
        uv[sel] = np.where(use_alt[:, None, None], uv_alt, uv_nat)
    return uv, kind


def export_transform(verts):
    """图像空间 -> 导出空间：最大边 = 1、XY 居中、背面贴 z=0、Y 轴向上。返回 (s, c)。"""
    lo, hi = verts.min(0), verts.max(0)
    s = 1.0 / float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-9))
    c = (lo + hi) / 2.0
    return s, c


def unindex(verts, faces, cn, cuv):
    """按角展开并去重（位置+法线+UV 相同的角共用一个顶点）。

    位置按 1e-9 量化：靠得很近但不相等的两个顶点必须保持为两个，否则会在导出网格里
    合并出一条非流形边。
    """
    P = verts[faces].reshape(-1, 3)
    N = cn.reshape(-1, 3)
    T = cuv.reshape(-1, 2)
    key = np.concatenate([np.round(P * 1e9), np.round(N * 1e4), np.round(T * 1e6)], 1)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.reshape(-1)
    return P[first], N[first], T[first], inv.reshape(-1, 3)


def write_obj(path, P, N, T, F, mtl_name="item_model", normal_map="item_normal.png"):
    base = os.path.splitext(path)[0]
    mtl_path = base + ".mtl"
    with open(mtl_path, "w", encoding="utf-8") as f:
        f.write("newmtl %s\nKa 1.0 1.0 1.0\nKd 1.0 1.0 1.0\nKs 0.10 0.10 0.10\nNs 24.0\nd 1.0\n" % mtl_name)
        f.write("map_Kd item_texture.png\n")
        if normal_map:
            f.write("norm %s\n" % normal_map)
    with open(path, "w", encoding="utf-8") as f:
        f.write("mtllib %s\no %s\n" % (os.path.basename(mtl_path), mtl_name))
        for x, y, z in P:
            f.write("v %.8f %.8f %.8f\n" % (x, y, z))
        for u, v in T:
            f.write("vt %.5f %.5f\n" % (u, v))
        for nx, ny, nz in N:
            f.write("vn %.4f %.4f %.4f\n" % (nx, ny, nz))
        f.write("usemtl %s\n" % mtl_name)
        for a, b, c in (F + 1):
            f.write("f %d/%d/%d %d/%d/%d %d/%d/%d\n" % (a, a, a, b, b, b, c, c, c))
    return mtl_path


def export_mesh(out_dir, name, verts, faces, cn, cuv, tex_path, nrm_path, glb=False):
    """导出单个 LOD：OBJ + MTL（+ GLB）。返回 obj 路径。"""
    P, N, T, F = unindex(verts, faces, cn, cuv)
    s, c = export_transform(verts)
    Pe = np.empty_like(P)
    Pe[:, 0] = (P[:, 0] - c[0]) * s
    Pe[:, 1] = -(P[:, 1] - c[1]) * s            # Y 轴向上
    Pe[:, 2] = (P[:, 2] - verts[:, 2].min()) * s
    Ne = N * np.array([1.0, -1.0, 1.0])
    Ne /= np.linalg.norm(Ne, axis=1, keepdims=True)
    Fe = F[:, [0, 2, 1]]                        # 镜像 y 后翻转绕向，保持法线朝外
    obj = os.path.join(out_dir, name + ".obj")
    write_obj(obj, Pe, Ne, T, Fe)
    if glb:
        try:
            import trimesh
            from trimesh.visual import TextureVisuals
            from trimesh.visual.material import PBRMaterial
            mat = PBRMaterial(baseColorTexture=Image.open(tex_path), normalTexture=Image.open(nrm_path),
                              roughnessFactor=0.6, metallicFactor=0.0)
            m = trimesh.Trimesh(vertices=Pe, faces=Fe, vertex_normals=Ne, process=False,
                                visual=TextureVisuals(uv=T, material=mat))
            m.export(os.path.join(out_dir, name + ".glb"))
        except Exception as e:      # noqa: BLE001
            print("glb export skipped:", e)
    return obj


# ---------------- 主入口 ----------------
def _qem_lod(v, f, t):
    """QEM 到 t 面 + finalize；不满足水密/绕向或超面数返回 None。"""
    cand = qem(v, f, t)
    if cand is None:
        return None
    fin = finalize_mesh(*cand)
    if fin is None or len(fin[1]) > max(t, 200):
        return None
    return fin[0], fin[1]


def coarse_lod(hf, target, p):
    """LOD 兜底：QEM 在低面数下过不了水密时，改用更粗的体素重建，再 QEM 到目标。

    低面数时"224 网格硬简化"容易出细长薄片，焊接后破面/非流形；粗体素重建（res 96→32）
    的网格更"方"，QEM + finalize_mesh 更容易过（见 ui3d/LOD_REPORT.md 第 5 节）。
    没有 fast-simplification 时退化为"找一档 MC 面数已进预算的 res"。返回 (verts, faces) 或 None。
    """
    for res in (96, 80, 64, 56, 48, 40, 32, 28, 24, 20, 16):
        vol, origin, sp = build_volume(hf["f2d"], hf["zf"], res)
        v, f = mc_mesh(vol, origin, sp)
        if len(f) <= target:
            fin = finalize_mesh(v, f)
            if fin is not None:
                return fin[0], fin[1]
            continue
        if not has_qem():
            continue
        cand = qem(v, f, target)
        if cand is None:
            continue
        fin = finalize_mesh(*cand)
        if fin is not None and len(fin[1]) <= max(target, 200):
            return fin[0], fin[1]
    return None


_PM_OK = None
_PM_ERR = None


def has_pm():
    """pymeshlab 是否可用（可选依赖，GPL-3.0；缺失或设了 ITEM3D_NO_PYMESHLAB 时回退 QEM / 粗体素）。"""
    global _PM_OK, _PM_ERR
    if _PM_OK is None:
        if os.environ.get("ITEM3D_NO_PYMESHLAB"):
            _PM_OK = False
        else:
            try:
                import pymeshlab  # noqa: F401
                _PM_OK = True
            except Exception as e:  # noqa: BLE001
                _PM_OK = False
                _PM_ERR = repr(e)
    return _PM_OK


def pm_error():
    """pymeshlab 导入失败原因（用于 /api/health 诊断；未失败返回 None）。"""
    return _PM_ERR


def _pm_lod(v, f, t):
    """pymeshlab 拓扑保持减面（preservetopology 保孔/保连通分量）；不可用或结果不水密返回 None。"""
    if not has_pm():
        return None
    import pymeshlab as pm
    try:
        ms = pm.MeshSet()
        ms.add_mesh(pm.Mesh(vertex_matrix=np.asarray(v, np.float64),
                            face_matrix=np.asarray(f, np.int64)))
        ms.apply_filter("meshing_decimation_quadric_edge_collapse", targetfacenum=int(t),
                        preservetopology=True, preserveboundary=True,
                        optimalplacement=True, qualitythr=0.3)
        m = ms.current_mesh()
        out = (np.asarray(m.vertex_matrix(), np.float64), np.asarray(m.face_matrix(), np.int64))
    except Exception:  # noqa: BLE001
        return None
    fin = finalize_mesh(*out)
    return None if fin is None else (fin[0], fin[1])


def _finish_relief(rgb, hf, out_dir, p, seg, mask, holes, mode="relief"):
    """hf 之后的公共尾段：网格 -> 图集 -> 法线/UV -> 导出 -> LOD -> 指标。relief / scene 共用。"""
    (v0, f0), info = build_lowpoly(hf["f2d"], hf["zf"], p["budget"], p["grid_res"], p)
    tex, nrm, lay = build_atlas(rgb, hf, p["tex"])
    tex_path = os.path.join(out_dir, "item_texture.png")
    nrm_path = os.path.join(out_dir, "item_normal.png")
    Image.fromarray(tex).save(tex_path)
    Image.fromarray(nrm).save(nrm_path)

    def finish(verts, faces):
        fn, _fa = face_normals(verts, faces)
        cn = corner_normals(verts, faces, p["crease_deg"])
        cuv, kind = corner_uvs(verts, faces, fn, hf, lay, p["tex"])
        return cn, cuv, kind

    cn, cuv, kind = finish(v0, f0)
    obj = export_mesh(out_dir, "item_model", v0, f0, cn, cuv, tex_path, nrm_path, glb=True)

    # LOD 细节守护：用"相对 LOD0 的正交剪影 IoU"衡量每级丢了多少轮廓；
    # 粗体素兜底如果掉得太多，允许把该级放宽到 2× 目标（上限 20% LOD0），先保形再保面数。
    crop = EG.make_crop(mask) if mask is not None else None
    sil0 = EG.raster_silhouette(v0, f0, crop) if crop is not None else None

    def lod_iou(mesh):
        if sil0 is None:
            return 1.0
        sil = EG.raster_silhouette(mesh[0], mesh[1], crop)
        u = np.logical_or(sil0, sil).sum()
        return float(np.logical_and(sil0, sil).sum()) / float(u) if u else 1.0
    # LOD1 / LOD2：同一套贴图；极端减面若破坏流形则逐步放宽目标，仍不行再用粗体素重建兜底
    for i in (1, 2):            # 先清掉上次运行留下的旧 LOD，避免生成失败时残留旧文件
        for ext in (".obj", ".mtl"):
            pth = os.path.join(out_dir, "item_model_lod%d%s" % (i, ext))
            if os.path.exists(pth):
                os.remove(pth)
    lod_tris = [int(len(f0))]
    lod_ious = [1.0]
    lod_src = [info.get("decimator") or "none"]
    for i, frac in enumerate(p["lods"][1:], start=1):
        target = max(60, int(p["budget"] * frac))
        if len(f0) <= target:
            continue
        has_holes = bool(holes is not None and np.any(holes))
        cap = int(p["budget"] * (0.30 if has_holes else 0.20))
        tiers = [target] + [t for t in (int(target * 1.5), target * 2, target * 3)
                            if target < t <= cap]
        cands = []                       # (faces, iou, mesh, source)

        def add(m, src):
            if m is not None:
                cands.append((len(m[1]), lod_iou(m), m, src))

        # 1) 目标面数：pymeshlab（拓扑保持，可选）-> fast-simplification QEM
        if has_pm():
            for t in tiers:
                add(_pm_lod(v0, f0, t), "pymeshlab")
        if has_qem():
            add(_qem_lod(v0, f0, target), "qem")
        # 2) 仍不过门槛：加粗体素兜底，再放宽到预算上限
        if not any(c[1] >= LOD_IOU_MIN for c in cands):
            add(coarse_lod(hf, target, p), "coarse")
        if not any(c[1] >= LOD_IOU_MIN for c in cands):
            for t in tiers[1:]:
                if has_qem():
                    add(_qem_lod(v0, f0, t), "qem")
                add(coarse_lod(hf, t, p), "coarse")
        if not cands:
            continue
        passing = [c for c in cands if c[1] >= LOD_IOU_MIN]
        if passing:                      # 过门槛：面数优先（同面数取 IoU 高）
            passing.sort(key=lambda c: (c[0], -c[1]))
            _faces, iou, out, src = passing[0]
        else:                            # 都不过：IoU 优先（同 IoU 取面数少）
            cands.sort(key=lambda c: (-c[1], c[0]))
            _faces, iou, out, src = cands[0]
        c2, u2, _k = finish(out[0], out[1])
        export_mesh(out_dir, "item_model_lod%d" % i, out[0], out[1], c2, u2, tex_path, nrm_path)
        lod_tris.append(int(len(out[1])))
        lod_ious.append(round(iou, 4))
        lod_src.append(src)

    # 展开成"每角一个顶点"的形式，供评估与预览使用
    P, N, T, F = unindex(v0, f0, cn, cuv)
    tri = v0[f0]
    vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0))
    ext = v0.max(0) - v0.min(0)
    metrics = {
        "verts": int(len(P)), "faces": int(len(f0)),
        "bbox": [float(ext[0]), float(ext[1]), float(ext[2])],
        "volume_px3_abs": vol,
        "thickness_px": hf["T"], "bevel_px": hf["r"],
        "lod_tris": lod_tris, "lod_iou": lod_ious, "lod_src": lod_src,
        "face_kinds": {"front": int((kind == 0).sum()), "side": int((kind == 1).sum()),
                       "back": int((kind == 2).sum())},
    }
    uv_v = np.zeros((len(v0), 2))
    uv_v[f0.ravel()] = cuv.reshape(-1, 2)
    return {
        "ok": True,
        "verts": P, "faces": F, "normals": N, "uv": T, "tex": tex,       # 展开形式（预览/符合度）
        "mesh_welded": (v0, f0), "uv_faces": cuv, "normals_faces": cn,   # 焊接形式（拓扑检查）
        "metrics": metrics, "seg": seg, "mask": mask, "holes": holes,
        "obj_path": obj, "extra": {"normal_map": os.path.basename(nrm_path),
                                   "lods": lod_tris, "decimator": info["decimator"],
                                   "high_tris": info["high_tris"],
                                   "lod_iou": lod_ious, "lod_src": lod_src},
        "params": {"mode": mode, "thickness": p["thickness"], "bevel": p["bevel"],
                   "detail": p["detail"], "grid_res": p["grid_res"], "budget": p["budget"],
                   "tex": p["tex"]},
    }


def reconstruct_relief(rgb, alpha, out_dir, budget=None, **kw):
    """单个元素（UI 元素 / 图标）-> 浮雕板件。"""
    p = dict(DEFAULTS)
    p.update({k: v for k, v in kw.items() if k in DEFAULTS})
    if budget:
        p["budget"] = int(budget)
    os.makedirs(out_dir, exist_ok=True)
    mask, holes, seg = segment_holes(rgb, alpha)
    if mask.sum() < 16:
        return {"ok": False, "reason": "分割结果为空", "seg": seg, "mask": mask}
    hf = height_field(rgb, mask, p)
    if hf is None:
        return {"ok": False, "reason": "高度场为空", "seg": seg, "mask": mask}
    hf["holes"] = ndimage.binary_dilation(holes, iterations=2) if holes.any() else holes
    return _finish_relief(rgb, hf, out_dir, p, seg, mask, holes, mode="relief")


# ---------------- 景物景深浮雕（scene 模式） ----------------
SCENE_DEFAULTS = {
    "thickness": 0.06,            # 场景板厚 / sqrt(宽*高)（比 UI 板件薄）
    "detail": 0.9,                # 景深幅度 / 板厚
    "depth_lo": 2.0,              # 深度归一化低百分位
    "depth_hi": 98.0,             # 深度归一化高百分位
    "depth_smooth": 0.006,        # 几何平滑 / 长边（承载大形，细节交给法线贴图）
    "depth_smooth_fine": 0.0015,  # 法线贴图用的细平滑 / 长边
}


def scene_height_field(depth, p):
    """景物相对逆深度（越大越近）-> 与 height_field 同构的 hf（整幅矩形板，无孔）。

    zf = wall + 圆弧倒角(d_in) + detail * T * d_norm，d_norm 为图内 P_lo–P_hi 归一化到 [0,1]。
    与 height_field 的差别：不做 taper（景深场一直铺到画框边，不出现一圈平边）。
    """
    d = np.asarray(depth, dtype=np.float32)
    if d.ndim != 2 or d.size == 0:
        return None
    H, W = d.shape
    T = min(p["thickness"] * np.sqrt(float(W) * H), 0.30 * min(W, H))
    T = max(T, 2.0)
    r = p["bevel"] * T
    wall = T - r
    ms = np.ones((H, W), bool)
    d_in = ndimage.distance_transform_edt(ms).astype(np.float32)      # 到画框的内侧距离
    t = np.clip(d_in / max(r, 1e-6), 0.0, 1.0)
    bevel = np.sqrt(np.clip(1.0 - (1.0 - t) ** 2, 0.0, 1.0)) * r
    lo, hi = np.percentile(d, [p["depth_lo"], p["depth_hi"]])
    dn = np.clip((d - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0).astype(np.float32)
    sig_geo = max(2.0, p["depth_smooth"] * max(H, W))
    sig_fine = max(0.8, p["depth_smooth_fine"] * max(H, W))
    amp = p["detail"] * T
    dn_geo = ndimage.gaussian_filter(dn, sig_geo)
    dn_fine = ndimage.gaussian_filter(dn, sig_fine)
    zf = np.maximum(wall + bevel + amp * dn_geo, 0.5 * wall).astype(np.float32)
    zf_fine = (wall + bevel + amp * dn_fine).astype(np.float32)
    return {"zf": zf, "zf_fine": zf_fine, "geo_sigma": float(sig_geo),
            "f2d": (-d_in).astype(np.float32), "d_in": d_in, "mask_s": ms,
            "T": float(T), "r": float(r), "wall": float(wall), "bbox": (0, 0, W, H),
            "holes": np.zeros((H, W), bool), "depth_norm": dn, "uv_strict_interior": True}


def reconstruct_scene(rgb, depth, out_dir, budget=None, **kw):
    """景物深度图 -> 景深浮雕板（整幅矩形板 + 深度高度场），走与 relief 相同的尾段。"""
    p = dict(DEFAULTS)
    p.update(SCENE_DEFAULTS)
    p.update({k: v for k, v in kw.items() if k in p})
    if budget:
        p["budget"] = int(budget)
    os.makedirs(out_dir, exist_ok=True)
    hf = scene_height_field(depth, p)
    if hf is None:
        return {"ok": False, "reason": "深度图为空"}
    mask = hf["mask_s"]
    holes = hf["holes"]
    seg = {"mode": "scene_depth", "coverage": 1.0, "H": int(mask.shape[0]), "W": int(mask.shape[1])}
    rec = _finish_relief(rgb, hf, out_dir, p, seg, mask, holes, mode="scene")
    rec["params"].update({"depth_lo": p["depth_lo"], "depth_hi": p["depth_hi"],
                          "depth_smooth": p["depth_smooth"]})
    rec["depth_norm"] = hf["depth_norm"]
    return rec
