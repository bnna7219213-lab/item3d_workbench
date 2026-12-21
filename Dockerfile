# item3d_workbench 部署镜像（Python 3.12 + 可选 pymeshlab）
#
# 构建（含 pymeshlab 2025.7.post1，GPL-3.0）：
#   docker build -t item3d-workbench .
# 构建（不含 pymeshlab；闭源分发用，运行时会回退 fast-simplification → 粗体素）：
#   docker build --build-arg WITH_PYMESHLAB=0 -t item3d-workbench .
# 国内加速：
#   docker build --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple -t item3d-workbench .
#
# 运行：
#   docker run -p 8788:8788 -v "$PWD/models:/app/models" item3d-workbench
#   首次需要深度模型（scene 模式）时：docker exec <id> python pipeline/fetch_depth_model.py
#
# 许可：含 pymeshlab 的镜像受 GPL-3.0 约束，详见 docs/LICENSES.md。

FROM python:3.12-slim

ARG WITH_PYMESHLAB=1
ARG PIP_INDEX_URL=https://pypi.org/simple

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8788 \
    HF_ENDPOINT=https://hf-mirror.com

WORKDIR /app

# pymeshlab 的 manylinux wheel 自带 Qt5/meshlab 库，但系统仍需这些 Qt5/gnutls/krb5 运行库（headless 导入也会加载）
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgl1 libglib2.0-0 libopengl0 libfontconfig1 libfreetype6 \
        libxkbcommon0 libx11-6 libxcb1 libxcb-cursor0 libxext6 libxrender1 libsm6 libice6 \
        libdbus-1-3 libcom-err2 libgmp10 libgpg-error0 libp11-kit0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-deploy.txt ./
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements.txt \
 && if [ "$WITH_PYMESHLAB" = "1" ]; then \
        pip install --no-cache-dir --index-url "$PIP_INDEX_URL" -r requirements-deploy.txt; \
    fi

COPY . .

EXPOSE 8788
CMD ["python", "-u", "server/app.py"]
