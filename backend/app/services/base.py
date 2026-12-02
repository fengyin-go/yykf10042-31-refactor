"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。

共用动作规则（巡检报告与维修记录等不再各写一遍）：
  1. 查找记录：查无此记录按原文案失败；
  2. 解析动作：动作不在 ACTION_RULES 内按原文案失败；
  3. 前置校验与领域副作用：留给 _before_status_write 钩子；
  4. 写入终态：统一写 status/pending，abnormal 由钩子或原规则决定。

同一动作重送时只回查首办结果（store.action_ledger），不重复执行副作用；
首办失败（返回 None 或抛错）不入台账，仍按当前数据重新校验。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    ACTION_HOLD = None

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    # ---- 共用动作规则 -------------------------------------------------
    def run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        action = (action or "").strip()
        with store.edit(self.MODULE):
            # 同一动作重送：只回查首办结果，确认/撤回的生效事实各自独立可查。
            first = store.first_action(self.MODULE, entry_id, action)
            if first is not None:
                return first["entry"], first["message"]
            return self._run_action(entry_id, action, context or {})

    def _run_action(
        self,
        entry_id: int,
        action: str,
        context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        # 1. 查找记录
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        # 2. 解析动作
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        # 3. 前置校验/领域副作用（含 ACTION_HOLD 通用拦截与各模块钩子）
        error = self._before_status_write(entry, action, target, context or {})
        if error is not None:
            return None, error
        # 4. 写入终态
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        if "abnormal" not in entry:
            entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        # 5. 终态后的跨模块联动（如维修撤回联动领用单），失败则整笔动作失败
        self._after_status_write(entry, action, target, context or {})
        message = f"{self.ENTITY}已{action}"
        store.record_action(
            self.MODULE, entry_id, action, message, entry,
            datetime.now(timezone.utc).isoformat(),
        )
        return entry, message

    def _before_status_write(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        context: dict[str, Any],
    ) -> str | None:
        """通用 ACTION_HOLD 拦截；领域模块覆盖时先 super() 再做本域校验。

        返回 None 表示通过；返回字符串表示失败原因（动作不入台账，可重送重试）。
        """
        hold = self.ACTION_HOLD
        if hold and action == hold["action"]:
            field = hold["match_field"]
            if not entry.get(field):
                return f"缺少{field}，无法核验"
            if any(row.get(field) == entry[field] and row["status"] == hold["source_status"]
                   for row in store.rows(hold["source"])):
                return hold["message"]
        return None

    def _after_status_write(
        self,
        entry: dict[str, Any],
        action: str,
        target: str,
        context: dict[str, Any],
    ) -> None:
        """终态写入后的跨模块联动；默认无动作。"""

    def receipts(self, entry_id: int) -> list[dict[str, Any]]:
        return store.action_receipts(self.MODULE, entry_id)

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
