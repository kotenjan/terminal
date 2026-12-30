"""Checks on the running server that only the owner's own page gets a shell, and on a separate tmux that text goes both ways. Needs OWNER and ORIGIN like app.py."""
import json
import os
import subprocess
import threading
import time

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

import app

ME = {app.USER_HEADER: os.environ["OWNER"]}
for headers, origin in (({}, os.environ["ORIGIN"]), ({app.USER_HEADER: "somebody"}, os.environ["ORIGIN"]), (ME, "https://example.com"), (ME, None)):
    try:
        connect("ws://127.0.0.1:8768/ws", origin=origin, additional_headers=headers).close()
    except InvalidStatus as e:
        assert e.response.status_code == 403, e
    else:
        raise AssertionError(f"let in: {headers and 'user'} {origin}")
connect("ws://127.0.0.1:8768/ws", origin=os.environ["ORIGIN"], additional_headers=ME).close()

app.TMUX[:] = ["tmux", "-L", "test"]  # not the session in use
sent = []
page = type("Page", (), {"send": lambda self, data: sent.append(data), "close": lambda self: None})()
tmux = app.Tmux(page)
threading.Thread(target=tmux.read, daemon=True).start()
try:
    tmux.resize(40, 10)
    time.sleep(1)
    tmux.type("cat\r")
    time.sleep(.5)
    tmux.paste("žluťoučký 'kůň'; $HOME \\ 😂\n")
    time.sleep(1)
    cols, rows, start = json.loads(sent[0])
    assert (cols, rows) == (40, 10) and start.startswith("\x1bc"), sent[0]
    seen = b"".join(d for d in sent if isinstance(d, bytes)).decode()
    assert seen.count("žluťoučký 'kůň'; $HOME \\ 😂\r\n") == 2, seen  # typed, and printed by cat
finally:
    subprocess.run([*app.TMUX, "kill-server"])
print("ok")
