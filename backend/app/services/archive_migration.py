"""R7 历史报告号迁移切换领域服务。

把“旧备份查询 + 新签审归档”收敛到同一个切换窗口，并落实以下不可破坏的业务规则：

1. 旧接口（``/api/legacy/archive/*`` 与既有通用 ``/api/data_archive``）始终按报告号
   继续查询原档案；只读查询与“刷新”不产生任何状态迁移。
2. 可确认来源的旧备份（BK-R7-2015-01）凭归档回执绑定当时版本 R7-V1-2015，
   保留当时的报告编号 R7 与回执所载历史图纸。
3. 无法确证出处的同号老包（BK-R7-2015-02/03）核验状态恒为「待核」，
   任何流程都不得把它们默认指向当前 R7-V2-2026。
4. 库管凭旧回执补交原始图纸编号时，该编号必须在「已记录归档版本」中唯一
   （恰好归属一个已归档版本）且未被其他备份占用，才允许补确认。
5. 补确认后用原借阅号对照接出实际备份；其他仍处待核的同号材料保持待核。
6. 新窗口确认归档 R7-V2-2026 会落库归档记录与回执，并同步到通用 data_archive
   镜像；之后即使切换/回滚恢复旧接口，按报告号仍能查到该归档的具体原件材料。

存储：迁移聚合文档放在 ``archive_cutover`` 模块（单行文档，内含
versions/backups/receipts/archives/events/window/interface）；每次写操作在一个
sqlite 事务内同时把备份/归档镜像同步到通用 ``data_archive`` 模块，保证旧客户端
（原工作台与 ``/api/data_archive``）读到的是同一份事实。

返回约定：动作类方法统一返回 ``{ok, code, message, ...}``（业务规则拒绝时
``ok=False`` 且 HTTP 200，与既有资源动作接口一致）；资源不存在抛
``MigrationError(status_code=404)``，由路由转成 404。
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from contextlib import closing
from datetime import datetime
from typing import Any, Iterator

from app.scenario_r7 import R7_CUTOVER_DOC
from app.store import store

CUTOVER_MODULE = "archive_cutover"
ARCHIVE_MODULE = "data_archive"

# 接口模式别名 -> 规范模式
MODE_ALIASES: dict[str, str] = {
    "legacy": "legacy",
    "old": "legacy",
    "old_interface": "legacy",
    "restore": "legacy",
    "rollback": "legacy",
    "恢复旧接口": "legacy",
    "恢复旧接口（回滚）": "legacy",
    "回滚": "legacy",
    "旧接口": "legacy",
    "cutover": "cutover",
    "parallel": "cutover",
    "switch": "cutover",
    "切换窗口": "cutover",
    "新旧并行": "cutover",
    "并行": "cutover",
    "new": "new",
    "new_interface": "new",
    "新接口": "new",
    "新窗口": "new",
}

MODE_LABELS: dict[str, str] = {
    "legacy": "旧接口已恢复（回滚状态）",
    "cutover": "新旧并行切换中（同一切换窗口）",
    "new": "新接口已切换",
}

VERIFY_PENDING = "待核"
VERIFY_CONFIRMED = "已确认"
VERIFY_CHECKED_OUT = "已接出"


class MigrationError(Exception):
    """资源不存在等需要 HTTP 错误码的异常。"""

    def __init__(self, code: str, message: str, *, status_code: int = 404):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def _fail(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "code": code, "message": message, **extra}


class ArchiveMigrationService:
    # ------------------------------------------------------------------
    # 存储与事务
    # ------------------------------------------------------------------
    def load_doc(self) -> dict[str, Any]:
        rows = store.rows(CUTOVER_MODULE)
        if rows and isinstance(rows[0], dict):
            return rows[0]
        # 防御：极端情况下种子行缺失，用场景常量初始化一次。
        doc = json.loads(json.dumps(R7_CUTOVER_DOC, ensure_ascii=False))
        with self._txn() as db:
            db.execute(
                "INSERT OR REPLACE INTO modules(name, records) VALUES (?, ?)",
                (CUTOVER_MODULE, json.dumps([doc], ensure_ascii=False)),
            )
        return doc

    @contextmanager
    def _txn(self) -> Iterator[Any]:
        with closing(store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def _read_doc(db: Any) -> dict[str, Any]:
        rows = store.read(db, CUTOVER_MODULE)
        if not rows:
            raise MigrationError("cutover_doc_missing", "迁移窗口数据缺失", status_code=500)
        return rows[0]

    def _commit_doc(self, db: Any, doc: dict[str, Any]) -> None:
        db.execute(
            "UPDATE modules SET records=? WHERE name=?",
            (json.dumps([doc], ensure_ascii=False), CUTOVER_MODULE),
        )
        self._sync_data_archive_mirrors(db, doc)

    @staticmethod
    def _add_event(doc: dict[str, Any], event_type: str, message: str, actor: str = "库管") -> dict[str, Any]:
        events = doc.setdefault("events", [])
        event = {
            "id": max((int(e.get("id", 0)) for e in events), default=0) + 1,
            "at": _now(),
            "type": event_type,
            "actor": actor,
            "message": message,
        }
        events.append(event)
        return event

    @staticmethod
    def _next_id(rows: list[dict[str, Any]]) -> int:
        return max((int(r.get("id", 0)) for r in rows), default=0) + 1

    # ------------------------------------------------------------------
    # 旧客户端通用 data_archive 镜像同步（同一事务）
    # ------------------------------------------------------------------
    def _backup_mirror(self, doc: dict[str, Any], b: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
        verify = b.get("核验状态", VERIFY_PENDING)
        lifecycle = {
            VERIFY_PENDING: "已备份",
            VERIFY_CONFIRMED: "已备份",
            VERIFY_CHECKED_OUT: "已借阅",
        }.get(verify, "已备份")
        resolved = self._materials_for_backup(doc, b)
        mirror = dict(existing or {})
        mirror.update(
            {
                "status": lifecycle,
                "pending": verify == VERIFY_PENDING,
                "abnormal": False,
                "归档对象": b.get("报告编号", "R7"),
                "归档类型": f"旧库报告备份·{b.get('备份编号', '')}",
                "数据量": f"图纸{len(resolved['图纸编号清单'])}张/档案盒1个",
                "归档日期": _norm(b.get("备份时间"))[:10] or "2020-06-18",
                "保管期限": "永久",
                "归档人": "旧库迁移批次",
                "归档状态": verify,
                "备注说明": (
                    f"{b.get('档案题名', b.get('备份编号', ''))}；迁移核验状态={verify}；"
                    f"绑定版本={b.get('绑定版本号') or '未绑定（待核）'}；"
                    f"回执={b.get('回执编号') or '无'}；原借阅号={b.get('原借阅号', '')}。"
                ),
                "migration_ref": f"backup:{b.get('id')}",
                "报告编号": b.get("报告编号", "R7"),
                "备份编号": b.get("备份编号", ""),
                "原借阅号": b.get("原借阅号", ""),
                "迁移核验状态": verify,
                "报告版本": resolved["报告版本"] or b.get("绑定版本号") or "",
                "补交图纸编号": b.get("补交图纸编号"),
                "回执编号": b.get("回执编号") or b.get("补交回执号") or "",
                "图纸编号清单": resolved["图纸编号清单"],
                "库位": b.get("库位", ""),
            }
        )
        return mirror

    @staticmethod
    def _archive_mirror(a: dict[str, Any], existing: dict[str, Any] | None) -> dict[str, Any]:
        mirror = dict(existing or {})
        drawings = a.get("图纸编号清单", [])
        new_drawings = a.get("新增图纸", [])
        mirror.update(
            {
                "status": "已归档",
                "pending": False,
                "abnormal": False,
                "归档对象": a.get("报告编号", "R7"),
                "归档类型": f"新版报告归档·{a.get('报告版本', '')}",
                "数据量": f"图纸{len(drawings)}张（新增{len(new_drawings)}张）",
                "归档日期": _norm(a.get("归档时间"))[:10] or _now()[:10],
                "保管期限": "永久",
                "归档人": a.get("归档人", "归档员"),
                "归档状态": "已归档",
                "备注说明": (
                    f"迁移切换窗口确认归档；回执 {a.get('回执编号', '')}；"
                    f"报告版本 {a.get('报告版本', '')}；签审快照：{a.get('签审状态快照', '')}；"
                    f"图纸：{'、'.join(drawings)}。"
                ),
                "migration_ref": f"archive:{a.get('id')}",
                "报告编号": a.get("报告编号", "R7"),
                "回执编号": a.get("回执编号", ""),
                "报告版本": a.get("报告版本", ""),
                "图纸编号清单": drawings,
                "新增图纸": new_drawings,
            }
        )
        return mirror

    def _upsert_mirror(
        self, rows: list[dict[str, Any]], ref: str, mirror: dict[str, Any]
    ) -> None:
        for i, row in enumerate(rows):
            if row.get("migration_ref") == ref:
                mirror["id"] = row.get("id") or mirror.get("id") or self._next_id(rows)
                rows[i] = mirror
                return
        mirror["id"] = mirror.get("id") or self._next_id(rows)
        rows.append(mirror)

    def _sync_data_archive_mirrors(self, db: Any, doc: dict[str, Any]) -> None:
        rows = store.read(db, ARCHIVE_MODULE)
        by_ref: dict[str, dict[str, Any]] = {
            str(r.get("migration_ref")): r for r in rows if r.get("migration_ref")
        }
        for b in doc.get("backups", []):
            ref = f"backup:{b['id']}"
            mirror = self._backup_mirror(doc, b, by_ref.get(ref))
            self._upsert_mirror(rows, ref, mirror)
        for a in doc.get("archives", []):
            ref = f"archive:{a['id']}"
            mirror = self._archive_mirror(a, by_ref.get(ref))
            self._upsert_mirror(rows, ref, mirror)
        db.execute(
            "UPDATE modules SET records=? WHERE name=?",
            (json.dumps(rows, ensure_ascii=False), ARCHIVE_MODULE),
        )

    # ------------------------------------------------------------------
    # 解析与材料展开
    # ------------------------------------------------------------------
    def find_backup(self, doc: dict[str, Any], ref: Any) -> dict[str, Any] | None:
        text = _norm(ref)
        if text == "":
            return None
        if str(text).isdigit():
            found = next((b for b in doc["backups"] if int(b["id"]) == int(text)), None)
            if found:
                return found
        return next(
            (
                b
                for b in doc["backups"]
                if b.get("备份编号") == text
                or b.get("原借阅号") == text
                or str(b.get("id")) == text
            ),
            None,
        )

    def find_version(self, doc: dict[str, Any], ref: Any) -> dict[str, Any] | None:
        text = _norm(ref)
        if str(text).isdigit():
            found = next((v for v in doc["versions"] if int(v["id"]) == int(text)), None)
            if found:
                return found
        return next(
            (
                v
                for v in doc["versions"]
                if v.get("版本号") == text or v.get("报告编号") == text or str(v.get("id")) == text
            ),
            None,
        )

    def find_receipt(self, doc: dict[str, Any], ref: Any) -> dict[str, Any] | None:
        text = _norm(ref)
        for r in doc.get("receipts", []):
            if str(r.get("id")) == text or r.get("回执编号") == text:
                return r
        for a in doc.get("archives", []):
            if a.get("回执编号") == text or str(a.get("id")) == text:
                return self._archive_receipt_view(a)
        return None

    @staticmethod
    def _version_by_id(doc: dict[str, Any], version_id: Any) -> dict[str, Any] | None:
        return next((v for v in doc["versions"] if v.get("id") == version_id), None)

    @staticmethod
    def _receipt_by_code(doc: dict[str, Any], code: str | None) -> dict[str, Any] | None:
        if not code:
            return None
        return next((r for r in doc.get("receipts", []) if r.get("回执编号") == code), None)

    def _materials_for_backup(self, doc: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        receipt = self._receipt_by_code(doc, b.get("回执编号") or b.get("补交回执号"))
        version = (
            self._version_by_id(doc, b.get("绑定版本id"))
            if b.get("绑定版本id") is not None
            else None
        )
        drawings: list[str] = []
        materials: list[dict[str, Any]] = []
        source = "catalog_only"
        if receipt is not None and receipt.get("图纸编号清单"):
            drawings = list(receipt.get("图纸编号清单", []))
            materials = list(receipt.get("材料明细", []))
            source = "archive_receipt"
        elif version is not None:
            drawings = list(version.get("图纸编号清单", []))
            materials = [
                {"名称": f"{d} 图纸", "类型": "图纸", "数量": 1, "单位": "张"} for d in drawings
            ]
            materials.append(
                {
                    "名称": f"{version.get('版本名称', version.get('版本号'))} 报告正文",
                    "类型": "报告正文",
                    "数量": 1,
                    "单位": "册",
                }
            )
            source = "bound_version"
        elif b.get("补交图纸编号"):
            drawings = [b["补交图纸编号"]]
            materials = [
                {"名称": f"补交原始图纸 {b['补交图纸编号']}", "类型": "图纸", "数量": 1, "单位": "张"}
            ]
            source = "supplemented_drawing"
        else:
            materials = [
                {
                    "名称": "旧库备份包（迁移目录仅登记报告号 R7）",
                    "类型": "档案盒",
                    "数量": 1,
                    "单位": "盒",
                    "说明": "版本出处无法确证，材料清单待核",
                }
            ]
        return {
            "图纸编号清单": drawings,
            "材料明细": materials,
            "材料来源": source,
            "报告版本": (version or {}).get("版本号") or b.get("绑定版本号") or "",
        }

    def backup_dto(self, doc: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        view = dict(b)
        resolved = self._materials_for_backup(doc, b)
        view.update(
            {
                "图纸编号清单": resolved["图纸编号清单"],
                "材料明细": resolved["材料明细"],
                "材料来源": resolved["材料来源"],
                "报告版本": resolved["报告版本"] or b.get("绑定版本号") or "",
                "interface": "migration_new",
            }
        )
        return view

    @staticmethod
    def receipt_dto(doc: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
        view = dict(r)
        drawings = list(r.get("图纸编号清单", []))
        # 同时给出叙事中使用的键名，方便旧客户端/验收核对真实报告材料。
        view["实际关联的历史图纸"] = drawings
        view["历史图纸"] = drawings
        view["interface"] = "legacy"
        view["interface_mode"] = doc.get("interface", {}).get("mode", "cutover")
        return view

    @staticmethod
    def _archive_receipt_view(a: dict[str, Any]) -> dict[str, Any]:
        drawings = list(a.get("图纸编号清单", []))
        return {
            "id": f"archive-{a.get('id')}",
            "回执编号": a.get("回执编号"),
            "回执类型": "新版归档回执（切换窗口）",
            "状态": "有效",
            "关联归档id": a.get("id"),
            "报告编号": a.get("报告编号"),
            "当时报告编号": a.get("报告编号"),
            "当时报告版本": a.get("报告版本"),
            "版本名称": a.get("版本名称"),
            "归档时间": a.get("归档时间"),
            "归档人": a.get("归档人"),
            "接收库": "新版归档库（迁移切换窗口）",
            "图纸编号清单": drawings,
            "实际关联的历史图纸": drawings,
            "历史图纸": drawings,
            "新增图纸": a.get("新增图纸", []),
            "材料明细": a.get("材料明细", []),
            "核对说明": a.get("回执说明", ""),
        }

    @staticmethod
    def archive_dto(a: dict[str, Any]) -> dict[str, Any]:
        view = dict(a)
        view["回执视图"] = ArchiveMigrationService._archive_receipt_view(a)
        return view

    # ------------------------------------------------------------------
    # 切换窗口总览
    # ------------------------------------------------------------------
    def window_bundle(self, report_no: str | None = None) -> dict[str, Any]:
        doc = self.load_doc()
        report_no = _norm(report_no) or doc["window"].get("report_no", "R7")
        versions = [v for v in doc["versions"] if v.get("报告编号") == report_no]
        backups = [b for b in doc["backups"] if b.get("报告编号") == report_no]
        receipts = [r for r in doc["receipts"] if r.get("报告编号") == report_no]
        archives = [a for a in doc["archives"] if a.get("报告编号") == report_no]
        pending = [b for b in backups if b.get("核验状态") == VERIFY_PENDING]
        confirmed = [b for b in backups if b.get("核验状态") == VERIFY_CONFIRMED]
        checked_out = [b for b in backups if b.get("核验状态") == VERIFY_CHECKED_OUT]
        new_version = next((v for v in versions if v.get("版本来源") == "new_signoff"), None)
        return {
            "ok": True,
            "report_no": report_no,
            "window": doc["window"],
            "interface": doc["interface"],
            "new_report": new_version,
            "recorded_versions": versions,
            "backups": [self.backup_dto(doc, b) for b in backups],
            "receipts": [self.receipt_dto(doc, r) for r in receipts],
            "archives": [self.archive_dto(a) for a in archives],
            "events": list(reversed(doc.get("events", []))),
            "summary": {
                "same_report_backup_total": len(backups),
                "pending_verify": len(pending),
                "confirmed": len(confirmed),
                "checked_out": len(checked_out),
                "recorded_versions": len(versions),
                "new_archives": len(archives),
                "pending_codes": [b["备份编号"] for b in pending],
                "confirmed_codes": [b["备份编号"] for b in confirmed + checked_out],
            },
            "uniqueness_rule": (
                "库管补交的原始图纸编号必须恰好归属一个「已归档」记录版本，"
                "且未被其他备份占用，方可补确认。"
            ),
        }

    def interface_status(self) -> dict[str, Any]:
        doc = self.load_doc()
        return {"ok": True, "interface": doc["interface"], "mode": doc["interface"]["mode"]}

    def switch_mode(
        self, mode: str | None, operator: str = "库管", reason: str | None = None
    ) -> dict[str, Any]:
        canonical = MODE_ALIASES.get(_norm(mode))
        if canonical is None:
            return _fail(
                "unknown_interface_mode",
                f"未知接口模式：{mode}（支持 legacy/cutover/new 或 恢复旧接口/切换窗口/新接口）",
            )
        with self._txn() as db:
            doc = self._read_doc(db)
            interface = doc["interface"]
            previous = interface.get("mode")
            interface["mode"] = canonical
            interface["label"] = MODE_LABELS[canonical]
            interface["restored_old_interface"] = canonical == "legacy"
            interface["last_switch_at"] = _now()
            interface["last_switch_reason"] = reason or f"{operator} 执行接口切换：{previous} -> {canonical}"
            if canonical == "legacy":
                message = "已恢复旧接口：旧客户端可继续按报告号查询原档案与归档回执中的真实材料。"
                event_type = "interface_rollback"
            elif canonical == "new":
                message = "已切换到新迁移接口；旧接口兼容查询仍保持可用。"
                event_type = "interface_switch_new"
            else:
                message = "已置于新旧并行切换窗口：旧备份查询与新签审归档同窗办理。"
                event_type = "window_cutover"
            self._add_event(doc, event_type, message, operator)
            self._commit_doc(db, doc)
        return {"ok": True, "message": message, "code": f"mode_{canonical}", "interface": interface}

    # ------------------------------------------------------------------
    # 旧接口（旧客户端兼容层）
    # ------------------------------------------------------------------
    def legacy_by_report(self, report_no: str) -> dict[str, Any]:
        doc = self.load_doc()
        report_no = _norm(report_no) or "R7"
        items: list[dict[str, Any]] = []
        for b in doc["backups"]:
            if b.get("报告编号") != report_no:
                continue
            dto = self.backup_dto(doc, b)
            items.append(
                {
                    "id": b["id"],
                    "record_type": "old_backup",
                    "status": b.get("核验状态", VERIFY_PENDING),
                    "核验状态": b.get("核验状态", VERIFY_PENDING),
                    "归档对象": report_no,
                    "报告编号": report_no,
                    "备份编号": b.get("备份编号"),
                    "原借阅号": b.get("原借阅号"),
                    "报告版本": dto.get("报告版本") or b.get("绑定版本号") or "",
                    "回执编号": b.get("回执编号") or b.get("补交回执号") or "",
                    "库位": b.get("库位"),
                    "出处状态": b.get("出处状态"),
                    "图纸编号清单": dto.get("图纸编号清单", []),
                    "材料明细": dto.get("材料明细", []),
                    "材料来源": dto.get("材料来源"),
                    "查询接口": "legacy:/api/legacy/archive/by-report/{报告号}",
                }
            )
        for a in doc["archives"]:
            if a.get("报告编号") != report_no:
                continue
            items.append(
                {
                    "id": a["id"],
                    "record_type": "cutover_archive",
                    "status": "已归档",
                    "核验状态": "已归档",
                    "归档对象": report_no,
                    "报告编号": report_no,
                    "备份编号": None,
                    "原借阅号": None,
                    "报告版本": a.get("报告版本"),
                    "回执编号": a.get("回执编号"),
                    "库位": "新版归档库（迁移切换窗口）",
                    "出处状态": "切换窗口已确认归档",
                    "图纸编号清单": a.get("图纸编号清单", []),
                    "材料明细": a.get("材料明细", []),
                    "材料来源": "cutover_archive_receipt",
                    "查询接口": "legacy:/api/legacy/archive/by-report/{报告号}",
                }
            )
        return {
            "ok": True,
            "interface": "legacy",
            "interface_mode": doc["interface"].get("mode", "cutover"),
            "report_no": report_no,
            "query": "旧客户端按报告号查询原档案",
            "total": len(items),
            "items": items,
        }

    def legacy_backup_detail(self, backup_ref: str) -> dict[str, Any]:
        doc = self.load_doc()
        b = self.find_backup(doc, backup_ref)
        if b is None:
            raise MigrationError("backup_not_found", f"旧接口未查询到备份：{backup_ref}", status_code=404)
        dto = self.backup_dto(doc, b)
        dto["ok"] = True
        dto["interface"] = "legacy"
        dto["interface_mode"] = doc["interface"].get("mode", "cutover")
        dto["query_note"] = "旧接口只读详情；重复刷新不会改变核验状态。"
        return dto

    def legacy_receipt(self, receipt_ref: str) -> dict[str, Any]:
        doc = self.load_doc()
        r = self.find_receipt(doc, receipt_ref)
        if r is None:
            raise MigrationError("receipt_not_found", f"未查询到归档回执：{receipt_ref}", status_code=404)
        dto = self.receipt_dto(doc, r)
        dto["ok"] = True
        return dto

    def legacy_borrow_lookup(self, borrow_no: str) -> dict[str, Any]:
        doc = self.load_doc()
        text = _norm(borrow_no)
        b = next((x for x in doc["backups"] if x.get("原借阅号") == text), None)
        if b is None:
            raise MigrationError("borrow_no_not_found", f"原借阅号未对照到备份：{borrow_no}", status_code=404)
        dto = self.backup_dto(doc, b)
        return {
            "ok": True,
            "interface": "legacy",
            "interface_mode": doc["interface"].get("mode", "cutover"),
            "borrow_no": text,
            "backup": dto,
            "actual_backup": self._actual_backup(doc, b) if b.get("核验状态") != VERIFY_PENDING else None,
            "note": "待核备份尚未补确认，不能接出实际备份。"
            if b.get("核验状态") == VERIFY_PENDING
            else "原借阅号对照命中。",
        }

    # ------------------------------------------------------------------
    # 库管补交图纸编号 + 唯一性补确认
    # ------------------------------------------------------------------
    @staticmethod
    def _version_drawing_index(doc: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
        """已记录「已归档」版本中，图纸编号 -> 归属版本列表。"""
        index: dict[str, list[dict[str, Any]]] = {}
        for v in doc["versions"]:
            if v.get("归档状态") != "已归档":
                continue
            for drawing in v.get("图纸编号清单", []):
                index.setdefault(_norm(drawing), []).append(v)
        return index

    def supplement_drawing(
        self,
        backup_ref: Any,
        drawing_no: str | None,
        operator: str = "库管",
        receipt_no: str | None = None,
        remark: str | None = None,
    ) -> dict[str, Any]:
        drawing = _norm(drawing_no)
        if not drawing:
            return _fail("drawing_no_required", "请填写从旧回执补交的原始图纸编号。")
        operator = _norm(operator) or "库管"

        with self._txn() as db:
            doc = self._read_doc(db)
            b = self.find_backup(doc, backup_ref)
            if b is None:
                raise MigrationError("backup_not_found", f"未找到备份：{backup_ref}", status_code=404)

            # 幂等：同一备份已用同一图号补确认
            if b.get("核验状态") in (VERIFY_CONFIRMED, VERIFY_CHECKED_OUT):
                if b.get("补交图纸编号") == drawing:
                    self._add_event(
                        doc,
                        "supplement_idempotent",
                        f"{b['备份编号']} 已按图号 {drawing} 补确认（重复提交，返回既有绑定）。",
                        operator,
                    )
                    self._commit_doc(db, doc)
                    return {
                        "ok": True,
                        "code": "already_confirmed",
                        "message": f"备份 {b['备份编号']} 已按图纸编号 {drawing} 补确认并绑定 {b.get('绑定版本号')}。",
                        "backup": self.backup_dto(doc, b),
                    }
                return _fail(
                    "backup_already_confirmed",
                    f"备份 {b['备份编号']} 已确认绑定 {b.get('绑定版本号')}（图号 {b.get('补交图纸编号')}），"
                    "不能改用其他图号重复确认。",
                    backup=self.backup_dto(doc, b),
                )

            index = self._version_drawing_index(doc)
            owners = index.get(drawing, [])
            occupied_by = [
                x
                for x in doc["backups"]
                if x.get("id") != b["id"]
                and (x.get("补交图纸编号") == drawing or x.get("绑定图纸编号") == drawing)
            ]

            if len(owners) > 1:
                codes = "、".join(f"{v.get('版本号')}({_norm(v.get('归档时间'))[:4]})" for v in owners)
                self._add_event(
                    doc,
                    "supplement_rejected_non_unique",
                    f"{b['备份编号']} 补交图号 {drawing} 被拒：该编号在多个已记录归档版本中出现（{codes}），不满足唯一性。",
                    operator,
                )
                self._commit_doc(db, doc)
                return _fail(
                    "drawing_number_not_unique_in_versions",
                    f"图纸编号 {drawing} 在已记录归档版本中同时归属 {len(owners)} 个版本（{codes}），"
                    "不满足「编号唯一」条件，不能补确认；请按旧回执核对更具体的原始图号。",
                    backup=self.backup_dto(doc, b),
                    owner_versions=[{"id": v["id"], "版本号": v["版本号"]} for v in owners],
                )

            if occupied_by:
                other = occupied_by[0]
                self._add_event(
                    doc,
                    "supplement_rejected_occupied",
                    f"{b['备份编号']} 补交图号 {drawing} 被拒：该编号已用于确认 {other['备份编号']}。",
                    operator,
                )
                self._commit_doc(db, doc)
                return _fail(
                    "drawing_number_already_bound",
                    f"图纸编号 {drawing} 已被同号材料 {other.get('备份编号')} 用于补确认，"
                    "不能重复占用；其他同号待核材料保持待核。",
                    backup=self.backup_dto(doc, b),
                )

            if len(owners) == 0:
                self._add_event(
                    doc,
                    "supplement_rejected_not_recorded",
                    f"{b['备份编号']} 补交图号 {drawing} 被拒：未出现在任何已记录归档版本中。",
                    operator,
                )
                self._commit_doc(db, doc)
                return _fail(
                    "drawing_number_not_recorded_in_versions",
                    f"图纸编号 {drawing} 未在任何已记录归档版本中登记，无法据此唯一绑定版本；"
                    "请填写旧回执上与已记录版本一致的原始图号。",
                    backup=self.backup_dto(doc, b),
                )

            owner = owners[0]
            b["补交图纸编号"] = drawing
            b["绑定图纸编号"] = drawing
            b["核验状态"] = VERIFY_CONFIRMED
            b["status"] = VERIFY_CONFIRMED
            b["pending"] = False
            b["出处状态"] = "已确认（库管凭旧回执补证）"
            b["绑定版本id"] = owner["id"]
            b["绑定版本号"] = owner["版本号"]
            b["确认方式"] = "库管凭旧回执补交原始图纸编号 + 版本唯一性校验"
            b["确认人"] = operator
            b["确认时间"] = _now()
            b["补交回执号"] = receipt_no or (b.get("旧回执") or {}).get("回执编号")
            self._add_event(
                doc,
                "backup_supplement_confirmed",
                f"库管 {operator} 为 {b['备份编号']} 补交原始图纸编号 {drawing}；"
                f"该编号在已记录归档版本中唯一归属 {owner['版本号']}，补确认通过。",
                operator,
            )
            self._commit_doc(db, doc)

        return {
            "ok": True,
            "code": "supplement_confirmed",
            "message": (
                f"图纸编号 {drawing} 在已记录归档版本中唯一归属 {owner['版本号']}，"
                f"备份 {b['备份编号']} 已补确认并绑定当时报告版本；可凭原借阅号接出实际备份。"
            ),
            "backup": self.backup_dto(self.load_doc(), b),
            "bound_version": owner,
        }

    # ------------------------------------------------------------------
    # 原借阅号对照接出实际备份
    # ------------------------------------------------------------------
    def _actual_backup(self, doc: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
        resolved = self._materials_for_backup(doc, b)
        return {
            "备份编号": b.get("备份编号"),
            "原借阅号": b.get("原借阅号"),
            "报告编号": b.get("报告编号"),
            "报告版本": resolved["报告版本"] or b.get("绑定版本号"),
            "回执编号": b.get("回执编号") or b.get("补交回执号") or "",
            "库位": b.get("库位"),
            "备份批次": b.get("备份批次"),
            "图纸编号清单": resolved["图纸编号清单"],
            "材料清单": resolved["材料明细"],
            "材料来源": resolved["材料来源"],
            "核对结果": "原借阅号对照一致，已接出实际备份",
        }

    def retrieve_backup(
        self,
        backup_ref: Any,
        borrow_no: str | None,
        operator: str = "库管",
    ) -> dict[str, Any]:
        borrow = _norm(borrow_no)
        if not borrow:
            return _fail("borrow_no_required", "请输入原借阅号进行对照接出。")
        operator = _norm(operator) or "库管"

        with self._txn() as db:
            doc = self._read_doc(db)
            b = self.find_backup(doc, backup_ref)
            if b is None:
                raise MigrationError("backup_not_found", f"未找到备份：{backup_ref}", status_code=404)

            if b.get("核验状态") == VERIFY_PENDING:
                self._add_event(
                    doc,
                    "retrieve_blocked_pending",
                    f"接出被阻止：{b['备份编号']} 仍处待核，未补确认，不能接出实际备份；其他同号待核材料保持待核。",
                    operator,
                )
                self._commit_doc(db, doc)
                return _fail(
                    "backup_still_pending",
                    f"备份 {b['备份编号']} 出处仍待核，须先凭旧回执补交唯一图纸编号并补确认，才能用原借阅号接出。",
                    backup=self.backup_dto(doc, b),
                )

            expected = _norm(b.get("原借阅号"))
            if borrow != expected:
                self._add_event(
                    doc,
                    "retrieve_borrow_mismatch",
                    f"接出对照失败：输入借阅号 {borrow} 与 {b['备份编号']} 原借阅号 {expected} 不一致。",
                    operator,
                )
                self._commit_doc(db, doc)
                return _fail(
                    "borrow_no_mismatch",
                    f"原借阅号对照不一致：输入「{borrow}」，该备份登记的原借阅号为「{expected}」。",
                    expected_borrow_no=expected,
                )

            already_out = b.get("核验状态") == VERIFY_CHECKED_OUT
            b["核验状态"] = VERIFY_CHECKED_OUT
            b["status"] = VERIFY_CHECKED_OUT
            b["pending"] = False
            b["接出人"] = operator
            b["接出时间"] = b.get("接出时间") or _now()
            actual = self._actual_backup(doc, b)
            self._add_event(
                doc,
                "backup_checked_out" if not already_out else "backup_checked_out_repeat",
                f"原借阅号 {expected} 对照一致，{b['备份编号']} 实际备份已接出"
                f"（{len(actual['图纸编号清单'])} 张图纸）。",
                operator,
            )
            self._commit_doc(db, doc)

        fresh = self.load_doc()
        fresh_b = self.find_backup(fresh, b["id"])
        return {
            "ok": True,
            "code": "backup_checked_out",
            "message": f"原借阅号 {borrow} 对照一致，已接出 {b['备份编号']} 的实际备份（{actual['报告版本']}）。",
            "backup": self.backup_dto(fresh, fresh_b),
            "actual_backup": actual,
        }

    # ------------------------------------------------------------------
    # 新窗口确认归档新版 R7（明确版本 + 图纸），出具回执并落库
    # ------------------------------------------------------------------
    def archive_new_report(
        self,
        report_no: str = "R7",
        operator: str = "归档员",
        remark: str | None = None,
    ) -> dict[str, Any]:
        report_no = _norm(report_no) or "R7"
        operator = _norm(operator) or "归档员"

        with self._txn() as db:
            doc = self._read_doc(db)
            version = next(
                (
                    v
                    for v in doc["versions"]
                    if v.get("报告编号") == report_no and v.get("版本来源") == "new_signoff"
                ),
                None,
            )
            if version is None:
                version = next(
                    (
                        v
                        for v in doc["versions"]
                        if v.get("报告编号") == report_no and v.get("归档状态") != "已归档"
                    ),
                    None,
                )
            if version is None:
                raise MigrationError(
                    "new_version_not_found",
                    f"切换窗口未找到报告号 {report_no} 的新版记录。",
                    status_code=404,
                )

            explicit_version = _norm(version.get("版本号"))
            drawings = [_norm(d) for d in version.get("图纸编号清单", []) if _norm(d)]
            if not explicit_version or not drawings:
                return _fail(
                    "new_version_not_explicit",
                    f"新版 {report_no} 缺少明确报告版本号或图纸清单，不能归档确认。",
                )

            existing = next(
                (
                    a
                    for a in doc["archives"]
                    if a.get("报告编号") == report_no and a.get("报告版本") == explicit_version
                ),
                None,
            )
            if existing is not None:
                self._add_event(
                    doc,
                    "new_archive_idempotent",
                    f"新版 {explicit_version} 此前已归档（回执 {existing['回执编号']}），重复确认返回既有回执与原件。",
                    operator,
                )
                self._commit_doc(db, doc)
                return {
                    "ok": True,
                    "code": "already_archived",
                    "message": (
                        f"新版 {explicit_version} 已在切换窗口归档，回执 {existing['回执编号']} "
                        "仍可在旧接口核对原件。"
                    ),
                    "archive": self.archive_dto(existing),
                    "receipt": self._archive_receipt_view(existing),
                }

            seq = len(doc.get("archives", [])) + 1
            receipt_no = f"HZ-{report_no}-2026-{seq:03d}"
            now = _now()
            materials = [
                {
                    "名称": f"{version.get('版本名称', explicit_version)} 报告正文",
                    "类型": "报告正文",
                    "数量": 1,
                    "单位": "册",
                }
            ]
            for d in drawings:
                tag = "（新增图纸）" if d in version.get("新增图纸", []) else ""
                materials.append({"名称": f"{d} 图纸{tag}", "类型": "图纸", "数量": 1, "单位": "张"})
            materials.append({"名称": "签审意见及附件", "类型": "附件", "数量": 1, "单位": "套"})

            archive = {
                "id": max((int(a.get("id", 0)) for a in doc.get("archives", [])), default=0) + 1,
                "回执编号": receipt_no,
                "报告编号": report_no,
                "报告版本": explicit_version,
                "版本名称": version.get("版本名称", ""),
                "版本来源": "new_signoff",
                "归档时间": now,
                "归档日期": now[:10],
                "归档人": operator,
                "签审状态快照": version.get("签审状态", ""),
                "当前签审环节": version.get("当前签审环节", ""),
                "图纸编号清单": drawings,
                "新增图纸": list(version.get("新增图纸", [])),
                "材料明细": materials,
                "材料来源": "new_cutover_archive",
                "归档窗口": doc["window"].get("key"),
                "interface_mode_at_archive": doc["interface"].get("mode", "cutover"),
                "answered_via": "migration_new_window",
                "回执说明": (
                    f"切换窗口确认归档 {explicit_version}（{version.get('版本名称', '')}）；"
                    f"含新增图纸 {'、'.join(version.get('新增图纸', [])) or '无'}；"
                    "回执所载图纸即归档具体原件材料，旧客户端可凭回执核对。"
                ),
                "status": "已归档",
                "pending": False,
                "abnormal": False,
                "remark": remark,
            }
            doc.setdefault("archives", []).append(archive)

            version["归档状态"] = "已归档"
            version["status"] = "已归档"
            version["归档回执号"] = receipt_no
            version["归档时间"] = now
            self._add_event(
                doc,
                "new_version_archived",
                f"新窗口确认归档 {report_no} 不同版本 {explicit_version}（图纸 {len(drawings)} 张，"
                f"新增 {'、'.join(version.get('新增图纸', []))}），出具回执 {receipt_no}；"
                "旧库同号待核老包不受影响。",
                operator,
            )
            self._commit_doc(db, doc)

        return {
            "ok": True,
            "code": "new_archive_confirmed",
            "message": (
                f"新版 {explicit_version} 已在同一切换窗口确认归档，回执 {receipt_no}；"
                "切换/回滚恢复旧接口后，仍可按报告号 R7 与回执查到上述具体图纸材料。"
            ),
            "archive": self.archive_dto(archive),
            "receipt": self._archive_receipt_view(archive),
        }


service = ArchiveMigrationService()
