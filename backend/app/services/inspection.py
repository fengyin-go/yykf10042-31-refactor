"""巡检报告领域服务：确认后异常项数>0自动标记异常，关联巡检路线和航标。

查找记录、解析动作、写终态与首办回查统一走基类共用规则；
本模块只保留本域校验（异常项数解析，无效时按原方式抛错）与航标关联计算。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class InspectionService(BaseModuleService):
    MODULE = "inspection"
    ENTITY = "巡检报告"
    OPERATION_TERM = "确认报告"
    LIST_FIELDS = ["报告日期", "巡检路线", "巡检结果", "异常项数", "登记编号", "负责人", "附注"]
    REQUIRED_FIELDS = ["报告日期", "巡检路线", "巡检结果"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认报告": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def linked_beacon_count(self, route_name: str) -> int:
        """通过巡检路线→航段→航标链，返回该路线下航标数量。"""
        route_rows = store.rows("route")
        waterway_names = []
        for r in route_rows:
            if r.get("路线名称") == route_name:
                segments = str(r.get("包含航段", ""))
                waterway_names = [s.strip() for s in segments.split(",") if s.strip()]
                break
        if not waterway_names:
            return 0
        beacon_rows = store.rows("beacon")
        return sum(1 for b in beacon_rows
                   if b.get("所属航道") in waterway_names and b.get("status") == "已确认")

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
            # 原样保留：异常项数无效时 int(...) 直接抛 ValueError，路由层仍是原 500 失败。
            count = self.linked_beacon_count(str(entry.get("巡检路线", "")))
            entry["异常项数"] = int(entry.get("异常项数", 0))
            entry["abnormal"] = entry["异常项数"] > 0
        return None
