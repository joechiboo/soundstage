"""字幕上傳：檔案收集、request body、授權範圍。不碰網路。"""

import pytest

from soundstage.errors import InputFileError, UploadError
from soundstage.upload import auth, uploader, youtube


def _write(path, text="1\n00:00:01,000 --> 00:00:02,000\nhi\n"):
    path.write_text(text, encoding="utf-8")
    return path


def test_language_comes_from_filename(tmp_path):
    _write(tmp_path / "zh-TW.srt")
    _write(tmp_path / "ja.srt")
    (tmp_path / "notes.txt").write_text("不是字幕", encoding="utf-8")

    found = uploader.collect_caption_files([tmp_path])

    assert [language for language, _ in found] == ["ja", "zh-TW"]


def test_duplicate_language_rejected(tmp_path):
    _write(tmp_path / "en.srt")
    _write(tmp_path / "en.vtt")

    with pytest.raises(InputFileError, match="en"):
        uploader.collect_caption_files([tmp_path])


def test_missing_path_and_empty_folder(tmp_path):
    with pytest.raises(InputFileError):
        uploader.collect_caption_files([tmp_path / "nope.srt"])
    with pytest.raises(InputFileError):
        uploader.collect_caption_files([tmp_path])


def test_caption_body():
    body = youtube.build_caption_body("abcdefghijk", "ko")

    assert body["snippet"] == {
        "videoId": "abcdefghijk",
        "language": "ko",
        "name": "",
        "isDraft": False,
    }


def test_captions_request_wider_scope_and_report_progress(tmp_path, monkeypatch):
    _write(tmp_path / "en.srt")
    _write(tmp_path / "ja.srt")
    asked = {}

    def fake_credentials(config_dir, **kwargs):
        asked.update(kwargs)
        return object()

    sent = []
    monkeypatch.setattr(uploader, "get_credentials", fake_credentials)
    monkeypatch.setattr(
        uploader, "insert_caption", lambda cred, vid, lang, path: sent.append((vid, lang))
    )

    done = uploader.upload_captions("abcdefghijk", [tmp_path], config_dir=tmp_path)

    assert done == ["en", "ja"]
    assert sent == [("abcdefghijk", "en"), ("abcdefghijk", "ja")]
    assert asked["scopes"] == auth.CAPTION_SCOPES


def test_partial_failure_names_what_finished(tmp_path, monkeypatch):
    _write(tmp_path / "en.srt")
    _write(tmp_path / "ja.srt")
    monkeypatch.setattr(uploader, "get_credentials", lambda *a, **k: object())

    def flaky(cred, vid, lang, path):
        if lang == "ja":
            raise UploadError("quotaExceeded")

    monkeypatch.setattr(uploader, "insert_caption", flaky)

    with pytest.raises(UploadError, match="已完成：en"):
        uploader.upload_captions("abcdefghijk", [tmp_path], config_dir=tmp_path)


def test_cached_token_without_caption_scope_triggers_reauth(tmp_path, monkeypatch):
    class Cached:
        valid = True
        expired = False
        refresh_token = "rt"
        scopes = list(auth.SCOPES)

    class Fresh(Cached):
        def to_json(self):
            return "{}"

    asked = {}

    def fake_flow(config_dir, **kwargs):
        asked.update(kwargs)
        return Fresh()

    monkeypatch.setattr(auth, "load_cached_credentials", lambda _: Cached())
    monkeypatch.setattr(auth, "_run_flow", fake_flow)

    result = auth.get_credentials(tmp_path, scopes=auth.CAPTION_SCOPES)

    assert isinstance(result, Fresh)
    assert set(asked["scopes"]) == set(auth.CAPTION_SCOPES)
