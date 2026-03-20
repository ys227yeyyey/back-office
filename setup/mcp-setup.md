# MCP セットアップ手順

## 前提条件

- Claude Code がインストール済みであること
- Node.js 18+ がインストール済みであること

## 1. 環境変数の設定

```bash
cp .env.template .env
# .env を開いて各 APIキーを設定する
```

## 2. Claude Code への MCP 登録

`config/mcp.json` の内容を Claude Code の設定に追加します。

```bash
# プロジェクトレベルで設定（このリポジトリ専用）
# .claude/settings.json に MCP 設定を追加するか、
# claude mcp add コマンドを使用する
```

### 各サービスの登録コマンド

```bash
# Google Drive
claude mcp add google-drive -- npx -y @modelcontextprotocol/server-gdrive

# Linear
claude mcp add linear -- npx -y @linear/mcp-server

# Stripe
claude mcp add stripe -- npx -y @stripe/agent-toolkit

# Supabase
claude mcp add supabase -- npx -y @supabase/mcp-server-supabase

# GitHub
claude mcp add github -- npx -y @modelcontextprotocol/server-github

# Gmail
claude mcp add gmail -- npx -y @modelcontextprotocol/server-gmail
```

## 3. 各サービスの認証情報取得方法

### Google Workspace（Drive / Sheets / Docs / Gmail）
1. [Google Cloud Console](https://console.cloud.google.com/) にアクセス
2. 新規プロジェクト作成（または既存プロジェクト選択）
3. 有効にするAPI:
   - Google Drive API
   - Google Sheets API
   - Google Docs API
   - Gmail API
4. 認証情報 > OAuth 2.0 クライアント ID を作成
5. `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` を `.env` に記載
6. OAuth 認証フローを実行して `GOOGLE_REFRESH_TOKEN` を取得

### Linear
1. Linear にログイン
2. Settings > API > Personal API Keys
3. 新しいキーを作成して `LINEAR_API_KEY` に設定

### Stripe
1. Stripe ダッシュボードにログイン
2. 開発者 > APIキー
3. **制限付きキー（読み取り専用）** を作成して `STRIPE_SECRET_KEY` に設定

### Supabase
1. Supabase プロジェクトにアクセス
2. Settings > API
3. `SUPABASE_URL` と `SUPABASE_ANON_KEY` をコピー
4. サービスロールキーは慎重に扱うこと（`SUPABASE_SERVICE_ROLE_KEY`）

### GitHub
1. GitHub Settings > Developer settings > Personal access tokens
2. 必要なスコープ: `repo`, `read:org`
3. `GITHUB_TOKEN` に設定

### Freee 会計
1. [freee アプリストア](https://app.secure.freee.co.jp/developers) にアクセス
2. アプリを作成してクライアントID・シークレットを取得
3. OAuth 認証フローを実行してリフレッシュトークンを取得

## 4. 動作確認

```bash
# Claude Code を起動して MCP 接続を確認
claude
# > /mcp でMCPサーバー一覧を確認
```
