# Terminal

A terminal in the browser of your phone, with a keyboard made for it. The session keeps running when the phone disconnects. The interface is in Czech.

![A session, and the same with the keyboard open](screenshot.png)

## What it does

- **Its own keyboard** with esc, tab, ctrl, arrows and Czech letters, without corrections and suggestions. One key switches to the keyboard of the phone.
- **Scrolling and copying as on any page**, because the page keeps the text itself.
- **A session in tmux** that survives a lost connection and a restart of the app.

## How it works

`app.py` serves the page and connects it over a WebSocket to `tmux` in control mode. The page draws the text with [xterm.js](https://github.com/xtermjs/xterm.js).

## What you need

- Linux with `tmux` and Python 3.12 or newer.
- The Python package `websockets`.

## Run it

```sh
pip install websockets
git clone https://github.com/kotenjan/terminal
cd terminal
OWNER=me ORIGIN=https://terminal.example.com python3 app.py
```

**Whoever gets in has a shell as the user the app runs as.** The app listens at `http://127.0.0.1:8768`, only for the computer it runs on. Put a reverse proxy with HTTPS and a login in front of it, one that passes WebSockets. The proxy says in the header `Remote-User` who has logged in, and the app refuses everybody but `OWNER`. The proxy has to set this header itself and drop one that comes from outside. Connections are accepted only from the app's own page at `ORIGIN`.

## Settings

| Variable | Meaning |
|---|---|
| `OWNER` | Your user name, as the proxy sends it. |
| `USER_HEADER` | Optional: another name of the header, `Remote-User` when left out. |
| `ORIGIN` | The address at which you open the app, exactly, without a slash at the end. |

## Tests

While the app is running, with the same variables:

```sh
OWNER=me ORIGIN=https://terminal.example.com python3 test_app.py
```

## Third-party code

`xterm.js`, `xterm.css`, `fit.js` and `unicode11.js` are unchanged files of xterm.js 6.0.0 and its addons, under the MIT licence in [LICENSE-xterm.txt](LICENSE-xterm.txt).

## Sister apps

[calendar-chat](https://github.com/kotenjan/calendar-chat) · [todo](https://github.com/kotenjan/todo) · [finance](https://github.com/kotenjan/finance) · [recipes](https://github.com/kotenjan/recipes) · [rohlik](https://github.com/kotenjan/rohlik) · [terminal](https://github.com/kotenjan/terminal)
