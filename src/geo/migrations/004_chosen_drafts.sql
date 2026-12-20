-- The last run that chose this draft, so the export shows the drafts the run picked.
ALTER TABLE drafts ADD COLUMN chosen_run_id bigint REFERENCES runs (id);
UPDATE drafts SET chosen_run_id = run_id WHERE status = 'ready';
