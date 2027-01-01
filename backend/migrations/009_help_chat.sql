-- The help chat. Dex answers from the help articles; when that is not enough, the person can hand the chat to the development team.
CREATE TABLE help_chats (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  user_id uuid NOT NULL,
  status text NOT NULL DEFAULT 'bot' CHECK (status IN ('bot','waiting','live','closed')),
  created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL,
  requested_at timestamptz,               -- set once the person asked for the team. Before that the team sees nothing of the chat
  agent_id uuid, agent_name text, joined_at timestamptz,  -- someone from the platform organisation, so no reference to users here
  closed_at timestamptz, solved boolean, read_up_to bigint NOT NULL DEFAULT 0,
  UNIQUE (tenant_id, id), FOREIGN KEY (tenant_id, user_id) REFERENCES users(tenant_id, id),
  CHECK (status NOT IN ('waiting','live') OR requested_at IS NOT NULL), CHECK (status <> 'live' OR agent_id IS NOT NULL)
);
CREATE UNIQUE INDEX one_open_help_chat ON help_chats (tenant_id, user_id) WHERE status <> 'closed';
CREATE TABLE help_messages (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL DEFAULT desk_tenant(),
  chat_id uuid NOT NULL, sender text NOT NULL CHECK (sender IN ('person','bot','team','note')),
  name text NOT NULL, body text NOT NULL CHECK (length(body) BETWEEN 1 AND 4000),
  sources jsonb NOT NULL DEFAULT '[]', unsure boolean NOT NULL DEFAULT false, by_model boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL,
  FOREIGN KEY (tenant_id, chat_id) REFERENCES help_chats(tenant_id, id)
);
CREATE INDEX ON help_messages (tenant_id, chat_id, id);
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY['help_chats','help_messages'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_only ON %I USING (tenant_id = desk_tenant()) WITH CHECK (tenant_id = desk_tenant())', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE ON help_chats TO desk_app;
GRANT SELECT, INSERT ON help_messages TO desk_app;  -- what was said stays as it was said

-- A word to the browsers of the company and, once the team was asked, of the platform organisation. Never the text itself.
CREATE FUNCTION tell_help() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  PERFORM pg_notify('desk_changes', NEW.tenant_id::text || ' ');
  IF EXISTS (SELECT 1 FROM help_chats WHERE id = NEW.chat_id AND requested_at IS NOT NULL) THEN
    PERFORM pg_notify('desk_changes', p::text || ' ') FROM all_tenant_ids('platform') p;
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER help_tells_browsers AFTER INSERT ON help_messages FOR EACH ROW EXECUTE FUNCTION tell_help();
