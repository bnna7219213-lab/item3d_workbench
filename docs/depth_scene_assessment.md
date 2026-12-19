# Depth Anything 接入「景物 → 3D」可行性与工作量评估

评估日期：2026-12-19。状态：**MVP 命令行已实现**。
实现进度：2026-12-19 步骤 1 已完成 —— `pipeline/fetch_depth_model.py`（hf-mirror 下载 fp32 ONNX 99.06 MB，sha256 `afb6a5c2…1df10c`）、
`pipeline/depth_est.py`（预处理/推理/后处理封装），518×518 冒烟通过（首跑 0.85 s 含加载，重复中位 0.34 s；天空 0.04 → 地面 4.23）。
步骤 2–3 已完成 —— `relief._finish_relief` 公共尾段、`scene_height_field`、`reconstruct_scene`、`main.py --mode scene`
（+ `item_depth.png`，report 的 conformity 为 null、checks 同 relief）。场景默认：thickness 0.06、detail 0.9、
depth_lo/hi 2/98、depth_smooth 0.006（×长边）、depth_smooth_fine 0.0015。
冒烟：合成 518×518 景物，budget 5000 → 5000 面、fast-simplification(weld 1e-09)、全部 checks 通过、3.7 s；
budget 12000 → 12000 面、全部 checks 通过；D15 透视图 → 5000 面全部 checks 通过、lod [5000,1650,500]。
新增 `hf["uv_strict_interior"]`（scene 用）：正面只认法线朝上（fn.z>0.35），深度断崖面走侧壁色带映射
（否则断崖按正面平面投影 → uv_no_degenerate 失败，5.6% 退化 UV）；`build_atlas` 同标记下，整幅掩码（无轮廓法线）
按像素所在画框边分 4 段取侧壁色（上=天空色、下=草地色、左右=沿 y 渐变），不再全用同一边框中位色；
`render_item.preview_arrays` 的图集坐标翻转（y 取反 + uv v 取反）对 mode=="scene" 同样生效（否则预览上下颠倒）。
冒烟：合成 518×518 重新生成后 preview_front 与原图同向（天空在上），6 视图正常，checks 全过。
步骤 5 已完成（server/web + 端到端用例）；另补了浏览器端 relief 回归用例 `tests/test_relief_browser.py`（模式切换 → relief 上传 → 预览 / report / 网络请求断言，23 项全过；截图 `tests/relief_e2e_browser.png`；缺 Playwright / chromium 时打印 SKIP 退出 0，`--require-browser` 视为失败）：`server/app.py` 的 `/api/generate` 支持 `mode` 字段（relief/scene，非法 400；
scene 缺模型时 job 直接 error）、`/api/job/<id>` 回传 `mode`；`web/` 左侧新增「重建模式」按钮（relief / scene + 提示文案），
上传带 `mode`；scene 完成后显示深度图缩略图 + 「下载 深度图」按钮；`tests/test_scene_e2e.py` 起 server 走完整 HTTP 流程
（含非法 mode 400、默认 relief 回归、zip 含 item_depth.png）并已在托管浏览器里实测一遍（scene 按钮点击 → 上传 518 合成图 →
状态「完成 ✓」、#depthBox 显示、深度图 518×518 加载、three.js 画布渲染、控制台 0 error；截图 `tests/scene_e2e_browser.png`）。
相关：`README.md`「支持范围」、`ui3d/REPORT.md` 5.3「能力边界」、`pipeline/relief.py`。

## 结论

- **可行**，走 **Depth Anything V2 Small + ONNX Runtime** 路线：本机托管 Python 已装 `onnxruntime 1.20.1`（`pip list` 确认），
  不需要 torch / transformers。新增只有模型文件：27.3 MB（int8 量化）或 99.1 MB（fp32）。
- 本机 CPU 实测 518×518 输入：fp32 **0.34 s/张**、int8 **0.32 s/张**（16 逻辑核，onnxruntime 1.20.1，见下）。
  现有 relief 50 张全量 288 s → 5.76 s/张，深度推理只多约 **+0.35 s/张（+6%）**。
- 产出仍是 **2.5D「景深浮雕板」**：整幅矩形板 + 深度高度场，不是真正的 3D 场景（单视角看不到的背面/遮挡区没有信息）。
  对外文案应写「景物 → 3D 浮雕 / 景深板」。
