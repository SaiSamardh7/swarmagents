-- Planted data defects, one per rule.
PRAGMA foreign_keys = OFF;
CREATE TABLE parents (id INTEGER PRIMARY KEY);
CREATE TABLE children (id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES parents(id));
CREATE TABLE members (            -- email has no UNIQUE and repeats
  id INTEGER PRIMARY KEY,
  email TEXT,
  name TEXT,
  qty INTEGER
);
CREATE TABLE tags (label TEXT);   -- no primary key; identical rows
INSERT INTO parents VALUES (1);
INSERT INTO children VALUES (1, 1), (2, 99), (3, 99);
INSERT INTO members VALUES (1, 'dup@x.test', 'Ann', 5), (2, 'dup@x.test', 'Bob', 'lots'), (3, 'c@x.test', NULL, 2),
  (4, 'd@x.test', '', 3);
INSERT INTO tags VALUES ('red'), ('red'), ('blue');
