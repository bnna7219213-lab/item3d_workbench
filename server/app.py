"""item3d_workbench 后台服务

纯 Python 标准库（无 pip 依赖）。职责：
  - 提供静态前端 / 与 samples/
  - POST /api/generate  上传图片 -> 后台线程跑重建管线 -> 返回 job id
  - GET  /api/job/<id>  轮询任务状态
  - GET  /artifacts/<id>/<file>  产物（OBJ/MTL/贴图/预览）
  - GET  /api/download/<id>      打包 zip 下载
  - GET  /api/health
重建在守护线程执行，主线程只做 HTTP。
"""
import os
import sys
import io
import json
import time
import uuid
import zipfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPELINE = os.path.join(ROOT, "pipeline")
sys.path.insert(0, PIPELINE)

OUTPUT_DIR = os.path.join(ROOT, "outputs")
SAMPLES_DIR = os.path.join(ROOT, "samples")
WEB_DIR = os.path.join(ROOT, "web")
os.makedirs(OUTPUT_DIR, exist_ok=True)

import main as PIPELINE_MAIN  # noqa: E402

MIME = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
    ".obj": "text/plain; charset=utf-8", ".mtl": "text/plain; charset=utf-8",
    ".json": "application/json; charset=utf-8", ".zip": "application/zip",
}
JOBS = {}          # id -> {"status","progress","stage","error","out_dir","input"}
LOCK = threading.Lock()


def _run_job(job_id, img_path, mode="relief"):
    out_dir = os.path.join(OUTPUT_DIR, job_id)
    with LOCK:
        JOBS[job_id].update(stage="reconstruct", progress=20)
    try:
        rc = PIPELINE_MAIN.main([img_path, out_dir, "--mode", mode])
        if rc != 0:
            with LOCK:
                JOBS[job_id].update(status="error", error="重建失败(返回码 %d)" % rc,
                                    progress=100)
            return
        with LOCK:
            JOBS[job_id].update(status="done", stage="done", progress=100,
                                out_dir=out_dir)
    except Exception as e:
        with LOCK:
            JOBS[job_id].update(status="error", error=str(e), progress=100)


def _pkg_version(name):
    """已安装包的版本号；没装返回 None。"""
    try:
        from importlib import metadata
        return metadata.version(name)
    except Exception:  # noqa: BLE001
        return None


def _capabilities():
    """运行环境能力：可选依赖是否可用 + 版本号（web 控制台据此显示 pymeshlab 是否生效）。"""
    caps = {"pymeshlab": False, "pymeshlab_version": None, "pymeshlab_error": None,
            "fast_simplification": False,
            "fast_simplification_version": _pkg_version("fast-simplification"),
            "depth_model": False}
    try:
        import relief
        caps["pymeshlab"] = bool(relief.has_pm())
        caps["pymeshlab_version"] = _pkg_version("pymeshlab") if caps["pymeshlab"] else None
        if not caps["pymeshlab"]:
            caps["pymeshlab_error"] = relief.pm_error()
        caps["fast_simplification"] = bool(relief.has_qem())
    except Exception:  # noqa: BLE001
        pass
    try:
        import depth_est
        caps["depth_model"] = bool(depth_est.is_available())
    except Exception:  # noqa: BLE001
        pass
    return caps


def _scope_payload(out_dir):
    """读 report.json 里的输入范围自检（scope），没有就返回空字段。"""
    try:
        with open(os.path.join(out_dir, "report.json"), encoding="utf-8") as f:
            sc = json.load(f).get("scope") or {}
    except Exception:
        return {}
    return {"warnings": list(sc.get("reasons", [])), "hints": list(sc.get("hints", []))}


