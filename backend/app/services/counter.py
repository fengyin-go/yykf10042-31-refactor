"""柜台领用凭据（柜台侧）：柜台签出的凭据可独立回查，终端掉电后凭实际签收继续办。

与工作台领用单分开办理：
  - 柜台签出：可凭工作台已留的放行凭据，也可按待接的原确认（维修确认）独立签出；
  - 实际交出：柜台当面交出并登记实际签收，迟到的实领结果随后在工作台补登；
  - 工作台撤回联动：未交出的凭据置「已作废」，已交出的保留并据原单待交回。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.store import store

# 柜台凭据仍可据此交出/追踪的状态。
SLIP_LIVE_STATUSES = ("已签出", "已交出")


class CounterService:
    MODULE = "counterslip"
    ENTITY = "柜台凭据"
    LIST_FIELDS = [
        "柜台凭据", "关联领用单", "关联维修", "工器具套号", "班组", "领班",
        "放行凭据", "签出时间", "交出时间", "状态备注",
    ]
    STATUS_ORDER = ["已签出", "已交出", "已交回", "已作废"]

    def list_slips(self) -> list[dict[str, Any]]:
        return list(store.rows(self.MODULE))

    def get_slip(self, slip_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, slip_id)

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _next_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def sign_out(self, payload: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
        counter_ref = str(payload.get("柜台凭据") or "").strip()
        tool_set = str(payload.get("工器具套号") or "").strip()
        team = str(payload.get("班组") or "").strip()
        release_ref = str(payload.get("放行凭据") or "").strip()
        maintenance_id = payload.get("关联维修")
        if not counter_ref:
            return None, "柜台签出必须提供可独立回查的柜台凭据"
        if not tool_set or not team:
            return None, "缺少工器具套号或班组，不能柜台签出"
        with store.edit(self.MODULE):
            slip_rows = store.editable_rows(self.MODULE)
            if any(s.get("柜台凭据") == counter_ref for s in slip_rows):
                return None, f"柜台凭据 {counter_ref} 已存在，不能重复签出"

            # 优先按工作台已留的放行凭据回查原单；否则按待接的原确认（维修）独立签出。
            order = None
            order_rows = store.rows("toollending")
            if release_ref:
                order = next((o for o in order_rows if o.get("放行凭据") == release_ref), None)

            confirmed_maintenance = None
            if maintenance_id not in (None, ""):
                try:
                    mid = int(str(maintenance_id).strip())
                except (TypeError, ValueError):
                    return None, "关联维修编号无效"
                record = store.find("maintenance", mid)
                if (record is None or record.get("status") != "已确认"
                        or store.first_action("maintenance", mid, "确认维修") is None):
                    return None, "关联维修未确认或已撤回，不能在柜台签出"
                confirmed_maintenance = record
                if order is None:
                    order = next(
                        (o for o in order_rows
                         if o.get("关联维修") == mid and o.get("工器具套号") == tool_set),
                        None,
                    )
            # 两条可独立回查路径：工作台放行凭据，或待接的原确认（已确认维修）。
            if order is None and confirmed_maintenance is None:
                return None, "找不到可回查的放行凭据或原确认，不能独立签出"

            slip = {
                "id": self._next_id(slip_rows),
                "柜台凭据": counter_ref,
                "关联领用单": order["id"] if order else None,
                "关联维修": order.get("关联维修") if order else confirmed_maintenance["id"],
                "工器具套号": tool_set,
                "班组": team,
                "领班": payload.get("领班") or (order.get("领班") if order else ""),
                "放行凭据": release_ref or (order.get("放行凭据") if order else ""),
                "签出时间": self._now(),
                "交出时间": None,
                "柜台实领": False,
                "状态备注": payload.get("状态备注") or "柜台当面签出，待实际交出",
                "status": "已签出",
                "pending": True,
                "abnormal": False,
            }
            slip_rows.append(slip)

            if order is not None:
                lending = store.editable_rows("toollending")
                target = next(o for o in lending if o["id"] == order["id"])
                target["柜台凭据"] = counter_ref
                if target.get("status") in ("待放行", "已放行"):
                    target["status"] = "已签出"
                    target["pending"] = True
        return slip, "柜台凭据已签出"

    def hand_over(self, slip_id: int) -> tuple[dict[str, Any] | None, str]:
        """柜台当面交出工具并实际签收；可重复回查，不重复生效。"""
        with store.edit(self.MODULE):
            slip = store.find(self.MODULE, slip_id)
            if slip is None:
                return None, f"柜台凭据 {slip_id} 不存在或已归档"
            if slip.get("status") == "已作废":
                return None, "柜台凭据已作废，不能交出"
            if slip.get("柜台实领") is True:
                # 掉电重送：只回查首次实际交出事实。
                return slip, "柜台凭据已实际交出"
            slip["柜台实领"] = True
            slip["status"] = "已交出"
            slip["pending"] = False
            slip["交出时间"] = self._now()
            slip["状态备注"] = "柜台已实际交出并签收"

            order_id = slip.get("关联领用单")
            if order_id is not None:
                lending = store.editable_rows("toollending")
                order = next((o for o in lending if o["id"] == order_id), None)
                if order is not None:
                    order["柜台实领"] = True
                    # 已被撤回联动置为待交回的单子保持待交回；其余登记为已实领，关单另行办理。
                    if order.get("status") != "待交回":
                        order["status"] = "已实领"
                        order["pending"] = True
        return slip, "工器具已实际交出并签收"
