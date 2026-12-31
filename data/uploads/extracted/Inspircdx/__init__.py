import os
import socket
import subprocess
import threading
import time
from flask import Blueprint, jsonify, render_template, request

ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(ADDON_DIR, "inspircdx")
BINARY_PATH = os.path.join(SRC_DIR, "win", "build", "Release", "inspircd.exe")
CONF_PATH = os.path.join(ADDON_DIR, "inspircd.conf")

IRC_SERVER = "127.0.0.1"
IRC_PORT = 6667
IRC_CHANNEL = "#echo"
IRC_NICK = "Masterchief"

irc_bp = Blueprint("inspircdx", __name__, template_folder="templates")
_server_proc = None
_irc_sock = None
_bot_connected = False
_server_mode = "stopped"
chat_history = []
channel_users = set()


def is_port_open(host=IRC_SERVER, port=IRC_PORT):
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


# --- Built-in Pure-Python IRC Server Fallback (Works on Windows with zero C++ tools) ---
class EmbeddedIRCServer:
    def __init__(self, host="0.0.0.0", port=6667):
        self.host = host
        self.port = port
        self.clients = {}
        self.channels = {}
        self.lock = threading.RLock()

    def start(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(32)
        threading.Thread(target=self._ping_loop, daemon=True).start()
        while True:
            conn, addr = srv.accept()
            conn.settimeout(120.0)
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    def _ping_loop(self):
        while True:
            time.sleep(30)
            with self.lock:
                socks = list(self.clients.keys())
            for s in socks:
                self._send(s, "PING :inspircdx")

    def _send(self, sock, line):
        try:
            sock.sendall((line + "\r\n").encode("utf-8", errors="ignore"))
        except OSError:
            try:
                sock.close()
            except OSError:
                pass

    def _broadcast_chan(self, chan, line, exclude=None):
        with self.lock:
            members = list(self.channels.get(chan, []))
        for s in members:
            if s != exclude:
                self._send(s, line)

    def _handle_client(self, sock):
        with self.lock:
            self.clients[sock] = {"nick": "*", "user": "user", "channels": set(), "registered": False}
        buf = ""
        try:
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                buf += data.decode("utf-8", errors="ignore")
                while "\r\n" in buf:
                    line, buf = buf.split("\r\n", 1)
                    self._process_line(sock, line.strip())
        except OSError:
            pass
        finally:
            self._disconnect(sock)

    def _process_line(self, sock, line):
        if not line:
            return
        parts = line.split(" ")
        cmd = parts[0].upper()

        with self.lock:
            info = self.clients.get(sock)
        if not info:
            return

        if cmd == "CAP":
            sub = parts[1].upper() if len(parts) > 1 else ""
            if sub == "LS":
                self._send(sock, ":inspircdx CAP * LS :")
            elif sub == "REQ":
                req_caps = line.split(" :", 1)[1] if " :" in line else " ".join(parts[2:])
                self._send(sock, f":inspircdx CAP * NAK :{req_caps}")
        elif cmd == "PING":
            token = parts[1] if len(parts) > 1 else ":inspircdx"
            self._send(sock, f":inspircdx PONG inspircdx {token}")
        elif cmd == "PONG":
            print(f"[IRCd] PONG from {info['nick']}", flush=True)
        elif cmd == "NICK" and len(parts) > 1:
            new_nick = parts[1].lstrip(":")
            old_nick = info["nick"]
            info["nick"] = new_nick
            if info["registered"]:
                for ch in list(info["channels"]):
                    self._broadcast_chan(ch, f":{old_nick}!~{info['user']}@localhost NICK :{new_nick}")
            else:
                self._try_register(sock)
        elif cmd == "USER" and len(parts) > 1:
            info["user"] = parts[1]
            self._try_register(sock)
        elif cmd == "JOIN" and len(parts) > 1:
            for chan in parts[1].split(","):
                if not chan.startswith("#"):
                    chan = "#" + chan
                with self.lock:
                    self.channels.setdefault(chan, set()).add(sock)
                    info["channels"].add(chan)
                    nicks = [self.clients[s]["nick"] for s in self.channels[chan] if s in self.clients]
                self._broadcast_chan(chan, f":{info['nick']}!~{info['user']}@localhost JOIN :{chan}")
                self._send(sock, f":inspircdx 332 {info['nick']} {chan} :Inspircdx Local Channel")
                self._send(sock, f":inspircdx 353 {info['nick']} = {chan} :{' '.join(nicks)}")
                self._send(sock, f":inspircdx 366 {info['nick']} {chan} :End of /NAMES list.")
        elif cmd == "PART" and len(parts) > 1:
            chan = parts[1]
            self._broadcast_chan(chan, f":{info['nick']}!~{info['user']}@localhost PART {chan}")
            with self.lock:
                self.channels.get(chan, set()).discard(sock)
                info["channels"].discard(chan)
        elif cmd == "PRIVMSG" and len(parts) > 2:
            target = parts[1]
            msg = line.split(" :", 1)[1] if " :" in line else " ".join(parts[2:])
            if target.startswith("#"):
                self._broadcast_chan(target, f":{info['nick']}!~{info['user']}@localhost PRIVMSG {target} :{msg}", exclude=sock)
        elif cmd == "MODE":
            if len(parts) > 1 and parts[1].startswith("#"):
                self._send(sock, f":inspircdx 324 {info['nick']} {parts[1]} +nt")
        elif cmd == "QUIT":
            try:
                sock.close()
            except OSError:
                pass

    def _try_register(self, sock):
        with self.lock:
            info = self.clients.get(sock)
            if info and not info["registered"] and info["nick"] != "*" and info["user"]:
                info["registered"] = True
                nick = info["nick"]
                self._send(sock, f":inspircdx 001 {nick} :Welcome to Inspircdx Local IRC {nick}")
                self._send(sock, f":inspircdx 002 {nick} :Your host is inspircdx, running local IRCd")
                self._send(sock, f":inspircdx 376 {nick} :End of /MOTD command.")

    def _disconnect(self, sock):
        with self.lock:
            info = self.clients.pop(sock, None)
            if info:
                for ch in list(info["channels"]):
                    self.channels.get(ch, set()).discard(sock)
                    self._broadcast_chan(ch, f":{info['nick']}!~{info['user']}@localhost QUIT :Client exited")
        try:
            sock.close()
        except OSError:
            pass

def start_inspircd_server():
    global _server_proc, _server_mode
    if is_port_open():
        _server_mode = "external"
        return True

    # 1. Try compiled inspircd.exe if present
    if os.path.exists(BINARY_PATH):
        try:
            _server_proc = subprocess.Popen(
                [BINARY_PATH, "--nofork", "--config", CONF_PATH],
                cwd=os.path.dirname(BINARY_PATH),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            time.sleep(1.2)
            if is_port_open():
                _server_mode = "inspircd.exe"
                return True
        except Exception as e:
            print(f"[Inspircdx] Binary launch skipped: {e}", flush=True)

    # 2. Fall back to embedded Python IRC server on 0.0.0.0:6667
    try:
        embedded = EmbeddedIRCServer("0.0.0.0", IRC_PORT)
        threading.Thread(target=embedded.start, daemon=True).start()
        time.sleep(0.3)
        if is_port_open():
            _server_mode = "embedded-python-ircd"
            print("[Inspircdx] Started built-in IRC server on 0.0.0.0:6667", flush=True)
            return True
    except Exception as e:
        print(f"[Inspircdx] Embedded IRC server failed: {e}", flush=True)

    return False


def _push_msg(user, message):
    chat_history.append({"user": user, "message": message})
    if len(chat_history) > 150:
        chat_history.pop(0)


def _send_raw(line):
    if _irc_sock:
        _irc_sock.sendall((line + "\r\n").encode("utf-8", errors="ignore"))


def _irc_client_loop():
    global _irc_sock, _bot_connected
    try:
        s = socket.create_connection((IRC_SERVER, IRC_PORT), timeout=5)
        s.settimeout(None)
        _irc_sock = s
        _send_raw(f"NICK {IRC_NICK}")
        _send_raw(f"USER {IRC_NICK} 0 * :{IRC_NICK}")

        buf = ""
        while True:
            data = s.recv(4096)
            if not data:
                break
            buf += data.decode("utf-8", errors="ignore")
            while "\r\n" in buf:
                line, buf = buf.split("\r\n", 1)
                if line.startswith("PING "):
                    _send_raw("PONG " + line[5:])
                elif " 001 " in line:
                    _bot_connected = True
                    _send_raw(f"JOIN {IRC_CHANNEL}")
                    _push_msg("System", f"Connected to {IRC_SERVER}:{IRC_PORT} ({IRC_CHANNEL})")
                elif " 353 " in line:
                    names = line.split(":", 2)[-1].split()
                    for n in names:
                        channel_users.add(n.lstrip("@+%~&"))
                elif " JOIN " in line:
                    nick = line[1:].split("!")[0]
                    channel_users.add(nick)
                    if nick != IRC_NICK:
                        _push_msg("System", f"{nick} joined {IRC_CHANNEL}")
                elif " PART " in line or " QUIT " in line:
                    nick = line[1:].split("!")[0]
                    channel_users.discard(nick)
                    _push_msg("System", f"{nick} left")
                elif f" PRIVMSG {IRC_CHANNEL} :" in line:
                    nick = line[1:].split("!")[0]
                    msg = line.split(f" PRIVMSG {IRC_CHANNEL} :", 1)[1]
                    _push_msg(nick, msg)
    except Exception as e:
        print(f"[Inspircdx Bot Error] {e}", flush=True)
    finally:
        _bot_connected = False


@irc_bp.route("/irc")
def irc_dashboard():
    return render_template(
        "inspircdx.html",
        server=f"{IRC_SERVER}:{IRC_PORT}",
        nick=IRC_NICK,
        channel=IRC_CHANNEL,
    )


@irc_bp.route("/irc/messages")
def irc_messages():
    return jsonify({
        "messages": chat_history,
        "users": sorted(list(channel_users)),
    })
@irc_bp.route("/irc/status")
def irc_status():
    listening = is_port_open()
    return jsonify({
        "status": "ok" if (listening and _bot_connected) else "error",
        "mode": _server_mode,
        "port_listening": listening,
        "bot_connected": _bot_connected,
        "server": f"{IRC_SERVER}:{IRC_PORT}",
        "channel": IRC_CHANNEL,
        "nick": IRC_NICK,
    })
# Add this route to __init__.py alongside /irc/status and /irc/send

@irc_bp.route("/irc/config", methods=["GET", "POST"])
def irc_config():
    global IRC_SERVER, IRC_PORT, IRC_CHANNEL, IRC_NICK, _irc_sock, _bot_connected

    if request.method == "POST":
        data = request.json or {}
        IRC_SERVER = data.get("server", IRC_SERVER).strip() or "127.0.0.1"
        IRC_PORT = int(data.get("port", IRC_PORT))
        IRC_NICK = data.get("nick", IRC_NICK).strip() or "Masterchief"
        new_chan = data.get("channel", IRC_CHANNEL).strip() or "#echo"
        IRC_CHANNEL = new_chan if new_chan.startswith("#") else f"#{new_chan}"

        # Force reconnect with the new settings
        chat_history.clear()
        channel_users.clear()
        _bot_connected = False
        if _irc_sock:
            try:
                _irc_sock.close()
            except OSError:
                pass
            _irc_sock = None

        start_inspircd_server()
        threading.Thread(target=_irc_client_loop, daemon=True).start()
        return jsonify({"status": "reconnecting"})

    return jsonify({
        "server": IRC_SERVER,
        "port": IRC_PORT,
        "nick": IRC_NICK,
        "channel": IRC_CHANNEL,
    })

@irc_bp.route("/irc/send", methods=["POST"])
def irc_send():
    text = (request.json or {}).get("message", "").strip()
    if text and _bot_connected:
        _send_raw(f"PRIVMSG {IRC_CHANNEL} :{text}")
        _push_msg(IRC_NICK, text)
        return jsonify({"status": "sent"})
        return jsonify({"status": "error", "message": "Not connected"}), 400
def register(app):
    # Register at root AND under /inspircdx so both direct and proxied FQDN paths work
    app.register_blueprint(irc_bp)
    app.register_blueprint(irc_bp, name="inspircdx_prefixed", url_prefix="/inspircdx")

    if start_inspircd_server():
        threading.Thread(target=_irc_client_loop, daemon=True).start()
