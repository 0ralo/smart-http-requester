BEGIN;

-- One dispatchable event per task. The next attempt supersedes the previous
-- event. The relay uses the event UUID and lease token to fence late confirms.
CREATE TABLE task_outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    task_id uuid NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
    expected_count integer NOT NULL CHECK (expected_count >= 0),
    kind text NOT NULL DEFAULT 'task' CHECK (kind IN ('task','failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_token uuid,
    publish_attempts integer NOT NULL DEFAULT 0,
    last_error text
);
CREATE INDEX task_outbox_due_idx ON task_outbox(available_at,id);
CREATE INDEX tasks_stale_running_idx ON tasks(updated_at,id) WHERE status='running';

-- Go and Rust publish their own delayed retries. Keep a fallback event in
-- the same transaction. A successful claim removes it before it becomes due.
CREATE FUNCTION sync_task_outbox() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    due timestamptz := now();
BEGIN
    IF NEW.status='pending' THEN
        IF NEW.attempt_count > 0 THEN
            due := now() + make_interval(secs => 60 + (1 << least(NEW.attempt_count-1,6)));
        END IF;
        INSERT INTO task_outbox(task_id,expected_count,available_at)
        VALUES (NEW.id, NEW.attempt_count, due)
        ON CONFLICT (task_id) DO UPDATE SET
          id=excluded.id, kind='task', expected_count=excluded.expected_count,
          created_at=now(), available_at=excluded.available_at,
          publish_attempts=0, lease_token=NULL, last_error=NULL;
    ELSIF TG_OP='UPDATE' THEN
        DELETE FROM task_outbox WHERE task_id=NEW.id;
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER task_insert_outbox AFTER INSERT ON tasks
FOR EACH ROW WHEN (NEW.status='pending') EXECUTE FUNCTION sync_task_outbox();
CREATE TRIGGER task_status_outbox AFTER UPDATE OF status ON tasks
FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status) EXECUTE FUNCTION sync_task_outbox();

-- Never automatically replay historical rows. An old POST may already
-- have reached its destination. See the migration runbook in README.md.
COMMIT;
