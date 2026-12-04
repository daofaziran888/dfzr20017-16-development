"""送审副本专用路由：放映授权登记/撤回、送审副本建档/送审/下载/核销。

与通用资源路由分开，是因为副本的状态流转涉及授权快照、场次级联和许可回写，
路由层只做参数解析和 HTTP 状态码映射，业务判断全部在领域服务内。
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.schemas import (
    ActionPayload,
    ActionResult,
    ScreeningCopyDraftPayload,
    ScreeningLicensePayload,
    ScreeningRedeemPayload,
)
from app.services.screening_license import ScreeningLicenseService
from app.services.screening_copy import screening_copy_service

router = APIRouter(prefix="/api/screening", tags=["送审副本"])

license_service = ScreeningLicenseService()


# ---- 放映授权 ----

@router.get("/licenses")
def list_licenses(status: str | None = None):
    """放映授权名单：场务核实本场片段、许可经办人跟踪待办授权。"""
    items, total = license_service.list_entries(status=status, page=1, size=10_000)
    return {"items": items, "total": total, "page": 1, "size": total}


@router.post("/licenses", response_model=ActionResult)
def create_license(payload: ScreeningLicensePayload) -> ActionResult:
    entry, missing = license_service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message="放映授权已登记（待办授权）", entry=entry)


@router.post("/licenses/{license_id}/actions", response_model=ActionResult)
def license_action(license_id: int, payload: ActionPayload) -> ActionResult:
    action = payload.action.strip()
    if action == "撤回授权":
        # 先守卫状态，再执行级联，避免授权已撤回时重复改写副本。
        entry, message = license_service.run_action(license_id, action)
        if entry is None:
            return ActionResult(ok=False, message=message)
        cascade = screening_copy_service.revoke_license(
            license_id, reason=payload.remark
        )
        return ActionResult(
            ok=True,
            message=f"放映授权已撤回；{cascade}",
            entry=license_service.get_entry(license_id),
        )
    entry, message = license_service.run_action(license_id, action)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ---- 可放映送审副本 ----

@router.get("/copies")
def list_copies(status: str | None = None):
    """送审副本台账：按状态查看草案、可放映、已核销与已失效副本。"""
    items, total = screening_copy_service.list_entries(status=status, page=1, size=10_000)
    return {"items": items, "total": total, "page": 1, "size": total}


@router.get("/copies/{entry_id}")
def get_copy(entry_id: int):
    entry = screening_copy_service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"送审副本 {entry_id} 不存在或已归档")
    return entry


@router.post("/copies", response_model=ActionResult)
def create_copy_draft(payload: ScreeningCopyDraftPayload) -> ActionResult:
    entry, missing, warning = screening_copy_service.create_draft(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    if entry is None:
        return ActionResult(ok=False, message=warning or "送审副本建档失败")
    message = "送审草案已建立，按场次逐段固化授权范围"
    if warning:
        message += f"；{warning}"
    return ActionResult(ok=True, message=message, entry=entry)


@router.post("/copies/{entry_id}/issue", response_model=ActionResult)
def issue_copy(entry_id: int) -> ActionResult:
    entry, message = screening_copy_service.issue(entry_id)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.post("/copies/{entry_id}/redeem", response_model=ActionResult)
def redeem_copy(entry_id: int, payload: ScreeningRedeemPayload) -> ActionResult:
    entry, message = screening_copy_service.redeem(entry_id, payload.values)
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/copies/{entry_id}/export")
def export_copy(entry_id: int):
    content, filename, error = screening_copy_service.export_csv(entry_id)
    if error:
        raise HTTPException(status_code=409, detail=error)
    # 文件名可能含中文，ASCII 回退名 + RFC 5987 filename* 兼容各浏览器。
    ascii_name = f"screening_copy_{entry_id}.csv"
    disposition = (
        f"attachment; filename=\"{ascii_name}\"; "
        f"filename*=UTF-8''{quote(filename)}"
    )
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )


# ---- 场务按送审号下载（断网重取入口） ----

@router.get("/document")
def fetch_document(review_no: str, session: str):
    """按送审号+展演场次取送审文件；重取认出原许可范围或得到明确失效原因。"""
    document, status_code, error = screening_copy_service.fetch_document(
        review_no.strip(), session.strip()
    )
    if error:
        raise HTTPException(status_code=status_code, detail=error)
    return document
