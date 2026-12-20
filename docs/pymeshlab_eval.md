# pymeshlab 作为「拓扑保持减面器」的可行性评估

日期：2026-12-20。范围：LOD1/LOD2 减面（当前用 fast-simplification QEM + 粗体素兜底）。
实验对象：D20_gauge_ring（仪表环，真孔；当前 LOD2 需 1500 面、IoU 0.891），并对比另外 8 张问题样本。

## 1. 结论

- **质量上明显更优**：`meshing_decimation_quadric_edge_collapse(preservetopology=True, preserveboundary=True)`
  在 500 面就能保持水密 + 拓扑（连通分量/genus 不变），D20 的环孔在 500 面下仍然存在；
  当前"粗体素兜底"在 1000 面时把孔完全填掉（洞内像素 60,566 → 7）。
- **速度很快**：单次减面 ~0.02 s（比 fast-simplification 还快）；`import pymeshlab` 0.43 s。
- **主要风险是许可**：pymeshlab 是 **GPL-3.0**（copyleft），产品分发需要法务确认；建议只作为**可选依赖/离线工具**，不作为默认强依赖。
- 体积：Windows cp312 wheel **55.2 MB**（依赖 numpy + msvc-runtime）；pip 源要用镜像（pypi.org 在本网络 20 分钟超时，阿里云镜像秒级）。

## 2. 安装与运行环境

| 项 | 结果 |
|---|---|
| 版本 | pymeshlab 2025.7.post1 |
| 平台 wheel | win_amd64 / manylinux(x86_64/aarch64) / macOS（cp310–cp314） |
| 体积 | win 55.2 MB；linux 106 MB；macOS 55–65 MB |
| 依赖 | numpy、msvc-runtime（win） |
| 安装命令 | `pip install -i https://mirrors.aliyun.com/pypi/simple --trusted-host mirrors.aliyun.com pymeshlab` |
| 许可 | **GPL-3.0** |

## 3. API

```python
import pymeshlab as pm
ms = pm.MeshSet()
ms.add_mesh(pm.Mesh(vertex_matrix=v, face_matrix=f))
ms.apply_filter("meshing_decimation_quadric_edge_collapse",
                targetfacenum=500,
                preservetopology=True,     # 保拓扑（孔、连通分量、genus）
                preserveboundary=True,
                optimalplacement=True,
                qualitythr=0.3)
m = ms.current_mesh()
v2, f2 = m.vertex_matrix(), m.face_matrix()
```

## 4. D20 保孔实验（LOD0 = 5000 面，真孔面积占剪影 69%）

| 方法 | 面数 | 水密 | 连通分量 | 孔内像素（剪影 IoU 基准） | 剪影 IoU |
|---|---|---|---|---|---|
| LOD0 | 5000 | ✓ | 39 | 60,566 | 1.000 |
| pymeshlab topo=True | 500 | ✓ | 39 | 59,698 | 0.7685 |
| pymeshlab topo=True | 750 | ✓ | 39 | 60,168 | 0.8617 |
| pymeshlab topo=True | 1000 | ✓ | 39 | 60,106 | **0.8924** |
| pymeshlab topo=True | 1500 | ✓ | 39 | – | 0.9374 |
| pymeshlab topo=False | 500–1000 | ✗（1500 才 ✓） | – | – | 0.77–0.89 |
| 当前管线（QEM 1500） | 1500 | ✓ | 39 | – | 0.8914 |
| 当前粗体素兜底 | 1000 | ✓ | 39 | **7（孔被填掉）** | 0.5474 |

要点：
- **500 面就保住了孔**（孔内像素 59.7k，和 LOD0 的 60.6k 基本一致）；代价是轮廓略瘦（IoU 0.77）。
- **1000 面达到当前 1500 面的质量**（0.892 vs 0.891），面数少 1/3。
- `preservetopology=False` 时 500–1000 面不水密，说明"保拓扑"是必要的。
- 体积会收缩：D20 500 面时体积只有 LOD0 的 0.625（薄环被压细）；D32 0.96、D12 0.998。

## 5. 其他样本对比（pymeshlab 500 面 vs 当前管线）

