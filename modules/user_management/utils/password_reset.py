# SPDX-License-Identifier: Apache-2.0
# Copyright 2025-2026 fiyo (Jack Ge) <sdfiyon@gmail.com>
# Author: fiyo (Jack Ge) - https://github.com/fiyo/DBCheck
"""Password reset token helpers.

Tokens are random, single-use and time-limited (default TTL 30 minutes).
Only the SHA-256 hash of a token is stored in the database, so a leaked
RBAC database cannot be used to forge valid reset links.

Security properties:
    - ``secrets.token_urlsafe`` (CSPRNG) for the plaintext token.
    - Stored as SHA-256 hex digest; lookups compare hashes only.
    - Consuming a token marks ``used_at`` (single use, enforced in SQL).
    - Expiry is checked in Python because SQLite string comparison across
      mixed datetime formats is unreliable.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import datetime, timedelta

from modules.user_management.models.db_manager import DBManager
from modules.user_management.security_schema import now_str

logger = logging.getLogger(__name__)

DEFAULT_TTL_MINUTES = 30

# kinds
KIND_ADMIN_RESET = 'admin'    # administrator-initiated reset
KIND_SELF_REQUEST = 'self'    # user-initiated "forgot password" (email)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


def create_reset_token(db: DBManager, user_id: int, kind: str = KIND_ADMIN_RESET,
                       ttl_minutes: int = DEFAULT_TTL_MINUTES) -> str:
    """Create a fresh reset token for ``user_id`` and return the plaintext token.

    Any previous unused tokens for this user are invalidated first, so there
    is at most one active token per user at any time.
    """
    db.execute(
        "UPDATE um_password_reset_token SET used_at = ? "
        "WHERE user_id = ? AND used_at IS NULL",
        (now_str(), user_id),
    )
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now() + timedelta(minutes=max(1, int(ttl_minutes)))
                  ).isoformat(sep=' ', timespec='seconds')
    db.execute(
        "INSERT INTO um_password_reset_token "
        "(user_id, token_hash, kind, expires_at, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (int(user_id), _token_hash(token), kind, expires_at, now_str()),
    )
    return token


def consume_reset_token(db: DBManager, token: str) -> dict | None:
    """Validate and consume a token.

    Returns ``{'user_id': ..., 'kind': ...}`` on success (token marked used),
    or ``None`` when the token is unknown, already used or expired.
    """
    if not token or len(token) > 256:
        return None
    row = db.query_one(
        "SELECT id, user_id, kind, expires_at, used_at "
        "FROM um_password_reset_token WHERE token_hash = ?",
        (_token_hash(token),),
    )
    if not row:
        return None
    if row.get('used_at'):
        return None
    expires_at = row.get('expires_at')
    try:
        expires_dt = datetime.fromisoformat(expires_at)
    except (TypeError, ValueError):
        expires_dt = None
    if expires_dt is None or expires_dt <= datetime.now():
        # expired - mark used so it cannot be retried
        db.execute(
            "UPDATE um_password_reset_token SET used_at = ? WHERE id = ?",
            (now_str(), row['id']),
        )
        return None
    db.execute(
        "UPDATE um_password_reset_token SET used_at = ? WHERE id = ?",
        (now_str(), row['id']),
    )
    return {'user_id': int(row['user_id']), 'kind': row.get('kind')}


def cleanup_expired_tokens(db: DBManager) -> bool:
    """Remove tokens that were used or expired more than 24h ago. Best effort."""
    try:
        cutoff = (datetime.now() - timedelta(hours=24)
                  ).isoformat(sep=' ', timespec='seconds')
        db.execute(
            "DELETE FROM um_password_reset_token "
            "WHERE (used_at IS NOT NULL AND used_at < ?) "
            "OR (used_at IS NULL AND expires_at < ?)",
            (cutoff, cutoff),
        )
        return True
    except Exception:  # pragma: no cover - cleanup must never break login
        logger.debug('cleanup_expired_tokens failed', exc_info=True)
        return False