"""Central, validated configuration for the LMS.

All environment access happens here so that the rest of the code never reads
process state directly. Settings are cached lazily; ``reset_settings`` exists so
tests and embedding applications can reconfigure without reloading modules.
"""

from __future__ import annotations

import ipaddress
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from .permissions import ROLE_PERMISSIONS

VERSION = "0.9.0"
PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent
STATIC_DIR = PACKAGE_ROOT / "static"

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


def _env(env: dict, name: str, default: str = "") -> str:
    value = env.get(name)
    return default if value is None else str(value).strip()


def _bool(env: dict, name: str, default: bool = False) -> bool:
    raw = _env(env, name, "").lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return default if raw == "" else False
    raise ValueError(f"{name} must be a boolean (true/false), got {raw!r}")


def _int(env: dict, name: str, default: int, minimum: int | None = None,
         maximum: int | None = None) -> int:
    raw = _env(env, name, "")
    if raw == "":
        value = default
    else:
        try:
            value = int(raw)
        except ValueError as exc:
            raise ValueError(f"{name} must be an integer, got {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{name} must be <= {maximum}, got {value}")
    return value


def _csv(env: dict, name: str, default: str = "") -> tuple[str, ...]:
    return tuple(
        item.strip() for item in _env(env, name, default).split(",") if item.strip()
    )


def _role_map(env: dict, name: str) -> dict[str, str]:
    """Parse ``group=role,group=role`` without accepting unknown role names."""
    result: dict[str, str] = {}
    raw = _env(env, name, "")
    if not raw:
        return result
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"{name} entries must use group=role, got {item!r}")
        group, role = (piece.strip() for piece in item.split("=", 1))
        if not group or role not in ROLE_PERMISSIONS:
            raise ValueError(f"{name} maps groups to known roles, got {item!r}")
        result[group] = role
    return result


@dataclass(frozen=True)
class Settings:
    version: str = VERSION
    host: str = "127.0.0.1"
    port: int = 8080
    data_dir: Path = field(default_factory=lambda: Path.home() / ".corporate-lms")
    db_path: Path = field(default_factory=lambda: Path.home() / ".corporate-lms" / "lms.db")
    media_dir: Path = field(default_factory=lambda: Path.home() / ".corporate-lms" / "media")
    demo_mode: bool = False
    allow_remote_demo: bool = False
    session_secret: str = ""
    session_ttl_seconds: int = 3600
    max_body_bytes: int = 5_000_000
    max_upload_bytes: int = 200_000_000
    rate_limit_per_minute: int = 240
    log_level: str = "INFO"
    seed_on_start: bool = True
    static_dir: Path = STATIC_DIR
    auth_mode: str = "demo"
    proxy_secret: str = ""
    proxy_header: str = "X-LMS-Identity"
    proxy_trusted_proxies: tuple[str, ...] = ("127.0.0.1/32", "::1/128")
    proxy_role_groups: dict[str, str] = field(default_factory=dict)
    proxy_default_role: str = "learner"
    proxy_clock_skew_seconds: int = 300
    proxy_nonce_ttl_seconds: int = 300
    media_signing_secret: str = ""
    smtp_host: str = ""
    smtp_port: int = 25
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = False
    smtp_timeout_seconds: int = 10
    smtp_max_attempts: int = 3

    @property
    def is_loopback(self) -> bool:
        return self.host in ("127.0.0.1", "localhost", "::1")

    @property
    def smtp_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def media_key(self) -> str:
        """Dedicated media-signing key (v0.7.0), falling back to the session
        secret for single-secret deployments. Rotating media links then does
        not invalidate sessions, and vice versa."""
        return self.media_signing_secret or self.session_secret

    def validate_binding(self) -> None:
        if self.demo_mode and not self.is_loopback and not self.allow_remote_demo:
            raise ValueError(
                "Demo mode may bind only to loopback unless "
                "LMS_ALLOW_REMOTE_DEMO=true is explicitly set"
            )
        if self.auth_mode in ("proxy", "hybrid") and not self.proxy_secret:
            raise ValueError(
                "Proxy authentication requires LMS_PROXY_SECRET; no client-supplied "
                "role is ever trusted"
            )



def _proxy_secret(env: dict) -> str:
    value = _env(env, "LMS_PROXY_SECRET", "")
    if value and len(value) < 32:
        raise ValueError("LMS_PROXY_SECRET must be at least 32 characters")
    return value


def _media_secret(env: dict) -> str:
    value = _env(env, "LMS_MEDIA_SIGNING_SECRET", "")
    if value and len(value) < 32:
        raise ValueError("LMS_MEDIA_SIGNING_SECRET must be at least 32 characters")
    return value


