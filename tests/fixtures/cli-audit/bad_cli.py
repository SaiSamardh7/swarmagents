"""Planted defects: silent --help, unknown flags accepted with exit 0, hangs without arguments, no version."""
import sys
import time

args = sys.argv[1:]
if not args:
    time.sleep(60)
elif args[0] in ("--help", "-h"):
    sys.exit(0)  # prints nothing
else:
    print("unknown option: " + args[0])
    sys.exit(0)
