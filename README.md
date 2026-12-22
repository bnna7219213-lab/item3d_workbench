# item3d_workbench · 游戏物品/图标 单图→3D 重建工作台

独立项目。与「人物肖像」管线（`portrait_hair` / `portrait3d_workbench`）**完全分离**——本管线不依赖人脸关键点，对**单个立体 UI 元素 / 游戏物品图标**（按钮、开关、徽章、武器/道具/宝石/药水…）做单图 → 3D 重建。

## 快速开始

```
cd item3d_workbench
python server/app.py        # 或双击 start.bat
```

浏览器打开 `http://127.0.0.1:8788`。左侧选「重建模式」：**浮雕板件 relief**（默认，单个 UI 元素 / 图标）或 **景物景深 scene**（整幅景物照片 → 2.5D 景深浮雕板）→ 拖拽图片或点选示例 I01–I12 → 后台重建 → 右侧 three.js 展示厅交互查看 → 单文件或打包下载。scene 模式额外显示深度图缩略图与「下载 深度图」按钮。输入不像「单个元素」时，状态下方会显示黄色「范围提示」；
重建完成后会显示「LOD：5000 / 1650 / 500 面 · 减面：pymeshlab」，左下角还会显示运行环境（pymeshlab 是否可用 / 深度模型是否就绪）。

## 支持范围（能做什么 / 不能做什么）

| 输入 | 支持 | 说明 |
|---|---|---|
| 单个立体 UI 元素（按钮 / 开关 / 徽章 / 图标…），透明底或纯色、简单渐变底 | ✅ 主场景 | `relief` 模式：板件 + 倒角 + 亮度浮雕。50 张立体 UI 验证集数值 50/50，视觉可用 47/50（`ui3d/REPORT.md`） |
| 单个游戏道具图标（剑 / 盾 / 药水 / 金币…） | ✅ 可出模型，越复杂越差 | `relief` 出正面浮雕；`legacy` 出剪影鼓包（一致性测试见下文） |
| 白对白、半透明对渐变底的极低对比元素 | ⚠️ 部分 | 分割可能只取到元素的一部分（D31 / D32 已知失败） |
| 透视 / 等轴测视角的 3D 渲染图 | ⚠️ 只能做正面浮雕 | 不做多视角求解，遮挡与纵深丢失 |
| 含多个元素的整屏 UI / 海报 | ❌ 不支持 | 请先裁出单个元素 |
| 整幅景物 / 场景照片 → 3D 浮雕板 | ⚠️ `--mode scene`（2.5D） | Depth Anything V2 Small 单目深度 → 整幅景深浮雕板；单视角，不是真 3D 场景（遮挡/背面没有信息），详见 `docs/depth_scene_assessment.md` |
| 任意物品的照片（杯子 / 鞋 / 玩具…） | ⚠️ 仅正面浮雕 | 轮廓来自单张图分割，不是真实 360° 模型；背面是平底，看不到的结构无法恢复 |
| 多视角 / 视频 → 3D、文字 / 图片生成 | ❌ 不做 | 本工具只做「单图 → 3D 模型」重建 |

**范围自检** `pipeline/scope.py`：每次重建后检查输入是否像单个元素，结果写进 `report.json` 的 `scope` 字段
（命令行打印 `[范围提示]`，网页端显示黄色提示框，`/api/job/<id>` 返回 `warnings` / `hints`）。
触发条件：分割没找到独立主体（整幅被当前景）、前景占整幅 >90% 且分割质量不高、前景/背景对比很弱（质量分 < 3）、
主体贴画面边缘（>25% 边缘像素是前景，可能被裁切）。它只提示、不阻止重建，也不改模型。

## 重建方法（默认 relief：浮雕板件）

对单张「单个元素」图：

1. **分割** `pipeline/segment.py` → `segment_ui`：透明底用 alpha；实底在「边框泛洪 / 颜色距离 / GrabCut」多个候选里按分割质量择优，保留真孔；只抠到描边时用包围盒 GrabCut / 低对比细化补全。
2. **高度场** `pipeline/relief.py`：元素掩码 → 板件 + 圆弧倒角 + 以亮度为启发式的浮雕高度（亮 = 高）。
3. **网格**：高度场 → SDF 体素 → marching cubes 高模 → 二次误差（QEM）减面到预算（默认 5000 面）→ 焊接并校验内存网格与导出文件都水密，不通过自动降级重试。
4. **图集**：三区贴图（正面扩边 / 背面底色 / 侧壁色带）+ 法线贴图，1024²。
5. **导出**：单位化（最长边 = 1）、Y 轴向上、背面贴 z=0；`item_model.obj/.mtl`、`item_normal.png`、`item_model.glb`、`item_model_lod1.obj`、`item_model_lod2.obj`，6 张 `preview_*.png` + `preview_grid.png` + `report.json`（含 `scope` 范围自检、符合度与游戏 3D 要求检查）。

