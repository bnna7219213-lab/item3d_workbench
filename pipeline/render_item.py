"""item3d / 网格导出 + 简易软件渲染（生成六视图与轮廓 IoU 评估）"""
import os
import numpy as np
import cv2
from PIL import Image


# ---------------- OBJ / MTL 导出 ----------------
def export_obj(path_obj, verts, faces, normals, uv, mtl_name="item_model",
               obj_name="item_model"):
    """写 OBJ（引用同目录 .mtl）+ 写 MTL（一张贴图）。贴图文件名固定 item_texture.png。"""
    base = os.path.splitext(path_obj)[0]
    path_mtl = base + ".mtl"
    tex_rel = "item_texture.png"

    with open(path_mtl, "w", encoding="utf-8") as f:
        f.write(f"newmtl {mtl_name}\n")
        f.write("Ka 1.0 1.0 1.0\nKd 1.0 1.0 1.0\nKs 0.15 0.15 0.15\nNs 30.0\nd 1.0\n")
        f.write(f"map_Kd {tex_rel}\n")

    with open(path_obj, "w", encoding="utf-8") as f:
        f.write(f"mtllib {os.path.basename(path_mtl)}\n")
        f.write(f"o {obj_name}\n")
        for x, y, z in verts:
            f.write(f"v {x:.4f} {y:.4f} {z:.4f}\n")
        for u, v in uv:
            f.write(f"vt {u:.5f} {v:.5f}\n")
        for nx, ny, nz in normals:
            f.write(f"vn {nx:.4f} {ny:.4f} {nz:.4f}\n")
        f.write(f"usemtl {mtl_name}\n")
        for a, b, c in (faces + 1):
            f.write(f"f {a}/{a}/{a} {b}/{b}/{b} {c}/{c}/{c}\n")
    return {"obj": path_obj, "mtl": path_mtl, "tex": os.path.join(base, "..", tex_rel)}


def save_texture(path, tex):
    Image.fromarray(tex).save(path)


# ---------------- 简易渲染（正交，front/back/side/top） ----------------
def _look_render(verts, faces, uv, tex, normals, W=512, H=512,
                 R=None, shade=True, bg=(24, 26, 32)):
    """正交投影 + z-buffer 光栅化。R: 3x3 旋转矩阵；None=正面。"""
    img = np.zeros((H, W, 3), np.float32)
    zbuf = np.full((H, W), -1e18, np.float32)
    V = verts.astype(np.float64)
    if R is not None:
        V = V @ R.T
    # 归一化到画面
    mn, mx = V.min(0), V.max(0)
    span = max(mx - mn)
    scale = 0.85 * min(W, H) / max(span, 1e-6)
    cx, cy = W / 2, H / 2
    pc = (mn + mx) / 2
    xy = np.stack([(V[:, 0] - pc[0]) * scale + cx,
                   (H - ((V[:, 1] - pc[1]) * scale + cy))], 1)   # 屏幕坐标(y向下)
    zz = V[:, 2]
    tex = tex.astype(np.float32)
    TH, TW = tex.shape[:2]

    # 视线方向用于背面剔除/法线着色：正面 R=None 时视线 -z
    view = np.array([0, 0, 1.0])
    if R is not None:
        view = R @ np.array([0, 0, 1.0])

    t = faces
    for i in range(len(t)):
        ia, ib, ic = t[i]
        p = xy[[ia, ib, ic]]
        zv = zz[[ia, ib, ic]]
        n = normals[ia] if not shade else (normals[ia] + normals[ib] + normals[ic])
        n = n / (np.linalg.norm(n) + 1e-9)
        if np.dot(n, view) <= 0:     # 背向剔除
            continue
        x0, y0 = np.floor(p.min(0)).astype(int)
        x1, y1 = np.ceil(p.max(0)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, W - 1), min(y1, H - 1)
        if x1 < x0 or y1 < y0:
            continue
        (xa, ya), (xb, yb), (xc, yc) = p
        den = (yb - yc) * (xa - xc) + (xc - xb) * (ya - yc)
        if abs(den) < 1e-12:
            continue
        xs = np.arange(x0, x1 + 1)
        ys = np.arange(y0, y1 + 1)
        gx, gy = np.meshgrid(xs, ys)
        l1 = ((yb - yc) * (gx - xc) + (xc - xb) * (gy - yc)) / den
        l2 = ((yc - ya) * (gx - xc) + (xa - xc) * (gy - yc)) / den
        l3 = 1 - l1 - l2
        inside = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        if not inside.any():
            continue
        zi = l1 * zv[0] + l2 * zv[1] + l3 * zv[2]
        uu = np.clip((l1 * uv[ia, 0] + l2 * uv[ib, 0] + l3 * uv[ic, 0]), 0, 1)
        vv = np.clip((l1 * uv[ia, 1] + l2 * uv[ib, 1] + l3 * uv[ic, 1]), 0, 1)
        ti = np.clip((vv * (TH - 1)).astype(int), 0, TH - 1)
        tj = np.clip((uu * (TW - 1)).astype(int), 0, TW - 1)
        col = tex[ti, tj]
        # 简单 Lambert + 环境光 + 双面(取 abs，避免正面朝向相机时被压黑)
        light = np.array([0.3, -0.4, 0.86]); light = light / np.linalg.norm(light)
        lam = abs(float(np.dot(n, light)))
        inten = 0.55 + 0.45 * lam
        # 逐像素 z 测试（向量化）
        sub_z = zbuf[y0:y1 + 1, x0:x1 + 1]
        sub_i = inside
        upd = sub_i & (zi > sub_z)
        sub_z[upd] = zi[upd]
        region = img[y0:y1 + 1, x0:x1 + 1]
        region[upd] = col[upd] * inten
        img[y0:y1 + 1, x0:x1 + 1] = region
        zbuf[y0:y1 + 1, x0:x1 + 1] = sub_z
    # 背景
    bgmask = zbuf <= -1e17
    img[bgmask] = np.array(bg, np.float32)
    return img.clip(0, 255).astype(np.uint8)


