#!/usr/bin/env python3
"""
ニュース分析マルチエージェントパイプライン

Architecture:
  [収集エージェント×2] ※並列   → ZDF / Le Monde 各10件取得
  [傾向分析エージェント×2] ※並列 → 3件選択・傾向推論（確信度低→再試行、上限2回）
  [比較分析エージェント]         → 両者の比較・分析
  [執筆エージェント]             → Notionに保存
  [FBエージェント] ※ループ      → 論理性・わかりやすさ・妥当性 各8/10以上（上限3回）

必要な環境変数:
  ANTHROPIC_API_KEY       - Anthropic APIキー（必須）
  NOTION_API_KEY          - Notion インテグレーショントークン（任意）
  NOTION_PARENT_PAGE_ID   - 出力先 Notion ページID（任意）

依存パッケージ:
  pip install anthropic httpx notion-client
"""

import asyncio
import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

import anthropic
import httpx

# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------

MODEL = "claude-sonnet-4-6"

RSS_FEEDS = {
    "ZDF": "https://www.zdf.de/rss/zdf/nachrichten",
    "Le Monde": "https://www.lemonde.fr/rss/une.xml",
}


# ---------------------------------------------------------------------------
# データクラス
# ---------------------------------------------------------------------------

@dataclass
class NewsItem:
    title: str
    description: str
    url: str
    source: str


@dataclass
class CollectionResult:
    source: str
    items: list[NewsItem]
    summary: str


@dataclass
class TrendResult:
    source: str
    selected_articles: list[str]
    trend: str
    key_themes: list[str]
    confidence: float
    attempts: int


# ---------------------------------------------------------------------------
# ユーティリティ
# ---------------------------------------------------------------------------

def extract_json(text: str) -> dict:
    """テキストから最初のJSONオブジェクトを抽出してパース"""
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        return json.loads(match.group())
    return json.loads(text)


async def call_claude(
    client: anthropic.Anthropic,
    system: str,
    user: str,
    max_tokens: int = 3000,
) -> str:
    """Claude APIを同期→非同期ラップで呼び出す"""
    response = await asyncio.to_thread(
        client.messages.create,
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return response.content[0].text


# ---------------------------------------------------------------------------
# Step 1: 収集エージェント
# ---------------------------------------------------------------------------

async def _fetch_rss(url: str) -> str:
    async with httpx.AsyncClient(timeout=30.0) as http:
        r = await http.get(url, headers={"User-Agent": "Mozilla/5.0 (NewsBot/1.0)"})
        r.raise_for_status()
        return r.text


def _parse_rss(xml_text: str, source: str, limit: int = 10) -> list[NewsItem]:
    root = ET.fromstring(xml_text)
    items = []
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or ""))[:300].strip()
        url = (item.findtext("link") or "").strip()
        if title:
            items.append(NewsItem(title=title, description=desc, url=url, source=source))
    return items


async def collect_news_agent(source: str, client: anthropic.Anthropic) -> CollectionResult:
    """収集エージェント: RSSフィードからニュースを取得し Claude で日本語整形する"""
    print(f"  [収集:{source}] 取得中...")

    raw_items: list[NewsItem] = []
    try:
        xml_text = await _fetch_rss(RSS_FEEDS[source])
        raw_items = _parse_rss(xml_text, source, limit=12)
    except Exception as e:
        print(f"  [収集:{source}] RSS取得失敗 ({e})。Claude の知識を利用します。")

    if raw_items:
        news_text = "\n".join(
            f"{i+1}. {item.title}\n   {item.description}"
            for i, item in enumerate(raw_items[:10])
        )
        prompt = (
            f"以下の{source}のニュース10件を整理してください。"
            f"各ニュースについてタイトル（日本語訳）と内容の要約（50字程度）を提供してください。\n\n{news_text}"
        )
    else:
        # フォールバック: Claude の知識で補完
        prompt = (
            f"今日({date.today()})の{source}の主要ニュースを10件リストアップしてください。"
            "各ニュースについてタイトルと100字程度の概要を日本語で提供してください。"
        )

    summary = await call_claude(
        client,
        system=f"あなたは{source}のニュース収集エージェントです。",
        user=prompt,
    )

    print(f"  [収集:{source}] 完了（{len(raw_items[:10])}件）")
    return CollectionResult(source=source, items=raw_items[:10], summary=summary)


