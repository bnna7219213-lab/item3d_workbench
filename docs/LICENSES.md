# 许可与 GPL 合规说明

本文件说明 `item3d_workbench` 部署镜像（`Dockerfile`）里各组件及其许可，重点是 **pymeshlab 的 GPL-3.0**。

## 1. 组件与许可

| 组件 | 用途 | 许可 |
|---|---|---|
| **pymeshlab 2025.7.post1** | LOD 拓扑保持减面（**部署镜像默认安装，锁定版本**） | **GPL-3.0**（copyleft） |
| fast-simplification | LOD 减面回退（默认 base 依赖） | MIT |
| trimesh | 网格检查 / GLB 导出 | MIT |
| numpy / scipy / scikit-image | 数值与图像处理 | BSD-3-Clause |
| opencv-python-headless | 分割 / 图集 | Apache-2.0 |
| pillow | 图像读写 | HPND（Pillow License） |
| onnxruntime | scene 模式深度推理 | MIT |
| playwright | 浏览器端用例（仅测试） | Apache-2.0 |
| three.js（CDN） | web 预览 | MIT |
| Depth Anything V2 Small 权重 | scene 模式深度估计（运行期下载，不进镜像） | Apache-2.0（仅 Small 可商用） |
| 验证集图片（ui3d/raw、ui3d/images） | 本地验证 | 归原作者（Dribbble 等），**不随仓库/镜像分发** |

> 以上以各项目仓库的 LICENSE 为准；升级依赖时请重新核对。

## 2. pymeshlab 的 GPL-3.0 意味着什么

- 部署镜像**默认包含 pymeshlab**（`requirements-deploy.txt` 锁定 `pymeshlab==2025.7.post1`），
  因此该镜像整体受 GPL-3.0 约束：对外分发镜像时，需要按 GPL-3.0 提供对应源码（含 pymeshlab 的修改，若有）
  与许可声明，不能只分发二进制。
- 如果产品需要**闭源分发**，用不含 pymeshlab 的镜像：

  ```bash
  docker build --build-arg WITH_PYMESHLAB=0 -t item3d-workbench:no-gpl .
  ```

  运行时会自动回退：**fast-simplification QEM → 粗体素重建**（质量略低，功能不受影响；
  50 张验证集 LOD2 IoU 中位 0.992、最低 0.856）。
- 也可以只在**离线资产生产**时使用 pymeshlab（不随产品/镜像分发），交付产物只保留 OBJ/GLB/贴图。
- 镜像里装了 pymeshlab 但运行期不想用：`docker run -e ITEM3D_NO_PYMESHLAB=1 ...`，
  `relief.has_pm()` 返回 False，`/api/health` 显示 `pymeshlab: false`、`pymeshlab_version: null`，重建走回退链。
- CI 的 `docker-image` job 会构建 `WITH_PYMESHLAB=1` 与 `=0` 两个变体，并用 `tests/check_health.py`
  校验 `/api/health` 的 `pymeshlab` 与版本号是否与构建参数一致。

## 3. 如何确认镜像里装的是哪个版本

`GET /api/health` 会返回：

```json
{
  "ok": true,
  "pymeshlab": true,
  "pymeshlab_version": "2025.7.post1",
  "fast_simplification": true,
  "fast_simplification_version": "0.2.0",
  "depth_model": true
}
```

- `pymeshlab: false` 且 `pymeshlab_version: null` 表示该镜像没装 pymeshlab（`WITH_PYMESHLAB=0` 或安装失败），
  重建会自动走回退链。
- web 控制台左下角也会显示 `pymeshlab 2025.7.post1 · 深度模型 就绪` 这类状态。

## 4. 其它注意事项

- **验证集图片**：`ui3d/raw/`、`ui3d/images/` 是 Dribbble / 3dicons / OpenGameArt 的图，版权归原作者，
  只用于本地验证，已在 `.gitignore` / `.dockerignore` 里排除，不要随镜像或产物再分发。
- **深度模型**：`models/depth_anything_v2_small/` 不随镜像打包（99 MB），首次运行 scene 模式前执行
  `python pipeline/fetch_depth_model.py`，或挂载宿主机目录 `-v "$PWD/models:/app/models"`。
- 若镜像构建时使用国内镜像源，用 `--build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple`。
- **容器系统运行库**：镜像通过 apt 安装 pymeshlab 导入所需的 Qt5/OpenGL/gnutls/krb5 系统库
  （`libgl1 libglib2.0-0 libopengl0 libfontconfig1 libfreetype6 libxkbcommon0 libx11-6 libxcb1 libxcb-cursor0
  libxext6 libxrender1 libsm6 libice6 libdbus-1-3 libcom-err2 libgmp10 libgpg-error0 libp11-kit0`）。
  这些是发行版包（各自许可，多为 MIT/BSD/LGPL 等），随镜像分发，但**不是本项目源码**，也不改变
  pymeshlab 的 GPL-3.0 结论；pymeshlab 的 manylinux wheel 自带 Qt5/meshlab 库，这些仅是 slim 镜像上
  导入时仍需的系统依赖，缺了 `/api/health` 会显示 `pymeshlab: false` 并在 `pymeshlab_error` 给出缺失库名。
- **容器监听地址**：镜像设 `HOST=0.0.0.0`，`-p 8788:8788` 才能从宿主机访问；本机直跑默认 `127.0.0.1`。
