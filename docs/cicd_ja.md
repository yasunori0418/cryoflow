# CI/CD ドキュメント

## 概要

cryoflow プロジェクトでは GitHub Actions を使用してCI/CDパイプラインを構成しています。
Python ライブラリと GitHub Actions の更新は Renovate Bot によって自動管理されます。Nix の依存は Update tack pins ワークフローが毎週更新し、PR を作成します。

全てのワークフローは Nix を使用してビルド環境を統一しており、共通の composite action (`setup-nix`) を通じて Nix のインストールと Cachix の設定を行います。

---

## アーキテクチャ全体図

```
[プルリクエストの作成・更新 | main ブランチへのプッシュ]
        |
        v
    [Test] ← packages/**/*.py、examples/**、flake.nix、dev/flake-module.nix、.tack/**、pyproject.toml、uv.lock、**/*.md の変更時に実行
            (lint ジョブと pytest ジョブを並列実行)

[main ブランチへのプッシュ]
        |
        v
    [Release] ← packages/** の変更時に自動実行
        |
        v (Release 成功後に自動トリガー)
    [Publish to PyPI]

[タグのプッシュ (*.*.*)]
        |
        v
    [Cachix Push] ← マルチプラットフォームの Nix パッケージをビルド・プッシュ

[毎週月曜 04:17 JST | 手動実行]
        |
        v
    [Update tack pins] ← Nix の依存を更新する PR を作成・更新

[手動実行のみ]
    [Bump Version] ← バージョンを一括更新し、コミット・プッシュ
```

---

## ワークフロー詳細

### 1. Test (`test.yml`)

| 項目 | 内容 |
|------|------|
| トリガー | PR、`main` ブランチへの push、手動実行 |
| 対象パス | `packages/**/*.py`、`examples/**`、`flake.nix`、`dev/flake-module.nix`、`.tack/**`、`pyproject.toml`、`uv.lock`、`**/*.md` |
| 実行環境 | `ubuntu-latest` |
| ジョブ | `lint`、`pytest`（並列実行） |

#### 概要

プルリクエストの作成・更新時、および `main` ブランチへの push 時に、対象パスのファイルが変更された場合に静的解析とテストを実行します。
`main` への push でも実行することで、個別の PR が緑でもマージ後の統合状態が未検証になる状況を防ぎます。
Markdown を対象パスに含めているのは、`ruff format` がドキュメント内の Python コードブロックも整形対象とするためです。

#### 実行内容

**`lint` ジョブ**

1. リポジトリをチェックアウト
2. Nix 環境をセットアップ (`setup-nix` composite action)
3. CI専用の Nix 開発環境 (`.#ci`) で以下の3ステップを実行
   - `ruff check .` — リントルール違反の検出
   - `ruff format --check .` — フォーマット差分の検出（Markdown 内のコードブロックを含む）
   - `pyright` — 静的型解析（デフォルトモード）

**`pytest` ジョブ**

1. リポジトリをチェックアウト
2. Nix 環境をセットアップ (`setup-nix` composite action)
3. CI専用の Nix 開発環境 (`.#ci`) で pytest を実行

#### 環境変数

| 変数名 | 値 | 目的 |
|--------|-----|------|
| `TERM` | `"dumb"` | pytest・lint 実行時の端末エミュレーション問題を回避 |

---

### 2. Release (`release.yml`)

| 項目 | 内容 |
|------|------|
| トリガー | `main` ブランチへの push、手動実行 |
| 対象パス | `packages/**` |
| 実行環境 | `ubuntu-latest` |
| 必要権限 | `contents: write` |

#### 概要

`main` ブランチの `packages/` 以下に変更がマージされた際、現在のバージョンを取得して GitHub Release を自動作成します。
同一バージョンのタグが既にあれば Release 作成をスキップするため、バージョンを更新せずに `packages/` を変更した push では Release を再作成しません。

#### 実行内容

1. リポジトリをチェックアウト（全履歴: `fetch-depth: 0`）
2. Nix 環境をセットアップ
3. `uv version` でプロジェクトのバージョンを取得
4. `git tag -l "$VERSION"` で同一バージョンのタグの有無を判定
5. タグが無い場合のみ `softprops/action-gh-release` で GitHub Release を作成（リリースノートは自動生成）

#### バージョン取得の仕組み

```bash
VERSION=$(nix shell 'nixpkgs#uv' -c uv version | awk '{print $2}')
```

