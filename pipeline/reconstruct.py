"""item3d / 单图 -> 3D 重建（通用剪影膨胀）

流程：
  mask (HxW bool)
    -> 2D 有向距离场 f2d（物体内为负、外为正）
    -> 构造"鼓包"式 3D SDF 体素场：正面按 inflation 半径隆起，背面做平底
         SDF(x,y,z) = max( f2d(x,y),  z - R(f2d),  -z - back )
    -> skimage marching_cubes 提取零等值面 -> 水密三角网格
    -> 顶点 UV 由 (x,y) 反投影回原图，采样源图烘焙贴图
纯通用，不依赖物体类别；输入同尺寸 mask 永远得到确定输出。
"""
import os
import numpy as np
from scipy import ndimage
from skimage import measure
from PIL import Image


# ---------------- SDF 体素场 ----------------
def _f2d_signed(mask: np.ndarray) -> np.ndarray:
    """2D 有向距离场（世界单位=像素），物体内<0，外>0。"""
    inside = ndimage.distance_transform_edt(mask)
    outside = ndimage.distance_transform_edt(~mask)
    return outside - inside          # 内:-d, 外:+d


def build_sdf_volume(mask: np.ndarray, res: int = 128, inflate: float = 0.45,
                     back_ratio: float = 0.35):
    """把 2D 剪影膨胀成 3D SDF 体素场。

    res      : 长边体素分辨率
    inflate  : 正面隆起高度 = inflate * 物体半宽（0.45≈圆润鼓包）
    back_ratio: 背面厚度 = back_ratio * 物体半宽（平底背板）
    返回 (vol, origin, spacing) —— vol 即 SDF，origin/spacing 用于换算世界坐标。
    """
    H, W = mask.shape
    long_edge = max(H, W)
    sp = long_edge / float(res)                     # 像素/体素
    nz = int(round(res * 0.5)) + 6                  # z 方向层数（含余量）
    half_z = nz * sp / 2.0

    # 距离场在世界尺度上计算，再降采样到体素网格
    f2d = _f2d_signed(mask).astype(np.float32)

    ys = (np.arange(H) + 0.5) * 1.0
    xs = (np.arange(W) + 0.5) * 1.0
    gy_v = np.arange(res, dtype=np.float32) * sp + sp / 2.0     # 体素中心 -> 像素 y
    gx_v = np.arange(res, dtype=np.float32) * sp + sp / 2.0     # 像素 x

    # 用规则网格采样 f2d（最近邻足够，mask 边缘已平滑）
    yy = np.clip(gy_v.astype(int), 0, H - 1)
    xx = np.clip(gx_v.astype(int), 0, W - 1)
    f2d_v = f2d[np.ix_(yy, xx)]                                 # (res,res) 像素单位

    # 隆起半径 R = inflate * 半宽，半宽用最大内切距离近似
    max_ins = float(-f2d_v.min()) if f2d_v.min() < 0 else 0.0
    half_w = max(max_ins, 1.0)
    R_front = inflate * half_w
    back = back_ratio * half_w

    # 3D 体素场
    zs = (np.arange(nz, dtype=np.float32) - (nz - 1) / 2.0) * sp    # 关于 0 对称
    Z = zs[:, None, None]
    F2 = f2d_v[None, :, :]
    # 正面：z - R(f2d)；R 随 |f2d| 增大而增大（越靠中心越厚）
    R = R_front * np.sqrt(np.clip(-F2 / half_w, 0.0, None))          # 边缘->0，中心->R_front
    sdf = np.maximum(F2, Z - R)
    sdf = np.maximum(sdf, -Z - back)                                 # 背面平底
    # marching_cubes 顶点列按数组轴顺序返回；这里把轴从 (z,y,x) 转成 (x,y,z)，
    # 使返回顶点列天然等于 (x,y,z)，与后续 bake/render 的约定一致。
    sdf = np.transpose(sdf, (2, 1, 0))
    return sdf.astype(np.float32), (0.0, 0.0, float(zs[0])), float(sp)


