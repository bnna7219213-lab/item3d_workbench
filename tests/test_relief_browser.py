"""浏览器端 relief 上传端到端用例：覆盖「模式切换 → relief 上传 → 预览/产物」回归路径。

流程：自起 server/app.py → Playwright 打开页面 → 默认 relief → 切 scene 再切回 relief（入口切换回归）
     → 选示例图 samples/I05_coin.png 上传 → 等「完成」→ 校验预览 / 无深度图 UI / report.json / 网络请求
     → 再切一次模式确认状态不串 → 截图 → 清理。

用法:
    python tests/test_relief_browser.py                 # 默认用 samples/I05_coin.png
    python tests/test_relief_browser.py --image x.png   # 换图
    python tests/test_relief_browser.py --headed        # 有头模式（调试用）
    python tests/test_relief_browser.py --require-browser   # 没浏览器时算失败（默认 skip）
退出码 0 = 通过或跳过（缺 Playwright/chromium 时打印 SKIP 并退出 0）；
       1 = 有用例断言失败；2 = 服务起不来 / --require-browser 下缺浏览器。
"""
import os
import sys
import json
import time
import glob
import argparse
import tempfile
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_scene_e2e import free_port, http, wait_job   # noqa: E402  复用 server 端小工具


def find_chromium():
    """playwright 默认浏览器版本对不上时，在常见安装目录里找 chromium-*/chrome.exe。

    设了 PLAYWRIGHT_BROWSERS_PATH 就只认它（便于测试"没有浏览器"的 skip 分支）。
    """
    roots = []
    env = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env:
        roots.append(env)
    else:
        roots += [os.path.join(os.path.expanduser("~"), ".box-agent", "browsers"),
                  os.path.join(os.path.expanduser("~"), "AppData", "Local", "ms-playwright"),
                  os.path.join(os.path.expanduser("~"), ".cache", "ms-playwright")]
    patterns = ("chromium-*/chrome-win64/chrome.exe",
                "chromium-*/chrome-linux/chrome",
                "chromium-*/chrome-linux64/chrome",
                "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium")
    exes = []
    for r in roots:
        if os.path.isdir(r):
            for pat in patterns:
                exes += glob.glob(os.path.join(r, pat))
    return sorted(exes)[-1] if exes else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(ROOT, "samples", "I05_coin.png"))
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--require-browser", action="store_true",
                    help="缺 Playwright/chromium 时报错退出 2（默认跳过并退出 0）")
    args = ap.parse_args(argv)

    def skip(why, detail=""):
        msg = "SKIP: 浏览器端 relief 用例未执行 —— %s" % why
        if detail:
            msg += "（%s）" % str(detail)[:200].replace(chr(10), " ")
        print(msg)
        if args.require_browser:
            print("--require-browser 已指定：视为失败")
            return 2
        return 0

    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:                       # noqa: BLE001
        return skip("没有安装 playwright", e)

    port = args.port or free_port()
    base = "http://127.0.0.1:%d" % port
    env = dict(os.environ, PORT=str(port))
    proc = subprocess.Popen([sys.executable, "-u", os.path.join(ROOT, "server", "app.py")],
                            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    fails, job_dirs = [], []

    def check(cond, msg):
        print(("  ok   " if cond else "  FAIL ") + msg)
        if not cond:
            fails.append(msg)

    try:
        up = False
        for _ in range(60):
            try:
                if http(base + "/api/health", timeout=3)[0] == 200:
                    up = True
                    break
            except Exception:
                time.sleep(0.3)
        if not up:
            print("server did not start"); return 2
        print("[1] server up on %s" % base)

        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=not args.headed)
            except Exception as e0:              # noqa: BLE001  默认版本对不上
                exe = find_chromium()
                if not exe:
                    return skip("找不到 chromium 可执行文件（可跑 playwright install chromium）", e0)
                try:
                    browser = p.chromium.launch(headless=not args.headed, executable_path=exe)
                except Exception as e1:          # noqa: BLE001
                    return skip("chromium 启动失败", e1)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            console_errors, responses = [], []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("response", lambda r: responses.append((r.url, r.status)))
            page.goto(base + "/", wait_until="load")

            def hint():
                return page.inner_text("#modehint")

            def on_mode():
                return page.eval_on_selector_all(
                    "#modes button", "els => els.filter(e => e.classList.contains('on')).map(e => e.dataset.m)")

            # 1) 默认状态
            check("浮雕板件" in hint() and on_mode() == ["relief"], "默认 mode=relief（提示文案 + 按钮高亮）")

            # 2) 入口切换：relief → scene → relief
            page.click('#modes button[data-m="scene"]')
            check("景物景深" in hint() and on_mode() == ["scene"], "切到 scene：提示文案与高亮跟随")
            page.click('#modes button[data-m="relief"]')
            check("浮雕板件" in hint() and on_mode() == ["relief"], "切回 relief：提示文案与高亮恢复")

            # 3) relief 上传（点拖拽区触发文件选择，走真实用户路径）
            with page.expect_file_chooser() as fc:
                page.click("#drop")
            fc.value.set_files(args.image)
            page.wait_for_function(
                "() => /完成|失败/.test(document.getElementById('status').textContent)", timeout=180000)
            page.wait_for_timeout(2500)          # 等 OBJ / 贴图 / 法线贴图加载
            status = page.inner_text("#status")
            print("[2] status = %s" % status)
            check("完成" in status, "relief 任务完成（%s）" % status)

            # 4) 预览：画布在、空态消失；scene 专属 UI 不出现
            check(page.eval_on_selector("#view canvas", "e => !!e"), "three.js 画布存在")
            check(page.eval_on_selector("#empty", "e => getComputedStyle(e).display") == "none", "空态提示已隐藏")
            check(page.eval_on_selector("#depthBox", "e => getComputedStyle(e).display") == "none",
                  "relief 完成后不显示深度图缩略图")
            check(page.eval_on_selector("#dlDepth", "e => getComputedStyle(e).display") == "none",
                  "relief 完成后不显示「下载 深度图」")
            check(page.eval_on_selector("#dlObj", "e => getComputedStyle(e).display") != "none",
                  "下载按钮已出现（dlObj）")
            # 运行环境 + LOD 信息（web 控制台能看到 pymeshlab 是否生效）
            caps_txt = page.inner_text("#caps")
            check("pymeshlab" in caps_txt, "运行环境行显示 pymeshlab 状态（%s）" % caps_txt)
            h0 = json.loads(http(base + "/api/health")[1])
            if h0.get("pymeshlab"):
                check(bool(h0.get("pymeshlab_version")) and h0["pymeshlab_version"] in caps_txt,
                      "/api/health 返回 pymeshlab 版本并在界面显示（%s）" % h0.get("pymeshlab_version"))
            page.wait_for_function(
                "() => /LOD/.test(document.getElementById('meta').textContent)", timeout=20000)
            meta = page.inner_text("#meta")
            check("LOD" in meta and any(k in meta for k in ("pymeshlab", "fast-simplification", "qem")),
                  "LOD 信息显示面数与减面器（%s）" % meta)

            # 5) 网络：模型 / 贴图 / 法线贴图都 200，且不请求 item_depth.png
            urls = [(u, s) for u, s in responses]
            obj_ok = any("/item_model.obj" in u and s == 200 for u, s in urls)
            tex_ok = any("/item_texture.png" in u and s == 200 for u, s in urls)
            nrm_ok = any("/item_normal.png" in u and s == 200 for u, s in urls)
            depth_req = any("/item_depth.png" in u for u, _ in urls)
            check(obj_ok, "item_model.obj 加载 200")
            check(tex_ok, "item_texture.png 加载 200")
            check(nrm_ok, "item_normal.png 加载 200（法线贴图）")
            check(not depth_req, "没有请求 item_depth.png（relief 产物不含深度图）")

            # 6) report.json 核对（从网络里抓 job id）
            jid = None
            for u, _s in urls:
                if "/artifacts/" in u and "/item_model.obj" in u:
                    jid = u.split("/artifacts/")[1].split("/")[0]
                    break
            check(jid is not None, "从请求里拿到 job id（%s）" % jid)
            if jid:
                job_dirs.append(os.path.join(ROOT, "outputs", jid))
                _, rb, _ = http(base + "/artifacts/%s/report.json" % jid)
                rep = json.loads(rb)
                check(rep.get("mode") == "relief", "report.mode == relief")
                conf = rep.get("conformity") or {}
                check(conf.get("iou", 0) > 0.9, "report.conformity.iou=%.4f（>0.9）" % conf.get("iou", 0))
                check(rep.get("summary", {}).get("usable") is True, "summary.usable=True")
                check("item_depth.png" not in (rep.get("artifacts") or []), "report.artifacts 不含 item_depth.png")
                js = json.loads(http(base + "/api/job/" + jid)[1])
                check(js.get("mode") == "relief" and js.get("status") == "done", "job payload: mode=relief / status=done")
                caps = json.loads(http(base + "/api/health")[1])
                src = (rep.get("extra") or {}).get("lod_src") or []
                if caps.get("pymeshlab"):
                    check("pymeshlab" in src, "server 进程确实调用了 pymeshlab（lod_src=%s）" % src)
                else:
                    check(bool(src), "未装 pymeshlab 时走了回退（lod_src=%s）" % src)

            # 7) 任务完成后再切一次模式：状态不串（深度图仍隐藏）
            page.click('#modes button[data-m="scene"]')
            check("景物景深" in hint() and on_mode() == ["scene"], "任务后切 scene：入口状态正常")
            page.click('#modes button[data-m="relief"]')
            check(page.eval_on_selector("#depthBox", "e => getComputedStyle(e).display") == "none",
                  "切回 relief 后深度图仍隐藏（没有被上一次任务串到）")

            check(not console_errors, "浏览器控制台无 error（%d）%s" % (len(console_errors), console_errors[:3]))
            out = os.path.join(ROOT, "tests", "relief_e2e_browser.png")
            page.screenshot(path=out)
            print("[3] screenshot -> %s" % out)
            browser.close()

    finally:
        try:
            proc.terminate(); proc.wait(timeout=10)
        except Exception:
            proc.kill()
        for d in job_dirs:
            import shutil
            shutil.rmtree(d, ignore_errors=True)

    if fails:
        print("\nFAILED: %d 项未通过" % len(fails))
        for f in fails:
            print("  -", f)
        return 1
    print("\nPASS: 浏览器端 relief 端到端用例通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
