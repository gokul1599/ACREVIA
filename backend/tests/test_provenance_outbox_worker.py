"""
Offline adversarial & unit tests for `backend.app.tasks.run_provenance_outbox_worker` (OUTBOX-RUNTIME).

NOTE ON SCOPE: These unit tests use MagicMock / fake in-memory objects and do NOT
execute against live PostgreSQL; therefore they do NOT prove PostgreSQL
`FOR UPDATE SKIP LOCKED` row-locking semantics (which require MODE B live-PG tests).
"""

from unittest.mock import MagicMock, patch
import pytest

from backend.app.tasks.run_provenance_outbox_worker import (
    MAX_OUTBOX_BATCH_SIZE,
    MIN_OUTBOX_BATCH_SIZE,
    run_provenance_outbox_batch,
    validate_max_attempts,
    validate_outbox_batch_size,
)


@pytest.mark.parametrize("bad_size", [0, -1, 51, 100, True, False, "10", 10.5, None])
def test_outbox_worker_rejects_invalid_batch_size(bad_size):
    """Batch size outside [1, 50] or non-int must fail closed before DB work."""
    db = MagicMock()
    with pytest.raises(ValueError):
        validate_outbox_batch_size(bad_size)
    with pytest.raises(ValueError):
        run_provenance_outbox_batch(db, batch_size=bad_size)
    db.commit.assert_not_called()
    db.rollback.assert_not_called()


def test_outbox_worker_rejects_none_db_session():
    """Passing db=None must fail closed immediately before any processing."""
    with pytest.raises(ValueError, match="db session is required"):
        run_provenance_outbox_batch(None, batch_size=10)


@pytest.mark.parametrize("good_size", [MIN_OUTBOX_BATCH_SIZE, 25, MAX_OUTBOX_BATCH_SIZE])
def test_outbox_worker_accepts_valid_batch_size_bounds(good_size):
    """Boundary batch sizes 1, 25, and 50 are accepted."""
    assert validate_outbox_batch_size(good_size) == good_size


@pytest.mark.parametrize("bad_attempts", [0, -2, 11, True, "3"])
def test_outbox_worker_rejects_invalid_max_attempts(bad_attempts):
    """max_attempts outside [1, 10] or non-int must fail closed."""
    with pytest.raises(ValueError):
        validate_max_attempts(bad_attempts)


def test_outbox_worker_empty_batch_returns_zero_metrics():
    """Empty queue commits cleanly, clears context, and reports zero counts."""
    db = MagicMock()
    db.info = {}
    db.get_bind.return_value = None
    empty_stats = {"claimed": 0, "processed": 0, "retried": 0, "dead_lettered": 0}

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        return_value=empty_stats,
    ), patch(
        "backend.app.tasks.run_provenance_outbox_worker.clear_tenant_context"
    ) as clear_mock:
        res = run_provenance_outbox_batch(db, batch_size=1, max_attempts=3)

    db.commit.assert_called_once()
    db.rollback.assert_not_called()
    clear_mock.assert_called_once_with(db)
    assert res["claimed"] == 0
    assert res["processed"] == 0
    assert res["retried"] == 0
    assert res["dead_lettered"] == 0


def test_outbox_worker_commits_and_clears_context_on_success():
    """Successful partial/mixed batch commits once, clears context, and returns metrics."""
    db = MagicMock()
    db.info = {}
    db.get_bind.return_value = None
    mixed_stats = {"claimed": 3, "processed": 1, "retried": 1, "dead_lettered": 1}

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        return_value=mixed_stats,
    ) as proc_mock, patch(
        "backend.app.tasks.run_provenance_outbox_worker.clear_tenant_context"
    ) as clear_mock:
        res = run_provenance_outbox_batch(db, batch_size=50, max_attempts=3)

    proc_mock.assert_called_once_with(db=db, batch_size=50, max_attempts=3)
    db.commit.assert_called_once()
    db.rollback.assert_not_called()
    clear_mock.assert_called_once_with(db)
    assert res["claimed"] == 3
    assert res["processed"] == 1
    assert res["retried"] == 1
    assert res["dead_lettered"] == 1
    assert res["batch_size"] == 50
    assert res["max_attempts"] == 3
    assert res["duration_ms"] >= 0.0


