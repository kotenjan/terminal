"""Web terminal: the page talks over a WebSocket to a tmux session, which keeps running when the phone disconnects."""
import json, os, re, subprocess, threading
from collections import deque
from http import HTTPStatus
from pathlib import Path

from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Response
from websockets.sync.server import serve

HERE = Path(__file__).parent
PORT = 8768
OWNER, ORIGIN = os.environ["OWNER"], os.environ["ORIGIN"]
USER_HEADER = os.environ.get("USER_HEADER", "Remote-User")  # in it the reverse proxy says who has logged in
TMUX = ["tmux", "-L", "web"]
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/xterm.js": ("xterm.js", "text/javascript"),
    "/fit.js": ("fit.js", "text/javascript"),
    "/unicode11.js": ("unicode11.js", "text/javascript"),
    "/xterm.css": ("xterm.css", "text/css"),
    "/apple-touch-icon.png": ("icon.png", "image/png"),
}


def answer(status, body=b"", kind="text/plain"):
    return Response(status.value, status.phrase, Headers({
        "Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-cache",
        "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "Connection": "close"}), body)


def gate(connection, request):
    # The proxy has to set this header itself and drop one sent by the browser.
    if request.headers.get(USER_HEADER) != OWNER:
        return answer(HTTPStatus.FORBIDDEN)
    if request.path == "/ws":
        return None  # serve() then checks the Origin, so other sites cannot connect
    if request.path not in FILES:
        return answer(HTTPStatus.NOT_FOUND)
    name, kind = FILES[request.path]
    return answer(HTTPStatus.OK, (HERE / name).read_bytes(), kind)


INFO = ("pane_id", "pane_width", "pane_height", "cursor_x", "cursor_y", "history_size", "alternate_on", "alternate_saved_x", "alternate_saved_y",
        "scroll_region_upper", "scroll_region_lower", "cursor_flag", "wrap_flag", "keypad_cursor_flag", "keypad_flag",
        "mouse_standard_flag", "mouse_button_flag", "mouse_all_flag", "mouse_sgr_flag")
MODES = {"cursor_flag": 25, "wrap_flag": 7, "keypad_cursor_flag": 1, "mouse_standard_flag": 1000, "mouse_button_flag": 1002, "mouse_all_flag": 1003, "mouse_sgr_flag": 1006}
HISTORY = 3000  # lines sent to the page when it connects
# A new line scrolled in takes the current background colour; clear it, but keep the colour for the text that follows.
NEWLINE = b"\r\n\x1b7\x1b[49m\x1b[K\x1b8"


def redraw(info, everything, history, screen, below):
    """What brings an empty terminal to the state of the tmux pane. below is the normal screen under a full-screen program."""
    i = dict(zip(INFO, info.decode().split("|")))
    n = {k: int(v or 0) for k, v in i.items() if k != "pane_id"}
    draw = lambda text: b"\x1b[m" + text.replace(b"\n", NEWLINE) + b"\x1b[m"
    at = lambda x, y: b"\x1b[%d;%dH" % (y + 1, x + 1)
    out = b"\x1bc"
    if n["alternate_on"]:
        if n["history_size"]:
            out += draw(history) + b"\r\n"
        out += draw(below) + at(n["alternate_saved_x"], n["alternate_saved_y"]) + b"\x1b[?1049h\x1b[H" + draw(screen)
    else:  # in one piece, because a wrapped line may start in the history and end on the screen
        out += draw(everything)
    out += b"\x1b[%d;%dr" % (n["scroll_region_upper"] + 1, n["scroll_region_lower"] + 1) + at(n["cursor_x"], n["cursor_y"])
    out += b"".join(b"\x1b[?%d%c" % (mode, b"lh"[n[flag]]) for flag, mode in MODES.items()) + (b"\x1b=" if n["keypad_flag"] else b"\x1b>")
    return i["pane_id"].encode(), (n["pane_width"], n["pane_height"]), out


class Tmux:
    """A tmux client in control mode: tmux sends what the programs print, and the page keeps the text, so scrolling and copying need no server."""

    def __init__(self, ws):
        self.ws, self.lock, self.waiting = ws, threading.Lock(), deque()  # waiting: for each command sent, the list that takes its output, or None
        self.pane = self.size = None
        self.client = subprocess.Popen(
            [*TMUX, "-u", "-C", "-f", str(HERE / "tmux.conf"), "new-session", "-A", "-s", "web", "-c", str(Path.home())],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={**os.environ, "TERM": "xterm-256color"})

    def run(self, *commands, output=None):
        with self.lock:
            self.waiting.extend([output] * len(commands))
            self.client.stdin.write((" ; ".join(commands) + "\n").encode())
            self.client.stdin.flush()

    def snapshot(self, *before):
        # One line of commands runs without a break, so the snapshot fits exactly between the output before and after it.
        if before:
            self.run(*before)
        self.run("display-message -p '%s'" % "|".join("#{%s}" % k for k in INFO), f"capture-pane -peJ -S -{HISTORY}", f"capture-pane -peJ -S -{HISTORY} -E -1", "capture-pane -peJ", "capture-pane -peJqa", output=[])

    def resize(self, cols, rows):
        self.size = int(cols), int(rows)
        self.snapshot("refresh-client -C %dx%d" % self.size)

    def type(self, text):
        data = text.encode()
        for k in range(0, len(data), 1000):
            self.run("send-keys -H " + data[k:k + 1000].hex(" "))

    def paste(self, text):
        subprocess.run([*TMUX, "load-buffer", "-b", "page", "-"], input=text.encode(), check=True)
        self.run("paste-buffer -dp -b page")  # -p: bracketed if the program asked for it

    def read(self):
        """Sends everything tmux says to the page until either of them ends."""
        try:
            block = None  # (its closing line without the first word, whether we asked for it, lines)
            for line in self.client.stdout:
                line = line.rstrip(b"\n")
                word, _, rest = line.partition(b" ")
                if block:
                    if word in (b"%end", b"%error") and rest == block[0]:
                        if block[1] and (output := self.waiting.popleft()) is not None:
                            output.append(b"\n".join(block[2]))
                            if len(output) == 5:
                                self.pane, self.size, data = redraw(*output)
                                self.ws.send(json.dumps([*self.size, data.decode(errors="replace")]))
                        block = None
                    else:
                        block[2].append(line)
                elif word == b"%begin":
                    block = rest, rest.endswith(b" 1"), []
                elif word in (b"%output", b"%extended-output"):
                    pane, _, data = rest.partition(b" ")
                    if word == b"%extended-output":
                        data = data.partition(b" : ")[2]
                    if pane == self.pane:
                        self.ws.send(re.sub(rb"\\(\d{3})", lambda m: bytes([int(m[1], 8)]), data))
                elif word == b"%pause":  # the page cannot keep up: skip to the current state
                    self.snapshot("refresh-client -A '%s:continue'" % rest.decode())
                elif word == b"%layout-change" and (size := re.search(rb",(\d+)x(\d+),", rest)) and (int(size[1]), int(size[2])) != self.size:
                    self.snapshot()  # another device changed the size
                elif word in (b"%window-pane-changed", b"%session-window-changed"):
                    self.snapshot()
        except (OSError, ValueError, ConnectionClosed):
            pass  # the phone left
        self.ws.close()


def session(ws):
    try:
        _, cols, rows = json.loads(ws.recv(timeout=10))
    except (TimeoutError, ConnectionClosed, ValueError):
        return
    tmux = Tmux(ws)
    reader = threading.Thread(target=tmux.read)
    reader.start()
    try:
        tmux.run("refresh-client -f pause-after=2", "copy-mode -q")
        tmux.resize(cols, rows)
        for message in ws:
            kind, *rest = json.loads(message)
            {"size": tmux.resize, "in": tmux.type, "paste": tmux.paste}[kind](*rest)
    except (OSError, ValueError, ConnectionClosed):
        pass
    finally:
        tmux.client.terminate()  # only detaches, the tmux session lives on
        tmux.client.wait()
        reader.join()
        tmux.client.stdout.close()


if __name__ == "__main__":
    with serve(session, "127.0.0.1", PORT, process_request=gate, origins=[ORIGIN]) as server:
        server.serve_forever()
