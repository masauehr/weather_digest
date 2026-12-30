# weather_digest — 気象ニュース自動生成システム

気象・気候・防災に関する最新情報を週次・月次で自動収集し、
Markdown記事としてGitHubに公開する自動化システム。

---

## 概要

macOS の launchd から Ollama（ローカルLLM 4種）と Claude Haiku（Claude Code CLI 経由）を呼び出し、
情報収集 → 記事生成 → git push までを自動化する。  
同じ週のニュースを計5モデルで記事化し、Claude Sonnet が評価付きの N カラム比較ページを自動生成する。

| タイミング | エンジン | 処理内容 |
|---|---|---|
| 毎週日曜 08:00 | Ollama（qwen3.6:35b-mlx） | 直近7日間の気象ニュースを収集 → 週次記事を生成・push |
| 毎週日曜 09:30 | Ollama（ornith-1.5:35b） | 同じ週の記事を別ファイルに生成・push |
| 毎週日曜 10:30 | Ollama（nemotron-3.5-lightning:30b-mlx） | 同じ週の記事を別ファイルに生成・push |
| 毎週日曜 11:00 | Ollama（qwen3.8:27b-mlx） | 同じ週の記事を別ファイルに生成・push |
| 毎週日曜 12:00 | Claude Haiku（Claude Code CLI） | 同じ週の記事を別ファイルに生成・push |
| 毎月第1日曜 08:00〜12:00 | 上記各エンジン | 週次記事に加えて月次まとめ記事も生成・push |
| 12:00 以降（Haiku完了後） | Claude Sonnet（Claude Code CLI） | 揃っている記事を読んで評価 → 評価付き比較ページを生成・push |

> **変更履歴**
> - 2026-05-31: プロジェクト新規作成
> - 2026-06-07: Haiku月次まとめ機能追加、Sonnet評価を比較ページに追加、`--force` オプション追加
> - 2026-07-25: Haiku・Sonnet評価を Anthropic API から Claude Code CLI（Pro/Maxサブスクリプション経由）に変更。APIクレジット残高切れによる自動実行停止を解消（ai_news プロジェクトと同じ方式）。ANTHROPIC_API_KEY が不要に
>   - 経緯: 2026-07-19（日）12:00 の自動実行が `anthropic.BadRequestError`（`Your credit balance is too low`）で2回リトライとも失敗し、Haiku週次記事・比較ページが未生成のまま放置されていた（Ollama版は正常終了）
>   - 対応: 上記方式変更後、2026-07-25 に `articles/haiku_weekly/2026-0719.md`（commit `fc2c7b2`）と `articles/compare/2026-0719.md`（commit `0a9e67c`）を手動バックフィル生成し、以降の自動実行も新方式に統一した
> - 2026-08-28: 比較対象にローカルLLM 2種（`ornith-1.5:35b` / `nemotron-3.5-lightning:30b-mlx`）を追加し、2モデル比較 → 4モデル比較に拡張
>   - `local_agent.py` に `--slug`（qwen / ornith / nemotron）を追加。ornith / nemotron は「secondary エンジン」で、README・トップ index.md は更新せず `articles/<slug>_weekly/index.md` のみ更新する
> - 2026-08-28: **agent_orchestrator（メタプロジェクト）と計測連携**。`local_agent.py` の `call_ollama()` と `haiku_agent.py` の `run_claude_cli()` に、トークン・時間・コストを共有台帳へ追記する数行を追加（挙動変更なし）。`run_claude_cli` は `--output-format json` + `capture_output` 化し `usage`/`total_cost_usd` を取得、CLI 出力テキストは `.result` をログ再表示。詳細は [agent-orchestrator](agent-orchestrator.md)
> - 2026-08-28: **フェーズ2 横展開**。`run_weather_haiku.sh` が Haiku 起動前に agent_orchestrator の `weather_prefetch` パイプライン（検索→本文取得→ローカルOllamaで圧縮要約）を実行し、結果を `haiku_agent.py --prefetch @file` で渡す。`haiku_agent.py` に `--prefetch` 引数と両プロンプトの `{prefetch}` 枠を追加。失敗時は Haiku 単独実行にフォールバック。
> - 2026-09-09: **Sonnet 比較評価の採点スコアを共有台帳へ記録**。`generate_compare.py` の `evaluate_with_sonnet` が評価プロンプト末尾で「5観点（情報の正確性／カバレッジ／独自性／読みやすさ／総合構成）を qwen 記事・Haiku 記事それぞれ 1〜5 で採点」した JSON を要求し、`orch_meter.parse_eval_scores` で抽出 → `record_eval("weather_digest", ...)` で `task="evaluate"` の 1 行を追記（比較ページ本文からは JSON を除去。baseline=qwen / candidate=haiku をスラグで特定）。判定は Δ = Haiku − qwen ≥ −0.3 で合格、集計は `orchestrator.cli report` の「品質評価」節。agent_orchestrator を import できないときはシムが no-op になり比較ページ生成は継続。
>   - `run_weather_ornith.sh`（09:30）・`run_weather_nemotron.sh`（10:30）と対応 plist を新規追加。ログは `weather_digest_<slug>.log`
>   - `generate_compare.py` を N モデル対応に一般化（`ENGINES` リストで定義、qwen と Haiku を必須、他は記事があれば追加）
> - 2026-09-22: 比較対象にローカルLLM `qwen3.8:27b-mlx` を追加（`--slug qwen38`、日曜11:00、`articles/qwen38_weekly/` `articles/qwen38_monthly/`）。5モデル比較に拡張
>   - あわせて secondary エンジン共通のバグを2件修正。(1) `_insert_li_at_top_of_ul`（`local_agent.py`）に重複挿入防止チェックを追加 — `update_index` が同じ引数で2回呼ばれるとアーカイブ一覧に同一行が重複する不具合があり、`articles/ornith_weekly/index.md` 等で実際に発生していたものを修正。(2) secondary の月次システムプロンプトに `update_index` の `month_label`/`month_path` 引数を明記 — 従来は月次モードでも week 引数しか案内しておらず、モデルが月次エントリを誤った href で週次アーカイブに登録してしまう不具合があった（`articles/ornith_weekly/index.md` に混入していた `2026-09` 行が実例）。既存の破損エントリ（`articles/ornith_weekly/index.md` の重複行・誤 href 行、`articles/monthly/index.md` の三重重複）はあわせて手動で除去した

