状態: 完了

済んだこと:
- pristine archive `/tmp/ch-tasksnull-pristine.ndqHSs` で collection shape を実測した。`tasks: null/int/float/bool` は build 時に素の `TypeError`、empty string/bytes/dict/bytearray/memoryview/set/frozenset は 0 件 workflow として受理、非 empty string/bytes/dict は要素位置へ化けた `ValueError` だった。中断後に `/tmp/ch-tasksnull-pristine.L2JS5H` へ再展開して同じ probe を再確認した。
- `conditions`/`metadata` は build では全型受理され、conditional/loop 実行時に非 object が素の `AttributeError` になることを実測した。truthy な非 object condition 要素も素の `AttributeError` だった。
- `batch_automation` が CLI/REST に wire されていないことを `main.py --help` と import 検索で確認した。live CLI INPUT(3) 経路はないが、修正後 `ValueError` が `main._error_kind` で `input` と分類されることは確認した。
- `WorkflowBuilder.from_dict` に collection-level validation を入れた。`tasks` の text/binary/mapping/set 系と非 iterable、`conditions`/`metadata` の非 object、非 object condition entryを、field/typeつき `ValueError` で拒否する。
- 回帰テスト `tests/test_workflow_collection_shape.py`（51件）を追加し、pristine archive では3構成とも `41 failed, 10 passed`、修正後 targeted では bare `128 passed`（既存 workflow/batch tests 込み）、`-W error::RuntimeWarning` でも `128 passed` を確認した。
- compileall、validation_test.py、module demo の pristine/修正後一致、direct/JSON/YAML/`BatchAutomation.create_workflow` probe を確認した。
- 修正後3構成全走を完了した。collected は bare 779 / numpy-only 869 / numpy+scipy 946（pristine からそれぞれ +51）。全走は bare `3 failed, 754 passed, 38 skipped`、numpy-only `3 failed, 837 passed, 38 skipped`、numpy+scipy `3 failed, 932 passed, 14 skipped` で、失敗集合は3構成とも既知 chmod/root 3件のみ、pristine と一致した。
- 実装コミット `e0f28f77e48ac29ad1f64d2c8a03a684ac6f9fc7` を作成した。REPORT.md を確定した。
- `git push origin lane/chameleon-tasks-collection-null` は HTTPS 認証不可で exit 128（`fatal: could not read Username for 'https://github.com': terminal prompts disabled`）だった。

次:
- レーン作業は完了。push/取り込み/PR作成は本体側。残る次の種は REPORT.md §13 に記録。
