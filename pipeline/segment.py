"""item3d / 前景分割

对单张物品图标求前景掩码（bool HxW）。支持两类输入：
  1) 带 alpha 通道（透明底 PNG）：直接用 alpha>thr，并填补内部空洞。
  2) RGB 实底：用 GrabCut（边框初始化）+ 形态学清理，再做小连通域过滤。
不做任何物体类别假设——纯通用。
"""
import numpy as np
import cv2
from scipy import ndimage


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """填补掩码内部的孔洞（如药水瓶身上被画成透明的液体轮廓）。"""
    m = (mask > 0)
    # 对取反做连通域标记，凡是不与图像边界相连的背景块都算孔洞 -> 填成前景
    inv = ~m
    lab, n = ndimage.label(inv)
    if n == 0:
        return m
    border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    border.discard(0)
    holes = np.isin(lab, list(border))
    out = m | (inv & ~holes)
    return out


def _drop_small(mask: np.ndarray, min_area_ratio: float = 0.0008) -> np.ndarray:
    """去掉面积占比极小的噪点连通域；保留所有较大组件（戒指=环+宝石都保留）。"""
    m = (mask > 0)
    lab, n = ndimage.label(m)
    if n == 0:
        return m
    total = m.size
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    keep = [i + 1 for i, s in enumerate(sizes) if s >= min_area_ratio * total]
    if not keep:
        # 全都很小则保留最大的一个，避免空掩码
        keep = [int(np.argmax(sizes)) + 1]
    return np.isin(lab, keep)


def _preserve_background_holes(mask: np.ndarray, img_rgb: np.ndarray,
                               color_tol: float = 60.0) -> np.ndarray:
    """保留"被物品包围但实为背景"的孔洞（如戒指环、钥匙环的孔）。

    关键：边框泛洪爬不进被物品包围的封闭孔，会把孔误标成前景。
    这里改为在原图里找"颜色接近背景色 且 不与图像边界相连"的封闭块，
    直接从 mask 挖除，从而保留真孔；药水瓶身这类"颜色属物品"的内部区
    不会被挖（其颜色与背景差得远）。
    """
    H, W = mask.shape
    # 边框背景参考色（四角区域中位数，鲁棒）
    corners = np.concatenate([
        img_rgb[:8, :8].reshape(-1, 3), img_rgb[:8, -8:].reshape(-1, 3),
        img_rgb[-8:, :8].reshape(-1, 3), img_rgb[-8:, -8:].reshape(-1, 3)])
    bg_ref = np.median(corners, axis=0)
    # 颜色接近背景的像素
    dist = np.linalg.norm(img_rgb.astype(np.float32) - bg_ref.astype(np.float32), axis=2)
    bgcolored = dist < color_tol
    lab, n = ndimage.label(bgcolored)
    if n == 0:
        return mask
    border_ids = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    border_ids.discard(0)
    out = mask.copy()
    for cid in range(1, n + 1):
        if cid in border_ids:
            continue                    # 与边界相连的是真外部背景，跳过
        region = (lab == cid)
        if region.sum() < 16:           # 过小忽略（噪点/高光）
            continue
        out[region] = False             # 被前景包围的背景色块 -> 挖成孔
    return out