---

## 成果物

| ファイル | 内容 | 生成エンジン | 更新頻度 |
|---|---|---|---|
| `articles/weekly/YYYY-MMDD.md` | qwen 週次記事 | Ollama qwen3.6 | 毎週日曜 08:00 |
| `articles/ornith_weekly/YYYY-MMDD.md` | ornith 週次記事（同じ週を別視点で生成） | Ollama ornith-1.5 | 毎週日曜 09:30 |
| `articles/nemotron_weekly/YYYY-MMDD.md` | nemotron 週次記事（同じ週を別視点で生成） | Ollama nemotron-3.5-lightning | 毎週日曜 10:30 |
| `articles/qwen38_weekly/YYYY-MMDD.md` | qwen3.8 週次記事（同じ週を別視点で生成） | Ollama qwen3.8 | 毎週日曜 11:00 |
| `articles/haiku_weekly/YYYY-MMDD.md` | Haiku 週次記事（同じ週を別視点で生成） | Claude Haiku | 毎週日曜 12:00 |
| `articles/compare/YYYY-MMDD.md` | 最大5モデル比較ページ + Sonnet評価 | generate_compare.py | 毎週日曜 12:00以降 |
| `articles/monthly/YYYY-MM.md` ほか `<slug>_monthly/` | 各エンジンの月次まとめ記事 | 各エンジン | 毎月第1日曜 |
| `articles/haiku_monthly/YYYY-MM.md` | Haiku 月次まとめ記事 | Claude Haiku | 毎月第1日曜 |
| `README.md` | 最新記事一覧（qwen / Haiku 分を自動更新） | — | 記事生成時 |

GitHub URL: https://github.com/masauehr/weather_digest  
公開サイト: https://masauehr.github.io/weather_digest/

---

## 仕組み（5エンジン並行 + Sonnet評価付き比較ページ自動生成）

### エンジン種別

| slug | モデル | 時刻 | 種別 | README / トップ index.md |
|---|---|---|---|---|
| `qwen` | qwen3.6:35b-mlx | 08:00 | primary | 更新する（従来どおり） |
| `ornith` | ornith-1.5:35b | 09:30 | secondary | 触らない（`articles/ornith_weekly/index.md` のみ更新） |
| `nemotron` | nemotron-3.5-lightning:30b-mlx | 10:30 | secondary | 触らない（`articles/nemotron_weekly/index.md` のみ更新） |
| `qwen38` | qwen3.8:27b-mlx | 11:00 | secondary | 触らない（`articles/qwen38_weekly/index.md` のみ更新） |
| `haiku` | claude-haiku-5-5 | 12:00 | primary | 更新する（従来どおり） |

secondary エンジンは `run_weather_<slug>.sh` → `local_agent.py --slug <slug>` で動く。
トップページ（`index.md`）は毎回 `generate_compare.py` が全置換するため、secondary は触らない。

### qwen 実行フロー（08:00）

