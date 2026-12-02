"""工器具领用单（工作台侧）：凭维修确认办理回执获得领用资格，柜台实际交出与工作台关单分开办理。

状态流转：
  草稿 --提交领用--> 待放行 --工作台放行--> 已放行（留放行凭据，等柜台实际交出）
  已放行/待放行 --柜台签出--> 已签出（柜台凭据可独立回查）
  已放行/已签出 --登记实领--> 已实领（迟到的实领结果单独办理，不混入待办）
  已实领 --工作台关单--> 已关单
  已实领/已关单/待交回 --办理交回--> 已交回（必须按原领用单，凭原凭据）
撤回联动（维修记录撤回时）：未实领 -> 已取消；已实领未交回 -> 待交回。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 仍处于占用状态、未完成交回的领用单状态。
ACTIVE_STATUSES = ("待放行", "已放行", "已签出", "已实领", "已关单", "待交回")
# 柜台已经实际交出工具的状态。
HANDED_OVER_STATUSES = ("已实领", "已关单", "待交回", "已交回")


class ToolLendingService(BaseModuleService):
    MODULE = "toollending"
    ENTITY = "领用单"
    OPERATION_TERM = "提交领用"
    LIST_FIELDS = [
        "登记编号", "关联维修", "工器具套号", "申请班组", "领班",
        "放行凭据", "柜台凭据", "申请时间", "备注",
    ]
    REQUIRED_FIELDS = ["关联维修", "工器具套号", "申请班组"]
    STATUS_ORDER = [
        "草稿", "待放行", "已放行", "已签出",
        "已实领", "已关单", "待交回", "已取消", "已交回",
    ]
    ACTION_RULES = {
        "提交领用": "待放行",
        "工作台放行": "已放行",
        "柜台签出": "已签出",
        "登记实领": "已实领",
        "工作台关单": "已关单",
        "办理交回": "已交回",
    }
    NEGATIVE_ACTIONS: list[str] = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is not None and not entry.get("登记编号"):
            entry["登记编号"] = f"TOOL-{entry['id']:04d}"
        return entry, missing

    # ---- 领域查询 -----------------------------------------------------
    def maintenance_confirmed(self, maintenance_id: int) -> dict[str, Any] | None:
        """消费原样的确认办理回执：维修存在、已确认且台账里查得到「确认维修」首办回执。"""
        record = store.find("maintenance", maintenance_id)
        if record is None or record.get("status") != "已确认":
            return None
        if store.first_action("maintenance", maintenance_id, "确认维修") is None:
            return None
        return record

    def active_order_for_set(
        self, tool_set: str, exclude_id: int | None = None
    ) -> dict[str, Any] | None:
        """同一套工器具在交回前只能有一张生效领用单。"""
        for row in store.rows(self.MODULE):
            if exclude_id is not None and row.get("id") == exclude_id:
                continue
            if row.get("工器具套号") == tool_set and row.get("status") in ACTIVE_STATUSES:
                return row
        return None

    def _find_slip(self, order_id: int) -> dict[str, Any] | None:
        return next(
            (s for s in store.rows("counterslip") if s.get("关联领用单") == order_id),
            None,
        )

    @staticmethod
    def _as_int(value: Any) -> int | None:
        try:
            return int(str(value).strip())
        except (TypeError, ValueError):
            return None

    # ---- 共用动作骨架上的本域校验 -------------------------------------
    def _before_status_write(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        context: dict[str, Any],
    ) -> str | None:
        error = super()._before_status_write(entry, action, target, context)
        if error is not None:
            return error
        status = entry.get("status")
        tool_set = str(entry.get("工器具套号", ""))

        if action == "提交领用":
            maintenance_id = self._as_int(entry.get("关联维修"))
            if maintenance_id is None or self.maintenance_confirmed(maintenance_id) is None:
                return "关联维修未确认或已撤回，不具备工器具领用资格"
            # 另一班可以申请同一套（允许存在多张待放行），但同一套已有占用单时不再受理新申请。
            occupied = self.active_order_for_set(tool_set, exclude_id=entry.get("id"))
            if occupied is not None:
                return f"工器具套号 {tool_set} 已被领用单 {occupied.get('登记编号')} 占用，交回前不能重复领取"
            return None

        if action == "工作台放行":
            if status not in ("待放行",):
                return f"领用单当前为{status}，不能工作台放行"
            occupied = self.active_order_for_set(tool_set, exclude_id=entry.get("id"))
            if occupied is not None:
                return f"工器具套号 {tool_set} 已被领用单 {occupied.get('登记编号')} 占用，不能放行"
            entry["放行凭据"] = f"REL-{entry['id']:04d}"
            return None

        if action == "柜台签出":
            if status not in ("待放行", "已放行"):
                return f"领用单当前为{status}，不能柜台签出"
            counter_ref = str(context.get("柜台凭据") or "").strip()
            if not counter_ref:
                return "柜台签出必须提供可独立回查的柜台凭据"
            if any(s.get("柜台凭据") == counter_ref for s in store.rows("counterslip")):
                return f"柜台凭据 {counter_ref} 已存在，不能重复签出"
            entry["柜台凭据"] = counter_ref
            return None

        if action == "登记实领":
            # 柜台实际交出可能已先于工作台登记写入实领事实：迟到的补登只回查、不报错，
            # 且与当前待办分开办理（不推进关单）。
            if entry.get("柜台实领") is True:
                return None
            if status not in ("已放行", "已签出", "待交回"):
                return f"领用单当前为{status}，没有待登记的实际领出"
            entry["柜台实领"] = True
            return None

        if action == "工作台关单":
            if status != "已实领":
                return f"领用单当前为{status}，须先登记实际领出才能关单"
            return None

        if action == "办理交回":
            if status not in ("已实领", "已关单", "待交回"):
                return f"领用单当前为{status}，不能办理交回"
            credential = str(context.get("交回凭据") or entry.get("柜台凭据") or
                             entry.get("放行凭据") or "").strip()
            if not credential:
                return "交回必须提供原领用单凭据（放行凭据或柜台凭据）"
            if credential not in (str(entry.get("柜台凭据") or ""),
                                  str(entry.get("放行凭据") or "")):
                return "凭据与原领用单不符，不能办理交回"
            slip = self._find_slip(entry["id"])
            if slip is not None and slip.get("柜台实领") is not True:
                return "柜台尚未登记实际交出，不能按原单办理交回"
            entry["交回凭据"] = credential
            return None

        return None

    def _after_status_write(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        context: dict[str, Any],
    ) -> None:
        # 工作台侧动作同步柜台凭据状态，保持两边事实可互相回查。
        slip = self._find_slip(entry["id"])
        if slip is None:
            return
        slip_rows = store.editable_rows("counterslip")
        slip = next(s for s in slip_rows if s.get("id") == slip["id"])
        if action == "柜台签出":
            slip["status"] = "已签出"
            slip["柜台凭据"] = entry.get("柜台凭据")
            slip["pending"] = True
        elif action == "登记实领":
            slip["status"] = "已交出"
            slip["柜台实领"] = True
            slip["pending"] = False
        elif action == "办理交回":
            slip["status"] = "已交回"
            slip["pending"] = False
