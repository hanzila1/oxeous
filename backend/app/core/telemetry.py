"""
Oxeous Private Founder Telemetry Engine (GDPR-Clean · Zero Third-Party Trackers).

Persists operational & usage telemetry (audits, GIS uploads, FTW snaps, timelapses,
chat queries, dossier exports) locally in SQLite WAL AND mirrors every event as JSONL
to an Azure Storage Append Blob (`TELEMETRY_BLOB_SAS_URL`) so stats survive Azure
Container App redeploys and stay synced across Uvicorn workers.

Privacy Guarantee:
  - NEVER stores raw uploaded polygon coordinates or raw client IP addresses.
  - Uses a salted 8-char SHA-256 session hash so repeat usage from the same tester
    can be counted without storing personal IP logs.
  - Optional instant phone alerts via `ADMIN_WEBHOOK_URL` (Discord / Telegram / Slack / Teams).
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import logging
import os
import sqlite3
import tempfile
import threading
import time
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import httpx
from fastapi import Request

from ..config import get_settings

logger = logging.getLogger(__name__)

_STARTED_AT = time.time()
_DB_LOCK = threading.Lock()
_LAST_BLOB_SYNC = 0.0
_BLOB_INIT_DONE = False


def _get_db_path() -> str:
    settings = get_settings()
    base = settings.tile_cache_dir or tempfile.gettempdir()
    os.makedirs(base, exist_ok=True)
    return os.path.join(base, "oxeous_telemetry.db")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_get_db_path(), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    return conn


def init_telemetry_db() -> None:
    with _DB_LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_events (
                    event_id TEXT PRIMARY KEY,
                    ts_utc TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    user_email TEXT DEFAULT '',
                    client_hint TEXT DEFAULT '',
                    commodity TEXT DEFAULT '',
                    country_code TEXT DEFAULT '',
                    country_name TEXT DEFAULT '',
                    area_ha REAL DEFAULT 0.0,
                    verdict TEXT DEFAULT '',
                    risk_score REAL DEFAULT 0.0,
                    deforestation_ha REAL DEFAULT 0.0,
                    duration_ms INTEGER DEFAULT 0,
                    file_format TEXT DEFAULT '',
                    plot_count INTEGER DEFAULT 1,
                    status TEXT DEFAULT 'ok',
                    detail TEXT DEFAULT ''
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tel_ts ON telemetry_events(ts_utc);")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tel_type ON telemetry_events(event_type);")
            conn.commit()
        finally:
            conn.close()


def extract_request_meta(request: Optional[Request]) -> dict[str, str]:
    """Extract privacy-clean session hash, device hint, and optional signed-in email."""
    if request is None:
        return {"session_id": "sess_internal", "client_hint": "internal", "user_email": ""}

    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    raw_ip = xff or (request.client.host if request.client else "unknown")
    ua = (request.headers.get("user-agent") or "")[:160]
    settings = get_settings()
    salt = settings.auth_secret_key[:16]
    sess_hash = hashlib.sha256(f"{salt}:{raw_ip}:{ua}".encode("utf-8")).hexdigest()[:8]

    # Detect country/region header if set by Azure Front Door / Cloudflare / reverse proxy
    geo = (
        request.headers.get("x-country")
        or request.headers.get("cf-ipcountry")
        or request.headers.get("x-azure-clientip-country")
        or ""
    ).strip().upper()

    # Compact browser/OS hint without full UA fingerprint
    ua_l = ua.lower()
    browser = (
        "Edge" if "edg/" in ua_l else
        "Chrome" if "chrome/" in ua_l else
        "Firefox" if "firefox/" in ua_l else
        "Safari" if "safari/" in ua_l else
        "API/Script"
    )
    os_name = (
        "Windows" if "windows" in ua_l else
        "macOS" if "macintosh" in ua_l or "mac os" in ua_l else
        "iOS" if "iphone" in ua_l or "ipad" in ua_l else
        "Android" if "android" in ua_l else
        "Linux" if "linux" in ua_l else
        "Other"
    )
    hint = f"{browser}/{os_name}" + (f" · {geo}" if geo else "")

    # Optional authenticated user email (never fails if unauthenticated)
    user_email = ""
    auth_hdr = request.headers.get("authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        try:
            from ..api.routes.auth import verify_token
            payload = verify_token(auth_hdr.split(" ", 1)[1].strip())
            if payload and payload.get("email"):
                user_email = str(payload["email"])
        except Exception:
            pass

    return {
        "session_id": f"s_{sess_hash}",
        "client_hint": hint,
        "user_email": user_email,
    }


def _insert_events_local(events: list[dict[str, Any]]) -> None:
    if not events:
        return
    init_telemetry_db()
    with _DB_LOCK:
        conn = _connect()
        try:
            conn.executemany(
                """
                INSERT OR IGNORE INTO telemetry_events (
                    event_id, ts_utc, event_type, session_id, user_email, client_hint,
                    commodity, country_code, country_name, area_ha, verdict, risk_score,
                    deforestation_ha, duration_ms, file_format, plot_count, status, detail
                ) VALUES (
                    :event_id, :ts_utc, :event_type, :session_id, :user_email, :client_hint,
                    :commodity, :country_code, :country_name, :area_ha, :verdict, :risk_score,
                    :deforestation_ha, :duration_ms, :file_format, :plot_count, :status, :detail
                )
                """,
                events,
            )
            conn.commit()
        finally:
            conn.close()


def _append_blob_url(sas_url: str, extra_param: str) -> str:
    sep = "&" if "?" in sas_url else "?"
    return f"{sas_url}{sep}{extra_param}"


async def _ensure_append_blob_exists(client: httpx.AsyncClient, sas_url: str) -> None:
    global _BLOB_INIT_DONE
    if _BLOB_INIT_DONE:
        return
    try:
        r_head = await client.head(sas_url)
        if r_head.status_code == 200:
            _BLOB_INIT_DONE = True
            return
        if r_head.status_code == 404:
            r_put = await client.put(
                sas_url,
                headers={
                    "x-ms-blob-type": "AppendBlob",
                    "x-ms-version": "2020-10-02",
                    "Content-Length": "0",
                },
            )
            if r_put.status_code in (200, 201):
                _BLOB_INIT_DONE = True
    except Exception as exc:
        logger.debug("Telemetry AppendBlob init skipped: %s", exc)


async def _push_event_to_azure_blob(event: dict[str, Any]) -> None:
    settings = get_settings()
    sas_url = (settings.telemetry_blob_sas_url or "").strip()
    if not sas_url:
        return
    payload = (json.dumps(event, separators=(",", ":")) + "\n").encode("utf-8")
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            await _ensure_append_blob_exists(client, sas_url)
            url = _append_blob_url(sas_url, "comp=appendblock")
            r = await client.put(
                url,
                content=payload,
                headers={
                    "x-ms-version": "2020-10-02",
                    "Content-Length": str(len(payload)),
                },
            )
            if r.status_code == 404:
                # Blob deleted externally -> recreate and retry once
                global _BLOB_INIT_DONE
                _BLOB_INIT_DONE = False
                await _ensure_append_blob_exists(client, sas_url)
                await client.put(
                    url,
                    content=payload,
                    headers={
                        "x-ms-version": "2020-10-02",
                        "Content-Length": str(len(payload)),
                    },
                )
    except Exception as exc:
        logger.debug("Telemetry Azure Blob append skipped: %s", exc)


async def sync_from_azure_blob(force: bool = False) -> bool:
    """Hydrate local SQLite from the persistent Azure Append Blob (survives redeploys)."""
    global _LAST_BLOB_SYNC
    settings = get_settings()
    sas_url = (settings.telemetry_blob_sas_url or "").strip()
    if not sas_url:
        return False
    now = time.time()
    if not force and (now - _LAST_BLOB_SYNC) < 15.0:
        return True
    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r = await client.get(sas_url)
            if r.status_code == 404:
                await _ensure_append_blob_exists(client, sas_url)
                _LAST_BLOB_SYNC = now
                return True
            if r.status_code != 200:
                return False
            parsed: list[dict[str, Any]] = []
            for line in r.text.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict) and obj.get("event_id"):
                        parsed.append(obj)
                except Exception:
                    continue
            if parsed:
                _insert_events_local(parsed)
            _LAST_BLOB_SYNC = now
            return True
    except Exception as exc:
        logger.debug("Telemetry Azure Blob sync skipped: %s", exc)
        return False


async def _send_admin_webhook(event: dict[str, Any]) -> None:
    """Optional instant phone ping via Telegram, Discord, or Slack/Teams webhook."""
    settings = get_settings()
    hook = (settings.admin_webhook_url or "").strip()
    if not hook:
        return
    if event["event_type"] not in ("plot_audit", "file_upload", "dossier_export"):
        return

    etype = event["event_type"]
    who = event["user_email"] or event["session_id"]
    if etype == "plot_audit":
        comm = (event["commodity"] or "plot").upper()
        loc = event["country_name"] or event["country_code"] or "Unknown"
        verdict = (event["verdict"] or "ok").upper()
        area = f"{event['area_ha']:.1f} ha" if event["area_ha"] else "?"
        dur = f"{event['duration_ms'] / 1000:.1f}s"
        msg = f"Oxeous Audit | {comm} · {loc} ({area}) -> {verdict} ({event['risk_score']:.0f}/100) | {dur} | {who}"
    elif etype == "file_upload":
        msg = f"Oxeous GIS Upload | {event['file_format']} ({event['plot_count']} plots) | {who} ({event['client_hint']})"
    else:
        msg = f"Oxeous Export | {event['detail'] or etype} | {who}"

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            if "api.telegram.org" in hook:
                # Supports full Telegram sendMessage URL including ?chat_id=...
                sep = "&" if "?" in hook else "?"
                await client.get(f"{hook}{sep}text={urllib.parse.quote(msg)}")
            elif "discord.com/api/webhooks" in hook or "discordapp.com/api/webhooks" in hook:
                await client.post(hook, json={"content": msg})
            else:
                await client.post(hook, json={"text": msg})
    except Exception as exc:
        logger.debug("Admin webhook notify skipped: %s", exc)


def record_event(
    event_type: str,
    request: Optional[Request] = None,
    *,
    commodity: str = "",
    country_code: str = "",
    country_name: str = "",
    area_ha: float = 0.0,
    verdict: str = "",
    risk_score: float = 0.0,
    deforestation_ha: float = 0.0,
    duration_ms: int = 0,
    file_format: str = "",
    plot_count: int = 1,
    status: str = "ok",
    detail: str = "",
) -> None:
    """Record a telemetry event non-blockingly to SQLite + Azure Append Blob + optional webhook."""
    try:
        meta = extract_request_meta(request)
        now_dt = datetime.now(timezone.utc)
        ts_utc = now_dt.isoformat().replace("+00:00", "Z")
        ev_hash = hashlib.sha256(
            f"{ts_utc}:{event_type}:{meta['session_id']}:{commodity}:{area_ha}:{time.perf_counter_ns()}".encode("utf-8")
        ).hexdigest()[:16]

        event: dict[str, Any] = {
            "event_id": ev_hash,
            "ts_utc": ts_utc,
            "event_type": event_type,
            "session_id": meta["session_id"],
            "user_email": meta["user_email"],
            "client_hint": meta["client_hint"],
            "commodity": str(commodity or "").lower()[:32],
            "country_code": str(country_code or "").upper()[:8],
            "country_name": str(country_name or "")[:64],
            "area_ha": round(float(area_ha or 0.0), 2),
            "verdict": str(verdict or "").lower()[:32],
            "risk_score": round(float(risk_score or 0.0), 1),
            "deforestation_ha": round(float(deforestation_ha or 0.0), 2),
            "duration_ms": int(duration_ms or 0),
            "file_format": str(file_format or "")[:32],
            "plot_count": int(plot_count or 1),
            "status": str(status or "ok")[:16],
            "detail": str(detail or "")[:180],
        }
        _insert_events_local([event])

        # Schedule async Azure Blob append & optional instant alert without blocking API responses
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(_push_event_to_azure_blob(event))
            loop.create_task(_send_admin_webhook(event))
        except RuntimeError:
            pass
    except Exception as exc:
        logger.debug("Telemetry record skipped: %s", exc)


async def build_pulse_summary(days: int = 30) -> dict[str, Any]:
    """Compute live Founder Pulse summary metrics + breakdowns + recent events."""
    init_telemetry_db()
    blob_synced = await sync_from_azure_blob(force=True)
    settings = get_settings()

    now = datetime.now(timezone.utc)
    cutoff_dt = now - timedelta(days=max(1, min(365, days)))
    cutoff_iso = cutoff_dt.isoformat().replace("+00:00", "Z")
    today_prefix = now.strftime("%Y-%m-%d")
    last_7d_iso = (now - timedelta(days=7)).isoformat().replace("+00:00", "Z")

    with _DB_LOCK:
        conn = _connect()
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM telemetry_events WHERE ts_utc >= ? ORDER BY ts_utc DESC LIMIT 5000",
                    (cutoff_iso,),
                ).fetchall()
            ]
        finally:
            conn.close()

    audits = [r for r in rows if r["event_type"] == "plot_audit"]
    uploads = [r for r in rows if r["event_type"] == "file_upload"]
    exports = [r for r in rows if r["event_type"] in ("dossier_export", "carveout_download")]
    errors = [r for r in rows if r["status"] != "ok"]

    unique_sessions = len({r["session_id"] for r in rows if r["session_id"]})
    today_audits = sum(1 for r in audits if str(r["ts_utc"]).startswith(today_prefix))
    last_7d_audits = sum(1 for r in audits if str(r["ts_utc"]) >= last_7d_iso)

    compliant_cnt = sum(1 for r in audits if r["verdict"] in ("compliant", "low_risk"))
    non_compliant_cnt = sum(1 for r in audits if r["verdict"] in ("non_compliant", "at_risk"))
    total_ha_audited = round(sum(float(r["area_ha"] or 0.0) for r in audits), 1)
    durations = [int(r["duration_ms"]) for r in audits if int(r["duration_ms"] or 0) > 0]
    avg_audit_ms = int(sum(durations) / len(durations)) if durations else 0

    by_commodity = Counter(r["commodity"] for r in audits if r["commodity"])
    by_country = Counter(
        (r["country_name"] or r["country_code"])
        for r in audits
        if (r["country_name"] or r["country_code"])
    )
    by_event = Counter(r["event_type"] for r in rows)
    by_format = Counter(r["file_format"] for r in uploads if r["file_format"])

    # Daily bar series (last min(days, 14) days)
    span = min(days, 14)
    daily_map: dict[str, dict[str, int]] = {}
    for i in range(span - 1, -1, -1):
        d_str = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        daily_map[d_str] = {"date": d_str, "audits": 0, "events": 0}
    for r in rows:
        d_str = str(r["ts_utc"])[:10]
        if d_str in daily_map:
            daily_map[d_str]["events"] += 1
            if r["event_type"] == "plot_audit":
                daily_map[d_str]["audits"] += 1

    # Check live GEE readiness flag quickly (no blocking GEE call)
    try:
        from ..tools.eudr.gee_tile_server import _initialized as gee_ready
    except Exception:
        gee_ready = False

    return {
        "generated_at_utc": now.isoformat().replace("+00:00", "Z"),
        "window_days": days,
        "health": {
            "status": "online",
            "version": settings.version,
            "uptime_seconds": int(time.time() - _STARTED_AT),
            "gee_initialized": bool(gee_ready),
            "storage_mode": (
                "Azure Append Blob + SQLite WAL (Persistent)"
                if (settings.telemetry_blob_sas_url and blob_synced)
                else "Local SQLite WAL (Set TELEMETRY_BLOB_SAS_URL for deploy persistence)"
            ),
            "webhook_configured": bool(settings.admin_webhook_url),
            "error_count": len(errors),
            "error_rate_pct": round((len(errors) / len(rows)) * 100.0, 1) if rows else 0.0,
            "avg_audit_seconds": round(avg_audit_ms / 1000.0, 1),
        },
        "kpis": {
            "total_events": len(rows),
            "total_audits": len(audits),
            "today_audits": today_audits,
            "last_7d_audits": last_7d_audits,
            "unique_sessions": unique_sessions,
            "total_uploads": len(uploads),
            "total_exports": len(exports),
            "compliant_audits": compliant_cnt,
            "non_compliant_audits": non_compliant_cnt,
            "total_area_ha_audited": total_ha_audited,
        },
        "breakdowns": {
            "by_commodity": [{"name": k, "count": v} for k, v in by_commodity.most_common(10)],
            "by_country": [{"name": k, "count": v} for k, v in by_country.most_common(12)],
            "by_event_type": [{"name": k, "count": v} for k, v in by_event.most_common(10)],
            "by_upload_format": [{"name": k, "count": v} for k, v in by_format.most_common(10)],
        },
        "daily_series": list(daily_map.values()),
        "recent_events": rows[:100],
    }


async def export_pulse_csv(days: int = 30) -> str:
    summary = await build_pulse_summary(days=days)
    init_telemetry_db()
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=max(1, min(365, days)))).isoformat().replace("+00:00", "Z")
    with _DB_LOCK:
        conn = _connect()
        try:
            rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM telemetry_events WHERE ts_utc >= ? ORDER BY ts_utc DESC LIMIT 10000",
                    (cutoff_iso,),
                ).fetchall()
            ]
        finally:
            conn.close()

    buf = io.StringIO()
    cols = [
        "ts_utc", "event_type", "session_id", "user_email", "client_hint",
        "commodity", "country_code", "country_name", "area_ha", "verdict",
        "risk_score", "deforestation_ha", "duration_ms", "file_format",
        "plot_count", "status", "detail",
    ]
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow(r)
    return buf.getvalue()
