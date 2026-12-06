"""
ACREVIA - Webhook & Transactional Outbox Event System.
Stage 14: Transactional outbox pattern, HMAC-SHA256 signing, SSRF/DNS-rebinding
protection, replay-nonce verification, and explicit delivery adapter semantics.
"""

from datetime import datetime, timezone
import hashlib
import hmac
import ipaddress
import json
import math
import secrets
import socket
import ssl
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Protocol, Tuple
from urllib.parse import urlparse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models.interoperability import WebhookEndpoint, WebhookEvent, WebhookDelivery


class WebhookSecurityError(Exception):
    """Raised when webhook URL fails SSRF or DNS-rebinding security validation."""
    pass


class WebhookResponseLimitError(Exception):
    """Raised when a webhook destination response exceeds max_response_bytes."""
    pass


class ReplayStore(Protocol):
    """Protocol for replay-nonce tracking (must fail closed on unavailability)."""

    def check_and_record(self, event_id: str, ttl_seconds: int) -> bool:
        """Return True if event_id is fresh and recorded; False if duplicate."""
        ...


class RedisReplayStore:
    """
    Durable, atomic cross-process replay store backed by Redis `SET ... NX EX`.
    Fails closed (returns False) if Redis is unconfigured, unreachable, or returns
    an unexpected response. Uses SHA-256 hashed event IDs to prevent key injection.
    """

    MAX_EVENT_ID_LENGTH = 256
    MAX_TTL_SECONDS = 86400

    def __init__(
        self,
        redis_url: Optional[str] = None,
        client: Any = None,
        key_prefix: str = "acrevia:webhook:replay:",
        connection_timeout_seconds: float = 2.5,
    ) -> None:
        if redis_url and redis_url.startswith("redis://") and "upstash.io" in redis_url:
            redis_url = "rediss://" + redis_url[len("redis://"):]
        self.redis_url = redis_url
        self._client = client
        self._closed = False
        self._closing = False
        self._shutdown_complete = False
        self._in_flight = 0
        self._client_lock = threading.Lock()
        self._drain_cond = threading.Condition(self._client_lock)
        self.key_prefix = key_prefix
        self.timeout = connection_timeout_seconds

    def _get_client_locked(self) -> Any:
        if self._closed:
            return None
        if self._client is None and self.redis_url:
            try:
                import redis

                self._client = redis.Redis.from_url(
                    self.redis_url,
                    socket_connect_timeout=self.timeout,
                    socket_timeout=self.timeout,
                    decode_responses=True,
                )
            except Exception:
                self._client = None
        return self._client

    def _get_client(self) -> Any:
        with self._client_lock:
            return self._get_client_locked()

    def check_and_record(self, event_id: str, ttl_seconds: int) -> bool:
        if not event_id or not isinstance(event_id, str):
            return False
        normalized = event_id.strip()
        if (
            not normalized
            or len(normalized) > self.MAX_EVENT_ID_LENGTH
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized)
        ):
            return False
        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, int)
            or ttl_seconds <= 0
            or ttl_seconds > self.MAX_TTL_SECONDS
        ):
            return False

        with self._client_lock:
            if self._closed:
                return False
            client = self._get_client_locked()
            if client is None:
                return False
            self._in_flight += 1

        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        key = f"{self.key_prefix}{digest}"
        try:
            was_set = client.set(key, "1", nx=True, ex=ttl_seconds)
            return was_set is True or was_set == "OK" or was_set == b"OK"
        except Exception:
            return False
        finally:
            with self._client_lock:
                self._in_flight -= 1
                if self._in_flight == 0:
                    self._drain_cond.notify_all()

    def close(self, drain_timeout: float = 5.0) -> bool:
        """
        Mark store permanently closed, wait up to `drain_timeout` seconds for any
        in-flight Redis operations (and any concurrent shutdown in progress) to
        complete, and close/detach the cached client only after all active
        operations have finished.

        Lifecycle & Exception Contract:
        - Sets `_closed = True` immediately under `_client_lock` so no new
          operations or client creation can start, even if `client.close()` fails.
        - Returns `True` ONLY when shutdown is completely finished (`_client` is
          detached/closed without error).
        - Returns `False` if `drain_timeout` expires while operations remain in
          flight OR while another thread is still executing `client.close()`.
        - Concurrent callers never close the same client twice and never report
          `True` before `client.close()` has finished.
        - If `client.close()` raises an exception, `_client` remains attached
          for recovery by a subsequent `close()` call, `_shutdown_complete`
          remains `False`, `_drain_cond` notifies waiting callers, and the
          exception is propagated (never silently suppressed).
        """
        if (
            isinstance(drain_timeout, bool)
            or not isinstance(drain_timeout, (int, float))
            or not math.isfinite(drain_timeout)
            or drain_timeout < 0
        ):
            raise ValueError("drain_timeout must be a finite non-negative number")

        with self._client_lock:
            self._closed = True
            if self._shutdown_complete:
                return True
            deadline = time.monotonic() + float(drain_timeout)
            while self._in_flight > 0 or self._closing:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._drain_cond.wait(timeout=remaining)
            if self._shutdown_complete:
                return True
            client = self._client
            if client is None:
                self._shutdown_complete = True
                self._drain_cond.notify_all()
                return True
            self._closing = True

        close_succeeded = False
        try:
            if hasattr(client, "close"):
                client.close()
            close_succeeded = True
        finally:
            with self._client_lock:
                self._closing = False
                if close_succeeded:
                    self._client = None
                    self._shutdown_complete = True
                self._drain_cond.notify_all()
        return True


