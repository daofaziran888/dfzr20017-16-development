"""放映授权领域服务：许可经办人按展演场次逐段登记影像授权。

授权与场次绑定，可放映送审副本只能引用「授权有效」且同场次、同送审号的片段；
「撤回授权」会级联处理所有引用该授权的送审副本（见 screening_copy 服务）。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ScreeningLicenseService(BaseModuleService):
    MODULE = "screening_license"
    ENTITY = "放映授权"
    OPERATION_TERM = "登记授权"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "送审号", "展演场次", "记录影像", "影像片段", "存储位置",
        "许可经办人", "授权依据", "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["送审号", "展演场次", "记录影像", "影像片段"]
    STATUS_ORDER = ["待办授权", "授权有效", "已撤回"]
    ACTION_RULES = {"授予许可": "授权有效", "撤回授权": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回授权"]

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = "待办授权"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["已用许可副本"] = []
        rows.append(entry)
        return entry, []

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = self.find(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        if action == "授予许可" and entry["status"] != "待办授权":
            return None, "只有待办授权可以授予许可"
        if action == "撤回授权":
            # 撤回的级联由路由层调用 ScreeningCopyService.revoke_license 统一完成，
            # 这里只做状态守卫，已撤回的授权不能重复撤回。
            if entry["status"] == "已撤回":
                return None, "该放映授权已撤回，不能重复撤回"
        entry["status"] = target
        entry["pending"] = target == "待办授权"
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    # ---- 供送审副本服务使用的领域查询 ----

    def find(self, entry_id: int) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(self.MODULE) if row["id"] == entry_id),
            None,
        )

    def valid_licenses(self, review_no: str, session: str, record: str) -> list[dict[str, Any]]:
        """同送审号、同场次、同影像且当前授权有效的片段。"""
        return [
            row for row in store.rows(self.MODULE)
            if row.get("送审号") == review_no
            and row.get("展演场次") == session
            and row.get("记录影像") == record
            and row.get("status") == "授权有效"
        ]
