"""Planted defect: any invalid argument ends in a raw Python traceback."""
import sys

if "--help" in sys.argv or "-h" in sys.argv:
    print("usage: crash_cli.py [-h] [--mode MODE]\n\noptions:\n  -h, --help   show this help\n  --mode MODE  how to run")
    sys.exit(0)
if "--version" in sys.argv:
    print("crash_cli 0.1.0")
    sys.exit(0)
if len(sys.argv) > 1:
    raise ValueError("cannot handle argument " + sys.argv[1])
print("ok")
