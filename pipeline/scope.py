"""输入范围自检：这次上传的图，像不像「单个独立元素」？

本管线（relief 模式）只对「画面里的单个 UI 元素 / 图标 / 道具」做 2.5D 浮雕重建：
  - 不支持整幅景物 / 照片 -> 3D（没有深度估计模型，整幅输入只会得到一块亮度浮雕板）；
  - 任意物品的单张照片只能得到「正面轮廓 + 亮度浮雕」，不是真实的 360° 模型。

这里只做能确定的启发式检查，给出可执行的提示，不阻止重建、不改动模型：
  - 分割没找到独立主体（整幅被当成前景）；
  - 前景占整幅 90% 以上且分割质量不高（很可能没分出背景）；
  - 前景/背景对比很弱（segment_ui 质量分低），轮廓可能不完整；
  - 主体大面积贴画面边缘（被画面裁切，模型在裁切处是平的）。
返回 {"level": "ok"|"warn", "reasons": [...], "hints": [...], 及原始数值}。
"""
import numpy as np

COV_MAX = 0.90          # 前景占整幅超过它且分割质量不高 -> 疑似没分出主体
SCORE_MIN = 3.0         # segment_ui 质量分低于它 -> 对比太弱
SCORE_STRONG = 15.0     # 质量分够高时，"前景占满整幅"视为紧裁切而不是没分出主体
BORDER_TOUCH = 0.25     # 落在画面最外圈的掩码像素 / 全部边缘像素 超过它 -> 疑似被裁切

SCOPE_NOTE = ("本管线面向单个 UI 元素 / 图标的 2.5D 浮雕重建："
              "整幅景物图 -> 3D 不支持；任意物品照片只得到正面浮雕，不是完整 3D 模型。")


def assess_scope(mask, seg=None):
    """mask: HxW bool 前景；seg: segment_ui / segment_foreground 返回的 info（可缺省）。"""
    seg = seg or {}
    mask = np.asarray(mask, dtype=bool)
    if mask.ndim != 2 or mask.size == 0:
        return {"level": "ok", "reasons": [], "hints": [], "score": None}
    H, W = mask.shape
    cov = float(mask.mean())
    mode = str(seg.get("mode", ""))
    score = seg.get("score")
    score = float(score) if isinstance(score, (int, float)) else None
    border = np.zeros_like(mask)
    border[0, :] = border[-1, :] = True
    border[:, 0] = border[:, -1] = True
    touch = float((mask & border).sum()) / max(1.0, float(border.sum()))
    strong = score is not None and score >= SCORE_STRONG

    reasons, hints = [], []
    if mode.startswith("fallback_whole"):
        reasons.append("分割没有找到独立主体，整幅图被当成前景")
        hints.append("请用透明底或纯色背景的单元素图；整幅场景/照片不在支持范围内")
    elif cov > COV_MAX and not strong:
        reasons.append("前景占整幅 %.0f%%，几乎没有分出背景" % (cov * 100.0))
        hints.append("输入可能是整幅场景/照片或主体与背景同色；请裁出单个元素再试")
    if score is not None and score < SCORE_MIN:
        reasons.append("前景/背景对比很弱（分割质量分 %.1f），轮廓可能不完整" % score)
    if touch > BORDER_TOUCH:
        reasons.append("%.0f%% 的画面边缘像素属于前景，主体可能被画面裁切" % (touch * 100.0))
        hints.append("给主体四周留一圈背景边距后重试（贴边处会被切平）；"
                     "若这是整幅场景/照片，本管线不支持景物图 -> 3D，请裁出单个元素")
    if reasons and not hints:
        hints.append("建议用透明底 PNG 或纯色背景、只含一个元素的图")
    out = {"level": "warn" if reasons else "ok", "reasons": reasons, "hints": hints,
           "coverage": round(cov, 4), "border_touch": round(touch, 4), "score": score,
           "mode": mode}
    if reasons:
        out["note"] = SCOPE_NOTE
    return out
