"""Login for the shared (network) mode of `serve` (section 21.6): salted scrypt password hashes, in-memory sessions,
a failed-login limiter and an optional IP allow-list. Standard library only; nothing here contacts another host.
"""

import hashlib
import hmac
import ipaddress
import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from alert_analysis.errors import ToolError
from alert_analysis.store import Store

SESSION_SECONDS = 12 * 3600
COOKIE = "aa_session"
MIN_PASSWORD = 10
MAX_FAILURES = 5
LOCK_SECONDS = 300
USER_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,31}$")
_N, _R, _P = 2**14, 8, 1
Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def hash_password(password: str) -> str:
    """scrypt$n$r$p$salt$hash, with a fresh random salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str | None) -> bool:
    """Constant-time check. An unknown user (stored is None) still costs one hash so timing does not reveal who exists."""
    if stored is None:
        hashlib.scrypt(password.encode(), salt=b"\0" * 16, n=_N, r=_R, p=_P)
        return False
    try:
        _, n, r, p, salt, digest = stored.split("$")
        candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate, bytes.fromhex(digest))


def check_new_credentials(user: str, password: str) -> None:
    """Refuse weak user names and passwords when an account is created."""
    if not USER_PATTERN.match(user):
        raise ToolError("a user name of 3-32 characters: lowercase letters, digits, '.', '_' or '-'", "an invalid name",
                        "for example --user asha.k")
    if len(password) < MIN_PASSWORD:
        raise ToolError(f"a password of at least {MIN_PASSWORD} characters", f"{len(password)} characters", "choose a longer password")


def parse_allow(values: list[str] | None) -> list[Network]:
    """Turn IPs and CIDR ranges (10.20.30.0/24, 10.20.30.7) into networks."""
    networks = []
    for value in values or []:
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            raise ToolError("an IP address or CIDR range in --allow", f"'{value}'", "for example --allow 10.20.30.0/24") from None
    return networks


@dataclass
class Auth:
    """Everything the API needs to require a login: users, sessions, the failure limiter and the allow-list."""

    store: Store
    allow: list[Network] = field(default_factory=list)
    secure_cookie: bool = False  # True when served over HTTPS
    _sessions: dict[str, tuple[str, float]] = field(default_factory=dict)
    _failures: dict[str, list[float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def ip_allowed(self, ip: str | None) -> bool:
        """Loopback always passes; otherwise the IP must be inside an allowed network (or no list was given)."""
        try:
            address = ipaddress.ip_address(ip or "")
        except ValueError:
            return False
        return address.is_loopback or not self.allow or any(address in net for net in self.allow)

    def locked(self, key: str, now: float | None = None) -> bool:
        """True when this key has failed MAX_FAILURES times within the lock window."""
        now = now if now is not None else time.monotonic()
        with self._lock:
            recent = [t for t in self._failures.get(key, []) if now - t < LOCK_SECONDS]
            self._failures[key] = recent
            return len(recent) >= MAX_FAILURES

    def login(self, user: str, password: str, ip: str, now: float | None = None) -> str | None:
        """A new session token, or None for a wrong user or password. Failures count against both the IP and the user name."""
        now = now if now is not None else time.monotonic()
        keys = (f"ip:{ip}", f"user:{user.lower()}")
        if any(self.locked(k, now) for k in keys):
            raise PermissionError("too many failed logins; wait a few minutes")
        if not verify_password(password, self.store.user_hash(user.lower())):
            with self._lock:
                for key in keys:
                    self._failures.setdefault(key, []).append(now)
            return None
        with self._lock:
            for key in keys:
                self._failures.pop(key, None)
            token = secrets.token_urlsafe(32)
            self._sessions[hashlib.sha256(token.encode()).hexdigest()] = (user.lower(), now + SESSION_SECONDS)
        return token

    def user_for(self, token: str | None, now: float | None = None) -> str | None:
        """The user a session token belongs to, or None if unknown or expired (and a user removed since is logged out)."""
        if not token:
            return None
        now = now if now is not None else time.monotonic()
        key = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            found = self._sessions.get(key)
            if found is None:
                return None
            if found[1] < now or self.store.user_hash(found[0]) is None:
                del self._sessions[key]
                return None
            return found[0]

    def logout(self, token: str | None) -> None:
        """Forget a session."""
        if token:
            with self._lock:
                self._sessions.pop(hashlib.sha256(token.encode()).hexdigest(), None)
