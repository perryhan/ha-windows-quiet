#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LAN gate for the quiet-mode bridge.

Why this exists: the host firewall blocks inbound TCP to powershell.exe
(there are explicit "Windows PowerShell 5.1" Block rules) but allows python.exe.
So ha-bridge.ps1 stays on 127.0.0.1:8766 and this tiny proxy publishes it on
0.0.0.0:8765 for the Home Assistant host only.

Rules:
  - only 127.0.0.1 / ::1 and the IPs in ALLOW may connect, everyone else gets 403
  - only GET /quiet/<something> is forwarded, anything else 404
"""
import http.client
import ipaddress
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 8765
UPSTREAM_HOST = "127.0.0.1"
UPSTREAM_PORT = 8766
ALLOW = ()

# The PowerShell bridge handles one connection at a time, so a /quiet/on or
# /quiet/off (5-6s of powercfg work) makes concurrent /quiet/status calls time
# out. Home Assistant then flips the switch to "unavailable"/"off" even though
# the setting is fine. Keep the last good status and serve it while the bridge
# is busy.
STATUS_TIMEOUT = 2.5
COMMAND_TIMEOUT = 90
STALE_MAX_AGE = 300.0
_LAST_STATUS = {"text": None, "at": 0.0}


def allowed(addr):
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    return str(ip) in ALLOW


class Handler(BaseHTTPRequestHandler):
    server_version = "quiet-lan-gate/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # keep the console quiet-ish but auditable
        # pythonw.exe starts with sys.stderr = None. Do not let optional request
        # logging fail the handler before it sends a response.
        if sys.stderr is None:
            return
        try:
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))
        except Exception:
            pass

    def _reply(self, code, body, ctype="text/plain; charset=utf-8"):
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if not allowed(self.client_address[0]):
            self._reply(403, "Forbidden: %s is not allowed." % self.client_address[0])
            return
        if not self.path.startswith("/quiet/"):
            self._reply(404, "Not found. Use /quiet/status|on|off|restore.")
            return
        is_status = self.path.split("?", 1)[0].rstrip("/") == "/quiet/status"
        timeout = STATUS_TIMEOUT if is_status else COMMAND_TIMEOUT
        try:
            conn = http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=timeout)
            conn.request("GET", self.path)
            resp = conn.getresponse()
            data = resp.read()
            conn.close()
        except Exception as exc:  # upstream down or still busy with a command
            if is_status:
                cached = _LAST_STATUS["text"]
                age = time.time() - _LAST_STATUS["at"]
                if cached and age <= STALE_MAX_AGE:
                    raw = cached.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.send_header("X-Stale", "1")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(raw)
                    if sys.stderr is not None:
                        try:
                            sys.stderr.write("status: served cached copy (%.0fs old): %s\n" % (age, exc))
                        except Exception:
                            pass
                    return
            self._reply(502, "Upstream bridge unavailable: %s" % exc)
            return
        if is_status:
            _LAST_STATUS["text"] = data.decode("utf-8", "replace")
            _LAST_STATUS["at"] = time.time()
        self.send_response(resp.status)
        self.send_header("Content-Type", resp.getheader("Content-Type") or "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)


def main():
    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    srv.daemon_threads = True
    banner = ("quiet LAN gate listening on %s:%d -> %s:%d (allow: %s)"
              % (LISTEN_HOST, LISTEN_PORT, UPSTREAM_HOST, UPSTREAM_PORT, ", ".join(ALLOW)))
    if sys.stdout is not None:
        try:
            print(banner, flush=True)
        except Exception:
            pass
    srv.serve_forever()


if __name__ == "__main__":
    main()
