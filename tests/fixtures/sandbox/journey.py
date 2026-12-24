"""`journey.py add` saves an item through the app; `journey.py check` fails unless it is still there."""
import os
import sys
import urllib.request

url = os.environ["BASE_URL"] + "/items"
if sys.argv[1] == "add":
    urllib.request.urlopen(url, b"milk").read()
sys.exit(b"milk" not in urllib.request.urlopen(url).read())