| 样本 | LOD0 | pm 500 面 IoU | 当前 LOD2（面数 / IoU） |
|---|---|---|---|
| D12_button_clash_chat | 5000 | 0.9872 | 500 / 0.9886 |
| D26_badge_tennis_rackets | 5000 | 0.9884 | 500 / 0.9863 |
| D27_panel_vip_frame | 5000 | 0.9947 | 500 / 0.9924 |
| A03_compass_ai | 5000 | 0.9717 | 500 / 0.9683 |
| D15_ring_orb | 3348 | **0.9680** | 1000 / 0.9841 |
| O03_bar_loading | 5000 | 0.9909 | 500 / 0.9851 |
| A01_button_ai | 5000 | 0.9937 | 500 / 0.9891 |
| D32_icon_helmet | 3350 | **0.9568** | 750 / 0.8562 |
| D20_gauge_ring | 5000 | 0.7685 | 1500 / 0.8914 |

除 D20（500 面太狠）外，pymeshlab 在 500 面都不低于当前管线；D32 提升最大（0.856 → 0.957），
D15 在 500 面就到 0.968（当前 1000 面 0.984）。

## 6. 风险与限制

1. **GPL-3.0 许可**：分发含 pymeshlab 的产品需遵守 GPL；若产品闭源，这是硬约束。
   可选做法：只用于离线资产生产（不随产品分发）、或改用宽松许可的减面器（open3d MIT，但体积 ~100 MB+，需再评估）。
2. 体积收缩：D20 在 500 面体积剩 0.625，说明"保孔"和"保厚"要分开看；如需保厚可加体积/厚度约束或提高面数。
3. 只有 Windows/Linux/macOS 官方 wheel，Python 3.10–3.14；旧 Python 需自行编译。
4. 本次只验证了 D20 + 8 张问题样本，没有跑 50 张全量；也没有验证 UV 重算后的贴图质量（UV 由 `corner_uvs` 重算，理论无影响）。

## 7. 已接入（可选依赖）

2026-12-20 已按"可选依赖"接入 `pipeline/relief.py`：

- `has_pm()`：尝试 `import pymeshlab`，失败则全程回退；`_pm_lod()` 用
  `meshing_decimation_quadric_edge_collapse(preservetopology=True, preserveboundary=True, optimalplacement=True, qualitythr=0.3)`，
  结果再过 `finalize_mesh`（焊接 + 水密 + 导出校验）。
- LOD 选择顺序：**pymeshlab → fast-simplification QEM → 粗体素重建**；候选按"过 0.95 门槛优先、面数最少"挑选，
  都不过门槛才放宽到预算上限（普通 ≤20% LOD0，带真孔 ≤30%）。
- 每级减面器记在 `metrics.lod_src` / `report.json` 的 `extra.lod_src`。

50 张全量结果（294.1 s）：

| 指标 | 接入前 | 接入后 |
|---|---|---|
| LOD1 / LOD2 存在 | 50/50 / 50/50 | 50/50 / 50/50 |
| LOD2 严格 500 面 | 47/50 | **49/50**（仅 D20 1500 面） |
| LOD2 IoU 中位 / 最低 | 0.992 / 0.856 | **0.9947 / 0.9374** |
| IoU < 0.95 的样本 | 4 张 | **1 张（D20）** |
| D20（真孔） | 1500 面 / 0.891 | 1500 面 / **0.9374** |
| D32（已知失败） | 750 面 / 0.856 | 500 面 / **0.9568** |
| D15（域外） | 1000 面 / 0.984 | 500 面 / 0.968 |

回退验证：把 `relief._PM_OK` 置 False 后重跑 D20，仍得到 1500 面 / 0.891（QEM 兜底），说明缺 pymeshlab 时行为与接入前一致。

## 8. 建议

- **短期（质量优先、可接受 GPL）**：把 pymeshlab 作为**可选依赖**——`try: import pymeshlab` 成功则优先用它做 LOD1/LOD2，
  失败回退到 fast-simplification → 粗体素；CI 不默认安装，只在"质量基准"任务里装。
- **中期（许可敏感）**：评估 open3d（MIT）的 `simplify_quadric_decimation` 是否同样保拓扑；或维持现状（质量已达标，D20 用 1500 面）。
- **不建议**：把 pymeshlab 变成默认强依赖，除非法务确认 GPL 边界。
