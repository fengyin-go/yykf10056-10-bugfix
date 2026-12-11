"""HTTP 层验收：用标准库 urllib 走真实 FastAPI 路由，验证路径二完整链路。"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8011"


def call(method: str, path: str, payload: dict | None = None, expect_ok: bool = True):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            body = json.loads(resp.read().decode())
            status = resp.status
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode())
        status = exc.code
    ok = status < 400
    flag = "✓" if ok == expect_ok else "✗"
    print(f"{flag} {method} {path} -> {status}")
    if ok != expect_ok:
        print("   意外响应：", body)
    return status, body


print("== 1. 植保出具回执：空登记号(id=6) 与 甲田 R4(id=4) ==")
s, b6 = call("GET", "/api/business/pesticide-quality/6")
assert b6["ok"] and b6["registration_missing"] and b6["field_code"] == "甲田"
assert b6["already_checked"] is False and b6["waiting_request_count"] == 1
s, b4 = call("GET", "/api/business/pesticide-quality/4")
assert b4["qualified_bag"]["sample_code"] == "R4"
assert [x["sample_code"] for x in b4["other_field_bags"]] == ["R4-Y"], b4["other_field_bags"]
assert len(b4["home_sample_bags"]) == 2

print("== 2. 检测工作台样袋列表 ==")
s, wb = call("GET", "/api/business/residue-bags")
assert len(wb["bags"]) == 4 and wb["waiting_count"] == 2

print("== 3. 候补袋(id=2) 未获资格开测 → 409 ==")
s, denied = call("POST", "/api/business/residue-bags/2/start-test",
                 {"inspector": "检测员乙"}, expect_ok=False)
assert s == 409 and "尚未取得受理资格" in denied["detail"]

print("== 4. 撤销 R4(id=1) 资格 → 改派候补袋 → 两名检测员分别开测 ==")
s, rv = call("POST", "/api/business/residue-bags/1/revoke", {"operator": "检测岗孙九"})
assert rv["bag"]["bag_status"] == "已撤销"
s, ac = call("POST", "/api/business/residue-bags/2/accept-recheck", {"operator": "检测岗孙九"})
assert ac["bag"]["bag_status"] == "已受理"
s, r4_fail = call("POST", "/api/business/residue-bags/1/start-test",
                  {"inspector": "检测员甲"}, expect_ok=False)
assert r4_fail["detail"].find("撤销") >= 0
s, rb_ok = call("POST", "/api/business/residue-bags/2/start-test",
                {"inspector": "检测员乙"})
assert rb_ok["bag"]["bag_status"] == "实际开测中"

print("== 5. 同轮次再开测被互斥；出结果后台账同步 ==")
s, again = call("POST", "/api/business/residue-bags/2/start-test",
                {"inspector": "检测员丙"}, expect_ok=False)
assert s == 409 and "已在实际开测中" in again["detail"]
s, done = call("POST", "/api/business/residue-bags/2/complete-test",
               {"result": "甲田补检合格", "inspector": "检测员乙"})
assert done["bag"]["bag_status"] == "已出结果"

print("== 6. 改号不丢身份，历史凭据可追查 ==")
s, rn = call("POST", "/api/business/residue-bags/2/renumber", {"new_code": "R4-B-FIX"})
assert rn["physical_id"] == "PHYS-4-2"
s, trace = call("GET", "/api/business/residue-bags/2")
assert trace["result_ref"]["sample_code"] == "R4-B"
assert trace["result_ref"]["physical_id"] == "PHYS-4-2"
assert trace["origin"]["application_no"] == "PEST-R4" and trace["origin"]["field_code"] == "甲田"

print("== 7. 无登记号旧样(id=6, 袋 id=4) 凭原请求恢复 ==")
s, resume = call("POST", "/api/business/pesticide-quality/6/resume-recheck",
                 {"field_code": "甲田"})
assert resume["bag"]["sample_code"] == "OLD-A"

print("== 8. 施药台账复检状态已同步（资源接口直接读） ==")
with urllib.request.urlopen(BASE + "/api/pesticide?size=200") as resp:
    ledgers = {row["id"]: row for row in json.loads(resp.read().decode())["items"]}
assert ledgers[4]["复检状态"] == "复检已完成", ledgers[4].get("复检状态")
assert ledgers[5]["复检状态"] == "复检已完成"
assert ledgers[6]["复检状态"] == "待复检"
print("   甲田台账:", ledgers[4]["复检状态"], "| 乙田:", ledgers[5]["复检状态"],
      "| 无号旧样:", ledgers[6]["复检状态"])

print("== 9. 原资源接口回归：列表/动作仍正常 ==")
s, qlist = call("GET", "/api/quality?size=5")
assert s == 200 and qlist["total"] >= 3
s, act = call("POST", "/api/pesticide/1/actions", {"action": "提交确认"})
assert act["ok"] and act["entry"]["status"] == "待确认"

print("\n全部 HTTP 验收通过")
