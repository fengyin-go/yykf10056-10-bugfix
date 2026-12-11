"""药残样袋错位修复的端到端验收脚本（仅用标准库，按场景独立重置数据库）。

运行：.venv/bin/python verify_scenario.py
"""
from __future__ import annotations

import importlib
import os
import sqlite3
import sys
import traceback
from pathlib import Path

os.environ.setdefault("WORKBENCH_DB", str(Path(__file__).parent / "runtime" / "verify.sqlite3"))
DB_PATH = Path(os.environ["WORKBENCH_DB"])


def reset_db() -> None:
    """删掉验证库，强制 store 用最新 SEED_ROWS 重新建库。"""
    for name in ("app.store", "app.seed", "app.services.residue",
                 "app.services.pesticide", "app.services.quality", "app.services"):
        sys.modules.pop(name, None)
    if DB_PATH.exists():
        DB_PATH.unlink()


passed: list[str] = []
failed: list[tuple[str, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        passed.append(name)
        print(f"  ✓ {name}")
    else:
        failed.append((name, detail))
        print(f"  ✗ {name} {detail}")


def scenario_receipt_and_basis() -> None:
    print("\n[场景1] 空登记号不报错 / 样品归属对齐 / 同药异田不误算 / 共用判定依据")
    reset_db()
    from app.services.pesticide import PesticideService
    from app.services.quality import QualityService
    from app.services.residue import residue_service
    from app.store import store

    pest_svc = PesticideService()
    quality_svc = QualityService()

    # 1.1 无登记编号的甲田旧样（pesticide id=6）：旧实现会报错，现在应正常出回执
    r6 = pest_svc.suggest_residue_check(6)
    check("空登记号植保记录仍能出具回执", r6.get("ok") is True, str(r6))
    check("回执标记登记号缺失", r6.get("registration_missing") is True)
    check("旧样按真实来路识别为甲田", r6.get("field_code") == "甲田")
    check("等待中的候补不被误算成已检测", r6.get("already_checked") is False)
    check("等待请求计数为 1", r6.get("waiting_request_count") == 1)
    check("实际采用样袋显示为尚无资格", r6.get("qualified_bag") is None)

    # 1.2 甲田 R4（id=4）：原样已受理，补检候补等待中 → 甲田尚未实际开测
    r4 = pest_svc.suggest_residue_check(4)
    check("甲田回执识别持有资格的原样 R4",
          (r4.get("qualified_bag") or {}).get("sample_code") == "R4", str(r4))
    check("甲田还没实际开测/出结果", r4.get("already_checked") is False)
    check("甲田回执能看到两只甲田候选（原样+补检）", len(r4.get("home_sample_bags", [])) == 2)
    check("乙田样袋归入 other_field 而非本田",
          [b["sample_code"] for b in r4.get("other_field_bags", [])] == ["R4-Y"])

    # 1.3 乙田（id=5）已出结果，不能替甲田通过
    check("乙田结果不影响甲田判定",
          residue_service.qualified_bag(4, "甲田")["sample_code"] == "R4"
          and residue_service.qualified_bag(4, "甲田")["bag_status"] == "已受理")
    r5 = pest_svc.suggest_residue_check(5)
    check("乙田自身回执显示已出结果", r5.get("already_checked") is True)

    # 1.4 两处共用同一份实际样袋身份判定
    same = (residue_service.has_active_qualification(4, "甲田")
            is True)
    wb = quality_svc.workbench_bags()
    check("检测工作台读到同一份样袋身份（4 只）", len(wb["bags"]) == 4, str(wb))
    check("植保与检测共用资格判定", same and wb["waiting_count"] == 2)

    # 1.5 复检状态已同步到施药台账
    ledger4 = store.find("pesticide", 4)
    ledger5 = store.find("pesticide", 5)
    ledger6 = store.find("pesticide", 6)
    check("甲田台账复检状态=复检已受理", ledger4.get("复检状态") == "复检已受理",
          ledger4.get("复检状态"))
    check("乙田台账复检状态=复检已完成", ledger5.get("复检状态") == "复检已完成")
    check("无登记号旧样台账=待复检", ledger6.get("复检状态") == "待复检",
          ledger6.get("复检状态"))


def scenario_keep_original() -> None:
    print("\n[场景2] 路径一：核对 R4 实物身份 → 保留原样、收回候补；两名检测员开测互斥")
    reset_db()
    from app.services.residue import residue_service

    # 两名检测员先各试一次：补检袋 R4-B（id=2）还在等待，不能开测
    denied = residue_service.start_test(2, inspector="检测员乙")
    check("候补袋未获资格时开测被拒", denied.get("ok") is False, str(denied))
    # 原样 R4（id=1）可实际开测
    started = residue_service.start_test(1, inspector="检测员甲")
    check("原样 R4 可由检测员甲实际开测", started.get("ok") is True
          and started["bag"]["bag_status"] == "实际开测中", str(started))
    # 同一轮次另一名检测员再尝试候补袋 → 仍然拒绝，候补维持等待
    denied2 = residue_service.start_test(2, inspector="检测员乙")
    check("同轮次第二只甲田样袋不能再开测", denied2.get("ok") is False)
    bag2 = residue_service.find_bag(2)
    check("被拒候补袋仍可查到等待中的原请求",
          any(r["request_status"] == "等待受理" for r in bag2["requests"]))

    # 台上核对 R4 实物身份 → 保留原样、收回候补受理
    verify = residue_service.verify_physical_identity(1, operator="检测岗孙九")
    check("核对实物身份后保留原样", verify.get("ok") is True
          and verify["kept_bag"]["sample_code"] == "R4")
    check("候补受理被收回",
          [r["request_status"] for r in verify["withdrawn_requests"]] == ["已收回"])
    bag2_after = residue_service.find_bag(2)
    check("候补袋状态转为已撤销但请求留痕",
          bag2_after["bag_status"] == "已撤销"
          and bag2_after["requests"][0]["request_status"] == "已收回")

    # 出结果并同步台账
    done = residue_service.complete_test(1, result="甲田药残合格", inspector="检测员甲")
    check("原样实际出结果", done.get("ok") is True and done["bag"]["bag_status"] == "已出结果")
    from app.store import store
    check("台账复检状态同步为复检已完成",
          store.find("pesticide", 4).get("复检状态") == "复检已完成")
    # 已出结果不能撤销
    revoke_done = residue_service.revoke_qualification(1)
    check("已实际出结果的样袋不能撤销", revoke_done.get("ok") is False)


def scenario_switch_to_supplement() -> None:
    print("\n[场景3] 路径二：R4 未开测撤销资格 → 同一检验安排改给候补袋")
    reset_db()
    from app.services.residue import residue_service
    from app.store import store

    # 候补袋先尝试开测 → 拒绝（资格还在 R4）
    denied = residue_service.start_test(2, inspector="检测员乙")
    check("改派前候补袋不能开测", denied.get("ok") is False)
    # R4 尚未开测（已受理），可撤销
    revoked = residue_service.revoke_qualification(1, operator="检测岗孙九")
    check("未开测 R4 的试验资格可撤销", revoked.get("ok") is True
          and revoked["bag"]["bag_status"] == "已撤销", str(revoked))
    check("R4 原请求标记为已撤销并留痕",
          revoked["bag"]["requests"][0]["request_status"] == "已撤销")
    # 把同一检验安排改给候补袋 R4-B
    accepted = residue_service.accept_recheck(2, operator="检测岗孙九")
    check("同一检验安排改给候补袋", accepted.get("ok") is True
          and accepted["bag"]["sample_code"] == "R4-B"
          and accepted["bag"]["bag_status"] == "已受理", str(accepted))
    # 两名检测员分别尝试：R4（已撤销）失败、R4-B 成功
    r4_try = residue_service.start_test(1, inspector="检测员甲")
    check("被撤销的 R4 不能再开测且能查到撤销原请求", r4_try.get("ok") is False)
    rb_try = residue_service.start_test(2, inspector="检测员乙")
    check("候补袋 R4-B 实际拿到检验并开测", rb_try.get("ok") is True
          and rb_try["bag"]["bag_status"] == "实际开测中", str(rb_try))
    # 同轮次只有一只甲田样袋持有资格
    holder = residue_service.qualified_bag(4, "甲田")
    check("本田仅 R4-B 一只持有实际资格",
          holder["sample_code"] == "R4-B" and holder["bag_status"] == "实际开测中")
    check("台账复检状态随改派同步为检测中",
          store.find("pesticide", 4).get("复检状态") == "复检检测中")


def scenario_blocked_switch() -> None:
    print("\n[场景3b] 原样仍持资格时，检验安排不能改派给候补袋")
    reset_db()
    from app.services.residue import residue_service

    blocked = residue_service.accept_recheck(2)
    check("原样仍持资格时改派被拦截", blocked.get("ok") is False)
    # 乙田已检结果同样不能让甲田候补直接获得资格
    check("甲田候补依旧等待受理",
          any(r["request_status"] == "等待受理"
              for r in residue_service.find_bag(2)["requests"]))


def scenario_renumber_identity() -> None:
    print("\n[场景4] 改号不丢身份：未开测改号 / 已出结果沿用历史凭据可追查")
    reset_db()
    from app.services.residue import residue_service

    # R4 编号正在更正：用原送检单改号
    rn = residue_service.renumber(1, "R4-NEW", operator="检测岗孙九")
    check("未开测样袋可改号", rn.get("ok") is True
          and rn["bag"]["sample_code"] == "R4-NEW")
    check("改号后实物身份不变", rn["physical_id"] == "PHYS-4-1")
    check("改号历史留痕", rn["bag"]["code_history"][0]["from"] == "R4"
          and rn["bag"]["code_history"][0]["to"] == "R4-NEW")
    # 按新编号能找到，旧编号不再命中；空编号不会误命中
    check("新编号可查到同一只样袋",
          residue_service.find_by_code("R4-NEW")["physical_id"] == "PHYS-4-1")
    check("旧编号已查不到", residue_service.find_by_code("R4") is None)
    check("空编号不参与匹配", residue_service.find_by_code("") is None)
    # 身份仍绑定原施药与甲田
    trace = residue_service.trace_identity(1)
    check("追溯显示原施药编号与甲田来路",
          trace["origin"]["pesticide_id"] == 4
          and trace["origin"]["field_code"] == "甲田"
          and trace["origin"]["application_no"] == "PEST-R4")

    # 已实际出结果后再改号：历史凭据保留原编号
    residue_service.start_test(1, inspector="检测员甲")
    residue_service.complete_test(1, result="甲田药残合格", inspector="检测员甲")
    rn2 = residue_service.renumber(1, "R4-FINAL")
    check("出结果后仍可改号", rn2.get("ok") is True)
    ref = residue_service.trace_identity(1)["result_ref"]
    check("历史凭据沿用原编号 R4-NEW 与实物身份",
          ref["sample_code"] == "R4-NEW" and ref["physical_id"] == "PHYS-4-1"
          and ref["result"] == "甲田药残合格", str(ref))
    # 重复编号被拒绝
    dup = residue_service.renumber(2, "R4-FINAL")
    check("撞号改号被拒绝", dup.get("ok") is False)


def scenario_unregistered_resume() -> None:
    print("\n[场景5] 无登记编号甲田旧样：中断后凭原请求恢复，旧样按真实来路识别")
    reset_db()
    from app.services.pesticide import PesticideService
    from app.services.residue import residue_service
    from app.store import store

    # 植保页面重新打开（无登记号 id=6），回执可用
    receipt = PesticideService().suggest_residue_check(6)
    check("无登记号旧样回执正常", receipt.get("ok") is True
          and receipt["registration_missing"] is True)
    # 复检答复中断 → 凭原请求恢复受理
    resume = residue_service.resume_request(6, "甲田")
    check("凭原请求恢复受理成功", resume.get("ok") is True
          and resume["bag"]["sample_code"] == "OLD-A", str(resume))
    # 恢复后给旧样受理资格，再由检测员开测
    accept = residue_service.accept_recheck(4, operator="检测岗孙九")
    check("旧样恢复后可受理", accept.get("ok") is True)
    start = residue_service.start_test(4, inspector="检测员甲")
    check("旧样能实际开测", start.get("ok") is True and start["bag"]["bag_status"] == "实际开测中")
    done = residue_service.complete_test(4, result="旧样复检合格", inspector="检测员甲")
    check("旧样实际出结果", done.get("ok") is True)
    # 报告/待办显示实际采用样袋和原施药编号，不把候选或乙田报告算成同一结果
    trace = residue_service.trace_identity(4)
    check("报告显示实际采用样袋 OLD-A", trace["bag"]["sample_code"] == "OLD-A")
    check("报告显示原施药编号（本地占位号）", trace["origin"]["application_no"] == "PEST-LOCAL-6")
    receipt2 = PesticideService().suggest_residue_check(6)
    check("甲田正式结果只认 OLD-A，乙田报告未混入",
          receipt2["qualified_bag"]["sample_code"] == "OLD-A"
          and receipt2["other_field_bags"] == [])
    # 没有等待请求时恢复应被拒绝
    no_wait = residue_service.resume_request(6, "甲田")
    check("无等待请求时恢复被拒绝", no_wait.get("ok") is False)
    # 台账同步
    check("旧样台账复检状态=复检已完成",
          store.find("pesticide", 6).get("复检状态") == "复检已完成")


def main() -> int:
    for fn in (scenario_receipt_and_basis, scenario_keep_original,
               scenario_switch_to_supplement, scenario_blocked_switch,
               scenario_renumber_identity, scenario_unregistered_resume):
        try:
            fn()
        except Exception:  # noqa: BLE001
            failed.append((fn.__name__, traceback.format_exc()))
            print(traceback.format_exc())
    print(f"\n通过 {len(passed)} 项，失败 {len(failed)} 项")
    if failed:
        for name, detail in failed:
            print(f"FAILED: {name}\n{detail}")
        return 1
    print("全部场景验收通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