# Adapter signature: (endpoint, event, attempt_number, validated_ips) -> (status_code, body_snippet, duration_ms)
WebhookDeliveryAdapter = Callable[
    [WebhookEndpoint, WebhookEvent, int, List[str]],
    Tuple[int, Optional[str], int],
]


class WebhookService:
    """
    Manages transactional outbox event recording, endpoint registration,
    cryptographic HMAC signature generation, SSRF/DNS-rebinding prevention,
    and explicit delivery-adapter audits.
    """

    # Maximum allowed clock skew in seconds (5 minutes)
    MAX_CLOCK_SKEW_SECONDS = 300

    @staticmethod
    def _validate_ip_address(ip_obj: ipaddress._BaseAddress) -> None:
        """Reject private, loopback, link-local, multicast, reserved, unspecified, and metadata IPs."""
        if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
            ip_obj = ip_obj.ipv4_mapped

        if (
            ip_obj.is_loopback
            or ip_obj.is_private
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
            or str(ip_obj) == "169.254.169.254"
        ):
            raise WebhookSecurityError("Prohibited destination network address (SSRF prevention)")

    @classmethod
    def validate_destination_url(cls, url: str, resolve_dns: bool = False) -> str:
        """
        Guards against Server-Side Request Forgery (SSRF).
        Rejects non-HTTP(S) schemes, URL userinfo, localhost/internal names,
        and prohibited IPv4/IPv6 ranges (including IPv4-mapped IPv6).
        When `resolve_dns=True`, also resolves DNS and validates all returned IPs.
        Returns the normalized lowercase hostname (trailing dot stripped).
        """
        if not isinstance(url, str) or not url.strip():
            raise WebhookSecurityError("Webhook URL must be a non-empty string")

        try:
            parsed = urlparse(url.strip())
        except Exception:
            raise WebhookSecurityError("Invalid webhook URL structure")

        if parsed.scheme not in ("http", "https"):
            raise WebhookSecurityError(f"Prohibited scheme '{parsed.scheme}'. Only HTTPS/HTTP are permitted.")

        if parsed.username is not None or parsed.password is not None:
            raise WebhookSecurityError("URL userinfo credentials are prohibited (SSRF prevention)")

        hostname = parsed.hostname
        if not hostname:
            raise WebhookSecurityError("Webhook URL must contain a valid hostname")

        lower_host = hostname.rstrip(".").lower()
        if not lower_host or lower_host in ("localhost", "127.0.0.1", "::1", "0.0.0.0", "metadata.google.internal", "instance-data"):
            raise WebhookSecurityError("Prohibited internal destination hostname (SSRF prevention)")

        try:
            ip = ipaddress.ip_address(lower_host)
            cls._validate_ip_address(ip)
        except ValueError:
            # Domain name
            if resolve_dns:
                cls.resolve_and_validate_destination(url)

        return lower_host

    @classmethod
    def resolve_and_validate_destination(cls, url: str) -> Tuple[str, List[str]]:
        """
        Validates URL syntax, resolves DNS once, validates every returned IP
        against prohibited classes, and returns `(normalized_host, validated_ips)`
        so callers/adapters can pin the validated IP without a second lookup.
        """
        normalized_host = cls.validate_destination_url(url, resolve_dns=False)
        parsed = urlparse(url.strip())
        port = parsed.port or (443 if parsed.scheme == "https" else 80)

        try:
            ip = ipaddress.ip_address(normalized_host)
            cls._validate_ip_address(ip)
            return normalized_host, [str(ip)]
        except ValueError:
            pass

        try:
            addr_infos = socket.getaddrinfo(normalized_host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as exc:
            raise WebhookSecurityError("Destination hostname could not be resolved") from exc

        validated_ips: List[str] = []
        for info in addr_infos:
            sockaddr = info[4]
            if not sockaddr:
                continue
            raw_ip = sockaddr[0].split("%")[0]
            ip_obj = ipaddress.ip_address(raw_ip)
            cls._validate_ip_address(ip_obj)
            ip_str = str(ip_obj)
            if ip_str not in validated_ips:
                validated_ips.append(ip_str)

        if not validated_ips:
            raise WebhookSecurityError("Destination hostname resolved to zero usable addresses")

        return normalized_host, validated_ips

    @classmethod
    def register_endpoint(
        cls,
        db: Session,
        user_id: str,
        url: str,
        event_types: List[str],
        partner_id: Optional[str] = None,
        resolve_dns: bool = False,
    ) -> Tuple[WebhookEndpoint, str]:
        cls.validate_destination_url(url, resolve_dns=resolve_dns)

        raw_secret = f"whsec_{secrets.token_urlsafe(32)}"
        secret_hash = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()

        endpoint = WebhookEndpoint(
            user_id=user_id,
            partner_id=partner_id,
            url=url,
            secret_hash=secret_hash,
            event_types_json=json.dumps(event_types),
            is_active=True,
            failure_count=0,
        )
        db.add(endpoint)
        db.commit()
        db.refresh(endpoint)

        return endpoint, raw_secret

    @classmethod
    def compute_hmac_signature(cls, secret: str, timestamp: str, payload_str: str) -> str:
        """Computes HMAC-SHA256 signature in format: sha256=<hex_digest>."""
        signed_data = f"{timestamp}.{payload_str}".encode("utf-8")
        signature = hmac.new(secret.encode("utf-8"), signed_data, hashlib.sha256).hexdigest()
        return f"sha256={signature}"

    @classmethod
    def verify_incoming_signature(
        cls,
        secret: str,
        signature_header: str,
        timestamp_header: str,
        payload_str: str,
        event_id: Optional[str] = None,
        replay_store: Optional[ReplayStore] = None,
    ) -> bool:
        """
        Verifies finite timestamp freshness (within 5 minutes), constant-time
        HMAC signature, and optional replay-nonce uniqueness (fail-closed if
        `replay_store` is provided and unavailable or sees a duplicate).
        """
        if not secret or not signature_header or not timestamp_header:
            return False

        try:
            ts = float(timestamp_header)
            if not math.isfinite(ts):
                return False
            now = datetime.now(timezone.utc).timestamp()
            if abs(now - ts) > cls.MAX_CLOCK_SKEW_SECONDS:
                return False
        except (ValueError, TypeError):
            return False

        expected = cls.compute_hmac_signature(secret, timestamp_header, payload_str)
        if not hmac.compare_digest(expected, signature_header):
            return False

        if replay_store is not None:
            if not event_id or not isinstance(event_id, str):
                return False
            try:
                is_fresh = replay_store.check_and_record(event_id, cls.MAX_CLOCK_SKEW_SECONDS)
            except Exception:
                return False
            if not is_fresh:
                return False

        return True

    @classmethod
    def publish_outbox_event(
        cls,
        db: Session,
        event_type: str,
        tenant_id: str,
        entity_type: str,
        entity_id: str,
        payload: Dict[str, Any],
        event_version: str = "1.0",
    ) -> WebhookEvent:
        """Atomically records an event in the outbox table within the caller's transaction."""
        event = WebhookEvent(
            event_type=event_type,
            event_version=event_version,
            tenant_id=tenant_id,
            entity_type=entity_type,
            entity_id=entity_id,
            payload_json=json.dumps(payload),
            status="PENDING",
        )
        db.add(event)
        db.commit()
        db.refresh(event)
        return event

    @classmethod
    def _deliver_to_endpoint(
        cls,
        ep: WebhookEndpoint,
        event: WebhookEvent,
        attempt_number: int,
        delivery_adapter: Optional[WebhookDeliveryAdapter],
        allow_simulated: bool,
    ) -> Tuple[WebhookDelivery, bool]:
        """Execute delivery via explicit adapter or record non-delivered queued/simulated state."""
        if delivery_adapter is None:
            if allow_simulated:
                return (
                    WebhookDelivery(
                        endpoint_id=ep.id,
                        event_id=event.id,
                        attempt_number=attempt_number,
                        response_status_code=None,
                        response_body_snippet='{"simulated": true}',
                        duration_ms=0,
                        status="SIMULATED",
                    ),
                    False,
                )
            return (
                WebhookDelivery(
                    endpoint_id=ep.id,
                    event_id=event.id,
                    attempt_number=attempt_number,
                    response_status_code=None,
                    response_body_snippet=None,
                    duration_ms=0,
                    status="QUEUED_NO_TRANSPORT",
                ),
                False,
            )

        try:
            _, validated_ips = cls.resolve_and_validate_destination(ep.url)
            status_code, body_snippet, duration_ms = delivery_adapter(ep, event, attempt_number, validated_ips)
        except WebhookSecurityError as exc:
            ep.failure_count = (ep.failure_count or 0) + 1
            return (
                WebhookDelivery(
                    endpoint_id=ep.id,
                    event_id=event.id,
                    attempt_number=attempt_number,
                    response_status_code=None,
                    response_body_snippet=str(exc)[:250],
                    duration_ms=0,
                    status="BLOCKED_SSRF",
                ),
                False,
            )
        except Exception as exc:
            ep.failure_count = (ep.failure_count or 0) + 1
            return (
                WebhookDelivery(
                    endpoint_id=ep.id,
                    event_id=event.id,
                    attempt_number=attempt_number,
                    response_status_code=None,
                    response_body_snippet=str(exc)[:250],
                    duration_ms=0,
                    status="FAILED",
                ),
                False,
            )

        if 200 <= status_code < 300:
            ep.last_delivery_at = datetime.now(timezone.utc)
            ep.failure_count = 0
            return (
                WebhookDelivery(
                    endpoint_id=ep.id,
                    event_id=event.id,
                    attempt_number=attempt_number,
                    response_status_code=status_code,
                    response_body_snippet=(body_snippet or "")[:250],
                    duration_ms=max(0, int(duration_ms)),
                    status="SUCCESS",
                ),
                True,
            )

        ep.failure_count = (ep.failure_count or 0) + 1
        return (
            WebhookDelivery(
                endpoint_id=ep.id,
                event_id=event.id,
                attempt_number=attempt_number,
                response_status_code=status_code,
                response_body_snippet=(body_snippet or "")[:250],
                duration_ms=max(0, int(duration_ms)),
                status="FAILED",
            ),
            False,
        )

    @classmethod
    def dispatch_event(
        cls,
        db: Session,
        event_id: str,
        delivery_adapter: Optional[WebhookDeliveryAdapter] = None,
        allow_simulated: bool = False,
    ) -> List[WebhookDelivery]:
        """
        Dispatches a pending outbox event to active matching webhook endpoints.
        Never fabricates HTTP 200 / DELIVERED when `delivery_adapter is None`.
        """
        event = db.get(WebhookEvent, event_id)
        if not event:
            raise ValueError(f"Webhook event '{event_id}' not found")

        endpoints = db.scalars(select(WebhookEndpoint).where(WebhookEndpoint.is_active == True)).all()
        deliveries: List[WebhookDelivery] = []
        any_delivered = False
        any_failed = False

        for ep in endpoints:
            subscribed = json.loads(ep.event_types_json)
            if "*" in subscribed or event.event_type in subscribed:
                delivery, ok = cls._deliver_to_endpoint(
                    ep=ep,
                    event=event,
                    attempt_number=1,
                    delivery_adapter=delivery_adapter,
                    allow_simulated=allow_simulated,
                )
                db.add(delivery)
                deliveries.append(delivery)
                if ok:
                    any_delivered = True
                elif delivery.status in ("FAILED", "BLOCKED_SSRF"):
                    any_failed = True

        if delivery_adapter is None:
            event.status = "SIMULATED" if allow_simulated else "QUEUED"
        elif any_delivered and not any_failed:
            event.status = "DELIVERED"
        elif any_failed:
            event.status = "RETRY_PENDING"
        else:
            event.status = "QUEUED"

        db.commit()
        return deliveries

    class PinnedSyncNetworkBackend:
        """
        httpcore.SyncBackend wrapper that forces TCP connections to pre-validated
        IPs while preserving original-host TLS SNI and HTTP Host headers.
        """

        def __init__(self, pinned_host: str, validated_ips: List[str], delegate: Any = None):
            import httpcore

            class _Backend(httpcore.SyncBackend):
                def connect_tcp(
                    inner_self,
                    host: str,
                    port: int,
                    timeout: Optional[float] = None,
                    local_address: Optional[str] = None,
                    socket_options: Any = None,
                ) -> Any:
                    normalized = (host or "").rstrip(".").lower()
                    if normalized != pinned_host or not validated_ips:
                        raise WebhookSecurityError("Destination host mismatch or missing validated IP (SSRF prevention)")
                    target_ip = validated_ips[0]
                    WebhookService._validate_ip_address(ipaddress.ip_address(target_ip))
                    if delegate is not None:
                        return delegate.connect_tcp(
                            target_ip,
                            port,
                            timeout=timeout,
                            local_address=local_address,
                            socket_options=socket_options,
                        )
                    return super().connect_tcp(
                        target_ip,
                        port,
                        timeout=timeout,
                        local_address=local_address,
                        socket_options=socket_options,
                    )

            self._backend = _Backend()

        def __getattr__(self, name: str) -> Any:
            return getattr(self._backend, name)

    @classmethod
    def create_pinned_http_adapter(
        cls,
        connect_timeout: float = 3.0,
        read_timeout: float = 5.0,
        write_timeout: float = 5.0,
        pool_timeout: float = 3.0,
        max_response_bytes: int = 65536,
        network_backend_factory: Optional[Callable[[str, List[str]], Any]] = None,
    ) -> WebhookDeliveryAdapter:
        """
        Build a synchronous httpx/httpcore delivery adapter that pins TCP
        connections to pre-validated IP addresses while preserving original-host
        TLS SNI/certificate verification and HTTP Host headers.
        Disables redirects (`follow_redirects=False`) and environment proxies (`trust_env=False`).
        """
        import httpcore
        import httpx

        def _adapter(
            endpoint: WebhookEndpoint,
            event: WebhookEvent,
            attempt_number: int,
            validated_ips: List[str],
        ) -> Tuple[int, Optional[str], int]:
            normalized_host = cls.validate_destination_url(endpoint.url, resolve_dns=False)
            backend_wrapper = (
                network_backend_factory(normalized_host, validated_ips)
                if network_backend_factory is not None
                else cls.PinnedSyncNetworkBackend(normalized_host, validated_ips)
            )
            raw_backend = getattr(backend_wrapper, "_backend", backend_wrapper)
            pool = httpcore.ConnectionPool(
                ssl_context=ssl.create_default_context(),
                proxy=None,
                retries=0,
                network_backend=raw_backend,
            )
            transport = httpx.HTTPTransport(trust_env=False, proxy=None, verify=True)
            transport._pool = pool
            timeout_cfg = httpx.Timeout(
                connect=connect_timeout,
                read=read_timeout,
                write=write_timeout,
                pool=pool_timeout,
            )
            started = time.monotonic()
            with httpx.Client(
                transport=transport,
                trust_env=False,
                follow_redirects=False,
                timeout=timeout_cfg,
            ) as client:
                with client.stream(
                    "POST",
                    endpoint.url,
                    content=getattr(event, "payload_json", "{}"),
                    headers={"Content-Type": "application/json", "Accept-Encoding": "identity"},
                ) as response:
                    if 300 <= response.status_code < 400:
                        raise WebhookSecurityError("Webhook redirects are prohibited (SSRF prevention)")
                    content_len_hdr = response.headers.get("content-length")
                    if content_len_hdr is not None:
                        try:
                            if int(content_len_hdr) > max_response_bytes:
                                raise WebhookResponseLimitError("Webhook response exceeded maximum allowed byte limit")
                        except ValueError:
                            pass
                    chunks: List[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        wire_bytes = getattr(response, "num_bytes_downloaded", 0)
                        if total > max_response_bytes or (isinstance(wire_bytes, int) and wire_bytes > max_response_bytes):
                            raise WebhookResponseLimitError("Webhook response exceeded maximum allowed byte limit")
                        chunks.append(chunk)
                    body_text = b"".join(chunks).decode("utf-8", errors="replace")
                    duration_ms = int((time.monotonic() - started) * 1000)
                    return response.status_code, body_text[:250], duration_ms

        return _adapter

    @classmethod
    def retry_delivery(
        cls,
        db: Session,
        delivery_id: str,
        delivery_adapter: Optional[WebhookDeliveryAdapter] = None,
        allow_simulated: bool = False,
        owner_user_id: Optional[str] = None,
        max_retries: int = 5,
    ) -> WebhookDelivery:
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 1 or max_retries > 10:
            raise ValueError("max_retries must be an integer between 1 and 10")
        old_delivery = db.get(WebhookDelivery, delivery_id)
        if not old_delivery:
            raise ValueError(f"Webhook delivery '{delivery_id}' not found")
        if isinstance(old_delivery.attempt_number, bool) or not isinstance(old_delivery.attempt_number, int) or old_delivery.attempt_number < 1:
            raise ValueError("Invalid delivery attempt_number")

        ep = db.get(WebhookEndpoint, old_delivery.endpoint_id)
        bind = db.get_bind() if hasattr(db, "get_bind") else None
        if bind is not None and getattr(getattr(bind, "dialect", None), "name", None) == "postgresql":
            event = db.scalars(
                select(WebhookEvent).where(WebhookEvent.id == old_delivery.event_id).with_for_update()
            ).first()
        else:
            event = db.get(WebhookEvent, old_delivery.event_id)
        if not ep or not event:
            raise ValueError("Webhook endpoint or event not found for retry")
        if owner_user_id is not None and ep.user_id != owner_user_id:
            raise ValueError(f"Webhook delivery '{delivery_id}' not found")

        existing_attempts = db.scalars(
            select(WebhookDelivery.attempt_number).where(
                WebhookDelivery.endpoint_id == ep.id,
                WebhookDelivery.event_id == event.id,
            )
        ).all()
        highest_attempt = max(
            [old_delivery.attempt_number]
            + [a for a in existing_attempts if isinstance(a, int) and not isinstance(a, bool)]
        )
        if highest_attempt >= max_retries:
            raise ValueError("Maximum webhook retry attempts exceeded")

        new_delivery, ok = cls._deliver_to_endpoint(
            ep=ep,
            event=event,
            attempt_number=highest_attempt + 1,
            delivery_adapter=delivery_adapter,
            allow_simulated=allow_simulated,
        )
        if delivery_adapter is None:
            event.status = "SIMULATED" if allow_simulated else "RETRY_PENDING"
        elif ok:
            event.status = "DELIVERED"
        else:
            event.status = "FAILED"

        db.add(new_delivery)
        db.commit()
        db.refresh(new_delivery)
        return new_delivery
