"""scene 模式端到端用例：真起 server/app.py → HTTP 上传(mode=scene) → 轮询 → 校验产物。

用法:
    python tests/test_scene_e2e.py                 # 用合成景物图（518×518）跑一遍
    python tests/test_scene_e2e.py --image x.jpg   # 换成你自己的景物图
    python tests/test_scene_e2e.py --port 8799
退出码 0 = 通过。跑完会删掉本次测试在 outputs/ 里产生的 job 目录。
"""
import os
import sys
import io
import json
import time
import socket
import shutil
import zipfile
import argparse
import tempfile
import subprocess
import urllib.request
import urllib.error

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def make_synthetic_scene(path, H=518, W=518):
    """合成一张有前后层次的景物图：天空(远) + 山/房子(中) + 草地(近)。返回 true=近的下半部。"""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    t = yy / H
    img = np.stack([120 - 60 * t, 170 - 60 * t, 235 - 30 * t], -1).astype(np.float32)
    g = yy > 0.62 * H
    img[g] = [70, 110, 60]
    img[g] += np.random.default_rng(0).normal(0, 12, img[g].shape).astype(np.float32)
    hill = yy - (0.62 * H - 40 * np.sin(xx / 70.0) - 20 * np.sin(xx / 23.0))
    img[(hill > 0) & ~g] = [95, 100, 120]
    img[np.sqrt((xx - 0.78 * W) ** 2 + (yy - 0.18 * H) ** 2) < 32] = [255, 235, 160]
    for x0, w, h in [(80, 50, 70), (150, 40, 50), (330, 60, 80)]:
        img[int(0.62 * H) - h:int(0.62 * H), x0:x0 + w] = [150, 120, 110]
        img[int(0.62 * H) - h - 18:int(0.62 * H) - h, x0:x0 + w] = [110, 60, 50]
    Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).save(path)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def http(url, data=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(), dict(r.headers)


def multipart(image_path, mode=None):
    boundary = "----item3dE2E"
    data = open(image_path, "rb").read()
    parts = []
    if mode is not None:
        parts.append(('--%s\r\nContent-Disposition: form-data; name="mode"\r\n\r\n%s\r\n'
                      % (boundary, mode)).encode())
    parts.append(('--%s\r\nContent-Disposition: form-data; name="image"; filename="%s"\r\n'
                  'Content-Type: image/png\r\n\r\n' % (boundary, os.path.basename(image_path))).encode()
                 + data + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


def wait_job(base, jid, timeout=240):
    t0 = time.time()
    s = None
    while time.time() - t0 < timeout:
        _, body, _ = http(base + "/api/job/" + jid, timeout=15)
        s = json.loads(body)
        if s.get("status") in ("done", "error"):
            return s
        time.sleep(0.4)
    return s


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=None, help="用自己的景物图（默认合成 518×518）")
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args(argv)

    tmp = tempfile.mkdtemp(prefix="scene_e2e_")
    img = args.image
    if not img:
        img = os.path.join(tmp, "scene_518.png")
        make_synthetic_scene(img)
    port = args.port or free_port()
    base = "http://127.0.0.1:%d" % port
    env = dict(os.environ, PORT=str(port))
    proc = subprocess.Popen([sys.executable, "-u", os.path.join(ROOT, "server", "app.py")],
                            cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    job_dirs = []
    fails = []

    def check(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    try:
        # 0) 起服务
        up = False
        for _ in range(60):
            try:
                st, body, _ = http(base + "/api/health", timeout=3)
                up = (st == 200 and json.loads(body).get("ok"))
                if up:
                    break
            except Exception:
                time.sleep(0.3)
        if not up:
            print(proc.stdout.read() if proc.stdout else "server did not start")
            return 2
        print("[1] server up on %s" % base)

        # 1) 页面入口：模式控件 + app.js 带 mode 字段
        _, html, _ = http(base + "/")
        html = html.decode("utf-8", "ignore")
        check('id="modes"' in html and 'data-m="scene"' in html and 'data-m="relief"' in html,
              "index.html 有重建模式控件（relief / scene）")
        check('id="dlDepth"' in html and 'id="depthBox"' in html, "index.html 有深度图下载按钮 + 缩略图容器")
        _, js, _ = http(base + "/app.js")
        js = js.decode("utf-8", "ignore")
        check("fd.append('mode'" in js and "item_depth.png" in js, "app.js 上传带 mode 字段、处理 item_depth.png")

        # 2) 非法 mode → 400
        body, ctype = multipart(img, mode="bogus")
        try:
            http(base + "/api/generate", data=body, headers={"Content-Type": ctype})
            check(False, "非法 mode 应返回 400")
        except urllib.error.HTTPError as e:
            check(e.code == 400, "非法 mode 返回 400 (%s)" % e.read().decode("utf-8", "ignore")[:80])

        # 3) scene 上传 → 轮询到 done
        body, ctype = multipart(img, mode="scene")
        _, resp, _ = http(base + "/api/generate", data=body, headers={"Content-Type": ctype})
        jid = json.loads(resp)["job"]
        job_dirs.append(os.path.join(ROOT, "outputs", jid))
        t0 = time.time()
        s = wait_job(base, jid)
        print("[2] scene job %s -> %s (%.1fs)" % (jid, s.get("status"), time.time() - t0))
        check(s.get("status") == "done", "scene job 完成（status=done, error=%r）" % s.get("error"))
        check(s.get("mode") == "scene", "job payload 的 mode == scene")
        arts = s.get("artifacts", [])
        need = ["item_model.obj", "item_model.mtl", "item_texture.png", "item_normal.png",
                "item_depth.png", "item_model.glb", "preview_front.png", "preview_grid.png",
                "report.json", "item_model_lod1.obj"]
        check(all(n in arts for n in need), "产物齐全（含 item_depth.png / glb / lod1）: 缺 %s"
              % [n for n in need if n not in arts])
        check(s.get("warnings") == [] and s.get("hints") == [], "scene 完成后 scope 无告警（warnings=[]）")

        # 4) report.json
        _, rb, _ = http(base + "/artifacts/%s/report.json" % jid)
        rep = json.loads(rb)
        check(rep.get("mode") == "scene", "report.mode == scene")
        check(rep.get("conformity") is None, "report.conformity is None（无真值掩码）")
        summ = rep.get("summary", {})
        check(summ.get("usable") is True and summ.get("failed") == [], "summary.usable=True, failed=[]")
        ck = rep.get("checks", {})
        check(all(ck.get(k) is True for k in ("watertight", "winding", "no_degenerate", "tri_budget",
                                               "uv_valid", "uv_no_degenerate", "uv_no_overlap",
                                               "tex_pot", "normalized", "export_valid")),
              "10 项强制 checks 全 True")
        check(rep.get("params", {}).get("mode") == "scene" and "depth_lo" in rep.get("params", {}),
              "params 记了 scene 深度参数")

        # 5) 产物内容：OBJ 非空、深度图是 PNG
        _, ob, _ = http(base + "/artifacts/%s/item_model.obj" % jid)
        check(b"\nv " in ob and b"\nf " in ob, "item_model.obj 有 v/f 行（%d bytes）" % len(ob))
        _, db, _ = http(base + "/artifacts/%s/item_depth.png" % jid)
        check(db[:8] == b"\x89PNG\r\n\x1a\n", "item_depth.png 是合法 PNG（%d bytes）" % len(db))
        _, pb, _ = http(base + "/artifacts/%s/preview_front.png" % jid)
        check(pb[:8] == b"\x89PNG\r\n\x1a\n", "preview_front.png 可取")

        # 6) zip 下载包含深度图
        _, zb, _ = http(base + "/api/download/%s" % jid)
        znames = zipfile.ZipFile(io.BytesIO(zb)).namelist()
        check("item_depth.png" in znames and "item_model.obj" in znames, "zip 下载包含 item_depth.png（%d 个文件）" % len(znames))

        # 7) 默认模式回归：不带 mode → relief，不应有 item_depth.png
        coin = os.path.join(ROOT, "samples", "I05_coin.png")
        body, ctype = multipart(coin, mode=None)
        _, resp, _ = http(base + "/api/generate", data=body, headers={"Content-Type": ctype})
        jid2 = json.loads(resp)["job"]
        job_dirs.append(os.path.join(ROOT, "outputs", jid2))
        s2 = wait_job(base, jid2)
        print("[3] default(relief) job %s -> %s" % (jid2, s2.get("status")))
        check(s2.get("status") == "done" and s2.get("mode") == "relief", "不带 mode 默认走 relief")
        check("item_depth.png" not in s2.get("artifacts", []) and "item_model.obj" in s2.get("artifacts", []),
              "relief 产物不含 item_depth.png")

    finally:
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
        for d in job_dirs:
            shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(tmp, ignore_errors=True)

    if fails:
        print("\nFAILED: %d 项未通过" % len(fails))
        for f in fails:
            print("  -", f)
        return 1
    print("\nPASS: scene 端到端用例通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
