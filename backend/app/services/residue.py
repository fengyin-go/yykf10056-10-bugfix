"""药残样袋领域服务。

植保入口（植保记录）与检测工作台（品质检测）共用同一份「本田实际样袋身份」判定依据，
样袋的受理、候补、开测、撤销、改号与复检状态都在本服务内集中流转，
路由层与其他模块只读取这里给出的身份结论，不自行拼接匹配条件。

身份模型（样袋的真实来路，不随编号更正而丢失）：
- pesticide_id  原施药台账（植保记录）id，样袋的来源施药
- field_code    采样田块编号（本田），用于区分同药异田
- sample_code   样袋当前编号（可被「改号」更正）
- physical_id   样袋实物身份，建袋即固定，编号更正也不变
- bag_role      original 原样 / supplement 同次施药的补检样袋
"""
from __future__ import annotations

from typing import Any

from app.store import store

MODULE = "residue_sample"

# 样袋生命周期状态
BAG_DRAFT = "待受理"
BAG_READY = "已受理"        # 具备本检验轮次的实际开测资格（同一施药同时仅一只）
BAG_TESTING = "实际开测中"
BAG_DONE = "已出结果"
BAG_REVOKED = "已撤销"      # 试验资格被撤销，等待重新受理

# 复检/候补请求状态
REQ_WAITING = "等待受理"
REQ_ACCEPTED = "已受理"
REQ_WITHDRAWN = "已收回"
REQ_REVOKED = "已撤销"

# 同步回施药台账（植保记录）的复检状态字段
LEDGER_FIELD = "复检状态"


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _physical_id(bag: dict[str, Any]) -> str:
    """样袋实物身份：建袋即固定，是判定「同一只样袋」的唯一依据。"""
    return str(bag.get("physical_id") or f"PHYS-{bag.get('pesticide_id')}-{bag.get('id')}")


def _same_application(bag: dict[str, Any], pesticide_id: int) -> bool:
    return int(bag.get("pesticide_id", -1)) == int(pesticide_id)


def _same_field(bag: dict[str, Any], field_code: str) -> bool:
    return str(bag.get("field_code", "")).strip() == str(field_code or "").strip()


