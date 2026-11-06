from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re


@dataclass(frozen=True)
class Principal:
    tenant_id: str
    actor_id: str
    role: str = 'operator'


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default="sqlite:///./arm-local.db", repr=False)
    domain_path: Path = Path(__file__).resolve().parents[2] / "config/domains/business_email.yaml"
    processor: str = "rule_based"
    credentials: dict[str, Principal] = field(default_factory=dict, repr=False)
    job_max_attempts: int = 3
    job_lease_seconds: int = 60
    job_timeout_seconds: int = 180
    job_retry_seconds: int = 5

    def __post_init__(self):
        limits = ((self.job_max_attempts, 1, 10), (self.job_lease_seconds, 1, 300),
                  (self.job_timeout_seconds, 1, 3600), (self.job_retry_seconds, 1, 300))
        if any(type(value) is not int or not low <= value <= high for value, low, high in limits):
            raise ValueError("Invalid worker limits")
        if self.job_lease_seconds > self.job_timeout_seconds:
            raise ValueError("Lease must not exceed attempt timeout")

    @classmethod
    def from_env(cls):
        try:
            entries = json.loads(os.environ.get("ARM_CREDENTIALS_JSON", "[]"))
            credentials = {}
            if not isinstance(entries, list):
                raise ValueError
            for entry in entries:
                token = entry["token"]
                if not isinstance(token, str) or not 32 <= len(token) <= 256 or not token.isascii():
                    raise ValueError
                identity = Principal(entry["tenant_id"], entry["actor_id"])
                if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value)
                           for value in (identity.tenant_id, identity.actor_id)):
                    raise ValueError
                digest = sha256(token.encode()).hexdigest()
                if digest in credentials:
                    raise ValueError
                credentials[digest] = identity
        except (ValueError, KeyError, TypeError):
            raise ValueError("Invalid ARM_CREDENTIALS_JSON; values are intentionally omitted") from None
        mode = os.environ.get("ARM_PROCESSOR", "rule_based")
        if mode not in {"rule_based", "openai"}:
            raise ValueError("ARM_PROCESSOR must be rule_based or openai")
        try:
            limits = {name: int(os.environ.get(env, str(default))) for name, env, default in (
                ("job_max_attempts", "ARM_JOB_MAX_ATTEMPTS", 3),
                ("job_lease_seconds", "ARM_JOB_LEASE_SECONDS", 60),
                ("job_timeout_seconds", "ARM_JOB_TIMEOUT_SECONDS", 180),
                ("job_retry_seconds", "ARM_JOB_RETRY_SECONDS", 5),
            )}
        except ValueError:
            raise ValueError("Invalid worker limits") from None
        return cls(
            database_url=os.environ.get("ARM_DATABASE_URL", "sqlite:///./arm-local.db"),
            domain_path=Path(os.environ.get("ARM_DOMAIN_PATH", str(cls.domain_path))).resolve(),
            processor=mode,
            credentials=credentials,
            **limits,
        )
