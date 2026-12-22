"""権限階層の判定方針を検証する（読み取りのみ。権限の変更は行わない）

検証すること:
1. 共有ドライブ内のファイルで、files.list が permissionIds を返すか
2. 「自分の permissionIds − 親の permissionIds」で判定した大元が、
   permissions.list の permissionDetails.inherited による判定と一致するか

使い方:
    uv run python verify_permission_ids.py "PyCon JP Association" --samples 20
"""

import argparse
import random

from googleapiclient.discovery import build

from find_public_files import SHARED_FOLDERS, get_credentials

FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"


def list_all_items(service, drive_id: str) -> list[dict]:
    """共有ドライブ内の全ファイル・フォルダを検索で一括取得する"""
    items = []
    page_token = None
    while True:
        res = (
            service.files()
            .list(
                q="trashed = false",
                driveId=drive_id,
                corpora="drive",
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
                fields="nextPageToken, files(id, name, mimeType, parents, permissionIds)",
                pageToken=page_token,
                pageSize=1000,
            )
            .execute()
        )
        items.extend(res.get("files", []))
        print(f"  取得済み: {len(items)}件")
        page_token = res.get("nextPageToken")
        if page_token is None:
            return items


def list_permissions(service, file_id: str) -> list[dict]:
    """ファイル（または共有ドライブ）の権限を継承情報つきで取得する"""
    permissions = []
    page_token = None
    while True:
        res = (
            service.permissions()
            .list(
                fileId=file_id,
                supportsAllDrives=True,
                fields="nextPageToken, permissions(id, type, role, permissionDetails)",
                pageToken=page_token,
                pageSize=100,
            )
            .execute()
        )
        permissions.extend(res.get("permissions", []))
        page_token = res.get("nextPageToken")
        if page_token is None:
            return permissions


def diff_from_parent(item: dict, ids_by_id: dict[str, set[str]]) -> set[str] | None:
    """親と比べて増えている権限IDを返す。親が見つからない場合はNone"""
    parents = item.get("parents") or []
    if not parents or parents[0] not in ids_by_id:
        return None
    return set(item.get("permissionIds", [])) - ids_by_id[parents[0]]


def direct_ids_by_details(permissions: list[dict]) -> set[str]:
    """permissionDetailsで「直接付与（inherited=False）」を含む権限IDを返す"""
    return {
        p["id"]
        for p in permissions
        if any(not d.get("inherited", False) for d in p.get("permissionDetails", []))
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("drive", choices=SHARED_FOLDERS.keys(), help="共有ドライブ名")
    parser.add_argument(
        "--samples", type=int, default=20, help="突き合わせをする件数（既定: 20）"
    )
    args = parser.parse_args()

    drive_id = SHARED_FOLDERS[args.drive][0]
    service = build("drive", "v3", credentials=get_credentials())

    print(f"[1] {args.drive} の全件を取得")
    items = list_all_items(service, drive_id)
    folders = sum(1 for i in items if i["mimeType"] == FOLDER_MIME_TYPE)
    with_ids = sum(1 for i in items if "permissionIds" in i)
    print(f"  合計: {len(items)}件（フォルダ: {folders}件）")
    print(f"  permissionIdsあり: {with_ids}件 / {len(items)}件")
    if with_ids == 0:
        print("  → permissionIdsが返りません。方針の見直しが必要です。")
        return

    print("\n[2] 共有ドライブ自体の権限（メンバー）を取得")
    drive_permissions = list_permissions(service, drive_id)
    print(f"  メンバーの権限: {len(drive_permissions)}件")

    ids_by_id = {i["id"]: set(i.get("permissionIds", [])) for i in items}
    ids_by_id[drive_id] = {p["id"] for p in drive_permissions}

    print("\n[3] 親との差分で大元を判定")
    origins, unknown = [], 0
    for item in items:
        diff = diff_from_parent(item, ids_by_id)
        if diff is None:
            unknown += 1
        elif diff:
            origins.append(item)
    print(f"  大元と判定: {len(origins)}件 / 親が不明: {unknown}件")

    print(f"\n[4] permissions.list と突き合わせ（最大{args.samples}件）")
    # 大元と判定したものと、それ以外を半分ずつ選ぶ
    origin_ids = {i["id"] for i in origins}
    others = [i for i in items if i["id"] not in origin_ids]
    half = args.samples // 2
    samples = random.sample(origins, min(half, len(origins)))
    samples += random.sample(others, min(args.samples - len(samples), len(others)))

    match = role_only = mismatch = 0
    for item in samples:
        diff = diff_from_parent(item, ids_by_id)
        if diff is None:
            continue
        direct = direct_ids_by_details(list_permissions(service, item["id"]))
        if diff == direct:
            match += 1
        elif diff < direct:
            # 同じ人がロールだけ変えて直接付与されている（既知の制約）
            role_only += 1
        else:
            mismatch += 1
            print(f"  不一致: {item['name']} ({item['id']})")
            print(f"    差分による判定: {sorted(diff)}")
            print(f"    permissionDetailsによる判定: {sorted(direct)}")
    print(
        f"  一致: {match}件 / ロールのみの上書き: {role_only}件 / 不一致: {mismatch}件"
    )


if __name__ == "__main__":
    main()
