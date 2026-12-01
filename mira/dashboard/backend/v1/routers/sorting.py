"""Sorting policy, live engine and recorded-session replay API."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from mira.exceptions import ConfigError
from mira.sorting import SortPolicy

from ..sorting_service import MAX_REPLAY_DETECTIONS, sorting_service

router = APIRouter(tags=["Sorting"])


class StartRequest(BaseModel):
    driver: Literal["simulated"] | None = None


class ReplayRequest(BaseModel):
    session_id: str
    policy: dict[str, Any] | None = None


@router.get("/sorting/policy")
def get_policy() -> dict[str, Any]:
    return sorting_service.get_policy()


@router.put("/sorting/policy")
def put_policy(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return sorting_service.save_policy(payload)
    except ConfigError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/sorting/policy/default")
def get_default_policy() -> dict[str, Any]:
    return SortPolicy().to_dict()


@router.post("/sorting/replay")
def replay(payload: ReplayRequest) -> dict[str, Any]:
    if payload.policy is None:
        policy = SortPolicy.from_dict(sorting_service.get_policy())
    else:
        try:
            policy = sorting_service.parse_policy(payload.policy)
        except ConfigError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=422, detail=f"Invalid sorting policy: {exc}") from None
    return sorting_service.replay(payload.session_id, policy, max_detections=MAX_REPLAY_DETECTIONS)


@router.post("/sorting/start")
def start(payload: StartRequest | None = None) -> dict[str, Any]:
    try:
        from mira.dashboard.backend.main import camera_service
    except ImportError:
        camera_service = None
    if camera_service is None or not camera_service.is_streaming:
        raise HTTPException(status_code=409, detail="Start the camera stream before live sorting")
    return sorting_service.start(payload.driver if payload else None)


@router.post("/sorting/stop")
def stop() -> dict[str, Any]:
    return sorting_service.stop()


@router.get("/sorting/status")
def status() -> dict[str, Any]:
    return sorting_service.status()


@router.get("/sorting/decisions")
def decisions(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    return sorting_service.list_decisions(limit, offset)


async def on_startup() -> None:
    await sorting_service.on_startup()


async def on_shutdown() -> None:
    await sorting_service.on_shutdown()
