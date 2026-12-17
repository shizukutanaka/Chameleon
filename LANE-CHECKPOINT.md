# LANE-CHECKPOINT

- 状態: 完了
- ブランチ: lane/chameleon-rsi-measure
- 開始: 2026-12-17

## 段階
- [x] pristine 実測完了
- [x] patterns 適用完了
- [x] 実装完了
- [x] 最終検証完了

## 再開メモ
- pristine main `1bbe76c` の pytest: bare collected 646 / 622 passed / 3 failed / 37 skipped; numpy-only collected 736 / 704 passed / 3 failed / 38 skipped; numpy+scipy collected 813 / 799 passed / 3 failed / 14 skipped。3失敗は root が chmod 制限を無視する環境要因として pristine/修正後で一致。
- P-13 を1件修正: core.py の stdlib fallback normalize から測定 1,000,000 channel samples cap と gain 適用 10,000,000 channel samples cap を除去。`tests/test_long_file_normalization.py` を追加。
- 負の確認: 追加テストは pristine で 1 failed (10.70s)。pristine probe は gain 95.19755351681957（正しくは約0.95）。write cap probe では pristine が partial output を残して失敗し、fixed は完全な output で成功。
- 修正後 pytest: bare collected 647 / 623 passed / 3 failed / 37 skipped; numpy-only collected 737 / 705 passed / 3 failed / 38 skipped; numpy+scipy collected 814 / 800 passed / 3 failed / 14 skipped。`-W error::RuntimeWarning` も同じ 800 passed / 3 failed / 14 skipped。件数は減っていない。
- `validation_test.py`: 6 passed / 0 failed。`python -m compileall -q .`: exit 0。
- 詳細は REPORT.md。コミット・push 前の最終状態。
