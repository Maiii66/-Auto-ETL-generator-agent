SET ROLE etl_loader;

ALTER TABLE audit.notifications
  ADD COLUMN IF NOT EXISTS target_override text;
ALTER TABLE audit.notifications
  ADD COLUMN IF NOT EXISTS suggested_target jsonb;

COMMENT ON COLUMN audit.notifications.target_override IS
  'Human-selected existing warehouse target table for an otherwise unmapped source.';
COMMENT ON COLUMN audit.notifications.suggested_target IS
  'Cached AI target suggestion for an unrecognized source.';

RESET ROLE;
