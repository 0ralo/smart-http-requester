BEGIN;


UPDATE tasks SET status='failed', result=jsonb_build_object('error','invalid attempt limit'),
                 updated_at=timezone('UTC', now())
WHERE status IN ('pending','BEFORE RMQ') AND (max_attempts < 1 OR attempt_count >= 20);
UPDATE tasks SET max_attempts=greatest(1,least(20,max_attempts))
WHERE max_attempts NOT BETWEEN 1 AND 20;
ALTER TABLE tasks ADD CONSTRAINT tasks_max_attempts_check CHECK (max_attempts BETWEEN 1 AND 20);
CREATE INDEX tasks_user_updated_idx ON tasks(user_id, updated_at DESC NULLS LAST, id DESC);
CREATE UNIQUE INDEX tokens_access_token_idx ON tokens(access_token);

-- The username is unique, and each user has at most one active session.
CREATE OR REPLACE FUNCTION get_or_create_user_token(user_id integer)
RETURNS uuid LANGUAGE sql AS $$
    INSERT INTO tokens AS t(user_id,access_token,valid_until)
    VALUES ($1,gen_random_uuid(),now()+interval '7 days')
    ON CONFLICT ON CONSTRAINT tokens_pkey DO UPDATE
    SET access_token = CASE WHEN t.valid_until > now() AND t.access_token IS NOT NULL
                            THEN t.access_token ELSE excluded.access_token END,
        valid_until = CASE WHEN t.valid_until > now() AND t.access_token IS NOT NULL
                           THEN t.valid_until ELSE excluded.valid_until END
    RETURNING access_token
$$;
COMMIT;
