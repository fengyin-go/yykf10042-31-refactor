"""柜台路由：柜台签出与实际交出独立于工作台动作，凭据可独立回查、掉电可续办。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.schemas import ActionResult, CounterSignPayload
from app.services.counter import CounterService

router = APIRouter(prefix="/api/counter", tags=["柜台领用"])
service = CounterService()


@router.get("/slips")
def list_slips() -> dict[str, Any]:
    rows = service.list_slips()
    return {"items": rows, "total": len(rows)}


@router.get("/slips/{slip_id}")
def get_slip(slip_id: int) -> dict[str, Any]:
    slip = service.get_slip(slip_id)
    if slip is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail=f"柜台凭据 {slip_id} 不存在或已归档")
    return slip


@router.post("/sign-out", response_model=ActionResult)
def sign_out(payload: CounterSignPayload) -> ActionResult:
    slip, message = service.sign_out(payload.model_dump())
    return ActionResult(ok=slip is not None, message=message, entry=slip)


@router.post("/slips/{slip_id}/hand-over", response_model=ActionResult)
def hand_over(slip_id: int) -> ActionResult:
    slip, message = service.hand_over(slip_id)
    return ActionResult(ok=slip is not None, message=message, entry=slip)
