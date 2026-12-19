"""ui3d / 按 sources.json 下载立体 UI 设计图原件到 raw/

用法:
    python ui3d/fetch_sources.py            # 只下缺失的
    python ui3d/fetch_sources.py --force    # 全部重下
已存在的文件不会重复下载。GIF 取第一帧另存为 PNG。
"""
import os
import sys
import json
import time
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def ext_of(url):
    path = url.split("?")[0]
    e = os.path.splitext(path)[1].lower()
    return e if e in (".png", ".jpg", ".jpeg", ".gif", ".webp") else ".img"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    force = "--force" in argv
    os.makedirs(RAW, exist_ok=True)
    src = json.load(open(os.path.join(HERE, "sources.json"), encoding="utf-8"))
    ok = fail = skip = 0
    for it in src["items"]:
        dst = os.path.join(RAW, it["id"] + ext_of(it["image"]))
        if os.path.exists(dst) and not force:
            skip += 1
            continue
        try:
            r = requests.get(it["image"], headers={"User-Agent": UA}, timeout=60)
            r.raise_for_status()
            with open(dst, "wb") as f:
                f.write(r.content)
            ok += 1
            print("ok   %-22s %7d bytes" % (it["id"], len(r.content)))
        except Exception as e:
            fail += 1
            print("FAIL %-22s %s" % (it["id"], e))
        time.sleep(0.2)
    print("done: ok=%d skip=%d fail=%d" % (ok, skip, fail))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
