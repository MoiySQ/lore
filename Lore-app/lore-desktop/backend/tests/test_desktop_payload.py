from __future__ import annotations

from io import BytesIO

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app import desktop_app
from app.doc_extract import extract_text


def test_exported_pages_share_auth_without_locking_learning_data(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    for name in ("index.html", "courses.html", "settings/providers.html", "courses.txt",
                 "_next/static/chunks/app.js", "api/missing.html"):
        file = ui / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(name, encoding="utf-8")
    (tmp_path / "outside.html").write_text("private", encoding="utf-8")
    monkeypatch.setattr(desktop_app, "DESKTOP_TOKEN", "window-token")
    app = FastAPI()
    app.add_middleware(desktop_app.DesktopScope, ui_dir=ui)
    app.get("/api/health")(desktop_app.health)
    with TestClient(app) as client:
        for url in ("/", "/courses", "/api/health", "/_next/static/chunks/app.js"):
            assert client.get(url).status_code == 403
        client.headers["x-lore-desktop"] = "window-token"
        assert client.get("/api/health").json()["shared"]
        assert client.get("/api/missing").status_code == 404
        monkeypatch.setattr(desktop_app.webdav_sync, "begin", lambda *_: False)
        assert client.get("/api/health").status_code == 409
        assert client.get("/").text == "index.html"
        assert client.get("/courses?subject=math").text == "courses.html"
        assert client.get("/courses.txt?_rsc=test").text == "courses.txt"
        assert client.get("/settings/providers").text == "settings/providers.html"
        assert client.get("/%2e%2e/outside").status_code == 404
        assert client.get("/missing").status_code == 404
        assert client.post("/courses").status_code == 405
        assert client.get("/courses").headers["cache-control"] == "no-cache"
        assert "immutable" in client.get("/_next/static/chunks/app.js").headers["cache-control"]


def _pdf(*texts: str, password: str | None = None) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    for text in texts:
        page = writer.add_blank_page(width=300, height=300)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 200 Td ({text}) Tj ET".encode("ascii"))
        page.replace_contents(stream)
    if password:
        writer.encrypt(password, algorithm="RC4-128")
    data = BytesIO()
    writer.write(data)
    return data.getvalue()


def test_pdf_text_and_invalid_attachments():
    data = _pdf("Lesson one", "Lesson two")
    assert extract_text("课件.pdf", data) == "--- Page 1 ---\nLesson one\n\n--- Page 2 ---\nLesson two"
    assert "已截断" in extract_text("课件.pdf", data, 20)
    with pytest.raises(RuntimeError, match="已加密"):
        extract_text("locked.pdf", _pdf("protected", password="test"))
    with pytest.raises(ValueError, match="未解析出文本"):
        extract_text("blank.pdf", _pdf(""))
    with pytest.raises(RuntimeError, match="PDF 解析失败"):
        extract_text("invalid.pdf", b"broken")