`legacy`（旧「通用剪影膨胀」）仍可用 `--mode legacy` 调出：分割前景 → 距离变换 SDF 鼓包 → marching cubes → 整图贴图。

## 目录

```
item3d_workbench/
├── pipeline/    segment.py  reconstruct.py  relief.py  eval_game.py  scope.py  render_item.py  main.py
│                batch_consistency.py  batch_crossdomain.py  batch_ui3d.py
├── server/      app.py          # 纯标准库 HTTP 服务，后台线程跑重建（POST /api/generate 可带 mode=relief|scene）
├── web/         index.html  app.js    # 无构建 React 风格 + three.js（importmap CDN）；左侧「重建模式」切换
├── .github/     workflows/ci.yml        # CI：browser-e2e（--require-browser）+ scene-e2e
├── tests/       test_scene_e2e.py       # scene 端到端用例（自起 server → HTTP 上传 → 校验产物/报告/zip）
│                test_relief_browser.py  # 浏览器端 relief 用例（模式切换 → 上传 → 预览/报告回归）
├── samples/     I01–I12 原创物品图标 + _contact_sheet.png
├── consistency/ 一致性测试产物（逐项 OBJ/贴图 + consistency.json + 对比拼图）
├── ui3d/        立体 UI 验证集：sources.json  inputs.json  images/  legacy/  relief/  REPORT.md  LOD_REPORT.md
├── models/      depth_anything_v2_small/  # 景物深度模型（fetch_depth_model.py 下载，不入库）
├── docs/        depth_scene_assessment.md # 「景物→3D」可行性评估
├── outputs/     每次重建按 job id 存产物
├── start.bat
└── README.md
```

## 三种重建模式

`python pipeline/main.py INPUT OUTPUT [--mode relief|legacy|scene] [--budget 5000]`

| | relief（默认） | legacy |
|---|---|---|
| 分割 | `segment_ui`：不假设前景占比，按分割质量择优；保留真孔；首选候选只剩碎边时用包围盒 GrabCut 补全 | `segment_foreground`：按前景占比最接近 0.3 择优；孔全部填平 |
| 形状 | 板件 + 圆弧倒角 + 亮度浮雕；背面平底 | 剪影鼓包（正面隆起、背面平底） |
| 网格 | SDF + marching cubes 高模 → 二次误差减面到预算 | marching cubes，res=128 |
| 贴图 | 三区图集（正面扩边 / 背面底色 / 侧壁色带）+ 法线贴图 | 整图直接当贴图，侧壁与正面共用 UV |
| 导出 | 单位化、Y 轴向上、背面贴 z=0；OBJ/MTL/GLB + LOD1/LOD2 | 像素坐标、Y 轴向下；OBJ/MTL |

relief 适合按钮、开关、进度条、徽章、面板、图标等 UI 板件；需要"鼓起来"的道具仍可用 legacy。
relief / scene 的产物布局相同（`item_model.obj/.mtl`、`item_texture.png`、6 张 `preview_*.png`、
`preview_grid.png`、`report.json`），另出 `item_normal.png`、`item_model.glb`、
`item_model_lod1.obj`、`item_model_lod2.obj`。

网页端：`POST /api/generate` 的表单字段 `mode` 取 `relief`（默认）或 `scene`（非法值 400）；`/api/job/<id>` 回传 `mode`。
端到端用例：
- `python tests/test_scene_e2e.py`（可加 `--image 你的景物图`）——HTTP 层：自起 server、上传、轮询、校验产物 / report / zip，并回归一次默认 relief 路径。
- `python tests/test_relief_browser.py`（`--headed` 可看界面）——浏览器层（Playwright）：默认 relief → 切 scene 再切回 relief → 选示例图上传 → 校验预览 / 深度图 UI 不出现 / report.json / 网络请求，任务后再切一次模式确认状态不串。
  缺 Playwright / chromium 时打印 `SKIP` 并退出 0（不挡 CI）；加 `--require-browser` 则视为失败、退出 2。