- 与 relief 的衔接很小：网格/图集/法线/UV/导出/检查代码都不动，只把 `height_field` 换成 `scene_height_field(depth)`。
- 工作量：命令行 MVP 约 **2–3 人·天**；加网页端选项约 **3.5–4 人·天**。

## 1. 模型 / 许可 / 权重体积

| 模型 | 参数 [3] | 权重体积 | 许可 | 商用 |
|---|---|---|---|---|
| Depth Anything V2 **Small** | 24.8 M | HF safetensors 99.18 MB [2]；ONNX fp32 99.06 MB（实测下载）；ONNX int8 27.26 MB（实测下载）；ONNX fp16 ≈47.3 MB [4] | **Apache-2.0** [1] | ✅ |
| V2 Base | 97.5 M | fp32 ≈390 MB 量级 | CC-BY-NC-4.0 [1] | ❌ |
| V2 Large | 335.3 M | fp32 ≈1.3 GB 量级 | CC-BY-NC-4.0 [1] | ❌ |

→ 选 **Small**（唯一可商用的；Base/Large 不可用于产品）。

## 2. 依赖路线

**A. ONNX Runtime（推荐）**
- 依赖：`onnxruntime`（已装）。预处理自己写 ~20 行：长边缩到 518、取 14 的倍数（`keep_aspect_ratio`，`ensure_multiple_of: 14`）、
  `/255`、ImageNet mean `[0.485,0.456,0.406]` / std `[0.229,0.224,0.225]`、NCHW。
- 权重：`onnx-community/depth-anything-v2-small`（已实测可用）。下载：huggingface.co 本网络超时，**hf-mirror.com 可用**
  （99 MB 31.6 s / 27 MB 85.9 s）。获取脚本需支持镜像 URL。
- 输入是动态 shape（`[batch,3,H,W]`，H/W 为 14 的倍数），输出 `predicted_depth` 同 H×W。

**B. transformers + torch（不推荐）**
- 官方支持：`pipeline("depth-estimation", model="depth-anything/Depth-Anything-V2-Small-hf")` 或
  `DepthAnythingForDepthEstimation` [5]。但要装 torch（Windows CPU wheel 数百 MB）+ transformers 全家桶，
  安装后磁盘 ≈1 GB 量级；对本管线没有额外收益。

## 3. 本机 CPU 实测（518×518，onnxruntime 1.20.1 CPUExecutionProvider，16 逻辑核 AMD）

| 模型 | 体积 | 加载 | 首次 | 中位（默认线程） | 4 线程中位 |
|---|---|---|---|---|---|
| `model.onnx`（fp32） | 99.1 MB | 0.26 s | 0.36 s | **0.34 s** | 0.41 s |
| `model_quantized.onnx`（int8） | 27.3 MB | 0.25 s | 0.34 s | **0.32 s** | – |

- int8 与 fp32 输出相关系数 0.9968（2000 个采样值），速度几乎一样 → **用 fp32**（少一层量化不确定性；在意体积再用 int8）。
- 进程 RSS ≈ 425 MB（含 onnxruntime）。
- 非方图可用：350×518 直接推理，输出同尺寸。
- 输出语义：**相对逆深度**（越大越近，无绝对尺度）。合成景物测试：天空 0.0 / 地面 4.5，方向正确。
- 对照：现有 relief 全量 288 s / 50 张 = 5.76 s/张（含分割、网格、图集、预览、评估）→ 推理 +0.35 s 约 +6%。
- 注：以上为 16 核机器实测；4–8 线程笔记本预计 0.6–1.5 s/张（估计，未实测）。

## 4. 与现有 relief 管线的衔接方式

现有 `reconstruct_relief(rgb, alpha, out_dir, budget, **kw)`（`pipeline/relief.py:529`）：

```
mask, holes, seg = segment_holes(rgb, alpha)                         # ① 分割
hf = height_field(rgb, mask, p)                                       # ② 高度场
(v0,f0), info = build_lowpoly(hf["f2d"], hf["zf"], budget, grid_res)  # ③ SDF 体素 → marching cubes → QEM → finalize
tex, nrm, lay = build_atlas(rgb, hf, tex)                             # ④ 三区图集 + 法线贴图
corner_normals / corner_uvs → export_mesh → LOD1/LOD2                 # ⑤ 法线/UV/导出（依赖 hf 的 bbox/mask_s/d_in/zf_fine/geo_sigma/holes）
```

`hf` 的键：`zf, zf_fine, geo_sigma, f2d, d_in, mask_s, T, r, wall, bbox, holes`。

