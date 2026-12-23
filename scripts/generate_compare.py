#!/opt/anaconda3/bin/python3
"""
generate_compare.py — 複数モデルの週次記事を並べた比較ページを生成する

【2026-08-28 変更】
2モデル比較（Ollama qwen 対 Claude Haiku）から N モデル比較へ一般化した。
比較対象は ENGINES で定義する。現状:
  - qwen      : Ollama qwen3.6:35b-mlx            （日曜 08:00 / articles/weekly）
  - ornith    : Ollama ornith-1.5:35b             （日曜 09:30 / articles/ornith_weekly）
  - muse      : Ollama muse-glimmer-1.5（日曜 10:30 / articles/muse_weekly）【2026-12-23 nemotron と交代】
  - qwen38    : Ollama qwen3.8:27b-mlx            （日曜 11:00 / articles/qwen38_weekly）【2026-09-22追加】
  - haiku     : Claude Haiku（claude-haiku-5-5）   （日曜 12:00 / articles/haiku_weekly）
最低条件は qwen と haiku の両記事が存在すること。ornith / muse / qwen38 は
その週の記事が存在するときだけパネルに追加される（欠けても生成は継続）。

【2026-07-25 変更】
Sonnet 評価は Anthropic API 直叩きではなく、ai_news プロジェクトと同じ
Claude Code CLI（Pro/Maxサブスクリプション）経由。ANTHROPIC_API_KEY は不要。

使い方:
  python3 generate_compare.py \
    --week-file 0602 \
    --week-label "5/26〜6/1" \
    --year 2026 \
    [--force]
"""

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
JST = timezone(timedelta(hours=9))
SONNET_MODEL = "sonnet"  # 2026-12-23: Claude Code CLI のエイリアス（常に最新のSonnetに解決される）
CLAUDE_BIN = str(Path.home() / ".local" / "bin" / "claude")

# Sonnet 採点の評価軸（下の評価観点と対応させる）
EVAL_AXES = ["情報の正確性", "カバレッジ", "独自性", "読みやすさ", "総合構成"]

# 採点スコアを共有台帳（agent_orchestrator/var/ledger.jsonl）へ記録するシム。
# agent_orchestrator が無い環境でも本処理を止めないよう、失敗時は無害な no-op にする。
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent_orchestrator"))
    from orch_meter import (
        eval_json_instruction as _eval_json_instruction,
        parse_eval_scores as _parse_eval_scores,
        record_eval as _record_eval,
        strip_eval_json_block as _strip_eval_json_block,
    )
except Exception:  # noqa: BLE001
    def _eval_json_instruction(*_a, **_k):
        return ""

    def _parse_eval_scores(*_a, **_k):
        return {"parse_error": "orch_meter 未導入"}

    def _record_eval(*_a, **_k):
        return {}

    def _strip_eval_json_block(text, *_a, **_k):
        return text

# ------------------------------------------------------------------ #
# 比較エンジン定義（順序 = パネルの並び順）
# ------------------------------------------------------------------ #

ENGINES = [
    {
        "slug": "qwen",
        "weekly_dir": "articles/weekly",
        "archive_index": "articles/weekly/index.md",
        "archive_href": "articles/weekly/",
        "display_name": "Ollama / qwen",
        "model_name": "qwen3.6:35b-mlx",
        "emoji": "🖥️",
        "badge_class": "ollama",
        "panel_class": "ollama-panel",
        "schedule": "日曜 08:00",
        "past_title": "🖥️ qwen週次",
    },
    {
        "slug": "ornith",
        "weekly_dir": "articles/ornith_weekly",
        "archive_index": "articles/ornith_weekly/index.md",
        "archive_href": "articles/ornith_weekly/",
        "display_name": "Ollama / ornith",
        "model_name": "ornith-1.5:35b",
        "emoji": "🦉",
        "badge_class": "ornith",
        "panel_class": "ornith-panel",
        "schedule": "日曜 09:30",
        "past_title": "🦉 ornith週次",
    },
    {
        "slug": "muse",
        "weekly_dir": "articles/muse_weekly",
        "archive_index": "articles/muse_weekly/index.md",
        "archive_href": "articles/muse_weekly/",
        "display_name": "Ollama / muse",
        "model_name": "muse-glimmer-1.5",
        "emoji": "🔮",
        "badge_class": "muse",
        "panel_class": "muse-panel",
        "schedule": "日曜 10:30",
        "past_title": "🔮 muse週次",
    },
    {
        "slug": "qwen38",
        "weekly_dir": "articles/qwen38_weekly",
        "archive_index": "articles/qwen38_weekly/index.md",
        "archive_href": "articles/qwen38_weekly/",
        "display_name": "Ollama / qwen3.8",
        "model_name": "qwen3.8:27b-mlx",
        "emoji": "🔷",
        "badge_class": "qwen38",
        "panel_class": "qwen38-panel",
        "schedule": "日曜 11:00",
        "past_title": "🔷 qwen3.8週次",
    },
    {
        "slug": "haiku",
        "weekly_dir": "articles/haiku_weekly",
        "archive_index": "articles/haiku_weekly/index.md",
        "archive_href": "articles/haiku_weekly/",
        "display_name": "Claude Haiku",
        "model_name": "claude-haiku-5-5",
        "emoji": "⚡",
        "badge_class": "haiku",
        "panel_class": "haiku-panel",
        "schedule": "日曜 12:00",
        "past_title": "⚡ Haiku週次",
    },
]