ルートの `pyproject.toml` に記載されたバージョンをタグ名・リリース名として使用します。

---

### 3. Publish to PyPI (`publish.yml`)

| 項目 | 内容 |
|------|------|
| トリガー | Release ワークフロー完了後、手動実行 |
| 実行環境 | `ubuntu-latest` |
| 必要権限 | `contents: read` |

#### 概要

Release ワークフローが成功した後に自動でトリガーされ、全パッケージを PyPI へ公開します。
公開対象は手動実行時も checkout 先の `pyproject.toml` のバージョンで、`tag_name` 入力は公開バージョンの指定には使われません。
同一バージョンが既に PyPI にあればビルドと公開をスキップして成功するため、Release ワークフローが再実行されてもワークフローは失敗しません（公開済みのバージョンを手動実行しても何も公開せずに成功します）。

#### トリガー条件

- `workflow_run` 経由: Release ワークフローが `success` で完了した場合のみ実行
- `workflow_dispatch` 経由: `tag_name` 入力パラメータが必須

#### 実行内容

1. リポジトリをチェックアウト
   - `workflow_run` 時: Release ワークフローの HEAD コミットを使用
   - `workflow_dispatch` 時: 現在の SHA を使用
2. Nix 環境をセットアップ
3. `uv version` でプロジェクトのバージョンを取得
4. `https://pypi.org/pypi/cryoflow/$VERSION/json` の HTTP ステータスで公開済みかを判定（`200` なら公開済み）
5. 未公開の場合のみ全パッケージをビルド: `uv build --all-packages`
6. 未公開の場合のみ PyPI へ公開: `uv publish`

`uv publish --check-url` は同一ハッシュのファイルしかスキップしないため、再ビルドした wheel では効きません。そのため公開済み判定は PyPI の JSON API で行っています。

#### 必要なシークレット

| シークレット名 | 用途 |
|--------------|------|
| `PYPI_TOKEN` | PyPI への認証トークン |

---

### 4. Bump Version (`bump-version.yml`)

| 項目 | 内容 |
|------|------|
| トリガー | 手動実行のみ (`workflow_dispatch`) |
| 実行可能ブランチ | `main` 以外のブランチ |
| 実行環境 | `ubuntu-latest` |
| 必要権限 | `contents: write` |

#### 概要

全パッケージのバージョンを一括で更新し、変更をコミット・プッシュするワークフローです。
リリース前に `feature` ブランチや `release` ブランチで実行することを想定しています。

#### 入力パラメータ

| パラメータ | 説明 | 必須 | 例 |
|-----------|------|------|-----|
| `version` | 新しいバージョン番号 | 必須 | `1.0.0` |

#### 実行内容

1. リポジトリをチェックアウト
2. Nix 環境をセットアップ
3. 以下の全パッケージのバージョンを更新:
   - ルートパッケージ (`cryoflow`)
   - `cryoflow-core`
   - `cryoflow-plugin-collections`
4. 変更をコミット・プッシュ
   - コミット者: `github-actions[bot]`
   - コミットメッセージ: `chore: bump version to {version}`

#### 更新されるファイル

- `pyproject.toml`（ルート）
- `packages/cryoflow-core/pyproject.toml`
- `packages/cryoflow-plugin-collections/pyproject.toml`

---

### 5. Cachix Push (`cachix-push.yml`)

| 項目 | 内容 |
|------|------|
| トリガー | バージョンタグ (`*.*.*`) のプッシュ、手動実行 |
| 実行環境 | マトリックス（複数プラットフォーム） |

#### 概要

バージョンタグがプッシュされた際に、複数のプラットフォーム向けに Nix パッケージをビルドし、Cachix へプッシュします。

#### ビルドマトリックス

| OS | システム |
|----|---------|
| `ubuntu-latest` | `x86_64-linux` |
| `ubuntu-24.04-arm` | `aarch64-linux` |
| `macos-latest` | `aarch64-darwin` |

#### 実行内容

各プラットフォームで以下を実行:

1. リポジトリをチェックアウト
2. Nix 環境をセットアップ（Cachixへの書き込み権限付き）
3. Nix パッケージをビルド:
   - `nix build .#default` - 本番パッケージ
   - `nix build .#test` - テスト環境パッケージ

ビルドされた成果物は Cachix の `yasunori0418` キャッシュへ自動的にプッシュされます。

---