```
launchd（毎週日曜 08:00）
  ↓
run_weather_ollama.sh が起動
  ↓
実行日分のファイル（articles/weekly/YYYY-MMDD.md）が存在する？
  ├─ Yes → スキップ（Haiku記事があれば比較ページのみ生成して終了）
  └─ No  → local_agent.py を起動（Ollama tool-calling エージェント）
              ↓
            ┌─ search_web()        DuckDuckGo で直近気象ニュースを検索
            ├─ fetch_url()         trafilatura / requests でページ取得
            ├─ write_article()     articles/weekly/ に記事を保存
            ├─ append_to_readme()  README.md にリンクを追加
            ├─ update_index()      index.md（GitHub Pages）を更新
            └─ git_commit_push()   git add / commit / push
              ↓
            Haiku記事が揃っていれば generate_compare.py を呼び出し
              ↓
            第1日曜なら月次記事（articles/monthly/YYYY-MM.md）も生成
```

### ornith / nemotron / qwen3.8 実行フロー（09:30 / 10:30 / 11:00）

```
launchd（毎週日曜 09:30 / 10:30 / 11:00）
  ↓
run_weather_ornith.sh / run_weather_nemotron.sh / run_weather_qwen38.sh が起動
  ↓
当該slugの週次記事（articles/<slug>_weekly/YYYY-MMDD.md）が存在する？
  ├─ Yes → スキップ
  └─ No  → local_agent.py --slug <slug> を起動（secondary モード）
              ↓
            ┌─ search_web() / fetch_url()   qwen と同じ情報収集
            ├─ write_article()              articles/<slug>_weekly/ に記事を保存
            ├─ update_index()               articles/<slug>_weekly/index.md のみ更新
            │                               （README・トップ index.md には触れない）
            └─ git_commit_push()            記事 + アーカイブ index を push
              ↓
            第1日曜なら月次記事（articles/<slug>_monthly/YYYY-MM.md）も生成
              ↓
            比較ページは生成しない（Haiku完了後に generate_compare.py がまとめて生成）
```

### Haiku 実行フロー（12:00）

```
launchd（毎週日曜 12:00）
  ↓
run_weather_haiku.sh が起動
  ↓
Haiku記事（articles/haiku_weekly/YYYY-MMDD.md）が存在する？
  ├─ Yes → スキップ（Ollama記事があれば比較ページのみ生成して終了）
  └─ No  → haiku_agent.py を起動（mode=weekly）
              ↓
            Claude Code CLI（Pro/Maxサブスクリプション、ANTHROPIC_API_KEYは明示的に除去）を
            subprocess 起動し、WebSearch/WebFetch/Write/Read のみ許可した状態で
            articles/haiku_weekly/ に記事を1本だけ書かせる
              ↓
            CLI終了後、haiku_agent.py（Python側）が決定論的に後処理:
            ┌─ append_to_readme()  README.md の Haiku 週次セクションにリンク追加
            ├─ update_index()      index.md の Haiku 週次セクションを更新
            └─ git_commit_push()   git add / commit / push
              ↓
            第1日曜なら haiku_agent.py を再起動（mode=monthly）
              ↓
            articles/haiku_monthly/YYYY-MM.md を生成
              ↓
            Ollama記事が揃っていれば generate_compare.py を呼び出し
```

### 比較ページ生成（generate_compare.py）

```
generate_compare.py
  ↓
ENGINES（qwen / ornith / nemotron / qwen38 / haiku）のうち
articles/<weekly_dir>/YYYY-MMDD.md が存在するものを収集
  ├─ qwen または haiku が欠けている → スキップ
  └─ qwen と haiku が揃っている     →
        ↓
      Claude Sonnet（CLIエイリアス `sonnet`）が揃っている記事（2〜5本）を読んで評価を生成
        ↓
      articles/compare/YYYY-MMDD.md を作成（N枚のパネル + Sonnet評価セクション）
      articles/compare/index.md を更新
      index.md をトップ比較ページとして書き換え（N枚のパネル + 過去記事グリッド）
      git add / commit / push
```

> ornith / nemotron / qwen38 の記事がその週に無ければ、その分のパネルは省略されて生成は続行する。

---

## ファイル構成

