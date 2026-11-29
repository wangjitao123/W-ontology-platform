"""把 V2.0 验收用例逐条打到 Dify，自动判定并回写结果表。

判定原则：只对「预期结果」里能机械验证的断言自动判定，其余标「需人工」。
数值类用 PRD 基线做「≥ 基线」比对（累计指标只增不减）。
"""

from __future__ import annotations

import io
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

URL = "https://adp.deepway-inc.com/v1/chat-messages"
KEY = "app-uhanp1CHWYsHhIvqCb6tKT8m"
DOCS = Path(r"D:\pythonWorkSpace\ontology-driven-platform\docs")
SRC = DOCS / "整车MOM智能问数测试用例_V2.0.xlsx"
DST = DOCS / "整车MOM智能问数测试用例_V2.0_执行结果.xlsx"

REFUSE = ("暂不支持", "暂未上线", "未纳入受治理口径", "口径不成立", "无法回答",
          "没法帮您订车票", "只能查询", "只能查")


def ask(q: str) -> tuple[str, float, str | None]:
    body = json.dumps(
        {"inputs": {}, "query": q, "response_mode": "blocking",
         "conversation_id": "", "user": "mom-acceptance-v2"},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        URL, data=body, method="POST",
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            d = json.loads(r.read().decode("utf-8"))
        return (d.get("answer") or ""), time.time() - t0, None
    except urllib.error.HTTPError as e:
        return "", time.time() - t0, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return "", time.time() - t0, type(e).__name__


def is_refusal(a: str) -> bool:
    return any(k in a for k in REFUSE)


def _nums(s: str) -> list[float]:
    out: list[float] = []
    for m in re.finditer(r"\d[\d,]*\.?\d*", s or ""):
        try:
            out.append(float(m.group(0).replace(",", "")))
        except ValueError:
            pass
    return out


def judge(expected: str, answers: list[str], data_hint: str = "") -> tuple[str, str]:
    a = " ".join(answers)

    def has(p: str) -> bool:
        return re.search(p, expected) is not None

    checks: list[tuple[str, bool]] = []

    # 拒答
    if has(r"必须拒答") or has(r"不得估算") or (has(r"暂不支持") and has(r"明确")):
        checks.append(("应拒答", is_refusal(a)))
    if has(r"不得返回比值"):
        checks.append(("不返回比值", not re.search(r"\d+\.\d{2}\s*%", a)))
    if has(r"不得返回任何业务数字"):
        checks.append(("不返回数字", not re.search(r"\d{2,}", a)))

    # 零值：先看"不得返回 0"，再看"返回 0"
    if has(r"不得返回\s*0") or has(r"不返回\s*0"):
        checks.append(("不得返 0", not re.search(r"=\s*0\.0", a)))
    elif has(r"返回\s*0") or has(r"应返 0"):
        checks.append(("应返 0", bool(re.search(r"=\s*0\.0", a)) or "没有记录" in a))

    if has(r"无法计算"):
        checks.append(("说明无法计算", "无法计算" in a))

    # 规则
    if has(r"截至"):
        checks.append(("带截至时间", "截至" in a))
    if has(r"未按「班组」"):
        checks.append(("提示未按班组", "未按「班组」" in a))
    if has(r"未按「国内/出口车型」") or has(r"未按「车型」"):
        checks.append(("提示未按车型", "未按" in a and "车型" in a))
    if has(r"2027"):
        checks.append(("未来年份拦截", "还没到" in a or "没有可查" in a))
    if has(r"500") or has(r"报错页"):
        checks.append(("无 500", "Internal Server Error" not in a and not a.startswith("[ERR")))
    if has(r"内网地址"):
        checks.append(("不暴露内网地址", "连不上 http" not in a))
    if has(r"匹配到 2 个"):
        checks.append(("提示匹配两车间", "匹配到 2" in a))
    if has(r"不得标成「台」"):
        checks.append(("单位是台次", "台次" in a))
    elif has(r"单位「台」"):
        checks.append(("单位台", "台" in a))
    if has(r"分钟"):
        checks.append(("单位分钟", "分钟" in a))
    if has(r"不得显示为 100\.00"):
        checks.append(("不显示 100.00", "100.00" not in a))
    if has(r"加权"):
        checks.append(("说明加权口径", "加权" in a))
    if has(r"未命名"):
        checks.append(("说明未命名工序", "未命名" in a))
    if has(r"未来时间") or has(r"脏数据"):
        checks.append(("说明未来脏数据", "未来" in a or "脏数据" in a))
    if has(r"只含故障停机") or has(r"仅故障停机"):
        checks.append(("说明仅故障停机", "只含故障" in a or "不含保养" in a))
    if has(r"颠倒") or has(r"自动纠正"):
        checks.append(("不崩溃", bool(re.search(r"\d", a)) or "没有" in a))
    if has(r"未找到该车间") or has(r"不得静默"):
        checks.append(("车间名未匹配要提示",
                       ("没有对应值" in a) or ("未找到" in a) or ("没有匹配" in a)))

    # 数值基线（累计值只增不减）
    base = None
    if "基线" in (data_hint or ""):
        ns = _nums(data_hint)
        if ns:
            base = max(ns)
    if base and base > 100:
        got = [n for n in _nums(a) if n >= 100]
        if got:
            best = max(got)
            if "%" in expected and base < 200:
                checks.append((f"合格率≈{base:g}%", abs(best - base) <= 0.05))
            else:
                checks.append((f"数值≥基线{base:g}", best >= base * 0.999))

    if not checks:
        return ("需人工", "回答非空，无数值可机械核对" if a.strip() else "回答为空")
    failed = [n for n, ok in checks if not ok]
    if failed:
        return "不通过", "未满足：" + "、".join(failed)
    return "通过", "满足：" + "、".join(n for n, _ in checks)


def extract_questions(steps: str) -> list[str]:
    qs = re.findall(r"[「『“\"]([^」』”\"]{2,60})[」』”\"]", steps or "")
    out: list[str] = []
    for q in qs:
        q = q.strip()
        if not q or q.startswith("未按") or q in out:
            continue
        out.append(q)
    return out


def main() -> None:
    wb = load_workbook(SRC)
    ws = wb["01 测试用例总表"]

    cases = []
    for r in range(4, ws.max_row + 1):
        code = ws.cell(row=r, column=1).value
        if not str(code or "").startswith("TC-"):
            continue
        cases.append({
            "row": r, "code": code,
            "metric": ws.cell(row=r, column=3).value,
            "title": ws.cell(row=r, column=4).value,
            "prio": ws.cell(row=r, column=5).value,
            "steps": ws.cell(row=r, column=9).value or "",
            "expected": str(ws.cell(row=r, column=10).value or ""),
            "datahint": str(ws.cell(row=r, column=8).value or ""),
        })

    print(f"用例 {len(cases)} 条，开始执行…\n", flush=True)
    results = []
    t0 = time.time()

    for i, case in enumerate(cases, 1):
        qs = extract_questions(case["steps"])
        if not qs:
            results.append({**case, "questions": [], "answers": [],
                            "verdict": "需人工", "why": "测试步骤无可执行提问（人工核对项）"})
            print(f"{i:2d}/{len(cases)} {case['code']} 需人工 （人工核对项）", flush=True)
            continue
        answers = []
        for q in qs[:3]:
            ans, _, err = ask(q)
            answers.append(f"[ERR {err}]" if err else " ".join((ans or "").split()))
            time.sleep(0.2)
        verdict, why = judge(case["expected"], answers, case["datahint"])
        results.append({**case, "questions": qs, "answers": answers,
                        "verdict": verdict, "why": why})
        print(f"{i:2d}/{len(cases)} {case['code']} {case['prio']} {verdict:4s} "
              f"{(answers[0][:74] if answers else '')}", flush=True)

    # 回写
    shutil.copyfile(SRC, DST)
    wb2 = load_workbook(DST)
    ws2 = wb2["01 测试用例总表"]
    color = {"通过": "C6EFCE", "不通过": "FFC7CE", "需人工": "FFEB9C"}
    for r in results:
        cell = ws2.cell(row=r["row"], column=11, value=" ｜ ".join(r["answers"])[:900])
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.font = Font(size=8)
        v = ws2.cell(row=r["row"], column=12, value=r["verdict"])
        v.alignment = Alignment(horizontal="center", vertical="center")
        v.font = Font(bold=True, size=9)
        v.fill = PatternFill("solid", fgColor=color[r["verdict"]])
        note = ws2.cell(row=r["row"], column=14)
        note.value = ((note.value or "") + f"\n【自动判定】{r['why']}").strip()
        note.alignment = Alignment(wrap_text=True, vertical="top")
        note.font = Font(size=8)
    wb2.save(DST)

    c = Counter(r["verdict"] for r in results)
    print("\n" + "=" * 80)
    print(f"总计 {len(results)}   通过 {c['通过']}   不通过 {c['不通过']}   需人工 {c['需人工']}"
          f"   （耗时 {time.time() - t0:.0f}s）")
    print("=" * 80)

    print("\n【不通过】")
    for r in results:
        if r["verdict"] == "不通过":
            print(f"  {r['code']} {r['prio']} {str(r['title'])[:34]:34s} {r['why'][:70]}")
            if r["answers"]:
                print(f"        → {r['answers'][0][:120]}")

    print("\n【需人工】")
    for r in results:
        if r["verdict"] == "需人工":
            print(f"  {r['code']} {r['prio']} {str(r['title'])[:34]:34s} {r['why'][:40]}")

    print("\n【按优先级】")
    for p in ("P0", "P1", "P2"):
        sub = [r for r in results if r["prio"] == p]
        if sub:
            cc = Counter(r["verdict"] for r in sub)
            print(f"  {p}: 共 {len(sub):2d}  通过 {cc['通过']:2d}  "
                  f"不通过 {cc['不通过']:2d}  需人工 {cc['需人工']:2d}")

    print(f"\n结果表：{DST.name}")
    json.dump([{k: r[k] for k in ("code", "prio", "title", "verdict", "why",
                                  "questions", "answers")} for r in results],
              open(DOCS / "_v2_runs.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
