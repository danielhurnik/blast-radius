-- SHA-256 of the text as it was uploaded; NULL for files from before this column
ALTER TABLE bank_files ADD COLUMN content_hash TEXT;

CREATE UNIQUE INDEX bank_files_hash ON bank_files (content_hash);
