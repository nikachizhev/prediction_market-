"""`send_video_note`: a prepared MP4 goes to a channel as a round video. Telegram is always mocked."""
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command

from market.telegram import TelegramError


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "circle.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 1000)
    return path


def run(*args):
    out = StringIO()
    call_command("send_video_note", *args, stdout=out)
    return out.getvalue()


def test_posts_the_file_as_a_video_note(video):
    with patch("market.telegram.upload", return_value={"message_id": 77}) as upload:
        output = run("--chat", "@chutye", "--file", str(video), "--duration", "8", "--silent")
    method, files = upload.call_args.args
    assert method == "sendVideoNote"
    assert files == {"video_note": ("circle.mp4", video.read_bytes(), "video/mp4")}
    assert upload.call_args.kwargs == {"chat_id": "@chutye", "length": 640, "disable_notification": True, "duration": 8}
    assert "сообщение 77" in output


def test_numeric_chat_ids_are_numbers(video):
    with patch("market.telegram.upload", return_value={"message_id": 1}) as upload:
        run("--chat", "-1001234567890", "--file", str(video))
    assert upload.call_args.kwargs["chat_id"] == -1001234567890


def test_dry_run_sends_nothing(video):
    with patch("market.telegram.upload") as upload:
        output = run("--chat", "@chutye", "--file", str(video), "--dry-run")
    assert not upload.called and "Ничего не отправлено" in output


@pytest.mark.parametrize("args, message", [
    (["--chat", "chutye"], "@имя_канала"),
    (["--chat", "@chutye", "--duration", "61"], "до 60 секунд"),
])
def test_bad_arguments_are_refused(video, args, message):
    with patch("market.telegram.upload") as upload, pytest.raises(CommandError, match=message):
        run(*args, "--file", str(video))
    assert not upload.called


def test_missing_or_wrong_file_is_refused(tmp_path):
    with pytest.raises(CommandError, match="Нет файла"):
        run("--chat", "@chutye", "--file", str(tmp_path / "nope.mp4"))
    gif = tmp_path / "circle.gif"
    gif.write_bytes(b"GIF89a")
    with pytest.raises(CommandError, match="Нужен MP4"):
        run("--chat", "@chutye", "--file", str(gif))


def test_telegram_refusal_explains_the_admin_right(video):
    with patch("market.telegram.upload", side_effect=TelegramError("Telegram отклонил запрос.", status=403)), \
         pytest.raises(CommandError, match="админом канала"):
        run("--chat", "@chutye", "--file", str(video))


def test_uploads_get_time_to_send_a_big_file(tmp_path, settings):
    """The connect timeout also bounds sending the body: a few seconds are not enough for a video of several MB,
    while small uploads keep failing fast when Telegram is unreachable."""
    from market import telegram
    settings.TELEGRAM_BOT_TOKEN = "1:T"
    big = tmp_path / "big.mp4"
    big.write_bytes(b"0" * (3_400 * 1024))
    with patch("market.telegram.session") as session:
        session.return_value.post.return_value.ok = True
        session.return_value.post.return_value.json.return_value = {"ok": True, "result": {"message_id": 5}}
        run("--chat", "@chutye", "--file", str(big))
    connect, read = session.return_value.post.call_args.kwargs["timeout"]
    assert 12 < connect < 15 and read == 60
    assert telegram.upload_timeout({"photo": ("a.jpg", b"x" * 1000)}) == (telegram.UPLOAD_CONNECT_TIMEOUT, 60)
    assert telegram.upload_timeout({"v": ("v.mp4", b"x" * (100 * 1024 * 1024))})[0] == telegram.UPLOAD_SEND_MAX
