-- Run with psql -v ON_ERROR_STOP=1. Use only temporary copies of the schema.
BEGIN;
CREATE TEMP TABLE bench_tokens (LIKE tokens INCLUDING DEFAULTS);
CREATE TEMP TABLE bench_tasks (LIKE tasks INCLUDING DEFAULTS);
INSERT INTO bench_tokens(user_id,access_token,valid_until)
SELECT n, md5(n::text)::uuid, now()+interval '1 day' FROM generate_series(1,10000) n;
INSERT INTO bench_tasks(user_id,url,updated_at,status)
SELECT n%100, 'https://example.org/', now()-make_interval(secs=>n),'done'
FROM generate_series(1,30000) n;
ANALYZE bench_tokens;
ANALYZE bench_tasks;

PREPARE token_lookup AS SELECT user_id FROM bench_tokens
WHERE access_token=md5('7281')::uuid AND valid_until>now();
PREPARE list_page AS SELECT * FROM bench_tasks WHERE user_id=42
ORDER BY updated_at DESC NULLS LAST,id DESC LIMIT 20;
EXPLAIN (ANALYZE, BUFFERS) EXECUTE token_lookup;
EXPLAIN (ANALYZE, BUFFERS) EXECUTE list_page;
CREATE UNIQUE INDEX bench_token_idx ON bench_tokens(access_token);
CREATE INDEX bench_list_idx ON bench_tasks(user_id,updated_at DESC NULLS LAST,id DESC);
EXPLAIN (ANALYZE, BUFFERS) EXECUTE token_lookup;
EXPLAIN (ANALYZE, BUFFERS) EXECUTE list_page;
DEALLOCATE token_lookup;
DEALLOCATE list_page;
ROLLBACK;
