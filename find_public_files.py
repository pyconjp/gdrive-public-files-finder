"""PyCon JPの共有ドライブ内にある公開ファイルの一覧を取得し、各共有ドライブのルートにスプレッドシートを自動生成・更新する。

仕様:
  - 目的: 共有ドライブ内の「リンクを知っている全員」等（visibility が anyoneCanFind / anyoneWithLink）のオブジェクトを検出する。
  - 認証: サービスアカウントを最小スコープ（drive.readonly / drive.file）で使用する。
      1. 環境変数 GOOGLE_SERVICE_ACCOUNT_KEY に鍵JSON文字列があればそれを使用する（GitHub Actions 想定）。
      2. 未設定時は ADC（gcloud auth application-default login --impersonate-service-account=... 等）を使用する（ローカル想定）。
  - 対象: 認証したアカウントがアクセスできる全共有ドライブ（drives().list() で名前順に自動列挙）。
  - 出力: 各共有ドライブのルートに「公開ファイル一覧（自動生成）」スプレッドシートを自動生成（既存があれば再利用）し、
    「公開ファイル一覧」シートを最新の結果で上書きする。
      - 列: ID / 名前 / URL / 種類 / 最終更新（JST） / 更新日時（JST）
      - 数式インジェクション防止のため RAW で書き込む。
      - ゴミ箱内にある出力用スプレッドシートは再利用対象から除外する（trashed = false）。
  - ログ: 公開リポジトリでの情報漏えい防止のため、共有ドライブ名と件数・HTTP/API ステータスコード・例外型名のみを出力し、
    シークレット・ファイル名・ID・URL・例外本文は出力しない。
  - 実行オプション: --dry-run を指定すると、スプレッドシートの作成・更新を行わず、検出件数と予定操作のみ出力する。
  - 終了コード: 全ドライブ成功（または対象ドライブ 0 件）なら 0、認証失敗やいずれかのドライブでエラーが発生したら 1。
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime
from random import random
from zoneinfo import ZoneInfo

import google.auth
import gspread
from google.auth.exceptions import DefaultCredentialsError
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from gspread.exceptions import APIError, WorksheetNotFound

# サービスアカウント用の最小スコープ
SA_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
]

SA_KEY_ENV = "GOOGLE_SERVICE_ACCOUNT_KEY"
REPORT_SPREADSHEET_NAME = "公開ファイル一覧（自動生成）"
WORKSHEET_NAME = "公開ファイル一覧"
SPREADSHEET_MIME = "application/vnd.google-apps.spreadsheet"
JST = ZoneInfo("Asia/Tokyo")

# Google Driveのファイルから取得する情報
# https://developers.google.com/drive/api/reference/rest/v3/files
FILE_FIELDS = {
    "id": "ID",
    "name": "名前",
    "webViewLink": "URL",
    "mimeType": "種類",
    "modifiedTime": "最終更新",
}

# MIMEタイプと日本語名の対応表
# https://developers.google.com/drive/api/guides/mime-types?hl=ja
MIME_TYPES = {
    "application/vnd.google-apps.document": "Googleドキュメント",
    "application/vnd.google-apps.drive-sdk": "サードパーティのショートカット",
    "application/vnd.google-apps.drawing": "Google図形描画",
    "application/vnd.google-apps.file": "Googleドライブファイル",
    "application/vnd.google-apps.folder": "Googleドライブフォルダ",
    "application/vnd.google-apps.form": "Googleフォーム",
    "application/vnd.google-apps.fusiontable": "Google Fusion Tables",
    "application/vnd.google-apps.jam": "Google Jamboard",
    "application/vnd.google-apps.mail-layout": "メールのレイアウト",
    "application/vnd.google-apps.map": "Googleマイマップ",
    "application/vnd.google-apps.photo": "Googleフォト",
    "application/vnd.google-apps.presentation": "Googleスライド",
    "application/vnd.google-apps.script": "Google Apps Script",
    "application/vnd.google-apps.shortcut": "ショートカット",
    "application/vnd.google-apps.site": "Googleサイト",
    "application/vnd.google-apps.spreadsheet": "Googleスプレッドシート",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "MS Word",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "MS PowerPoint",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "MS Excel",
    "application/vnd.ms-excel": "MS Excel",
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "application/pdf": "PDF",
}


def get_service_account_credentials():
    """環境変数のサービスアカウント鍵JSON、またはADC（権限借用等）からクレデンシャルを返す"""
    raw_key = os.environ.get(SA_KEY_ENV)
    if raw_key:
        try:
            info = json.loads(raw_key)
            if not isinstance(info, dict):
                raise TypeError("JSON object expected")
            return service_account.Credentials.from_service_account_info(
                info, scopes=SA_SCOPES
            )
        except json.JSONDecodeError, ValueError, TypeError:
            raise ValueError(f"環境変数 {SA_KEY_ENV} の形式が不正です") from None

    try:
        creds, _ = google.auth.default(scopes=SA_SCOPES)
        return creds
    except DefaultCredentialsError:
        raise RuntimeError(
            f"認証情報が見つかりません。環境変数 {SA_KEY_ENV} を設定するか、"
            "gcloud auth application-default login --impersonate-service-account=... を実行してください。"
        ) from None


def list_shared_drives(service) -> list[dict]:
    """アクセス可能な共有ドライブの一覧を名前順で返す"""
    drives = []
    page_token = None

    while True:
        response = (
            service.drives()
            .list(
                pageSize=100,
                fields="nextPageToken, drives(id, name)",
                pageToken=page_token,
            )
            .execute()
        )
        drives.extend(response.get("drives", []))
        page_token = response.get("nextPageToken")
        if page_token is None:
            break

    return sorted(drives, key=lambda d: d.get("name", ""))


def search_public_files(service, drive_id: str) -> list:
    """共有ドライブ内の公開ファイルを検索する"""
    # https://developers.google.com/drive/api/guides/search-files

    results = []
    page_token = None

    # ファイルから取得するフィールド情報をFILE_FIELDSから作成する
    # https://developers.google.com/drive/api/reference/rest/v3/files
    file_fields = ", ".join(FILE_FIELDS)
    fields = f"nextPageToken, files({file_fields})"

    # 公開ファイルのみを示す検索条件
    # https://developers.google.com/drive/api/guides/ref-search-terms
    query = "visibility = 'anyoneCanFind' or visibility = 'anyoneWithLink'"

    while True:
        # ファイルの一覧を取得する
        # 共有ドライブの場合はdriveId〜supportsAllDrivesの引数が必要
        # https://developers.google.com/drive/api/reference/rest/v3/files/list
        files = (
            service.files()
            .list(
                q=query,
                driveId=drive_id,
                corpora="drive",
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
                fields=fields,
                pageToken=page_token,
                pageSize=1000,
            )
            .execute()
        )
        results.extend(files.get("files", []))

        # 次のページを読み込み（空ページが返っても nextPageToken がある間は継続する）
        page_token = files.get("nextPageToken")
        if page_token is None:
            break

    return results


def find_report_spreadsheet(service, drive_id: str) -> str | None:
    """共有ドライブのルートにある出力用スプレッドシートのIDを返す（無ければNone）"""
    query = (
        f"name = '{REPORT_SPREADSHEET_NAME}' "
        f"and mimeType = '{SPREADSHEET_MIME}' "
        f"and '{drive_id}' in parents "
        "and trashed = false"
    )
    response = (
        service.files()
        .list(
            q=query,
            corpora="drive",
            driveId=drive_id,
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
            orderBy="createdTime",
            fields="files(id)",
            pageSize=10,
        )
        .execute()
    )
    files = response.get("files", [])
    return files[0]["id"] if files else None


def get_or_create_report_spreadsheet(service, drive_id: str) -> tuple[str, bool]:
    """出力用スプレッドシートを取得し、無ければ共有ドライブのルートに作成する"""
    existing_id = find_report_spreadsheet(service, drive_id)
    if existing_id is not None:
        return existing_id, False

    created = (
        service.files()
        .create(
            body={
                "name": REPORT_SPREADSHEET_NAME,
                "mimeType": SPREADSHEET_MIME,
                "parents": [drive_id],
            },
            supportsAllDrives=True,
            fields="id",
        )
        .execute()
    )
    return created["id"], True


def call_with_retry(func, *args, max_retries=5, initial_delay=5, **kwargs):
    """レート制限(429)やサーバーエラー(5xx)時に指数バックオフでリトライする"""
    for attempt in range(max_retries):
        try:
            return func(*args, **kwargs)
        except APIError as e:
            if e.code == 429 or (e.code is not None and e.code >= 500):
                delay = initial_delay * (2**attempt) + random()
                print(
                    f"リクエスト失敗 (code: {e.code})。"
                    f"{delay:.0f}秒後にリトライ ({attempt + 1}/{max_retries})"
                )
                time.sleep(delay)
            else:
                raise
    raise RuntimeError(f"リクエストが最大試行回数({max_retries})を超えました。")


def build_rows(files: list) -> list[list[str]]:
    """ファイル情報の一覧をスプレッドシート書き込み用の行リストに変換する"""
    rows = []
    for file_ in files:
        row = []
        for key in FILE_FIELDS:
            value = file_.get(key, "")
            if key == "mimeType":
                value = MIME_TYPES.get(value, value)
            elif key == "modifiedTime" and value:
                value = (
                    datetime.fromisoformat(value)
                    .astimezone(JST)
                    .strftime("%Y-%m-%d %H:%M:%S")
                )
            row.append(value)
        rows.append(row)
    return rows


def write_public_files_to_sheet(sheet, files: list, created: bool):
    """公開されているファイルの一覧をスプレッドシートに書き込む"""
    if created:
        worksheet = sheet.sheet1
        call_with_retry(worksheet.update_title, WORKSHEET_NAME)
    else:
        try:
            worksheet = sheet.worksheet(WORKSHEET_NAME)
        except WorksheetNotFound:
            worksheet = call_with_retry(
                sheet.add_worksheet,
                WORKSHEET_NAME,
                rows=1,
                cols=len(FILE_FIELDS) + 1,
            )

    headers = list(FILE_FIELDS.values())
    headers.append(f"更新日時: {datetime.now(JST):%Y-%m-%d %H:%M:%S}")
    values = [headers, *build_rows(files)]

    # 数式インジェクション防止のため value_input_option="RAW" で書き込む
    call_with_retry(worksheet.clear)
    call_with_retry(worksheet.resize, rows=len(values), cols=len(headers))
    call_with_retry(
        worksheet.update,
        values=values,
        range_name="A1",
        value_input_option="RAW",
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """コマンドライン引数を解析する"""
    parser = argparse.ArgumentParser(
        description="共有ドライブ内の公開ファイルを検索し、スプレッドシートに出力する"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="スプレッドシートの作成・更新を行わず、検出件数と予定操作のみ出力する",
    )
    return parser.parse_args(argv)


def process_shared_drives(service, gc, *, dry_run: bool = False) -> int:
    """共有ドライブごとに公開ファイルを検索し、スプレッドシートに書き込む。終了コードを返す"""
    try:
        drives = list_shared_drives(service)
    except HttpError as e:
        print(f"共有ドライブ一覧の取得に失敗しました (HTTP {e.resp.status})")
        return 1
    except Exception as e:  # noqa: BLE001 - 例外本文(URL/ID等)のログ漏えいを防ぐため型名のみ出力
        print(f"共有ドライブ一覧の取得に失敗しました ({type(e).__name__})")
        return 1

    if not drives:
        print("対象の共有ドライブがありません")
        return 0

    has_error = False
    for drive in drives:
        drive_id = drive["id"]
        name = drive.get("name", "")
        try:
            public_files = search_public_files(service, drive_id)
            if dry_run:
                existing_id = find_report_spreadsheet(service, drive_id)
                action = (
                    "既存シートを更新予定"
                    if existing_id is not None
                    else "新規シートを作成予定"
                )
                print(
                    f"{name}: 公開ファイル {len(public_files)} 件 [dry-run: {action}]"
                )
                continue

            spreadsheet_id, created = get_or_create_report_spreadsheet(
                service, drive_id
            )
            sheet = gc.open_by_key(spreadsheet_id)
            write_public_files_to_sheet(sheet, public_files, created)
            print(f"{name}: 公開ファイル {len(public_files)} 件")
        except HttpError as e:
            print(f"{name}: 処理に失敗しました (HTTP {e.resp.status})")
            has_error = True
        except APIError as e:
            print(f"{name}: 処理に失敗しました (code {e.code})")
            has_error = True
        except RuntimeError:
            print(f"{name}: 処理に失敗しました (リトライ上限超過)")
            has_error = True
        except Exception as e:  # noqa: BLE001 - 例外本文(URL/ID等)のログ漏えいを防ぐため型名のみ出力
            print(f"{name}: 処理に失敗しました ({type(e).__name__})")
            has_error = True

    return 1 if has_error else 0


def main():
    """エントリーポイント。認証・クライアント初期化を行い、終了コードでプロセスを終了する"""
    args = parse_args()
    try:
        creds = get_service_account_credentials()
    except (ValueError, RuntimeError) as e:
        print(e)
        sys.exit(1)

    service = build("drive", "v3", credentials=creds, cache_discovery=False)
    gc = gspread.authorize(creds)
    sys.exit(process_shared_drives(service, gc, dry_run=args.dry_run))


if __name__ == "__main__":
    main()
