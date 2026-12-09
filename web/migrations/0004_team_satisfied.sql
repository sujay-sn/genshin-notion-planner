-- A team marked Satisfied is good enough for now: it stops being built, frees its building
-- slot for the next team, and keeps its characters to itself. It wins over manual_override
-- and active while it's 1; Resume sets it back to 0 and pins the team active.
ALTER TABLE team_settings
  ADD COLUMN satisfied INTEGER NOT NULL DEFAULT 0 CHECK (satisfied IN (0, 1));
