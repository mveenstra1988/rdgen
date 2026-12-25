"""Kleine OpenAI-compatibele nep-server voor tests en de lokale demo."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


def make_handler(name: str, model: str, fail_keys: set[str] | None = None):
    fail_keys = fail_keys or set()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _send(self, code: int, body: bytes, content_type: str = "application/json"):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.endswith("/models"):
                payload = {"data": [{"id": model}]}
                self._send(200, json.dumps(payload).encode())
                return
            self._send(404, b"{}")

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            auth = self.headers.get("Authorization") or ""
            key = auth.replace("Bearer ", "")
            if key in fail_keys:
                self._send(429, b'{"error":"rate limit"}')
                return
            try:
                body = json.loads(raw.decode() or "{}")
            except json.JSONDecodeError:
                body = {}
            asked = ""
            system = ""
            for msg in body.get("messages") or []:
                if msg.get("role") == "user":
                    asked = msg.get("content") or ""
                if msg.get("role") == "system":
                    system = msg.get("content") or ""
            if "LIMIET-PROEF" in asked:
                self._send(429, b'{"error":"rate limit"}')
                return
            if "HALF-ANTWOORD" in asked and "Maak dit antwoord af" not in asked:
                text = "Eerste helft van het antwoord. usage limit"
            elif "Schrijf index.html met de tekst Nieuw" in asked:
                text = 'TOOL write_file {"path":"index.html","content":"<h1>Nieuw</h1>"}'
            elif "Wijzig stijl.css via een commando" in asked:
                text = 'TOOL run {"command":"printf \'body{color:red}\' > stijl.css"}'
            elif "Pas de app zelf aan en schrijf zelf/web/aanpas-proef.txt" in asked:
                text = 'TOOL write_file {"path":"zelf/web/aanpas-proef.txt","content":"aangepast"}'
            elif "Rond het project nu zelf af" in asked:
                text = "KLAAR. Het project is afgerond."
            elif "Je bent de leider van dit project" in asked:
                text = (
                    "OPDRACHT Bouwen: Werk het doel uit in de werkmap.\n"
                    "OPDRACHT Controleren: Controleer of het doel gehaald is."
                )
            elif "Dit zijn de meldingen van de sub-agents" in asked:
                text = (
                    "Nog niet klaar.\n"
                    "OPDRACHT Bouwen: Werk het openstaande deel af.\n"
                    "OPDRACHT Controleren: Controleer opnieuw."
                )
            else:
                text = f"{name} antwoordt met {model}: {asked[:80]}"
            if body.get("stream"):
                chunk = {"choices": [{"delta": {"content": text}}]}
                data = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
                self._send(200, data, "text/event-stream")
                return
            payload = {"choices": [{"message": {"role": "assistant", "content": text}}]}
            self._send(200, json.dumps(payload).encode())

    return Handler


def start_mock(port: int, name: str, model: str, fail_keys: set[str] | None = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(name, model, fail_keys))
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server