def rot_y(deg):
    a = np.deg2rad(deg); c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
def rot_x(deg):
    a = np.deg2rad(deg); c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


VIEWS = {
    "front":   None,
    "back":    rot_y(180),
    "three_quarter_R": rot_y(45),
    "three_quarter_L": rot_y(-45),
    "top_tilt": rot_x(-55),
    "profile_R": rot_y(90),
}


def render_views(verts, faces, uv, tex, normals, W=384, H=384):
    return {name: _look_render(verts, faces, uv, tex, normals, W, H, R=R, shade=(R is not None))
            for name, R in VIEWS.items()}


def _fast_render(verts, faces, uv, tex, normals, W=512, H=512, R=None, bg=(24, 26, 32)):
    """画家算法快速预览（逐三角纯色）。面数很多时用，比逐像素光栅化快一个量级。"""
    V = verts.astype(np.float64)
    if R is not None:
        V = V @ R.T
    mn, mx = V.min(0), V.max(0)
    span = max(mx - mn)
    scale = 0.85 * min(W, H) / max(span, 1e-6)
    pc = (mn + mx) / 2
    xs = (V[:, 0] - pc[0]) * scale + W / 2
    ys = H - ((V[:, 1] - pc[1]) * scale + H / 2)
    z = V[:, 2]
    view = np.array([0, 0, 1.0]) if R is None else R @ np.array([0, 0, 1.0])
    tri = faces
    n = normals[tri].mean(1)
    n = n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-9)
    vis = (n @ view) > 0
    light = np.array([0.3, -0.4, 0.86]); light = light / np.linalg.norm(light)
    inten = 0.55 + 0.45 * np.abs(n @ light)
    TH, TW = tex.shape[:2]
    uc = uv[tri].mean(1)
    col = tex[np.clip((uc[:, 1] * (TH - 1)).astype(int), 0, TH - 1),
              np.clip((uc[:, 0] * (TW - 1)).astype(int), 0, TW - 1)].astype(np.float32)
    col = (col * inten[:, None]).clip(0, 255).astype(np.uint8)
    order = np.argsort(z[tri].mean(1))                 # 由远及近
    pts = np.round(np.stack([xs, ys], 1) * 16).astype(np.int32)
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = bg
    for i in order:
        if not vis[i]:
            continue
        t = pts[tri[i]]
        cv2.fillConvexPoly(img, t.reshape(-1, 1, 2), tuple(int(c) for c in col[i]), shift=4)
    return img


def render_views_fast(verts, faces, uv, tex, normals, W=384, H=384):
    """面数 > 20000 时返回快速预览，否则返回逐像素版本（两者接口一致）。"""
    if len(faces) <= 20000:
        return render_views(verts, faces, uv, tex, normals, W, H)
    return {name: _fast_render(verts, faces, uv, tex, normals, W, H, R=R)
            for name, R in VIEWS.items()}


def preview_arrays(rec):
    """把重建结果转成预览渲染器的约定：模型 y 向上、贴图 v 向下。

    管线内部是图像空间（y 向下）+ OBJ 的 v 向上；渲染器两者都按相反方向处理，
    对"整图即贴图"的旧管线恰好抵消，对图集贴图的新管线会采样错行，所以这里统一转换。
    """
    v = np.array(rec["verts"], np.float64)
    n = np.array(rec["normals"], np.float64)
    uv = np.array(rec["uv"], np.float64)
    if rec.get("params", {}).get("mode") in ("relief", "scene"):   # 图集贴图模式（scene 与 relief 同一套坐标约定）
        v = v.copy(); v[:, 1] *= -1.0
        n = n.copy(); n[:, 1] *= -1.0
        uv = uv.copy(); uv[:, 1] = 1.0 - uv[:, 1]
    return v, np.asarray(rec["faces"]), uv, rec["tex"], n


def silhouette_of(render_img: np.ndarray, bg=(255, 0, 255)) -> np.ndarray:
    """渲染图 -> 前景 bool（非背景色）。评估时用 magenta 背景，物体色不会与之冲突。"""
    bg = np.array(bg)
    return (np.abs(render_img.astype(int) - bg).sum(-1) > 12)


def eval_silhouette(verts, faces, uv, tex, normals, W=384, H=384):
    """用品红背景渲染正面，取剪影。专色背景确保 silhouette_of 判定准确。"""
    img = _look_render(verts, faces, uv, tex, normals, W, H, R=None,
                       shade=False, bg=(255, 0, 255))
    return silhouette_of(img, bg=(255, 0, 255))


def silhouette_iou(mask_a: np.ndarray, mask_b: np.ndarray) -> float:
    """两个 bool 掩码的 IoU（把 a 对齐裁剪到 b 的 bbox 再比，减少平移影响）。"""
    def crop(m):
        ys, xs = np.where(m)
        if len(ys) == 0:
            return m
        return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    a, b = crop(mask_a), crop(mask_b)
    # resize 到同尺寸
    A = Image.fromarray((a * 255).astype(np.uint8)).resize((256, 256), Image.BILINEAR)
    B = Image.fromarray((b * 255).astype(np.uint8)).resize((256, 256), Image.BILINEAR)
    A = np.array(A) > 127; B = np.array(B) > 127
    inter = (A & B).sum(); union = (A | B).sum()
    return float(inter / union) if union else 0.0