```
weather_digest/
├── SPEC.md                                    # 情報収集・記事生成の仕様
├── CLAUDE.md                                  # 自動実行時の動作指示
├── articles/
│   ├── weekly/YYYY-MMDD.md                   # qwen 週次記事
│   ├── ornith_weekly/YYYY-MMDD.md            # ornith 週次記事
│   ├── nemotron_weekly/YYYY-MMDD.md          # nemotron 週次記事
│   ├── qwen38_weekly/YYYY-MMDD.md            # qwen3.8 週次記事
│   ├── haiku_weekly/YYYY-MMDD.md             # Haiku 週次記事
│   ├── compare/YYYY-MMDD.md                  # モデル比較ページ（Sonnet評価付き）
│   ├── monthly/YYYY-MM.md                    # qwen 月次まとめ
│   ├── ornith_monthly/YYYY-MM.md             # ornith 月次まとめ
│   ├── nemotron_monthly/YYYY-MM.md           # nemotron 月次まとめ
│   ├── qwen38_monthly/YYYY-MM.md             # qwen3.8 月次まとめ
│   ├── haiku_monthly/YYYY-MM.md              # Haiku 月次まとめ
│   └── topics/YYYY-MM-DD_slug.md             # 深掘りトピックス（手動）
├── _layouts/
│   ├── default.html                           # 記事用レイアウト
│   └── compare.html                           # 比較・評価用レイアウト（各モデル色・Sonnet評価CSS含む）
└── scripts/
    ├── local_agent.py                          # Ollama エージェント（--slug で qwen/ornith/nemotron/qwen38 切替）
    ├── haiku_agent.py                          # Claude Haiku エージェント（週次・月次対応）
    ├── generate_compare.py                     # 比較ページ生成 + Sonnet評価（N モデル対応）
    ├── run_weather_ollama.sh                   # qwen実行スクリプト（launchd 08:00）
    ├── run_weather_ornith.sh                   # ornith実行スクリプト（launchd 09:30）
    ├── run_weather_nemotron.sh                 # nemotron実行スクリプト（launchd 10:30）
    ├── run_weather_qwen38.sh                   # qwen3.8実行スクリプト（launchd 11:00）
    ├── run_weather_haiku.sh                    # Haiku実行スクリプト（launchd 12:00）
    ├── com.user.weather_digest_ollama.plist    # launchd設定（08:00）
    ├── com.user.weather_digest_ornith.plist    # launchd設定（09:30）
    ├── com.user.weather_digest_nemotron.plist  # launchd設定（10:30）
    ├── com.user.weather_digest_qwen38.plist    # launchd設定（11:00）
    └── com.user.weather_digest_haiku.plist     # launchd設定（12:00）
```

---

## 収集対象トピック

| カテゴリ | キーワード例 |
|---|---|
| 🌩️ 顕著な気象現象 | 台風・大雨・線状降水帯・特別警報・記録的高温 |
| 🌡️ 気候変動・温暖化 | IPCC・COP・エルニーニョ・ラニーニャ・WMO報告 |
| 🤖 気象AI・技術 | GraphCast・AIFS・Pangu-Weather・数値予報 AI |
| 🛡️ 防災気象情報 | 気象庁新サービス・避難情報・防災DX |
| 🌐 海外気象動向 | WMO・NOAA・ECMWF の最新発表 |

情報源:
- 気象庁プレスリリース: https://www.jma.go.jp/jma/press/
- WMO: https://wmo.int/
- ウェザーニュース: https://weathernews.jp/
- tenki.jp（日本気象協会）: https://tenki.jp/

---

## launchd 設定

### 登録済みジョブ

```
~/Library/LaunchAgents/com.user.weather_digest_ollama.plist    毎週日曜 08:00
~/Library/LaunchAgents/com.user.weather_digest_ornith.plist    毎週日曜 09:30
~/Library/LaunchAgents/com.user.weather_digest_nemotron.plist  毎週日曜 10:30
~/Library/LaunchAgents/com.user.weather_digest_qwen38.plist    毎週日曜 11:00
~/Library/LaunchAgents/com.user.weather_digest_haiku.plist     毎週日曜 12:00
```

### 登録コマンド

```bash
cp ~/projects/weather_digest/scripts/com.user.weather_digest_ollama.plist   ~/Library/LaunchAgents/
cp ~/projects/weather_digest/scripts/com.user.weather_digest_ornith.plist   ~/Library/LaunchAgents/
cp ~/projects/weather_digest/scripts/com.user.weather_digest_nemotron.plist ~/Library/LaunchAgents/
cp ~/projects/weather_digest/scripts/com.user.weather_digest_qwen38.plist   ~/Library/LaunchAgents/
cp ~/projects/weather_digest/scripts/com.user.weather_digest_haiku.plist    ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.user.weather_digest_ollama.plist
launchctl load ~/Library/LaunchAgents/com.user.weather_digest_ornith.plist
launchctl load ~/Library/LaunchAgents/com.user.weather_digest_nemotron.plist
launchctl load ~/Library/LaunchAgents/com.user.weather_digest_qwen38.plist
launchctl load ~/Library/LaunchAgents/com.user.weather_digest_haiku.plist
```

### 登録確認

```bash
launchctl list | grep weather_digest
# → com.user.weather_digest_ollama     待機中（PID: -）
# → com.user.weather_digest_ornith     待機中（PID: -）
# → com.user.weather_digest_nemotron   待機中（PID: -）
# → com.user.weather_digest_qwen38     待機中（PID: -）
# → com.user.weather_digest_haiku      待機中（PID: -）
```

---

## 手動実行