def load_settings(env: dict | None = None) -> Settings:
    env = dict(os.environ if env is None else env)
    data_dir = Path(_env(env, "LMS_DATA_DIR", str(Path.home() / ".corporate-lms"))).expanduser()
    db_path = Path(_env(env, "LMS_DB_PATH", str(data_dir / "lms.db"))).expanduser()
    media_dir = Path(_env(env, "LMS_MEDIA_DIR", str(data_dir / "media"))).expanduser()
    demo_mode = _bool(env, "LMS_DEMO_MODE", False)
    allow_remote = _bool(env, "LMS_ALLOW_REMOTE_DEMO", False)
    secret = _env(env, "LMS_SESSION_SECRET", "")
    if not secret:
        # Ephemeral secret: fine for demos and single-process deployments. A
        # multi-process deployment must set LMS_SESSION_SECRET explicitly.
        secret = secrets.token_hex(32)
    elif len(secret) < 32:
        # Audit fix (v0.6.0): a captured token is an offline oracle for a short
        # HMAC secret; refuse to run with a brute-forceable one.
        raise ValueError("LMS_SESSION_SECRET must be at least 32 characters")
    ttl = _int(env, "LMS_SESSION_TTL_SECONDS", 3600, minimum=60, maximum=86400)
    log_level = _env(env, "LMS_LOG_LEVEL", "INFO").upper()
    if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ValueError(f"LMS_LOG_LEVEL must be a standard level, got {log_level!r}")
    auth_mode = _env(env, "LMS_AUTH_MODE", "demo").strip().lower()
    if auth_mode not in {"demo", "proxy", "hybrid"}:
        raise ValueError(f"LMS_AUTH_MODE must be demo, proxy or hybrid, got {auth_mode!r}")
    proxy_default_role = _env(env, "LMS_PROXY_DEFAULT_ROLE", "learner")
    if proxy_default_role not in ROLE_PERMISSIONS:
        raise ValueError(f"LMS_PROXY_DEFAULT_ROLE must be a known role, got {proxy_default_role!r}")
    # Fail fast on a mistyped proxy network instead of silently ignoring it at
    # request time (audit fix, v0.6.0).
    for network in _csv(env, "LMS_TRUSTED_PROXIES", "127.0.0.1/32,::1/128"):
        try:
            ipaddress.ip_network(network, strict=False)
        except ValueError as exc:
            raise ValueError(
                f"LMS_TRUSTED_PROXIES entry {network!r} is not a valid CIDR"
            ) from exc
    settings = Settings(
        host=_env(env, "LMS_HOST", "127.0.0.1"),
        port=_int(env, "LMS_PORT", 8080, minimum=1, maximum=65535),
        data_dir=data_dir,
        db_path=db_path,
        media_dir=media_dir,
        demo_mode=demo_mode,
        allow_remote_demo=allow_remote,
        session_secret=secret,
        session_ttl_seconds=ttl,
        max_body_bytes=_int(env, "LMS_MAX_BODY_BYTES", 5_000_000, minimum=1024),
        max_upload_bytes=_int(env, "LMS_MAX_UPLOAD_BYTES", 200_000_000, minimum=1024),
        rate_limit_per_minute=_int(env, "LMS_RATE_LIMIT_PER_MINUTE", 240, minimum=0),
        log_level=log_level,
        seed_on_start=_bool(env, "LMS_SEED_ON_START", True),
        static_dir=STATIC_DIR,
        auth_mode=auth_mode,
        proxy_secret=_proxy_secret(env),
        proxy_header=_env(env, "LMS_PROXY_IDENTITY_HEADER", "X-LMS-Identity"),
        proxy_trusted_proxies=_csv(
            env, "LMS_TRUSTED_PROXIES", "127.0.0.1/32,::1/128"
        ),
        proxy_role_groups=_role_map(env, "LMS_PROXY_ROLE_GROUPS"),
        proxy_default_role=proxy_default_role,
        proxy_clock_skew_seconds=_int(
            env, "LMS_PROXY_CLOCK_SKEW_SECONDS", 300, minimum=0, maximum=3600
        ),
        proxy_nonce_ttl_seconds=_int(
            env, "LMS_PROXY_NONCE_TTL_SECONDS", 300, minimum=30, maximum=86400
        ),
        media_signing_secret=_media_secret(env),
        smtp_host=_env(env, "LMS_SMTP_HOST", ""),
        smtp_port=_int(env, "LMS_SMTP_PORT", 25, minimum=1, maximum=65535),
        smtp_username=_env(env, "LMS_SMTP_USERNAME", ""),
        smtp_password=_env(env, "LMS_SMTP_PASSWORD", ""),
        smtp_from=_env(env, "LMS_SMTP_FROM", ""),
        smtp_starttls=_bool(env, "LMS_SMTP_STARTTLS", False),
        smtp_timeout_seconds=_int(
            env, "LMS_SMTP_TIMEOUT_SECONDS", 10, minimum=1, maximum=120
        ),
        smtp_max_attempts=_int(
            env, "LMS_SMTP_MAX_ATTEMPTS", 3, minimum=1, maximum=10
        ),
    )
    settings.validate_binding()
    return settings


_cached: Settings | None = None


def get_settings() -> Settings:
    global _cached
    if _cached is None:
        _cached = load_settings()
    return _cached


def reset_settings() -> None:
    """Drop the cached settings so the next call re-reads the environment."""
    global _cached
    _cached = None
