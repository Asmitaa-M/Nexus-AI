"""REST API. There is deliberately NO endpoint that executes remediation; approval only updates a local record."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from app.core.service import NexusService

router = APIRouter(prefix="/api")


def svc(request: Request) -> NexusService:
    return request.app.state.service


class UploadRequest(BaseModel):
    signal: dict[str, Any]
    files: dict[str, str] | None = Field(default=None, description="filename -> text, e.g. logs.jsonl, metrics.csv")


class DecisionRequest(BaseModel):
    status: Literal["pending", "approved", "rejected"]
    actor: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=500)


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    return {"status": "ok", **svc(request).system_status()}


@router.get("/scenarios")
def scenarios(request: Request) -> list[dict[str, Any]]:
    return svc(request).scenarios()


@router.post("/investigations/scenario/{scenario_id}")
def investigate_scenario(scenario_id: str, request: Request) -> dict[str, Any]:
    try:
        return svc(request).investigate_scenario(scenario_id).model_dump(mode="json")
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/investigations")
def investigate_upload(body: UploadRequest, request: Request) -> dict[str, Any]:
    try:
        return svc(request).investigate_upload(body.signal, body.files).model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/investigations")
def list_investigations(request: Request) -> list[dict[str, Any]]:
    return svc(request).list()


@router.get("/investigations/{inv_id}")
def get_investigation(inv_id: str, request: Request) -> dict[str, Any]:
    r = svc(request).get(inv_id)
    if r is None:
        raise HTTPException(404, "investigation not found")
    return r.model_dump(mode="json")


@router.post("/investigations/{inv_id}/approvals/{passport_id}")
def decide(inv_id: str, passport_id: str, body: DecisionRequest, request: Request) -> dict[str, Any]:
    """Records a human decision as a LABEL. Nothing is executed."""
    try:
        r = svc(request).decide(inv_id, passport_id, body.status, body.actor, body.note)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"investigation_id": inv_id, "approval_status": r.approval_package.approval_status if r.approval_package else "pending",
            "executed": False, "note": "Approval recorded. NEXUS AI never executes remediation."}


@router.get("/investigations/{inv_id}/audit")
def audit(inv_id: str, request: Request) -> list[dict[str, Any]]:
    if svc(request).get(inv_id) is None:
        raise HTTPException(404, "investigation not found")
    return [a.model_dump(mode="json") for a in svc(request).audit(inv_id)]


@router.get("/investigations/{inv_id}/export.json")
def export_json(inv_id: str, request: Request) -> dict[str, Any]:
    try:
        return svc(request).export_json(inv_id)
    except KeyError as exc:
        raise HTTPException(404, "investigation not found") from exc


@router.get("/investigations/{inv_id}/export.html", response_class=HTMLResponse)
def export_html(inv_id: str, request: Request) -> str:
    try:
        return svc(request).export_html(inv_id)
    except KeyError as exc:
        raise HTTPException(404, "investigation not found") from exc
