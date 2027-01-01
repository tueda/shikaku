import io
import zipfile
from collections.abc import Iterator
from email.message import Message
from http import HTTPStatus
from unittest.mock import Mock, call
from urllib.error import HTTPError

import pytest

import shikaku.loader


@pytest.fixture
def mock_urlopen(monkeypatch: pytest.MonkeyPatch) -> Iterator[Mock]:
    shikaku.loader._download.cache_clear()
    mock = Mock(side_effect=AssertionError("Unexpected download"))
    monkeypatch.setattr(shikaku.loader.urllib.request, "urlopen", mock)
    try:
        yield mock
    finally:
        shikaku.loader._download.cache_clear()


def _zip_response(files: dict[str, bytes]) -> io.BytesIO:
    response = io.BytesIO()
    with zipfile.ZipFile(response, "w") as archive:
        for name, contents in files.items():
            archive.writestr(name, contents)
    response.seek(0)
    return response


def test_download_rejects_unsupported_scheme(mock_urlopen: Mock) -> None:
    with pytest.raises(ValueError, match="URL must start with"):
        shikaku.loader._download("file:///tmp/test.txt")


def test_remove_annotations() -> None:
    s1 = """\
題名
著者名

-----
【テキスト中に現れる記号について】

-----
［＃３字下げ］今日は昨日の｜明日《あした》です。

底本：「書籍名」
底本の親本：「書籍名」
"""
    s2 = """今日は昨日の明日です。"""
    assert shikaku.loader._remove_annotations(s1) == s2


def test_remove_annotations_without_legend() -> None:
    s1 = """\
題名
著者名

　遠回りをしなければ、そのぶん早く着く。

底本：「書籍名」
底本の親本：「書籍名」
"""
    s2 = """遠回りをしなければ、そのぶん早く着く。"""
    assert shikaku.loader._remove_annotations(s1) == s2


def test_remove_annotations_without_source_edition() -> None:
    s1 = """\
題名
著者名

　裏を返せば、それは表だ。

［＃本文終わり］
終わりの始まり。
"""
    s2 = """裏を返せば、それは表だ。"""
    assert shikaku.loader._remove_annotations(s1) == s2


def test_load_aozorabunko_card_url_from_mirror(mock_urlopen: Mock) -> None:
    url = "https://www.aozora.gr.jp/cards/000035/card1567.html"
    text = "題名\n著者名\n\n走《はし》れメロス"
    mock_urlopen.side_effect = [io.BytesIO(text.encode("shift-jis"))]

    assert shikaku.loader.load_aozorabunko(url) == "走れメロス"
    assert shikaku.loader.load_aozorabunko(url, raw=True) == text
    assert shikaku.loader.load_aozorabunko(author_id=35, work_id=1567, raw=True) == text
    mock_urlopen.assert_called_once()


def test_load_aozorabunko_card_url_from_zip(mock_urlopen: Mock) -> None:
    url = "https://www.aozora.gr.jp/cards/999999/card9999.html"
    text = "相対性理論"
    mock_urlopen.side_effect = [
        io.BytesIO(b'<a href="./files/9999_txt_123.zip">text</a>'),
        _zip_response({"work.txt": text.encode("shift-jis")}),
    ]

    assert shikaku.loader.load_aozorabunko(url) == text
    assert mock_urlopen.call_args_list == [
        call(url),
        call("https://www.aozora.gr.jp/cards/999999/files/9999_txt_123.zip"),
    ]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/cards/000035/card1567.html",
        "https://www.aozora.gr.jp/cards/000035/files/1567.zip",
    ],
)
def test_load_aozorabunko_invalid_card_url(mock_urlopen: Mock, url: str) -> None:
    with pytest.raises(ValueError, match="card URL"):
        shikaku.loader.load_aozorabunko(url)
    mock_urlopen.assert_not_called()