def segment_foreground(img_rgb: np.ndarray, alpha: np.ndarray | None = None,
                       fill_holes: bool = True):
    """返回 (mask bool HxW, info dict)。img_rgb: uint8 HxWx3。

    fill_holes=False 时保留掩码内部的孔洞（环、框、提手），供孔洞感知重建使用。
    """
    H, W = img_rgb.shape[:2]
    info = {"H": int(H), "W": int(W)}

    # ---- 1) 透明底：用 alpha ----
    if alpha is not None:
        a = (alpha > 24)
        if fill_holes:
            a = _fill_holes(a)
        a = _drop_small(a)
        cov = float(a.mean())
        info.update(mode="alpha", coverage=cov)
        if 0.005 < cov < 0.95:      # 合理前景占比才采用
            return a, info

    # ---- 2) 实底：多候选分割 + 自动择优 ----
    # 边框泛洪对低对比度/多色物体会泄漏或反选（如灰墙、白点蘑菇），
    # 故同时跑 GrabCut、颜色距离阈值，按"前景占比最接近 0.3"选最合理者。
    rgb = np.ascontiguousarray(img_rgb)
    cands = []
    for tol in (10, 6):
        mf = _border_flood_bg(rgb, tol=tol)
        cands.append((float(mf.mean()), mf, f"border_flood(tol{tol})"))
    gc, ok = _grabcut_mask(rgb)
    if ok:
        cands.append((float(gc.mean()), gc, "grabcut"))
    mc = _color_dist_mask(rgb)
    cands.append((float(mc.mean()), mc, "color_dist"))
    # 合理前景占比 [0.05,0.85]；在此区间内取最接近 0.3 的
    in_range = [c for c in cands if 0.05 <= c[0] <= 0.85]
    pool = in_range if in_range else cands
    cov, m, mode = min(pool, key=lambda c: abs(c[0] - 0.3))
    # 最终兜底：仍失败才整幅（尽量不走到这）
    if cov > 0.92 or cov < 0.005:
        m = np.ones((H, W), bool)
        mode = "fallback_whole"
    m = _fill_holes(m) if fill_holes else m
    # 说明：此处刻意【不】挖环孔。重建是"把填充后的剪影鼓成实心体"，
    # 若在此挖孔，SDF 仍会填充，正面剪影反而对不上挖孔 mask，IoU 暴跌。
    # 真拓扑孔需体积感知重建，超出本管线范围（见 README 局限说明）。
    m = _drop_small(m)
    info.update(mode=mode, coverage=float(m.mean()))
    return m, info


def _lab(rgb):
    return cv2.cvtColor(np.ascontiguousarray(rgb), cv2.COLOR_RGB2LAB).astype(np.float32)


