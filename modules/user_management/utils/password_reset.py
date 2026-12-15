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
    - Single use is enforced atomically in SQL: consuming a token is one
      ``UPDATE ... WHERE token_hash=? AND used_at IS NULL AND expires_at > ?``
      whose rowcount says whether *this* call actually claimed the token
      (1 = claimed, 0 = already consumed / expired / unknown). This replaces
      the old SELECT-then-UPDATE flow, which had a race window where two
      concurrent requests could both read ``used_at IS NULL`` and both pass.
    - Every timestamp written by this module goes through :func:`now_str`,
      normalising to ``'YYYY-MM-DD HH:MM:SS'`` (local time). With a single
      format on both sides, the SQL string comparison in the atomic UPDATE
      is reliable — the old "expiry is checked in Python" caveat no longer
      applies.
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
    # Normalise via now_str() so expires_at shares the exact 'YYYY-MM-DD
    # HH:MM:SS' format the atomic consume compares against.
    expires_at = (datetime.now() + timedelta(minutes=max(1, int(ttl_minutes)))
                  ).isoformat(sep=' ', timespec='seconds')
    db.execute(
        "INSERT INTO um_password_reset_token "
        "(user_id, token_hash, kind, expires_at, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (int(user_id), _token_hash(token), kind, expires_at, now_str()),
    )
    return token


def _token_valid(row: dict) -> bool:
    """Shared validity check for a token row: unused and not expired.

    ``expires_at`` is compared against the current time as a string because
    every timestamp written by this module is normalised to
    ``'YYYY-MM-DD HH:MM:SS'`` via :func:`now_str`, making SQL/Python string
    comparison reliable for this fixed-width format.
    """
    if not row or row.get('used_at'):
        return False
    expires_at = row.get('expires_at')
    if not expires_at:
        return False
    return str(expires_at) > now_str()


def peek_reset_token(db: DBManager, token: str) -> dict | None:
    """Validate a token *without* consuming it (read-only).

    Returns ``{'user_id': ..., 'kind': ...}`` when the token is known,
    unused and unexpired, otherwise ``None``.

    Used by the reset-password route to learn which account a token belongs
    to *before* validating the new password, so a rejected (weak) password
    does not burn a still-valid token. The subsequent consume is atomic, so
    the peek-then-consume sequence stays race-free.
    """
    if not token or len(token) > 256:
        return None
    try:
        # used_at/expires_at must be selected too: _token_valid() checks them.
        row = db.query_one(
            "SELECT user_id, kind, used_at, expires_at "
            "FROM um_password_reset_token WHERE token_hash = ?",
            (_token_hash(token),),
        )
    except Exception:  # degraded mode: token table missing
        logger.debug('peek_reset_token query failed', exc_info=True)
        return None
    if not _token_valid(row):
        return None
    return {'user_id': int(row['user_id']), 'kind': row.get('kind')}


def consume_reset_token(db: DBManager, token: str) -> bool:
    """Atomically validate and claim a token (single-use enforced in SQL).

    One atomic statement does both the check and the mark::

        UPDATE um_password_reset_token
           SET used_at = :now
         WHERE token_hash = :hash AND used_at IS NULL AND expires_at > :now

    rowcount == 1 means *this* call claimed the token; rowcount == 0 means
    it was already consumed, expired or unknown. There is no SELECT-then-
    UPDATE window for a concurrent request to slip through (P1 fix).

    Expired tokens are no longer force-marked as used (the old code did
    that as a side effect); the atomic guard rejects them anyway and
    :func:`cleanup_expired_tokens` purges them later.
    """
    if not token or len(token) > 256:
        return False
    now = now_str()
    try:
        affected = db.execute_dml(
            "UPDATE um_password_reset_token SET used_at = ? "
            "WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?",
            (now, _token_hash(token), now),
        )
    except Exception:  # degraded mode: token table missing
        logger.debug('consume_reset_token failed', exc_info=True)
        return False
    return affected == 1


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