class ResidueService:
    """实际样袋身份与复检流转的唯一裁决处。"""

    # ------------------------------------------------------------------ 读取
    def bags(self) -> list[dict[str, Any]]:
        """读取全部实际样袋；旧库尚未建表时返回空列表而不是报错。"""
        try:
            return store.rows(MODULE)
        except Exception:
            return []

    def find_bag(self, bag_id: int) -> dict[str, Any] | None:
        return next((b for b in self.bags() if int(b.get("id", -1)) == int(bag_id)), None)

    def find_by_code(self, sample_code: str) -> dict[str, Any] | None:
        """按当前样袋编号查找（空编号不参与匹配，避免空登记号误命中）。"""
        code = str(sample_code or "").strip()
        if not code:
            return None
        return next(
            (b for b in self.bags() if str(b.get("sample_code", "")).strip() == code),
            None,
        )

    def find_origin(self, pesticide_id: int, field_code: str) -> dict[str, Any] | None:
        """同一次施药、同一块本田的原样袋（original）。"""
        candidates = [
            b for b in self.bags()
            if _same_application(b, pesticide_id)
            and _same_field(b, field_code)
            and b.get("bag_role") == "original"
        ]
        return candidates[0] if candidates else None

    def bags_for_application(self, pesticide_id: int) -> list[dict[str, Any]]:
        """同一次施药下的全部实际样袋（含本田与异田，调用方再按田块区分）。"""
        return [b for b in self.bags() if _same_application(b, pesticide_id)]

    def home_bags(self, pesticide_id: int, field_code: str) -> list[dict[str, Any]]:
        """同一次施药、同一块本田的实际样袋（原样 + 补检）。"""
        return [
            b for b in self.bags_for_application(pesticide_id)
            if _same_field(b, field_code)
        ]

    def requests(self, bag: dict[str, Any]) -> list[dict[str, Any]]:
        return list(bag.get("requests") or [])

    # ----------------------------------------------------------- 共用判定依据
    def has_active_qualification(self, pesticide_id: int, field_code: str) -> bool:
        """本田实际样袋是否已经拿到（或正在使用 / 已用完）本检验轮次的开测资格。

        植保入口与检测工作台都调用这一个判定，确保两边依据同一份实际样袋身份：
        - 只统计同一次施药、同一块本田的样袋；
        - 同药异田（如乙田）的样袋与结果不算本田通过；
        - 待受理、已撤销、已收回的候补请求不算已检测。
        """
        active_states = {BAG_READY, BAG_TESTING, BAG_DONE}
        return any(
            b.get("bag_status") in active_states
            for b in self.home_bags(pesticide_id, field_code)
        )

    def qualified_bag(self, pesticide_id: int, field_code: str) -> dict[str, Any] | None:
        """本田当前实际持有开测资格的样袋。"""
        active_states = {BAG_READY, BAG_TESTING, BAG_DONE}
        holders = [
            b for b in self.home_bags(pesticide_id, field_code)
            if b.get("bag_status") in active_states
        ]
        return holders[0] if holders else None

    def synced_ledger_status(self, pesticide_id: int, field_code: str) -> str:
        """计算应同步回施药台账的复检状态。"""
        holder = self.qualified_bag(pesticide_id, field_code)
        if not holder:
            waiting = [
                b for b in self.home_bags(pesticide_id, field_code)
                if b.get("bag_status") == BAG_DRAFT
                or any(r.get("request_status") == REQ_WAITING for r in self.requests(b))
            ]
            return "待复检" if waiting else "未复检"
        return {
            BAG_READY: "复检已受理",
            BAG_TESTING: "复检检测中",
            BAG_DONE: "复检已完成",
        }.get(str(holder.get("bag_status")), "未复检")

    def _sync_ledger(self, pesticide_id: int, field_code: str) -> None:
        """把复检状态写回对应施药台账（独立事务，避免跨模块写入被外层事务丢弃）。"""
        with store.edit("pesticide"):
            ledger = store.find("pesticide", pesticide_id)
            if ledger is None:
                return
            per_field = dict(ledger.get("复检状态明细") or {})
            per_field[field_code] = self.synced_ledger_status(pesticide_id, field_code)
            ledger["复检状态明细"] = per_field
            ledger[LEDGER_FIELD] = per_field[field_code]

    def _peer_ledger_bags(self, pest: dict[str, Any]) -> list[dict[str, Any]]:
        """同药异田：其他施药台账上共用同一登记号（空号时同药剂+同施药日期）的样袋。

        这些样袋只作对照展示，绝不计入本田结论——乙田已检结果不能替甲田通过。
        """
        reg = str(pest.get("登记编号", "")).strip()
        name, date = pest.get("药剂名称"), pest.get("施药日期")
        peers: list[dict[str, Any]] = []
        for other in store.rows("pesticide"):
            if int(other.get("id", -1)) == int(pest["id"]):
                continue
            other_reg = str(other.get("登记编号", "")).strip()
            same_no = bool(reg) and other_reg == reg
            same_chem = (not reg) and other.get("药剂名称") == name \
                and other.get("施药日期") == date
            if same_no or same_chem:
                peers.extend(self.bags_for_application(int(other["id"])))
        return peers

    # ------------------------------------------------------------- 植保出具
    def issue_receipt(self, pesticide_id: int) -> dict[str, Any]:
        """植保记录出具药残检查匹配回执。

        修复点：
        - 空登记号不再报错，也不参与匹配，改以「原施药 + 本田」实际样袋身份匹配；
        - 样品归属按 field_code 对齐，同药异田（乙田）的结果不能替本田通过；
        - 待受理/已撤销的候补样袋不被误算成已经检测。
        """
        pest = store.find("pesticide", pesticide_id)
        if not pest:
            return {"ok": False, "error": f"植保记录 {pesticide_id} 不存在"}
        field_code = str(pest.get("田块编号", "")).strip()
        home = self.home_bags(pesticide_id, field_code)
        other_fields = [
            b for b in self.bags_for_application(pesticide_id)
            if not _same_field(b, field_code)
        ]
        other_fields.extend(self._peer_ledger_bags(pest))
        holder = self.qualified_bag(pesticide_id, field_code)
        registered = str(pest.get("登记编号", "")).strip()
        return {
            "ok": True,
            "receipt_type": "药残检查匹配回执",
            "pesticide_id": pesticide_id,
            "application_no": pest.get("登记编号") or f"PEST-LOCAL-{pesticide_id}",
            "registration_no": registered,
            "registration_missing": not registered,
            "spray_date": pest.get("施药日期"),
            "pesticide_name": pest.get("药剂名称"),
            "field_code": field_code,
            "check_items": ["农药残留安全检测", "施药量合规检测"],
            "identity_basis": {
                "pesticide_id": pesticide_id,
                "field_code": field_code,
                "rule": "同一次施药+同一块本田的实际样袋身份",
            },
            "home_sample_bags": [self._bag_view(b) for b in home],
            "other_field_bags": [self._bag_view(b) for b in other_fields],
            "qualified_bag": self._bag_view(holder) if holder else None,
            "has_active_qualification":
                self.has_active_qualification(pesticide_id, field_code),
            "already_checked": holder is not None
            and holder.get("bag_status") in {BAG_TESTING, BAG_DONE},
            "waiting_request_count": sum(
                1 for b in home
                for r in self.requests(b) if r.get("request_status") == REQ_WAITING
            ),
            "message": self._receipt_message(holder, home, other_fields),
        }

    def _receipt_message(
        self,
        holder: dict[str, Any] | None,
        home: list[dict[str, Any]],
        other_fields: list[dict[str, Any]],
    ) -> str:
        if holder and holder.get("bag_status") == BAG_DONE:
            return f"本田样袋 {holder.get('sample_code')} 已实际出结果，沿用历史凭据。"
        if holder and holder.get("bag_status") == BAG_TESTING:
            return f"本田样袋 {holder.get('sample_code')} 已实际开测。"
        if holder and holder.get("bag_status") == BAG_READY:
            return f"本田样袋 {holder.get('sample_code')} 持有本检验轮次开测资格。"
        if any(r.get("request_status") == REQ_WAITING for b in home for r in self.requests(b)):
            return "本田存在等待受理的候补请求，尚未实际开测。"
        if other_fields:
            return "同药异田已有样袋，但不能替代本田结果，本田尚未检测。"
        return "本田暂无实际开测资格样袋，可凭原施药单送检/复检。"

    # ------------------------------------------------------------- 送检受理
    def submit_sample(self, pesticide_id: int, field_code: str, sample_code: str,
                      bag_role: str = "original", operator: str = "") -> dict[str, Any]:
        """植保侧用原施药单送检样袋；空登记号同样可以建袋（凭真实来路识别）。"""
        pest = store.find("pesticide", pesticide_id)
        if not pest:
            return {"ok": False, "error": f"植保记录 {pesticide_id} 不存在"}
        field_code = str(field_code or pest.get("田块编号", "")).strip()
        if not field_code:
            return {"ok": False, "error": "缺少田块编号，无法确定样品归属"}
        role = "supplement" if bag_role == "supplement" else "original"
        with store.edit(MODULE):
            rows = self.bags()
            # 原样身份唯一：同一施药+同田+original 只允许一只
            if role == "original" and self.find_origin(pesticide_id, field_code):
                return {"ok": False, "error": "该施药本田已存在原样袋，补检请使用 supplement 身份"}
            bag_id = _next_id(rows)
            bag = {
                "id": bag_id,
                "physical_id": f"PHYS-{pesticide_id}-{bag_id}",
                "pesticide_id": pesticide_id,
                "application_no": pest.get("登记编号") or f"PEST-LOCAL-{pesticide_id}",
                "field_code": field_code,
                "sample_code": str(sample_code or "").strip(),
                "bag_role": role,
                "bag_status": BAG_DRAFT,
                "operator": operator,
                "qualified": False,
                "requests": [],
                "code_history": [],
                "result_ref": None,
            }
            rows.append(bag)
        self._sync_ledger(pesticide_id, field_code)
        return {"ok": True, "message": "样袋已凭原施药单送检，等待检测岗受理",
                "bag": self._bag_view(self.find_bag(bag["id"]))}

    def request_recheck(self, bag_id: int, operator: str = "") -> dict[str, Any]:
        """检测岗收到候补（补检样袋）请求；只登记请求，不实际开测。"""
        with store.edit(MODULE):
            bag = self.find_bag(bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
            if any(r.get("request_status") == REQ_WAITING for r in self.requests(bag)):
                return {"ok": False, "error": "该样袋已有等待受理的请求，请勿重复提交"}
            request_id = _next_id(self.requests(bag))
            req = {
                "request_id": request_id,
                "request_type": "复检受理",
                "request_status": REQ_WAITING,
                "operator": operator,
                "pesticide_id": bag.get("pesticide_id"),
                "field_code": bag.get("field_code"),
            }
            bag.setdefault("requests", []).append(req)
            if bag.get("bag_status") != BAG_REVOKED:
                bag["bag_status"] = BAG_DRAFT
            pesticide_id, field_code = bag["pesticide_id"], bag["field_code"]
            view = self._bag_view(bag)
        self._sync_ledger(pesticide_id, field_code)
        return {"ok": True, "message": "候补请求已送达检测岗，等待受理", "request": req,
                "bag": view}

    def resume_request(self, pesticide_id: int, field_code: str) -> dict[str, Any]:
        """复检答复中断后，凭原请求恢复受理（无登记编号的旧样同样可恢复）。"""
        home = self.home_bags(pesticide_id, field_code)
        waiting = [
            (b, r) for b in home for r in self.requests(b)
            if r.get("request_status") == REQ_WAITING
        ]
        if not waiting:
            return {"ok": False, "error": "没有可恢复的等待受理请求"}
        bag, req = waiting[0]
        return {"ok": True, "message": "已凭原请求恢复受理", "request": req,
                "bag": self._bag_view(bag)}

    # ----------------------------------------------------- 检测岗两条处置路径
    def verify_physical_identity(self, bag_id: int, operator: str = "") -> dict[str, Any]:
        """路径一：台上核对 R4 实物身份 → 保留原样、收回候补受理。"""
        with store.edit(MODULE):
            bag = self.find_bag(bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
            if bag.get("bag_status") not in {BAG_READY, BAG_TESTING, BAG_DONE}:
                return {"ok": False, "error": "原样尚未持有资格，无法核对保留"}
            # 收回同施药同田所有候补等待请求
            withdrawn: list[dict[str, Any]] = []
            for other in self.home_bags(bag["pesticide_id"], bag["field_code"]):
                if int(other.get("id", -1)) == int(bag_id):
                    continue
                for req in self.requests(other):
                    if req.get("request_status") == REQ_WAITING:
                        req["request_status"] = REQ_WITHDRAWN
                        req["operator"] = operator
                        withdrawn.append(req)
                if other.get("bag_status") == BAG_DRAFT:
                    other["bag_status"] = BAG_REVOKED
                    other["qualified"] = False
            pesticide_id, field_code = bag["pesticide_id"], bag["field_code"]
            kept_view, withdrawn_copy = self._bag_view(bag), [dict(r) for r in withdrawn]
        self._sync_ledger(pesticide_id, field_code)
        return {
            "ok": True,
            "message": f"已核对样袋 {bag.get('sample_code')} 实物身份，保留原样并收回候补受理",
            "kept_bag": kept_view,
            "withdrawn_requests": withdrawn_copy,
        }

    def revoke_qualification(self, bag_id: int, operator: str = "") -> dict[str, Any]:
        """路径二前提：核实 R4 尚未开测，撤销其本轮试验资格。"""
        with store.edit(MODULE):
            bag = self.find_bag(bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
            if bag.get("bag_status") == BAG_TESTING:
                return {"ok": False, "error": "样袋已实际开测，不能撤销试验资格"}
            if bag.get("bag_status") == BAG_DONE:
                return {"ok": False, "error": "样袋已实际出结果，沿用历史凭据，不能撤销"}
            bag["bag_status"] = BAG_REVOKED
            bag["qualified"] = False
            for req in self.requests(bag):
                if req.get("request_status") in {REQ_WAITING, REQ_ACCEPTED}:
                    req["request_status"] = REQ_REVOKED
                    req["operator"] = operator
            pesticide_id, field_code = bag["pesticide_id"], bag["field_code"]
            view = self._bag_view(bag)
        self._sync_ledger(pesticide_id, field_code)
        return {"ok": True,
                "message": f"样袋 {bag.get('sample_code')} 尚未开测，本轮试验资格已撤销",
                "bag": view}

    def accept_recheck(self, supplement_bag_id: int, operator: str = "") -> dict[str, Any]:
        """路径二：把同一检验安排改给候补袋（原样须已撤销且未开测）。"""
        with store.edit(MODULE):
            bag = self.find_bag(supplement_bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {supplement_bag_id} 不存在"}
            home = self.home_bags(bag["pesticide_id"], bag["field_code"])
            blockers = [
                b for b in home
                if int(b.get("id", -1)) != int(supplement_bag_id)
                and b.get("bag_status") in {BAG_READY, BAG_TESTING, BAG_DONE}
            ]
            if blockers:
                names = "、".join(str(b.get("sample_code")) for b in blockers)
                return {"ok": False,
                        "error": f"原样 {names} 仍持有资格或已开测，请先撤销其资格"}
            # 同轮次只允许一只本田样袋具备实际开测资格
            bag["bag_status"] = BAG_READY
            bag["qualified"] = True
            for req in self.requests(bag):
                if req.get("request_status") == REQ_WAITING:
                    req["request_status"] = REQ_ACCEPTED
                    req["operator"] = operator
            if not self.requests(bag):
                bag.setdefault("requests", []).append({
                    "request_id": 1,
                    "request_type": "复检受理",
                    "request_status": REQ_ACCEPTED,
                    "operator": operator,
                    "pesticide_id": bag.get("pesticide_id"),
                    "field_code": bag.get("field_code"),
                })
            pesticide_id, field_code = bag["pesticide_id"], bag["field_code"]
            view = self._bag_view(bag)
        self._sync_ledger(pesticide_id, field_code)
        return {"ok": True,
                "message": f"同一检验安排已改给候补袋 {bag.get('sample_code')}", "bag": view}

    def start_test(self, bag_id: int, inspector: str = "") -> dict[str, Any]:
        """检测员从品质检测尝试开测：同一轮次本田只允许一只样袋实际开测。"""
        with store.edit(MODULE):
            bag = self.find_bag(bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
            if bag.get("bag_status") == BAG_DRAFT:
                return {"ok": False,
                        "error": f"样袋 {bag.get('sample_code')} 尚未取得受理资格，不能开测"}
            if bag.get("bag_status") == BAG_REVOKED:
                return {"ok": False,
                        "error": f"样袋 {bag.get('sample_code')} 的试验资格已撤销，原请求可查"}
            if bag.get("bag_status") == BAG_DONE:
                return {"ok": False,
                        "error": f"样袋 {bag.get('sample_code')} 已出结果，沿用历史凭据"}
            if bag.get("bag_status") == BAG_TESTING:
                return {"ok": False,
                        "error": f"样袋 {bag.get('sample_code')} 已在实际开测中"}
            # 互斥：本田另一只样袋已经开测/出结果则拒绝
            holder = self.qualified_bag(bag["pesticide_id"], bag["field_code"])
            if holder is not None and int(holder.get("id", -1)) != int(bag_id) \
                    and holder.get("bag_status") in {BAG_TESTING, BAG_DONE, BAG_READY}:
                return {
                    "ok": False,
                    "error": f"本检验轮次资格已由样袋 {holder.get('sample_code')} 取得，"
                             f"样袋 {bag.get('sample_code')} 维持等待/撤销",
                }
            bag["bag_status"] = BAG_TESTING
            bag["qualified"] = True
            bag["inspector"] = inspector
            pesticide_id, field_code = bag["pesticide_id"], bag["field_code"]
            view = self._bag_view(bag)
        self._sync_ledger(pesticide_id, field_code)
        return {"ok": True, "message": f"样袋 {bag.get('sample_code')} 实际开测", "bag": view}

    def complete_test(self, bag_id: int, result: str, inspector: str = "") -> dict[str, Any]:
        """实际出结果：结果凭据绑定实物身份，之后改号也能追查真正做过的检测。"""
        with store.edit(MODULE):
            bag = self.find_bag(bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
            if bag.get("bag_status") != BAG_TESTING:
                return {"ok": False, "error": "样袋尚未实际开测，不能出具结果"}
            bag["bag_status"] = BAG_DONE
            bag["检测结果"] = result
            bag["result_ref"] = {
                "physical_id": _physical_id(bag),
                "sample_code": bag.get("sample_code"),
                "pesticide_id": bag.get("pesticide_id"),
                "field_code": bag.get("field_code"),
                "result": result,
                "inspector": inspector,
            }
            pesticide_id, field_code = bag["pesticide_id"], bag["field_code"]
            view = self._bag_view(bag)
        self._sync_ledger(pesticide_id, field_code)
        return {"ok": True, "message": f"样袋 {bag.get('sample_code')} 已出结果", "bag": view}

    # ------------------------------------------------------------- 编号更正
    def renumber(self, bag_id: int, new_code: str, operator: str = "") -> dict[str, Any]:
        """用原送检单提交改号：编号更正不丢失原样身份。

        - 未开测：只改当前编号，记录 code_history；
        - 已实际出结果：历史凭据（result_ref）保留原编号与实物身份，仍可追查。
        """
        new_code = str(new_code or "").strip()
        if not new_code:
            return {"ok": False, "error": "新样袋编号不能为空"}
        with store.edit(MODULE):
            bag = self.find_bag(bag_id)
            if bag is None:
                return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
            old_code = bag.get("sample_code")
            if self.find_by_code(new_code) is not None and new_code != old_code:
                return {"ok": False, "error": f"编号 {new_code} 已被其他样袋占用"}
            bag.setdefault("code_history", []).append(
                {"from": old_code, "to": new_code, "operator": operator}
            )
            bag["sample_code"] = new_code
            # 历史凭据原样保留，physical_id 不变 → 原样身份不丢失
            view, physical = self._bag_view(bag), _physical_id(bag)
        return {"ok": True, "message": "编号已更正，实物身份与历史检测凭据保留",
                "bag": view, "physical_id": physical}

    def trace_identity(self, bag_id: int) -> dict[str, Any]:
        """追查样袋真实来路与做过的检测（即使编号被更正）。"""
        bag = self.find_bag(bag_id)
        if bag is None:
            return {"ok": False, "error": f"样袋 {bag_id} 不存在"}
        pest = store.find("pesticide", bag.get("pesticide_id"))
        return {
            "ok": True,
            "bag": self._bag_view(bag),
            "physical_id": _physical_id(bag),
            "origin": {
                "pesticide_id": bag.get("pesticide_id"),
                "application_no": bag.get("application_no"),
                "field_code": bag.get("field_code"),
                "spray_date": pest.get("施药日期") if pest else None,
                "pesticide_name": pest.get("药剂名称") if pest else None,
            },
            "code_history": bag.get("code_history", []),
            "result_ref": bag.get("result_ref"),
            "requests": self.requests(bag),
        }

    # ----------------------------------------------------------------- 视图
    def _bag_view(self, bag: dict[str, Any] | None) -> dict[str, Any] | None:
        if bag is None:
            return None
        return {
            "id": bag.get("id"),
            "physical_id": _physical_id(bag),
            "pesticide_id": bag.get("pesticide_id"),
            "application_no": bag.get("application_no"),
            "field_code": bag.get("field_code"),
            "sample_code": bag.get("sample_code"),
            "bag_role": bag.get("bag_role"),
            "bag_status": bag.get("bag_status"),
            "qualified": bool(bag.get("qualified")),
            "inspector": bag.get("inspector"),
            "requests": self.requests(bag),
            "code_history": bag.get("code_history", []),
            "result_ref": bag.get("result_ref"),
        }


residue_service = ResidueService()
