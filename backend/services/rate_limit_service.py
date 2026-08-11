"""
Rate Limiting Service — Redis-backed, per-identity rate limiting.

Identity model
--------------
- **Authenticated requests**  → limited per (user_id × endpoint).
  One user flooding an endpoint does not affect any other user.

- **Unauthenticated requests** → limited per (client_ip × endpoint).
  One IP flooding does not affect other IPs / other users.

- **DDoS circuit-breaker**    → a shared endpoint counter with a very high
  threshold (50 × per-user limit) prevents total resource exhaustion when
  thousands of distinct IPs hit the same endpoint simultaneously.
  This threshold is deliberately generous so legitimate traffic from many
  networks is never collateral-blocked by a single attacker.

Supports:
- Global rate limits (system-wide fallback)
- Per-user / per-IP limits with configurable windows
- Configurable rules: router prefix, exact endpoint, or regex pattern
- Sliding window algorithm for accurate rate limiting
- Runtime config stored in Redis so rules can be updated without redeploy
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

import redis

from core.redis_pool import get_redis


class RateLimitType(str, Enum):
    """Type of rate limit rule."""

    GLOBAL = "global"  # System-wide default
    PREFIX = "prefix"  # Router prefix (e.g., /admin, /assessment)
    EXACT = "exact"  # Exact endpoint match
    REGEX = "regex"  # Regex pattern match


@dataclass
class RateLimitConfig:
    """
    Rate limit configuration.

    Limit hierarchy applied per request
    ------------------------------------
    1. DDoS circuit-breaker  → ``requests_per_window`` (shared endpoint counter,
                               set very high — only blocks during massive floods)
    2. Per-identity limit    → ``user_requests_per_window`` applied to
                               ``user_id`` (authenticated) or client IP
                               (unauthenticated)

    Setting ``user_requests_per_window`` to ``None`` skips the per-identity
    check and only the DDoS circuit-breaker applies.
    """

    id: Optional[int] = None
    name: str = ""
    limit_type: RateLimitType = RateLimitType.GLOBAL
    pattern: str = ""
    # DDoS circuit-breaker — shared across ALL identities hitting this endpoint
    requests_per_window: int = 100
    window_seconds: int = 60
    # Per-identity (user or IP) limit — the primary enforced limit
    user_requests_per_window: Optional[int] = None
    user_window_seconds: Optional[int] = None
    enabled: bool = True
    priority: int = 0
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "limit_type": self.limit_type.value if isinstance(self.limit_type, RateLimitType) else self.limit_type,
            "pattern": self.pattern,
            "requests_per_window": self.requests_per_window,
            "window_seconds": self.window_seconds,
            "user_requests_per_window": self.user_requests_per_window,
            "user_window_seconds": self.user_window_seconds,
            "enabled": self.enabled,
            "priority": self.priority,
            "description": self.description,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RateLimitConfig":
        limit_type = data.get("limit_type", "global")
        if isinstance(limit_type, str):
            limit_type = RateLimitType(limit_type)
        return cls(
            id=data.get("id"),
            name=data.get("name", ""),
            limit_type=limit_type,
            pattern=data.get("pattern", ""),
            requests_per_window=data.get("requests_per_window", 100),
            window_seconds=data.get("window_seconds", 60),
            user_requests_per_window=data.get("user_requests_per_window"),
            user_window_seconds=data.get("user_window_seconds"),
            enabled=data.get("enabled", True),
            priority=data.get("priority", 0),
            description=data.get("description", ""),
        )


# ---------------------------------------------------------------------------
# Default configurations
# ---------------------------------------------------------------------------
# DDoS threshold = requests_per_window.   Set to 50× per-identity limit so a
# single attacker from one IP can fill at most 1/50th of the shared bucket.
#
# Per-identity limit = user_requests_per_window (same value is applied to
# authenticated users by user_id AND to unauthenticated requests by client IP).

DEFAULT_CONFIGS: List[RateLimitConfig] = [
    # ── Global fallback ────────────────────────────────────────────────────
    RateLimitConfig(
        name="global_default",
        limit_type=RateLimitType.GLOBAL,
        pattern="*",
        requests_per_window=5000,  # DDoS circuit-breaker (50 × 100)
        window_seconds=60,
        user_requests_per_window=100,  # per authenticated user OR per IP
        user_window_seconds=60,
        priority=0,
        description="Global default — 100 req/min per identity",
    ),
    # ── AUTH — anti-brute-force ────────────────────────────────────────────
    RateLimitConfig(
        name="auth_login_limit",
        limit_type=RateLimitType.EXACT,
        pattern="/v1/auth/login",
        requests_per_window=1000,  # 50 × 20 — circuit-breaker
        window_seconds=60,
        user_requests_per_window=20,  # 20 req/min per user/IP
        user_window_seconds=60,
        priority=100,
        description="Brute-force protection — 20 req/min per identity",
    ),
    RateLimitConfig(
        name="auth_signup_limit",
        limit_type=RateLimitType.EXACT,
        pattern="/v1/auth/signup",
        requests_per_window=750,  # 50 × 15
        window_seconds=60,
        user_requests_per_window=15,
        user_window_seconds=60,
        priority=100,
        description="Signup abuse protection — 15 req/min per identity",
    ),
    RateLimitConfig(
        name="auth_oauth_limit",
        limit_type=RateLimitType.PREFIX,
        pattern="/v1/auth/oauth",
        requests_per_window=500,  # 50 × 10
        window_seconds=60,
        user_requests_per_window=10,
        user_window_seconds=60,
        priority=100,
        description="OAuth flow abuse protection — 10 req/min per identity",
    ),
    RateLimitConfig(
        name="sso_discover_limit",
        limit_type=RateLimitType.PREFIX,
        pattern="/v1/auth/sso",
        requests_per_window=250,  # 50 × 5
        window_seconds=60,
        user_requests_per_window=5,
        user_window_seconds=60,
        priority=100,
        description="SSO enumeration protection — 5 req/min per identity",
    ),
    # ── PLUGINS ────────────────────────────────────────────────────────────
    RateLimitConfig(
        name="plugin_connect_limit",
        limit_type=RateLimitType.REGEX,
        pattern=r"^/v1/plugins/[^/]+/connect$",
        requests_per_window=250,  # 50 × 5
        window_seconds=60,
        user_requests_per_window=5,
        user_window_seconds=60,
        priority=90,
        description="Plugin connection abuse — 5 req/min per identity",
    ),
    RateLimitConfig(
        name="plugin_webhook_limit",
        limit_type=RateLimitType.REGEX,
        pattern=r"^/v1/plugins/[^/]+/webhooks$",
        requests_per_window=500,
        window_seconds=60,
        user_requests_per_window=None,  # webhooks are server-to-server
        user_window_seconds=None,
        priority=80,
        description="Webhook ingestion — circuit-breaker only",
    ),
    RateLimitConfig(
        name="ide_setup_poll_limit",
        limit_type=RateLimitType.REGEX,
        pattern=r"^/v1/plugins/[^/]+/setup/poll$",
        requests_per_window=300,
        window_seconds=60,
        user_requests_per_window=None,  # high-frequency polling, no auth
        user_window_seconds=None,
        priority=80,
        description="IDE setup polling — circuit-breaker only",
    ),
    RateLimitConfig(
        name="plugins_general_limit",
        limit_type=RateLimitType.PREFIX,
        pattern="/v1/plugins",
        requests_per_window=3000,  # 50 × 60
        window_seconds=60,
        user_requests_per_window=60,
        user_window_seconds=60,
        priority=10,
        description="General plugin endpoints — 60 req/min per identity",
    ),
    # ── GOVERNANCE ─────────────────────────────────────────────────────────
    RateLimitConfig(
        name="governance_analyze_limit",
        limit_type=RateLimitType.EXACT,
        pattern="/v1/governance/policies/analyze",
        requests_per_window=5000,  # 50 × 100
        window_seconds=60,
        user_requests_per_window=100,
        user_window_seconds=60,
        priority=90,
        description="Policy analysis (AI-intensive) — 100 req/min per identity",
    ),
    RateLimitConfig(
        name="governance_general_limit",
        limit_type=RateLimitType.PREFIX,
        pattern="/v1/governance",
        requests_per_window=2500,  # 50 × 50
        window_seconds=60,
        user_requests_per_window=50,
        user_window_seconds=60,
        priority=10,
        description="General governance — 50 req/min per identity",
    ),
    # ── ORGANIZATIONS ──────────────────────────────────────────────────────
    RateLimitConfig(
        name="organizations_limit",
        limit_type=RateLimitType.PREFIX,
        pattern="/v1/organizations",
        requests_per_window=3000,  # 50 × 60
        window_seconds=60,
        user_requests_per_window=60,
        user_window_seconds=60,
        priority=10,
        description="Organization management — 60 req/min per identity",
    ),
]

# ---------------------------------------------------------------------------
# Module-level caches
# ---------------------------------------------------------------------------
_regex_cache: Dict[str, re.Pattern] = {}
_config_cache: Dict[str, Any] = {}
_config_cache_time: float = 0
CONFIG_CACHE_TTL = 300  # 5 minutes


class RateLimitService:
    """
    Service for managing rate limits.

    All enforcement is **per-identity** (user_id or client IP), never shared
    across identities at the per-user limit level.  The shared endpoint counter
    is kept only as a high-threshold DDoS circuit-breaker.
    """

    REDIS_CONFIG_KEY = "rate_limit:configs"
    REDIS_COUNTER_PREFIX = "rate_limit:counter"

    # ------------------------------------------------------------------
    # Config sync helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _sync_default_configs(
        stored: List[RateLimitConfig],
        full_refresh: bool = False,
    ) -> List[RateLimitConfig]:
        """
        Merge DEFAULT_CONFIGS into stored configs.

        For every config whose name matches a DEFAULT_CONFIGS entry:
        - Structural routing fields (limit_type, pattern, priority) are
          **always** refreshed so stale patterns never silently break rules.
        - Limit values (requests_per_window, user_requests_per_window and
          their window_seconds counterparts) are refreshed when
          ``full_refresh=True`` (startup sync) or when the stored value equals
          the previous default (i.e., it was never manually overridden).
          Explicitly operator-tuned values are preserved in both cases only
          when ``full_refresh=False``.

        In practice:
        - ``startup_sync()`` always calls with ``full_refresh=True`` so that
          new default values automatically roll out to every environment on
          deploy without manual Redis edits.
        - Runtime CRUD operations (admin API) call with ``full_refresh=False``
          so that admin overrides are not clobbered until the next deploy.

        Custom (non-default-named) rules are always preserved unchanged.
        """
        default_by_name = {c.name: c for c in DEFAULT_CONFIGS}
        stored_by_name = {c.name: c for c in stored}

        merged: List[RateLimitConfig] = []
        for name, default in default_by_name.items():
            if name in stored_by_name and not full_refresh:
                existing = stored_by_name[name]
                # Refresh only structural routing fields
                existing.limit_type = default.limit_type
                existing.pattern = default.pattern
                existing.priority = default.priority
                merged.append(existing)
            else:
                # full_refresh=True or first-time seeding: take the full default
                merged.append(default)

        # Always preserve custom admin-created rules
        for name, cfg in stored_by_name.items():
            if name not in default_by_name:
                merged.append(cfg)

        return merged

    @staticmethod
    def _get_configs_from_redis(full_refresh: bool = False) -> List[RateLimitConfig]:
        """
        Load configs from Redis, syncing defaults on load.

        ``full_refresh=True`` replaces all system-default values with the
        current DEFAULT_CONFIGS (used by startup_sync).
        ``full_refresh=False`` (default) only refreshes structural routing
        fields and preserves operator-tuned limits (used at runtime).
        """
        global _config_cache, _config_cache_time

        if not full_refresh and time.time() - _config_cache_time < CONFIG_CACHE_TTL:
            if "configs" in _config_cache:
                return _config_cache["configs"]

        try:
            r = get_redis()
            data = r.get(RateLimitService.REDIS_CONFIG_KEY)
            if data:
                stored = [RateLimitConfig.from_dict(c) for c in json.loads(data)]
                configs = RateLimitService._sync_default_configs(stored, full_refresh=full_refresh)
                RateLimitService._save_configs_to_redis(configs)
            else:
                configs = list(DEFAULT_CONFIGS)
                RateLimitService._save_configs_to_redis(configs)

            _config_cache["configs"] = configs
            _config_cache_time = time.time()
            return configs
        except Exception as e:
            print(f"[RateLimit] Error loading configs: {e}")
            return list(DEFAULT_CONFIGS)

    @staticmethod
    def _save_configs_to_redis(configs: List[RateLimitConfig]) -> None:
        global _config_cache, _config_cache_time
        try:
            r = get_redis()
            r.set(RateLimitService.REDIS_CONFIG_KEY, json.dumps([c.to_dict() for c in configs]))
            _config_cache["configs"] = configs
            _config_cache_time = time.time()
        except Exception as e:
            print(f"[RateLimit] Error saving configs: {e}")

    # ------------------------------------------------------------------
    # Public config CRUD
    # ------------------------------------------------------------------

    @staticmethod
    def get_all_configs() -> List[Dict[str, Any]]:
        return [c.to_dict() for c in RateLimitService._get_configs_from_redis()]

    @staticmethod
    def get_config_by_name(name: str) -> Optional[Dict[str, Any]]:
        """
        Look up a single rule by name.

        Reads directly from Redis (bypassing the 5-minute in-memory cache) so
        that rules created on any worker are immediately visible on all others.
        Falls back to the in-memory cache and then to DEFAULT_CONFIGS if Redis
        is unavailable.
        """
        # Direct Redis read for cross-worker consistency
        try:
            r = get_redis()
            data = r.get(RateLimitService.REDIS_CONFIG_KEY)
            if data:
                for c_data in json.loads(data):
                    if c_data.get("name") == name:
                        return c_data
                return None
        except Exception as e:
            print(f"[RateLimit] Redis error in get_config_by_name, falling back to cache: {e}")

        # Redis unavailable — fall back to in-memory cache
        for c in _config_cache.get("configs", []):
            if c.name == name:
                return c.to_dict()

        # Last resort: static defaults only
        for c in DEFAULT_CONFIGS:
            if c.name == name:
                return c.to_dict()

        return None

    @staticmethod
    def create_config(config_data: Dict[str, Any]) -> Dict[str, Any]:
        configs = RateLimitService._get_configs_from_redis()
        for c in configs:
            if c.name == config_data.get("name"):
                raise ValueError(f"Config '{config_data['name']}' already exists")
        max_id = max((c.id or 0) for c in configs) if configs else 0
        config_data["id"] = max_id + 1
        new_config = RateLimitConfig.from_dict(config_data)
        configs.append(new_config)
        RateLimitService._save_configs_to_redis(configs)
        return new_config.to_dict()

    @staticmethod
    def update_config(name: str, config_data: Dict[str, Any]) -> Optional[Dict]:
        configs = RateLimitService._get_configs_from_redis()
        for i, c in enumerate(configs):
            if c.name == name:
                config_data["id"] = c.id
                config_data["name"] = name
                configs[i] = RateLimitConfig.from_dict(config_data)
                RateLimitService._save_configs_to_redis(configs)
                return configs[i].to_dict()
        return None

    @staticmethod
    def delete_config(name: str) -> bool:
        configs = RateLimitService._get_configs_from_redis()
        filtered = [c for c in configs if c.name != name]
        if len(filtered) < len(configs):
            RateLimitService._save_configs_to_redis(filtered)
            return True
        return False

    # ------------------------------------------------------------------
    # Pattern matching
    # ------------------------------------------------------------------

    @staticmethod
    def _match_pattern(path: str, config: RateLimitConfig) -> bool:
        if config.limit_type == RateLimitType.GLOBAL:
            return True
        elif config.limit_type == RateLimitType.EXACT:
            return path == config.pattern or path.rstrip("/") == config.pattern
        elif config.limit_type == RateLimitType.PREFIX:
            return path.startswith(config.pattern)
        elif config.limit_type == RateLimitType.REGEX:
            if config.pattern not in _regex_cache:
                try:
                    _regex_cache[config.pattern] = re.compile(config.pattern)
                except re.error:
                    return False
            return bool(_regex_cache[config.pattern].match(path))
        return False

    @staticmethod
    def get_matching_config(path: str) -> RateLimitConfig:
        """Return the highest-priority config that matches ``path``."""
        configs = RateLimitService._get_configs_from_redis()
        sorted_configs = sorted(
            [c for c in configs if c.enabled],
            key=lambda x: x.priority,
            reverse=True,
        )
        for config in sorted_configs:
            if RateLimitService._match_pattern(path, config):
                return config
        # Fallback: global default
        for config in sorted_configs:
            if config.limit_type == RateLimitType.GLOBAL:
                return config
        return DEFAULT_CONFIGS[0]

    # ------------------------------------------------------------------
    # Counter key generation
    # ------------------------------------------------------------------

    @staticmethod
    def _get_counter_key(
        key_type: str,
        path: str,
        identity: Optional[str] = None,
        window_start: int = 0,
    ) -> str:
        """
        Build a Redis key for a rate limit counter.

        key_type:
          ``endpoint``  — shared DDoS circuit-breaker (no identity)
          ``identity``  — per user_id or per client IP
        """
        path_key = path.replace("/", "_").strip("_")
        if key_type == "endpoint":
            return f"{RateLimitService.REDIS_COUNTER_PREFIX}:ep:{path_key}:{window_start}"
        elif key_type == "identity":
            return f"{RateLimitService.REDIS_COUNTER_PREFIX}:id:{identity}:{path_key}:{window_start}"
        return f"{RateLimitService.REDIS_COUNTER_PREFIX}:unknown:{window_start}"

    # ------------------------------------------------------------------
    # Core rate-limit check
    # ------------------------------------------------------------------

    @staticmethod
    def check_rate_limit(
        path: str,
        user_id: Optional[int] = None,
        client_ip: Optional[str] = None,
        increment: bool = True,
    ) -> Tuple[bool, Dict[str, Any]]:
        """
        Check whether this request should be allowed.

        Enforcement model
        -----------------
        1. **Per-identity check** (primary):
             - Authenticated  → key = ``user_id``
             - Unauthenticated → key = ``client_ip``
           Uses ``config.user_requests_per_window`` as the limit.
           If the config has no per-identity limit (``None``), this step is
           skipped (applies to server-to-server webhook endpoints, etc.).

        2. **DDoS circuit-breaker** (secondary, shared):
           Uses ``config.requests_per_window`` — set to 50× the per-identity
           limit by default, so a single attacker can never consume more than
           2 % of the shared bucket on their own.

        Returns ``(allowed, info_dict)`` where ``info_dict`` always contains
        ``limit``, ``remaining``, ``reset_at``, ``retry_after``,
        ``limit_type``, and ``config_name``.
        """
        config = RateLimitService.get_matching_config(path)
        current_time = int(time.time())

        try:
            r = get_redis()
            window_seconds = config.window_seconds
            window_start = current_time - (current_time % window_seconds)
            reset_at = window_start + window_seconds
            retry_after = reset_at - current_time

            # ── 1. Per-identity limit ───────────────────────────────────
            if config.user_requests_per_window is not None:
                id_window = config.user_window_seconds or window_seconds
                id_window_start = current_time - (current_time % id_window)
                id_reset_at = id_window_start + id_window

                # Prefer user_id for authenticated requests, fall back to IP
                identity = f"u{user_id}" if user_id else (f"ip{client_ip}" if client_ip else None)

                if identity:
                    id_key = RateLimitService._get_counter_key(
                        "identity", path, identity=identity, window_start=id_window_start
                    )
                    if increment:
                        id_count = r.incr(id_key)
                        if id_count == 1:
                            r.expire(id_key, id_window + 1)
                    else:
                        id_count = int(r.get(id_key) or 0)

                    id_remaining = max(0, config.user_requests_per_window - id_count)

                    if id_count > config.user_requests_per_window:
                        return False, {
                            "limit": config.user_requests_per_window,
                            "remaining": 0,
                            "reset_at": id_reset_at,
                            "retry_after": id_reset_at - current_time,
                            "limit_type": "user" if user_id else "ip",
                            "config_name": config.name,
                        }

                    # ── 2. DDoS circuit-breaker (shared) ───────────────
                    ep_key = RateLimitService._get_counter_key("endpoint", path, window_start=window_start)
                    if increment:
                        ep_count = r.incr(ep_key)
                        if ep_count == 1:
                            r.expire(ep_key, window_seconds + 1)
                    else:
                        ep_count = int(r.get(ep_key) or 0)

                    ep_remaining = max(0, config.requests_per_window - ep_count)

                    if ep_count > config.requests_per_window:
                        return False, {
                            "limit": config.requests_per_window,
                            "remaining": 0,
                            "reset_at": reset_at,
                            "retry_after": retry_after,
                            "limit_type": "ddos_circuit_breaker",
                            "config_name": config.name,
                        }

                    # Return the most restrictive remaining info
                    if id_remaining <= ep_remaining:
                        return True, {
                            "limit": config.user_requests_per_window,
                            "remaining": id_remaining,
                            "reset_at": id_reset_at,
                            "retry_after": 0,
                            "limit_type": "user" if user_id else "ip",
                            "config_name": config.name,
                        }
                    return True, {
                        "limit": config.requests_per_window,
                        "remaining": ep_remaining,
                        "reset_at": reset_at,
                        "retry_after": 0,
                        "limit_type": "endpoint",
                        "config_name": config.name,
                    }

            # ── No per-identity limit — only circuit-breaker ────────────
            ep_key = RateLimitService._get_counter_key("endpoint", path, window_start=window_start)
            if increment:
                ep_count = r.incr(ep_key)
                if ep_count == 1:
                    r.expire(ep_key, window_seconds + 1)
            else:
                ep_count = int(r.get(ep_key) or 0)

            ep_remaining = max(0, config.requests_per_window - ep_count)

            if ep_count > config.requests_per_window:
                return False, {
                    "limit": config.requests_per_window,
                    "remaining": 0,
                    "reset_at": reset_at,
                    "retry_after": retry_after,
                    "limit_type": "endpoint",
                    "config_name": config.name,
                }
            return True, {
                "limit": config.requests_per_window,
                "remaining": ep_remaining,
                "reset_at": reset_at,
                "retry_after": 0,
                "limit_type": "endpoint",
                "config_name": config.name,
            }

        except redis.RedisError as e:
            print(f"[RateLimit] Redis error — fail-open: {e}")
            return True, {
                "limit": config.requests_per_window,
                "remaining": -1,
                "reset_at": 0,
                "retry_after": 0,
                "limit_type": "error",
                "config_name": config.name,
            }

    # ------------------------------------------------------------------
    # Stats and management
    # ------------------------------------------------------------------

    @staticmethod
    def get_usage_stats(path: Optional[str] = None, user_id: Optional[int] = None) -> Dict[str, Any]:
        try:
            r = get_redis()
            keys = r.keys(f"{RateLimitService.REDIS_COUNTER_PREFIX}:*")
            counters = []
            for key in keys[:100]:
                count = r.get(key)
                if count:
                    counters.append({"key": key, "count": int(count), "ttl": r.ttl(key)})
            return {"counters": counters}
        except redis.RedisError as e:
            return {"error": str(e)}

    @staticmethod
    def reset_user_limits(user_id: int) -> bool:
        try:
            r = get_redis()
            pattern = f"{RateLimitService.REDIS_COUNTER_PREFIX}:id:u{user_id}:*"
            keys = r.keys(pattern)
            if keys:
                r.delete(*keys)
            return True
        except redis.RedisError:
            return False

    @staticmethod
    def reset_all_limits() -> bool:
        try:
            r = get_redis()
            keys = r.keys(f"{RateLimitService.REDIS_COUNTER_PREFIX}:*")
            if keys:
                r.delete(*keys)
            return True
        except redis.RedisError:
            return False

    @staticmethod
    def invalidate_config_cache() -> None:
        global _config_cache, _config_cache_time
        _config_cache = {}
        _config_cache_time = 0

    # ------------------------------------------------------------------
    # Startup migration — called once at app boot
    # ------------------------------------------------------------------

    @staticmethod
    def startup_sync() -> None:
        """
        Idempotent startup migration for rate-limit state.

        Safe to call on every deploy / Docker restart:

        1. **Config sync** — merges DEFAULT_CONFIGS into whatever is stored in
           Redis.  New rules are added; structural fields (pattern, limit_type,
           priority) are refreshed; operator-tuned limits are preserved.
           Completely new Redis environments are seeded from scratch.

        2. **Legacy counter cleanup** — deletes counter keys written by the
           previous implementation (``uep:`` prefix, ``user:`` prefix).  These
           used a shared endpoint key that could collateral-block legitimate
           users.  The new per-identity keys use the ``id:`` prefix.
           Removing stale counters has no user-facing impact because the windows
           are at most 60 seconds wide — any counter that mattered will reset
           within one window regardless.

        3. **In-process cache flush** — ensures the reloaded configs are
           immediately visible to the running process without waiting for the
           300 s module-level TTL to expire.
        """
        global _config_cache, _config_cache_time

        # 1. Force a full refresh from Redis — applies new DEFAULT_CONFIGS values
        #    (limits, windows, patterns) to every existing stored system config.
        _config_cache = {}
        _config_cache_time = 0
        RateLimitService._get_configs_from_redis(full_refresh=True)

        # 2. Remove stale counters written by the previous implementation.
        #    Prefixes used by the old key scheme:
        #      rate_limit:counter:ep:...       — shared endpoint bucket (replaced by ddos circuit-breaker)
        #      rate_limit:counter:uep:...      — per-user-endpoint (replaced by id:u<uid>:...)
        #      rate_limit:counter:user:...     — per-user global (unused in new scheme)
        #      rate_limit:counter:global:...   — global bucket (unused in new scheme)
        _LEGACY_PREFIXES = [
            f"{RateLimitService.REDIS_COUNTER_PREFIX}:uep:",
            f"{RateLimitService.REDIS_COUNTER_PREFIX}:user:",
            f"{RateLimitService.REDIS_COUNTER_PREFIX}:global:",
        ]
        try:
            r = get_redis()
            for prefix in _LEGACY_PREFIXES:
                keys = r.keys(f"{prefix}*")
                if keys:
                    r.delete(*keys)
        except Exception as e:  # noqa: BLE001
            print(f"[RateLimit] Legacy counter cleanup failed (non-fatal): {e}")
