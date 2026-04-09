"""
security.py — Secure key detection, storage, and validation.
Handles encryption of user-provided API keys and environment injection.
"""

import os
import re
import base64
import logging
from typing import List, Dict, Tuple, Optional
from cryptography.fernet import Fernet

logger = logging.getLogger(__name__)


class SecureKeyVault:
    """
    Manages API key detection, encrypted in-memory storage,
    and safe injection into os.environ for sandbox forwarding.
    """

    # Canonical registry: keyword triggers → expected env var names
    KEY_REGISTRY: Dict[str, List[str]] = {
        "telegram": ["TELEGRAM_BOT_TOKEN"],
        "weather": ["OPENWEATHER_API_KEY"],
        "openweather": ["OPENWEATHER_API_KEY"],
        "github": ["GITHUB_TOKEN"],
        "openai": ["OPENAI_API_KEY"],
        "stripe": ["STRIPE_SECRET_KEY"],
        "twilio": ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN"],
        "slack": ["SLACK_BOT_TOKEN"],
        "discord": ["DISCORD_BOT_TOKEN"],
        "firebase": ["FIREBASE_API_KEY"],
        "aws": ["AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"],
        "sendgrid": ["SENDGRID_API_KEY"],
    }

    # Keys that must NEVER be forwarded to sandboxes
    PROTECTED_KEYS = frozenset({"GOOGLE_API_KEY", "E2B_API_KEY"})

    def __init__(self):
        self._fernet_key = Fernet.generate_key()
        self._fernet = Fernet(self._fernet_key)
        self._encrypted_store: Dict[str, bytes] = {}

    # ─── Public API ──────────────────────────────────────────────

    def detect_required_keys(self, user_request: str, llm_suggestion: str) -> List[str]:
        """
        Merge LLM-suggested keys with heuristic keyword detection.
        Returns a deduplicated list of required env var names.
        """
        keys: set = set()

        # 1) Parse LLM output for standard env-var shaped names
        llm_keys = re.findall(
            r'\b[A-Z][A-Z0-9_]*(?:_KEY|_TOKEN|_SECRET|_SID)\b',
            llm_suggestion.upper(),
        )
        keys.update(llm_keys)

        # 2) Heuristic keyword scan
        lower_req = user_request.lower()
        for keyword, env_vars in self.KEY_REGISTRY.items():
            if keyword in lower_req:
                keys.update(env_vars)

        return sorted(keys)

    def find_missing_keys(self, required: List[str]) -> List[str]:
        """Return keys that are neither in os.environ nor in the vault."""
        missing = []
        for k in required:
            if not os.environ.get(k) and k not in self._encrypted_store:
                missing.append(k)
        return missing

    def store_key(self, name: str, value: str) -> None:
        """Encrypt and store a single key, then inject into os.environ."""
        clean_value = value.strip()
        if not clean_value:
            raise ValueError(f"Empty value for key '{name}'")
        encrypted = self._fernet.encrypt(clean_value.encode("utf-8"))
        self._encrypted_store[name] = encrypted
        os.environ[name] = clean_value
        logger.info("🔐 Key '%s' securely stored and injected.", name)

    def store_keys_from_text(self, text: str) -> List[str]:
        """
        Parse freeform text for KEY=VALUE pairs.
        Returns list of successfully stored key names.
        """
        pairs: List[Tuple[str, str]] = re.findall(
            r'([A-Za-z][A-Za-z0-9_]*(?:_KEY|_TOKEN|_SECRET|_SID))\s*[=:]\s*([^\s,]+)',
            text,
        )
        stored = []
        for name, value in pairs:
            canonical = name.upper()
            self.store_key(canonical, value)
            stored.append(canonical)
        return stored

    def get_sandbox_env(self) -> Dict[str, str]:
        """
        Build a safe env dict for E2B sandbox.
        Excludes PROTECTED_KEYS; sanitizes backslashes for Linux.
        """
        safe: Dict[str, str] = {}
        for key in self._encrypted_store:
            if key in self.PROTECTED_KEYS:
                continue
            raw = os.environ.get(key, "")
            safe[key] = raw.replace("\\", "/")

        # Also include any pre-existing env vars that match known patterns
        for key, value in os.environ.items():
            if key in self.PROTECTED_KEYS:
                continue
            if re.match(r'^[A-Z][A-Z0-9_]*(?:_KEY|_TOKEN|_SECRET|_SID)$', key):
                if key not in safe:
                    safe[key] = str(value).replace("\\", "/")
        return safe

    def decrypt_key(self, name: str) -> Optional[str]:
        """Retrieve and decrypt a stored key."""
        encrypted = self._encrypted_store.get(name)
        if encrypted is None:
            return None
        return self._fernet.decrypt(encrypted).decode("utf-8")