import io
import zipfile

import pytest

from app.services.attachments import MAX_BYTES, file_path, sniff_image_type
from app.models import Attachment

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
GIF = b"GIF89a" + b"\x00" * 64
WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\x00" * 64


@pytest.mark.parametrize(
    "data, expected",
    [(PNG, "image/png"), (JPG, "image/jpeg"), (GIF, "image/gif"), (WEBP, "image/webp"),
     (b"<svg xmlns='http://www.w3.org/2000/svg'>", None), (b"%PDF-1.7", None), (b"", None)],
)
def test_sniff(data, expected):
    assert sniff_image_type(data[:16]) == expected


def _new_entry(client, title="이미지 기록"):
    return client.post("/api/entries", json={"title": title}).json()["id"]


def test_api_upload_view_delete(auth_client, db):
    entry_id = _new_entry(auth_client)
    res = auth_client.post(
        f"/api/entries/{entry_id}/attachments",
        files=[("files", ("에러 화면.png", PNG, "image/png")), ("files", ("b.jpg", JPG, "image/jpeg"))],
    )
    assert res.status_code == 201, res.text
    atts = res.json()["attachments"]
    assert [a["content_type"] for a in atts] == ["image/png", "image/jpeg"]
    assert atts[0]["original_name"] == "에러 화면.png" and atts[0]["size"] == len(PNG)

    img = auth_client.get(atts[0]["url"])
    assert img.status_code == 200 and img.content == PNG
    assert img.headers["content-type"] == "image/png"
    assert img.headers["x-content-type-options"] == "nosniff"

    stored = db.get(Attachment, atts[0]["id"])
    path = file_path(stored)
    assert path.exists() and path.name.endswith(".png") and "에러" not in path.name

    assert auth_client.delete(f"/api/attachments/{atts[0]['id']}").status_code == 204
    assert not path.exists()
    assert len(auth_client.get(f"/api/entries/{entry_id}").json()["attachments"]) == 1


@pytest.mark.parametrize(
    "name, data, msg",
    [
        ("fake.png", b"<html>not an image</html>", "png, jpg, gif, webp"),
        ("big.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * MAX_BYTES, "5MB"),
        ("empty.png", b"", "빈 파일"),
    ],
)
def test_api_rejects_bad_files_and_saves_nothing(auth_client, name, data, msg):
    entry_id = _new_entry(auth_client)
    res = auth_client.post(
        f"/api/entries/{entry_id}/attachments",
        files=[("files", ("ok.png", PNG, "image/png")), ("files", (name, data, "image/png"))],
    )
    assert res.status_code == 400 and msg in res.json()["detail"]
    assert auth_client.get(f"/api/entries/{entry_id}").json()["attachments"] == []


def test_max_images_per_entry(auth_client):
    entry_id = _new_entry(auth_client)
    files = [("files", (f"{i}.png", PNG, "image/png")) for i in range(11)]
    res = auth_client.post(f"/api/entries/{entry_id}/attachments", files=files)
    assert res.status_code == 400 and "10장" in res.json()["detail"]


def test_images_require_login(auth_client, client):
    entry_id = _new_entry(auth_client)
    att = auth_client.post(
        f"/api/entries/{entry_id}/attachments", files=[("files", ("a.png", PNG, "image/png"))]
    ).json()["attachments"][0]
    auth_client.cookies.clear()
    res = auth_client.get(att["url"], follow_redirects=False)
    assert res.status_code == 303 and res.headers["location"].startswith("/login")


def test_form_upload_on_create_and_remove_on_edit(auth_client, db):
    res = auth_client.post(
        "/entries/new",
        data={"title": "폼 이미지"},
        files=[("images", ("cap.png", PNG, "image/png")), ("images", ("cap2.gif", GIF, "image/gif"))],
        follow_redirects=False,
    )
    assert res.status_code == 303
    url = res.headers["location"]
    entry_id = int(url.rsplit("/", 1)[1])
    page = auth_client.get(url).text
    assert "에러 화면" in page and page.count('src="/attachments/') == 2

    atts = auth_client.get(f"/api/entries/{entry_id}").json()["attachments"]
    first_path = file_path(db.get(Attachment, atts[0]["id"]))
    edit = auth_client.get(url + "/edit").text
    assert f'name="remove_attachment" value="{atts[0]["id"]}"' in edit

    res = auth_client.post(
        url + "/edit",
        data={"title": "폼 이미지", "remove_attachment": str(atts[0]["id"])},
        files=[("images", ("new.webp", WEBP, "image/webp"))],
        follow_redirects=False,
    )
    assert res.status_code == 303
    names = [a["original_name"] for a in auth_client.get(f"/api/entries/{entry_id}").json()["attachments"]]
    assert names == ["cap2.gif", "new.webp"]
    assert not first_path.exists()


def test_form_rejects_non_image_and_keeps_text(auth_client):
    res = auth_client.post(
        "/entries/new",
        data={"title": "남는 제목", "symptom": "남는 증상"},
        files=[("images", ("x.png", b"not image", "image/png"))],
    )
    assert res.status_code == 400
    assert "png, jpg, gif, webp" in res.text and "남는 증상" in res.text
    assert auth_client.get("/api/entries").json()["total"] == 0


def test_empty_file_input_is_ignored(auth_client):
    res = auth_client.post(
        "/entries/new",
        data={"title": "이미지 없음"},
        files=[("images", ("", b"", "application/octet-stream"))],
        follow_redirects=False,
    )
    assert res.status_code == 303


def test_deleting_entry_removes_files(auth_client, db):
    entry_id = _new_entry(auth_client)
    att = auth_client.post(
        f"/api/entries/{entry_id}/attachments", files=[("files", ("a.png", PNG, "image/png"))]
    ).json()["attachments"][0]
    path = file_path(db.get(Attachment, att["id"]))
    assert path.exists()
    auth_client.delete(f"/api/entries/{entry_id}")
    assert not path.exists()


def test_export_includes_images(auth_client):
    entry_id = _new_entry(auth_client, "이미지 내보내기")
    auth_client.post(
        f"/api/entries/{entry_id}/attachments", files=[("files", ("[캡처].png", PNG, "image/png"))]
    )
    with zipfile.ZipFile(io.BytesIO(auth_client.get("/export.zip").content)) as zf:
        names = zf.namelist()
        md = zf.read("404-yeonseo/0001-이미지-내보내기.md").decode()
        image_names = [n for n in names if "/attachments/0001/" in n]
        assert len(image_names) == 1 and zf.read(image_names[0]) == PNG
    rel = image_names[0].removeprefix("404-yeonseo/")
    assert f"## 에러 화면\n\n![캡처.png]({rel})" in md
