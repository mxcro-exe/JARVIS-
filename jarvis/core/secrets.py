"""Credential storage backed by Windows Credential Manager (keyring)."""
from __future__ import annotations

import logging

logger = logging.getLogger("jarvis.core.secrets")

SERVICE_NAME = "JARVIS-Desktop-AI"


class SecretsVault:
    """Stores credentials and sensitive tokens securely (never plain text on disk)."""

    def __init__(self, service: str = SERVICE_NAME) -> None:
        self.service = service
        self._memory_fallback: dict[str, str] = {}

    @staticmethod
    def available() -> bool:
        try:
            import keyring  # noqa: F401
            return True
        except ImportError:
            return False

    def set_secret(self, key: str, value: str) -> bool:
        try:
            import keyring

            keyring.set_password(self.service, key, value)
            return True
        except Exception as exc:
            logger.warning("Keyring store failed for '%s' (%s); using session memory only", key, exc)
            self._memory_fallback[key] = value
            return False

    def get_secret(self, key: str) -> str | None:
        try:
            import keyring

            val = keyring.get_password(self.service, key)
            if val is not None:
                return val
        except Exception as exc:
            logger.debug("Keyring read skipped for '%s': %s", key, exc)
        return self._memory_fallback.get(key)

    def delete_secret(self, key: str) -> bool:
        removed = key in self._memory_fallback
        self._memory_fallback.pop(key, None)
        try:
            import keyring

            keyring.delete_password(self.service, key)
            return True
        except Exception:
            return removed
