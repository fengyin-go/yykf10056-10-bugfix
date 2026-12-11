"""品质检测领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

检测工作台不自行拼接「药剂名称/登记编号」匹配条件，所有药残样袋的开测资格、
身份追查与复检状态都委托 residue_service，保证与植保入口依据同一份实际样袋身份。
"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.residue import residue_service


class QualityService(BaseModuleService):
    MODULE = "quality"
    ENTITY = "品质检测"
    OPERATION_TERM = "确认检测"
    ACTION_HOLD = None
    LIST_FIELDS = ["检测日期", "样本编号", "检测项目", "检测结果", "田块编号", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["检测日期", "样本编号", "检测项目"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认检测": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # ------------------------------------------------------- 检测岗实际开测
    def workbench_bags(self) -> dict:
        """检测工作台视角：列出全部实际样袋及其资格/请求状态。"""
        bags = [residue_service._bag_view(bag) for bag in residue_service.bags()]
        waiting = [
            view for view in bags
            if any(r.get("request_status") == "等待受理" for r in (view or {}).get("requests", []))
        ]
        return {"ok": True, "bags": bags, "waiting_count": len(waiting)}

    def try_start_test(self, bag_id: int, inspector: str = "") -> dict:
        """检测员从品质检测尝试开测。

        同一检验轮次只允许一只本田样袋实际拿到检验；未获资格的样袋返回其
        等待/撤销原请求，且同药异田的结果不会让本田通过。
        """
        return residue_service.start_test(bag_id, inspector)

    def trace_sample(self, bag_id: int) -> dict:
        """报告/待办追查：实际采用的样袋、原施药编号与历史检测凭据。"""
        return residue_service.trace_identity(bag_id)
