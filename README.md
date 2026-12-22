# gdrive-public-files-finder

Googleドライブ内のPyCon JPの共有ドライブにある公開されているファイルを探すスクリプト。
意図しない、公開されたままのファイルが存在すると危険なため、プログラムでファイルを探して非公開にする。

## 環境構築

Python 3.14 以上が必要です。

### uv を使う場合（推奨）

```bash
% uv sync
```

スクリプトは `uv run` で実行します。

```bash
% uv run python find_public_files.py
```

### venv + pip を使う場合

```bash
% python3.14 -m venv env
% . env/bin/activate
(env) % pip install -r requirements.txt
```

依存パッケージを変更した場合は `pyproject.toml`（`uv add` / `uv lock`）と `requirements.txt` の両方を更新してください。

## テスト

```bash
% uv run pytest
```

GitHub Actions（`.github/workflows/test.yml`）で、push・プルリクエスト時に自動実行されます。

## Google Cloudアプリの作成

* Google Cloudでアプリを作成
  * Google Drive APIとGoogle Sheets APIを有効化
* APIとサービス > OAuth同意画面でOAuthを設定
  * 公開ステータス: テスト中
  * テストユーザー: 自分のGoogleアカウント
  * （PyCon JPの共有ドライブにアクセス可能なGoogleアカウント）
* APIとサービス > 認証情報
  * OAuthクライアントIDを「デスクトップアプリ」で作成
  * JSONファイルをダウンロードして`credentials.json`として保存
  
## tokenの作成

`quickstart.py`を実行して、Webブラウザで自分のGoogleアカウントでGoogleドライブ、Googleスプレッドシートへのアクセスを許可する

```bash
(env) % python quickstart.py
# uv の場合
% uv run python quickstart.py
```

## 参考

* Google Drive API
  * [Python quickstart  |  Google Drive  |  Google for Developers](https://developers.google.com/drive/api/quickstart/python)
  * [Method: files.list  |  Google Drive  |  Google for Developers](https://developers.google.com/drive/api/reference/rest/v3/files/list)
  * [Method: permissions.list  |  Google Drive  |  Google for Developers](https://developers.google.com/drive/api/reference/rest/v3/permissions/list)
  * [Method: permissions.delete  |  Google Drive  |  Google for Developers](https://developers.google.com/drive/api/reference/rest/v3/permissions/delete)
  * [REST Resource: files  |  Google Drive  |  Google for Developers](https://developers.google.com/drive/api/reference/rest/v3/files#File)
  * [REST Resource: permissions  |  Google Drive  |  Google for Developers](https://developers.google.com/drive/api/reference/rest/v3/permissions#Permission)
* Google Sheets API
  * [Python quickstart  |  Google Sheets  |  Google for Developers](https://developers.google.com/sheets/api/quickstart/python)
* [gspread — gspread 6.1.2 documentation](https://docs.gspread.org/en/latest/)
