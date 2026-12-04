"""Redis 缓存与分布式锁封装（生产直连 Redis，无服务时自动降级本地线程安全缓存）。"""

from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterator

import redis

from ..config import settings


class CacheManager:
    def __init__(self, redis_url: str) -> None:
        self._redis_url = redis_url
        self._client: redis.Redis | None = None
        self._redis_available: bool | None = None
        self._last_probe: float = 0.0
        self._mem_lock = threading.RLock()
        self._mem_cache: dict[str, tuple[float, str]] = {}
        self._named_locks: dict[str, threading.RLock] = {}

    def _get_client(self) -> redis.Redis | None:
        now = time.monotonic()
        if self._redis_available is False and now - self._last_probe < 30.0:
            return None
        if self._client is None:
            self._client = redis.Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=0.4,
                socket_timeout=0.5,
            )
        if self._redis_available is None or now - self._last_probe >= 30.0:
            self._last_probe = now
            try:
                self._client.ping()
                self._redis_available = True
            except Exception:
                self._redis_available = False
                return None
        return self._client if self._redis_available else None

    @property
    def backend_mode(self) -> str:
        return "redis" if self._get_client() is not None else "memory-fallback"

    def get_json(self, key: str) -> Any | None:
        client = self._get_client()
        if client is not None:
            try:
                raw = client.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception:
                self._redis_available = False
        with self._mem_lock:
            entry = self._mem_cache.get(key)
            if not entry:
                return None
            expires_at, raw = entry
            if time.monotonic() > expires_at:
                self._mem_cache.pop(key, None)
                return None
            return json.loads(raw)

    def set_json(self, key: str, value: Any, ttl: int | None = None) -> None:
        ttl_sec = ttl if ttl is not None else settings.cache_ttl_seconds
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        client = self._get_client()
        if client is not None:
            try:
                client.setex(key, ttl_sec, encoded)
                return
            except Exception:
                self._redis_available = False
        with self._mem_lock:
            self._mem_cache[key] = (time.monotonic() + ttl_sec, encoded)

    def delete_prefix(self, prefix: str) -> None:
        client = self._get_client()
        if client is not None:
            try:
                keys = list(client.scan_iter(match=f"{prefix}*"))
                if keys:
                    client.delete(*keys)
            except Exception:
                self._redis_available = False
        with self._mem_lock:
            stale = [k for k in self._mem_cache if k.startswith(prefix)]
            for k in stale:
                self._mem_cache.pop(k, None)

    @contextmanager
    def distributed_lock(self, name: str, timeout: int = 60, blocking_timeout: int = 30) -> Iterator[None]:
        client = self._get_client()
        if client is not None:
            lock = client.lock(f"litreview:lock:{name}", timeout=timeout, blocking_timeout=blocking_timeout)
            acquired = False
            try:
                acquired = bool(lock.acquire(blocking=True))
            except Exception:
                self._redis_available = False
                acquired = False
            else:
                if not acquired:
                    raise TimeoutError(f"分布式锁 [{name}] 获取超时（{blocking_timeout}s），并发写入繁忙请稍后重试")
                try:
                    yield
                    return
                finally:
                    try:
                        lock.release()
                    except Exception:
                        pass
        with self._mem_lock:
            local_lock = self._named_locks.setdefault(name, threading.RLock())
        acquired_local = local_lock.acquire(timeout=blocking_timeout)
        if not acquired_local:
            raise TimeoutError(f"本地并发锁 [{name}] 获取超时（{blocking_timeout}s），请稍后重试")
        try:
            yield
        finally:
            local_lock.release()


cache_manager = CacheManager(settings.redis_url)
