"""校验 /api/health 的 pymeshlab 能力与版本号（CI 镜像 job 用，也可本地手动跑）。

用法:
    python tests/check_health.py [URL] [1|0]
        URL  默认 http://127.0.0.1:8788/api/health
        1    期望装了 pymeshlab（pymeshlab=True 且 pymeshlab_version 非空）
        0    期望没装 / 被 ITEM3D_NO_PYMESHLAB 禁用（pymeshlab=False 且 version 为空）
退出码 0 = 通过。
"""
import json
import sys
import urllib.request


def main(argv):
    url = argv[1] if len(argv) > 1 else "http://127.0.0.1:8788/api/health"
    want = (argv[2] if len(argv) > 2 else "1").strip() == "1"
    with urllib.request.urlopen(url, timeout=10) as r:
        h = json.load(r)
    problems = []
    if bool(h.get("pymeshlab")) != want:
        problems.append("pymeshlab=%r，期望 %r" % (h.get("pymeshlab"), want))
    if want and not h.get("pymeshlab_version"):
        problems.append("缺少 pymeshlab_version")
    if not want and h.get("pymeshlab_version"):
        problems.append("不应有 pymeshlab_version：%r" % h.get("pymeshlab_version"))
    print(json.dumps(h, ensure_ascii=False))
    if problems:
        print("FAIL: " + "; ".join(problems))
        return 1
    print("OK: pymeshlab=%s version=%s" % (h.get("pymeshlab"), h.get("pymeshlab_version")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