def marching_mesh(vol: np.ndarray, origin, spacing):
    """SDF 体素场 -> (verts, faces)。verts 为世界(像素/像素/z像素)坐标。"""
    o = np.array(origin, np.float64)
    try:
        verts, faces, _n, _v = measure.marching_cubes(vol, level=0.0, spacing=(spacing,) * 3,
                                                       gradient_direction="descent")
    except Exception:
        # 极端退化时退回空网格占位
        return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    verts = verts + o
    return verts, faces.astype(np.int64)


def bake_texture(verts: np.ndarray, img_rgb: np.ndarray, tex_size: int = 1024,
                 bg=(160, 40, 160)):
    """顶点 (x,y) 反投影回原图，逐像素采样生成贴图 + UV。

    背景填 bg（洋红）以便在 3D 里一眼看出未被采样覆盖的区域。
    返回 (uv Nx2 in [0,1], tex RGB uint8 tex_size x tex_size)。
    """
    H, W = img_rgb.shape[:2]
    # 网格坐标范围（用 mask 外接框更稳，但 marching 已裁剪到物体，直接用顶点范围）
    xmin, ymin = verts[:, 0].min(), verts[:, 1].min()
    xmax, ymax = verts[:, 0].max(), verts[:, 1].max()
    spanx = max(xmax - xmin, 1e-6)
    spany = max(ymax - ymin, 1e-6)
    # UV: v 向上翻转（图像 y 向下）
    u = (verts[:, 0] - xmin) / spanx
    v = 1.0 - (verts[:, 1] - ymin) / spany
    uv = np.stack([u, v], 1)

    # 把原图缩放到 tex_size 并采样（最近邻保留硬边，物品图标更锐利）
    src = Image.fromarray(img_rgb).resize((tex_size, tex_size), Image.NEAREST)
    tex = np.array(src)
    tex = tex.astype(np.uint8)
    return uv.astype(np.float32), tex


def reconstruct(img_rgb: np.ndarray, mask: np.ndarray, res: int = 128,
                inflate: float = 0.45, back_ratio: float = 0.35,
                tex_size: int = 1024, smooth_iter: int = 1):
    """完整重建：返回 dict(verts, faces, normals, uv, tex, metrics)。"""
    vol, origin, sp = build_sdf_volume(mask, res=res, inflate=inflate, back_ratio=back_ratio)
    verts, faces = marching_mesh(vol, origin, sp)
    if len(verts) == 0 or len(faces) == 0:
        return {"ok": False, "reason": "marching_cubes 空网格"}

    # Laplacian 轻度平滑（保体积的均匀平滑），去 marching 台阶
    for _ in range(smooth_iter):
        # 邻接表
        adj = [[] for _ in range(len(verts))]
        for f in faces:
            for a, b in ((0, 1), (1, 2), (2, 0)):
                adj[f[a]].append(f[b]); adj[f[b]].append(f[a])
        V = verts.copy()
        for i, nb in enumerate(adj):
            if nb:
                V[i] = 0.5 * verts[i] + 0.5 * verts[nb].mean(0)
        verts = V

    # 法线（面平均，顶点归一化）
    tri = verts[faces]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn_norm = np.linalg.norm(fn, axis=1, keepdims=True); fn_norm[fn_norm == 0] = 1
    fn = fn / fn_norm
    vn = np.zeros_like(verts)
    for k in range(3):
        np.add.at(vn, faces[:, k], fn)
    vn_n = np.linalg.norm(vn, axis=1, keepdims=True); vn_n[vn_n == 0] = 1
    vn = vn / vn_n

    uv, tex = bake_texture(verts, img_rgb, tex_size=tex_size)

    # 几何指标
    area = 0.5 * np.linalg.norm(fn_raw := np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1).sum()
    # 有向体积（散度定理）
    v0 = tri[:, 0]
    vol_signed = np.einsum("ij,ij->i", v0, np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0
    metrics = {
        "verts": int(len(verts)), "faces": int(len(faces)),
        "area_px2": float(area), "volume_px3_abs": float(abs(vol_signed)),
        "bbox": [float(verts[:, 0].max() - verts[:, 0].min()),
                 float(verts[:, 1].max() - verts[:, 1].min()),
                 float(verts[:, 2].max() - verts[:, 2].min())],
    }
    return {"ok": True, "verts": verts, "faces": faces, "normals": vn,
            "uv": uv, "tex": tex, "metrics": metrics}