# 終了したエンジン（新しい週の比較には使わない。過去記事のアーカイブへのリンクだけ残す）
# 【2026-12-23】nemotron-3.5-lightning は Sonnet 評価・ベンチとも最下位のため muse-glimmer-1.5 と交代
RETIRED_ENGINES = [
    {"title": "🌩️ nemotron週次（〜12/20）", "href": "articles/nemotron_weekly/"},
]

# 比較ページ生成に最低限そろっている必要があるエンジン
REQUIRED_SLUGS = {"qwen", "haiku"}


def log(msg: str) -> None:
    ts = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def run_claude_cli_text(prompt: str, model: str = "sonnet", budget_usd: str = "1.00", timeout_sec: int = 600) -> str:
    """Claude Code CLI（Pro/Maxサブスクリプション）にプロンプトを渡し、応答テキストを返す。
    ANTHROPIC_API_KEY は明示的に除去し、APIクレジットではなくサブスク認証を強制する。"""
    env = os.environ.copy()
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("ANTHROPIC_BASE_URL", None)

    cmd = [
        CLAUDE_BIN,
        "--print",
        "--dangerously-skip-permissions",
        "--model", model,
        "--max-budget-usd", budget_usd,
        "--allowedTools", "",
        "--input-format", "text",
    ]
    result = subprocess.run(
        cmd, input=prompt, text=True, cwd=PROJECT_DIR, env=env,
        capture_output=True, timeout=timeout_sec,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Claude Code CLI が終了コード {result.returncode} で失敗: {result.stderr[:500]}")
    return result.stdout.strip()


def strip_front_matter(content: str) -> str:
    """Jekyll front matter（--- ... ---）を除去して本文を返す"""
    if content.startswith("---"):
        parts = content.split("---", 2)
        if len(parts) >= 3:
            return parts[2].strip()
    return content.strip()


def extract_li_items(md_path: Path, limit: int = 5) -> str:
    """index.md から <li> エントリを最大 limit 件取得して文字列で返す"""
    if not md_path.exists():
        return ""
    lines = md_path.read_text(encoding="utf-8").split("\n")
    items = [l for l in lines if l.strip().startswith("<li>")]
    return "\n".join(items[:limit])


def insert_li_at_top_of_ul(md_path: Path, new_li: str) -> bool:
    """<ul class="article-list"> の直後に new_li を挿入する（重複チェック付き）"""
    if not md_path.exists():
        return False
    content = md_path.read_text(encoding="utf-8")
    if new_li.strip() in content:
        return False  # 既に存在する場合はスキップ
    lines = content.split("\n")
    result = []
    inserted = False
    for line in lines:
        result.append(line)
        if not inserted and line.strip() == '<ul class="article-list">':
            result.append(new_li)
            inserted = True
    if inserted:
        md_path.write_text("\n".join(result), encoding="utf-8")
    return inserted


# ------------------------------------------------------------------ #
# HTML ビルダー（比較ページ本文・トップページで共通利用）
# ------------------------------------------------------------------ #

def collect_present(year: str, week_file: str) -> list:
    """その週の記事が存在するエンジンを ENGINES の順で返す（content 付き）"""
    present = []
    for eng in ENGINES:
        path = PROJECT_DIR / eng["weekly_dir"] / f"{year}-{week_file}.md"
        if path.exists():
            content = strip_front_matter(path.read_text(encoding="utf-8"))
            present.append((eng, content))
    return present


def build_compare_header_html(week_label: str, present: list) -> str:
    """比較ヘッダー（タイトル + モデルバッジ行）の HTML"""
    meta_parts = []
    for eng, _ in present:
        meta_parts.append(
            f'    <span class="badge {eng["badge_class"]}">{eng["emoji"]} {eng["display_name"]}</span>\n'
            f'    <span style="font-family:monospace;font-size:0.82rem;color:#666">'
            f'{eng["model_name"]}（{eng["schedule"]} 生成）</span>'
        )
    sep = '\n    <span style="margin:0 0.4rem;color:#999">·</span>\n'
    meta_html = sep.join(meta_parts)
    return (
        '<div class="compare-header">\n'
        f'  <h1>🔬 モデル比較（{week_label}）</h1>\n'
        '  <div class="compare-meta">\n'
        f'{meta_html}\n'
        '  </div>\n'
        '</div>'
    )


def build_panels_html(present: list) -> str:
    """各モデルの記事パネルを並べた <div class="compare-wrapper"> の HTML"""
    panels = []
    for eng, content in present:
        panels.append(
            f'<div class="compare-panel {eng["panel_class"]}">\n'
            '<div class="panel-header-bar">\n'
            f'  <span class="model-badge">{eng["emoji"]} {eng["display_name"]}</span>\n'
            f'  <span class="model-name">{eng["model_name"]}</span>\n'
            '</div>\n'
            '<div class="panel-body" markdown="1">\n\n'
            f'{content}\n\n'
            '</div>\n'
            '</div>'
        )
    return '<div class="compare-wrapper">\n\n' + "\n\n".join(panels) + '\n\n</div>'


def evaluate_with_sonnet(week_label: str, present: list) -> str:
    """Claude Sonnet（Claude Code CLI経由）で各モデルの記事を比較・評価する"""
    log(f"Sonnet 評価を開始（Claude Code CLI方式）: {SONNET_MODEL} / 対象 {len(present)} モデル")

    model_list = "、".join(f'{eng["display_name"]}（{eng["model_name"]}）' for eng, _ in present)
    articles_block = ""
    for eng, content in present:
        articles_block += (
            "\n---\n\n"
            f'## 【{eng["display_name"]}（{eng["model_name"]}）の記事】\n\n'
            f"{content[:3000]}\n"
        )

    prompt = (
        "あなたは気象・気候・防災ニュースの専門的な評価者です。\n"
        f"同じ週の気象ニュースについて、{len(present)}個の異なるLLMモデルが生成した記事を比較・評価してください。\n"
        f"対象モデル: {model_list}\n\n"
        "## 評価の観点\n"
        "1. **情報の正確性・信頼性** — 気象庁など公的機関の情報が適切に引用されているか\n"
        "2. **トピックのカバレッジ** — 重要な気象イベント・気候変動・防災情報を網羅しているか\n"
        "3. **各モデルの独自性・強み** — そのモデルにしかない情報・視点は何か（モデルごとに簡潔に）\n"
        "4. **読みやすさ・構成** — 見出し・要約・情報の整理がわかりやすいか\n"
        "5. **総合評価** — 今週の順位付けと、最も有用な記事を書いたモデルとその理由\n\n"
        "## 出典の信頼性チェック（必須）\n"
        "記事中の「（不審サイトのためリンク削除）」「（未確認の出典のためリンク省略）」は、"
        "公開前の自動検査で信頼できる出典と確認できずリンクを外した箇所です。\n"
        "これらの出典だけに依拠したニュースや、公的機関・大手報道で裏付けのない「◯%向上」「実運用開始」などの"
        "断定的な主張があれば、偽情報の疑いとして評価の冒頭に"
        "「> ⚠️ **注意喚起（偽情報の疑い）**」で始まる引用ブロックを置き、該当モデル・内容・理由を明記して"
        "情報の正確性で減点してください。該当がなければ注意喚起は不要です。\n\n"
        "マークダウン形式で記述してください。各項目は簡潔にまとめること。\n\n"
        f"## 評価対象週: {week_label}\n"
        f"{articles_block}\n"
        "---\n\n"
        "上記の記事を評価してください。\n"
    )

    # baseline = qwen（ローカル既定）、candidate = haiku。台帳へ Δ を残すための採点 JSON を要求する
    _base = next((c for e, c in present if e["slug"] == "qwen"), None)
    _cand = next((c for e, c in present if e["slug"] == "haiku"), None)
    if _base is not None and _cand is not None:
        prompt += _eval_json_instruction(
            EVAL_AXES,
            "qwen（Ollama qwen3.6:35b-mlx）の記事",
            "haiku（Claude Haiku）の記事",
        )

    try:
        _t0 = datetime.now(JST)
        evaluation = run_claude_cli_text(prompt, model="sonnet", budget_usd="1.00")
        _wall_s = (datetime.now(JST) - _t0).total_seconds()
        log("Sonnet 評価完了")
    except Exception as e:
        log(f"Sonnet 評価エラー: {e}")
        return ""

    # 採点 JSON を抽出して共有台帳へ記録し、本文からは JSON ブロックを除去する
    if _base is not None and _cand is not None:
        try:
            scores = _parse_eval_scores(evaluation, EVAL_AXES)
            _record_eval("weather_digest", scores, label=week_label, wall_s=_wall_s,
                         baseline_model="qwen3.6:35b-mlx", candidate_model="claude-haiku-5-5")
            if "parse_error" in scores:
                log(f"WARN: 採点スコア抽出失敗: {scores['parse_error']}")
            else:
                log(f"採点記録: baseline={scores['baseline_overall']} "
                    f"candidate={scores['candidate_overall']} Δ={scores['delta']:+.2f}")
        except Exception as e:  # noqa: BLE001
            log(f"WARN: 採点記録に失敗: {e}")
    return _strip_eval_json_block(evaluation)


def _evaluation_html(evaluation: str) -> str:
    """Sonnet 評価セクションの HTML を返す（評価がない場合は空文字）"""
    if not evaluation:
        return ""
    return f"""
<div class="evaluation-section">
<div class="evaluation-header">
  <span class="model-badge">🤖 Sonnet評価</span>
  <span class="model-name">{SONNET_MODEL}</span>
</div>
<div class="evaluation-body" markdown="1">

{evaluation}

</div>
</div>
"""


def _compare_body(week_label: str, present: list, evaluation: str) -> str:
    """比較ページ本文 / トップページで共通の「ヘッダー + パネル + 評価」HTML"""
    return (
        f"{build_compare_header_html(week_label, present)}\n\n"
        f"{build_panels_html(present)}\n"
        f"{_evaluation_html(evaluation)}"
    )


def update_top_page(week_label: str, present: list, evaluation: str) -> None:
    """index.md を最新比較コンテンツ + 過去記事グリッドで完全に書き換える"""
    baseurl = "{{ site.baseurl }}"

    # 過去記事グリッド: モデル比較 + 各エンジン週次 + 月次まとめ
    cols = []
    cols.append(
        '<div class="past-col">\n'
        '<h3>🔬 モデル比較</h3>\n'
        '<ul class="article-list compact">\n'
        f'{extract_li_items(PROJECT_DIR / "articles/compare/index.md")}\n'
        '</ul>\n'
        f'<a href="{baseurl}/articles/compare/" class="view-all">すべて見る →</a>\n'
        '</div>'
    )
    for eng in ENGINES:
        cols.append(
            '<div class="past-col">\n'
            f'<h3>{eng["past_title"]}</h3>\n'
            '<ul class="article-list compact">\n'
            f'{extract_li_items(PROJECT_DIR / eng["archive_index"])}\n'
            '</ul>\n'
            f'<a href="{baseurl}/{eng["archive_href"]}" class="view-all">すべて見る →</a>\n'
            '</div>'
        )
    cols.append(
        '<div class="past-col">\n'
        '<h3>📅 月次まとめ</h3>\n'
        '<ul class="article-list compact">\n'
        f'{extract_li_items(PROJECT_DIR / "articles/monthly/index.md")}\n'
        '</ul>\n'
        f'<a href="{baseurl}/articles/monthly/" class="view-all">すべて見る →</a>\n'
        '</div>'
    )
    past_cols_html = "\n\n".join(cols)
    retired_html = " ／ ".join(
        f'<a href="{baseurl}/{r["href"]}">{r["title"]}</a>' for r in RETIRED_ENGINES
    )

    index_md = f"""---
layout: compare
title: 気象ニュースダイジェスト
---

{_compare_body(week_label, present, evaluation)}
<div class="past-articles">
<h2>📚 過去の記事</h2>
<div class="past-articles-grid">

{past_cols_html}

</div>
<p class="retired-engines">終了したモデルのアーカイブ: {retired_html}</p>
</div>
"""
    (PROJECT_DIR / "index.md").write_text(index_md, encoding="utf-8")
    log(f"index.md をトップ比較ページとして更新: {week_label}（{len(present)} モデル）")


def generate(week_file: str, week_label: str, year: str, force: bool = False) -> bool:
    compare_path = PROJECT_DIR / f"articles/compare/{year}-{week_file}.md"
    compare_index = PROJECT_DIR / "articles/compare/index.md"

    present = collect_present(year, week_file)
    present_slugs = {eng["slug"] for eng, _ in present}
    missing_required = REQUIRED_SLUGS - present_slugs
    if missing_required:
        log(f"SKIP: 必須エンジンの記事が未生成: {sorted(missing_required)}")
        return False

    log(f"比較対象: {[eng['slug'] for eng, _ in present]}")

    # Sonnet 評価（未生成 or --force 時に実行）
    evaluation = ""
    if not compare_path.exists() or force:
        evaluation = evaluate_with_sonnet(week_label, present)

    # 比較ページ（articles/compare/YYYY-MMDD.md）を生成
    if not compare_path.exists() or force:
        compare_md = f"""---
layout: compare
title: モデル比較（{week_label}）
---

{_compare_body(week_label, present, evaluation)}"""
        compare_path.parent.mkdir(parents=True, exist_ok=True)
        compare_path.write_text(compare_md, encoding="utf-8")
        log(f"比較ページ生成完了: {compare_path}")
    else:
        log(f"比較ページは既に存在します（スキップ）: {compare_path} （--force で再生成可）")

    # articles/compare/index.md を更新
    date_str = f"{year}-{week_file[:2]}-{week_file[2:]}"
    href = f"articles/compare/{year}-{week_file}"
    li = (
        f'  <li><a href="{{{{ site.baseurl }}}}/{href}">'
        f'{week_label}</a><span class="date">{date_str}</span></li>'
    )
    if insert_li_at_top_of_ul(compare_index, li):
        log("articles/compare/index.md 更新完了")

    # トップページを最新比較コンテンツで完全書き換え
    update_top_page(week_label, present, evaluation)

    # git commit & push
    files = [
        f"articles/compare/{year}-{week_file}.md",
        "articles/compare/index.md",
        "index.md",
    ]
    commit_msg = (
        f"{year}-{week_file} モデル比較ページを追加・トップページを更新\n\n"
        f"Co-Authored-By: generate_compare.py <noreply@local>"
    )
    try:
        for f in files:
            subprocess.run(["git", "add", f], cwd=PROJECT_DIR, check=True)
        subprocess.run(["git", "commit", "-m", commit_msg], cwd=PROJECT_DIR, check=True)
        subprocess.run(["git", "push", "origin", "main"], cwd=PROJECT_DIR, check=True)
        log("git commit & push 完了")
    except subprocess.CalledProcessError as e:
        log(f"git エラー: {e}")
        return False

    return True


def main():
    parser = argparse.ArgumentParser(description="複数モデル比較ページ生成（Sonnet評価付き）")
    parser.add_argument("--week-file",  required=True, help="MMDD形式（例: 0602）")
    parser.add_argument("--week-label", required=True, help="例: 5/26〜6/1")
    parser.add_argument("--year",       required=True, help="例: 2026")
    parser.add_argument("--force",      action="store_true", help="既存の比較ページを Sonnet 評価付きで再生成する")
    args = parser.parse_args()

    success = generate(args.week_file, args.week_label, args.year, force=args.force)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