### 6. Update tack pins (`update-tack-pins.yml`)

| 項目 | 内容 |
|------|------|
| トリガー | 毎週月曜 04:17 JST、手動実行 |
| 実行環境 | `ubuntu-latest` |
| 必要権限 | `contents: read`（push と PR 作成には GitHub App のトークンを使用） |

#### 概要

Nix の依存 (`.tack/pins.toml`) を `tack update` で更新し、`update/tack-pins` ブランチから `main` への PR を作成します。
未マージの PR があれば同じ PR を更新し、変更が無ければ PR を作成しません。

#### 実行内容

1. `main` ブランチをチェックアウト
2. Nix 環境をセットアップ
3. nixpkgs の `tack` で `tack update` を実行
4. GitHub App のトークンを発行
5. `.tack` の変更をコミットし、更新ログを本文に載せた PR を作成・更新

`GITHUB_TOKEN` で作成した PR では Test ワークフローが起動しないため、GitHub App のトークンを使います。

resolver (`.tack/default.nix`) は更新しません。nixpkgs の `tack` がコミット済みの resolver の生成元より古いと、内容が後退するためです。更新する場合は手元で `tack init --resolver` を実行します。

#### 必要な変数・シークレット

GitHub App には、このリポジトリへのインストールと、Contents・Pull requests の書き込み権限が必要です。

| 名前 | 種別 | 用途 |
|------|------|------|
| `TACK_UPDATE_APP_CLIENT_ID` | 変数 | GitHub App の Client ID |
| `TACK_UPDATE_APP_PRIVATE_KEY` | シークレット | GitHub App の秘密鍵 |

---

## 共通インフラ

### Setup Nix Action (`.github/actions/setup-nix`)

全ワークフローが使用する composite action です。

#### 実行内容

1. `cachix/install-nix-action` で Nix をインストール
2. `cachix/cachix-action` で Cachix の `yasunori0418` キャッシュを設定

#### 入力パラメータ

| パラメータ | 説明 | 必須 |
|-----------|------|------|
| `cachix-auth-token` | Cachix 認証トークン | 任意 |

#### 必要なシークレット

| シークレット名 | 用途 |
|--------------|------|
| `CACHIX_AUTH_TOKEN` | Cachix への認証・書き込みトークン |

### action の固定 (`.github/workflows/actions.lock`)

外部 action は、[`gh actions-lock`](https://github.com/github/gh-actions-lock) が生成する `actions.lock` でコミット SHA に固定します。composite action の中で使う action も対象です。

- `uses:` には SHA ではなく、完全なバージョンタグ（例: `actions/checkout@v7.0.1`）を書きます
- リポジトリ内の composite action は `$/.github/actions/<name>` で参照します。`./` で参照すると、その中で使う action が lock の対象になりません
- `uses:` を変更したら `gh actions-lock` で `actions.lock` を更新し、`gh actions-lock --verify` で確認して同じコミットに含めます。`actions.lock` は手で編集しません

`gh actions-lock` は `gh extension install github/gh-actions-lock` でインストールします。

---

## 依存関係の自動更新 (Renovate)

Renovate Bot によって以下の依存関係が自動更新されます。

### 管理対象

| マネージャー | 対象 |
|------------|------|
| `pep621` | Python ライブラリ (`pyproject.toml`) |
| `github-actions` | GitHub Actions のバージョン（`uses:` と `actions.lock`） |

### 更新ルール

| ルール | 内容 |
|-------|------|
| Python ライブラリ | ライブラリごとに個別 PR を作成 |
| ロックファイルメンテナンス | 毎週月曜日 午前5時前に実行 |

### 管理対象外

Nix の依存 (`.tack/pins.toml`) は Renovate の対象外で、Update tack pins ワークフローが更新します。すぐに更新したい場合は、ワークフローを手動実行するか、手元で `tack update` を実行して `.tack/pins.lock.json` をコミットします。

---

## リリースフロー

通常のリリース手順は以下の通りです。

```
1. feature ブランチで開発し、PR を作成してテスト（Test ワークフロー）
2. Bump Version ワークフロー（手動）でバージョンを更新
3. main ブランチへ PR をマージ
4. Release ワークフローが自動実行 → GitHub Release 作成
5. Publish ワークフローが自動実行 → PyPI へ公開
6. Cachix Push ワークフローがタグに反応 → Nix パッケージをビルド・キャッシュ
```
