"""
ACREVIA - Bounded Provenance Outbox Worker (OUTBOX-RUNTIME).

Provides a bounded, non-deployed batch execution entrypoint for
`RegionalPulseService.process_provenance_outbox()`.
Enforces strict batch-size bounds (1..50), transactional commit/rollback
boundaries, guaranteed tenant-context cleanup, and structured metrics.

Note: Not scheduled or started automatically; production deployment remains
gated behind GATE-02 / GATE-03 authorization.
"""

import threading
import time
from typing import Any, Callable, Dict, Optional

from sqlalchemy.orm import Session

from backend.app.core.logging import logger
from backend.app.database.rls import clear_tenant_context, reset_database_role
from backend.app.services.regional_pulse_service import RegionalPulseService

MIN_OUTBOX_BATCH_SIZE = 1
MAX_OUTBOX_BATCH_SIZE = 50
DEFAULT_OUTBOX_BATCH_SIZE = 25
MIN_MAX_ATTEMPTS = 1
MAX_MAX_ATTEMPTS = 10
DEFAULT_MAX_ATTEMPTS = 3


def validate_outbox_batch_size(batch_size: int) -> int:
    """Validate that batch_size is an integer within [1, 50]."""
    if isinstance(batch_size, bool) or not isinstance(batch_size, int):
        raise ValueError(f"batch_size must be an integer, got {type(batch_size).__name__}")
    if batch_size < MIN_OUTBOX_BATCH_SIZE or batch_size > MAX_OUTBOX_BATCH_SIZE:
        raise ValueError(
            f"batch_size must be between {MIN_OUTBOX_BATCH_SIZE} and {MAX_OUTBOX_BATCH_SIZE}, got {batch_size}"
        )
    return batch_size


def validate_max_attempts(max_attempts: int) -> int:
    """Validate that max_attempts is an integer within [1, 10]."""
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
        raise ValueError(f"max_attempts must be an integer, got {type(max_attempts).__name__}")
    if max_attempts < MIN_MAX_ATTEMPTS or max_attempts > MAX_MAX_ATTEMPTS:
        raise ValueError(
            f"max_attempts must be between {MIN_MAX_ATTEMPTS} and {MAX_MAX_ATTEMPTS}, got {max_attempts}"
        )
    return max_attempts


def run_provenance_outbox_batch(
    db: Session,
    batch_size: int = DEFAULT_OUTBOX_BATCH_SIZE,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> Dict[str, Any]:
    """
    Execute one bounded provenance-outbox batch within a caller-provided Session.

    Commits on success, rolls back on unhandled error, always clears tenant
    context in `finally:`, and returns structured operational metrics.
    """
    if db is None:
        raise ValueError("db session is required")
    validated_batch = validate_outbox_batch_size(batch_size)
    validated_attempts = validate_max_attempts(max_attempts)

    started = time.monotonic()
    try:
        stats = RegionalPulseService.process_provenance_outbox(
            db=db,
            batch_size=validated_batch,
            max_attempts=validated_attempts,
        )
        db.commit()
        duration_ms = round((time.monotonic() - started) * 1000.0, 2)
        result: Dict[str, Any] = {
            "claimed": int(stats.get("claimed", 0)),
            "processed": int(stats.get("processed", 0)),
            "retried": int(stats.get("retried", 0)),
            "dead_lettered": int(stats.get("dead_lettered", 0)),
            "batch_size": validated_batch,
            "max_attempts": validated_attempts,
            "duration_ms": duration_ms,
        }
        logger.info(
            "Provenance outbox batch completed: claimed=%s processed=%s retried=%s dead_lettered=%s duration_ms=%s",
            result["claimed"],
            result["processed"],
            result["retried"],
            result["dead_lettered"],
            result["duration_ms"],
        )
        return result
    except Exception as exc:
        db.rollback()
        logger.error(f"Provenance outbox batch failed and rolled back: {exc}")
        raise
    finally:
        clear_tenant_context(db)
        reset_database_role(db)


def dispatch_provenance_outbox(
    db: Optional[Session] = None,
    session_factory: Optional[Callable[[], Session]] = None,
    batch_size: int = DEFAULT_OUTBOX_BATCH_SIZE,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    max_batches: int = 1,
    stop_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Bounded orchestration layer for provenance outbox dispatch.
    Delegates batch execution to `run_provenance_outbox_batch()` without
    duplicating processing logic, enforces batch/attempt/iteration bounds,
    honors `stop_event` for graceful shutdown between batches, and manages
    owned session lifecycle (`clear_tenant_context`, `reset_database_role`, `close`).
    """
    if isinstance(max_batches, bool) or not isinstance(max_batches, int) or max_batches < 1 or max_batches > 100:
        raise ValueError("max_batches must be an integer between 1 and 100")
    validated_batch = validate_outbox_batch_size(batch_size)
    validated_attempts = validate_max_attempts(max_attempts)

    if db is None and session_factory is None:
        raise ValueError("Either db session or session_factory is required")

    totals: Dict[str, Any] = {
        "batches_run": 0,
        "claimed": 0,
        "processed": 0,
        "retried": 0,
        "dead_lettered": 0,
        "stopped_early": False,
        "batch_size": validated_batch,
        "max_attempts": validated_attempts,
    }

    owns_session = db is None
    active_db = session_factory() if owns_session else db
    try:
        for _ in range(max_batches):
            if stop_event is not None and stop_event.is_set():
                totals["stopped_early"] = True
                break
            batch_res = run_provenance_outbox_batch(
                db=active_db,
                batch_size=validated_batch,
                max_attempts=validated_attempts,
            )
            totals["batches_run"] += 1
            totals["claimed"] += batch_res["claimed"]
            totals["processed"] += batch_res["processed"]
            totals["retried"] += batch_res["retried"]
            totals["dead_lettered"] += batch_res["dead_lettered"]
            if batch_res["claimed"] < validated_batch:
                break
        return totals
    finally:
        if owns_session and active_db is not None:
            clear_tenant_context(active_db)
            reset_database_role(active_db)
            active_db.close()
