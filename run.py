"""Start the local app from the project directory or reuse the running instance."""

import json
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

URL = "http://127.0.0.1:8765/"


def ready():
    try:
        with urllib.request.urlopen(URL + "api/status", timeout=1) as response:
            return {"rag", "db", "providers"} <= json.load(response).keys()
    except (OSError, ValueError, AttributeError):
        return False


def open_when_ready():
    for _ in range(120):
        if ready():
            webbrowser.open(URL)
            return
        time.sleep(0.5)


if __name__ == "__main__":
    show = "--no-browser" not in sys.argv
    if show:
        threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8765)
