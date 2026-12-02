"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

from app.seed import SEED_ROWS


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )
            # 动作首办台账：同一 (模块, 记录, 动作) 只落一份首办结果，重送只回查。
            db.execute(
                "CREATE TABLE IF NOT EXISTS action_ledger ("
                "module TEXT NOT NULL, entry_id INTEGER NOT NULL, action TEXT NOT NULL, "
                "message TEXT NOT NULL, entry TEXT NOT NULL, handled_at TEXT NOT NULL, "
                "PRIMARY KEY (module, entry_id, action))"
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            records = self.read(db, module)
            # 事务内缓存：根模块随上下文写入；经 editable_rows 登记的其他模块在退出时一并落盘。
            state = {"db": db, "root": module, "cache": {module: records}, "touched": {module}}
            token = self.active.set(state)
            try:
                yield
                for name in state["touched"]:
                    db.execute(
                        "INSERT INTO modules(name, records) VALUES(?,?) "
                        "ON CONFLICT(name) DO UPDATE SET records=excluded.records",
                        (name, json.dumps(state["cache"][name], ensure_ascii=False)),
                    )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        state = self.active.get()
        if state:
            db = state["db"]
            cache = state["cache"]
            if module in cache:
                return cache[module]
            loaded = self.read(db, module)
            cache[module] = loaded
            return loaded
        with closing(self.connect()) as db:
            return self.read(db, module)

    def editable_rows(self, module):
        """在当前事务里登记一个跨模块写：缓存记录并在退出时随根模块一起落盘。"""
        state = self.active.get()
        if state is None:
            raise RuntimeError("editable_rows 只能在 store.edit 事务内调用")
        cache = state["cache"]
        if module not in cache:
            cache[module] = self.read(state["db"], module)
        state["touched"].add(module)
        return cache[module]

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    # ---- 动作首办台账（与业务写在同一事务、同一连接里提交）----
    def first_action(self, module: str, entry_id: int, action: str) -> dict[str, Any] | None:
        state = self.active.get()
        db = state["db"] if state else None
        if db is None:
            with closing(self.connect()) as conn:
                row = conn.execute(
                    "SELECT message, entry, handled_at FROM action_ledger "
                    "WHERE module=? AND entry_id=? AND action=?",
                    (module, entry_id, action),
                ).fetchone()
        else:
            row = db.execute(
                "SELECT message, entry, handled_at FROM action_ledger "
                "WHERE module=? AND entry_id=? AND action=?",
                (module, entry_id, action),
            ).fetchone()
        if row is None:
            return None
        return {
            "message": row[0],
            "entry": json.loads(row[1]),
            "handled_at": row[2],
        }

    def record_action(
        self,
        module: str,
        entry_id: int,
        action: str,
        message: str,
        entry: dict[str, Any],
        handled_at: str,
    ) -> None:
        state = self.active.get()
        if state is None:
            raise RuntimeError("record_action 只能在 store.edit 事务内调用")
        state["db"].execute(
            "INSERT OR IGNORE INTO action_ledger VALUES (?,?,?,?,?,?)",
            (module, entry_id, action, message,
             json.dumps(entry, ensure_ascii=False), handled_at),
        )

    def action_receipts(self, module: str, entry_id: int) -> list[dict[str, Any]]:
        """一条记录的全部已生效事实：确认与撤回各自可查。"""
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT action, message, entry, handled_at FROM action_ledger "
                "WHERE module=? AND entry_id=? ORDER BY handled_at",
                (module, entry_id),
            ).fetchall()
        return [
            {
                "action": action,
                "message": message,
                "entry": json.loads(entry),
                "handled_at": handled_at,
            }
            for action, message, entry, handled_at in rows
        ]

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
