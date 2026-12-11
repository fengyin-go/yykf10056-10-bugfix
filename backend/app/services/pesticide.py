"""植保记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.residue import residue_service


class PesticideService(BaseModuleService):
    MODULE = "pesticide"
    ENTITY = "植保记录"
    OPERATION_TERM = "确认植保"
    ACTION_HOLD = None
    LIST_FIELDS = ["施药日期", "药剂名称", "用量毫升", "防治对象", "田块编号", "登记编号", "复检状态", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["施药日期", "药剂名称", "用量毫升"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认植保": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def suggest_residue_check(self, pesticide_id: int) -> dict:
        """农药喷洒 → 药残检测匹配回执。

        历史缺陷修复：
        - 旧实现用「药剂名称 in quality.登记编号」做匹配，登记号为空时直接报错，
          且把同药异田、仅提交候补请求的样袋误算成已经检测；
        - 现统一委托 residue_service，以「同一次施药 + 同一块本田的实际样袋身份」
          作为唯一判定依据，植保入口与检测工作台共用同一份结论。
        """
        from app.store import store
        pest = store.find(self.MODULE, pesticide_id)
        if not pest:
            return {"ok": False, "error": f"植保记录 {pesticide_id} 不存在"}
        return residue_service.issue_receipt(pesticide_id)
