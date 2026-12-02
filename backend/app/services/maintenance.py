"""维修记录领域服务：确认维修消耗备件后更新备件现有数量，关联故障上报与工器具领用。

查找记录、解析动作、写终态与首办回查统一走基类共用规则；
本模块只保留备件消耗与撤回时的领用资格联动。
维修记录消费原样的确认办理回执（动作首办台账）受理领用资格。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class MaintenanceService(BaseModuleService):
    MODULE = "maintenance"
    ENTITY = "维修记录"
    OPERATION_TERM = "确认维修"
    LIST_FIELDS = ["维修日期", "维修内容", "更换部件", "维修人员", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["维修日期", "维修内容", "更换部件"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认维修": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def consume_spare(self, part_name: str) -> bool:
        """维修更换部件后扣减备件存量。"""
        spare_rows = store.rows("sparepart")
        for s in spare_rows:
            if s.get("备件名称") == part_name and s.get("status") == "已确认":
                qty = int(s.get("现有数量", 0))
                if qty > 0:
                    s["现有数量"] = str(qty - 1)
                    return True
        return False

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
        if target == "已确认":
            part = str(entry.get("更换部件", ""))
            if part:
                consumed = self.consume_spare(part)
                if not consumed:
                    entry["abnormal"] = True
        return None

    def _after_status_write(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        context: dict[str, Any],
    ) -> None:
        # 撤回未领（柜台尚未实际交出）的维修：关掉领用资格；已实领的转待交回。
        if target != "已撤回":
            return
        maintenance_id = entry["id"]
        lending_rows = store.editable_rows("toollending")
        slip_rows = store.editable_rows("counterslip")
        for order in lending_rows:
            if order.get("关联维修") != maintenance_id:
                continue
            if order.get("柜台实领") is True:
                if order.get("status") != "已交回":
                    order["status"] = "待交回"
                    order["pending"] = True
                # 已实际交出的柜台凭据保留，领班须按原单办理交回，不能注销。
            else:
                order["status"] = "已取消"
                order["pending"] = False
                order["abnormal"] = True
                for slip in slip_rows:
                    if slip.get("关联领用单") == order["id"] and slip.get("status") != "已作废":
                        slip["status"] = "已作废"
                        slip["pending"] = False
                        slip["abnormal"] = True
