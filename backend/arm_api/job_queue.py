"""Transactional queue. All result writes require a live, current lease token."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import func, insert, or_, select, update

from .storage import audit, jobs, requests
from .profiles import profile_for


def config_digest(path):
    return sha256(path.read_bytes()).hexdigest()


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def write_audit(connection, row, actor_id, action, timestamp):
    connection.execute(insert(audit).values(
        id=str(uuid4()), request_id=row["id"], tenant_id=row["tenant_id"], actor_id=actor_id,
        action=action, request_version=row["version"], created_at=utc(timestamp).isoformat(),
    ))


class QueueConflict(Exception):
    pass


@dataclass(frozen=True)
class Claim:
    job: dict
    request: dict


class JobQueue:
    def __init__(self, engine, settings, digest, clock=None):
        self.engine, self.settings, self.digest, self.clock = engine, settings, digest, clock

    def now(self, connection):
        # Production leases use the database clock, not independent worker wall clocks.
        if self.clock:
            return utc(self.clock())
        if self.engine.dialect.name == "sqlite":
            return utc(datetime.fromisoformat(connection.scalar(select(func.strftime("%Y-%m-%d %H:%M:%f", "now")))))
        return utc(connection.scalar(select(func.clock_timestamp())))

    def locked(self, statement):
        if self.engine.dialect.name == "postgresql":
            return statement.with_for_update(skip_locked=True)
        return statement

    def request_row(self, connection, request_id, tenant_id):
        return dict(connection.execute(select(requests).where(
            requests.c.id == request_id, requests.c.tenant_id == tenant_id,
        )).mappings().one())

    def enqueue(self, connection, row, actor):
        if (row.get('source_metadata') or {}).get('intake_error'):
            raise QueueConflict('Mailbox message requires manual intake before processing')
        if row["status"] in {"queued", "processing", "retry_wait"}:
            return row
        if row["status"] not in {"received", "failed"}:
            raise QueueConflict("Request cannot be queued in its current state")
        timestamp = self.now(connection)
        changed = connection.execute(update(requests).where(
            requests.c.id == row["id"], requests.c.tenant_id == actor.tenant_id,
            requests.c.version == row["version"], requests.c.status == row["status"],
        ).values(status="queued", version=row["version"] + 1, result=None, draft=None,
                 draft_kind=None, updated_at=timestamp.isoformat()))
        if changed.rowcount != 1:
            raise QueueConflict("Request changed; reload before queuing")
        existing = connection.execute(select(jobs).where(jobs.c.request_id == row["id"])).mappings().first()
        profile=profile_for(connection,actor.tenant_id)
        values = dict(
            tenant_id=actor.tenant_id, status="queued", attempts=0,
            max_attempts=self.settings.job_max_attempts, available_at=timestamp,
            lease_token=None, lease_owner=None, lease_until=None, deadline_at=None,
            request_version=None, last_error_code=None, processor_mode=self.settings.processor,
            config_hash=profile['config_hash'] if profile else self.digest, updated_at=timestamp,
            profile_snapshot={**profile['snapshot'],'profile_version':profile['version']} if profile else None,
        )
        if existing:
            if existing["status"] not in {"dead"}:
                raise QueueConflict("Previous job is not eligible for manual retry")
            connection.execute(update(jobs).where(jobs.c.id == existing["id"]).values(
                **values, generation=existing["generation"] + 1))
        else:
            connection.execute(insert(jobs).values(
                **values, id=str(uuid4()), request_id=row["id"], generation=1, created_at=timestamp))
        row = self.request_row(connection, row["id"], actor.tenant_id)
        write_audit(connection, row, actor.actor_id, "manual_retry" if existing else "queued", timestamp)
        return row

    def claim(self, worker_id):
        with self.engine.begin() as connection:
            timestamp = self.now(connection)
            row = connection.execute(self.locked(select(jobs).where(
                jobs.c.status.in_(["queued", "retry_wait"]), jobs.c.available_at <= timestamp,
                jobs.c.attempts < jobs.c.max_attempts,
            ).order_by(jobs.c.available_at, jobs.c.created_at, jobs.c.id).limit(1))).mappings().first()
            if row is None:
                return None
            token = str(uuid4())
            claimed = connection.execute(update(jobs).where(
                jobs.c.id == row["id"], jobs.c.status == row["status"],
                jobs.c.generation == row["generation"], jobs.c.attempts == row["attempts"],
            ).values(status="running", attempts=row["attempts"] + 1, lease_token=token,
                     lease_owner=worker_id, lease_until=timestamp + timedelta(seconds=self.settings.job_lease_seconds),
                     deadline_at=timestamp + timedelta(seconds=self.settings.job_timeout_seconds), updated_at=timestamp))
            if claimed.rowcount != 1:
                return None
            request = self.request_row(connection, row["request_id"], row["tenant_id"])
            changed = connection.execute(update(requests).where(
                requests.c.id == request["id"], requests.c.tenant_id == row["tenant_id"],
                requests.c.version == request["version"], requests.c.status.in_(["queued", "retry_wait"]),
            ).values(status="processing", version=request["version"] + 1, updated_at=timestamp.isoformat()))
            if changed.rowcount != 1:
                raise QueueConflict("Queue and request states differ")
            request = self.request_row(connection, request["id"], row["tenant_id"])
            connection.execute(update(jobs).where(jobs.c.id == row["id"]).values(request_version=request["version"]))
            write_audit(connection, request, worker_id, "processing_started", timestamp)
            job = dict(connection.execute(select(jobs).where(jobs.c.id == row["id"])).mappings().one())
            return Claim(job, request)

    def active_guard(self, claim, timestamp):
        return (
            jobs.c.id == claim.job["id"], jobs.c.tenant_id == claim.job["tenant_id"],
            jobs.c.status == "running", jobs.c.lease_token == claim.job["lease_token"],
            jobs.c.generation == claim.job["generation"], jobs.c.lease_until > timestamp,
            jobs.c.deadline_at > timestamp,
        )

    def renew(self, claim):
        with self.engine.begin() as connection:
            timestamp = self.now(connection)
            lease_until = min(timestamp + timedelta(seconds=self.settings.job_lease_seconds), utc(claim.job["deadline_at"]))
            changed = connection.execute(update(jobs).where(*self.active_guard(claim, timestamp)).values(
                lease_until=lease_until, updated_at=timestamp))
            return changed.rowcount == 1

    def backoff(self, attempt):
        return min(300, self.settings.job_retry_seconds * 2 ** (attempt - 1))

    def finish(self, claim, *, result=None, draft=None, draft_kind='template', error_code=None, permanent=False):
        with self.engine.begin() as connection:
            timestamp = self.now(connection)
            statement = select(jobs).where(*self.active_guard(claim, timestamp))
            if self.engine.dialect.name == "postgresql":
                statement = statement.with_for_update()
            active = connection.execute(statement).mappings().first()
            if active is None:
                return False
            exhausted = permanent or active["attempts"] >= active["max_attempts"]
            if error_code:
                request_status = "failed" if exhausted else "retry_wait"
                job_status = "dead" if exhausted else "retry_wait"
                action = "processing_failed" if exhausted else "retry_scheduled"
                result, draft = None, None
            else:
                request_status, job_status, action = "awaiting_review", "succeeded", "processed"
            changed = connection.execute(update(requests).where(
                requests.c.id == claim.request["id"], requests.c.tenant_id == active["tenant_id"],
                requests.c.version == active["request_version"], requests.c.status == "processing",
            ).values(status=request_status, version=active["request_version"] + 1,
                     result=result, draft=draft, draft_kind=draft_kind if draft else None,
                     updated_at=timestamp.isoformat()))
            if changed.rowcount != 1:
                return False
            finished = connection.execute(update(jobs).where(*self.active_guard(claim, timestamp)).values(
                status=job_status, available_at=timestamp + timedelta(seconds=self.backoff(active["attempts"])),
                lease_token=None, lease_owner=None, lease_until=None, deadline_at=None,
                last_error_code=error_code, updated_at=timestamp))
            if finished.rowcount != 1:
                raise QueueConflict("Lease changed while committing result")
            row = self.request_row(connection, claim.request["id"], active["tenant_id"])
            write_audit(connection, row, active["lease_owner"], action, timestamp)
            return True

    def recover_expired(self):
        recovered = 0
        with self.engine.begin() as connection:
            timestamp = self.now(connection)
            expired = connection.execute(self.locked(select(jobs).where(
                jobs.c.status == "running",
                or_(jobs.c.lease_until <= timestamp, jobs.c.deadline_at <= timestamp),
            ).order_by(jobs.c.lease_until).limit(100))).mappings().all()
            for job in expired:
                dead = job["attempts"] >= job["max_attempts"]
                changed = connection.execute(update(jobs).where(
                    jobs.c.id == job["id"], jobs.c.status == "running", jobs.c.lease_token == job["lease_token"],
                    or_(jobs.c.lease_until <= timestamp, jobs.c.deadline_at <= timestamp),
                ).values(status="dead" if dead else "retry_wait", lease_token=None, lease_owner=None,
                         lease_until=None, deadline_at=None, last_error_code="lease_expired",
                         available_at=timestamp + timedelta(seconds=self.backoff(job["attempts"])), updated_at=timestamp))
                if changed.rowcount != 1:
                    continue
                changed = connection.execute(update(requests).where(
                    requests.c.id == job["request_id"], requests.c.tenant_id == job["tenant_id"],
                    requests.c.status == "processing", requests.c.version == job["request_version"],
                ).values(status="failed" if dead else "retry_wait", version=job["request_version"] + 1,
                         updated_at=timestamp.isoformat()))
                if changed.rowcount != 1:
                    raise QueueConflict("Expired job and request states differ")
                row = self.request_row(connection, job["request_id"], job["tenant_id"])
                write_audit(connection, row, "recovery", "lease_expired_failed" if dead else "lease_expired_retry", timestamp)
                recovered += 1
        return recovered
