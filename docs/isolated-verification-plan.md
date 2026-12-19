# Isolated Verification Plan (Option B)

`soccercac` / `tactixcore-playground` などの実リポジトリを**一切汚さず・ブランチも切らず・別フォルダの中で完全にクリーンに検証**する手順です。

## 原則
1. **対象リポジトリを直接編集しない**: 読み取り専用スキャン、または別フォルダへのローカルクローン（`--no-hardlinks`）だけを使用します。
2. **認証情報・本番データを持ち込まない**: 検証フォルダは `.runtime/` と同様、Git 管理外の一時領域に作成し、完了後に丸ごと削除可能です。
3. **評価基準を事前固定する**: 起動・配線・40/60 評価・PolicyHarness・MCP・バックアップ復号の 6 観点で合否（`PASS` / `FAIL` / `UNMEASURED`）を記録します。

## ディレクトリ構成

```text
sandbox-verify/              # 元リポジトリの外に作る専用フォルダ
├── target-a/                # 対象Aの隔離コピー（git clone --no-hardlinks）
├── target-b/                # 対象Bの隔離コピー
├── cstack-workspace/        # cstack init で作る独立ワークスペース
└── reports/                 # 検証結果JSON/MD（元リポジトリへ戻さない）
```

## 実行手順（6フェーズ）

### Phase 1: 隔離サンドボックス作成
```bash
export SANDBOX="/path/to/sandbox-verify"
mkdir -p "$SANDBOX/reports"

# 元リポジトリのブランチや作業ツリーに触れずにコピー作成
git clone --no-hardlinks /path/to/repo-a "$SANDBOX/target-a"
git clone --no-hardlinks /path/to/repo-b "$SANDBOX/target-b"
```

### Phase 2: 読み取り専用ドリフト & 構造検証
```bash
uv run --locked cstack coevolve drift \
  --source "$SANDBOX/target-a:target-a" \
  --source "$SANDBOX/target-b:target-b" \
  --markdown > "$SANDBOX/reports/drift.md"
```
- 合否基準: `coverage_ratio == 1.0` または検出ギャップが `reports/drift.md` に記録され、パス・秘密・メールが含まれないこと。

### Phase 3: 独立ワークスペースへ `cstack` 導入 & MCP 接続テスト
```bash
uv run --locked cstack init --dir "$SANDBOX/cstack-workspace" --company-id verify-org --name "Verify Org"
uv run --locked cstack bootstrap --dir "$SANDBOX/target-a"
uv run --locked cstack check --dir "$SANDBOX/cstack-workspace"
uv run --locked cstack policy-check --dir "$SANDBOX/cstack-workspace" --context '{}'
```
- `target-a` の中で `antigravity` / `claude` / `codex` / `opencode` / `pi` を起動し、`.mcp.json` 経由で `cstack_policy_check` と `cstack_flywheel_eval` が呼べることを確認します。

### Phase 4: 実DB閉ループ & 暗号化バックアップ DR ドリル
```bash
uv run --locked cstack event --dir "$SANDBOX/cstack-workspace" --role demand --kind lead.captured --entity-id v-lead-1
uv run --locked cstack event --dir "$SANDBOX/cstack-workspace" --role billing --kind payment.settled --entity-id v-deal-1 --payload '{"revenue":"100000","cogs":"20000"}'
CSTACK_BACKUP_PASSPHRASE="verify-passphrase-2026" \
  uv run --locked cstack backup --dir "$SANDBOX/cstack-workspace" --encrypt > "$SANDBOX/reports/backup.json"
```
- 合否基準: `integrity_check == "ok"`, `encrypted == true`, `ledger verify` が `ok`。

### Phase 5: 隔離 Worktree & Live SSE ログ確認
```bash
uv run --locked cstack serve --dir "$SANDBOX/cstack-workspace" --port 8771
```
- ブラウザで `http://127.0.0.1:8771/` を開き、ペアリングコードでログイン。
- 6 タブ（`1`–`6` キー）を切り替え、Pick Ups / L1 40/60 / F2 / F3 / F5 / Backbone が表示され、`開発環境` タブで `mock` 実行 → SSE ログ表示 → 独立検証（`author != verifier`）が通ることを確認します。

### Phase 6: フィードバック回収 & クリーンアップ
- 発見した摩擦点（スキーマ不足・UXノイズ・MCP引数の使いづらさ）を `cstack` 側へ Issue/PR 候補として整理。
- 検証終了後に元リポジトリが一切変更されていないことを確認してから、`rm -rf "$SANDBOX"` で後片付けします。

## 完了判定チェックリスト
- [ ] 元リポジトリの `git status` / ブランチ一覧 / HEAD に一切変更がない
- [ ] ドリフトスキャン出力に機密・メール・絶対パスが含まれない
- [ ] 各エージェント CLI から `cstack mcp` の主要ツールが応答する
- [ ] 暗号化バックアップの復号 DR ドリルが `ok`
- [ ] UI の 6 タブ表示・`STOP` ラッチ・独立検証ゲートが期待通り動作する
- [ ] 検証中に発見した実務ギャップが次期 `cstack` PR 候補として言語化されている
