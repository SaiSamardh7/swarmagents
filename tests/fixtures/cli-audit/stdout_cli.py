"""Planted defects: errors go to stdout, and a missing required argument exits with code 200."""
import sys

if "--help" in sys.argv:
    print("usage: stdout_cli.py [-h] FILE\n\npositional arguments:\n  FILE  the file to read")
    sys.exit(0)
if "--version" in sys.argv:
    print("stdout_cli 2.0.1")
    sys.exit(0)
if len(sys.argv) == 1:
    print("error: missing FILE")
    sys.exit(200)
print("error: unknown option " + sys.argv[1])
sys.exit(2)