**scene 模式（`--mode scene`）**：

1. 新 `pipeline/depth_est.py`：`estimate_depth(rgb) -> float32 HxW`
   （模块级缓存 session；resize → 14 的倍数 → 归一化 → 推理 → 双线性插值回原尺寸）。
2. 新 `scene_height_field(depth, p)`：生成与 `height_field` **同构**的 `hf`：
   - `mask_s` = 全 True（整幅矩形）；`d_in` = 到画框的内侧距离；`bbox` = 全幅；`holes` = 全 False
   - `d = clip((depth − P2) / (P98 − P2), 0, 1)`（按图内百分位归一化；可选 log 压缩）
   - `T / r / wall` 复用现公式（场景建议厚度 `thickness` 调小到 0.05–0.08，作参数）
   - `zf = wall + bevel + detail_scene * T * d_smooth`；`zf_fine` 用轻平滑版；`geo_sigma` 同义
     （`build_atlas` 的法线贴图 = `zf_fine` 减其高斯低通后的梯度）
   - `f2d` = 到画框的 signed distance
3. `relief.py`：把 ③–⑤ 抽成 `_finish_relief(rgb, hf, out_dir, p)`；`reconstruct_relief(..., hf=None)` 或新增
   `reconstruct_scene(rgb, depth, out_dir, ...)`。**③④⑤ 内部一行不改**。
4. `main.py`：加 `--mode scene`；`report.json` 的 `conformity` 跳过（无真值掩码，记 null），`eval_game.mesh_checks` 照用
   （水密 / 绕向 / 面数预算 / UV / 归一化 / export_valid）；新增 `item_depth.png` 深度预览。
5. `scope.py`：scene 模式不触发「主体贴边」告警（整幅本来就是前景）；`assess_scope(mask, seg, mode="scene")` 返回 ok。
6. server / web（可选 v2）：上传表单加 mode 选择，或 scope 告警时提示「可切到 scene 模式」。

## 5. 预期效果与边界

- 能做：风景 / 室内 / 街景照片 → 有真实景深层次的浮雕板（天空最远、前景最近），比现在的亮度浮雕强得多。
- 不能：单视角 2.5D；遮挡后的物体不存在；背面要新视角只能靠生成（不做）；深度边界发糊，细杆/线可能丢；
  尺度是相对的（按图内百分位归一化），不同照片厚度不可比。
- **预算风险**：QEM 5000 面对全幅深度场偏紧，可能翻折/退化 lowres → 场景默认 budget 建议 10k–20k（或加大平滑、靠法线贴图补细节）。
- 深度跳变（遮挡边界）是「悬崖」：需对 depth 做轻度 clamp/平滑，避免薄壁折叠。
- 天空：DA 输出最远 → 会映射成板的最低平面；若要「抠掉天空做剪影板」，另加 depth 阈值开关。
- 许可：只用 Small（Apache-2.0）。

## 6. 工作量（人·天）

| # | 内容 | 涉及文件 | 估算 |
|---|---|---|---|
| 1 | 模型获取脚本 + ONNX 推理封装（预处理/后处理/缓存） | 新 `pipeline/depth_est.py`、`ui3d/fetch_sources.py` 风格脚本 | 0.5 |
| 2 | `relief.py` 抽公共尾段 + `scene_height_field` | `pipeline/relief.py` | 0.5–1 |
| 3 | `main.py --mode scene`（report、深度预览）、`scope.py` 适配 | `pipeline/main.py`、`pipeline/scope.py` | 0.5 |
| 4 | 验证：合成场景 + 10–20 张公开场景图；跑 mesh_checks；调参（thickness / detail / 预算 / 平滑） | 新 `scene_eval/` | 0.5–1 |
| 5 | （可选）server/web 模式选择 | `server/app.py`、`web/*` | 0.5 |
| | **MVP（1–4）** | | **2–3 人·天** |
| | **含网页端** | | **3.5–4 人·天** |

## 7. 主要风险

1. 5000 面预算 + 全幅深度场：QEM 可能不流形/翻折（`finalize_mesh` 已有回退，但可能落到 lowres）→ 需实测并给场景单独 budget。
2. 没有场景真值深度：只能 `mesh_checks` + 目视 + 合成「前/后关系已知」的小测试，无法算 IoU 类指标。
3. 深度图在遮挡边界发糊，细结构丢失，属于模型本身上限。
