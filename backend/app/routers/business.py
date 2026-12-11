"""跨模块业务链路 API：串联多个农事领域服务。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.schemas import (
    CompleteTestPayload,
    RecheckPayload,
    RecheckResumePayload,
    RenumberPayload,
    SampleSubmitPayload,
    StartTestPayload,
)
from app.services import SERVICES
from app.services.residue import residue_service

router = APIRouter(prefix="/api/business", tags=["跨模块业务"])


@router.get("/field-soil/{field_id}")
def field_to_soil(field_id: int):
    """地块登记 → 土壤检测匹配"""
    svc = SERVICES.get("field")
    if not svc:
        raise HTTPException(500, "field 服务未就绪")
    result = svc.match_soil_data(field_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/field-water/{field_id}")
def field_water_sources(field_id: int):
    """地块 → 灌溉水源匹配"""
    svc = SERVICES.get("field")
    if not svc:
        raise HTTPException(500, "field 服务未就绪")
    result = svc.match_water_sources(field_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/seed-seaplan/{seed_id}")
def seed_to_seasonplan(seed_id: int):
    """种子选型 → 种植计划关联"""
    svc = SERVICES.get("seed")
    if not svc:
        raise HTTPException(500, "seed 服务未就绪")
    result = svc.relate_seasonplan(seed_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "关联失败"))
    return result


@router.get("/fertilize-quality/{fertilize_id}")
def fertilize_to_quality(fertilize_id: int):
    """施肥执行 → 质检建议"""
    svc = SERVICES.get("fertilize")
    if not svc:
        raise HTTPException(500, "fertilize 服务未就绪")
    result = svc.suggest_quality_check(fertilize_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/pesticide-quality/{pesticide_id}")
def pesticide_to_quality(pesticide_id: int):
    """农药喷洒 → 药残检测建议"""
    svc = SERVICES.get("pesticide")
    if not svc:
        raise HTTPException(500, "pesticide 服务未就绪")
    result = svc.suggest_residue_check(pesticide_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/harvest-storage/{harvest_id}")
def harvest_to_storage(harvest_id: int):
    """收割完成 → 仓储入库建议"""
    svc = SERVICES.get("harvest")
    if not svc:
        raise HTTPException(500, "harvest 服务未就绪")
    result = svc.to_storage_entry(harvest_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/drying-quality/{batch_id}")
def drying_to_quality(batch_id: int):
    """烘干完成 → 水分质检建议"""
    svc = SERVICES.get("drying")
    if not svc:
        raise HTTPException(500, "drying 服务未就绪")
    result = svc.suggest_moisture_check(batch_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "生成失败"))
    return result


@router.get("/task-machine/{task_id}")
def task_to_machine(task_id: int):
    """任务调度 → 农机调配"""
    svc = SERVICES.get("task")
    if not svc:
        raise HTTPException(500, "task 服务未就绪")
    result = svc.match_machine(task_id)
    if not result.get("ok"):
        raise HTTPException(404, result.get("error", "匹配失败"))
    return result


@router.get("/change-hold-plan")
def change_hold_plan():
    """变更签收 → 种植计划 action_hold 阻塞检查"""
    svc = SERVICES.get("change")
    if not svc:
        raise HTTPException(500, "change 服务未就绪")
    return svc.check_hold_plan()


@router.get("/progress-dashboard")
def progress_dashboard():
    """进度看板 → 汇总所有模块状态"""
    svc = SERVICES.get("progress")
    if not svc:
        raise HTTPException(500, "progress 服务未就绪")
    return svc.aggregate_all_modules()


@router.get("/handover-freeze")
def handover_freeze():
    """农事交接 → 冻结未完成项"""
    svc = SERVICES.get("handover")
    if not svc:
        raise HTTPException(500, "handover 服务未就绪")
    return svc.freeze_incomplete()


# ---------------------------------------------------------------- 药残样袋链路
def _unwrap(result: dict):
    """领域服务返回 ok=False 时统一转 409，前端与脚本能拿到可读原因。"""
    if not result.get("ok"):
        raise HTTPException(409, result.get("error", "操作被业务规则拒绝"))
    return result


@router.post("/pesticide-quality/{pesticide_id}/submit")
def submit_residue_sample(pesticide_id: int, payload: SampleSubmitPayload):
    """植保入口：用原施药单实际领取送检（空登记号的旧样同样受理）。"""
    return _unwrap(residue_service.submit_sample(
        pesticide_id, payload.field_code, payload.sample_code,
        payload.bag_role, payload.operator,
    ))


@router.post("/residue-bags/{bag_id}/recheck-request")
def request_recheck(bag_id: int, payload: RecheckPayload):
    """补检样袋送到检测岗：登记候选请求，尚未开始检测。"""
    return _unwrap(residue_service.request_recheck(bag_id, payload.operator))


@router.post("/pesticide-quality/{pesticide_id}/resume-recheck")
def resume_recheck(pesticide_id: int, payload: RecheckResumePayload):
    """复检答复中断后，凭原请求恢复受理（无登记编号旧样可恢复）。"""
    return _unwrap(residue_service.resume_request(pesticide_id, payload.field_code))


@router.post("/residue-bags/{bag_id}/verify-identity")
def verify_bag_identity(bag_id: int, payload: RecheckPayload):
    """路径一：台上核对 R4 实物身份，保留原样、收回候补受理。"""
    return _unwrap(residue_service.verify_physical_identity(bag_id, payload.operator))


@router.post("/residue-bags/{bag_id}/revoke")
def revoke_bag(bag_id: int, payload: RecheckPayload):
    """路径二前提：核实 R4 尚未开测，撤销本轮试验资格。"""
    return _unwrap(residue_service.revoke_qualification(bag_id, payload.operator))


@router.post("/residue-bags/{bag_id}/accept-recheck")
def accept_recheck(bag_id: int, payload: RecheckPayload):
    """路径二：同一检验安排改给候补袋。"""
    return _unwrap(residue_service.accept_recheck(bag_id, payload.operator))


@router.post("/residue-bags/{bag_id}/renumber")
def renumber_bag(bag_id: int, payload: RenumberPayload):
    """用原送检单提交改号：编号更正不丢失原样身份与历史凭据。"""
    return _unwrap(residue_service.renumber(bag_id, payload.new_code, payload.operator))


@router.post("/residue-bags/{bag_id}/start-test")
def start_bag_test(bag_id: int, payload: StartTestPayload):
    """检测员从品质检测尝试开测：一轮本田仅一只样袋能实际开测。"""
    return _unwrap(residue_service.start_test(bag_id, payload.inspector))


@router.post("/residue-bags/{bag_id}/complete-test")
def complete_bag_test(bag_id: int, payload: CompleteTestPayload):
    """实际出结果，凭据绑定实物身份，改号后仍可追查。"""
    return _unwrap(residue_service.complete_test(bag_id, payload.result, payload.inspector))


@router.get("/residue-bags")
def list_residue_bags():
    """检测工作台：全部实际样袋及等待受理请求。"""
    return SERVICES["quality"].workbench_bags()


@router.get("/residue-bags/{bag_id}")
def get_residue_bag(bag_id: int):
    """样袋身份与历史检测凭据追查。"""
    return _unwrap(residue_service.trace_identity(bag_id))