def test_outbox_worker_rolls_back_and_clears_context_on_processing_failure():
    """Unhandled error during processing rolls back, skips commit, and clears context."""
    db = MagicMock()
    db.info = {}
    db.get_bind.return_value = None

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        side_effect=RuntimeError("simulated DB failure"),
    ), patch(
        "backend.app.tasks.run_provenance_outbox_worker.clear_tenant_context"
    ) as clear_mock:
        with pytest.raises(RuntimeError, match="simulated DB failure"):
            run_provenance_outbox_batch(db, batch_size=10, max_attempts=3)

    db.commit.assert_not_called()
    db.rollback.assert_called_once()
    clear_mock.assert_called_once_with(db)


def test_outbox_worker_rolls_back_and_clears_context_on_commit_failure():
    """Failure during db.commit() must roll back, not return processed counts, and clear context."""
    db = MagicMock()
    db.info = {}
    db.get_bind.return_value = None
    db.commit.side_effect = RuntimeError("commit serialization failure")

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        return_value={"claimed": 2, "processed": 2, "retried": 0, "dead_lettered": 0},
    ), patch(
        "backend.app.tasks.run_provenance_outbox_worker.clear_tenant_context"
    ) as clear_mock:
        with pytest.raises(RuntimeError, match="commit serialization failure"):
            run_provenance_outbox_batch(db, batch_size=10, max_attempts=3)

    db.commit.assert_called_once()
    db.rollback.assert_called_once()
    clear_mock.assert_called_once_with(db)


def test_outbox_worker_clears_preexisting_tenant_context_between_runs():
    """Simulated consecutive worker runs must each reset session.info['tenant_context']."""
    db = MagicMock()
    db.info = {"tenant_context": {"tenant_id": "farm-leak-1", "user_id": "u-1", "is_admin": True}}
    db.get_bind.return_value = None

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        return_value={"claimed": 1, "processed": 1, "retried": 0, "dead_lettered": 0},
    ):
        run_provenance_outbox_batch(db, batch_size=5, max_attempts=3)

    assert db.info["tenant_context"] == {"tenant_id": None, "user_id": None, "is_admin": False}


def test_outbox_worker_simulated_competing_workers_idempotency():
    """
    [MOCKED_UNIT_TEST] Simulates two sequential/competing worker invocations over
    a shared queue where the first worker claims and processes the event, leaving
    zero pending events for the second worker (duplicate delivery prevented).
    """
    pending_queue = ["ev-1"]

    def fake_process(db, batch_size, max_attempts):
        claimed = pending_queue[:batch_size]
        pending_queue[:] = pending_queue[batch_size:]
        return {"claimed": len(claimed), "processed": len(claimed), "retried": 0, "dead_lettered": 0}

    db1 = MagicMock()
    db1.info = {}
    db1.get_bind.return_value = None
    db2 = MagicMock()
    db2.info = {}
    db2.get_bind.return_value = None

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        side_effect=fake_process,
    ):
        r1 = run_provenance_outbox_batch(db1, batch_size=10, max_attempts=3)
        r2 = run_provenance_outbox_batch(db2, batch_size=10, max_attempts=3)

    assert r1["claimed"] == 1 and r1["processed"] == 1
    assert r2["claimed"] == 0 and r2["processed"] == 0


def test_clear_tenant_context_does_not_open_stray_transaction_after_commit():
    """
    On PostgreSQL sessions where commit()/rollback() has already ended the transaction
    (in_transaction() is False), clear_tenant_context() must reset session.info without
    executing set_config() and implicitly opening a new uncommitted transaction.
    """
    from types import SimpleNamespace
    from backend.app.database.rls import clear_tenant_context, set_tenant_context

    db = MagicMock()
    db.info = {}
    db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    db.in_transaction.return_value = True

    set_tenant_context(db, tenant_id="farm-1", user_id="user-1", is_admin=True)
    assert db.execute.call_count == 3

    # Simulate commit/rollback having ended the transaction
    db.execute.reset_mock()
    db.in_transaction.return_value = False
    clear_tenant_context(db)

    assert db.info["tenant_context"] == {"tenant_id": None, "user_id": None, "is_admin": False}
    db.execute.assert_not_called()


