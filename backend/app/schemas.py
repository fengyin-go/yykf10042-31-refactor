"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 新增模块（工器具领用）的凭据上下文；既有动作不传该字段，输入输出不变。
    values: dict[str, Any] = Field(default_factory=dict)


class CounterSignPayload(BaseModel):
    柜台凭据: str
    工器具套号: str
    班组: str
    领班: str | None = None
    放行凭据: str | None = None
    关联维修: int | None = None
    状态备注: str | None = None
