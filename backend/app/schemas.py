"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class ScreeningLicensePayload(BaseModel):
    """放映授权登记：按送审号、展演场次和影像片段逐段登记。"""
    values: dict[str, Any] = Field(default_factory=dict)


class ScreeningCopyDraftPayload(BaseModel):
    """可放映送审副本建草案：一场次一送审号一份副本。"""
    values: dict[str, Any] = Field(default_factory=dict)


class ScreeningRedeemPayload(BaseModel):
    """核销送审副本：场务在展演活动确认实际放映段后提交。"""
    values: dict[str, Any] = Field(default_factory=dict)