# ---------------------------------------------------------------------------
# Step 2: 傾向分析エージェント
# ---------------------------------------------------------------------------

async def trend_analysis_agent(
    collection: CollectionResult,
    client: anthropic.Anthropic,
    max_retries: int = 2,
) -> TrendResult:
    """傾向分析エージェント: 3件選択→傾向推論。確信度 < 0.6 なら別の3件で再試行（上限2回）"""
    source = collection.source
    print(f"  [傾向分析:{source}] 開始...")

    used_sets: list[str] = []

    for attempt in range(1, max_retries + 1):
        exclusion = (
            f"\n前回選択した {used_sets[-1]} は確信度が低かったため、別の3件を選んでください。"
            if used_sets else ""
        )

        prompt = f"""以下の{source}のニュース一覧から3件を選び、傾向を分析してください。{exclusion}

ニュース一覧:
{collection.summary}

以下の JSON 形式のみで回答してください（コードブロック不要）:
{{
  "selected_articles": ["記事1のタイトル", "記事2のタイトル", "記事3のタイトル"],
  "trend": "読み取れる傾向の説明（200字程度）",
  "key_themes": ["テーマ1", "テーマ2", "テーマ3"],
  "confidence": 0.0〜1.0の数値,
  "confidence_reason": "確信度の理由"
}}

確信度の基準:
  0.8以上 → 明確な傾向が読み取れる
  0.6〜0.8 → ある程度の傾向が見える
  0.6未満  → 傾向が不明瞭（別の3件での再分析を推奨）"""

        text = await call_claude(
            client,
            system=f"あなたは{source}のニュース傾向分析エージェントです。JSON のみで回答します。",
            user=prompt,
        )

        try:
            data = extract_json(text)
            confidence = float(data.get("confidence", 0))
            used_sets.append(str(data.get("selected_articles", [])))

            print(f"  [傾向分析:{source}] 試行{attempt}回 確信度={confidence:.2f}")

            if confidence >= 0.6 or attempt == max_retries:
                return TrendResult(
                    source=source,
                    selected_articles=data.get("selected_articles", []),
                    trend=data.get("trend", ""),
                    key_themes=data.get("key_themes", []),
                    confidence=confidence,
                    attempts=attempt,
                )
            print(f"  [傾向分析:{source}] 確信度低 → 再試行します")

        except (json.JSONDecodeError, ValueError) as e:
            print(f"  [傾向分析:{source}] JSON解析エラー ({e})")
            if attempt == max_retries:
                return TrendResult(
                    source=source,
                    selected_articles=[],
                    trend=text,
                    key_themes=[],
                    confidence=0.5,
                    attempts=attempt,
                )

    # ここには到達しないが型チェックのため
    return TrendResult(source=source, selected_articles=[], trend="", key_themes=[], confidence=0, attempts=max_retries)


# ---------------------------------------------------------------------------
# Step 3: 比較分析エージェント
# ---------------------------------------------------------------------------