def test_process_provenance_outbox_applies_pg_skip_locked_and_savepoint_rollback():
    """
    [MOCKED_SESSION] Verifies process_provenance_outbox() compiles FOR UPDATE SKIP LOCKED
    on PostgreSQL, rolls back only the failing event's nested savepoint, leaves the outer
    session usable to record retry/DEAD_LETTER metadata, and commits successful sibling events.
    """
    from contextlib import contextmanager
    from types import SimpleNamespace
    from sqlalchemy.dialects import postgresql
    from backend.app.services.regional_pulse_service import RegionalPulseService

    ev_ok = SimpleNamespace(
        id="ev-ok",
        entity_type="OBSERVATION",
        entity_id="obs-1",
        status="PENDING",
        attempts=0,
        processed_at=None,
        last_error="stale error",
    )
    ev_fail = SimpleNamespace(
        id="ev-fail",
        entity_type="OBSERVATION",
        entity_id="obs-2",
        status="PENDING",
        attempts=2,
        processed_at=None,
        last_error=None,
    )

    compiled_queries = []
    savepoint_events = []

    class _FakeNested:
        def __init__(self, idx):
            self.idx = idx

        def __enter__(self):
            savepoint_events.append(("enter", self.idx))
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            if exc_type is not None:
                savepoint_events.append(("rollback", self.idx))
            else:
                savepoint_events.append(("release", self.idx))
            return False

    class _FakeScalarResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return list(self._rows)

    call_idx = {"n": 0}

    class _FakePGSession:
        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        def scalars(self, stmt):
            call_idx["n"] += 1
            if call_idx["n"] == 1:
                sql = str(stmt.compile(dialect=postgresql.dialect()))
                compiled_queries.append(sql)
                return _FakeScalarResult([ev_ok, ev_fail])
            if call_idx["n"] == 2:
                return _FakeScalarResult(["sig-1"])
            return _FakeScalarResult(["sig-2"])

        def begin_nested(self):
            return _FakeNested(len(savepoint_events))

    def _fake_revalidate(db, sig_id):
        if sig_id == "sig-2":
            raise RuntimeError("provenance validation boom")

    db = _FakePGSession()
    with patch.object(RegionalPulseService, "revalidate_signal_provenance", side_effect=_fake_revalidate):
        stats = RegionalPulseService.process_provenance_outbox(db, batch_size=10, max_attempts=3)

    assert len(compiled_queries) == 1
    assert "FOR UPDATE SKIP LOCKED" in compiled_queries[0]
    assert stats == {"claimed": 2, "processed": 1, "retried": 0, "dead_lettered": 1}
    assert ev_ok.status == "PROCESSED"
    assert ev_ok.attempts == 1
    assert ev_ok.last_error is None
    assert ev_ok.processed_at is not None
    assert ev_fail.status == "DEAD_LETTER"
    assert ev_fail.attempts == 3
    assert "provenance validation boom" in ev_fail.last_error
    assert ev_fail.processed_at is None
    assert savepoint_events == [("enter", 0), ("release", 0), ("enter", 2), ("rollback", 2)]


