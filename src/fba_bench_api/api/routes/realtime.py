from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional, Set

import jwt

from fastapi import (
    APIRouter,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)

from fba_bench_api.core.redis_client import RedisClient
from fba_bench_api.core.state import dashboard_for
from fba_bench_api.models.api import RecentEventsResponse, SimStatus, SimulationSnapshot
from fba_bench_api.core.security import (
    AUTH_ENABLED,
    AUTH_JWT_PUBLIC_KEYS,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["simulation"])


def _extract_ws_token(websocket: WebSocket) -> dict:
    """
    Extract bearer token from Sec-WebSocket-Protocol subprotocol:
    expected subprotocol pattern: 'auth.bearer.token.<JWT>'
    Returns: {"token": str|None, "subprotocol": str|None}
    """
    hdr = websocket.headers.get("sec-websocket-protocol")
    token = None
    chosen = None
    if hdr:
        parts = [p.strip() for p in hdr.split(",") if p.strip()]
        for p in parts:
            if p.startswith("auth.bearer.token."):
                token = p[len("auth.bearer.token.") :]
                chosen = p
                break
    return {"token": token, "subprotocol": chosen}


# Protocol documentation:
# Client -> Server JSON frames:
#   {"type":"subscribe","topic":"topic-name"}
#   {"type":"unsubscribe","topic":"topic-name"}
#   {"type":"publish","topic":"topic-name","data":{...}}
#   {"type":"ping"}
# Server -> Client JSON frames:
#   {"type":"event","topic":"topic-name","data":{...},"ts":"2025-08-18T16:01:00Z"}
#   {"type":"pong","ts":"2025-08-18T16:01:01Z"}
#   {"type":"error","error":"message"}


def _now_iso() -> str:  # Keep as helper for other functions
    return datetime.now(tz=timezone.utc).isoformat()


@router.get(
    "/api/v1/simulation/snapshot",
    tags=["simulation"],
    response_model=SimulationSnapshot,
)
async def get_simulation_snapshot(request: Request) -> SimulationSnapshot:
    """Read an attached dashboard. Price and profit fields use dollars."""
    dashboard = dashboard_for(request)
    if dashboard is None:
        return SimulationSnapshot.from_dashboard_data({}, "idle")
    try:
        raw = dashboard.get_simulation_snapshot()
        status: SimStatus = (
            "running"
            if dashboard.is_running
            else ("stopped" if raw.get("start_time") else "idle")
        )
        return SimulationSnapshot.from_dashboard_data(raw, status)
    except Exception as exc:
        logger.exception("Cannot read the simulation dashboard")
        raise HTTPException(
            status_code=503, detail="Simulation snapshot unavailable"
        ) from exc


@router.get("/api/v1/simulation/events", response_model=RecentEventsResponse)
async def get_recent_events(
    request: Request,
    event_type: Optional[Literal["sales", "commands"]] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    since_tick: Optional[int] = Query(None, ge=0),
) -> RecentEventsResponse:
    """Return recorded activity. Report unavailable history separately from an empty day."""
    dashboard = dashboard_for(request)
    try:
        events = (
            []
            if dashboard is None
            else dashboard.get_recent_events(
                event_type=event_type, limit=limit, since_tick=since_tick
            )
        )
    except Exception as exc:
        logger.exception("Cannot read the simulation event history")
        raise HTTPException(
            status_code=503, detail="Simulation event history unavailable"
        ) from exc
    return RecentEventsResponse(
        events=events,
        event_type=event_type,
        limit=limit,
        total_returned=len(events),
        timestamp=datetime.now(timezone.utc),
        filtered=event_type is not None or since_tick is not None,
        since_tick=since_tick,
    )