async def comparison_agent(
    zdf: TrendResult,
    lemonde: TrendResult,
    client: anthropic.Anthropic,
) -> str:
    """比較分析エージェント: ZDF と Le Monde の傾向を比較・分析する"""
    print("  [比較分析] ZDF × Le Monde を比較中...")

    prompt = f"""以下の2メディアのニュース傾向分析を比較・分析してください。

## ZDF（ドイツ）の傾向分析
傾向: {zdf.trend}
主要テーマ: {', '.join(zdf.key_themes)}
確信度: {zdf.confidence:.2f}（{zdf.attempts}回試行）

## Le Monde（フランス）の傾向分析
傾向: {lemonde.trend}
主要テーマ: {', '.join(lemonde.key_themes)}
確信度: {lemonde.confidence:.2f}（{lemonde.attempts}回試行）

以下の観点で分析してください（計500字程度）:
1. **共通テーマ**: 両メディアが注目している共通の話題
2. **視点の違い**: ドイツとフランスで異なる関心・フレーミング
3. **地政学的考察**: 欧州視点から見た今日の世界情勢
4. **総合評価**: 今日の欧州メディアの関心事のまとめ"""

    result = await call_claude(
        client,
        system="あなたは国際メディア比較分析の専門家です。ZDFとLe Mondeを比較し、欧州の今日の論点を明確に分析します。",
        user=prompt,
        max_tokens=2000,
    )
    print("  [比較分析] 完了")
    return result


# ---------------------------------------------------------------------------
# Step 4: 執筆エージェント + Notion保存
# ---------------------------------------------------------------------------

def _markdown_to_notion_blocks(content: str) -> list[dict]:
    """簡易 Markdown → Notion ブロック変換"""
    blocks = []
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("# "):
            blocks.append({"object": "block", "type": "heading_1",
                           "heading_1": {"rich_text": [{"text": {"content": line[2:]}}]}})
        elif line.startswith("## "):
            blocks.append({"object": "block", "type": "heading_2",
                           "heading_2": {"rich_text": [{"text": {"content": line[3:]}}]}})
        elif line.startswith("### "):
            blocks.append({"object": "block", "type": "heading_3",
                           "heading_3": {"rich_text": [{"text": {"content": line[4:]}}]}})
        elif line.startswith(("- ", "* ")):
            blocks.append({"object": "block", "type": "bulleted_list_item",
                           "bulleted_list_item": {"rich_text": [{"text": {"content": line[2:]}}]}})
        else:
            blocks.append({"object": "block", "type": "paragraph",
                           "paragraph": {"rich_text": [{"text": {"content": line}}]}})
    return blocks[:100]  # Notion API 上限


async def _save_to_notion(
    notion_client,
    parent_page_id: str,
    title: str,
    content: str,
) -> str:
    """Notion にページを作成し、page_id を返す"""
    blocks = _markdown_to_notion_blocks(content)
    response = await asyncio.to_thread(
        notion_client.pages.create,
        parent={"page_id": parent_page_id},
        properties={"title": {"title": [{"text": {"content": title}}]}},
        children=blocks,
    )
    return response["id"]


async def _update_notion_page(notion_client, page_id: str, content: str) -> None:
    """既存 Notion ページのブロックを全置換"""
    existing = await asyncio.to_thread(
        notion_client.blocks.children.list, block_id=page_id
    )
    for block in existing.get("results", []):
        await asyncio.to_thread(notion_client.blocks.delete, block_id=block["id"])

    blocks = _markdown_to_notion_blocks(content)
    await asyncio.to_thread(
        notion_client.blocks.children.append, block_id=page_id, children=blocks
    )


async def _save_locally(content: str) -> str:
    """Notion 未設定時のフォールバック: ローカル Markdown に保存"""
    filename = f"news_analysis_{date.today().isoformat()}.md"
    path = os.path.join(os.path.dirname(__file__), filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"  [執筆] ローカル保存: {path}")
    return "local:" + path