def test_load_aozorabunko_invalid_arguments(mock_urlopen: Mock) -> None:
    url = "https://www.aozora.gr.jp/cards/000035/card1567.html"
    with pytest.raises(TypeError, match="Omit work_id"):
        shikaku.loader.load_aozorabunko(url, 1567)  # ty: ignore[invalid-argument-type]
    with pytest.raises(TypeError, match="requires a work_id"):
        shikaku.loader.load_aozorabunko(35)  # ty: ignore[invalid-argument-type]
    mock_urlopen.assert_not_called()


def test_load_aozorabunko_missing_card(mock_urlopen: Mock) -> None:
    url = "https://www.aozora.gr.jp/cards/001092/card59835.html"
    error = HTTPError(url, HTTPStatus.NOT_FOUND, "Not Found", Message(), io.BytesIO())
    mock_urlopen.side_effect = error

    with pytest.raises(HTTPError, match="Not Found") as exc_info:
        shikaku.loader.load_aozorabunko(1092, 59835)

    mock_urlopen.assert_called_once_with(url)
    assert exc_info.value is error
    message = str(exc_info.value)
    assert url in message
    assert "author_id=1092" in message
    assert "work_id=59835" in message


def test_load_aozorabunko_from_zip(mock_urlopen: Mock) -> None:
    card_html = b'<a href="./files/999999_ruby_9999.zip">999999_ruby_9999.zip</a>.zip'
    text = "走れメロス"
    mock_urlopen.side_effect = [
        io.BytesIO(card_html),
        _zip_response(
            {"readme.md": b"Ignore this file", "work.txt": text.encode("shift-jis")}
        ),
    ]
    assert shikaku.loader.load_aozorabunko(999999, 9999, raw=True) == text
    assert shikaku.loader.load_aozorabunko(999999, 9999, raw=True) == text
    assert mock_urlopen.call_args_list == [
        call("https://www.aozora.gr.jp/cards/999999/card9999.html"),
        call("https://www.aozora.gr.jp/cards/999999/files/999999_ruby_9999.zip"),
    ]


def test_load_aozorabunko_from_zip_without_ruby(mock_urlopen: Mock) -> None:
    # See: https://github.com/tueda/shikaku/issues/2
    card_html = b'<a href="./files/999999_txt_9999.zip">999999_txt_9999.zip</a>.zip'
    text = "相対性理論"
    mock_urlopen.side_effect = [
        io.BytesIO(card_html),
        _zip_response(
            {"readme.md": b"Ignore this file", "work.txt": text.encode("shift-jis")}
        ),
    ]
    assert shikaku.loader.load_aozorabunko(999999, 9999, raw=True) == text
    assert shikaku.loader.load_aozorabunko(999999, 9999, raw=True) == text
    assert mock_urlopen.call_args_list == [
        call("https://www.aozora.gr.jp/cards/999999/card9999.html"),
        call("https://www.aozora.gr.jp/cards/999999/files/999999_txt_9999.zip"),
    ]


def test_load_aozorabunko_without_zip_link(mock_urlopen: Mock) -> None:
    # For example: https://www.aozora.gr.jp/cards/000019/card2247.html
    mock_urlopen.side_effect = [io.BytesIO(b"No ZIP archive")]
    with pytest.raises(
        shikaku.loader.AozoraBunkoFileError, match="ZIP file not detected"
    ):
        shikaku.loader.load_aozorabunko(999999, 9999)
    mock_urlopen.assert_called_once_with(
        "https://www.aozora.gr.jp/cards/999999/card9999.html"
    )


def test_load_aozorabunko_from_mirror(mock_urlopen: Mock) -> None:
    text = "走れメロス"
    mock_urlopen.side_effect = [io.BytesIO(text.encode("shift-jis"))]
    assert shikaku.loader.load_aozorabunko(35, 1567, raw=True) == text
    assert shikaku.loader.load_aozorabunko(35, 1567, raw=True) == text
    mock_urlopen.assert_called_once_with(
        "https://raw.githubusercontent.com/aozorahack/aozorabunko_text/"
        "refs/heads/master/cards/000035/files/1567_ruby_4948/1567_ruby_4948.txt",
    )