**scene（景物景深浮雕，2.5D）**：`--mode scene` 先用 Depth Anything V2 Small（ONNX，`pipeline/depth_est.py`）
估相对逆深度，再走与 relief 完全相同的尾段（`relief.reconstruct_scene` → `_finish_relief`）：
整幅矩形板 + 深度高度场 + 圆弧倒角。`scene_height_field` 把深度按图内 P2–P98 归一到 [0,1] 后映射为高度
（默认板厚 0.06、景深幅度 0.9×板厚、几何平滑 0.006×长边）。产物多一张 `item_depth.png`（深度预览）；
`report.json` 里 `conformity` 为 null（没有真值掩码，不算 IoU）、`checks` 与 relief 同一套。
需先 `python pipeline/fetch_depth_model.py` 下载模型（99 MB，Apache-2.0）。仍是单视角 2.5D，不是真正的 3D 场景。

## 立体 UI 验证集（ui3d/）

50 张单个立体 UI 元素（33 张 Dribbble 真实设计稿、10 张 3dicons、4 张 OpenGameArt、3 张本项目 AI 生成样本），
用同一套口径评估符合度与游戏 3D 模型要求。结论、验收清单与逐项数据见 `ui3d/REPORT.md`
（验收清单在第 3.1 节，D31/D32 两张已知失败项及原因在第 5.1 节；已知失败 / 域外样本登记在 `ui3d/known_failures.json`，`report.md` 备注列会标出；
LOD2 缺失率与面数预算见 `ui3d/LOD_REPORT.md`），
前后对比图 `ui3d/compare_legacy_vs_relief.png`。

```
python ui3d/fetch_sources.py                 # 按 sources.json 下载原图到 ui3d/raw/
python ui3d/prepare_inputs.py                # 裁出单个元素到 ui3d/images/
python pipeline/batch_ui3d.py --mode legacy --refresh-ref
python pipeline/batch_ui3d.py --mode relief
```

Dribbble 图片版权归各自作者，只用于本地验证，不要随产物再分发。

## 一致性测试结论（12 个物品 × 同一程序）

跑法：`python pipeline/batch_consistency.py`。详见 `consistency/consistency.json`。

**核心结论：输出差异几乎全部由「物品本身的形状复杂度」决定，而非「照片背景/拍摄条件」。**

12 张样本刻意覆盖 4 种背景（透明底/白底/深底/渐变 UI 底）。分割对这 4 种背景都稳定收敛（修复了渐变底导致 GrabCut 退化成整幅的 bug），同一种背景不会比另一种更容易出错。

重建质量按物品形状分层（正面剪影 IoU，越高越忠实）：

| 层级 | 物品 | IoU | 原因 |
|---|---|---|---|
| 极好 | 金币、卷轴 | 0.99+ | 近凸、无细结构 |
| 好 | 法书、水晶、弓、剑 | 0.64–0.88 | 形状较规整 |
| 一般 | 盾、药水、宝石 | 0.56–0.59 | 含内部细节 |
| 差 | 头盔、戒指 | 0.44–0.45 | 凹陷 / 含环孔 |
| 最差 | 钥匙 | 0.23 | 极细齿+细杆 |

**已知局限**（鼓包式 inflation 的固有特性，非 bug）：

- **拓扑孔洞会丢失**：戒指环、钥匙环的孔会被填实成体。真拓扑孔需体积感知/拓扑感知重建，超出本管线范围。
- **细薄部件易腐蚀**：钥匙细齿、剑刃在体素分辨率下有腐蚀（提高 `--res` 到 256 基本无改善，瓶颈是方法本身）。
- 重建是「正面鼓包 + 背面平底」的浮雕式体积，不是真实物体的完整背面——适合图标/浮雕类，不适合需要真实背面的物体。

以上是 `legacy` 模式的局限；默认的 `relief` 模式同样只重建正面，完整范围边界见上文「支持范围」与 `ui3d/REPORT.md` 第 5.3 节。

## CI

`.github/workflows/ci.yml`（GitHub Actions）：

- **browser-e2e**：装 `requirements.txt` + `playwright install --with-deps chromium` → `python tests/test_relief_browser.py --require-browser`
  —— CI 上缺 Playwright / chromium 直接失败（不 skip），截图作为 artifact 上传。
