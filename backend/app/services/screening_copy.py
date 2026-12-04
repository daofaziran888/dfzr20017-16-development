"""可放映送审副本领域服务：场务下载送审、现场核销、撤回归档的全流程。

核心不变量：
1. 副本按「送审号 + 展演场次」唯一，快照只收录同场次且授权有效的片段；
2. 未获准片段只能进入待续办清单，且任何对外文件（JSON/CSV）都不携带其存储位置；
3. 授权撤回按场次级联：可放映副本移除片段并提升版本号，全部撤完则副本失效并写明原因；
   已核销副本冻结当时获准片段，撤回只留痕不改快照；
4. 其他场次（如周日场）新增的授权永远不会进入本副本，快照始终按本场次过滤；
5. 送审草案、已失效副本不能核销；核销必须关联已确认的展演活动并回写每段已用许可。
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from typing import Any

from app.store import store

COPY_MODULE = "screening_copy"
LICENSE_MODULE = "screening_license"
EXHIBITION_MODULE = "exhibition"

COPY_STATUSES = ["送审草案", "可放映", "已核销", "已失效"]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _snapshot_clip(license_row: dict[str, Any]) -> dict[str, Any]:
    """授权片段快照：固化许可 id 与存储位置，供场务按单放映。"""
    return {
        "license_id": license_row["id"],
        "记录影像": license_row.get("记录影像", ""),
        "影像片段": license_row.get("影像片段", ""),
        "存储位置": license_row.get("存储位置", ""),
        "许可经办人": license_row.get("许可经办人", ""),
        "授权依据": license_row.get("授权依据", ""),
        "授权状态": "授权有效",
        "许可版本": license_row.get("生效版本", ""),
    }


def _pending_clip(license_row: dict[str, Any]) -> dict[str, Any]:
    """待续办片段：列明待办授权，但刻意不携带存储位置，防止未获准位置外泄。"""
    return {
        "license_id": license_row["id"],
        "记录影像": license_row.get("记录影像", ""),
        "影像片段": license_row.get("影像片段", ""),
        "授权状态": license_row.get("status", "待办授权"),
        "续办原因": "该片段尚未取得本场次放映授权，待续办授权后另行送审",
    }


class ScreeningCopyService:
    MODULE = COPY_MODULE
    ENTITY = "可放映送审副本"
    LIST_FIELDS = [
        "送审号", "展演场次", "记录影像", "展演活动", "场务",
        "登记编号", "负责人", "生效版本", "备注说明",
    ]
    REQUIRED_FIELDS = ["送审号", "展演场次", "记录影像"]
    STATUS_ORDER = COPY_STATUSES

    # ---- 查询 ----

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(COPY_MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return [self._decorate(row) for row in rows[start:start + size]], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        row = store.find(COPY_MODULE, entry_id)
        return self._decorate(row) if row else None

    def _decorate(self, row: dict[str, Any]) -> dict[str, Any]:
        view = dict(row)
        view["获准片段数"] = len(row.get("获准片段", []))
        view["待续办片段数"] = len(row.get("待续办片段", []))
        return view

    def _find(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(COPY_MODULE, entry_id)

    def _find_by_review(self, review_no: str, session: str) -> dict[str, Any] | None:
        return next(
            (row for row in store.rows(COPY_MODULE)
             if row.get("送审号") == review_no and row.get("展演场次") == session),
            None,
        )

    # ---- 草案与送审 ----

    def create_draft(
        self, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, list[str], str | None]:
        """按送审号+场次建送审草案，逐段固化本场次授权范围。

        返回 (entry, missing, warning)。
        """
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing, None
        review_no = str(values["送审号"]).strip()
        session = str(values["展演场次"]).strip()
        record = str(values["记录影像"]).strip()

        with store.edit(COPY_MODULE):
            if self._find_by_review(review_no, session) is not None:
                return None, [], f"送审号「{review_no}」在{session}已存在送审副本，不能重复建档"

            licenses = self._session_licenses(review_no, session, record)
            entry = {
                "id": _next_id(store.rows(COPY_MODULE)),
                "送审号": review_no,
                "展演场次": session,
                "记录影像": record,
                "展演活动": values.get("展演活动", ""),
                "场务": values.get("场务", ""),
                "登记编号": values.get("登记编号", ""),
                "负责人": values.get("负责人", ""),
                "生效版本": "v1",
                "备注说明": values.get("备注说明", ""),
                "status": "送审草案",
                "pending": True,
                "abnormal": False,
                "许可版本号": 1,
                "获准片段": [_snapshot_clip(row) for row in licenses if row["status"] == "授权有效"],
                "待续办片段": [_pending_clip(row) for row in licenses if row["status"] != "授权有效"],
                "范围变更记录": [],
                "失效原因": None,
                "展演确认": None,
                "核销时间": None,
                "已用许可": [],
                "建档时间": _now(),
                "送审时间": None,
            }
            store.rows(COPY_MODULE).append(entry)
            warning = None
            if not entry["获准片段"]:
                warning = "本场次暂无授权有效片段，副本停留在送审草案，需续办授权后再送审"
            return self._decorate(entry), [], warning

    def issue(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """送审通过：重取本场次最新授权刷新快照，生成可放映送审副本。"""
        with store.edit(COPY_MODULE):
            entry = self._find(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if entry["status"] != "送审草案":
                return None, f"当前状态「{entry['status']}」不能送审，只有送审草案可送审"
            self._resnapshot(entry, reason="送审通过，按本场次当前有效授权生成可放映副本")
            if not entry["获准片段"]:
                return None, "本场次没有任何授权有效片段，不能生成可放映送审副本"
            entry["status"] = "可放映"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["送审时间"] = _now()
            return self._decorate(entry), "可放映送审副本已生成，场务可按送审号下载"

    # ---- 撤回归档（授权级联） ----

    def revoke_license(self, license_id: int, reason: str | None = None) -> str:
        """许可经办人撤回一段授权后，按场次级联处理所有引用它的副本。

        - 送审草案：片段转入待续办（不带存储位置）；
        - 可放映：移除片段、范围变更留痕、版本号+1；片段清零则副本失效并写明原因；
        - 已核销：冻结快照供核查，仅在变更记录留痕；
        - 已失效：记录留痕。
        """
        license_row = store.find(LICENSE_MODULE, license_id)
        if license_row is None:
            return f"放映授权 {license_id} 不存在"
        review_no = license_row.get("送审号", "")
        session = license_row.get("展演场次", "")
        clip_name = license_row.get("影像片段", "")
        note = reason or "许可经办人撤回授权"
        affected: list[str] = []

        with store.edit(COPY_MODULE):
            for copy in store.rows(COPY_MODULE):
                if copy.get("送审号") != review_no or copy.get("展演场次") != session:
                    continue
                if not any(
                    clip.get("license_id") == license_id
                    for clip in copy.get("获准片段", [])
                ) and not any(
                    clip.get("license_id") == license_id
                    for clip in copy.get("待续办片段", [])
                ):
                    continue
                status = copy["status"]
                if status == "已核销":
                    copy.setdefault("范围变更记录", []).append({
                        "时间": _now(),
                        "影像片段": clip_name,
                        "license_id": license_id,
                        "变更": "授权撤回（放映已完成，快照冻结留存核查）",
                        "说明": note,
                        "许可版本号": copy.get("许可版本号", 1),
                    })
                    affected.append(f"副本{copy['id']}（已核销留痕）")
                    continue
                if status == "送审草案":
                    self._move_clip_to_pending(copy, license_id, note)
                    affected.append(f"副本{copy['id']}（草案转待续办）")
                    continue
                if status in ("可放映", "已失效"):
                    before = len(copy.get("获准片段", []))
                    removed = next(
                        (clip for clip in copy.get("获准片段", [])
                         if clip.get("license_id") == license_id),
                        None,
                    )
                    copy["获准片段"] = [
                        clip for clip in copy.get("获准片段", [])
                        if clip.get("license_id") != license_id
                    ]
                    self._bump_version(
                        copy,
                        change="授权撤回，移除获准片段",
                        clip_name=clip_name,
                        license_id=license_id,
                        note=note,
                    )
                    # 撤回片段列入待续办（不带存储位置），便于后续重新申请授权。
                    if removed is not None and not any(
                        clip.get("license_id") == license_id
                        for clip in copy.get("待续办片段", [])
                    ):
                        copy.setdefault("待续办片段", []).append({
                            "license_id": license_id,
                            "记录影像": removed.get("记录影像", ""),
                            "影像片段": removed.get("影像片段", ""),
                            "授权状态": "已撤回",
                            "续办原因": f"授权撤回（{note}），需重新申请本场次授权",
                        })
                    # 待续办里若已有同段（理论上不会），同步状态
                    for clip in copy.get("待续办片段", []):
                        if clip.get("license_id") == license_id:
                            clip["授权状态"] = "已撤回"
                            clip["续办原因"] = "授权已撤回，需重新申请本场次授权"
                    affected.append(
                        f"副本{copy['id']}（{before}段→{len(copy['获准片段'])}段）"
                    )
                    if status == "可放映" and not copy["获准片段"]:
                        copy["status"] = "已失效"
                        copy["pending"] = False
                        copy["abnormal"] = True
                        copy["失效原因"] = (
                            f"本副本全部获准片段的授权均已撤回（最后撤回：{clip_name}），"
                            "送审副本失效，不能再用于放映"
                        )
                        copy.setdefault("范围变更记录", []).append({
                            "时间": _now(),
                            "影像片段": clip_name,
                            "license_id": license_id,
                            "变更": "片段清零，副本失效",
                            "说明": note,
                            "许可版本号": copy.get("许可版本号", 1),
                        })
        return "；".join(affected) if affected else "没有送审副本引用该授权"

    def _move_clip_to_pending(
        self, copy: dict[str, Any], license_id: int, note: str
    ) -> None:
        removed = None
        kept: list[dict[str, Any]] = []
        for clip in copy.get("获准片段", []):
            if clip.get("license_id") == license_id:
                removed = clip
            else:
                kept.append(clip)
        copy["获准片段"] = kept
        if removed is not None and not any(
            clip.get("license_id") == license_id for clip in copy.get("待续办片段", [])
        ):
            copy.setdefault("待续办片段", []).append({
                "license_id": license_id,
                "记录影像": removed.get("记录影像", ""),
                "影像片段": removed.get("影像片段", ""),
                "授权状态": "已撤回",
                "续办原因": f"授权撤回（{note}），需重新申请本场次授权",
            })
        copy.setdefault("范围变更记录", []).append({
            "时间": _now(),
            "影像片段": removed.get("影像片段", "") if removed else "",
            "license_id": license_id,
            "变更": "草案片段撤回，转入待续办",
            "说明": note,
            "许可版本号": copy.get("许可版本号", 1),
        })

    def _bump_version(
        self,
        copy: dict[str, Any],
        *,
        change: str,
        clip_name: str,
        license_id: int,
        note: str,
    ) -> None:
        copy["许可版本号"] = int(copy.get("许可版本号", 1)) + 1
        copy["生效版本"] = f"v{copy['许可版本号']}"
        copy.setdefault("范围变更记录", []).append({
            "时间": _now(),
            "影像片段": clip_name,
            "license_id": license_id,
            "变更": change,
            "说明": note,
            "许可版本号": copy["许可版本号"],
        })

    # ---- 核销 ----

    def redeem(
        self, entry_id: int, values: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, str]:
        """场务在展演活动确认实际放映段后，服务端核销副本并关联每段已用许可。"""
        with store.edit(COPY_MODULE):
            entry = self._find(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            if entry["status"] == "已核销":
                return None, "该送审副本已核销，不能重复核销"
            if entry["status"] == "已失效":
                return None, f"副本已失效（{entry.get('失效原因') or '授权范围变更'}），不能核销"
            if entry["status"] == "送审草案":
                return None, "送审草案尚未通过送审，不能核销"

            activity_name = str(values.get("展演活动") or entry.get("展演活动") or "").strip()
            if not activity_name:
                return None, "核销必须关联展演活动，请先在展演活动模块确认本场方案"
            activity = next(
                (row for row in store.rows(EXHIBITION_MODULE)
                 if row.get("活动名称") == activity_name),
                None,
            )
            if activity is None:
                return None, f"展演活动「{activity_name}」未在展演活动模块登记，无法确认本场放映"
            if activity.get("status") != "已确认":
                return None, (
                    f"展演活动「{activity_name}」当前状态为「{activity.get('status')}」，"
                    "需先执行策划活动确认后才能核销"
                )

            # 实际放映段只能是当前获准片段内的子集（许可名单核实）。
            requested = [
                str(item).strip()
                for item in values.get("实际放映片段", [])
                if str(item).strip()
            ]
            allowed = {clip["影像片段"] for clip in entry.get("获准片段", [])}
            if requested:
                unknown = [name for name in requested if name not in allowed]
                if unknown:
                    return None, f"实际放映段超出本副本许可名单：{'、'.join(unknown)}"
                used_clips = [
                    clip for clip in entry["获准片段"] if clip["影像片段"] in requested
                ]
            else:
                used_clips = list(entry["获准片段"])
            if not used_clips:
                return None, "本副本没有可核销的获准片段"

            now = _now()
            entry["展演活动"] = activity_name
            entry["展演确认"] = {
                "活动名称": activity_name,
                "确认时间": now,
                "场务": str(values.get("场务") or entry.get("场务") or ""),
                "实际放映片段": [clip["影像片段"] for clip in used_clips],
            }
            entry["已用许可"] = [
                {
                    "license_id": clip["license_id"],
                    "影像片段": clip["影像片段"],
                    "记录影像": clip["记录影像"],
                    "核销时间": now,
                }
                for clip in used_clips
            ]
            entry["status"] = "已核销"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["核销时间"] = now
            license_ids = [clip["license_id"] for clip in used_clips]

        # 许可回写放在副本事务之外，避免同一连接上嵌套写事务。
        with store.edit(LICENSE_MODULE):
            for license_row in store.rows(LICENSE_MODULE):
                if license_row["id"] in license_ids:
                    used = license_row.setdefault("已用许可副本", [])
                    if entry_id not in used:
                        used.append(entry_id)

        with store.edit(EXHIBITION_MODULE):
            for activity_row in store.rows(EXHIBITION_MODULE):
                if activity_row.get("活动名称") == activity_name:
                    refs = activity_row.setdefault("已核销送审副本", [])
                    if entry_id not in refs:
                        refs.append(entry_id)

        return self.get_entry(entry_id), "送审副本已核销，每段已用许可已关联并留档"

    # ---- 下载（断网重取） ----

    def fetch_document(
        self, review_no: str, session: str
    ) -> tuple[dict[str, Any] | None, int, str | None]:
        """场务按送审号+场次取送审文件。

        断网重取时：可放映/已核销副本返回同一许可范围（带版本号与变更记录）；
        草案返回 409 明确尚未生效；失效返回 410 并给出失效原因；查无此单返回 404。
        """
        copy = self._find_by_review(review_no, session)
        if copy is None:
            return None, 404, f"送审号「{review_no}」在{session}没有对应送审副本"
        if copy["status"] == "送审草案":
            return None, 409, "送审副本仍为草案，尚未通过送审，暂无成片依据可下载"
        if copy["status"] == "已失效":
            return None, 410, copy.get("失效原因") or "送审副本已失效，原许可范围不再可用"
        return self._document(copy), 200, None

    def _document(self, copy: dict[str, Any]) -> dict[str, Any]:
        """对外送审文件：逐段列出授权范围；待续办片段不含存储位置。"""
        return {
            "送审号": copy["送审号"],
            "展演场次": copy["展演场次"],
            "记录影像": copy["记录影像"],
            "展演活动": copy.get("展演活动", ""),
            "状态": copy["status"],
            "许可版本号": copy.get("许可版本号", 1),
            "生效版本": copy.get("生效版本", "v1"),
            "送审时间": copy.get("送审时间"),
            "下载时间": _now(),
            "许可片段": [
                {
                    "记录影像": clip.get("记录影像", ""),
                    "影像片段": clip.get("影像片段", ""),
                    "存储位置": clip.get("存储位置", ""),
                    "许可经办人": clip.get("许可经办人", ""),
                    "授权依据": clip.get("授权依据", ""),
                    "许可版本": clip.get("许可版本", ""),
                }
                for clip in copy.get("获准片段", [])
            ],
            # 未获准片段：列明续办事项，刻意不含存储位置。
            "待续办授权": [
                {
                    "记录影像": clip.get("记录影像", ""),
                    "影像片段": clip.get("影像片段", ""),
                    "授权状态": clip.get("授权状态", ""),
                    "续办原因": clip.get("续办原因", ""),
                }
                for clip in copy.get("待续办片段", [])
            ],
            "范围变更记录": copy.get("范围变更记录", []),
            "核销信息": copy.get("展演确认"),
        }

    def export_csv(self, entry_id: int) -> tuple[str | None, str, str | None]:
        """导出某副本的送审 CSV：只写获准片段，未获准存储位置不出现在文件中。"""
        copy = self._find(entry_id)
        if copy is None:
            return None, "", f"{self.ENTITY} {entry_id} 不存在或已归档"
        if copy["status"] == "送审草案":
            return None, "", "送审草案尚未生效，不能导出可放映送审文件"
        output = io.StringIO()
        output.write("﻿")
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow([
            "送审号", "展演场次", "记录影像", "影像片段", "存储位置",
            "许可经办人", "授权依据", "许可版本号", "副本状态",
        ])
        for clip in copy.get("获准片段", []):
            values = [
                copy["送审号"], copy["展演场次"], clip.get("记录影像", ""),
                clip.get("影像片段", ""), clip.get("存储位置", ""),
                clip.get("许可经办人", ""), clip.get("授权依据", ""),
                copy.get("许可版本号", 1), copy["status"],
            ]
            writer.writerow([
                "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@"))
                else value
                for value in values
            ])
        filename = f"screening_copy_{copy['送审号']}_{copy['展演场次']}.csv"
        return output.getvalue(), filename, None
    # ---- 领域辅助 ----

    def _session_licenses(
        self, review_no: str, session: str, record: str
    ) -> list[dict[str, Any]]:
        """只取本送审号、本场次、本影像的授权；其他场次的许可天然被排除。"""
        return [
            row for row in store.rows(LICENSE_MODULE)
            if row.get("送审号") == review_no
            and row.get("展演场次") == session
            and row.get("记录影像") == record
        ]

    def _resnapshot(self, entry: dict[str, Any], *, reason: str) -> None:
        """按本场次当前授权重建快照；已失效片段不会借其他场次许可补段。"""
        licenses = self._session_licenses(
            entry["送审号"], entry["展演场次"], entry["记录影像"]
        )
        valid_ids = {
            row["id"] for row in licenses if row["status"] == "授权有效"
        }
        current_ids = {clip["license_id"] for clip in entry.get("获准片段", [])}
        # 已被撤回的旧片段转待续办，不携带存储位置。
        for clip in entry.get("获准片段", []):
            lid = clip.get("license_id")
            if lid not in valid_ids and not any(
                p.get("license_id") == lid for p in entry.get("待续办片段", [])
            ):
                entry.setdefault("待续办片段", []).append({
                    "license_id": lid,
                    "记录影像": clip.get("记录影像", ""),
                    "影像片段": clip.get("影像片段", ""),
                    "授权状态": "已撤回",
                    "续办原因": "授权已撤回，需重新申请本场次授权",
                })
        entry["获准片段"] = [
            _snapshot_clip(row) for row in licenses if row["id"] in valid_ids
        ]
        # 待续办里恢复有效状态的片段若重新授权，会在下次快照自然回到获准清单；
        # 清理待续办中已恢复有效的条目。
        entry["待续办片段"] = [
            clip for clip in entry.get("待续办片段", [])
            if clip.get("license_id") not in valid_ids
        ]
        if current_ids != valid_ids:
            entry["许可版本号"] = int(entry.get("许可版本号", 1)) + 1
            entry["生效版本"] = f"v{entry['许可版本号']}"
            entry.setdefault("范围变更记录", []).append({
                "时间": _now(),
                "影像片段": "",
                "license_id": None,
                "变更": reason,
                "说明": f"获准片段 {len(current_ids)} 段 → {len(valid_ids)} 段",
                "许可版本号": entry["许可版本号"],
            })


screening_copy_service = ScreeningCopyService()