@router.websocket("/ws/realtime")
async def websocket_realtime(
    websocket: WebSocket,
    origin: Optional[str] = Header(None),
    token: Optional[str] = Query(None),
):
    """
    Topic-based realtime WebSocket over Redis pub/sub.

    - Supports multiple topics per connection
    - JSON protocol:
        subscribe:   {"type":"subscribe","topic":"X"}
        unsubscribe: {"type":"unsubscribe","topic":"X"}
        publish:     {"type":"publish","topic":"X","data":{...}}
        ping:        {"type":"ping"}
    - Server event: {"type":"event","topic":"X","data":{...},"ts": "..."}
    - Error:        {"type":"error","error":"..."}
    """
    # Authentication (require JWT if configured; allow anonymous only when no public key configured)
    # DISCARDED: public_key, alg, issuer, audience, leeway = _get_jwt_env()
    proto = _extract_ws_token(websocket)
    effective_token = token or proto.get("token")
    selected_subprotocol = proto.get("subprotocol")

    # Security: Authenticate if enabled
    # Centralized auth check using app_factory settings
    if AUTH_ENABLED:
        if not effective_token:
            logger.error("WS connection missing token. Closing.")
            await websocket.close(code=1008)  # Policy Violation
            return

        try:
            # Use centralized keys from app_factory
            # We trust the app_factory to load keys correctly.
            key = AUTH_JWT_PUBLIC_KEYS[0] if AUTH_JWT_PUBLIC_KEYS else None
            if not key:
                # Fallback/Safety: If enabled but no keys, we can't verify. Fail closed.
                logger.error("Auth enabled but no keys configured. Closing.")
                await websocket.close(code=1008)
                return

            payload = jwt.decode(
                effective_token,
                key=key,
                algorithms=["RS256"],
                options={"verify_signature": True},
            )

            agent_id = payload.get("sub")
            if not agent_id:
                logger.error("WS token missing subject (agent_id). Closing.")
                await websocket.close(code=1008)
                return

            logger.info(f"WS Authenticated agent: {agent_id}")

        except jwt.PyJWTError as e:
            logger.error(f"WS token validation failed: {e}. Closing.")
            await websocket.close(code=1008)
            return
    else:
        logger.warning("WS Authentication DISABLED - Allowing anonymous connection.")

    # Accept connection after auth; echo back chosen subprotocol if any
    logger.info("Accepting WebSocket connection (origin=%s)", origin)
    await websocket.accept(subprotocol=selected_subprotocol)
    logger.info("WebSocket connection accepted successfully")

    # Prepare per-connection state
    subscribed_topics: Set[str] = set()
    stop_event = asyncio.Event()
    redis_client = RedisClient()
    pubsub = None

    async def _send_safe(payload: Dict[str, Any]) -> None:
        try:
            logger.debug(
                "Attempting to send WebSocket message: %s",
                payload.get("type", "unknown"),
            )
            await websocket.send_text(json.dumps(payload))
            logger.debug(
                "WebSocket message sent successfully: %s",
                payload.get("type", "unknown"),
            )
        except Exception as exc:
            # Client likely disconnected or backpressure failure; trigger shutdown
            logger.warning(
                "WebSocket send failed, closing connection: %s (payload type: %s)",
                exc,
                payload.get("type", "unknown"),
            )
            stop_event.set()
            raise

    async def _listener_loop():
        # Background task that forwards Redis pubsub messages to this websocket
        try:
            while not stop_event.is_set():
                # If Redis is unavailable, run in degraded mode (no realtime forwarding)
                if pubsub is None:
                    await asyncio.sleep(0.5)
                    continue
                if not subscribed_topics:
                    await asyncio.sleep(0.1)
                    continue
                try:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                except Exception as exc:
                    logger.error("Redis pubsub get_message error: %s", exc)
                    await _send_safe({"type": "error", "error": "redis_error"})
                    stop_event.set()
                    break
                if not message:
                    continue
                # redis-py returns dict with keys: type, channel, data
                msg_type = message.get("type")
                if msg_type != "message":
                    continue
                topic = message.get("channel")
                raw = message.get("data")
                try:
                    data = json.loads(raw) if isinstance(raw, str) else raw
                except Exception:
                    data = {"raw": raw}
                await _send_safe(
                    {"type": "event", "topic": topic, "data": data, "ts": _now_iso()}
                )
        except asyncio.CancelledError:
            pass
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.exception("Listener loop error: %s", exc)
            try:
                await _send_safe({"type": "error", "error": "listener_error"})
            except Exception:
                pass
        finally:
            try:
                if pubsub:
                    await pubsub.close()
            except Exception:
                # Best effort close
                pass

    # Initialize Redis pubsub
    try:
        await redis_client.connect()
        pubsub = redis_client._redis.pubsub()
    except Exception as exc:
        # Degraded mode: keep WS open for ping/pong and protocol-level acks, but no realtime forwarding
        logger.warning("Redis unavailable, running WS in degraded mode: %s", exc)
        pubsub = None
        logger.info("Sending Redis unavailable warning to client")
        try:
            await _send_safe(
                {
                    "type": "warning",
                    "warning": "redis_unavailable",
                    "message": "Realtime updates disabled (Redis unavailable)",
                    "ts": _now_iso(),
                }
            )
        except WebSocketDisconnect:
            logger.info(
                "Client disconnected during Redis warning send, closing connection"
            )
            return

    listener_task = None

    # Acknowledge connection
    logger.info("Sending connection established message to client")
    try:
        await _send_safe(
            {
                "type": "connection_established",
                "message": "Realtime WebSocket connection established",
                "ts": _now_iso(),
                "origin": origin,
            }
        )
    except WebSocketDisconnect:
        logger.info(
            "Client disconnected during connection established send, closing connection"
        )
        return

    malformed_count = 0
    try:
        while not stop_event.is_set():
            try:
                raw = await websocket.receive_text()
            except WebSocketDisconnect:
                break
            except Exception as exc:
                logger.warning("WebSocket receive error: %s", exc)
                break

            try:
                msg = json.loads(raw)
            except Exception:
                malformed_count += 1
                await _send_safe({"type": "error", "error": "invalid_json"})
                if malformed_count >= 3:
                    await websocket.close()
                    break
                continue

            if not isinstance(msg, dict):
                await _send_safe({"type": "error", "error": "invalid_message"})
                continue

            mtype = msg.get("type")
            topic = msg.get("topic")
            data = msg.get("data")

            if mtype == "ping":
                await _send_safe({"type": "pong", "ts": _now_iso()})
                continue

            if mtype == "subscribe":
                if not topic:
                    await _send_safe({"type": "error", "error": "missing_topic"})
                    continue
                if pubsub is None:
                    await _send_safe({"type": "error", "error": "redis_unavailable"})
                    continue
                if topic in subscribed_topics:
                    # idempotent
                    await _send_safe(
                        {"type": "subscribed", "topic": topic, "ts": _now_iso()}
                    )
                    continue
                try:
                    await pubsub.subscribe(topic)
                    subscribed_topics.add(topic)
                    if listener_task is None:
                        listener_task = asyncio.create_task(_listener_loop())
                    logger.info("WS subscribed topic=%s (origin=%s)", topic, origin)
                    await _send_safe(
                        {"type": "subscribed", "topic": topic, "ts": _now_iso()}
                    )
                except Exception as exc:
                    logger.error("Subscribe failed topic=%s: %s", topic, exc)
                    await _send_safe({"type": "error", "error": "redis_error"})
                continue

            if mtype == "unsubscribe":
                if not topic:
                    await _send_safe({"type": "error", "error": "missing_topic"})
                    continue
                if pubsub is None:
                    await _send_safe({"type": "error", "error": "redis_unavailable"})
                    continue
                if topic not in subscribed_topics:
                    # no-op
                    await _send_safe(
                        {"type": "unsubscribed", "topic": topic, "ts": _now_iso()}
                    )
                    continue
                try:
                    await pubsub.unsubscribe(topic)
                    subscribed_topics.discard(topic)
                    logger.info("WS unsubscribed topic=%s (origin=%s)", topic, origin)
                    await _send_safe(
                        {"type": "unsubscribed", "topic": topic, "ts": _now_iso()}
                    )
                except Exception as exc:
                    logger.error("Unsubscribe failed topic=%s: %s", topic, exc)
                    await _send_safe({"type": "error", "error": "redis_error"})
                continue

            if mtype == "publish":
                if not topic or data is None:
                    await _send_safe(
                        {"type": "error", "error": "missing_topic_or_data"}
                    )
                    continue
                if pubsub is None:
                    await _send_safe({"type": "error", "error": "redis_unavailable"})
                    continue
                try:
                    await redis_client.publish(topic, json.dumps(data))
                except Exception as exc:
                    logger.error("Publish failed topic=%s: %s", topic, exc)
                    await _send_safe({"type": "error", "error": "redis_error"})
                continue

            # Unknown type
            await _send_safe({"type": "error", "error": "unknown_type"})

    finally:
        stop_event.set()
        try:
            if listener_task:
                listener_task.cancel()
        except Exception:
            pass
        try:
            if pubsub:
                await pubsub.close()
        except Exception:
            pass
        try:
            await redis_client.close()
        except Exception:
            pass
        try:
            await websocket.close()
        except Exception:
            pass


# Back-compat alias: keep /ws/events endpoint working by delegating to /ws/realtime
@router.websocket("/ws/events")
async def websocket_events(websocket: WebSocket, origin: Optional[str] = Header(None)):
    await websocket_realtime(websocket, origin)