- **scene-e2e**：缓存 `models/depth_anything_v2_small`（未命中时 `python pipeline/fetch_depth_model.py` 下载 99 MB）→ `python tests/test_scene_e2e.py`。

本地直接跑 `python tests/test_relief_browser.py`（不带 `--require-browser`）时，缺浏览器打印 `SKIP` 并退出 0，不挡本地开发；
想在本地也强制校验，加 `--require-browser`。

## 部署（Docker）

```bash
docker build -t item3d-workbench .                                      # 含 pymeshlab 2025.7.post1（GPL-3.0）
docker build --build-arg WITH_PYMESHLAB=0 -t item3d-workbench:no-gpl .  # 闭源分发：不装 pymeshlab
docker run -p 8788:8788 -v "$PWD/models:/app/models" item3d-workbench
```

镜像内 `/api/health` 返回 `pymeshlab` / `pymeshlab_version` / `fast_simplification_version` / `depth_model`；
web 左下角显示 `pymeshlab 2025.7.post1`。许可与 GPL 合规（含 `WITH_PYMESHLAB=0` 的取舍）见 `docs/LICENSES.md`。
深度模型（99 MB）不打包，首次用 scene 模式前执行 `python pipeline/fetch_depth_model.py` 或挂载 `models/`。

运行期也可禁用 pymeshlab（镜像装了但不想用 GPL 组件时）：`docker run -e ITEM3D_NO_PYMESHLAB=1 ...`，
`/api/health` 会返回 `pymeshlab: false`、版本为 `null`，重建自动回退。

**容器监听地址**：镜像设 `ENV HOST=0.0.0.0`，`-p 8788:8788` 才能从宿主机访问 `/api/health` 与页面；
本机直接 `python server/app.py` 默认绑定 `127.0.0.1`（不对外暴露），需要时用 `HOST=0.0.0.0 PORT=8788`。

**容器运行库**：镜像通过 apt 安装 pymeshlab 导入所需的 Qt5/OpenGL/gnutls/krb5 系统库
（`libgl1 libglib2.0-0 libopengl0 libfontconfig1 libfreetype6 libxkbcommon0 libx11-6 libxcb1 libxcb-cursor0
libxext6 libxrender1 libsm6 libice6 libdbus-1-3 libcom-err2 libgmp10 libgpg-error0 libp11-kit0`）。
pymeshlab 的 manylinux wheel 自带 Qt5/meshlab 库，但在 slim 镜像上导入时仍需这些系统依赖；缺了会显示
`pymeshlab: false`，且 `/api/health` 的 `pymeshlab_error` 会给出缺失库名（例如 `libcom_err.so.2`）。

CI 的 `docker-image` job 会分别构建 `WITH_PYMESHLAB=1` / `=0` 两个变体、起容器跑
`tests/check_health.py http://127.0.0.1:8788/api/health <1|0>` 校验版本与回退（本地同样可手动跑）。

## 依赖

`pip install -r requirements.txt`（CI 与本地共用；opencv 用 headless 版即可，代码里没有 GUI 调用）。

Python 3 + `numpy / scipy / scikit-image / opencv-python / pillow`（重建）、`trimesh`（网格检查与 GLB 导出）、
`fast-simplification`（relief 模式减面；缺失时自动退化为直接建低分辨率网格）。
可选：`pymeshlab`（GPL-3.0，拓扑保持减面；装了优先用，缺失时自动回退 fast-simplification → 粗体素；
体积与许可评估见 `docs/pymeshlab_eval.md`）。
前端 three.js 走 CDN（importmap）。服务端本身**零 pip 依赖**（纯标准库）。

景物深度（scene 模式前置）：`onnxruntime` + `python pipeline/fetch_depth_model.py` 下载
Depth Anything V2 Small ONNX（fp32 99 MB / `--quantized` 27 MB，Apache-2.0，默认走 hf-mirror）到 `models/depth_anything_v2_small/`；
推理封装 `pipeline/depth_est.py`（`python pipeline/depth_est.py IMAGE` 可单张冒烟）。

## 与人物肖像管线的关系

| | portrait3d_workbench | item3d_workbench（本） |
|---|---|---|
| 对象 | 人脸/头像 | 任意物品/图标 |
| 重建依据 | MediaPipe 478 人脸关键点形变 | 剪影分割 + 距离场膨胀（无关键点） |
| 拓扑 | 固定（脸+发双网格） | 随物品形状变化 |
| 适用 | 人物头像 | 道具/图标/浮雕类 |