import httpx
from pydantic import SecretStr

from edge.config import CameraConfig
from edge.hal.camera import (
    CameraTrigger,
    FileReplaySource,
    ReolinkHttpApi,
    ReolinkRtspSource,
    redact,
    rtsp_url,
)


def cam(**kw) -> CameraConfig:
    return CameraConfig(host="192.0.2.10", user="admin", password=SecretStr("p@ss:w/rd"), **kw)


def test_rtsp_urls_come_from_config():
    c = cam()
    assert rtsp_url(c, "sub") == "rtsp://admin:p%40ss%3Aw%2Frd@192.0.2.10:554/h264Preview_01_sub"
    c2 = cam(rtsp_port=8554, main_path="h265Preview_01_main")
    assert rtsp_url(c2, "main").endswith(":8554/h265Preview_01_main")


def test_password_is_redacted():
    c = cam()
    src = ReolinkRtspSource(c)
    assert "p@ss" not in src.describe() and "p%40ss" not in src.describe()
    assert "***" in redact(" ".join(src.ffmpeg_input()), c)


def test_file_replay_source_loops_in_real_time(tmp_path):
    args = FileReplaySource(tmp_path / "x.mp4").ffmpeg_input()
    assert args[:4] == ["-re", "-stream_loop", "-1", "-i"]


def test_http_api_person_state_and_trigger_edge():
    state = {"alarm": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params["cmd"] == "GetAiState"
        return httpx.Response(200, json=[{"cmd": "GetAiState", "code": 0, "value": {"people": {"alarm_state": state["alarm"]}}}])

    api = ReolinkHttpApi(cam(http_api_enabled=True), client=httpx.Client(transport=httpx.MockTransport(handler)))
    trig = CameraTrigger(api, poll_s=1.0)
    assert trig.poll(0) == []
    state["alarm"] = 1
    assert trig.poll(0.5) == []  # rate limited
    assert [e.value for e in trig.poll(1.0)] == ["person"]
    assert trig.poll(2.0) == []  # still present: only the rising edge triggers


def test_camera_errors_never_raise():
    def handler(req):
        raise httpx.ConnectError("down")

    api = ReolinkHttpApi(cam(), client=httpx.Client(transport=httpx.MockTransport(handler)))
    trig = CameraTrigger(api, poll_s=1.0)
    assert trig.poll(0) == []
    assert trig.poll(1.0) == []  # backing off
