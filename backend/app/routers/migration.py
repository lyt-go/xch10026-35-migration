"""R7 历史报告号迁移切换路由。

路由分两组，全部挂在 ``/api`` 前缀下，并在 ``app.routers`` 中先于通用资源路由注册，
避免被 ``GET /api/{module}/{entry_id}`` 抢占：

新切换窗口接口（新版）：
  GET  /api/migration/window                         同一切换窗口聚合（旧备份+新签审）
  GET  /api/migration/interface/status               当前接口模式
  POST /api/migration/interface/switch               切换 legacy/cutover/new
  POST /api/migration/rollback                       恢复旧接口（回滚）别名
  GET  /api/migration/versions[/{ref}]               已记录归档版本
  GET  /api/migration/backups[?report_no=&verify_status=]
  GET  /api/migration/backups/{ref}                  备份详情（新窗口视图）
  POST /api/migration/backups/{ref}/supplement       库管补交原始图纸编号（唯一校验+补确认）
  POST /api/migration/backups/{ref}/retrieve        原借阅号对照接出实际备份
  POST /api/migration/backups/{ref}/actions          中文动作分派（补交/补确认/接出/刷新）
  GET  /api/migration/receipts[/{ref}]               归档回执
  POST /api/migration/reports/{report_no}/archive    新窗口确认归档明确版本

旧客户端兼容接口（旧接口，只读优先、永不改变待核状态）：
  GET  /api/legacy/archive/by-report/{report_no}    按报告号查原档案
  GET  /api/legacy/archive/backups/{ref}             旧接口查备份详情（刷新仍待核）
  GET  /api/legacy/archive/receipts/{ref}            从归档回执核对真实历史图纸材料
  GET  /api/legacy/archive/borrow/{borrow_no}        按原借阅号对照查询备份
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.services.archive_migration import MigrationError, service

router = APIRouter(prefix="/api", tags=["归档迁移切换-R7"])


def _call(fn, *args, **kwargs) -> dict[str, Any]:
    try:
        return fn(*args, **kwargs)
    except MigrationError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


# ---------------------------------------------------------------------------
# 切换窗口与接口模式
# ---------------------------------------------------------------------------
@router.get("/migration/window")
def migration_window(report_no: str | None = Query(default=None)) -> dict[str, Any]:
    return service.window_bundle(report_no)


@router.get("/migration/interface/status")
def interface_status() -> dict[str, Any]:
    return service.interface_status()


@router.post("/migration/interface/switch")
def switch_interface(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    mode = body.get("mode") or body.get("target") or body.get("接口模式") or body.get("action")
    return _call(
        service.switch_mode,
        mode,
        str(body.get("operator") or body.get("操作人") or "库管"),
        body.get("reason") or body.get("remark"),
    )


@router.post("/migration/rollback")
def rollback_old_interface(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return service.switch_mode(
        "legacy",
        str(body.get("operator") or "库管"),
        body.get("reason") or "迁移验收：恢复旧接口（回滚），旧客户端继续按报告号查询原件。",
    )


@router.post("/migration/window/actions")
def window_action(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    action = str(body.get("action") or "").strip()
    if action in ("恢复旧接口", "恢复旧接口（回滚）", "回滚", "rollback", "restore"):
        return service.switch_mode("legacy", str(body.get("operator") or "库管"), body.get("remark"))
    if action in ("切到新接口", "切换新接口", "新接口", "new"):
        return service.switch_mode("new", str(body.get("operator") or "库管"), body.get("remark"))
    if action in ("打开切换窗口", "保持切换窗口", "切换窗口", "新旧并行", "cutover"):
        return service.switch_mode("cutover", str(body.get("operator") or "迁移调度"), body.get("remark"))
    if action in ("确认归档", "新签审归档", "确认新版归档", "归档新版", "archive"):
        return _call(
            service.archive_new_report,
            str(body.get("report_no") or body.get("报告编号") or "R7"),
            str(body.get("operator") or "归档员"),
            body.get("remark"),
        )
    raise HTTPException(
        status_code=400,
        detail={"code": "unknown_window_action", "message": f"切换窗口不支持动作：{action}"},
    )


# ---------------------------------------------------------------------------
# 已记录归档版本
# ---------------------------------------------------------------------------
@router.get("/migration/versions")
def list_versions(report_no: str | None = Query(default=None)) -> dict[str, Any]:
    doc = service.load_doc()
    versions = doc["versions"]
    if report_no:
        versions = [v for v in versions if v.get("报告编号") == report_no]
    return {"ok": True, "total": len(versions), "items": versions}


@router.get("/migration/versions/{version_ref}")
def get_version(version_ref: str) -> dict[str, Any]:
    doc = service.load_doc()
    version = service.find_version(doc, version_ref)
    if version is None:
        raise HTTPException(status_code=404, detail={"code": "version_not_found", "message": f"未找到归档版本：{version_ref}"})
    return {"ok": True, "item": version}


# ---------------------------------------------------------------------------
# 备份包
# ---------------------------------------------------------------------------
@router.get("/migration/backups")
def list_backups(
    report_no: str | None = Query(default=None),
    verify_status: str | None = Query(default=None),
) -> dict[str, Any]:
    doc = service.load_doc()
    backups = doc["backups"]
    if report_no:
        backups = [b for b in backups if b.get("报告编号") == report_no]
    if verify_status:
        backups = [b for b in backups if b.get("核验状态") == verify_status]
    return {"ok": True, "total": len(backups), "items": [service.backup_dto(doc, b) for b in backups]}


@router.get("/migration/backups/{backup_ref}")
def get_backup(backup_ref: str) -> dict[str, Any]:
    doc = service.load_doc()
    b = service.find_backup(doc, backup_ref)
    if b is None:
        raise HTTPException(status_code=404, detail={"code": "backup_not_found", "message": f"未找到备份：{backup_ref}"})
    return service.backup_dto(doc, b)


@router.post("/migration/backups/{backup_ref}/supplement")
def supplement_drawing(backup_ref: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    drawing = (
        body.get("drawing_no")
        or body.get("drawing")
        or body.get("drawing_number")
        or body.get("图纸编号")
        or body.get("原始图纸编号")
    )
    return _call(
        service.supplement_drawing,
        backup_ref,
        drawing,
        str(body.get("operator") or body.get("操作人") or "库管"),
        body.get("receipt_no") or body.get("回执编号"),
        body.get("remark"),
    )


@router.post("/migration/backups/{backup_ref}/retrieve")
def retrieve_backup(backup_ref: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    borrow = body.get("borrow_no") or body.get("borrow_number") or body.get("原借阅号") or body.get("借阅号")
    return _call(
        service.retrieve_backup,
        backup_ref,
        borrow,
        str(body.get("operator") or body.get("操作人") or "库管"),
    )


@router.post("/migration/backups/{backup_ref}/actions")
def backup_action(backup_ref: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    action = str(body.get("action") or "").strip()
    supplement_actions = {
        "补交图纸编号",
        "补交原始图纸编号",
        "补交图号",
        "补确认",
        "补交并补确认",
        "supplement",
    }
    retrieve_actions = {"借阅接出", "接出实际备份", "对照接出", "按原借阅号接出", "接出备份", "retrieve"}
    refresh_actions = {"刷新核验", "查询详情", "刷新", "refresh", "detail"}

    if action in supplement_actions:
        drawing = (
            body.get("drawing_no")
            or body.get("drawing")
            or body.get("图纸编号")
            or body.get("原始图纸编号")
        )
        return _call(
            service.supplement_drawing,
            backup_ref,
            drawing,
            str(body.get("operator") or "库管"),
            body.get("receipt_no") or body.get("回执编号"),
            body.get("remark"),
        )
    if action in retrieve_actions:
        borrow = body.get("borrow_no") or body.get("原借阅号") or body.get("借阅号")
        return _call(service.retrieve_backup, backup_ref, borrow, str(body.get("operator") or "库管"))
    if action in refresh_actions:
        return _call(service.legacy_backup_detail, backup_ref)
    raise HTTPException(
        status_code=400,
        detail={"code": "unknown_backup_action", "message": f"备份不支持动作：{action}"},
    )


# ---------------------------------------------------------------------------
# 归档回执
# ---------------------------------------------------------------------------
@router.get("/migration/receipts")
def list_receipts(report_no: str | None = Query(default=None)) -> dict[str, Any]:
    doc = service.load_doc()
    receipts = doc["receipts"]
    if report_no:
        receipts = [r for r in receipts if r.get("报告编号") == report_no]
    return {"ok": True, "total": len(receipts), "items": [service.receipt_dto(doc, r) for r in receipts]}


@router.get("/migration/receipts/{receipt_ref}")
def get_receipt(receipt_ref: str) -> dict[str, Any]:
    return _call(service.legacy_receipt, receipt_ref)


# ---------------------------------------------------------------------------
# 新窗口归档新版报告
# ---------------------------------------------------------------------------
@router.post("/migration/reports/{report_no}/archive")
def archive_new_report(report_no: str, body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return _call(
        service.archive_new_report,
        report_no,
        str(body.get("operator") or body.get("归档人") or "归档员"),
        body.get("remark"),
    )


# ---------------------------------------------------------------------------
# 旧客户端兼容接口（旧接口）
# ---------------------------------------------------------------------------
@router.get("/legacy/archive/by-report/{report_no}")
def legacy_by_report(report_no: str) -> dict[str, Any]:
    return service.legacy_by_report(report_no)


@router.get("/legacy/archive/backups/{backup_ref}")
def legacy_backup_detail(backup_ref: str) -> dict[str, Any]:
    return _call(service.legacy_backup_detail, backup_ref)


@router.get("/legacy/archive/receipts/{receipt_ref}")
def legacy_receipt(receipt_ref: str) -> dict[str, Any]:
    return _call(service.legacy_receipt, receipt_ref)


@router.get("/legacy/archive/borrow/{borrow_no}")
def legacy_borrow_lookup(borrow_no: str) -> dict[str, Any]:
    return _call(service.legacy_borrow_lookup, borrow_no)
