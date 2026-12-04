"""upload 流程：取得授權 → resumable 上傳影片 → 設定縮圖。"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from soundstage.errors import InputFileError, ThumbnailError, UploadError
from soundstage.meta import Privacy, VideoMeta
from soundstage.upload.auth import CAPTION_SCOPES, get_credentials
from soundstage.upload.youtube import (
    build_video_body,
    insert_caption,
    set_thumbnail,
    upload_video_file,
)

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "soundstage"


def upload_video(
    video_path: Path,
    meta: VideoMeta,
    *,
    privacy: Privacy | None = None,
    config_dir: Path = DEFAULT_CONFIG_DIR,
    open_browser: bool = True,
    on_progress: Callable[[float], None] | None = None,
    on_notice: Callable[[str], None] | None = None,
) -> str:
    """上傳影片到 YouTube，回傳影片 ID。

    privacy 不為 None 時覆蓋 meta.privacy（讓 CLI 可以用 --privacy 臨時切換）。
    影片上傳成功後縮圖才失敗的話，會拋 ThumbnailError（內含 video_id）。
    """
    if not video_path.is_file():
        raise InputFileError(f"找不到影片檔：{video_path}")
    if video_path.stat().st_size == 0:
        raise UploadError(f"影片檔是空的，無法上傳：{video_path}")

    thumbnail = meta.thumbnail
    if thumbnail is not None and not thumbnail.is_file():
        # 在耗時的上傳之前就先擋掉，避免傳完才發現縮圖路徑打錯
        raise InputFileError(f"找不到縮圖檔：{thumbnail}")

    credentials = get_credentials(
        config_dir, open_browser=open_browser, on_notice=on_notice
    )
    body = build_video_body(meta, privacy)

    video_id = upload_video_file(
        credentials, video_path, body, on_progress=on_progress
    )

    if thumbnail is not None:
        try:
            set_thumbnail(credentials, video_id, thumbnail)
        except UploadError as exc:
            raise ThumbnailError(video_id, str(exc)) from exc

    return video_id


CAPTION_SUFFIXES = (".srt", ".vtt", ".sbv")


def collect_caption_files(paths: list[Path]) -> list[tuple[str, Path]]:
    """把檔案與資料夾展開成 (語言代碼, 檔案) 清單。

    語言代碼取自檔名（`ja.srt` → `ja`、`zh-TW.srt` → `zh-TW`）；資料夾會收進裡面
    所有字幕檔。同一語言出現兩次會直接報錯，YouTube 不會幫你挑。
    """
    files: list[Path] = []
    for path in paths:
        if path.is_dir():
            files.extend(
                sorted(p for p in path.iterdir() if p.suffix.lower() in CAPTION_SUFFIXES)
            )
        elif path.is_file():
            files.append(path)
        else:
            raise InputFileError(f"找不到字幕檔或資料夾：{path}")

    if not files:
        raise InputFileError("沒有找到任何字幕檔（支援 .srt / .vtt / .sbv）。")

    seen: dict[str, Path] = {}
    for file in files:
        language = file.stem
        if language in seen:
            raise InputFileError(
                f"語言 {language} 有兩個字幕檔：{seen[language]} 與 {file}"
            )
        if file.stat().st_size == 0:
            raise UploadError(f"字幕檔是空的：{file}")
        seen[language] = file
    return list(seen.items())


def upload_captions(
    video_id: str,
    paths: list[Path],
    *,
    config_dir: Path = DEFAULT_CONFIG_DIR,
    open_browser: bool = True,
    on_notice: Callable[[str], None] | None = None,
    on_uploaded: Callable[[str, Path], None] | None = None,
) -> list[str]:
    """替既有影片上傳字幕軌，回傳成功的語言代碼。

    中途失敗時拋出的 UploadError 會說明哪些語言已經傳上去，重跑時只需要補剩下的。
    """
    captions = collect_caption_files(paths)  # 先驗完檔案再碰授權
    credentials = get_credentials(
        config_dir, open_browser=open_browser, on_notice=on_notice, scopes=CAPTION_SCOPES
    )

    done: list[str] = []
    for language, file in captions:
        try:
            insert_caption(credentials, video_id, language, file)
        except UploadError as exc:
            finished = "、".join(done) if done else "無"
            raise UploadError(f"字幕 {language}（{file.name}）上傳失敗，已完成：{finished}\n{exc}") from exc
        done.append(language)
        if on_uploaded is not None:
            on_uploaded(language, file)
    return done
