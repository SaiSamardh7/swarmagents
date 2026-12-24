-- A healthy app database: every rule must stay quiet on it.
PRAGMA foreign_keys = OFF;
CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  username TEXT NOT NULL UNIQUE,
  nickname TEXT,                    -- legitimately nullable
  age INTEGER
);
CREATE TABLE posts (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE events (                -- rows differ only in the timestamp
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  at TEXT NOT NULL
);
CREATE TABLE kv (                    -- WITHOUT ROWID has its key, so no missing-primary-key
  k TEXT PRIMARY KEY,
  v TEXT
) WITHOUT ROWID;
CREATE TABLE ledger (id INTEGER PRIMARY KEY);
INSERT INTO users VALUES (1, 'a@x.test', 'ann', NULL, 30), (2, 'b@x.test', 'bob', 'bobby', NULL);
INSERT INTO posts VALUES (1, 1, 'Hello', '2024-01-01'), (2, 2, 'World', '2024-01-02');
INSERT INTO events (kind, at) VALUES ('login', '2024-01-01T10:00'), ('login', '2024-01-01T11:00');
INSERT INTO kv VALUES ('theme', 'dark'), ('lang', NULL);
