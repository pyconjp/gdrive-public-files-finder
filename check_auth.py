"""認証と権限の接続確認をする

確認すること:
1. 各共有ドライブにアクセスでき、ファイル一覧を取得できるか（読み取りのみ）
2. 指定したスプレッドシートに書き込めるか（--sheet-id を指定した場合のみ）

使い方:
    GDRIVE_AUTH=adc uv run python check_auth.py --sheet-id <スプレッドシートID>
"""

import argparse
from datetime import datetime

import gspread
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from find_public_files import SHARED_FOLDERS, get_credentials

CHECK_WORKSHEET = "接続確認"


def check_drive(service, name: str, drive_id: str) -> bool:
    """共有ドライブにアクセスできるかを確認する"""
    try:
        res = (
            service.files()
            .list(
                driveId=drive_id,
                corpora="drive",
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
                fields="files(id, permissionIds)",
                pageSize=10,
            )
            .execute()
        )
    except HttpError as e:
        print(f"  NG {name}: HTTP {e.resp.status}")
        return False
    files = res.get("files", [])
    with_ids = sum(1 for f in files if "permissionIds" in f)
    print(f"  OK {name}: {len(files)}件取得（permissionIdsあり: {with_ids}件）")
    return True


def check_sheet(creds, sheet_id: str) -> bool:
    """スプレッドシートに書き込めるかを確認する"""
    try:
        sheet = gspread.authorize(creds).open_by_key(sheet_id)
        try:
            worksheet = sheet.worksheet(CHECK_WORKSHEET)
        except gspread.WorksheetNotFound:
            worksheet = sheet.add_worksheet(CHECK_WORKSHEET, rows=10, cols=2)
        worksheet.update([["接続確認", str(datetime.now())]], "A1")
    except (gspread.exceptions.APIError, PermissionError) as e:
        print(f"  NG: {type(e).__name__}")
        return False
    print(f"  OK: 「{CHECK_WORKSHEET}」シートのA1:B1に書き込みました")
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sheet-id", help="書き込みを確認するスプレッドシートのID")
    args = parser.parse_args()

    creds = get_credentials()
    print(f"認証: {getattr(creds, 'service_account_email', type(creds).__name__)}")

    print("\n[1] 共有ドライブ")
    service = build("drive", "v3", credentials=creds)
    # 失敗しても全ドライブを確認するため、先に全件実行してから判定する
    results = [
        check_drive(service, name, ids[0]) for name, ids in SHARED_FOLDERS.items()
    ]
    ok = all(results)

    if args.sheet_id:
        print("\n[2] スプレッドシート")
        ok = check_sheet(creds, args.sheet_id) and ok

    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
