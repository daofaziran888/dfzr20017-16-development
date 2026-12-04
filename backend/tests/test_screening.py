"""可放映送审副本领域测试：覆盖授权快照、撤回级联、断网重取、场次隔离与核销。"""
from __future__ import annotations

import os
import tempfile

import pytest

os.environ["WORKBENCH_DB"] = ":memory:"


@pytest.fixture(autouse=True)
def reset_store():
    """每个测试前重置数据库。"""
    from app.store import store
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False)
    tmp.close()
    os.environ["WORKBENCH_DB"] = tmp.name
    store.path = type(store.path)(tmp.name)
    store.__init__()
    yield
    if os.path.exists(tmp.name):
        os.unlink(tmp.name)


SATURDAY = "周六场"
SUNDAY = "周日场"
REVIEW = "SS-2026-100"
RECORD = "木偶戏记录影像A"
ACTIVITY = "周末木偶戏专场"


def _grant_license(svc, clip, storage, session=SATURDAY, review=REVIEW, record=RECORD):
    entry, missing = svc.create_entry({
        "送审号": review, "展演场次": session, "记录影像": record,
        "影像片段": clip, "存储位置": storage, "许可经办人": "王许可",
        "授权依据": "传承人书面授权",
    })
    assert not missing
    result, _ = svc.run_action(entry["id"], "授予许可")
    assert result is not None and result["status"] == "授权有效"
    return entry["id"]


def _prepare_activity(exhibition_svc, name=ACTIVITY):
    entry, _ = exhibition_svc.create_entry({
        "活动名称": name, "展演形式": "木偶戏专场", "举办时间": "2026-12-05",
    })
    result, _ = exhibition_svc.run_action(entry["id"], "策划活动")
    assert result["status"] == "已确认"
    return entry


def test_draft_snapshots_only_licensed_clips_and_hides_unlicensed_storage():
    """草案按场次逐段列授权；未获准片段进待续办且不带存储位置。"""
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    demo_id = _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    # 幕后教学只登记、未授予
    back, missing = lic_svc.create_entry({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "影像片段": "幕后教学", "存储位置": "/secret/a_backstage.mp4",
    })
    assert not missing

    draft, missing, warning = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "展演活动": ACTIVITY, "场务": "李场务",
    })
    assert draft is not None and not missing
    assert draft["status"] == "送审草案"
    assert [c["影像片段"] for c in draft["获准片段"]] == ["操偶演示"]
    pending = draft["待续办片段"]
    assert len(pending) == 1 and pending[0]["影像片段"] == "幕后教学"
    # 未获准片段的存储位置绝不能出现在数据里
    assert "存储位置" not in pending[0]
    assert all("/secret/" not in str(item) for item in pending)
    assert demo_id in [c["license_id"] for c in draft["获准片段"]]
    assert warning is None


def test_issue_then_fetch_document_returns_immutable_scope_and_no_secret():
    """送审通过后按送审号取文件；重取认出同一许可范围，待续办不含存储位置。"""
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    back, _ = lic_svc.create_entry({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "影像片段": "幕后教学", "存储位置": "/secret/a_backstage.mp4",
    })

    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    })
    issued, msg = copy_svc.issue(draft["id"])
    assert issued is not None and issued["status"] == "可放映"

    doc, code, err = copy_svc.fetch_document(REVIEW, SATURDAY)
    assert code == 200 and err is None
    assert [c["影像片段"] for c in doc["许可片段"]] == ["操偶演示"]
    assert doc["许可片段"][0]["存储位置"] == "/archive/a_demo.mp4"
    # 断网重取：同一送审号同一场次，许可范围与版本号一致
    again, code2, _ = copy_svc.fetch_document(REVIEW, SATURDAY)
    assert code2 == 200
    assert again["许可版本号"] == doc["许可版本号"] == 1
    assert [c["影像片段"] for c in again["许可片段"]] == ["操偶演示"]
    # 对外文件任何位置都不能出现未获准存储位置
    import json
    assert "/secret/" not in json.dumps(doc, ensure_ascii=False)
    assert again["待续办授权"][0]["影像片段"] == "幕后教学"
    assert "存储位置" not in again["待续办授权"][0]


def test_duplicate_review_no_per_session_rejected():
    """同一送审号同场次不能重复建档。"""
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    copy_svc.create_draft({"送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD})
    again, _, warning = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    })
    assert again is None
    assert "已存在" in warning


