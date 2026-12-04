"""送审副本路由集成测试：覆盖 HTTP 状态码映射与端到端工作流。"""
from __future__ import annotations

import pytest


@pytest.fixture
def client():
    # reset_store 是 conftest.py 中的 autouse fixture，每个测试已自动重置仓库。
    from app.main import app as fastapi_app
    from fastapi.testclient import TestClient
    return TestClient(fastapi_app)


SATURDAY = "周六场"
SUNDAY = "周日场"
REVIEW = "SS-2026-200"
RECORD = "木偶戏记录影像A"
ACTIVITY = "周末木偶戏专场"


def _make_license(client, clip, storage, session=SATURDAY, grant=True):
    resp = client.post("/api/screening/licenses", json={"values": {
        "送审号": REVIEW, "展演场次": session, "记录影像": RECORD,
        "影像片段": clip, "存储位置": storage, "许可经办人": "王许可",
    }})
    assert resp.json()["ok"] is True
    lid = resp.json()["entry"]["id"]
    if grant:
        resp = client.post(f"/api/screening/licenses/{lid}/actions",
                           json={"action": "授予许可"})
        assert resp.json()["ok"] is True
    return lid


def _confirm_activity(client):
    resp = client.post("/api/exhibition", json={"values": {
        "活动名称": ACTIVITY, "展演形式": "木偶戏专场", "举办时间": "2026-12-05",
    }})
    eid = resp.json()["entry"]["id"]
    client.post(f"/api/exhibition/{eid}/actions", json={"action": "策划活动"})


def test_full_screening_workflow(client):
    """端到端：授权两段 → 建草案 → 送审 → 下载 → 撤回幕后段 → 核销操偶段。"""
    demo_id = _make_license(client, "操偶演示", "/archive/a_demo.mp4")
    back_id = _make_license(client, "幕后教学", "/archive/a_backstage.mp4")
    _confirm_activity(client)

    # 建草案
    resp = client.post("/api/screening/copies", json={"values": {
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "展演活动": ACTIVITY, "场务": "李场务",
    }})
    data = resp.json()
    assert data["ok"] is True
    copy_id = data["entry"]["id"]
    assert data["entry"]["获准片段数"] == 2

    # 送审通过
    resp = client.post(f"/api/screening/copies/{copy_id}/issue")
    assert resp.json()["ok"] is True
    assert resp.json()["entry"]["status"] == "可放映"

    # 场务按送审号下载（断网重取同一结果）
    resp = client.get(f"/api/screening/document?review_no={REVIEW}&session={SATURDAY}")
    assert resp.status_code == 200
    doc = resp.json()
    assert {c["影像片段"] for c in doc["许可片段"]} == {"操偶演示", "幕后教学"}
    assert doc["许可版本号"] == 1

    # 撤回幕后教学（放映确认已发出、文件在下载中的场景）
    resp = client.post(f"/api/screening/licenses/{back_id}/actions",
                       json={"action": "撤回授权", "remark": "按要求撤回幕后段"})
    assert resp.json()["ok"] is True
    resp = client.get(f"/api/screening/document?review_no={REVIEW}&session={SATURDAY}")
    doc2 = resp.json()
    assert [c["影像片段"] for c in doc2["许可片段"]] == ["操偶演示"]
    assert doc2["许可版本号"] == 2
    # 待续办授权不含存储位置
    assert all("存储位置" not in c for c in doc2["待续办授权"])

    # CSV 导出同样不含幕后段
    resp = client.get(f"/api/screening/copies/{copy_id}/export")
    assert resp.status_code == 200
    body = resp.text
    assert "操偶演示" in body and "幕后教学" not in body
    assert "/archive/a_backstage.mp4" not in body

    # 核销
    resp = client.post(f"/api/screening/copies/{copy_id}/redeem", json={"values": {
        "展演活动": ACTIVITY, "场务": "李场务", "实际放映片段": ["操偶演示"],
    }})
    data = resp.json()
    assert data["ok"] is True and data["entry"]["status"] == "已核销"
    assert data["entry"]["已用许可"][0]["license_id"] == demo_id

    # 重复核销被拒
    resp = client.post(f"/api/screening/copies/{copy_id}/redeem",
                       json={"values": {"展演活动": ACTIVITY}})
    assert resp.json()["ok"] is False


def test_document_status_codes(client):
    """草案 409、失效 410、查无 404。"""
    lid = _make_license(client, "操偶演示", "/archive/a_demo.mp4")
    resp = client.post("/api/screening/copies", json={"values": {
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    }})
    copy_id = resp.json()["entry"]["id"]

    resp = client.get(f"/api/screening/document?review_no={REVIEW}&session={SATURDAY}")
    assert resp.status_code == 409

    resp = client.get("/api/screening/document?review_no=NO-SUCH&session=周六场")
    assert resp.status_code == 404

    client.post(f"/api/screening/copies/{copy_id}/issue")
    client.post(f"/api/screening/licenses/{lid}/actions", json={"action": "撤回授权"})
    resp = client.get(f"/api/screening/document?review_no={REVIEW}&session={SATURDAY}")
    assert resp.status_code == 410
    assert "失效" in resp.json()["detail"]


def test_sunday_license_isolated_from_saturday(client):
    _make_license(client, "操偶演示", "/archive/a_demo.mp4")
    _make_license(client, "周日加映段", "/archive/a_sunday.mp4", session=SUNDAY)
    resp = client.post("/api/screening/copies", json={"values": {
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    }})
    copy_id = resp.json()["entry"]["id"]
    client.post(f"/api/screening/copies/{copy_id}/issue")
    resp = client.get(f"/api/screening/document?review_no={REVIEW}&session={SATURDAY}")
    clips = [c["影像片段"] for c in resp.json()["许可片段"]]
    assert clips == ["操偶演示"]

    resp = client.get(f"/api/screening/document?review_no={REVIEW}&session={SUNDAY}")
    assert resp.status_code == 404


def test_draft_export_blocked_and_license_filters(client):
    _make_license(client, "操偶演示", "/archive/a_demo.mp4", grant=False)
    resp = client.get("/api/screening/licenses?status=待办授权")
    assert resp.status_code == 200 and resp.json()["total"] >= 1

    resp = client.post("/api/screening/copies", json={"values": {
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
    }})
    copy_id = resp.json()["entry"]["id"]
    # 无有效片段不能送审
    resp = client.post(f"/api/screening/copies/{copy_id}/issue")
    assert resp.json()["ok"] is False
    # 草案导出被拒
    resp = client.get(f"/api/screening/copies/{copy_id}/export")
    assert resp.status_code == 409


def test_redeem_requires_confirmed_activity(client):
    _make_license(client, "操偶演示", "/archive/a_demo.mp4")
    resp = client.post("/api/screening/copies", json={"values": {
        "送审号": REVIEW, "展演场次": SATURDAY, "记录影像": RECORD,
        "展演活动": ACTIVITY,
    }})
    copy_id = resp.json()["entry"]["id"]
    client.post(f"/api/screening/copies/{copy_id}/issue")
    resp = client.post(f"/api/screening/copies/{copy_id}/redeem",
                       json={"values": {"展演活动": ACTIVITY}})
    assert resp.json()["ok"] is False
    assert "未在展演活动模块登记" in resp.json()["message"]
