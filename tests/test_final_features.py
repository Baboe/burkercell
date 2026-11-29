import base64
import json
import pytest
from foscount.core.dilution import Dilution, working_dilution
from foscount.core.models import Chamber, CountResult, Mode, SquareCount
from foscount.core.concentration import summarize
from foscount.core.export import make_row, write_rows
from foscount.core.obs_capture import OBSClient, save_capture, authentication

def test_dye_and_working_dilution():
    d = Dilution(3, 100, 100)
    assert d.effective(Mode.UNSTAINED) == 3
    assert d.effective(Mode.TRYPAN) == 6
    assert Dilution(3).effective(Mode.TRYPAN) == 3
    counts = [SquareCount(20, 15, 5), SquareCount(4, 3, 1, True)]
    def summary(factor):
        return summarize(CountResult(Mode.TRYPAN, counts, factor, Chamber()))
    before, after = summary(3), summary(d.effective(Mode.TRYPAN))
    assert after.concentration_per_ml == pytest.approx(before.concentration_per_ml * 2)
    assert after.live_per_ml == pytest.approx(before.live_per_ml * 2)
    assert after.viability_percent == before.viability_percent == 75
    assert working_dilution(after.live_per_ml, after.live_per_ml / 4, 8) == pytest.approx((2,6))
    with pytest.raises(ValueError):
        working_dilution(100, 101, 1)
    with pytest.raises(ValueError):
        Dilution(1, 0, 1)

@pytest.mark.parametrize("mode", [Mode.UNSTAINED, Mode.TRYPAN])
@pytest.mark.parametrize("manual", [True, False])
def test_pdf_and_dilution_export(tmp_path, mode, manual):
    d = Dilution(2, 50, 50)
    ch = Chamber(square_area_override_mm2=.05)
    counts = [SquareCount(20,15,5)]
    dil = d.effective(mode)
    s = summarize(CountResult(mode, counts, dil, ch))
    row = make_row("Culture A", "-" if manual else "field.png", mode, dil, ch, counts,
                   s, "manual" if manual else "auto", d.metadata(mode))
    assert row["effective_dilution"] == dil
    assert row["original_dilution"] == 2
    assert row["cells_per_ml"] == s.concentration_per_ml
    images = {}
    rows = [row]
    if not manual:
        import cv2
        import numpy as np
        ok, png = cv2.imencode(".png", np.zeros((100,100,3), dtype=np.uint8))
        assert ok
        images[("Culture A", "field.png")] = png.tobytes()
        rows.append(dict(row, image="ALL", source="pooled"))
    path = tmp_path / "report.pdf"
    write_rows(rows, str(path), images=images)
    assert path.read_bytes().startswith(b"%PDF-")
    assert len(path.read_bytes()) > 1000

class FakeSocket:
    def __init__(self, png):
        self.png = png
        self.messages = [{"op":0,"d":{"authentication":{"salt":"salt","challenge":"challenge"}}}]
        self.sent = []
        self.closed = False
    def send(self, msg):
        msg = json.loads(msg)
        self.sent.append(msg)
        if msg["op"] == 1:
            self.messages.append({"op":2,"d":{}})
        else:
            d = msg["d"]
            response = {"inputs":[{"inputName":"Microscope"}]} if d["requestType"] == "GetInputList" else {
                "imageData":"data:image/png;base64,"+base64.b64encode(self.png).decode()}
            self.messages.append({"op":7,"d":{"requestId":d["requestId"],"requestStatus":{"result":True},"responseData":response}})
    def recv(self):
        return json.dumps(self.messages.pop(0))
    def close(self):
        self.closed = True

def test_obs_native_png(tmp_path):
    import cv2
    import numpy as np
    ok, png = cv2.imencode(".png", np.zeros((32,64,3),dtype=np.uint8))
    assert ok
    socket = FakeSocket(png.tobytes())
    def connect(url, timeout):
        assert url == "ws://127.0.0.1:4455"
        return socket
    with OBSClient(password="pass", connector=connect) as client:
        assert client.sources() == ["Microscope"]
        raw = client.screenshot("Microscope")
        assert raw == png.tobytes()
    assert socket.closed
    assert socket.sent[0]["d"]["authentication"] == authentication("pass","salt","challenge")
    assert socket.sent[-1]["d"]["requestData"] == {"sourceName":"Microscope","imageFormat":"png"}
    a, b = save_capture(raw,tmp_path), save_capture(raw,tmp_path)
    assert a != b
    assert open(a,"rb").read() == raw
