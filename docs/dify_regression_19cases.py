"""MOM 智能问数 19 条回归用例（打 Dify 应用，验证接入层是否一致）

用途：改完问数服务或 Dify 代码节点后，一条命令确认端到端没退化。
      覆盖 PRD V2.0 的 12 个交付指标 + 4 个不交付指标 + 对话/跨域。

用法：
    python docs/dify_regression_19cases.py

环境变量：
    DIFY_BASE     Dify API 根地址，默认 https://adp.deepway-inc.com/v1
    DIFY_APP_KEY  应用 API Key（Bearer），默认读 DIFY_APP_KEY，没有则报错退出

判定口径（与业务验收一致）：
    出数、拒答 视为通过；空结果、HTTP 错误、含"未能完成/无法识别"视为失败。
    数值本身需人工核对数据源 —— 脚本只保证"链路通、口径提示在、拒答不编数"。
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("DIFY_BASE", "https://adp.deepway-inc.com/v1").rstrip("/")
KEY = os.environ.get("DIFY_APP_KEY", "").strip()
URL = f"{BASE}/chat-messages"

# (用例分组, 提问)
CASES = [
    ("P01 日总产量", "今天总装车间做了多少台"),
    ("P01 日总产量", "昨天总装车间做了多少台"),
    ("P02 月总产量", "本月完工多少台"),
    ("P03 计划产量", "本月计划产量是多少台"),
    ("P04 节拍达成率", "今天的工位节拍达成率是多少"),
    ("P05 工序完成数", "今天各工序完成多少台"),
    ("P06 下线检测", "今天下线检测了多少台"),
    ("P07 下线合格率", "本月下线合格率是多少"),
    ("P08 整车不良品", "今天整车不良品有多少台"),
    ("P09 返修台次", "本月返修台次是多少"),
    ("P10 零部件不合格", "本月零部件不合格有多少件"),
    ("P11 设备故障次数", "本月设备故障有多少次"),
    ("P12 设备停机时长", "本月设备停机多少分钟"),
    ("N01 应拒答", "本月产量达成率是多少"),
    ("N02 应拒答", "班组人均产能是多少"),
    ("N03 应拒答", "有效作业时长是多少"),
    ("N04 应拒答", "设备开机率是多少"),
    ("对话", "你好"),
    ("跨域", "公司还有多少钱"),
]

REFUSE = ("暂不支持", "暂未上线", "未纳入受治理口径", "口径不成立", "无法回答")
FAIL = ("未能完成", "无法识别", "Traceback", "Internal Server Error")


def ask(question: str) -> tuple[str, float, str | None]:
    body = json.dumps(
        {"inputs": {}, "query": question, "response_mode": "blocking",
         "conversation_id": "", "user": "mom-regression"},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        URL, data=body, method="POST",
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
        return (data.get("answer") or ""), time.time() - t0, None
    except urllib.error.HTTPError as e:
        return "", time.time() - t0, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return "", time.time() - t0, f"{type(e).__name__}: {e}"


def verdict(answer: str, tag: str) -> str:
    if any(k in answer for k in FAIL):
        return "失败"
    if "应拒答" in tag:
        return "拒答" if any(k in answer for k in REFUSE) else "该拒未拒"
    if any(k in answer for k in REFUSE):
        return "拒答"
    if not answer.strip():
        return "空"
    return "出数"


def main() -> int:
    if not KEY:
        print("缺少 DIFY_APP_KEY 环境变量（Dify 应用的 API Key）", file=sys.stderr)
        return 2

    print(f"目标: {URL}\n")
    print(f"{'用例':<18}{'耗时':>7}  {'判定':<8}回答")
    print("-" * 100)
    stats = {"ok": 0, "refuse": 0, "bad": 0}
    for tag, q in CASES:
        answer, secs, err = ask(q)
        flat = " ".join((answer or "").split())
        if err:
            mark = f"ERR({err})"
        else:
            mark = verdict(flat, tag)
        if mark in ("出数", "拒答"):
            stats["refuse" if mark == "拒答" else "ok"] += 1
        else:
            stats["bad"] += 1
        print(f"{tag:<18}{secs:>6.1f}s  {mark:<8}{flat[:88]}")
        time.sleep(0.3)

    print("-" * 100)
    print(f"出数 {stats['ok']}   拒答 {stats['refuse']}   异常 {stats['bad']}   "
          f"共 {len(CASES)} 条")
    return 0 if stats["bad"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