def test_outbox_worker_session_reuse_after_batch_exception():
    """
    A caller-provided Session rolled back on batch failure has tenant_context cleared
    and can be cleanly reused for a subsequent successful batch.
    """
    db = MagicMock()
    db.info = {"tenant_context": {"tenant_id": "t-1", "user_id": "u-1", "is_admin": False}}
    db.get_bind.return_value = None

    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.RegionalPulseService.process_provenance_outbox",
        side_effect=[RuntimeError("transient error"), {"claimed": 1, "processed": 1, "retried": 0, "dead_lettered": 0}],
    ):
        with pytest.raises(RuntimeError, match="transient error"):
            run_provenance_outbox_batch(db, batch_size=5, max_attempts=3)
        assert db.rollback.call_count == 1
        assert db.info["tenant_context"] == {"tenant_id": None, "user_id": None, "is_admin": False}

        res = run_provenance_outbox_batch(db, batch_size=5, max_attempts=3)
        assert res["processed"] == 1
        assert db.commit.call_count == 1


def test_process_provenance_outbox_savepoint_rolls_back_partial_event_work_and_tracks_retry_counts():
    """
    [MOCKED_SESSION] Covers:
    - Partial event execution (sig-1 succeeds, sig-2 fails) -> savepoint rolls back sig-1 work.
    - Multiple events with different retry counts: attempts=0 -> 1 (PENDING retry),
      attempts=2 -> 3 (DEAD_LETTER at max_attempts=3).
    """
    from types import SimpleNamespace
    from backend.app.services.regional_pulse_service import RegionalPulseService

    ev_retry = SimpleNamespace(
        id="ev-retry", entity_type="OBSERVATION", entity_id="obs-1",
        status="PENDING", attempts=0, processed_at=None, last_error=None,
    )
    ev_dead = SimpleNamespace(
        id="ev-dead", entity_type="OBSERVATION", entity_id="obs-2",
        status="PENDING", attempts=2, processed_at=None, last_error=None,
    )

    applied_writes = []
    rolled_back_events = []

    class _FakeNested:
        def __init__(self, idx):
            self.idx = idx
            self.snapshot = len(applied_writes)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            if exc_type is not None:
                del applied_writes[self.snapshot:]
                rolled_back_events.append(self.idx)
            return False

    class _FakeScalarResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return list(self._rows)

    n = {"i": 0}

    class _FakeSession:
        def get_bind(self):
            return None

        def scalars(self, stmt):
            n["i"] += 1
            if n["i"] == 1:
                return _FakeScalarResult([ev_retry, ev_dead])
            return _FakeScalarResult(["sig-1", "sig-2"])

        def begin_nested(self):
            return _FakeNested(n["i"])

    def _partial_fail(db, sig_id):
        if sig_id == "sig-1":
            applied_writes.append(sig_id)
        else:
            raise RuntimeError("partial event failure")

    with patch.object(RegionalPulseService, "revalidate_signal_provenance", side_effect=_partial_fail):
        stats = RegionalPulseService.process_provenance_outbox(_FakeSession(), batch_size=10, max_attempts=3)

    assert applied_writes == []  # partial sig-1 writes rolled back on both events
    assert len(rolled_back_events) == 2
    assert stats == {"claimed": 2, "processed": 0, "retried": 1, "dead_lettered": 1}
    assert ev_retry.status == "PENDING" and ev_retry.attempts == 1
    assert ev_dead.status == "DEAD_LETTER" and ev_dead.attempts == 3


def test_outbox_worker_batch_commit_failure_and_subsequent_recovery():
    """
    If db.commit() fails after an event succeeded in-memory, db.rollback() runs,
    events remain PENDING, and a subsequent worker invocation recovers and processes them.
    """
    from types import SimpleNamespace
    from backend.app.services.regional_pulse_service import RegionalPulseService

    ev = SimpleNamespace(
        id="ev-rec", entity_type="OBSERVATION", entity_id="obs-1",
        status="PENDING", attempts=0, processed_at=None, last_error=None,
    )
    queue = [ev]

    class _FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return list(self._rows)

    def _fake_scalars(stmt):
        # First call claims PENDING with attempts < 3; subsequent calls return empty signals
        sql = str(stmt)
        if "provenance_outbox_events" in sql:
            return _FakeResult([e for e in queue if e.status == "PENDING" and e.attempts < 3])
        return _FakeResult([])

    db = MagicMock()
    db.info = {}
    db.get_bind.return_value = None
    db.scalars.side_effect = _fake_scalars
    db.commit.side_effect = [RuntimeError("commit lost connection"), None, None]

    def _rollback():
        ev.status = "PENDING"
        ev.attempts = 0
        ev.processed_at = None

    db.rollback.side_effect = _rollback

    with patch.object(RegionalPulseService, "revalidate_signal_provenance"):
        with pytest.raises(RuntimeError, match="commit lost connection"):
            run_provenance_outbox_batch(db, batch_size=5, max_attempts=3)

        assert ev.status == "PENDING" and ev.attempts == 0

        # Subsequent invocation recovers and processes the event, then a third sees none
        res2 = run_provenance_outbox_batch(db, batch_size=5, max_attempts=3)
        res3 = run_provenance_outbox_batch(db, batch_size=5, max_attempts=3)

    assert res2["processed"] == 1
    assert ev.status == "PROCESSED"
    assert res3["claimed"] == 0 and res3["processed"] == 0


