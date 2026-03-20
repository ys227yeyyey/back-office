# バックオフィス業務効率化ツール

## 概要

このリポジトリは、バックオフィス業務（契約管理・会計・請求・労務）を効率化するための
Claude Code 作業環境です。MCP（Model Context Protocol）を通じて各種外部サービスと連携します。

## ディレクトリ構成

```
back-office/
├── contracts/          # 契約管理
│   ├── templates/      # 契約書雛形
│   ├── active/         # 締結済み・有効な契約
│   └── archive/        # 終了・解除済み契約
├── accounting/         # 会計・税務
│   ├── tax/            # 確定申告・税務関連
│   ├── expenses/       # 経費管理
│   └── reports/        # 月次・年次決算レポート
├── invoicing/          # 請求・支払
│   ├── templates/      # 請求書テンプレート
│   ├── issued/         # 発行済み請求書
│   └── received/       # 受領済み請求書（支払管理）
├── hr/                 # 労務・総務
│   ├── policies/       # 社内規程
│   └── documents/      # 届出書類等
├── config/             # 設定ファイル
└── setup/              # セットアップ手順
```

## 外部サービス連携（MCP）

| サービス      | 用途                     | 権限         |
|-------------|------------------------|------------|
| Google Drive | ファイル管理・契約書保管        | 読み書き      |
| Google Sheets | 台帳管理・経費管理           | 読み書き      |
| Google Docs  | 契約書・請求書生成           | 読み書き      |
| Linear       | タスク管理                 | 読み書き      |
| Stripe       | 決済・請求書・顧客管理         | 読み取り専用   |
| Supabase     | データベース参照             | 読み取り専用   |
| GitHub       | コード管理                 | 読み書き      |
| Freee 会計   | 仕訳・決算・税務申告          | -          |
| Gmail        | メール送受信・通知           | -          |

## 重要なルール

### セキュリティ
- **秘密鍵・APIキー・パスワードは `.env` ファイルのみに記載する**
- `.env` ファイルは絶対に Git にコミットしない（`.gitignore` で除外済み）
- `.env.template` を参考に `.env` を作成すること

### ファイル命名規則

| カテゴリ    | 命名規則                           | 例                              |
|-----------|----------------------------------|-------------------------------|
| 契約書     | `YYYYMMDD_取引先名_契約種別.pdf`    | `20240401_株式会社ABC_業務委託.pdf` |
| 請求書（発行）| `INV-YYYYMM-XXX_取引先名.pdf`   | `INV-202404-001_株式会社ABC.pdf` |
| 請求書（受領）| `YYYYMMDD_取引先名_請求書.pdf`    | `20240401_株式会社ABC_請求書.pdf`  |
| 経費精算   | `YYYYMMDD_用途_金額.pdf`           | `20240401_交通費_1500.pdf`       |

### ワークフロー

#### 契約書作成
1. `contracts/templates/` から雛形を選択
2. Google Docs で編集・生成
3. PDF 化して `contracts/active/` に保存
4. Google Drive にもバックアップ

#### 請求書発行
1. `invoicing/templates/` から雛形を選択
2. Google Docs で請求書を生成
3. `invoicing/issued/` に保存
4. Stripe で入金確認

#### 経費管理
1. 領収書を `accounting/expenses/` に保存
2. Google Sheets の経費台帳に記入
3. Freee 会計に仕訳登録

## セットアップ

詳細は `setup/` ディレクトリを参照してください。

```bash
cp .env.template .env
# .env に各サービスのAPIキーを設定
```

## よく使うコマンド（Claude への指示例）

- 「今月の請求書一覧を Google Sheets から取得して」
- 「〇〇社との契約書を contracts/active/ から探して要約して」
- 「先月の経費をまとめて reports/ に保存して」
- 「Stripe から今月の入金状況を確認して」
