import csv, io, json
from storage import load_tasks


def export_tasks(path, fmt):
    if fmt == "json":
        return json.dumps(load_tasks(path))
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["id", "title", "done"])
        for t in load_tasks(path):
            w.writerow([t["id"], t["title"], t["done"]])
        return buf.getvalue()
    raise ValueError("unsupported format: %r" % (fmt,))
