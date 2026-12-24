BEGIN;
CREATE TABLE half (id INTEGER PRIMARY KEY);
CREATE INDEX half_missing ON no_such_table (x);
COMMIT;
