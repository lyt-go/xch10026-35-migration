#!/usr/bin/env python3
"""R7 归档报告号迁移场景 —— 端到端验收脚本（仅用 Python 标准库）。

按任务叙事规定的顺序走查运行中的后端（默认 http://127.0.0.1:8000，可用 BASE_URL 覆盖）：

  1. 首先调用旧接口查询“同号无法确认出处的另一份老包” BK-R7-2015-03 详情，
     刷新后事项仍为待核；
  2. 再从可确认来源 BK-R7-2015-01 的归档回执 HZ-R7-2015-007 读取实际关联的历史图纸；
  3. 校验唯一性规则的拒绝分支（歧义图号 / 未登记图号 / 已被占用图号）；
  4. 库管为 BK-R7-2015-02 凭旧回执补交唯一原图号 R7-图-08 并补确认；
  5. 用原借阅号 JY-R7-2015-021 对照接出实际备份；其他同号待核材料保持待核；
  6. 新切换窗口确认归档新版 R7-V2-2026（含新增图纸），取得回执；
  7. 恢复旧接口（回滚）后，旧兼容接口与既有 /api/data_archive 仍能按报告号
     查到升级期间已成功归档的具体原件材料。

用法：
  BASE_URL=http://127.0.0.1:8124 python3 scripts/verify_r7_scenario.py
退出码 0 表示全部断言通过。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000").rstrip("/")

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, condition: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(condition), detail))
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail and not condition else ""))


def request(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    url = f"{BASE_URL}{path}"
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"_raw": raw}


def get(path: str) -> tuple[int, dict]:
    return request("GET", path)


def post(path: str, body: dict | None = None) -> tuple[int, dict]:
    return request("POST", path, body or {})


def main() -> int:
    print(f"== R7 迁移场景验收，目标 {BASE_URL} ==")

    # 健康检查
    status, health = get("/api/health")
    check("后端健康检查 200", status == 200 and health.get("ok") is True, f"status={status}")
    if status != 200:
        print("后端不可用，终止。")
        return 2

    # ------------------------------------------------------------------
    # 0. 切换窗口初始全貌
    # ------------------------------------------------------------------
    _, win = get("/api/migration/window")
    summary = win.get("summary", {})
    check("窗口含 3 份同号 R7 老包", summary.get("same_report_backup_total") == 3, str(summary))
    check("初始 2 份待核（BK-...02/03）", summary.get("pending_verify") == 2, str(summary.get("pending_codes")))
    check("初始 1 份可确认（BK-...01）", summary.get("confirmed") == 1)
    new_report = win.get("new_report") or {}
    check(
        "新版有明确报告版本 R7-V2-2026 且签审中",
        new_report.get("版本号") == "R7-V2-2026" and new_report.get("签审状态") == "签审中",
        str(new_report.get("版本号")),
    )
    check(
        "新版图纸含新增 R7-图-06/07",
        {"R7-图-06", "R7-图-07"}.issubset(set(new_report.get("图纸编号清单", []))),
        str(new_report.get("图纸编号清单")),
    )

    # ------------------------------------------------------------------
    # 1. 首先调用旧接口查询验收包 BK-R7-2015-03 详情；刷新后仍待核
    # ------------------------------------------------------------------
    st1, d1 = get("/api/legacy/archive/backups/BK-R7-2015-03")
    check("旧接口查询验收包详情 200", st1 == 200, f"status={st1} body={d1}")
    check(
        "验收包首次查询状态为待核",
        d1.get("status") == "待核" and d1.get("核验状态") == "待核",
        f"status={d1.get('status')} 核验={d1.get('核验状态')}",
    )
    check("验收包 role=acceptance_pending", d1.get("role") == "acceptance_pending", str(d1.get("role")))
    check("验收包未绑定任何当前版本", not d1.get("绑定版本号"), str(d1.get("绑定版本号")))

    st1b, d1b = get("/api/legacy/archive/backups/3")  # 按数字 id 刷新
    check("刷新（再次旧接口查询）后事项仍待核", d1b.get("核验状态") == "待核", str(d1b.get("核验状态")))

    st1c, d1c = get("/api/migration/backups/BK-R7-2015-03")
    check("新窗口视图同样显示待核", d1c.get("核验状态") == "待核", str(d1c.get("核验状态")))

    _, by_report = get("/api/legacy/archive/by-report/R7")
    b3_item = next((i for i in by_report.get("items", []) if i.get("备份编号") == "BK-R7-2015-03"), None)
    check("旧接口按报告号 R7 能查到验收包且待核", bool(b3_item) and b3_item.get("status") == "待核", str(b3_item))
    check("旧接口响应带 interface=legacy 与模式", by_report.get("interface") == "legacy", str(by_report.get("interface")))

    # 中文动作“刷新核验”同样不得改变状态
    st_act, d_act = post("/api/migration/backups/3/actions", {"action": "刷新核验"})
    check("中文动作刷新核验返回待核", st_act == 200 and d_act.get("核验状态") == "待核", str(d_act)[:200])

    # ------------------------------------------------------------------
    # 2. 从可确认来源的档案回执读取实际关联的历史图纸
    # ------------------------------------------------------------------
    st2, rc = get("/api/legacy/archive/receipts/HZ-R7-2015-007")
    expected_old_drawings = ["R7-图-01", "R7-图-02", "R7-图-03", "R7-图-04", "R7-图-05"]
    check("可确认来源回执查询 200", st2 == 200, f"status={st2}")
    check(
        "回执实际关联历史图纸为 R7-图-01~05",
        rc.get("实际关联的历史图纸") == expected_old_drawings
        and rc.get("图纸编号清单") == expected_old_drawings,
        str(rc.get("实际关联的历史图纸")),
    )
    check("回执记载当时报告版本 R7-V1-2015", rc.get("当时报告版本") == "R7-V1-2015", str(rc.get("当时报告版本")))
    check("回执含具体材料明细（报告+图纸+附件）", len(rc.get("材料明细", [])) >= 6, str(len(rc.get("材料明细", []))))

    _, b1 = get("/api/legacy/archive/backups/BK-R7-2015-01")
    check(
        "可确认老包绑定当时版本 R7-V1-2015 且图纸与回执一致",
        b1.get("核验状态") == "已确认"
        and b1.get("绑定版本号") == "R7-V1-2015"
        and b1.get("图纸编号清单") == expected_old_drawings,
        f"{b1.get('核验状态')} {b1.get('绑定版本号')} {b1.get('图纸编号清单')}",
    )

    # ------------------------------------------------------------------
    # 3. 唯一性规则拒绝分支（不得产生状态变更）
    # ------------------------------------------------------------------
    st3, rej1 = post(
        "/api/migration/backups/BK-R7-2015-03/supplement",
        {"drawing_no": "R7-图-03", "operator": "库管"},  # 同时归属 V0-2008 与 V1-2015
    )
    check("歧义图号 R7-图-03 被拒绝（HTTP 200 业务失败）", st3 == 200 and rej1.get("ok") is False, str(rej1)[:220])
    check("拒绝码 drawing_number_not_unique_in_versions", rej1.get("code") == "drawing_number_not_unique_in_versions", str(rej1.get("code")))
    _, d3_after_rej = get("/api/legacy/archive/backups/BK-R7-2015-03")
    check("被拒后验收包仍待核", d3_after_rej.get("核验状态") == "待核", str(d3_after_rej.get("核验状态")))

    _, rej2 = post(
        "/api/migration/backups/3/supplement",
        {"drawing_no": "R7-图-99", "operator": "库管"},
    )
    check("未登记图号被拒绝", rej2.get("ok") is False and rej2.get("code") == "drawing_number_not_recorded_in_versions", str(rej2)[:220])

    _, rej_empty = post("/api/migration/backups/2/supplement", {"drawing_no": "  ", "operator": "库管"})
    check("空图号被拒绝", rej_empty.get("ok") is False and rej_empty.get("code") == "drawing_no_required", str(rej_empty)[:160])

    # ------------------------------------------------------------------
    # 4. 库管为 BK-R7-2015-02 凭旧回执补交唯一原图号 R7-图-08 -> 补确认
    # ------------------------------------------------------------------
    b2_before = next(b for b in win["backups"] if b["备份编号"] == "BK-R7-2015-02")
    hint = (b2_before.get("旧回执") or {}).get("记载原始图纸编号")
    check("待补证包旧回执线索记载 R7-图-08", hint == "R7-图-08", str(hint))

    st4, sup = post(
        "/api/migration/backups/BK-R7-2015-02/supplement",
        {"drawing_no": "R7-图-08", "operator": "库管（王库管）"},
    )
    check("补交唯一图号补确认成功", st4 == 200 and sup.get("ok") is True and sup.get("code") == "supplement_confirmed", str(sup)[:220])
    b2 = sup.get("backup", {})
    check(
        "BK-...02 状态变为已确认并绑定 R7-V1-2015",
        b2.get("核验状态") == "已确认" and b2.get("绑定版本号") == "R7-V1-2015" and b2.get("补交图纸编号") == "R7-图-08",
        f"{b2.get('核验状态')} {b2.get('绑定版本号')} {b2.get('补交图纸编号')}",
    )

    # 同号其他待核材料保持待核（核心不变量）
    _, d3_now = get("/api/migration/backups/BK-R7-2015-03")
    check("BK-...02 确认后，验收包 BK-...03 仍待核", d3_now.get("核验状态") == "待核", str(d3_now.get("核验状态")))

    # 已被占用的图号不能用于另一份同号老包
    _, occ = post(
        "/api/migration/backups/BK-R7-2015-03/supplement",
        {"drawing_no": "R7-图-08", "operator": "库管"},
    )
    check("已占用图号 R7-图-08 不能再确认 BK-...03", occ.get("ok") is False and occ.get("code") == "drawing_number_already_bound", str(occ)[:220])
    _, d3_still = get("/api/legacy/archive/backups/BK-R7-2015-03")
    check("占用拒绝后 BK-...03 依旧待核", d3_still.get("核验状态") == "待核", str(d3_still.get("核验状态")))

    # 幂等重复提交
    _, sup_again = post(
        "/api/migration/backups/2/supplement",
        {"drawing_no": "R7-图-08", "operator": "库管（王库管）"},
    )
    check("同一图号重复补交幂等返回已确认", sup_again.get("ok") is True and sup_again.get("code") == "already_confirmed", str(sup_again.get("code")))

    # ------------------------------------------------------------------
    # 5. 确认后用原借阅号对照接出实际备份
    # ------------------------------------------------------------------
    _, mismatch = post(
        "/api/migration/backups/BK-R7-2015-02/retrieve",
        {"borrow_no": "JY-R7-2015-999", "operator": "库管"},
    )
    check("借阅号不一致被拒绝", mismatch.get("ok") is False and mismatch.get("code") == "borrow_no_mismatch", str(mismatch)[:200])

    _, blocked = post(
        "/api/migration/backups/BK-R7-2015-03/retrieve",
        {"borrow_no": "JY-R7-2015-033", "operator": "库管"},
    )
    check("待核包即使借阅号正确也禁止接出", blocked.get("ok") is False and blocked.get("code") == "backup_still_pending", str(blocked)[:200])

    st5, out = post(
        "/api/migration/backups/BK-R7-2015-02/retrieve",
        {"borrow_no": "JY-R7-2015-021", "operator": "库管（王库管）"},
    )
    check("原借阅号对照一致接出成功", st5 == 200 and out.get("ok") is True and out.get("code") == "backup_checked_out", str(out)[:220])
    actual = out.get("actual_backup") or {}
    check("接出备份状态=已接出", (out.get("backup") or {}).get("核验状态") == "已接出", str((out.get('backup') or {}).get('核验状态')))
    check(
        "接出的实际备份属于 R7-V1-2015 且含补交图 R7-图-08",
        actual.get("报告版本") == "R7-V1-2015" and "R7-图-08" in actual.get("图纸编号清单", []),
        f"{actual.get('报告版本')} {actual.get('图纸编号清单')}",
    )
    check("实际备份材料清单非空（真实原件）", len(actual.get("材料清单", [])) >= 2, str(len(actual.get("材料清单", []))))

    _, borrow_lookup = get("/api/legacy/archive/borrow/JY-R7-2015-021")
    check("旧接口按原借阅号可对照查到已接出备份", borrow_lookup.get("ok") is True and (borrow_lookup.get("backup") or {}).get("核验状态") == "已接出", str(borrow_lookup)[:200])

    # 最终不变量：另一份同号包仍待核
    _, d3_final = get("/api/migration/window")
    pending_codes = d3_final.get("summary", {}).get("pending_codes", [])
    check("窗口汇总中 BK-...03 始终留在待核清单", "BK-R7-2015-03" in pending_codes, str(pending_codes))

    # ------------------------------------------------------------------
    # 6. 新窗口确认归档新版 R7-V2-2026（升级期间答复成功的归档）
    # ------------------------------------------------------------------
    st6, arc = post("/api/migration/reports/R7/archive", {"operator": "归档员·陈档"})
    check("新版 R7 归档确认成功", st6 == 200 and arc.get("ok") is True and arc.get("code") == "new_archive_confirmed", str(arc)[:240])
    receipt_new = arc.get("receipt") or {}
    check("新归档出具回执号 HZ-R7-2026-001", receipt_new.get("回执编号") == "HZ-R7-2026-001", str(receipt_new.get("回执编号")))
    check(
        "新回执明确版本 R7-V2-2026 且含全部 7 张图纸与新增 06/07",
        receipt_new.get("当时报告版本") == "R7-V2-2026"
        and len(receipt_new.get("图纸编号清单", [])) == 7
        and {"R7-图-06", "R7-图-07"}.issubset(set(receipt_new.get("图纸编号清单", []))),
        str(receipt_new.get("图纸编号清单")),
    )

    _, arc_again = post("/api/migration/reports/R7/archive", {"operator": "归档员·陈档"})
    check("重复归档幂等返回同一回执", arc_again.get("ok") is True and arc_again.get("code") == "already_archived"
          and (arc_again.get("receipt") or {}).get("回执编号") == "HZ-R7-2026-001", str(arc_again.get("code")))

    _, win2 = get("/api/migration/window")
    check("窗口汇总新归档数=1", win2.get("summary", {}).get("new_archives") == 1, str(win2.get("summary")))
    v2 = next(v for v in win2["recorded_versions"] if v["版本号"] == "R7-V2-2026")
    check("新版版本记录随归档转为已归档并回写回执", v2.get("归档状态") == "已归档" and v2.get("归档回执号") == "HZ-R7-2026-001", str(v2.get("归档状态")))
    check("新归档不影响待核包数量（仍 1 份待核 BK-...03）", win2["summary"]["pending_verify"] == 1, str(win2["summary"]))

    # ------------------------------------------------------------------
    # 7. 恢复旧接口（回滚）后仍能查到具体原件
    # ------------------------------------------------------------------
    st7, rb = post("/api/migration/rollback", {"operator": "调度员"})
    check("恢复旧接口（回滚）成功", st7 == 200 and rb.get("ok") is True and rb.get("interface", {}).get("mode") == "legacy", str(rb)[:200])
    _, status = get("/api/migration/interface/status")
    check("接口状态=legacy 且标记已恢复旧接口", status.get("mode") == "legacy" and status.get("interface", {}).get("restored_old_interface") is True, str(status.get("mode")))

    _, legacy_all = get("/api/legacy/archive/by-report/R7")
    items = legacy_all.get("items", [])
    codes_status = {(i.get("备份编号") or i.get("回执编号")): i.get("status") for i in items}
    check("回滚后旧接口 R7 列表含三份老包与新归档", len(items) == 4, f"items={len(items)} {codes_status}")
    check("回滚后 BK-...03 仍待核", codes_status.get("BK-R7-2015-03") == "待核", str(codes_status))
    check("回滚后 BK-...02 为已接出", codes_status.get("BK-R7-2015-02") == "已接出", str(codes_status))
    new_item = next((i for i in items if i.get("回执编号") == "HZ-R7-2026-001"), None)
    check(
        "回滚后旧接口可查到升级期间成功的新归档及具体图纸原件",
        bool(new_item) and new_item.get("status") == "已归档"
        and len(new_item.get("图纸编号清单", [])) == 7
        and "R7-图-07" in new_item.get("图纸编号清单", []),
        str(new_item)[:240],
    )

    # 从新归档回执在旧客户端核对真实报告材料
    _, rc_new = get("/api/legacy/archive/receipts/HZ-R7-2026-001")
    check(
        "旧客户端凭新回执核对到真实材料（7 图+明细）",
        rc_new.get("ok") is True and len(rc_new.get("实际关联的历史图纸", [])) == 7
        and len(rc_new.get("材料明细", [])) >= 8,
        f"drawings={rc_new.get('实际关联的历史图纸')} materials={len(rc_new.get('材料明细', []))}",
    )

    # 既有通用旧接口（原 Vue 工作台 /api/data_archive）按报告号查询
    st8, da = get("/api/data_archive?keyword=R7&size=200")
    check("通用旧接口 /api/data_archive?keyword=R7 返回 200", st8 == 200, f"status={st8}")
    mirror_rows = da.get("items", [])
    r7_mirrors = [r for r in mirror_rows if str(r.get("归档对象")) == "R7"]
    check("通用归档旧接口可见全部 R7 镜像（3 老包+1 新归档=4）", len(r7_mirrors) == 4, f"count={len(r7_mirrors)} ids={[r.get('id') for r in r7_mirrors]}")
    mirror_new = next((r for r in r7_mirrors if r.get("migration_ref") == "archive:1"), None)
    check(
        "通用旧接口能查到新归档镜像的具体图纸与回执",
        bool(mirror_new) and mirror_new.get("回执编号") == "HZ-R7-2026-001"
        and "R7-图-06" in (mirror_new.get("图纸编号清单") or [])
        and "R7-图-07" in (mirror_new.get("图纸编号清单") or []),
        str(mirror_new)[:240],
    )
    mirror_b3 = next((r for r in r7_mirrors if r.get("migration_ref") == "backup:3"), None)
    check("通用旧接口中验收包镜像仍为待核", bool(mirror_b3) and mirror_b3.get("迁移核验状态") == "待核", str((mirror_b3 or {}).get("迁移核验状态")))
    mirror_b2 = next((r for r in r7_mirrors if r.get("migration_ref") == "backup:2"), None)
    check("通用旧接口中补证接出包镜像同步为已借阅", bool(mirror_b2) and mirror_b2.get("status") == "已借阅" and mirror_b2.get("迁移核验状态") == "已接出", str((mirror_b2 or {}).get("status")))

    if mirror_new:
        st9, da_one = get(f"/api/data_archive/{mirror_new['id']}")
        check("通用旧接口按 id 取新归档详情含真实材料", st9 == 200 and da_one.get("回执编号") == "HZ-R7-2026-001"
              and len(da_one.get("图纸编号清单", [])) == 7, f"status={st9}")

    # 路由顺序修复的回归检查：同段专用端点不再被通用 int 路由遮蔽
    st10, eq = get("/api/equipment/readiness")
    check("既有 /api/equipment/readiness 不再返回 422（路由遮蔽修复）", st10 == 200, f"status={st10} body={str(eq)[:120]}")
    st11, qa = get("/api/quality/audit")
    check("既有 /api/quality/audit 不再返回 422", st11 == 200, f"status={st11}")

    # ------------------------------------------------------------------
    # 汇总
    # ------------------------------------------------------------------
    total = len(CHECKS)
    passed = sum(1 for _, ok, _ in CHECKS if ok)
    print(f"\n== 验收结果：{passed}/{total} 通过 ==")
    if passed != total:
        print("失败项：")
        for name, ok, detail in CHECKS:
            if not ok:
                print(f"  - {name} {detail}")
        return 1
    print("全部场景断言通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