def test_revoke_during_active_screening_removes_clip_bumps_version_then_invalidates():
    """放映确认已发出、文件仍在下载时撤回：移除片段升版本；全撤则失效并给原因。"""
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    demo_id = _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    back_id = _grant_license(lic_svc, "幕后教学", "/archive/a_backstage.mp4")

    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    })
    issued, _ = copy_svc.issue(draft["id"])
    assert len(issued["获准片段"]) == 2

    # 撤回幕后教学段
    result, _ = lic_svc.run_action(back_id, "撤回授权")
    assert result["status"] == "已撤回"
    note = copy_svc.revoke_license(back_id, reason="经办人按要求撤回幕后段")
    assert "副本" in note

    copy_row = copy_svc.get_entry(issued["id"])
    assert [c["影像片段"] for c in copy_row["获准片段"]] == ["操偶演示"]
    assert copy_row["许可版本号"] == 2 and copy_row["生效版本"] == "v2"
    assert copy_row["范围变更记录"][-1]["变更"].startswith("授权撤回")
    # 待续办片段仍不携带存储位置
    pending = copy_row["待续办片段"]
    assert pending[-1]["影像片段"] == "幕后教学"
    assert "存储位置" not in pending[-1]

    # 重取应认出缩小后的新范围（版本号变化可识别）
    doc, code, _ = copy_svc.fetch_document(REVIEW, SATURDAY)
    assert code == 200 and doc["许可版本号"] == 2
    assert len(doc["许可片段"]) == 1

    # 撤回最后一段 → 副本失效，重取得到明确失效原因
    lic_svc.run_action(demo_id, "撤回授权")
    copy_svc.revoke_license(demo_id)
    dead = copy_svc.get_entry(issued["id"])
    assert dead["status"] == "已失效" and dead["失效原因"]
    doc2, code2, err2 = copy_svc.fetch_document(REVIEW, SATURDAY)
    assert doc2 is None and code2 == 410 and "失效" in err2


def test_redeemed_copy_keeps_actual_approved_clips_after_revoke():
    """已完成放映保留当时实际获准片段；撤回只留痕、不改快照，且不能冒用。"""
    from app.services.exhibition import ExhibitionService
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    _prepare_activity(ExhibitionService())
    lic_svc = ScreeningLicenseService()
    demo_id = _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    _grant_license(lic_svc, "幕后教学", "/archive/a_backstage.mp4")

    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "展演活动": ACTIVITY, "场务": "李场务",
    })
    issued, _ = copy_svc.issue(draft["id"])
    redeemed, msg = copy_svc.redeem(issued["id"], {
        "展演活动": ACTIVITY, "场务": "李场务",
        "实际放映片段": ["操偶演示"],
    })
    assert redeemed is not None and redeemed["status"] == "已核销"
    assert redeemed["已用许可"][0]["license_id"] == demo_id

    # 事后撤回授权
    lic_svc.run_action(demo_id, "撤回授权")
    copy_svc.revoke_license(demo_id)
    frozen = copy_svc.get_entry(issued["id"])
    assert frozen["status"] == "已核销"
    assert [c["影像片段"] for c in frozen["获准片段"]] == ["操偶演示", "幕后教学"]
    assert frozen["范围变更记录"][-1]["变更"].startswith("授权撤回")

    # 已核销副本不能再次核销（防止冒用）
    again, err = copy_svc.redeem(issued["id"], {"展演活动": ACTIVITY})
    assert again is None and "重复核销" in err
    # 已核销副本仍可重取，文件保留当时范围
    doc, code, _ = copy_svc.fetch_document(REVIEW, SATURDAY)
    assert code == 200 and doc["状态"] == "已核销"
    assert len(doc["许可片段"]) == 2


def test_draft_and_invalid_copy_cannot_redeem():
    """未生效放映不能冒用送审副本：草案、失效副本核销都被拒绝。"""
    from app.services.exhibition import ExhibitionService
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    _prepare_activity(ExhibitionService())
    lic_svc = ScreeningLicenseService()
    demo_id = _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")

    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "展演活动": ACTIVITY,
    })
    blocked, err = copy_svc.redeem(draft["id"], {"展演活动": ACTIVITY})
    assert blocked is None and "草案" in err

    issued, _ = copy_svc.issue(draft["id"])
    lic_svc.run_action(demo_id, "撤回授权")
    copy_svc.revoke_license(demo_id)
    blocked2, err2 = copy_svc.redeem(issued["id"], {"展演活动": ACTIVITY})
    assert blocked2 is None and "失效" in err2