def _color_dist_fixed(rgb, thr):
    """颜色距离阈值分割（固定阈值）：与边框背景色相差超过 thr 的像素判为前景。"""
    H, W = rgb.shape[:2]
    b = max(6, int(0.02 * min(H, W)))
    border = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
                             rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
    bg = np.median(border, axis=0).astype(np.float32)
    dist = np.linalg.norm(rgb.astype(np.float32) - bg, axis=2)
    m = (dist > thr).astype(np.uint8)
    k = np.ones((3, 3), np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
    return m.astype(bool)


def _grad_map(rgb):
    """Lab 空间的梯度幅值（每像素变化量）。"""
    lab = cv2.GaussianBlur(_lab(rgb), (0, 0), 1.0)
    gx = cv2.Sobel(lab, cv2.CV_32F, 1, 0, ksize=3) / 8.0
    gy = cv2.Sobel(lab, cv2.CV_32F, 0, 1, ksize=3) / 8.0
    return np.sqrt((gx ** 2 + gy ** 2).sum(-1)), lab


def _drop_small_rel(mask, rel=0.006, border_rel=0.05):
    """去掉相对主体很小的碎块（背景里的星点等）。

    贴边且远小于主体的块也去掉（相邻元素的边角、邻件阴影）。
    文字笔画这类不贴边的小部件保留。
    """
    lab, n = ndimage.label(mask)
    if n <= 1:
        return mask
    sizes = ndimage.sum(mask, lab, range(1, n + 1))
    big = sizes.max()
    border = set(lab[0, :]) | set(lab[-1, :]) | set(lab[:, 0]) | set(lab[:, -1])
    border.discard(0)
    keep = []
    for i, s in enumerate(sizes, start=1):
        if s < rel * big:
            continue
        if i in border and s < border_rel * big:
            continue
        keep.append(i)
    return np.isin(lab, keep)


def score_mask(lab, grad, m):
    """给候选掩码打分（越高越好）。

    三项相乘：
      s     前景/背景的颜色分离度 ÷ 背景方差（背景里混入前景部件时方差会明显变大）
      ratio 边界梯度 ÷ 内部梯度（好分割的边界落在边缘上，而内部是平的；
            只抠出物体内部深色线条的候选，内外梯度一样高，比值接近 1）
    旧管线按"前景占比最接近 0.3"选候选，元素占画面一半以上时会选到错误候选
    （例如只抠出按钮里的深色圆和一条边），这里改为按分割质量选。
    """
    area = float(m.mean())
    if area < 0.02 or area > 0.97:
        return -1.0
    fg = lab[m]
    bg = lab[~m]
    if len(fg) < 30 or len(bg) < 30:
        return -1.0
    sep = float(np.linalg.norm(fg.mean(0) - bg.mean(0)))
    var_f = float(fg.var(0).mean())
    var_b = float(bg.var(0).mean())
    s = sep / (np.sqrt(var_b) + 0.35 * np.sqrt(var_f) + 1.0)
    m8 = m.astype(np.uint8)
    b = m & ~cv2.erode(m8, np.ones((5, 5), np.uint8)).astype(bool)
    if b.sum() < 10:
        return -1.0
    inner = cv2.erode(m8, np.ones((9, 9), np.uint8)).astype(bool)
    bval = float(grad[b].mean())
    ival = float(grad[inner].mean()) if inner.sum() > 20 else bval
    ratio = bval / (ival + 0.5)
    return s * (0.3 + min(ratio, 3.0))


def segment_ui(img_rgb: np.ndarray, alpha: np.ndarray | None = None, fill_holes: bool = True):
    """面向 UI 设计图的分割（relief 管线与验证集参考掩码用）。

    与 segment_foreground 的区别：不假设前景占比，按分割质量在多个候选里择优。
    返回 (mask bool HxW, info dict)。fill_holes=False 时保留掩码内部的孔洞。
    """
    H, W = img_rgb.shape[:2]
    info = {"H": int(H), "W": int(W)}
    if alpha is not None:
        a = (alpha > 24)
        if fill_holes:
            a = _fill_holes(a)
        a = _drop_small(a)
        info.update(mode="alpha", coverage=float(a.mean()))
        if 0.005 < a.mean() < 0.97:
            return a, info
    rgb = np.ascontiguousarray(img_rgb)
    grad, lab = _grad_map(rgb)
    cands = []
    for tol in (6, 10, 16):
        cands.append((_border_flood_bg(rgb, tol=tol), "border_flood(tol%d)" % tol))
    for thr in (18.0, 35.0, 60.0, 100.0):
        cands.append((_color_dist_fixed(rgb, thr), "color_dist(%d)" % int(thr)))
    gc, ok = _grabcut_mask(rgb)
    if ok:
        cands.append((gc, "grabcut"))
    best, best_s, best_mode = None, -1.0, None
    for m, mode in cands:
        mf = _drop_small(_fill_holes(m))
        s = score_mask(lab, grad, mf)
        if s > best_s:
            best, best_s, best_mode = m, s, mode
    if best is None:
        best, best_mode = np.ones((H, W), bool), "fallback_whole"
    # 补全：首选候选如果是"元素的一圈细碎边"（填不满 bbox，且凸包内、掩码外的区域
    # 颜色不像背景），用它包围盒初始化的 GrabCut 重新补成整块；补出的块明显更大才采用。
    # 例：白开关配浅灰底时，唯一的强对比候选是开关描边和文字边，整块白色开关反而对比低；
    # 而环形仪表（镂空是真的）凸包内是背景色，不会触发。
    if best.any():
        ys, xs = np.where(best)
        bx0, by0, bx1, by1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        hull = cv2.convexHull(np.column_stack([xs, ys]).astype(np.int32))
        hull_area = float(cv2.contourArea(hull))
        bbox_area = float(max((bx1 - bx0) * (by1 - by0), 1))
        if hull_area > 0 and best.sum() < 0.5 * bbox_area:
            hull_m = np.zeros(best.shape, np.uint8)
            cv2.fillPoly(hull_m, [hull.reshape(-1, 1, 2)], 1)
            interior = hull_m.astype(bool) & ~best
            b = max(6, int(0.02 * min(best.shape)))
            band = np.concatenate([rgb[:b].reshape(-1, 3), rgb[-b:].reshape(-1, 3),
                                   rgb[:, :b].reshape(-1, 3), rgb[:, -b:].reshape(-1, 3)])
            if interior.sum() >= 0.02 * best.size:
                bg = np.median(band.astype(np.float32), axis=0)
                d = np.linalg.norm(rgb[interior].astype(np.float32) - bg, axis=1)
                # 两种"碎片漏掉了本体"的信号：颜色不像背景；或颜色接近但内部有明显明暗结构
                # （白头盔配白卡片：两者都是白的，但头盔本体有渐变和暗边，卡片是平的）
                std_i = float(rgb[interior].astype(np.float32).std(axis=0).mean())
                std_b = float(band.astype(np.float32).std(axis=0).mean())
                if float(np.median(d)) > 12.0 or (std_i > 6.0 and std_i > 3.0 * max(std_b, 1.0)):
                    g = _grabcut_rect(rgb, (bx0, by0, bx1, by1))
                    ok = False
                    if g is not None:
                        gf = _drop_small_rel(_drop_small(_fill_holes(g)))
                        # 只在"碎片贴着补全区边界"时用包围盒补全（碎片就是元素自己的描边）。
                        # 若碎片落在补全区内部（四周留出明显边距），补出来的多半是元素底下的
                        # 底座卡片（D31 玻璃底座、D32/D33 白色卡片），不应把元素扩成卡片。
                        dist = ndimage.distance_transform_edt(gf)
                        d_max = float(dist.max())
                        d_frag = float(np.median(dist[best])) if d_max > 0 else d_max
                        if (gf.sum() > 2.0 * best.sum() and 0.02 < gf.mean() < 0.97
                                and d_frag < 0.2 * d_max):
                            best, best_mode = g, best_mode + "+rect_gc"
                            ok = True
                    if not ok:
                        # 低对比细化：碎片只抠到元素的一部分（白对白、半透明对渐变底）。
                        # 以碎片为 sure-fg，分别用"外扩一环"和"凸包内部"做 probable-fg 跑 GrabCut，
                        # 取面积最大、且质量不低于碎片 60% 的那个——既能补出本体，又不会带进底座卡片。
                        band_px = max(4, int(round(0.08 * min(bx1 - bx0, by1 - by0))))
                        grow_c = []
                        for nm, v in (("band", _grabcut_grow(rgb, best, "band", band_px=band_px)),
                                      ("hull", _grabcut_grow(rgb, best, "hull"))):
                            if v is None:
                                continue
                            vf = _drop_small_rel(_drop_small(_fill_holes(v)))
                            if vf.sum() < 1.3 * best.sum() or not (0.02 < vf.mean() < 0.97):
                                continue
                            # 补出来的必须是实心块：中位内切半径太小说明还是碎片/条带，
                            # 补了只会让掩码更碎（网格做不出来、真孔判定也会乱）
                            thick = float(np.median(ndimage.distance_transform_edt(vf)[vf]))
                            if thick < 0.03 * min(bx1 - bx0, by1 - by0):
                                continue
                            s = score_mask(lab, grad, vf)
                            if s < 0.6 * best_s:
                                continue
                            grow_c.append((int(vf.sum()), nm, v))
                        if grow_c:
                            grow_c.sort(key=lambda t: -t[0])
                            best, best_mode = grow_c[0][2], best_mode + "+grow_" + grow_c[0][1]
    m = _fill_holes(best) if fill_holes else best
    m = _drop_small_rel(_drop_small(m))
    info.update(mode=best_mode, coverage=float(m.mean()), score=round(float(best_s), 3))
    return m, info


def _color_dist_mask(rgb: np.ndarray) -> np.ndarray:
    """颜色距离阈值分割：远离边框背景色的像素判为前景。

    对低对比度物体比泛洪稳（不受"渐进色爬入物体"影响）；
    缺点：物体内部与背景同色的区域会被判为背景（后续 _fill_holes 会补回一部分）。
    """
    H, W = rgb.shape[:2]
    corners = np.concatenate([
        rgb[:12, :12].reshape(-1, 3), rgb[:12, -12:].reshape(-1, 3),
        rgb[-12:, :12].reshape(-1, 3), rgb[-12:, -12:].reshape(-1, 3)])
    bg = np.median(corners, axis=0).astype(np.float32)
    f = rgb.astype(np.float32)
    dist = np.linalg.norm(f - bg, axis=2)
    # 阈值取背景距离分布的 P90 与固定值中较大者，自适应对比度
    thr = max(25.0, float(np.percentile(dist, 90)))
    m = dist > thr
    # 形态学清理
    k = np.ones((5, 5), np.uint8)
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_CLOSE, k)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, k)
    return m.astype(bool)