async def write_agent(
    zdf_col: CollectionResult,
    lemonde_col: CollectionResult,
    zdf_trend: TrendResult,
    lemonde_trend: TrendResult,
    comparison: str,
    client: anthropic.Anthropic,
    notion_client,
    notion_parent_page_id: Optional[str],
) -> tuple[str, str]:
    """執筆エージェント: Notion 用レポートを生成して保存する。(page_id, content) を返す"""
    print("  [執筆] Notion 用コンテンツを生成中...")

    today_label = date.today().strftime("%Y年%m月%d日")

    prompt = f"""以下の情報をもとに、{today_label}の欧州ニュース分析レポートを執筆してください。

## ZDF ニュース概要
{zdf_col.summary}

## Le Monde ニュース概要
{lemonde_col.summary}

## ZDF 傾向分析
傾向: {zdf_trend.trend}
主要テーマ: {', '.join(zdf_trend.key_themes)}

## Le Monde 傾向分析
傾向: {lemonde_trend.trend}
主要テーマ: {', '.join(lemonde_trend.key_themes)}

## 比較考察
{comparison}

以下の構成で Markdown レポートを作成してください:
# {today_label} 欧州ニュース分析

## エグゼクティブサマリー
（3行以内）

## ZDF（ドイツ）の傾向

## Le Monde（フランス）の傾向

## 比較考察

## 今日のキーワード
- キーワード1
- キーワード2
...

簡潔・論理的・読みやすい文体でまとめてください。"""

    content = await call_claude(
        client,
        system="あなたはニュース分析レポートの執筆エージェントです。Markdown 形式で Notion に適した構造で執筆します。",
        user=prompt,
        max_tokens=4000,
    )

    title = f"{today_label} 欧州ニュース分析"

    if notion_client and notion_parent_page_id:
        try:
            page_id = await _save_to_notion(notion_client, notion_parent_page_id, title, content)
            print(f"  [執筆] Notion ページ作成完了: {page_id}")
            return page_id, content
        except Exception as e:
            print(f"  [執筆] Notion 保存エラー ({e})。ローカルに保存します。")

    page_id = await _save_locally(content)
    return page_id, content


# ---------------------------------------------------------------------------
# Step 5: FBエージェント（ループ、上限3回）
# ---------------------------------------------------------------------------

async def feedback_agent(
    page_id: str,
    content: str,
    client: anthropic.Anthropic,
    notion_client,
    max_iterations: int = 3,
) -> str:
    """FBエージェント: 論理性・わかりやすさ・妥当性が全て 8/10 以上になるまで改善ループ"""
    current = content

    for iteration in range(1, max_iterations + 1):
        print(f"  [FB] 評価ループ {iteration}/{max_iterations}...")

        eval_text = await call_claude(
            client,
            system="あなたはニュース分析レポートの品質評価エージェントです。JSON のみで回答します。",
            user=f"""以下のレポートを評価してください。

レポート:
{current}

以下の JSON 形式のみで回答してください:
{{
  "logic_score": 0〜10（論理性: 議論の一貫性・根拠の明確さ）,
  "clarity_score": 0〜10（わかりやすさ: 読みやすさ・構成の明確さ）,
  "validity_score": 0〜10（妥当性: 分析の正確さ・バランス）,
  "logic_feedback": "論理性へのフィードバック",
  "clarity_feedback": "わかりやすさへのフィードバック",
  "validity_feedback": "妥当性へのフィードバック",
  "improvement_suggestions": ["改善提案1", "改善提案2"]
}}""",
        )

        try:
            ev = extract_json(eval_text)
            logic    = int(ev.get("logic_score", 0))
            clarity  = int(ev.get("clarity_score", 0))
            validity = int(ev.get("validity_score", 0))

            print(f"  [FB] 論理性:{logic}/10  わかりやすさ:{clarity}/10  妥当性:{validity}/10")

            if logic >= 8 and clarity >= 8 and validity >= 8:
                print(f"  [FB] 全スコア 8/10 以上達成（{iteration}回目）")
                break

            if iteration == max_iterations:
                print(f"  [FB] 上限 {max_iterations} 回に達しました。現状のコンテンツで確定します。")
                break

            # 改善
            suggestions = "\n".join(ev.get("improvement_suggestions", []))
            print("  [FB] コンテンツを改善中...")

            current = await call_claude(
                client,
                system="あなたはニュース分析レポートの改善エージェントです。フィードバックを反映してレポートを書き直します。",
                user=f"""以下のレポートをフィードバックに基づいて改善し、改善済みレポートの全文のみを返してください。

## 現在のレポート
{current}

## フィードバック
- 論理性({logic}/10): {ev.get('logic_feedback', '')}
- わかりやすさ({clarity}/10): {ev.get('clarity_feedback', '')}
- 妥当性({validity}/10): {ev.get('validity_feedback', '')}

## 改善提案
{suggestions}""",
                max_tokens=4000,
            )

            # Notion / ローカルを更新
            if notion_client and not page_id.startswith("local:"):
                try:
                    await _update_notion_page(notion_client, page_id, current)
                    print("  [FB] Notion ページを更新しました")
                except Exception as e:
                    print(f"  [FB] Notion 更新エラー: {e}")
            elif page_id.startswith("local:"):
                local_path = page_id[len("local:"):]
                with open(local_path, "w", encoding="utf-8") as f:
                    f.write(current)

        except (json.JSONDecodeError, ValueError, KeyError) as e:
            print(f"  [FB] 評価解析エラー ({e})。ループを終了します。")
            break

    return current