```bash
# 各ローカルLLM版を今すぐ実行
bash ~/projects/weather_digest/scripts/run_weather_ollama.sh    # qwen（08:00相当）
bash ~/projects/weather_digest/scripts/run_weather_ornith.sh    # ornith（09:30相当）
bash ~/projects/weather_digest/scripts/run_weather_nemotron.sh  # nemotron（10:30相当）
bash ~/projects/weather_digest/scripts/run_weather_qwen38.sh    # qwen3.8（11:00相当）

# Haiku版（12:00相当）を今すぐ実行
bash ~/projects/weather_digest/scripts/run_weather_haiku.sh

# 比較ページのみ手動生成（qwen と Haiku が揃っていれば実行可。ornith / nemotron / qwen38 はあれば追加）
python3 ~/projects/weather_digest/scripts/generate_compare.py \
  --week-file 0607 --week-label "5/31〜6/7" --year 2026

# 既存の比較ページをSonnet評価付きで再生成（--force）
python3 ~/projects/weather_digest/scripts/generate_compare.py \
  --week-file 0607 --week-label "5/31〜6/7" --year 2026 --force

# ログ確認
tail -f ~/projects/weather_digest/weather_digest.log           # qwen
tail -f ~/projects/weather_digest/weather_digest_ornith.log    # ornith
tail -f ~/projects/weather_digest/weather_digest_nemotron.log  # nemotron
tail -f ~/projects/weather_digest/weather_digest_qwen38.log    # qwen3.8
tail -f ~/projects/weather_digest/weather_digest_haiku.log     # Haiku
```

---

## 使用モデル

| 役割 | モデル | 種別 |
|---|---|---|
| 週次・月次記事生成（08:00） | `qwen3.6:35b-mlx` | Ollama ローカルLLM |
| 週次・月次記事生成（09:30） | `ornith-1.5:35b` | Ollama ローカルLLM |
| 週次・月次記事生成（10:30） | `nemotron-3.5-lightning:30b-mlx` | Ollama ローカルLLM |
| 週次・月次記事生成（11:00） | `qwen3.8:27b-mlx` | Ollama ローカルLLM |
| 週次・月次記事生成（12:00） | `claude-haiku-5-5`（Claude Haiku 5.5・2026-12-23〜。それ以前は 4.5） | Claude Code CLI（Pro/Maxサブスクリプション）|
| 比較ページ評価 | `sonnet`（CLIエイリアス＝最新Sonnet） | Claude Code CLI（Pro/Maxサブスクリプション）|

Ollama モデルの変更（一時的）: 各 run スクリプトは `OLLAMA_MODEL` 環境変数でモデルを上書きできる。

```bash
OLLAMA_MODEL=qwen3.6:27b-mlx bash ~/projects/weather_digest/scripts/run_weather_ollama.sh
OLLAMA_MODEL=nemotron-3.5-lightning:30b bash ~/projects/weather_digest/scripts/run_weather_nemotron.sh
```

比較対象エンジンの追加・変更は `local_agent.py` の `ENGINES` と
`generate_compare.py` の `ENGINES` リスト、および対応する run スクリプト・plist を編集する。

---

## 追加ローカルLLM 2種の選定根拠（2026-08-28）

`ornith-1.5:35b` と `nemotron-3.5-lightning:30b-mlx` を比較対象に追加したのは、
別プロジェクト local_agent の実測比較「ローカルLLM実測比較」（2026-08-26、
<https://masauehr.github.io/local_agent/>）で両モデルが Ollama の tool-calling エージェントとして
**ファイル作成〜git push まで完走できる**ことを確認済みだったため。同記事からの引用:

| 指標（local_agent の計測） | qwen3.6 | ornith-1.5:35b | nemotron-3.5-lightning:30b-mlx |
|---|---|---|---|
| コード生成 平均時間 | 88.9秒 | **26.1秒（最速、qwen3.6の約3倍速）** | 80.4秒 |
| コード生成 PASS率 | — | 3/3 | 3/3 |
| ツール呼び出しエージェント 完走時間 | — | **158.5秒（最速）** | 291.5秒 |
| エージェントタスク | — | PASS（8ターンで完走） | PASS（8ターンで完走） |
| 総括での位置付け | 基準 | 「生成速度・エージェント安定性ともに最有力」 | 「実績重視・手堅い選択肢」 |

> local_agent 記事の要点: 「**コード生成単体の比較と、エージェントとしての比較は別物**」。
> `nemotron` は「出力にコードブロック二重ネストの癖がある点だけ後処理側で要注意」と明記されている。
> なお、当マニュアル既出の `local-llm-agent.md`（2026-08-16 検証）では
> `nemotron-3.5-lightning:30b-mlx` はプリフィル約850〜1,080 tok/s と高速な一方、
> デコード側で5分タイムアウトが頻発する、との記録もある。

