-- Partial indexes for active generation queue & outbox polling.
-- Note: pgjdbc prepareThreshold=5 switches parameterized queries to generic plans,
-- so SQL queries targeting these indexes MUST use literal predicates ('queued' / 'processing').

CREATE INDEX ix_generation_jobs_queued_order
    ON generation_jobs (created_at, id)
    WHERE status = 'queued';

CREATE INDEX ix_generation_jobs_processing
    ON generation_jobs (status)
    WHERE status = 'processing';

CREATE INDEX ix_outbox_events_pending
    ON outbox_events (created_at)
    WHERE status = 'PENDING';
