CREATE TABLE audit_log (id INTEGER PRIMARY KEY, note TEXT);
CREATE VIEW audit_notes AS SELECT note FROM audit_log;
CREATE TRIGGER audit_touch AFTER INSERT ON tags BEGIN
  INSERT INTO audit_log (note) VALUES ('tag added');
END;