# ---------------------------------------------------------------------------
# メインパイプライン
# ---------------------------------------------------------------------------

async def main() -> str:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise EnvironmentError("ANTHROPIC_API_KEY が設定されていません")

    claude = anthropic.Anthropic(api_key=api_key)

    notion_api_key = os.environ.get("NOTION_API_KEY")
    notion_parent_page_id = os.environ.get("NOTION_PARENT_PAGE_ID")
    notion_client = None

    if notion_api_key:
        try:
            from notion_client import Client as NotionClient
            notion_client = NotionClient(auth=notion_api_key)
            print("[初期化] Notion クライアント設定完了")
        except ImportError:
            print("[警告] notion-client 未インストール。ローカルファイルに保存します。")
    else:
        print("[警告] NOTION_API_KEY 未設定。ローカルファイルに保存します。")

    today_label = date.today().strftime("%Y年%m月%d日")
    print(f"\n{'='*60}")
    print(f"ニュース分析パイプライン開始: {today_label}")
    print(f"{'='*60}\n")

    # ── Step 1: 収集（並列） ───────────────────────────────────────
    print("【Step 1】ニュース収集（並列）")
    zdf_col, lemonde_col = await asyncio.gather(
        collect_news_agent("ZDF", claude),
        collect_news_agent("Le Monde", claude),
    )

    # ── Step 2: 傾向分析（並列） ──────────────────────────────────
    print("\n【Step 2】傾向分析（並列）")
    zdf_trend, lemonde_trend = await asyncio.gather(
        trend_analysis_agent(zdf_col, claude),
        trend_analysis_agent(lemonde_col, claude),
    )

    # ── Step 3: 比較分析 ─────────────────────────────────────────
    print("\n【Step 3】比較分析")
    comparison = await comparison_agent(zdf_trend, lemonde_trend, claude)

    # ── Step 4: 執筆 + Notion保存 ────────────────────────────────
    print("\n【Step 4】執筆")
    page_id, initial_content = await write_agent(
        zdf_col, lemonde_col,
        zdf_trend, lemonde_trend,
        comparison,
        claude, notion_client, notion_parent_page_id,
    )

    # ── Step 5: フィードバックループ ─────────────────────────────
    print("\n【Step 5】フィードバックループ")
    final_content = await feedback_agent(
        page_id, initial_content, claude, notion_client
    )

    print(f"\n{'='*60}")
    print("パイプライン完了!")
    if page_id.startswith("local:"):
        print(f"保存先: {page_id[len('local:'):]}")
    else:
        print(f"Notion ページ ID: {page_id}")
    print(f"{'='*60}\n")

    return final_content


if __name__ == "__main__":
    asyncio.run(main())