### weather_digest での先行テスト実行（2026-08-28、週 `0828`）

launchd の初回稼働（日曜）を待たず、`run_weather_ornith.sh` / `run_weather_nemotron.sh` を手動実行して
本パイプラインでの挙動を確認した。

| モデル | 生成記事 | サイズ | トピック数 | 所要（ターン数） | 結果 |
|---|---|---|---|---|---|
| ornith-1.5:35b | `articles/ornith_weekly/2026-0828.md` | 約9.6 KB | 7 | 約2分（12ターン） | 記事生成〜push まで完走 |
| nemotron-3.5-lightning:30b-mlx | `articles/nemotron_weekly/2026-0828.md` | 約4.0 KB | 8 | 約3分（16ターン） | 記事生成〜push まで完走 |

- どちらも secondary エンジンとして README・トップ `index.md` を触らず、自分のアーカイブ一覧のみ更新することを確認。
- `nemotron` は local_agent の所見どおり情報量が少なめで、出典 URL に実在しない形式のもの（`https://news.web.nhk/...` など）が混じっていた。これは比較ページ＋Sonnet 評価で可視化される想定。
- 懸念された `nemotron` のデコード5分タイムアウトは、この2回の実行では発生せず完走した。

---

## GitHub Pages

| ページ | URL |
|---|---|
| トップ（最新比較 + Sonnet評価） | https://masauehr.github.io/weather_digest/ |
| qwen週次一覧 | https://masauehr.github.io/weather_digest/articles/weekly/ |
| ornith週次一覧 | https://masauehr.github.io/weather_digest/articles/ornith_weekly/ |
| nemotron週次一覧 | https://masauehr.github.io/weather_digest/articles/nemotron_weekly/ |
| qwen3.8週次一覧 | https://masauehr.github.io/weather_digest/articles/qwen38_weekly/ |
| Haiku週次一覧 | https://masauehr.github.io/weather_digest/articles/haiku_weekly/ |
| モデル比較一覧（Sonnet評価付き） | https://masauehr.github.io/weather_digest/articles/compare/ |
| qwen月次まとめ一覧 | https://masauehr.github.io/weather_digest/articles/monthly/ |
| ornith月次まとめ一覧 | https://masauehr.github.io/weather_digest/articles/ornith_monthly/ |
| nemotron月次まとめ一覧 | https://masauehr.github.io/weather_digest/articles/nemotron_monthly/ |
| qwen3.8月次まとめ一覧 | https://masauehr.github.io/weather_digest/articles/qwen38_monthly/ |
| Haiku月次まとめ一覧 | https://masauehr.github.io/weather_digest/articles/haiku_monthly/ |

Jekyll テーマ: カスタム（`_layouts/default.html`・`_layouts/compare.html`）

---

## Sonnet評価の仕様

比較ページ生成時（`generate_compare.py`）に Claude Sonnet（Claude Code CLI経由、`--model sonnet`）が自動実行される。

### 評価の観点

| 項目 | 内容 |
|---|---|
| 情報の正確性・信頼性 | 公的機関の情報が適切に引用されているか |
| トピックのカバレッジ | 重要な気象イベントを網羅しているか |
| 各モデルの独自性・強み | そのモデルにしかない情報・視点は何か（モデルごとに簡潔に） |
| 読みやすさ・構成 | 見出し・要約・情報の整理がわかりやすいか |
| 総合評価 | 今週の順位付けと、最も有用な記事を書いたモデルとその理由 |

### 評価の再実行（手動・臨時）

比較ページが既に存在する場合は `--force` を付けて再生成する:

```bash
python3 ~/projects/weather_digest/scripts/generate_compare.py \
  --week-file MMDD --week-label "M/D〜M/D" --year YYYY --force
```

---

## トラブルシューティング

### Ollamaに接続できない

```bash
ollama serve  # 起動
curl http://localhost:11434/api/tags  # 疎通確認
```

### Claude Code CLI が見つからない / 失敗する

```bash
# CLI の存在確認
ls -la ~/.local/bin/claude

# サブスクリプション認証状態の確認（ログイン画面が出る場合は再ログイン）
claude --print --model haiku "こんにちは"
```

`--max-budget-usd` の上限に達すると失敗するため、ログに `budget` 関連のエラーが出ていないか確認する。

### 記事が生成されない（最大ターン数到達）

`FORCE_WRITE_TURN`（デフォルト14ターン）を超えると記事生成を強制促進する。  
それでも失敗する場合はログを確認:

```bash
tail -100 ~/projects/weather_digest/weather_digest.log
```

### 比較ページが生成されない

両記事が揃っているか確認し、手動生成:

```bash
ls ~/projects/weather_digest/articles/weekly/
ls ~/projects/weather_digest/articles/haiku_weekly/
python3 ~/projects/weather_digest/scripts/generate_compare.py \
  --week-file MMDD --week-label "M/D〜M/D" --year YYYY
```

