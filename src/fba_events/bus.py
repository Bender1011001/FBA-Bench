from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Mapping, MutableMapping
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

logger = logging.getLogger(__name__)

Handler = Callable[[Any], Awaitable[None]]
Selector = Union[type, str]
SubscriptionHandle = Tuple[Selector, Handler]


_global_event_bus: Optional[EventBus] = None


def get_event_bus() -> EventBus:
    global _global_event_bus
    if _global_event_bus is None:
        _global_event_bus = InMemoryEventBus()
    return _global_event_bus


def set_event_bus(bus: EventBus) -> None:
    global _global_event_bus
    _global_event_bus = bus


class EventBus:
    """
    Async-first event bus contract.

    This base class defines the canonical async API. Implementations should be fully async and
    safe for concurrent usage from multiple tasks.

    Methods:
    - publish(event): enqueue and dispatch to matching subscribers
    - subscribe(event_selector, handler): register handler for an event class or string name
    - unsubscribe(handle): remove a previously registered handler
    - start(): start background dispatch loop(s) if required
    - stop(): stop background dispatch loop(s) gracefully
    - start_recording(): enable in-memory event recording
    - get_recorded_events(): retrieve a stable list of summarized recorded events

    Selectors:
    - event class/type: dispatches via isinstance(event, selector)
    - string event name: dispatches when the event's canonical type string matches

    Handlers:
    - async callable(event) -> None (preferred)
    - sync callable(event) -> None (will be wrapped in an async shim)

    Examples:
    - Subscribe to a class:
        async def on_tick(evt): ...
        handle = await bus.subscribe(TickEvent, on_tick)

    - Publish an event:
        await bus.publish(TickEvent(...))

    - Recording:
        await bus.start_recording()
        recorded = await bus.get_recorded_events()
    """

    async def publish(self, event: Any) -> None:
        raise NotImplementedError

    async def subscribe(self, event_selector: Any, handler: Any) -> Any:
        raise NotImplementedError

    async def unsubscribe(self, handle: Any) -> None:
        raise NotImplementedError

    async def start(self) -> None:
        raise NotImplementedError

    async def stop(self) -> None:
        raise NotImplementedError

    async def start_recording(self) -> None:
        raise NotImplementedError

    async def get_recorded_events(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def log_event(self, event: Any, event_type: str, ts: str) -> None:
        """
        Hook for logging/auditing events when they are published.
        Implementations should ensure this is non-blocking and resilient.
        Default is a no-op for compatibility.
        """
        return None


class InMemoryEventBus(EventBus):
    """
    In-memory asyncio-based EventBus implementation.

    Features:
    - asyncio.Queue staging of events
    - Background runner task to drain the queue
    - Concurrent handler execution per event via asyncio.create_task
    - Resilient to handler errors (logged, do not stop the bus)
    - Optional in-memory recording of summarized events for observability

    Recording schema (stable):
    { "event_type": str, "timestamp": str, "data": dict }
    """

    def __init__(self) -> None:
        # Subscribers keyed by either event class or string name
        self._subscribers: MutableMapping[Selector, List[Handler]] = {}
        # compat: defer queue creation to start() to bind to the running loop at start time, not import time
        self._queue: Optional[asyncio.Queue[Tuple[Any, str, str]]] = None
        self._runner_task: Optional[asyncio.Task] = None
        # compat: track the loop used to run the bus for safe teardown/restart
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        # Track handler tasks to enable graceful shutdown/drain
        self._handler_tasks: Set[asyncio.Task] = set()
        # Sentinel object used to request graceful shutdown of runner
        self._STOP = object()

        # Recording controls (defaults hardened for production-safety)
        self._recording_enabled: bool = False  # Default OFF
        self._recorded: List[Dict[str, Any]] = []
        # Cap for recorded events; default 5000, configurable via env
        self._recording_max: int = self._read_recording_max()
        self._recording_truncated: bool = False

        # Logging controls (enabled by default, configurable via env EVENT_LOGGING_ENABLED)
        self._logging_enabled: bool = self._read_logging_enabled()

        # Pre-compiled redaction configuration
        self._redact_key_patterns: List[re.Pattern] = [
            re.compile(pat, re.IGNORECASE)
            for pat in [
                "password",
                "api_key",
                "token",
                "secret",
                "authorization",
                "cookie",
            ]
        ]

        self._started: bool = False
        # Stats counters
        # Count of successfully published events for stats/observability
        self._events_published: int = 0
        # Count of events dequeued and dispatched to handlers
        self._events_processed: int = 0

    async def start(self) -> None:
        if self._started:
            return
        # compat: bind queue and runner to the current running loop at start time
        loop = asyncio.get_running_loop()
        self._loop = loop
        if self._queue is None:
            self._queue = asyncio.Queue()
        # use create_task within the currently running loop
        self._runner_task = loop.create_task(
            self._runner(self._queue), name="InMemoryEventBusRunner"
        )
        self._started = True
        logger.debug("InMemoryEventBus started")

    async def stop(self) -> None:
        if not self._started:
            return
        # Request graceful runner shutdown via sentinel
        try:
            if self._queue is not None:
                # Put a sentinel tuple that the runner will detect and exit on
                self._queue.put_nowait((self._STOP, "_STOP", ""))
        except (RuntimeError, AttributeError, TypeError):
            # If queue is gone or closed, proceed to awaiting/cancelling the runner
            pass

        # Await runner completion
        if self._runner_task:
            try:
                await self._runner_task
            except asyncio.CancelledError:
                # Treat as graceful termination
                pass
            except RuntimeError as e:
                # Event loop closed during teardown: swallow for test stability
                logger.debug("Runner stop encountered runtime error (ignored): %s", e)
            except (RuntimeError, AttributeError, TypeError) as e:
                logger.exception("Error while stopping InMemoryEventBus runner: %s", e)

        # Gracefully wait for handler tasks to finish briefly, then cancel stragglers
        pending = {t for t in list(self._handler_tasks) if not t.done()}
        if pending:
            try:
                done, still = await asyncio.wait(pending, timeout=0.25)
            except (RuntimeError, asyncio.CancelledError):
                done, still = set(), pending
            for t in still:
                t.cancel()
            if still:
                try:
                    await asyncio.gather(*still, return_exceptions=True)
                except (RuntimeError, asyncio.CancelledError):
                    pass
            self._handler_tasks.difference_update(done | still)

        # best-effort drain and drop queue
        q = self._queue
        self._queue = None
        if q is not None:
            try:
                while not q.empty():
                    q.get_nowait()
                    q.task_done()
            except (RuntimeError, AttributeError):
                pass

        # compat: release loop and queue references to avoid cross-loop binding/leaks on Windows/pytest
        self._runner_task = None
        self._loop = None
        self._started = False
        logger.debug("InMemoryEventBus stopped")

    async def publish(self, event: Any) -> None:
        """
        Enqueue an event for dispatch with resolved type string and ISO-8601 timestamp.
        Also logs the event via log_event to provide an audit trail.

        Robust to pytest/Windows loop switches:
        - If the bus was started on a different loop than the current running loop,
          re-bind the internal queue and runner to the current loop transparently.
        """
        # Ensure we are bound to the current running loop
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            # No running loop; start will bind when first loop becomes active
            current_loop = None  # type: ignore[assignment]

        if not self._started or self._queue is None:
            # Lazy start binds to the current running loop
            await self.start()
        else:
            # If loop has changed (common under pytest-asyncio), rebind queue/runner
            try:
                if (
                    self._loop is not None
                    and current_loop is not None
                    and self._loop is not current_loop
                ):
                    # Best-effort signal old runner to stop
                    try:
                        if self._queue is not None:
                            self._queue.put_nowait((self._STOP, "_STOP", ""))
                    except (RuntimeError, AttributeError, TypeError):
                        pass
                    # Rebind to current loop with a fresh queue/runner
                    self._queue = asyncio.Queue()
                    self._runner_task = current_loop.create_task(
                        self._runner(self._queue), name="InMemoryEventBusRunner"
                    )
                    self._loop = current_loop
                    self._started = True
            except (RuntimeError, AttributeError, TypeError):
                # Do not fail publish due to rebind issues
                pass

        event_type = self._event_type_name(event)
        ts = datetime.now(timezone.utc).isoformat()
        try:
            await self.log_event(event, event_type, ts)
        except (AttributeError, TypeError, ValueError, RuntimeError):
            logger.debug("Event logging skipped for %s", event_type, exc_info=True)
        # Increment published counter
        try:
            self._events_published += 1
        except (AttributeError, TypeError):
            # Be defensive: keep publish path resilient even if counter missing
            pass

        # Capture the queue once. During loop handoff the previous runner
        # must finish draining its own queue, never the replacement.
        queue = self._queue
        runner = self._runner_task
        if (
            self._started
            and queue is not None
            and runner is not None
            and not runner.done()
            and self._loop is current_loop
        ):
            await queue.put((event, event_type, ts))
            return

        # No active runner on this loop. Deliver directly, using the same
        # recording and routing semantics as the background path.
        handlers = self._prepare_delivery(event, event_type, ts)
        if handlers:
            await asyncio.gather(*(self._safe_invoke(h, event) for h in handlers))

    async def subscribe(self, event_selector: Any, handler: Any) -> SubscriptionHandle:
        """
        Register a handler for a selector (class or string). Returns a handle for unsubscribe.
        If a sync handler is provided, it is wrapped in an async shim.

        Class names are also matched at dispatch time for cross-module events.
        Each subscription has one registration and can be removed independently.

        Loop-robustness:
        - If the bus was started on a different event loop than the currently running loop,
          transparently rebind the internal queue and runner to the current loop to ensure
          handlers will be invoked in this context (pytest/Windows friendly).
        """
        if not callable(handler):
            raise TypeError("handler must be callable")

        # Rebind to current running loop if necessary
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None  # no running loop; defer to publish/start
        if (
            self._started
            and self._queue is not None
            and self._loop is not None
            and current_loop is not None
            and self._loop is not current_loop
        ):
            try:
                # Signal old runner to stop
                try:
                    self._queue.put_nowait((self._STOP, "_STOP", ""))
                except (RuntimeError, AttributeError, TypeError):
                    pass
                # Bind a fresh queue/runner on the current loop
                self._queue = asyncio.Queue()
                self._runner_task = current_loop.create_task(
                    self._runner(self._queue), name="InMemoryEventBusRunner"
                )
                self._loop = current_loop
                self._started = True
            except (RuntimeError, AttributeError, TypeError):
                # Never fail subscription due to rebind issues
                pass

        async_handler: Handler = self._wrap_handler(handler)
        sel: Selector = self._normalize_selector(event_selector)
        # Primary registration
        self._subscribers.setdefault(sel, []).append(async_handler)
        return (sel, async_handler)

    def _normalize_selector(self, selector: Any) -> Selector:
        if isinstance(selector, type):
            return selector
        if isinstance(selector, str):
            return selector
        raise TypeError(
            f"Unsupported event selector type: {type(selector)}. Use type or str."
        )

    async def unsubscribe(self, handle: SubscriptionHandle) -> None:
        """
        Remove a previously registered handler. If the handle is unknown, no-op.
        """
        sel, async_handler = handle
        handlers = self._subscribers.get(sel)
        if not handlers:
            return
        try:
            handlers.remove(async_handler)
            if not handlers:
                # Drop empty lists to keep mapping tidy
                self._subscribers.pop(sel, None)
        except ValueError:
            # Already removed or never registered; ignore
            pass

    class _ImmediateDone:
        def __await__(self):
            if False:
                yield None
            return None

    class _ImmediateValue:
        """
        An object that behaves like the provided value (list-like for recorded events)
        and is also awaitable to yield that same value immediately.

        This enables hybrid APIs where callers may either:
          - use the result directly in synchronous code, or
          - `await` it in asynchronous code.
        """

        def __init__(self, value: Any):
            self._value = value

        # Behave like the underlying list for common usages
        def __iter__(self):
            return iter(self._value)

        def __len__(self):
            return len(self._value)

        def __getitem__(self, index):
            return self._value[index]

        def __await__(self):
            if False:
                yield None
            return self._value

    def start_recording(self) -> Any:
        """
        Hybrid start_recording that works whether or not callers `await` it.

        Side effects happen immediately so tests that call `bus.start_recording()`
        without awaiting will still enable recording. When awaited, the returned
        object is awaitable and completes instantly.
        """
        # Enable recording; do not clear existing buffer to avoid losing prior diagnostics
        self._recording_enabled = True
        return InMemoryEventBus._ImmediateDone()

    def stop_recording(self) -> Any:
        """
        Hybrid stop_recording that works whether or not callers `await` it.

        Disables in-memory recording. Returns an awaitable object so callers may
        optionally `await bus.stop_recording()`, but this is not required.
        """
        self._recording_enabled = False
        return InMemoryEventBus._ImmediateDone()

    def get_recorded_events(self) -> Any:
        """
        Hybrid getter that works whether or not callers `await` it.

        Returns:
            A detached snapshot of all recorded events, optionally awaitable.
        """
        return InMemoryEventBus._ImmediateValue(deepcopy(self._recorded))

    async def log_event(self, event: Any, event_type: str, ts: str) -> None:
        """
        Structured event logging hook.
        Creates a redacted, JSON-serializable summary and emits it to the logger.
        This is separate from in-memory recording used for observability snapshots.
        """
        if not getattr(self, "_logging_enabled", True):
            return
        try:
            summary = self._event_to_summary(event)
            safe_summary = self._redact_sensitive(summary)

            logger.info(
                "Event published",
                extra={
                    "event_type": event_type,
                    "timestamp": ts,
                    "event": safe_summary,
                },
            )
        except (AttributeError, TypeError, ValueError, RuntimeError):
            logger.debug("Event logging skipped for %s", event_type, exc_info=True)

    def _prepare_delivery(self, event: Any, event_type: str, ts: str) -> List[Handler]:
        """Record at most one summary before dispatch. Recording is optional."""
        self._events_processed += 1
        handlers = self._matching_handlers(event, event_type)
        if not self._recording_enabled:
            return handlers
        if len(self._recorded) >= self._recording_max:
            self._recording_truncated = True
            return handlers
        try:
            data = self._redact_sensitive(self._event_to_summary(event))
        except (AttributeError, TypeError, ValueError, RuntimeError):
            logger.warning("Failed to record event %s", event_type)
            data = {"_error": "recording_failed"}
        self._recorded.append({"event_type": event_type, "timestamp": ts, "data": data})
        return handlers

    async def wait_until_idle(self) -> None:
        """Wait for current deliveries and events published by their handlers.

        Call between simulation steps on the owning event loop. The caller
        controls the timeout. Cancelling a wait never cancels the handlers.
        """
        if asyncio.current_task() in self._handler_tasks:
            raise RuntimeError("An event handler cannot wait for its own delivery")
        loop = asyncio.get_running_loop()
        queue = self._queue
        while queue is not None:
            if self._loop is not loop or self._queue is not queue:
                raise RuntimeError("Wait for delivery on the bus's current event loop")
            await queue.join()
            pending = {
                t for t in self._handler_tasks if t.get_loop() is loop and not t.done()
            }
            if pending:
                await asyncio.wait(pending)
            elif queue.empty():
                return

    async def _runner(self, queue: asyncio.Queue[Tuple[Any, str, str]]) -> None:
        """Drain one loop's queue until its stop sentinel, retaining task ownership."""
        while True:
            event, event_type, ts = await queue.get()
            try:
                if event is self._STOP:
                    return
                for handler in self._prepare_delivery(event, event_type, ts):
                    task = asyncio.create_task(
                        self._safe_invoke(handler, event),
                        name=f"EventHandler[{event_type}]",
                    )
                    self._handler_tasks.add(task)
                    task.add_done_callback(self._handler_tasks.discard)
            finally:
                queue.task_done()

    def _matching_handlers(self, event: Any, event_type: str) -> List[Handler]:
        matched: List[Handler] = []

        # String keys
        str_handlers = self._subscribers.get(event_type)
        if str_handlers:
            matched.extend(str_handlers)

        # Also match the class name across import paths without a second registration.
        for key, handlers in self._subscribers.items():
            if isinstance(key, str):
                continue
            try:
                if key.__name__ == event_type or isinstance(event, key):
                    matched.extend(handlers)
            except (AttributeError, TypeError):
                # Non-type keys or unexpected selector; ignore
                continue

        # Deduplicate to avoid double-delivery when a handler is registered under both
        # the class selector and the string selector for the same event type.
        unique: List[Handler] = []
        seen: set[Handler] = set()
        for h in matched:
            if h not in seen:
                unique.append(h)
                seen.add(h)

        return unique

    async def _safe_invoke(self, handler: Handler, event: Any) -> None:
        try:
            await handler(event)
        except (AttributeError, TypeError, ValueError, RuntimeError) as e:
            logger.error(
                "Event handler error for %s: %s",
                self._event_type_name(event),
                e,
                exc_info=True,
            )

    def _wrap_handler(self, handler: Any) -> Handler:
        if asyncio.iscoroutinefunction(handler):
            return handler  # type: ignore[return-value]

        async def _shim(evt: Any) -> None:
            loop = asyncio.get_running_loop()
            # Execute sync handler in default executor to avoid blocking
            await loop.run_in_executor(None, handler, evt)

        return _shim

    def _event_type_name(self, event: Any) -> str:
        """
        Resolve canonical event type string.
        Preference: event.__class__.__name__, else getattr(event, 'event_type', str)
        """
        try:
            return event.__class__.__name__
        except (AttributeError, TypeError):
            pass
        try:
            et = getattr(event, "event_type", None)
            if isinstance(et, str):
                return et
        except (AttributeError, TypeError):
            pass
        return str(type(event))

    def _event_to_summary(self, event: Any) -> Dict[str, Any]:
        """
        Best-effort conversion to a JSON-serializable summary dict.
        Priority:
        - event.to_summary_dict() if available
        - dataclasses.asdict if dataclass
        - vars(event) filtered/converted to JSON-serializable primitives
        """
        # 1) Explicit summary if provided
        try:
            to_sum = getattr(event, "to_summary_dict", None)
            if callable(to_sum):
                data = to_sum()
                if isinstance(data, dict):
                    return self._jsonify_dict(data)
        except (AttributeError, TypeError):
            pass

        # 2) Dataclass fallback
        try:
            if is_dataclass(event) and not isinstance(event, type):
                return self._jsonify_dict(asdict(event))
        except (AttributeError, TypeError):
            pass

        # 3) Generic object __dict__ fallback
        try:
            d = vars(event)
            if isinstance(d, dict):
                return self._jsonify_dict(d)
        except (AttributeError, TypeError):
            pass

        # 4) Last resort: string representation
        return {"repr": repr(event)}

    def _jsonify_dict(self, d: Mapping[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in d.items():
            out[k] = self._to_jsonable(v)
        return out

    def _to_jsonable(self, v: Any) -> Any:
        # Primitives
        if v is None or isinstance(v, (bool, int, float, str)):
            return v
        # Datetime -> ISO
        if isinstance(v, datetime):
            # Preserve timezone if present; assume UTC otherwise
            if v.tzinfo is None:
                return v.replace(tzinfo=timezone.utc).isoformat()
            return v.isoformat()
        # Dict
        if isinstance(v, dict):
            return {
                str(self._to_jsonable(k)): self._to_jsonable(val)
                for k, val in v.items()
            }
        # List/Tuple
        if isinstance(v, (list, tuple)):
            return [self._to_jsonable(i) for i in v]
        # Dataclasses
        if is_dataclass(v) and not isinstance(v, type):
            try:
                return self._jsonify_dict(asdict(v))
            except (AttributeError, TypeError):
                return str(v)
        # Money or other custom types -> str()
        try:
            return str(v)
        except (AttributeError, TypeError):
            return repr(v)

    # -------------------------
    # Recording configuration & helpers
    # -------------------------
    def _read_recording_max(self) -> int:
        default_max = 5000
        try:
            val = os.getenv("EVENT_RECORDING_MAX", str(default_max)).strip()
            if not val:
                return default_max
            parsed = int(val)
            return parsed if parsed > 0 else default_max
        except (ValueError, TypeError):
            return default_max

    def _read_logging_enabled(self) -> bool:
        """
        Read EVENT_LOGGING_ENABLED env to toggle structured logging on publish.
        Accepts: "0", "false", "no" (case-insensitive) to disable; enabled otherwise.
        """
        try:
            val = os.getenv("EVENT_LOGGING_ENABLED", "1").strip().lower()
            return val not in ("0", "false", "no")
        except (AttributeError, TypeError):
            return True

    def get_recording_stats(self) -> Dict[str, Any]:
        """
        Read-only recording stats.
        Returns: {"enabled": bool, "count": int, "truncated": bool, "max": int}
        """
        return {
            "enabled": self._recording_enabled,
            "count": len(self._recorded),
            "truncated": self._recording_truncated,
            "max": self._recording_max,
        }

    def _redact_sensitive(
        self,
        data: Any,
        *,
        max_depth: int = 20,
        _depth: int = 0,
        _seen: Optional[Set[int]] = None,
    ) -> Any:
        """
        Return a deep-copied, redacted version of data.
        Redacts values for keys matching common sensitive names (case-insensitive).
        Handles dicts/lists/tuples safely, avoids cycles by tracking visited ids.
        """
        if _seen is None:
            _seen = set()

        # Depth guard
        if _depth > max_depth:
            return data  # Stop traversal; return as-is (already jsonified primitives expected)

        # Prevent cycles
        obj_id = id(data)
        if obj_id in _seen:
            return data
        _seen.add(obj_id)

        # Primitives remain as-is
        if data is None or isinstance(data, (bool, int, float, str)):
            return data

        # Dict: redact keys
        if isinstance(data, dict):
            redacted: Dict[Any, Any] = {}
            for k, v in data.items():
                key_str = str(k)
                if any(pat.search(key_str) for pat in self._redact_key_patterns):
                    redacted[key_str] = "[redacted]"
                else:
                    redacted[key_str] = self._redact_sensitive(
                        v, max_depth=max_depth, _depth=_depth + 1, _seen=_seen
                    )
            return redacted

        # List/Tuple
        if isinstance(data, (list, tuple)):
            return [
                self._redact_sensitive(
                    i, max_depth=max_depth, _depth=_depth + 1, _seen=_seen
                )
                for i in data
            ]

        # Fallback: keep string representation (should be rare after _to_jsonable)
        try:
            return str(data)
        except (AttributeError, TypeError):
            return repr(data)

    def clear_recorded_events(self) -> None:
        """Clear the in-memory recorded events buffer."""
        try:
            self._recorded.clear()
            self._recording_truncated = False
        except (AttributeError, TypeError):
            self._recorded = []
            self._recording_truncated = False

    def get_stats(self) -> Dict[str, Any]:
        """Basic bus stats for introspection."""
        try:
            pending = len(
                [t for t in getattr(self, "_handler_tasks", set()) if not t.done()]
            )
        except (AttributeError, TypeError):
            pending = 0
        return {
            "subscribers": sum(len(v) for v in self._subscribers.values()),
            "recording": self.get_recording_stats(),
            "started": self._started,
            "pending_handlers": pending,
            "events_published": self._events_published,
            "events_processed": self._events_processed,
        }
