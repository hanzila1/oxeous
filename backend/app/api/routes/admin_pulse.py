"""
Private Founder-Only Telemetry API (`/admin/pulse/*`).

Completely hidden from public OpenAPI docs (`include_in_schema=False`) and gated
behind constant-time `X-Oxeous-Admin-Key` validation (returns 404 when key is
missing or invalid so the route is undiscoverable).
"""
from __future__ import annotations

import hmac
from typing import Any, Optional

from fastapi import APIRouter, Header, HTTPException, Query, Response

from ...config import get_settings
from ...core.telemetry import build_pulse_summary, export_pulse_csv

router = APIRouter(prefix="/admin/pulse", tags=["admin"], include_in_schema=False)

_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, OPTIONS",
    "Access-Control-Allow-Headers": "X-Oxeous-Admin-Key, Content-Type",
}


def _verify_admin_key(header_key: Optional[str], query_key: Optional[str] = None) -> None:
    expected = (get_settings().oxeous_admin_key or "").strip()
    supplied = (header_key or query_key or "").strip()
    # Return 404 (not 401/403) so unauthorized probes cannot discover the endpoint
    if not expected or not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=404, detail="Not Found")


@router.options("/summary")
@router.options("/export.csv")
async def pulse_preflight() -> Response:
    return Response(status_code=204, headers=_CORS_HEADERS)


@router.get("/summary")
async def get_founder_pulse_summary(
    days: int = Query(default=30, ge=1, le=365),
    x_oxeous_admin_key: Optional[str] = Header(default=None),
) -> Response:
    _verify_admin_key(x_oxeous_admin_key)
    import json
    payload = await build_pulse_summary(days=days)
    return Response(
        content=json.dumps(payload),
        media_type="application/json",
        headers={**_CORS_HEADERS, "Cache-Control": "no-store"},
    )


@router.get("/export.csv")
async def get_founder_pulse_csv(
    days: int = Query(default=30, ge=1, le=365),
    key: Optional[str] = Query(default=None),
    x_oxeous_admin_key: Optional[str] = Header(default=None),
) -> Response:
    _verify_admin_key(x_oxeous_admin_key, key)
    csv_text = await export_pulse_csv(days=days)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            **_CORS_HEADERS,
            "Content-Disposition": f'attachment; filename="oxeous_founder_pulse_{days}d.csv"',
            "Cache-Control": "no-store",
        },
    )
