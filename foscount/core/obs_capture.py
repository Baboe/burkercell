"""Small OBS WebSocket v5 client. No network activity at import time."""
import base64
import hashlib
import json
import uuid
from datetime import datetime
from pathlib import Path

def authentication(password, salt, challenge):
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()

class OBSClient:
    def __init__(self, port=4455, password="", connector=None):
        self.port, self.password = port, password
        self.connector = connector
        self.ws = None

    def __enter__(self):
        if self.connector is None:
            from websocket import create_connection
            self.connector = create_connection
        try:
            self.ws = self.connector(f"ws://127.0.0.1:{self.port}", timeout=10)
            hello = self._receive()
            if hello.get("op") != 0:
                raise RuntimeError("OBS did not send a v5 Hello. Check OBS version and port.")
            data = {"rpcVersion": 1, "eventSubscriptions": 0}
            auth = hello.get("d", {}).get("authentication")
            if auth:
                data["authentication"] = authentication(self.password, auth["salt"], auth["challenge"])
            self._send(1, data)
            if self._receive().get("op") != 2:
                raise RuntimeError("OBS authentication failed. Check password and server settings.")
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *_):
        if self.ws is not None:
            self.ws.close()
            self.ws = None

    def _send(self, op, data):
        self.ws.send(json.dumps({"op": op, "d": data}))

    def _receive(self):
        return json.loads(self.ws.recv())

    def request(self, kind, **data):
        ident = uuid.uuid4().hex
        self._send(6, {"requestType": kind, "requestId": ident, "requestData": data})
        # No event subscriptions, but tolerate unsolicited messages.
        for _ in range(30):
            msg = self._receive()
            body = msg.get("d", {})
            if msg.get("op") != 7 or body.get("requestId") != ident:
                continue
            status = body.get("requestStatus", {})
            if not status.get("result"):
                raise RuntimeError(f"OBS {kind}: {status.get('comment') or status.get('code', 'request failed')}")
            return body.get("responseData", {})
        raise RuntimeError("OBS did not return a matching response.")

    def sources(self):
        inputs = self.request("GetInputList").get("inputs", [])
        return sorted({x["inputName"] for x in inputs if x.get("inputName")})

    def screenshot(self, source):
        # Omitting width and height asks OBS for the source's native size.
        image = self.request("GetSourceScreenshot", sourceName=source, imageFormat="png")["imageData"]
        prefix, encoded = image.split(",", 1)
        if prefix != "data:image/png;base64":
            raise ValueError("OBS returned a non-PNG screenshot.")
        raw = base64.b64decode(encoded, validate=True)
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("OBS returned an invalid PNG screenshot.")
        return raw

def save_capture(raw, directory):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    name = datetime.now().strftime("OBS_%Y%m%d_%H%M%S_") + uuid.uuid4().hex + ".png"
    target = path / name
    with target.open("xb") as stream:
        stream.write(raw)
    return str(target)