### Sonnet評価だけ再実行したい

```bash
python3 ~/projects/weather_digest/scripts/generate_compare.py \
  --week-file MMDD --week-label "M/D〜M/D" --year YYYY --force
```

### 偽情報・不審サイトを見つけたとき（2026-10-07 の対応例）

10/4週で「気象庁がAI台風進路予測を実運用し精度30%向上」という偽情報の疑いがあるニュースを、
複数モデルが不審サイト（nihonnews.jp.net）の出典付きで掲載した。対応手順:

1. `grep -rn "不審ドメイン" articles index.md` で全出現箇所を洗い出す
2. 各モデルの記事・月次・トップ（index.md）から出典リンクを削除（表内は「リンク削除」表記に置換）
3. `articles/compare/` と `index.md` の Sonnet 評価欄に注意喚起（⚠️）を追記
4. `--force` で評価を再生成すると注意喚起が消えるので、再生成後は手で再追記する

5. 研究段階の事実があれば補足を併記する（例: JMSJ 2025-018 で2日先進路誤差が最大19%改善、台風進路予測へのAI活用は気象庁「数値予報戦略」の2030年ごろの開発項目）

### 危ないリンクの掲載防止（link_guard、2026-10-07 導入）

`scripts/link_guard.py` が、公開前に記事内の全リンクを自動検査する（全5モデル共通）。

| 判定 | 条件 | 記事での扱い |
|---|---|---|
| 許可 | `.go.jp` などの公的機関、または `ALLOW_DOMAINS`（気象庁・WMO・主要報道機関など） | リンクをそのまま残す |
| 拒否 | `BLOCK_DOMAINS`（nihonnews.jp.net など）、または `jp.net` などの疑似ドメイン | 「（不審サイトのためリンク削除）」に置換。取得自体も禁止 |
| 未確認 | 上記以外（個人ブログ・SNSなど） | 「（未確認の出典のためリンク省略）」に置換 |

- Sonnet 評価は、これらの注記や裏付けのない断定的な主張があれば、評価冒頭で注意喚起する
- 信頼できる出典が省略されていたら、ログの `link_guard:` 行を見て `ALLOW_DOMAINS` に追加する
- 不審サイトを見つけたら `BLOCK_DOMAINS` に追加する

### ローカル専用ファイルの管理（2026-10-07 変更）

- `CLAUDE.md` と launchd の plist（`scripts/com.user.weather_digest_*.plist`）は公開しない。実体は非公開リポジトリ
  `masauehr/local_configs` に置き、weather_digest にはシンボリックリンクを置いている（詳しくは local-configs.md）。
- `CLAUDE.md` は全履歴から `git filter-repo` で削除し強制 push した。
- 実行スクリプト（`run_weather_*.sh`）と Python スクリプトの絶対パスは、ファイル位置からの相対解決に書き換えた。
- launchd 登録手順の `cp scripts/com.user.*.plist ~/Library/LaunchAgents/` はシンボリックリンク経由でそのまま使える。

## 比較用ローカルLLMを nemotron から muse-glimmer-1.5 へ交代（2026-12-23追記）

- **交代の理由**: Sonnet 評価の「今週の順位」を集計できた9週で nemotron は最下位が3回と最も多く、平均順位も下位。ローカルLLM追加検証（コード生成・エージェント・ニュース作成）でも下位だった。
- **新モデル**: `muse-glimmer-1.5`（Meta製30B・Apache 2.0）。`local_agent.py --slug muse`、日曜 10:30、保存先 `articles/muse_weekly/`（月次は `muse_monthly/`）。**Ollama v0.40.25 以上が必須**。
- **launchd**: `com.user.weather_digest_nemotron` を停止して `~/Library/LaunchAgents/disabled/` へ退避、`com.user.weather_digest_muse`（plist は非公開リポジトリ `local_configs/weather_digest/scripts/`）を登録。`run_weather_nemotron.sh` は手動再実行用に残置。
- **比較ページ**: `generate_compare.py` の ENGINES を nemotron → muse に変更。トップの「過去の記事」の下に、終了したモデル（nemotron）の過去記事へのリンクを `RETIRED_ENGINES` で表示。過去の比較ページ（静的）とレイアウトの nemotron CSS は残置。