def _border_flood_bg(rgb: np.ndarray, tol: int = 12) -> np.ndarray:
    """从图像四周边框多种子泛洪背景，返回前景 bool。

    floodFill 用邻域差(loDiff/upDiff)比较，能顺着平滑渐变爬满背景，
    在物品强边缘处停止——比 GrabCut 更适合 UI 图标的渐变底。
    """
    H, W = rgb.shape[:2]
    ffmask = np.zeros((H + 2, W + 2), np.uint8)
    seeds = [(0, 0), (0, W - 1), (H - 1, 0), (H - 1, W - 1),
             (0, W // 2), (H - 1, W // 2), (H // 2, 0), (H // 2, W - 1)]
    flags = 4 | (tol << 8) * 0  # placeholder, 用 loDiff/upDiff 元组更直观
    for (sy, sx) in seeds:
        if ffmask[sy + 1, sx + 1] != 0:
            continue
        try:
            cv2.floodFill(rgb.copy(), ffmask, (sx, sy), 255,
                          loDiff=(tol,) * 3, upDiff=(tol,) * 3,
                          flags=4 | (255 << 8))
        except cv2.error:
            continue
    bg = ffmask[1:H + 1, 1:W + 1] > 0
    return ~bg


def _grabcut_grow(rgb, seed, mode, band_px=8, iters=8):
    """以 seed 为 sure-fg、seed 外围一圈为 probable-fg 跑 GrabCut，让元素本体沿自身明暗长出来。

    mode="band": probable-fg = seed 外扩 band_px 像素的一环；
    mode="hull": probable-fg = seed 凸包内（腐蚀 2px 留出 sure-bg 外圈）。
    用于"碎片只抠到元素的一部分"的低对比元素（白对白、半透明对渐变底）。
    """
    H, W = rgb.shape[:2]
    gc = np.full((H, W), cv2.GC_BGD, np.uint8)
    if mode == "band":
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * band_px + 1, 2 * band_px + 1))
        prob = cv2.dilate(seed.astype(np.uint8), k).astype(bool) & ~seed
    else:
        ys, xs = np.where(seed)
        hull = cv2.convexHull(np.column_stack([xs, ys]).astype(np.int32))
        hm = np.zeros((H, W), np.uint8)
        cv2.fillPoly(hm, [hull.reshape(-1, 1, 2)], 1)
        hm = cv2.erode(hm, np.ones((5, 5), np.uint8))
        prob = hm.astype(bool) & ~seed
    gc[prob] = cv2.GC_PR_FGD
    core = cv2.erode(seed.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    gc[core if core.sum() >= 0.4 * seed.sum() else seed] = cv2.GC_FGD
    bgd = np.zeros((1, 65), np.float64); fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.setRNGSeed(12345)   # GrabCut 内部的 k-means 会用到全局随机数，固定种子保证结果可复现
        cv2.grabCut(np.ascontiguousarray(rgb), gc, None, bgd, fgd, iters, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    return (gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)


def _grabcut_rect(rgb, box, pad=6, iters=6):
    """用给定包围盒初始化 GrabCut：框内 probable-fg、框外 sure-bg。

    用于把"只剩一圈碎边"的首选候选补成整块（低对比元素）。
    """
    H, W = rgb.shape[:2]
    x0, y0, x1, y1 = box
    x0 = max(2, x0 - pad); y0 = max(2, y0 - pad)
    x1 = min(W - 2, x1 + pad); y1 = min(H - 2, y1 + pad)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return None
    gc = np.full((H, W), cv2.GC_BGD, np.uint8)
    gc[y0:y1, x0:x1] = cv2.GC_PR_FGD
    b = max(3, int(0.01 * min(H, W)))
    gc[:b] = cv2.GC_BGD; gc[-b:] = cv2.GC_BGD
    gc[:, :b] = cv2.GC_BGD; gc[:, -b:] = cv2.GC_BGD
    bgd = np.zeros((1, 65), np.float64); fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.setRNGSeed(12345)   # GrabCut 内部的 k-means 会用到全局随机数，固定种子保证结果可复现
        cv2.grabCut(np.ascontiguousarray(rgb), gc, None, bgd, fgd, iters, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return None
    return (gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)


def _grabcut_mask(rgb: np.ndarray):
    """GrabCut 分割，返回 (前景 bool, 是否成功)。"""
    H, W = rgb.shape[:2]
    gc_mask = np.full((H, W), cv2.GC_PR_BGD, np.uint8)
    b = max(2, int(round(0.02 * max(H, W))))
    gc_mask[b:H - b, b:W - b] = cv2.GC_PR_FGD
    bgd = np.zeros((1, 65), np.float64); fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.setRNGSeed(12345)   # GrabCut 内部的 k-means 会用到全局随机数，固定种子保证结果可复现
        cv2.grabCut(np.ascontiguousarray(rgb), gc_mask, None, bgd, fgd, 5,
                    cv2.GC_INIT_WITH_MASK)
        m = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 1, 0).astype(bool)
        return m, True
    except cv2.error:
        return np.ones((H, W), bool), False