def test_sunday_license_cannot_patch_saturday_copy():
    """场次隔离：周日场新增授权不会补进周六场副本。"""
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    })
    issued, _ = copy_svc.issue(draft["id"])

    # 周日场就同一影像新授权一段
    _grant_license(
        lic_svc, "周日加映段", "/archive/a_sunday.mp4",
        session=SUNDAY,
    )
    doc, code, _ = copy_svc.fetch_document(REVIEW, SATURDAY)
    assert code == 200
    assert [c["影像片段"] for c in doc["许可片段"]] == ["操偶演示"]
    # 用周日场取同一送审号应当查无副本
    none_doc, code2, err = copy_svc.fetch_document(REVIEW, SUNDAY)
    assert none_doc is None and code2 == 404 and "没有对应" in err
    # 再次送审快照也不会把周日段带进来
    copy_row = copy_svc.get_entry(issued["id"])
    assert all(c.get("影像片段") != "周日加映段" for c in copy_row["获准片段"])


def test_redeem_requires_confirmed_exhibition_and_license_list():
    """核销必须关联已确认展演活动；实际放映段必须在许可名单内。"""
    from app.services.exhibition import ExhibitionService
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    # 活动登记但不确认
    ex_svc = ExhibitionService()
    ex_svc.create_entry({
        "活动名称": ACTIVITY, "展演形式": "木偶戏专场", "举办时间": "2026-12-05",
    })

    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "展演活动": ACTIVITY,
    })
    issued, _ = copy_svc.issue(draft["id"])

    blocked, err = copy_svc.redeem(issued["id"], {"展演活动": ACTIVITY})
    assert blocked is None and "策划活动" in err

    # 不存在的活动
    blocked2, err2 = copy_svc.redeem(issued["id"], {"展演活动": "不存在的活动"})
    assert blocked2 is None and "未在展演活动模块登记" in err2

    # 确认先前登记的同一条活动（同名活动不应重复建档）
    target = next(
        row for row in ex_svc.list_entries(size=100)[0]
        if row["活动名称"] == ACTIVITY
    )
    ex_svc.run_action(target["id"], "策划活动")
    # 超出许可名单的片段不能核销
    blocked3, err3 = copy_svc.redeem(issued["id"], {
        "展演活动": ACTIVITY, "实际放映片段": ["未授权片段"],
    })
    assert blocked3 is None and "超出本副本许可名单" in err3

    redeemed, msg = copy_svc.redeem(issued["id"], {"展演活动": ACTIVITY})
    assert redeemed is not None and redeemed["status"] == "已核销"
    # 许可上回写已用副本，活动上回写已核销副本
    license_row = lic_svc.find(issued["获准片段"][0]["license_id"])
    assert issued["id"] in license_row["已用许可副本"]
    activity = next(r for r in ex_svc.list_entries()[0] if r["活动名称"] == ACTIVITY)
    assert issued["id"] in activity["已核销送审副本"]


def test_export_csv_contains_only_approved_clips():
    """导出 CSV 只能包含获准片段；草案不允许导出。"""
    from app.services.screening_license import ScreeningLicenseService
    from app.services.screening_copy import screening_copy_service as copy_svc

    lic_svc = ScreeningLicenseService()
    _grant_license(lic_svc, "操偶演示", "/archive/a_demo.mp4")
    lic_svc.create_entry({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "影像片段": "幕后教学", "存储位置": "/secret/a_backstage.mp4",
    })
    draft, _, _ = copy_svc.create_draft({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    })
    content, _filename, err = copy_svc.export_csv(draft["id"])
    assert content is None and "草案" in err

    copy_svc.issue(draft["id"])
    content, filename, err = copy_svc.export_csv(draft["id"])
    assert err is None and REVIEW in filename
    assert "操偶演示" in content and "/archive/a_demo.mp4" in content
    assert "幕后教学" not in content and "/secret/" not in content


def test_fetch_unknown_review_returns_not_found():
    from app.services.screening_copy import screening_copy_service as copy_svc
    doc, code, err = copy_svc.fetch_document("NO-SUCH", SATURDAY)
    assert doc is None and code == 404 and err


def test_license_status_guards():
    """授权动作守卫：待办才能授予、已撤回不能重复撤回。"""
    from app.services.screening_license import ScreeningLicenseService
    lic_svc = ScreeningLicenseService()
    entry, _ = lic_svc.create_entry({
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "影像片段": "操偶演示", "存储位置": "/archive/a_demo.mp4",
    })
    ok, _ = lic_svc.run_action(entry["id"], "授予许可")
    assert ok["status"] == "授权有效"
    blocked, msg = lic_svc.run_action(entry["id"], "授予许可")
    assert blocked is None and "待办授权" in msg
    lic_svc.run_action(entry["id"], "撤回授权")
    blocked2, msg2 = lic_svc.run_action(entry["id"], "撤回授权")
    assert blocked2 is None and "重复撤回" in msg2
