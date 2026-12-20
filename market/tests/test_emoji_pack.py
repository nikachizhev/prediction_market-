"""`emoji_pack`: a folder of pictures becomes the bot's custom emoji pack. Telegram is always mocked."""
import io
import json
from io import StringIO
from unittest.mock import patch

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from PIL import Image

from market.telegram import TelegramError

pytestmark = pytest.mark.usefixtures("bot_name")


@pytest.fixture
def bot_name():
    with override_settings(TELEGRAM_BOT_USERNAME="PredBot", TELEGRAM_BOT_TOKEN="1:T"):
        yield


def pictures(folder, count, size=(100, 100)):
    folder.mkdir(exist_ok=True)
    for i in range(count):
        Image.new("RGBA", size, (i, 10, 20, 255)).save(folder / f"{i:03d}.png")
    return folder


def run(*args):
    out = StringIO()
    call_command("emoji_pack", *args, stdout=out)
    return out.getvalue()


@pytest.fixture
def no_pack():
    with patch("market.telegram.api", side_effect=TelegramError("Bad Request: STICKERSET_INVALID", status=400)) as api:
        yield api


def test_creates_the_pack_in_one_request(tmp_path, no_pack):
    folder = pictures(tmp_path / "emoji", 3)
    (folder / "README.txt").write_text("000.png — ✅\n001.png — ❌\n", encoding="utf-8")
    with patch("market.telegram.upload", return_value=True) as upload:
        output = run("--owner", "42", "--name", "chutye", "--title", "Чутьё", "--dir", str(folder),
                     "--map", str(folder / "README.txt"))
    (method, files), kwargs = upload.call_args.args, upload.call_args.kwargs
    assert method == "createNewStickerSet" and list(files) == ["e0", "e1", "e2"]
    assert kwargs["user_id"] == 42 and kwargs["name"] == "chutye_by_PredBot" and kwargs["title"] == "Чутьё"
    assert kwargs["sticker_type"] == "custom_emoji"
    assert [s["emoji_list"] for s in kwargs["stickers"]] == [["✅"], ["❌"], ["🔮"]]
    assert kwargs["stickers"][0] == {"sticker": "attach://e0", "format": "static", "emoji_list": ["✅"]}
    assert "https://t.me/addemoji/chutye_by_PredBot" in output


def test_more_than_fifty_go_on_one_by_one(tmp_path, no_pack):
    folder = pictures(tmp_path / "mosaic", 53)
    with patch("market.telegram.upload", return_value=True) as upload:
        run("--owner", "42", "--name", "chutye_orb", "--dir", str(folder))
    methods = [c.args[0] for c in upload.call_args_list]
    assert methods == ["createNewStickerSet"] + ["addStickerToSet"] * 3
    assert len(upload.call_args_list[0].args[1]) == 50
    last = upload.call_args_list[-1]
    assert last.kwargs["name"] == "chutye_orb_by_PredBot" and last.kwargs["sticker"]["sticker"] == "attach://e0"
    assert last.args[1]["e0"][0] == "052.png"


def test_other_sizes_are_fitted_to_a_100_square(tmp_path, no_pack):
    folder = pictures(tmp_path / "big", 1, size=(400, 200))
    with patch("market.telegram.upload", return_value=True) as upload:
        run("--owner", "42", "--name", "big", "--dir", str(folder), "--pixel")
    data = upload.call_args.args[1]["e0"][1]
    img = Image.open(io.BytesIO(data))
    assert img.size == (100, 100) and img.getpixel((50, 10))[3] == 0 and img.getpixel((50, 50))[3] == 255


def test_existing_pack_needs_add_and_add_appends(tmp_path):
    folder = pictures(tmp_path / "emoji", 2)
    with patch("market.telegram.api", return_value={"name": "chutye_by_PredBot"}), \
         patch("market.telegram.upload", return_value=True) as upload:
        with pytest.raises(CommandError, match="--add"):
            run("--owner", "42", "--name", "chutye", "--dir", str(folder))
        assert not upload.called
        run("--owner", "42", "--name", "chutye_by_PredBot", "--dir", str(folder), "--add")
    assert [c.args[0] for c in upload.call_args_list] == ["addStickerToSet", "addStickerToSet"]


def test_add_to_a_missing_pack_is_refused(tmp_path, no_pack):
    with pytest.raises(CommandError, match="нет"):
        run("--owner", "42", "--name", "chutye", "--dir", str(pictures(tmp_path / "e", 1)), "--add")


def test_dry_run_lists_and_sends_nothing(tmp_path, no_pack):
    with patch("market.telegram.upload") as upload:
        output = run("--owner", "42", "--name", "chutye", "--dir", str(pictures(tmp_path / "e", 2)), "--dry-run")
    assert not upload.called and "000.png — 🔮" in output and "Ничего не отправлено" in output


@pytest.mark.parametrize("name", ["9lives", "chu__tye", "чутьё", "_x"])
def test_bad_names_are_refused(tmp_path, no_pack, name):
    with pytest.raises(CommandError, match="латиница"):
        run("--owner", "42", "--name", name, "--dir", str(pictures(tmp_path / "e", 1)))


def test_telegram_refusal_says_what_to_check(tmp_path, no_pack):
    with patch("market.telegram.upload", side_effect=TelegramError("Bad Request: USER_ID_INVALID", status=400)), \
         pytest.raises(CommandError, match="написать боту"):
        run("--owner", "42", "--name", "chutye", "--dir", str(pictures(tmp_path / "e", 1)))


def test_the_payload_survives_multipart_encoding(tmp_path, no_pack):
    """telegram.upload sends lists and dicts as JSON strings, as the Bot API wants in form data."""
    folder = pictures(tmp_path / "e", 1)
    with patch("market.telegram.session") as session:
        session.return_value.post.return_value.json.return_value = {"ok": True, "result": True}
        session.return_value.post.return_value.ok = True
        run("--owner", "42", "--name", "chutye", "--dir", str(folder))
    form = session.return_value.post.call_args.kwargs["data"]
    assert json.loads(form["stickers"])[0]["sticker"] == "attach://e0" and form["sticker_type"] == "custom_emoji"
