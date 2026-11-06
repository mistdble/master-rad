"""Separate queue consumer. HTTP handlers never call the model."""
import argparse
from contextlib import contextmanager
import signal
from threading import Event, Thread
from uuid import uuid4
from datetime import datetime,timezone
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from reqproc.config import load_domain_config
from reqproc.models import IssueCode, RequestInput
from .job_queue import JobQueue, config_digest
from .migrations import require_current_schema
from .processing import build_processor, make_draft
from .settings import Settings
from .storage import make_engine
from .storage import organizations,workers
from .profiles import runtime_config
from .ai_budget import BudgetedProvider,BudgetExceeded,LeaseLost,ModelInputLimit,bounded_openai_provider
from .drafts import generate_draft


class Worker:
    def __init__(self, settings, processor_factory=None, *, clock=None, worker_id=None, heartbeat=True,provider_factory=None):
        self.settings = settings
        self.config = load_domain_config(settings.domain_path)
        self.engine = make_engine(settings.database_url)
        self.queue = JobQueue(self.engine, settings, config_digest(settings.domain_path), clock)
        self.factory = processor_factory
        self.provider_factory=provider_factory or bounded_openai_provider
        self.worker_id = worker_id or "worker-" + uuid4().hex
        self.heartbeat = heartbeat
        require_current_schema(self.engine)
        self.touch('idle')

    def touch(self,status):
        insert=pg_insert if self.engine.dialect.name=='postgresql' else sqlite_insert
        with self.engine.begin() as connection:
            timestamp=datetime.now(timezone.utc)
            connection.execute(insert(workers).values(id=self.worker_id,status=status,last_seen=timestamp)
                .on_conflict_do_update(index_elements=['id'],set_={'status':status,'last_seen':timestamp}))

    def close(self):
        try:
            self.touch('stopped')
        finally:
            self.engine.dispose()

    @contextmanager
    def keep_lease(self, claim):
        stop = Event()
        def renew():
            while not stop.wait(self.settings.job_lease_seconds / 3):
                try:
                    if not self.queue.renew(claim):
                        return
                    self.touch('busy')
                except Exception:
                    # A disconnected worker cannot extend ownership; recovery uses the persisted lease.
                    return
        thread = Thread(target=renew, daemon=True) if self.heartbeat else None
        if thread:
            thread.start()
        try:
            yield
        finally:
            stop.set()
            if thread:
                thread.join(timeout=6)
            try:
                self.touch('idle')
            except Exception:
                pass

    def run_once(self):
        self.touch('idle')
        self.queue.recover_expired()
        claim = self.queue.claim(self.worker_id)
        if claim is None:
            return False
        self.touch('busy')
        with self.keep_lease(claim):
            profile=claim.job.get('profile_snapshot')
            if (claim.job["processor_mode"] != self.settings.processor
                    or (not profile and claim.job["config_hash"] != self.queue.digest)):
                self.queue.finish(claim, error_code="configuration_changed", permanent=True)
                return True
            request = claim.request
            with self.engine.connect() as connection:
                active=connection.scalar(select(organizations.c.active).where(organizations.c.id==request['tenant_id']))
            if not active:
                self.queue.finish(claim,error_code='organization_inactive',permanent=True)
                return True
            config=runtime_config(profile) if profile else self.config
            text = f"{request['subject']}\n{request['text']}" if request["subject"] else request["text"]
            if len(text) > config.max_input_chars:
                self.queue.finish(claim, error_code="input_too_long", permanent=True)
                return True
            try:
                provider=None
                if not self.factory and self.settings.processor=='openai':
                    provider=BudgetedProvider(self.provider_factory(),self.engine,claim)
                processor=self.factory() if self.factory else build_processor(self.settings,config,provider)
                result = processor.process(RequestInput(request_id=request["id"], text=text, source="manual"))
                if result.request_id != request["id"]:
                    self.queue.finish(claim, error_code="invalid_result", permanent=True)
                    return True
                if result.trace.errors or result.validation.codes() & {IssueCode.API_FAILURE, IssueCode.SCHEMA_INVALID}:
                    # Raw SDK/schema exception messages must not enter API responses or audit.
                    self.queue.finish(claim, error_code="provider_error")
                    return True
                kind='template'
                if profile and profile['draft_mode']=='ai':
                    if provider is None:
                        self.queue.finish(claim,error_code='configuration_changed',permanent=True)
                        return True
                    draft=generate_draft(provider,result,text,profile)
                    kind='ai'
                else:
                    draft=make_draft(result,profile)
                serialized = result.model_dump(mode="json")
            except BudgetExceeded:
                self.queue.finish(claim,error_code='budget_exhausted',permanent=True)
                return True
            except (LeaseLost,ModelInputLimit):
                self.queue.finish(claim,error_code='model_input_or_lease_limit',permanent=True)
                return True
            except Exception:
                self.queue.finish(claim, error_code="processor_error")
                return True
            self.queue.finish(claim, result=serialized, draft=draft,draft_kind=kind)
        return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file")
    parser.add_argument("--once", action="store_true", help="Recover expired jobs and process at most one ready job")
    parser.add_argument("--poll-seconds", type=float, default=2)
    args = parser.parse_args()
    if not 0.1 <= args.poll_seconds <= 60:
        parser.error("poll-seconds must be between 0.1 and 60")
    if args.env_file:
        from dotenv import load_dotenv
        load_dotenv(args.env_file, override=True)
    stop = Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    worker = Worker(Settings.from_env())
    try:
        while not stop.is_set():
            worker.run_once()
            if args.once:
                break
            stop.wait(args.poll_seconds)
    finally:
        worker.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # CLI tracebacks might contain connection settings. Database state remains recoverable.
        raise SystemExit(f"Worker stopped ({type(error).__name__}); credentials omitted") from None
