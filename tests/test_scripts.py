"""最低限のテスト（Google APIには接続しない）"""

from unittest.mock import MagicMock

import find_public_files
import remove_public_permisson


def test_search_public_files_paginates():
    """ページングして全ての公開ファイルを返す"""
    service = MagicMock()
    service.files().list().execute.side_effect = [
        {"files": [{"id": "1"}], "nextPageToken": "next"},
        {"files": [{"id": "2"}]},
    ]

    result = find_public_files.search_public_files(service, "drive-id")

    assert result == [{"id": "1"}, {"id": "2"}]


def test_write_public_files_to_sheet_formats_row():
    """MIMEタイプを日本語名に、更新日時を読みやすい形式に変換して書き込む"""
    sheet = MagicMock()
    worksheet = sheet.worksheet.return_value
    files = [
        {
            "id": "1",
            "name": "doc",
            "webViewLink": "https://example.com",
            "mimeType": "application/pdf",
            "modifiedTime": "2026-12-01T12:34:56.789Z",
        }
    ]

    find_public_files.write_public_files_to_sheet(sheet, files)

    rows = worksheet.append_rows.call_args.args[0]
    assert rows == [["1", "doc", "https://example.com", "PDF", "2026-12-01 12:34:56"]]


def test_remove_public_permission_removes_only_anyone(monkeypatch):
    """公開列が空のファイルの、anyone権限だけを削除する"""
    sheet = MagicMock()
    sheet.worksheet.return_value.get_all_records.return_value = [
        {"ID": "keep", "名前": "残すファイル", "公開": "OK"},
        {"ID": "target", "名前": "非公開にするファイル", "公開": ""},
    ]
    service = MagicMock()
    service.permissions().list().execute.return_value = {
        "permissions": [
            {"id": "p-anyone", "type": "anyone"},
            {"id": "p-user", "type": "user"},
        ]
    }
    removed = []
    monkeypatch.setattr(
        remove_public_permisson,
        "remove_permission_by_id",
        lambda service, file_id, permission_id: removed.append(
            (file_id, permission_id)
        ),
    )

    remove_public_permisson.remove_public_permission(sheet, service)

    assert removed == [("target", "p-anyone")]


def test_get_credentials_uses_adc(monkeypatch):
    """GDRIVE_AUTH=adc のときは Application Default Credentials を使う"""
    creds = object()
    calls = []

    def fake_default(scopes):
        calls.append(scopes)
        return creds, "project"

    monkeypatch.setenv("GDRIVE_AUTH", "adc")
    monkeypatch.setattr(find_public_files.google.auth, "default", fake_default)

    assert find_public_files.get_credentials() is creds
    assert calls == [find_public_files.SCOPES]