def test_clear_tenant_context_handles_cleanup_execute_failure_safely():
    """
    If PostgreSQL set_config() raises during clear_tenant_context(), session.info
    is still cleared and the exception is contained so it does not mask batch results.
    """
    from types import SimpleNamespace
    from backend.app.database.rls import clear_tenant_context

    db = MagicMock()
    db.info = {"tenant_context": {"tenant_id": "farm-x", "user_id": "u-x", "is_admin": True}}
    db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    db.in_transaction.return_value = True
    db.execute.side_effect = RuntimeError("cleanup connection broken")

    clear_tenant_context(db)
    assert db.info["tenant_context"] == {"tenant_id": None, "user_id": None, "is_admin": False}


def test_dispatch_provenance_outbox_orchestration_graceful_stop_and_cleanup():
    """
    Verifies dispatch_provenance_outbox():
    - Rejects invalid max_batches or missing db/session_factory.
    - Stops cleanly before claiming when stop_event is set.
    - Delegates to run_provenance_outbox_batch(), aggregates metrics, and
      runs clear_tenant_context + reset_database_role + close on owned sessions.
    """
    import threading
    from types import SimpleNamespace
    from backend.app.tasks.run_provenance_outbox_worker import dispatch_provenance_outbox

    with pytest.raises(ValueError, match="max_batches"):
        dispatch_provenance_outbox(db=MagicMock(), max_batches=0)
    with pytest.raises(ValueError, match="session_factory"):
        dispatch_provenance_outbox()

    # Stop event set before first batch -> 0 batches run, owned session still cleaned up
    owned_db = MagicMock()
    owned_db.info = {}
    owned_db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    owned_db.in_transaction.return_value = False
    stop = threading.Event()
    stop.set()

    res_stopped = dispatch_provenance_outbox(
        session_factory=lambda: owned_db, batch_size=10, max_batches=3, stop_event=stop
    )
    assert res_stopped["stopped_early"] is True
    assert res_stopped["batches_run"] == 0
    owned_db.close.assert_called_once()
    owned_db.execute.assert_called_once()  # RESET ROLE

    # Multi-batch aggregation stopping when claimed < batch_size
    batch_outputs = [
        {"claimed": 2, "processed": 2, "retried": 0, "dead_lettered": 0, "batch_size": 2, "max_attempts": 3, "duration_ms": 1.0},
        {"claimed": 1, "processed": 1, "retried": 0, "dead_lettered": 0, "batch_size": 2, "max_attempts": 3, "duration_ms": 1.0},
    ]
    caller_db = MagicMock()
    with patch(
        "backend.app.tasks.run_provenance_outbox_worker.run_provenance_outbox_batch",
        side_effect=batch_outputs,
    ):
        res_multi = dispatch_provenance_outbox(db=caller_db, batch_size=2, max_attempts=3, max_batches=5)

    assert res_multi["batches_run"] == 2
    assert res_multi["claimed"] == 3
    assert res_multi["processed"] == 3
    assert res_multi["stopped_early"] is False
    caller_db.close.assert_not_called()
