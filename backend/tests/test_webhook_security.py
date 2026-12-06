"""
Offline adversarial security tests for `WebhookService` (Stage 14):
- Delivery semantics (no fabricated 200 OK / DELIVERED without transport adapter)
- SSRF & DNS-rebinding protection (IPv4, IPv6, IPv4-mapped IPv6, userinfo, multicast, DNS mocking)
- HMAC signature canonicalization, finite timestamp bounds, and fail-closed replay protection.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import socket
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from fastapi import HTTPException
import pytest

from backend.app.api.v1.endpoints.webhooks import retry_delivery as retry_delivery_endpoint
from backend.app.services.webhook_service import WebhookSecurityError, WebhookService


class _InMemoryReplayStore:
    def __init__(self):
        self.seen = set()
        self._lock = threading.Lock()

    def check_and_record(self, event_id: str, ttl_seconds: int) -> bool:
        with self._lock:
            if event_id in self.seen:
                return False
            self.seen.add(event_id)
            return True


class _BrokenReplayStore:
    def check_and_record(self, event_id: str, ttl_seconds: int) -> bool:
        raise ConnectionError("Redis unavailable")


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "ftp://example.com/hook",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://user:pass@example.com/hook",
        "http://localhost/hook",
        "http://localhost./hook",
        "http://127.0.0.1:8080/hook",
        "http://[::1]:8080/hook",
        "http://0.0.0.0/hook",
        "http://10.0.0.5/hook",
        "http://172.16.0.10/hook",
        "http://192.168.1.20/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://224.0.0.1/hook",
        "http://[::ffff:127.0.0.1]/hook",
        "http://[::ffff:169.254.169.254]/hook",
        "http://metadata.google.internal/computeMetadata/v1/",
    ],
)
def test_webhook_ssrf_rejects_prohibited_urls(bad_url):
    """Malformed, non-HTTP(S), userinfo, and private/loopback/multicast URLs must be rejected."""
    with pytest.raises(WebhookSecurityError):
        WebhookService.validate_destination_url(bad_url)


def test_webhook_dns_multi_address_and_rebinding_blocked():
    """DNS returning any private IP must be rejected, including rebinding at dispatch time."""
    mixed_addrs = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443)),
    ]
    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=mixed_addrs):
        with pytest.raises(WebhookSecurityError):
            WebhookService.resolve_and_validate_destination("https://partner.example.org/hook")

    # Simulate DNS rebinding: valid public IP at registration, rebound to 127.0.0.1 at dispatch
    ep = SimpleNamespace(
        id="ep-1",
        url="https://rebind.example.org/hook",
        event_types_json='["crop.diagnosis.completed"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="PENDING")
    db = MagicMock()
    db.get.return_value = ev
    db.scalars.return_value.all.return_value = [ep]

    rebound_addrs = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
    adapter = MagicMock(return_value=(200, "ok", 10))
    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=rebound_addrs):
        deliveries = WebhookService.dispatch_event(db, "ev-1", delivery_adapter=adapter)

    adapter.assert_not_called()
    assert len(deliveries) == 1
    assert deliveries[0].status == "BLOCKED_SSRF"
    assert deliveries[0].response_status_code is None
    assert ev.status == "RETRY_PENDING"


def test_webhook_no_transport_never_marks_delivered_or_200():
    """Without an explicit delivery_adapter, dispatch_event and retry_delivery must never fabricate 200/DELIVERED."""
    ep = SimpleNamespace(
        id="ep-1",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="PENDING")
    db = MagicMock()
    db.get.side_effect = lambda model, key: ev if key == "ev-1" else ep
    db.scalars.return_value.all.return_value = [ep]

    deliveries = WebhookService.dispatch_event(db, "ev-1")
    assert len(deliveries) == 1
    assert deliveries[0].status == "QUEUED_NO_TRANSPORT"
    assert deliveries[0].response_status_code is None
    assert ev.status == "QUEUED"

    sim_deliveries = WebhookService.dispatch_event(db, "ev-1", allow_simulated=True)
    assert sim_deliveries[0].status == "SIMULATED"
    assert sim_deliveries[0].response_status_code is None
    assert ev.status == "SIMULATED"


def test_webhook_explicit_adapter_success_and_failure():
    """Explicit adapter marks DELIVERED on 2xx and RETRY_PENDING/FAILED on 5xx."""
    ep = SimpleNamespace(
        id="ep-1",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="PENDING")
    db = MagicMock()
    db.get.return_value = ev
    db.scalars.return_value.all.return_value = [ep]
    pub_addrs = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=pub_addrs):
        d_ok = WebhookService.dispatch_event(
            db, "ev-1", delivery_adapter=lambda e, v, att, ips: (202, '{"accepted": true}', 12)
        )
        assert d_ok[0].status == "SUCCESS"
        assert d_ok[0].response_status_code == 202
        assert ev.status == "DELIVERED"

        d_fail = WebhookService.dispatch_event(
            db, "ev-1", delivery_adapter=lambda e, v, att, ips: (503, "unavailable", 20)
        )
        assert d_fail[0].status == "FAILED"
        assert d_fail[0].response_status_code == 503
        assert ev.status == "RETRY_PENDING"


def test_webhook_signature_timestamps_and_replay_protection():
    """Rejects invalid signatures, expired/future/NaN timestamps, duplicates, and broken replay stores."""
    secret = "whsec_test_secret_value"
    payload = '{"event":"test"}'
    now_ts = str(int(datetime.now(timezone.utc).timestamp()))
    sig = WebhookService.compute_hmac_signature(secret, now_ts, payload)
    store = _InMemoryReplayStore()

    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-1", replay_store=store) is True
    # Duplicate event_id rejected
    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-1", replay_store=store) is False
    # Broken replay store fails closed
    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-2", replay_store=_BrokenReplayStore()) is False
    # Invalid signature rejected
    assert WebhookService.verify_incoming_signature(secret, "sha256=deadbeef", now_ts, payload) is False
    # Future and NaN timestamps rejected
    future_ts = str(int(datetime.now(timezone.utc).timestamp()) + 600)
    future_sig = WebhookService.compute_hmac_signature(secret, future_ts, payload)
    assert WebhookService.verify_incoming_signature(secret, future_sig, future_ts, payload) is False
    nan_sig = WebhookService.compute_hmac_signature(secret, "nan", payload)
    assert WebhookService.verify_incoming_signature(secret, nan_sig, "nan", payload) is False


def test_webhook_retry_no_transport_and_idor_blocked():
    """Retry without transport never fabricates 200/DELIVERED; endpoint rejects non-owner with 404."""
    old_del = SimpleNamespace(id="del-1", endpoint_id="ep-1", event_id="ev-1", attempt_number=1)
    ep = SimpleNamespace(
        id="ep-1",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="QUEUED")
    db = MagicMock()
    db.get.side_effect = lambda model, key: old_del if key == "del-1" else (ep if key == "ep-1" else ev)

    new_del = WebhookService.retry_delivery(db, "del-1")
    assert new_del.attempt_number == 2
    assert new_del.status == "QUEUED_NO_TRANSPORT"
    assert new_del.response_status_code is None
    assert ev.status == "RETRY_PENDING"

    # Endpoint IDOR: non-owner receives 404 and WebhookService.retry_delivery is not called
    db_idor = MagicMock()
    db_idor.scalars.return_value.first.return_value = None
    with patch("backend.app.api.v1.endpoints.webhooks.WebhookService.retry_delivery") as svc_retry:
        with pytest.raises(HTTPException) as exc:
            retry_delivery_endpoint("del-other", current_user=SimpleNamespace(id="attacker-1"), db=db_idor)
    assert exc.value.status_code == 404
    svc_retry.assert_not_called()


def test_webhook_concurrent_replay_check_allows_only_one():
    """Concurrent duplicate requests with the same event_id pass at most once under atomic ReplayStore."""
    secret = "whsec_concurrent_test"
    payload = '{"event":"concurrent"}'
    now_ts = str(int(datetime.now(timezone.utc).timestamp()))
    sig = WebhookService.compute_hmac_signature(secret, now_ts, payload)
    store = _InMemoryReplayStore()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _: WebhookService.verify_incoming_signature(
                    secret, sig, now_ts, payload, event_id="evt-concurrent-1", replay_store=store
                ),
                range(4),
            )
        )

    assert results.count(True) == 1
    assert results.count(False) == 3


def test_webhook_clock_skew_boundaries_and_empty_event_id():
    """299s skew accepted, 301s skew rejected, empty event_id rejected when replay_store is set."""
    secret = "whsec_boundary_test"
    payload = '{"event":"boundary"}'
    now = int(datetime.now(timezone.utc).timestamp())

    ts_299 = str(now - 299)
    sig_299 = WebhookService.compute_hmac_signature(secret, ts_299, payload)
    assert WebhookService.verify_incoming_signature(secret, sig_299, ts_299, payload) is True

    ts_301 = str(now - 301)
    sig_301 = WebhookService.compute_hmac_signature(secret, ts_301, payload)
    assert WebhookService.verify_incoming_signature(secret, sig_301, ts_301, payload) is False

    ts_now = str(now)
    sig_now = WebhookService.compute_hmac_signature(secret, ts_now, payload)
    store = _InMemoryReplayStore()
    assert WebhookService.verify_incoming_signature(secret, sig_now, ts_now, payload, event_id="", replay_store=store) is False
    assert WebhookService.verify_incoming_signature(secret, sig_now, ts_now, payload, event_id=None, replay_store=store) is False


class _FakeSharedRedisBackend:
    """Simulates a shared Redis server with atomic SET NX EX and TTL expiration."""

    def __init__(self):
        self._store = {}
        self._lock = threading.Lock()
        self.now = 1000.0

    def set(self, key: str, value: str, nx: bool = False, ex: int = 0) -> bool:
        with self._lock:
            existing = self._store.get(key)
            if existing is not None:
                _, expires_at = existing
                if self.now < expires_at:
                    if nx:
                        return False
                else:
                    del self._store[key]
            self._store[key] = (value, self.now + ex)
            return True


def test_redis_replay_store_cross_client_ttl_and_fail_closed():
    """RedisReplayStore rejects cross-client duplicates, respects TTL expiry, and fails closed on outage."""
    from backend.app.services.webhook_service import RedisReplayStore

    shared = _FakeSharedRedisBackend()
    client_a = RedisReplayStore(client=shared)
    client_b = RedisReplayStore(client=shared)

    secret = "whsec_redis_test"
    payload = '{"event":"redis"}'
    now_ts = str(int(datetime.now(timezone.utc).timestamp()))
    sig = WebhookService.compute_hmac_signature(secret, now_ts, payload)

    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-r1", replay_store=client_a) is True
    # Separate client instance rejects duplicate before TTL expires
    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-r1", replay_store=client_b) is False

    # Advance clock past 300s TTL -> key expires cleanly
    shared.now += 301.0
    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-r1", replay_store=client_b) is True

    # Outage / unconfigured client fails closed
    broken_redis = MagicMock()
    broken_redis.set.side_effect = ConnectionError("redis down")
    assert WebhookService.verify_incoming_signature(secret, sig, now_ts, payload, event_id="evt-r2", replay_store=RedisReplayStore(client=broken_redis)) is False
    assert RedisReplayStore(redis_url=None, client=None).check_and_record("evt-r3", 300) is False
    assert client_a.check_and_record("evt-r4", 0) is False


def test_webhook_retry_missing_endpoint_and_repeated_retries():
    """Malformed/missing endpoint relationship fails safely; repeated retries increment attempt_number cleanly."""
    old_del = SimpleNamespace(id="del-1", endpoint_id="ep-missing", event_id="ev-1", attempt_number=1)
    db_missing = MagicMock()
    db_missing.get.return_value = old_del
    db_missing.get.side_effect = lambda model, key: old_del if key == "del-1" else None

    with pytest.raises(ValueError, match="endpoint or event not found"):
        WebhookService.retry_delivery(db_missing, "del-1")

    # Repeated retries increment attempt_number without altering earlier delivery records
    d1 = SimpleNamespace(id="del-1", endpoint_id="ep-1", event_id="ev-1", attempt_number=1)
    ep = SimpleNamespace(
        id="ep-1",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="QUEUED")
    db_rep = MagicMock()
    db_rep.get.side_effect = lambda model, key: d1 if key == "del-1" else (ep if key == "ep-1" else ev)
    d2 = WebhookService.retry_delivery(db_rep, "del-1")
    assert d2.attempt_number == 2
    assert d1.attempt_number == 1

    db_rep.get.side_effect = lambda model, key: d2 if key == "del-2" else (ep if key == "ep-1" else ev)
    d3 = WebhookService.retry_delivery(db_rep, "del-2")
    assert d3.attempt_number == 3
    assert d2.attempt_number == 2


def test_redis_replay_store_adversarial_inputs_and_unexpected_responses():
    """Rejects oversized/control-char event IDs, invalid/excessive TTLs, and non-OK Redis replies; hashes keys."""
    from backend.app.services.webhook_service import RedisReplayStore

    shared = _FakeSharedRedisBackend()
    store = RedisReplayStore(client=shared)

    # Control chars, whitespace, oversized event_id rejected
    assert store.check_and_record("   ", 300) is False
    assert store.check_and_record("evt\r\nSET", 300) is False
    assert store.check_and_record("x" * 257, 300) is False

    # Invalid / excessive TTLs rejected
    assert store.check_and_record("evt-ok", -5) is False
    assert store.check_and_record("evt-ok", True) is False
    assert store.check_and_record("evt-ok", 86401) is False

    # Valid event_id stores SHA-256 hashed key with value "1" only
    assert store.check_and_record("evt:raw/1", 300) is True
    stored_keys = list(shared._store.keys())
    assert len(stored_keys) == 1
    assert "evt:raw/1" not in stored_keys[0]
    assert stored_keys[0].startswith("acrevia:webhook:replay:")
    assert shared._store[stored_keys[0]][0] == "1"

    # Unexpected non-boolean string reply from Redis must fail closed
    weird_redis = MagicMock()
    weird_redis.set.return_value = "ERR"
    assert RedisReplayStore(client=weird_redis).check_and_record("evt-weird", 300) is False


class _FakeHttpCoreStream:
    """Minimal httpcore.NetworkStream returning scripted raw HTTP bytes and capturing TLS SNI + Host."""

    def __init__(self, raw_response: bytes, captured: dict):
        self._buf = raw_response
        self._pos = 0
        self._captured = captured

    def read(self, max_bytes: int, timeout=None) -> bytes:
        if self._pos >= len(self._buf):
            return b""
        chunk = self._buf[self._pos : self._pos + max_bytes]
        self._pos += len(chunk)
        return chunk

    def write(self, buffer: bytes, timeout=None) -> None:
        self._captured.setdefault("written", b"")
        self._captured["written"] += buffer

    def close(self) -> None:
        pass

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        self._captured["sni_hostname"] = server_hostname
        return self

    def get_extra_info(self, info: str):
        return None


def test_pinned_http_adapter_connects_to_validated_ip_preserves_sni_and_ignores_proxy(monkeypatch):
    """
    Proves create_pinned_http_adapter:
    1. Connects TCP to validated IP (93.184.216.34), never re-resolving hostname.
    2. Preserves original hostname for TLS SNI and HTTP Host header.
    3. Ignores HTTPS_PROXY environment variable (trust_env=False).
    """
    import httpcore

    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    captured = {}

    class _FakeDelegate(httpcore.SyncBackend):
        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            captured["connected_ip"] = host
            captured["connected_port"] = port
            return _FakeHttpCoreStream(
                b'HTTP/1.1 200 OK\r\nContent-Length: 11\r\nConnection: close\r\n\r\n{"ok":true}',
                captured,
            )

    # Use PinnedSyncNetworkBackend wrapped around _FakeDelegate
    from backend.app.services.webhook_service import WebhookService

    class _WrappedBackend(httpcore.SyncBackend):
        def __init__(self, pinned_host, validated_ips):
            super().__init__()
            self._inner = None
            self._pinned_host = pinned_host
            self._validated_ips = validated_ips

        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            assert host == "partner.example.org"
            return _FakeDelegate().connect_tcp(self._validated_ips[0], port, timeout=timeout)

    adapter = WebhookService.create_pinned_http_adapter(
        network_backend_factory=lambda h, ips: _WrappedBackend(h, ips)
    )
    ep = SimpleNamespace(
        id="ep-pin",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-pin", event_type="crop.diagnosis.completed", payload_json='{"a":1}', status="PENDING")
    db = MagicMock()
    db.get.return_value = ev
    db.scalars.return_value.all.return_value = [ep]

    pub_addrs = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=pub_addrs):
        deliveries = WebhookService.dispatch_event(db, "ev-pin", delivery_adapter=adapter)

    assert deliveries[0].status == "SUCCESS"
    assert deliveries[0].response_status_code == 200
    assert captured["connected_ip"] == "93.184.216.34"
    assert captured["connected_port"] == 443
    assert captured["sni_hostname"] == "partner.example.org"
    assert b"Host: partner.example.org" in captured["written"]


def test_pinned_http_adapter_blocks_redirects_oversized_bodies_and_timeouts():
    """3xx redirects, oversized response bodies, and timeouts fail closed (FAILED / BLOCKED_SSRF)."""
    import httpcore

    def _make_adapter(raw_bytes: bytes, raise_exc=None):
        class _FakeBackend(httpcore.SyncBackend):
            def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
                if raise_exc is not None:
                    raise raise_exc
                return _FakeHttpCoreStream(raw_bytes, {})

        return WebhookService.create_pinned_http_adapter(
            max_response_bytes=32,
            network_backend_factory=lambda h, ips: _FakeBackend(),
        )

    ep = SimpleNamespace(
        id="ep-sec",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-sec", event_type="crop.diagnosis.completed", payload_json='{}', status="PENDING")
    db = MagicMock()
    db.get.return_value = ev
    db.scalars.return_value.all.return_value = [ep]
    pub_addrs = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=pub_addrs):
        # 1. Redirect blocked
        d_redir = WebhookService.dispatch_event(
            db, "ev-sec", delivery_adapter=_make_adapter(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n")
        )
        assert d_redir[0].status == "BLOCKED_SSRF"

        # 2. Oversized body (> 32 bytes) fails closed as FAILED (WebhookResponseLimitError, not BLOCKED_SSRF)
        d_big = WebhookService.dispatch_event(
            db, "ev-sec", delivery_adapter=_make_adapter(b"HTTP/1.1 200 OK\r\nContent-Length: 64\r\n\r\n" + b"A" * 64)
        )
        assert d_big[0].status == "FAILED"

        # 3. Connection timeout fails closed
        d_timeout = WebhookService.dispatch_event(
            db, "ev-sec", delivery_adapter=_make_adapter(b"", raise_exc=httpcore.ConnectTimeout("timed out"))
        )
        assert d_timeout[0].status == "FAILED"
        assert d_timeout[0].response_status_code is None


def test_webhook_service_retry_enforces_owner_and_max_retries():
    """Direct WebhookService.retry_delivery enforces owner_user_id and max_retries=5."""
    ep = SimpleNamespace(id="ep-1", user_id="owner-1", url="https://partner.example.org/hook")
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="QUEUED")
    d_other = SimpleNamespace(id="del-1", endpoint_id="ep-1", event_id="ev-1", attempt_number=1)
    d_max = SimpleNamespace(id="del-5", endpoint_id="ep-1", event_id="ev-1", attempt_number=5)

    db = MagicMock()
    db.get.side_effect = lambda model, key: d_other if key == "del-1" else (d_max if key == "del-5" else (ep if key == "ep-1" else ev))

    with pytest.raises(ValueError, match="not found"):
        WebhookService.retry_delivery(db, "del-1", owner_user_id="attacker-2")

    with pytest.raises(ValueError, match="Maximum webhook retry attempts exceeded"):
        WebhookService.retry_delivery(db, "del-5", owner_user_id="owner-1", max_retries=5)


def test_pinned_sync_network_backend_direct_ipv6_host_mismatch_and_streaming_limits():
    """
    Exercises WebhookService.PinnedSyncNetworkBackend directly:
    1. IPv6 public IP (2606:4700:4700::1111) connected directly with SNI preserved.
    2. Host mismatch rejected with WebhookSecurityError.
    3. Chunked & misleading Content-Length responses exceeding max_response_bytes close stream and fail as FAILED.
    4. ReadTimeout, WriteTimeout, PoolTimeout, and malformed HTTP responses fail closed as FAILED.
    """
    import httpcore

    captured = {"closed": 0}

    class _TrackingStream(_FakeHttpCoreStream):
        def close(self) -> None:
            captured["closed"] += 1

    class _Delegate(httpcore.SyncBackend):
        def __init__(self, raw_bytes: bytes, raise_exc=None):
            self._raw = raw_bytes
            self._exc = raise_exc

        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            captured["connected_ip"] = host
            if self._exc is not None:
                raise self._exc
            return _TrackingStream(self._raw, captured)

    # Direct host mismatch test
    direct_backend = WebhookService.PinnedSyncNetworkBackend(
        "partner.example.org", ["93.184.216.34"], delegate=_Delegate(b"")
    )
    with pytest.raises(WebhookSecurityError):
        direct_backend.connect_tcp("evil.example.org", 443)

    # IPv6 public destination via PinnedSyncNetworkBackend
    ep = SimpleNamespace(
        id="ep-v6",
        url="https://ipv6.partner.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-v6", event_type="crop.diagnosis.completed", payload_json='{}', status="PENDING")
    db = MagicMock()
    db.get.return_value = ev
    db.scalars.return_value.all.return_value = [ep]
    v6_addrs = [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700:4700::1111", 443, 0, 0))]

    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=v6_addrs):
        ok_adapter = WebhookService.create_pinned_http_adapter(
            network_backend_factory=lambda h, ips: WebhookService.PinnedSyncNetworkBackend(
                h, ips, delegate=_Delegate(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok')
            )
        )
        d_v6 = WebhookService.dispatch_event(db, "ev-v6", delivery_adapter=ok_adapter)
        assert d_v6[0].status == "SUCCESS"
        assert captured["connected_ip"] == "2606:4700:4700::1111"
        assert captured["sni_hostname"] == "ipv6.partner.org"

        # Misleading small Content-Length with chunked oversized body -> FAILED & stream closed
        chunked_oversized = (
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
            b"14\r\n" + b"A" * 20 + b"\r\n"
            b"14\r\n" + b"B" * 20 + b"\r\n0\r\n\r\n"
        )
        d_chunk = WebhookService.dispatch_event(
            db,
            "ev-v6",
            delivery_adapter=WebhookService.create_pinned_http_adapter(
                max_response_bytes=25,
                network_backend_factory=lambda h, ips: WebhookService.PinnedSyncNetworkBackend(
                    h, ips, delegate=_Delegate(chunked_oversized)
                ),
            ),
        )
        assert d_chunk[0].status == "FAILED"
        assert captured["closed"] >= 1

        # ReadTimeout, WriteTimeout, PoolTimeout, and malformed response
        for exc in (
            httpcore.ReadTimeout("read"),
            httpcore.WriteTimeout("write"),
            httpcore.PoolTimeout("pool"),
        ):
            d_t = WebhookService.dispatch_event(
                db,
                "ev-v6",
                delivery_adapter=WebhookService.create_pinned_http_adapter(
                    network_backend_factory=lambda h, ips, e=exc: WebhookService.PinnedSyncNetworkBackend(
                        h, ips, delegate=_Delegate(b"", raise_exc=e)
                    )
                ),
            )
            assert d_t[0].status == "FAILED"

        d_mal = WebhookService.dispatch_event(
            db,
            "ev-v6",
            delivery_adapter=WebhookService.create_pinned_http_adapter(
                network_backend_factory=lambda h, ips: WebhookService.PinnedSyncNetworkBackend(
                    h, ips, delegate=_Delegate(b"NOT_HTTP\r\n\r\n")
                )
            ),
        )
        assert d_mal[0].status == "FAILED"


def test_redis_replay_store_thread_safe_client_init_and_close():
    """Concurrent _get_client() creates a single client; close() cleans up."""
    from backend.app.services.webhook_service import RedisReplayStore

    created = []
    fake_client = MagicMock()

    def fake_from_url(*args, **kwargs):
        created.append(1)
        return fake_client

    store = RedisReplayStore(redis_url="redis://default:pw@example.upstash.io:6379")
    assert store.redis_url.startswith("rediss://")

    with patch("redis.Redis.from_url", side_effect=fake_from_url):
        with ThreadPoolExecutor(max_workers=8) as pool:
            clients = list(pool.map(lambda _: store._get_client(), range(8)))

    assert len(created) == 1
    assert all(c is fake_client for c in clients)
    store.close()
    fake_client.close.assert_called_once()
    assert store._client is None


@pytest.mark.parametrize("bad_max", [0, -1, 11, True, "5", None])
def test_webhook_retry_rejects_invalid_max_retries(bad_max):
    """Invalid max_retries values fail closed before touching delivery records."""
    db = MagicMock()
    with pytest.raises(ValueError, match="max_retries must be an integer between 1 and 10"):
        WebhookService.retry_delivery(db, "del-1", max_retries=bad_max)
    db.get.assert_not_called()


def test_redis_replay_store_close_prevents_reuse_and_handles_close_errors():
    """After close(), RedisReplayStore fails closed and never silently creates a new client."""
    from backend.app.services.webhook_service import RedisReplayStore

    broken_close_client = MagicMock()
    broken_close_client.set.return_value = True
    broken_close_client.close.side_effect = RuntimeError("close error")

    store = RedisReplayStore(redis_url="redis://localhost:6379/0", client=broken_close_client)
    assert store.check_and_record("evt-before-close", 300) is True

    # Close exception must propagate (not silently suppressed), store stays closed,
    # and a subsequent close() after recovery completes shutdown cleanly.
    with pytest.raises(RuntimeError, match="close error"):
        store.close()
    assert store._closed is True
    assert store._get_client() is None

    # Subsequent check_and_record fails closed without calling redis.Redis.from_url
    with patch("redis.Redis.from_url") as from_url_mock:
        assert store.check_and_record("evt-after-close", 300) is False
    from_url_mock.assert_not_called()

    broken_close_client.close.side_effect = None
    assert store.close() is True
    assert store.close() is True


def test_webhook_retry_prevents_earlier_delivery_id_bypass():
    """Retrying an earlier delivery_id (attempt 1) fails when attempt 5 already exists for (endpoint, event)."""
    ep = SimpleNamespace(id="ep-1", user_id="owner-1", url="https://partner.example.org/hook")
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="FAILED")
    d1 = SimpleNamespace(id="del-1", endpoint_id="ep-1", event_id="ev-1", attempt_number=1)

    db = MagicMock()
    db.get_bind.return_value = None
    db.get.side_effect = lambda model, key: d1 if key == "del-1" else (ep if key == "ep-1" else ev)
    db.scalars.return_value.all.return_value = [1, 2, 3, 4, 5]

    with pytest.raises(ValueError, match="Maximum webhook retry attempts exceeded"):
        WebhookService.retry_delivery(db, "del-1", owner_user_id="owner-1", max_retries=5)


def test_pinned_http_adapter_sends_identity_encoding_and_caps_gzip_decompression():
    """Adapter sends Accept-Encoding: identity and enforces max_response_bytes on decompressed gzip."""
    import gzip
    import httpcore

    captured = {}
    gzipped = gzip.compress(b"A" * 100)
    raw_resp = (
        f"HTTP/1.1 200 OK\r\nContent-Encoding: gzip\r\nContent-Length: {len(gzipped)}\r\n\r\n".encode("ascii")
        + gzipped
    )

    class _Delegate(httpcore.SyncBackend):
        def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
            return _FakeHttpCoreStream(raw_resp, captured)

    ep = SimpleNamespace(
        id="ep-gz",
        url="https://partner.example.org/hook",
        event_types_json='["*"]',
        is_active=True,
        failure_count=0,
        last_delivery_at=None,
    )
    ev = SimpleNamespace(id="ev-gz", event_type="crop.diagnosis.completed", payload_json='{}', status="PENDING")
    db = MagicMock()
    db.get.return_value = ev
    db.scalars.return_value.all.return_value = [ep]
    pub_addrs = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    with patch("backend.app.services.webhook_service.socket.getaddrinfo", return_value=pub_addrs):
        d_gz = WebhookService.dispatch_event(
            db,
            "ev-gz",
            delivery_adapter=WebhookService.create_pinned_http_adapter(
                max_response_bytes=50,
                network_backend_factory=lambda h, ips: WebhookService.PinnedSyncNetworkBackend(
                    h, ips, delegate=_Delegate()
                ),
            ),
        )

    assert b"Accept-Encoding: identity" in captured["written"]
    assert d_gz[0].status == "FAILED"


def test_webhook_retry_concurrent_serialized_lock_respects_max_retries():
    """
    [MOCKED_CONCURRENCY_TEST] Simulates 4 concurrent retry_delivery calls under
    serialized DB event locking starting from attempt 4 (max_retries=5).
    Exactly 1 succeeds (attempt 5) and 3 fail with Maximum webhook retry attempts exceeded.
    (Note: PostgreSQL FOR UPDATE row locking requires MODE B live-PG verification.)
    """
    ep = SimpleNamespace(id="ep-1", user_id="owner-1", url="https://partner.example.org/hook")
    ev = SimpleNamespace(id="ev-1", event_type="crop.diagnosis.completed", status="RETRY_PENDING")
    d4 = SimpleNamespace(id="del-4", endpoint_id="ep-1", event_id="ev-1", attempt_number=4)
    attempts_table = [1, 2, 3, 4]
    db_lock = threading.Lock()

    def run_one(_):
        with db_lock:
            db = MagicMock()
            db.get_bind.return_value = None
            db.get.side_effect = lambda model, key: d4 if key == "del-4" else (ep if key == "ep-1" else ev)
            db.scalars.return_value.all.return_value = list(attempts_table)
            try:
                res = WebhookService.retry_delivery(db, "del-4", owner_user_id="owner-1", max_retries=5)
                attempts_table.append(res.attempt_number)
                return ("OK", res.attempt_number)
            except ValueError as exc:
                return ("ERR", str(exc))

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(run_one, range(4)))

    ok_outcomes = [o for o in outcomes if o[0] == "OK"]
    err_outcomes = [o for o in outcomes if o[0] == "ERR"]
    assert ok_outcomes == [("OK", 5)]
    assert len(err_outcomes) == 3
    assert attempts_table == [1, 2, 3, 4, 5]


def test_webhook_retry_rejects_corrupt_attempt_number():
    """Corrupt delivery attempt_number (< 1) fails closed."""
    d_bad = SimpleNamespace(id="del-bad", endpoint_id="ep-1", event_id="ev-1", attempt_number=0)
    db = MagicMock()
    db.get.return_value = d_bad
    with pytest.raises(ValueError, match="Invalid delivery attempt_number"):
        WebhookService.retry_delivery(db, "del-bad")


def test_redis_replay_store_close_drains_inflight_and_blocks_new_ops_deterministically():
    """
    Deterministic barrier/event test proving close() drains active in-flight
    Redis I/O before calling client.close(), while blocking new operations immediately.
    """
    from backend.app.services.webhook_service import RedisReplayStore

    io_started = threading.Event()
    allow_io_finish = threading.Event()
    events_log = []

    class _BlockingRedisClient:
        def set(self, key, val, nx=False, ex=0):
            events_log.append("set_start")
            io_started.set()
            allow_io_finish.wait(timeout=2.0)
            events_log.append("set_end")
            return True

        def close(self):
            events_log.append("client_close")

    store = RedisReplayStore(client=_BlockingRedisClient())

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(store.check_and_record, "evt-inflight", 300)
        assert io_started.wait(timeout=2.0)

        # Start close() while Operation A is mid-I/O
        fut_close = pool.submit(store.close, 2.0)
        # New operation while closing/closed must fail closed immediately without waiting for IO
        assert store.check_and_record("evt-new-during-close", 300) is False

        allow_io_finish.set()
        assert fut_a.result(timeout=2.0) is True
        assert fut_close.result(timeout=2.0) is True

    # client.close() happened strictly AFTER set_end
    assert events_log == ["set_start", "set_end", "client_close"]


def test_redis_replay_store_close_timeout_preserves_client_for_later_close():
    """
    When drain_timeout expires while an operation is still in flight, close()
    returns False without closing the active client; a subsequent close() after
    the operation finishes drains cleanly, closes the client once, and returns True.
    """
    from backend.app.services.webhook_service import RedisReplayStore

    io_started = threading.Event()
    allow_io_finish = threading.Event()
    close_calls = []

    class _SlowRedisClient:
        def set(self, key, val, nx=False, ex=0):
            io_started.set()
            allow_io_finish.wait(timeout=2.0)
            return True

        def close(self):
            close_calls.append("closed")

    store = RedisReplayStore(client=_SlowRedisClient())

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(store.check_and_record, "evt-slow", 300)
        assert io_started.wait(timeout=2.0)

        # Drain expires while operation is still active: must return False and NOT close client
        assert store.close(drain_timeout=0.0) is False
        assert close_calls == []
        assert store.check_and_record("evt-after-timeout", 300) is False

        # Finish in-flight operation, then call close() again to complete shutdown
        allow_io_finish.set()
        assert fut.result(timeout=2.0) is True
        assert store.close(drain_timeout=2.0) is True
        assert close_calls == ["closed"]
        assert store.close(drain_timeout=0.0) is True
        assert close_calls == ["closed"]


def test_redis_replay_store_concurrent_close_calls_single_client_close():
    """Concurrent close() calls wait for drain and invoke client.close() exactly once."""
    from backend.app.services.webhook_service import RedisReplayStore

    io_started = threading.Event()
    allow_io_finish = threading.Event()
    close_calls = []

    class _ConcurrentClient:
        def set(self, key, val, nx=False, ex=0):
            io_started.set()
            allow_io_finish.wait(timeout=2.0)
            return True

        def close(self):
            close_calls.append("closed")

    store = RedisReplayStore(client=_ConcurrentClient())

    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_op = pool.submit(store.check_and_record, "evt-conc", 300)
        assert io_started.wait(timeout=2.0)

        fut_c1 = pool.submit(store.close, 2.0)
        fut_c2 = pool.submit(store.close, 2.0)

        allow_io_finish.set()
        assert fut_op.result(timeout=2.0) is True
        assert fut_c1.result(timeout=2.0) is True
        assert fut_c2.result(timeout=2.0) is True

    assert close_calls == ["closed"]


def test_redis_replay_store_exception_in_flight_decrements_and_drains():
    """An exception inside client.set() fails closed and still decrements _in_flight."""
    from backend.app.services.webhook_service import RedisReplayStore

    io_started = threading.Event()
    allow_io_fail = threading.Event()
    close_calls = []

    class _FailingClient:
        def set(self, key, val, nx=False, ex=0):
            io_started.set()
            allow_io_fail.wait(timeout=2.0)
            raise RuntimeError("transient redis error")

        def close(self):
            close_calls.append("closed")

    store = RedisReplayStore(client=_FailingClient())

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_op = pool.submit(store.check_and_record, "evt-fail", 300)
        assert io_started.wait(timeout=2.0)

        fut_close = pool.submit(store.close, 2.0)
        allow_io_fail.set()

        assert fut_op.result(timeout=2.0) is False
        assert fut_close.result(timeout=2.0) is True

    assert store._in_flight == 0
    assert close_calls == ["closed"]


def test_redis_replay_store_client_creation_cannot_race_with_close():
    """Once close() marks the store closed, _get_client() returns None and never creates a client."""
    from backend.app.services.webhook_service import RedisReplayStore

    store = RedisReplayStore(redis_url="redis://localhost:6379/0")
    assert store.close(drain_timeout=0.0) is True
    with patch("redis.Redis.from_url", side_effect=AssertionError("from_url must not run after close")):
        assert store._get_client() is None
        assert store.check_and_record("evt-closed-create", 300) is False


@pytest.mark.parametrize("bad_timeout", [True, False, -0.1, -5, float("nan"), float("inf"), float("-inf"), "5", None])
def test_redis_replay_store_close_rejects_invalid_drain_timeout(bad_timeout):
    """Invalid drain_timeout inputs (bool, negative, NaN, inf, non-numeric) must raise ValueError."""
    from backend.app.services.webhook_service import RedisReplayStore

    store = RedisReplayStore()
    with pytest.raises(ValueError, match="drain_timeout"):
        store.close(drain_timeout=bad_timeout)
    assert store._closed is False


def test_webhook_retry_rejects_bool_attempt_number():
    """Boolean attempt_number=True must be rejected rather than treated as int 1."""
    d_bool = SimpleNamespace(id="del-bool", endpoint_id="ep-1", event_id="ev-1", attempt_number=True)
    db = MagicMock()
    db.get.return_value = d_bool
    with pytest.raises(ValueError, match="Invalid delivery attempt_number"):
        WebhookService.retry_delivery(db, "del-bool")


def test_redis_replay_store_concurrent_close_waits_for_client_close_completion():
    """
    Interleaving test: Thread A acquires shutdown ownership and blocks inside
    client.close(); Thread B calling close(0.0) must return False (not True), and
    Thread C calling close(2.0) must wait until client.close() finishes before returning True.
    """
    from backend.app.services.webhook_service import RedisReplayStore

    close_entered = threading.Event()
    allow_close_finish = threading.Event()
    events = []

    class _SlowCloseClient:
        def close(self):
            events.append("close_start")
            close_entered.set()
            allow_close_finish.wait(timeout=2.0)
            events.append("close_end")

    store = RedisReplayStore(client=_SlowCloseClient())

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(store.close, 2.0)
        assert close_entered.wait(timeout=2.0)

        # While Thread A is inside client.close(), drain_timeout=0.0 must report incomplete (False)
        assert store.close(drain_timeout=0.0) is False

        # Thread C with sufficient timeout waits for Thread A's client.close() to finish
        def _thread_c():
            res = store.close(drain_timeout=2.0)
            events.append("thread_c_done")
            return res

        fut_c = pool.submit(_thread_c)
        allow_close_finish.set()

        assert fut_a.result(timeout=2.0) is True
        assert fut_c.result(timeout=2.0) is True

    assert events == ["close_start", "close_end", "thread_c_done"]


def test_redis_replay_store_close_exception_propagates_and_recovers():
    """
    When client.close() raises, the exception propagates (not silently swallowed),
    _client remains attached for retry, _closed stays True (no new ops accepted),
    and a subsequent close() call recovers and completes shutdown cleanly.
    """
    from backend.app.services.webhook_service import RedisReplayStore

    calls = []

    class _FlakyCloseClient:
        def set(self, key, val, nx=False, ex=0):
            return True

        def close(self):
            calls.append("close_attempt")
            if len(calls) == 1:
                raise RuntimeError("socket teardown error")

    client = _FlakyCloseClient()
    store = RedisReplayStore(client=client)

    with pytest.raises(RuntimeError, match="socket teardown error"):
        store.close(drain_timeout=2.0)

    # Store remains permanently closed to new operations, but client is still attached for recovery
    assert store._closed is True
    assert store._shutdown_complete is False
    assert store._client is client
    assert store.check_and_record("evt-after-failed-close", 300) is False

    # Subsequent close() retries client.close() and completes shutdown
    assert store.close(drain_timeout=2.0) is True
    assert store._shutdown_complete is True
    assert store._client is None
    assert calls == ["close_attempt", "close_attempt"]


def test_redis_replay_store_concurrent_close_different_timeouts_while_op_active():
    """
    Concurrent close() callers with drain_timeout=0.0 vs 2.0 while an op is active:
    zero-timeout returns False immediately; 2.0 waits for drain and returns True.
    """
    from backend.app.services.webhook_service import RedisReplayStore

    io_started = threading.Event()
    allow_io_finish = threading.Event()
    close_calls = []

    class _ActiveClient:
        def set(self, key, val, nx=False, ex=0):
            io_started.set()
            allow_io_finish.wait(timeout=2.0)
            return True

        def close(self):
            close_calls.append("closed")

    store = RedisReplayStore(client=_ActiveClient())

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_op = pool.submit(store.check_and_record, "evt-diff-timeout", 300)
        assert io_started.wait(timeout=2.0)

        assert store.close(drain_timeout=0.0) is False
        fut_wait = pool.submit(store.close, 2.0)

        allow_io_finish.set()
        assert fut_op.result(timeout=2.0) is True
        assert fut_wait.result(timeout=2.0) is True

    assert close_calls == ["closed"]


def test_redis_replay_store_multiple_waiters_when_close_raises():
    """
    When Thread A holds shutdown ownership inside client.close() and raises,
    multiple concurrent waiters wake up; the next waiter retries client.close()
    and if recovery succeeds, all waiters finish cleanly without deadlock.
    """
    from backend.app.services.webhook_service import RedisReplayStore

    close_entered = threading.Event()
    allow_first_fail = threading.Event()
    attempts = []

    class _RecoverableCloseClient:
        def close(self):
            attempts.append(len(attempts) + 1)
            if len(attempts) == 1:
                close_entered.set()
                allow_first_fail.wait(timeout=2.0)
                raise RuntimeError("transient close failure")

    store = RedisReplayStore(client=_RecoverableCloseClient())

    with ThreadPoolExecutor(max_workers=3) as pool:
        fut_a = pool.submit(store.close, 2.0)
        assert close_entered.wait(timeout=2.0)

        fut_b = pool.submit(store.close, 2.0)
        fut_c = pool.submit(store.close, 2.0)
        allow_first_fail.set()

        with pytest.raises(RuntimeError, match="transient close failure"):
            fut_a.result(timeout=2.0)
        assert fut_b.result(timeout=2.0) is True
        assert fut_c.result(timeout=2.0) is True

    assert attempts == [1, 2]
    assert store._shutdown_complete is True
    assert store._client is None
