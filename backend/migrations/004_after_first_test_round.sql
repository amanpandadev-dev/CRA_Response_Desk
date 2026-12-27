-- A job says that it is still alive, so one cut off by a crash is taken up again within two minutes.
ALTER TABLE ai_jobs ADD COLUMN heartbeat_at timestamptz;

-- The approved copy stays with its approval. A filing made before a later change can then be recorded as it really was.
ALTER TABLE approvals ADD COLUMN locked_content jsonb;

-- After the final report there is no next report. What was done instead is recorded.
ALTER TABLE contradictions DROP CONSTRAINT contradictions_decision_check;
ALTER TABLE contradictions ADD CONSTRAINT contradictions_decision_check CHECK (decision IN ('update_now','next_report','outside'));
