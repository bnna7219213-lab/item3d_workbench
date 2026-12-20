"""统计 relief 验证集的 LOD 存在率与面数预算（数据源：ui3d/relief/report.json）。

用法:
    python ui3d/lod_stats.py                       # 打印摘要 + 写 ui3d/lod_stats.json
    python ui3d/lod_stats.py --report other.json --json out.json
退出码 0；数据缺失时 2。
"""
import os
import sys
import json
import argparse
import collections

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_REPORT = os.path.join(HERE, "relief", "report.json")


def collect(per_item):
    n = len(per_item)
    lod1 = [x for x in per_item if len(x["extra"]["lods"]) > 1]
    lod2 = [x for x in per_item if len(x["extra"]["lods"]) > 2]
    missing2 = [x["id"] for x in per_item if len(x["extra"]["lods"]) < 3]
    missing1 = [x["id"] for x in per_item if len(x["extra"]["lods"]) < 2]
    lod0 = [x["extra"]["lods"][0] for x in per_item]
    lod1v = [x["extra"]["lods"][1] for x in lod1]
    lod2v = [x["extra"]["lods"][2] for x in lod2]
    def _iou2(x):
        v = (x.get("metrics") or {}).get("lod_iou") or (x.get("extra") or {}).get("lod_iou") or []
        return v[2] if len(v) > 2 else None

    iou2 = [v for v in (_iou2(x) for x in lod2) if v is not None]
    return {
        "n": n,
        "lod1_present": len(lod1), "lod1_missing": missing1,
        "lod2_present": len(lod2), "lod2_missing": missing2,
        "lod2_missing_rate": round(len(missing2) / float(n), 4) if n else None,
        "lod0_faces": dict(collections.Counter(lod0)),
        "lod1_faces": dict(collections.Counter(lod1v)),
        "lod2_faces": dict(collections.Counter(lod2v)),
        "lod1_strict_hit": sum(1 for v in lod1v if v == 1650),
        "lod2_strict_hit": sum(1 for v in lod2v if v == 500),
        "lod1_deviations": [{"id": x["id"], "lod1": x["extra"]["lods"][1]} for x in per_item
                            if len(x["extra"]["lods"]) > 1 and x["extra"]["lods"][1] != 1650],
        "lod2_iou_min": round(min(iou2), 4) if iou2 else None,
        "lod2_iou_median": round(sorted(iou2)[len(iou2) // 2], 4) if iou2 else None,
        "lod2_not_500": [{"id": x["id"], "faces": x["extra"]["lods"][2], "iou": _iou2(x)}
                         for x in lod2 if x["extra"]["lods"][2] != 500],
        "tri_budget_pass": sum(1 for x in per_item if x["checks"].get("tri_budget")),
        "lowres_fallback": [{"id": x["id"], "faces": x["mesh"]["faces"],
                             "decimator": x["extra"]["decimator"]}
                            for x in per_item if str(x["extra"].get("decimator", "")).startswith("lowres")],
        "lod_src": dict(collections.Counter(
            " / ".join(x["extra"].get("lod_src") or [])
            for x in per_item if x["extra"].get("lod_src"))),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=DEFAULT_REPORT)
    ap.add_argument("--json", default=os.path.join(HERE, "lod_stats.json"))
    args = ap.parse_args(argv)
    if not os.path.isfile(args.report):
        print("report not found:", args.report); return 2
    per_item = json.load(open(args.report, encoding="utf-8"))["per_item"]
    st = collect(per_item)
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)
    print("样本 %d | LOD1 %d/%d | LOD2 %d/%d（缺失 %.0f%%：%s）"
          % (st["n"], st["lod1_present"], st["n"], st["lod2_present"], st["n"],
             st["lod2_missing_rate"] * 100, ", ".join(st["lod2_missing"]) or "无"))
    print("严格命中目标：LOD1 1650 → %d/%d，LOD2 500 → %d/%d"
          % (st["lod1_strict_hit"], st["lod1_present"], st["lod2_strict_hit"], st["lod2_present"]))
    print("LOD0 面数:", st["lod0_faces"], "| tri_budget:", st["tri_budget_pass"], "/", st["n"])
    print("LOD1 偏离 1650:", [(d["id"], d["lod1"]) for d in st["lod1_deviations"]] or "无")
    print("LOD2 轮廓 IoU: min %s / median %s | 非 500 面: %s"
          % (st["lod2_iou_min"], st["lod2_iou_median"],
             [(d["id"], d["faces"], d["iou"]) for d in st["lod2_not_500"]] or "无"))
    print("lowres 回退:", [(d["id"], d["faces"], d["decimator"]) for d in st["lowres_fallback"]] or "无")
    print("LOD 减面器:", st["lod_src"])
    print("->", args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
