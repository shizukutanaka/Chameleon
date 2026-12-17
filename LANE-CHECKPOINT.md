状態: 完了

済んだこと:
- pristine main fb4a962 で workflow tasks 要素の形違いを probe し、非 object 要素の素の AttributeError、id/function 欠損の KeyError/AttributeError、nested function の TypeError、型違い field の受理を実測した。
- 回帰テスト `tests/test_workflow_task_shape.py`（52件）を追加し、pristine archive では3構成とも `50 failed, 2 passed`、修正後は3構成とも `52 passed` を確認した。
- `WorkflowBuilder.from_dict` の共通入口に要素位置つき ValueError の形検証を実装した。correct/minimal/complete workflow と module demo の valid DAG は受理/実行できることを確認した。
- compileall、validation_test.py、targeted `-W error::RuntimeWarning`、3構成 pytest 全走を実行した。collected は bare 718 / numpy-only 808 / numpy+scipy 885 で、基点からそれぞれ +52。失敗集合は3構成とも既知の chmod/root 環境3件のみ。
- 実装コミット `0d0de808f9d2bbfcdf1ccf7c51a5d666b6b281b2` を作成した。
- `git push origin lane/chameleon-tasks-shape` は HTTPS 認証不可で exit 128（`could not read Username for 'https://github.com'`）だった。REPORT.md に詳細を記録した。

次:
- レーン作業は完了。push/取り込み/PR作成は本体側。残る次の種は REPORT.md §10 に記録。