## Haiku を claude-haiku-5-5 に変更（2026-12-23）
- 実行スクリプトの `HAIKU_MODEL` 既定値・`haiku_agent.py` の `DEFAULT_MODEL` を `haiku`（Claude Code CLI のエイリアス＝Haiku 4.5 に解決）から `claude-haiku-5-5` に変更。比較ページ・採点プロンプト・記事先頭行の表記も 5.5 に更新。
- 確認: `claude -p --model claude-haiku-5-5` が実際に `claude-haiku-5-5` で応答（サブスクのCLI経由で利用可）。Claude Code 2.1.282 では未認識モデルの警告が出ていたが、2.1.357 への更新で解消（下記）。
- 注意: 比較ページの過去分・過去の採点（4.5）と文体・評価が変わる可能性。戻すときは `HAIKU_MODEL=claude-haiku-4-5` を環境変数で指定（Claude Code 2.1.357 以降はエイリアス `haiku` も 5.5 に解決されるため、4.5 に戻すには明示が必要）。

### Claude Code を 2.1.357 に更新（2026-12-23）
- `claude update` で 2.1.282 → 2.1.357。`claude-haiku-5-5` の「未認識モデル」警告（stderr）と200k想定が解消。
- CLI エイリアス `haiku` が **Haiku 5.5 に解決される**ようになった（旧版は 4.5）。`agent_orchestrator` の CLI 経由 Haiku（`name = "haiku"`）も同様に 5.5 になる。API版の非常用（`claude-haiku-4-5-20251001`）は固定のまま。

### Sonnet の指定をエイリアスに統一（2026-12-23）
- 比較評価の Sonnet は実際の呼び出しがすでに CLI エイリアス `sonnet` だった。表示用の `SONNET_MODEL` が古い `claude-sonnet-4-6` のままだったため `sonnet` に統一（Claude Code 2.1.357 では `claude-sonnet-5-6` に解決される）。過去の評価ページの表記は当時のまま。

## muse-glimmer-1.5 の 500 エラー修正（2026-12-29）
- 症状: `-muse` のジョブが定期実行で `500 Server Error`（`/api/chat`）になり失敗（12/25〜27）。
- 原因: ツール結果にツール名がなかった。サーバーログ `/opt/homebrew/var/log/ollama.log` に `glimmer: tool message has no name or call ID`。
- 対処: `scripts/local_agent.py` のツール結果に `"tool_name": name` を追加。ツールを使うローカルモデルを足すときは、この形で返す。

## LLM-jp-4.2 8B の本番入力での試行（2026-12-30）
Ollama に載らない国産モデル LLM-jp-4.2 8B（Q4_K_M・公式 GGUF）を、weather_digest の本番パイプライン（検索＋気象庁ページ取得＋記事保存のエージェント）で試した。llama-server（`-c 65536 --jinja`）＋変換サーバー `local_agent/code_gen_bench/muse_bench_2026-12/ollama_shim.py`（Ollama 形式→OpenAI 互換）経由。手順の一般化は `local_agent/HF_MODEL_TEST.md`。
- **追加した仕組み（既定の動作は変えない）**: 環境変数 `OLLAMA_BASE`（`local_agent.py` の接続先。既定 `http://localhost:11434`）と `LOCAL_AGENT_NO_PUSH=1`（`git_commit_push` を実行せず記事生成だけで終える。試行用）。`scripts/local_agent.py` の `ENGINES` に `llmjp`（LLM-jp 用）と `musetest`（同日比較用の muse）を追加。実行は `scripts/run_weather_llmjp.sh`（`OLLAMA_BASE` の既定は変換サーバー `http://127.0.0.1:11500`）。
- **結果（同じ日の検索入力で muse-glimmer-1.5 と比較）**:
  - LLM-jp: 生成できた（約1分15秒・6トピック）。muse: 生成できた（約4分20秒・7トピック）。
- **Haiku の比較**: muse が優位（muse 3点・LLM-jp 2点）。LLM-jp は検索結果の残骸表記（「search results」）が本文に残り、夏の台風6号・10号・18号と7〜9月の3か月予報を今週の話題として書き、気象庁の AI 導入などを出典なしで断定した。
- **所見**: LLM-jp は速いが、ツール呼び出しの手順を守れない（経済は記事をチャットに書いただけで保存ツールを呼ばず失敗）。出典のない断定、古い検索結果（夏の台風・7〜9月予報）を今週の話題として扱う、固有名詞の取り違え（Anthropic と DeepMind の混同）が目立った。**本番へ入れる根拠はなく、muse を維持**。
- 参考: 12/25〜27 の muse 定期実行の 500 エラーは、上記「ツール結果に tool_name が無かった」修正済みの件。同じ条件で 12/30 に muse が3本とも完走した（修正の確認）。
- 試行で生成した記事（`articles/llmjp_weekly/・articles/musetest_weekly/`）は検証用で、**結果を上に記録したうえで 2026-12-30 に削除した**（コミットしていない）。定期実行（launchd）は登録していない。`local_agent.py` の ENGINES の `llmjp`・`musetest` は試行の再現用に残す。
- **最終結論（12/30）**: OpenClaw の並行運用でも天気は NG（比較は muse 優位）だったため、LLM-jp-4.2 8B は使わない方針にし、モデルも削除した。