def _save_upload(body: bytes, job_id: str, filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower() or ".png"
    p = os.path.join(OUTPUT_DIR, job_id, "input" + ext)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(body)
    return p


def _parse_multipart(body: bytes, ctype: str):
    """极简 multipart 解析：返回 (filename, file_bytes, fields)。

    fields 是除文件外的文本字段（如 mode=relief|scene）。
    """
    boundary = ctype.split("boundary=")[1].strip().encode()
    if boundary.startswith(b'"') and boundary.endswith(b'"'):
        boundary = boundary[1:-1]
    parts = body.split(b"--" + boundary)
    fn, data, fields = None, None, {}
    for part in parts:
        head, sep, body_part = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        body_part = body_part.rsplit(b"\r\n", 1)[0]
        if b"filename=" in head:
            fn = head.split(b"filename=")[1].split(b"\r\n")[0].strip(b'"').decode("utf-8", "ignore") or "upload.png"
            data = body_part
        elif b'name="' in head:
            nm = head.split(b'name="')[1].split(b'"')[0].decode("utf-8", "ignore")
            fields[nm] = body_part.decode("utf-8", "ignore").strip()
    return fn, data, fields


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body: bytes, ctype: str, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path):
        if not os.path.isfile(path):
            self._send(404, b"not found", "text/plain")
            return
        ext = os.path.splitext(path)[1].lower()
        with open(path, "rb") as f:
            self._send(200, f.read(), MIME.get(ext, "application/octet-stream"))

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain",
                   {"Access-Control-Allow-Methods": "GET,POST,OPTIONS",
                    "Access-Control-Allow-Headers": "*"})

    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        if p == "/api/health":
            payload = {"ok": True}
            payload.update(_capabilities())
            return self._send(200, json.dumps(payload).encode(), MIME[".json"])
        if p.startswith("/api/job/"):
            jid = p.split("/")[-1]
            with LOCK:
                info = JOBS.get(jid)
            if not info:
                return self._send(404, b"no such job", MIME[".json"])
            payload = {k: info[k] for k in ("status", "progress", "stage", "error")}
            payload["mode"] = info.get("mode", "relief")
            arts = []
            if info.get("status") == "done":
                od = info["out_dir"]
                arts = sorted(os.listdir(od)) if os.path.isdir(od) else []
            payload["artifacts"] = arts
            if info.get("status") == "done" and info.get("out_dir"):
                payload.update(_scope_payload(info["out_dir"]))
            return self._send(200, json.dumps(payload).encode(), MIME[".json"])
        if p.startswith("/api/download/"):
            jid = p.split("/")[-1]
            with LOCK:
                info = JOBS.get(jid)
            if not info or info.get("status") != "done":
                return self._send(404, b"not ready", "text/plain")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for fn in sorted(os.listdir(info["out_dir"])):
                    z.write(os.path.join(info["out_dir"], fn), fn)
            return self._send(200, buf.getvalue(), MIME[".zip"],
                              {"Content-Disposition":
                               f'attachment; filename="item3d_{jid}.zip"'})
        if p.startswith("/artifacts/"):
            rel = p[len("/artifacts/"):]
            jid = rel.split("/")[0]
            fn = os.path.basename(rel[len(jid) + 1:])
            return self._file(os.path.join(OUTPUT_DIR, jid, fn))
        if p.startswith("/samples/"):
            return self._file(os.path.join(SAMPLES_DIR, os.path.basename(p)))
        if p == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if p == "/":
            return self._file(os.path.join(WEB_DIR, "index.html"))
        if p == "/app.js":
            return self._file(os.path.join(WEB_DIR, "app.js"))
        return self._send(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        if u.path != "/api/generate":
            return self._send(404, b"not found", "text/plain")
        ctype = self.headers.get("Content-Type", "")
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        fn, data, fields = _parse_multipart(body, ctype)
        if fn is None:
            return self._send(400, b"bad upload", "text/plain")
        mode = (fields.get("mode") or "relief").strip().lower()
        if mode not in ("relief", "scene"):
            return self._send(400, json.dumps({"error": "unknown mode: %s" % mode}).encode(), MIME[".json"])
        jid = uuid.uuid4().hex[:12]
        img_path = _save_upload(data, jid, fn)
        with LOCK:
            JOBS[jid] = {"status": "running", "progress": 5,
                         "stage": "segment" if mode == "relief" else "depth",
                         "error": None, "out_dir": None, "input": fn, "mode": mode}
        err = None
        if mode == "scene":
            import depth_est
            if not depth_est.is_available():
                err = "scene 模式需要深度模型：先运行 python pipeline/fetch_depth_model.py"
        if err:
            with LOCK:
                JOBS[jid].update(status="error", error=err, progress=100, stage="error")
        else:
            threading.Thread(target=_run_job, args=(jid, img_path, mode), daemon=True).start()
        return self._send(200, json.dumps({"job": jid, "mode": mode}).encode(), MIME[".json"])


def main():
    # 默认只监听本机回环；容器内由镜像设 HOST=0.0.0.0 使 -p 端口映射可到达
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8788"))
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"[item3d_workbench] http://{host}:{port}")
    print(f"[outputs] {OUTPUT_DIR}")
    srv.serve_forever()


if __name__ == "__main__":
    main()