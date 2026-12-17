# Chameleon workflow tasks 要素形検査レポート

- レーン: `lane/chameleon-tasks-shape`
- 基点: pristine main `fb4a9626d0d96783cb2a7779a65f52e9f08605a4`
- 実装コミット（検証対象の先端）: `0d0de808f9d2bbfcdf1ccf7c51a5d666b6b281b2`
- 実測日: 2026-12-18
- 実施範囲: `batch_automation.py` の workflow task 要素検証、回帰テスト `tests/test_workflow_task_shape.py`、`CHARTER.md` §9、このレポートとチェックポイントだけ。manifest 検証、normalize 等他機能、README、version、依存定義、CI 定義には触れていない。

## 1. pristine 再現

probe は bare venv の Python 3.12.3 で `WorkflowBuilder.from_dict` を直接呼んだ。file 経路については `from_json` / `from_yaml` がどちらも `from_dict` に集約することを source で確認し、JSON/YAML smoke でも同じ例外になることを後述する。pristine 側は `git archive fb4a962` を `/tmp/ch-tasks-pristine.GGAiJe` に展開した tree で測った。

入力は原則 `{"id": "w", "tasks": [<要素>]}` である。表の「受理」は build が返ったことだけを意味し、その task が実行可能または型契約適合であることを意味しない。

| 入力 | pristine | 修正後 |
| --- | --- | --- |
| valid task object | 受理 | 受理 |
| `"bad"` | `AttributeError: 'str' object has no attribute 'get'` | `ValueError: Workflow tasks[0] must be an object, got str` |
| `3` | `AttributeError: 'int' object has no attribute 'get'` | `ValueError: Workflow tasks[0] must be an object, got int` |
| `null` | `AttributeError: 'NoneType' object has no attribute 'get'` | `ValueError: Workflow tasks[0] must be an object, got NoneType` |
| `[]` | `AttributeError: 'list' object has no attribute 'get'` | `ValueError: Workflow tasks[0] must be an object, got list` |
| `{}` | `AttributeError: 'NoneType' object has no attribute 'get'` | `ValueError: Workflow tasks[0] is missing required key 'id'` |
| `{"id":"t"}`（function 欠損） | `AttributeError: 'NoneType' object has no attribute 'get'` | `ValueError: Workflow tasks[0] is missing required key 'function'` |
| name 欠損（id/function/inputs あり） | 受理 | 受理 |
| id 欠損 | `KeyError: 'id'` | `ValueError: Workflow tasks[0] is missing required key 'id'` |
| function: null | `AttributeError: 'NoneType' object has no attribute 'get'` | `ValueError: Workflow tasks[0] field 'function' must be an object, got NoneType` |
| function: string | `AttributeError: 'str' object has no attribute 'get'` | `ValueError: Workflow tasks[0] field 'function' must be an object, got str` |
| function: number | `AttributeError: 'int' object has no attribute 'get'` | `ValueError: Workflow tasks[0] field 'function' must be an object, got int` |
| function: list | `AttributeError: 'list' object has no attribute 'get'` | `ValueError: Workflow tasks[0] field 'function' must be an object, got list` |
| function: {} | `KeyError: 'name'` | `ValueError: Workflow tasks[0] function is missing required key 'name'` |
| builtin function name 欠損 | `KeyError: 'name'` | `ValueError: Workflow tasks[0] function is missing required key 'name'` |
| lambda expression 欠損 | `KeyError: 'expression'` | `ValueError: Workflow tasks[0] function is missing required key 'expression'` |
| script path 欠損 | `KeyError: 'path'` | `ValueError: Workflow tasks[0] function is missing required key 'path'` |
| id: null | 受理 | `ValueError: Workflow tasks[0] field 'id' must be a string, got NoneType` |
| id: int | 受理 | `ValueError: Workflow tasks[0] field 'id' must be a string, got int` |
| id: list | 受理 | `ValueError: Workflow tasks[0] field 'id' must be a string, got list` |
| name: null | 受理 | `ValueError: Workflow tasks[0] field 'name' must be a string, got NoneType` |
| name: int | 受理 | `ValueError: Workflow tasks[0] field 'name' must be a string, got int` |
| inputs: null | 受理 | `ValueError: Workflow tasks[0] field 'inputs' must be an object, got NoneType` |
| inputs: string | 受理 | `ValueError: Workflow tasks[0] field 'inputs' must be an object, got str` |
| inputs: list | 受理 | `ValueError: Workflow tasks[0] field 'inputs' must be an object, got list` |
| inputs: int | 受理 | `ValueError: Workflow tasks[0] field 'inputs' must be an object, got int` |
| dependencies: null | 受理 | `ValueError: Workflow tasks[0] field 'dependencies' must be an array, got NoneType` |
| dependencies: string | 受理 | `ValueError: Workflow tasks[0] field 'dependencies' must be an array, got str` |
| dependencies: object | 受理 | `ValueError: Workflow tasks[0] field 'dependencies' must be an array, got dict` |
| dependencies: int | 受理 | `ValueError: Workflow tasks[0] field 'dependencies' must be an array, got int` |
| dependencies: [int] | 受理 | `ValueError: Workflow tasks[0] field 'dependencies' entries must be strings, got int` |
| retry_count: null | 受理 | `ValueError: Workflow tasks[0] field 'retry_count' must be an integer, got NoneType` |
| retry_count: string | 受理 | `ValueError: Workflow tasks[0] field 'retry_count' must be an integer, got str` |
| timeout: string | 受理 | `ValueError: Workflow tasks[0] field 'timeout' must be a number or null, got str` |
| timeout: list | 受理 | `ValueError: Workflow tasks[0] field 'timeout' must be a number or null, got list` |
| priority: string | 受理 | `ValueError: Workflow tasks[0] field 'priority' must be an integer, got str` |
| tags: null | 受理 | `ValueError: Workflow tasks[0] field 'tags' must be an array, got NoneType` |
| tags: string | 受理 | `ValueError: Workflow tasks[0] field 'tags' must be an array, got str` |
| tags: object | 受理 | `ValueError: Workflow tasks[0] field 'tags' must be an array, got dict` |
| （参考）tasks 自体 null | `TypeError: 'NoneType' object is not iterable` | `TypeError: 'NoneType' object is not iterable` |
| （参考）tasks 自体 string | `AttributeError: 'str' object has no attribute 'get'` | `ValueError: Workflow tasks[0] must be an object, got str` |
| （参考）tasks 自体 object | `AttributeError: 'str' object has no attribute 'get'` | `ValueError: Workflow tasks[0] must be an object, got str` |
| （参考）tasks 自体 tuple | 受理（1件） | 受理（1件） |

nested function object については別 probe で型違いも測った。

| 入力 | pristine | 修正後 |
| --- | --- | --- |
| function.type: int | `ValueError: Unknown function type: 3` | `ValueError: Workflow tasks[0] function field 'type' must be a string, got int` |
| function.type: null | `ValueError: Unknown function type: None` | `ValueError: Workflow tasks[0] function field 'type' must be a string, got NoneType` |
| function.type: unknown string | `ValueError: Unknown function type: nope` | `ValueError: Workflow tasks[0] function field 'type' is unknown: 'nope'` |
| builtin module: int | `ValueError: Module '3' is not allowed` | `ValueError: Workflow tasks[0] function field 'module' must be a string, got int` |
| builtin module: list | `TypeError: unhashable type: 'list'` | `ValueError: Workflow tasks[0] function field 'module' must be a string, got list` |
| builtin module: 不許可文字列 | `ValueError: Module 'os' is not allowed` | `ValueError: Module 'os' is not allowed` |
| builtin name: int | `ValueError: Function '3' is not permitted` | `ValueError: Workflow tasks[0] function field 'name' must be a string, got int` |
| builtin name: list | `TypeError: unhashable type: 'list'` | `ValueError: Workflow tasks[0] function field 'name' must be a string, got list` |
| builtin name: 不許可文字列 | `ValueError: Function 'system' is not permitted` | `ValueError: Function 'system' is not permitted` |
| lambda expression: int | 受理 | `ValueError: Workflow tasks[0] function field 'expression' must be a string, got int` |
| lambda expression: list | 受理 | `ValueError: Workflow tasks[0] function field 'expression' must be a string, got list` |
| script path: int | `SecurityError: Script path must be absolute` | `ValueError: Workflow tasks[0] function field 'path' must be a path string, got int` |
| script path: list | `SecurityError: Script path must be absolute` | `ValueError: Workflow tasks[0] function field 'path' must be a path string, got list` |
| script path: null | `SecurityError: Script path must be absolute` | `ValueError: Workflow tasks[0] function field 'path' must be a path string, got NoneType` |

pristine 実測から分かったこと:

- 要素が string/number/null/list だと `task_config.get` に届き、素の `AttributeError` になった。
- `{}` や `{"id": "t"}` では、missing `function` が `None` になり、やはり素の `AttributeError` になった。
- `id` 欠損は素の `KeyError: 'id'`、`function` 内の必須キー欠損は素の `KeyError` だった。
- `id`/`name`/`inputs`/`dependencies`/`retry_count`/`timeout`/`priority`/`tags` の型違いは build 時には広く受理された。一部は executor で `**inputs`、priority queue、timeout、metadata 化に使われるため、正しい task の形ではない。
- nested function の list 型 module/name は `TypeError: unhashable type: 'list'` だった。int や unknown string は既に `ValueError` だったものの、どの task 要素か分からない。
- lambda の expression が int/list でも build 時は受理された。実行時に template evaluator へ届く値なので文字列が形である。
- script path は pristine でも `SecurityError` になったが、int/list/null が stringification と path validation を通り抜けた結果のエラーであり、形違いの理由ではなかった。
- 参考 probe として `tasks` 自体が null の場合は修正後も `TypeError: 'NoneType' object is not iterable` のままである。これは要素レベルではなく collection レベルの形なので、このレーンの修正対象には入れず、残件として記録する。

## 2. 正しい形の特定根拠

正しい形は次の現行コードの読み方から決めた。

- `WorkflowBuilder.from_dict` は各要素について `.get()` と `["id"]` を使う。したがって要素は mapping でなければならず、`id` は必須である。
- builder は `function` を `_create_function` へ渡して callable を作る。したがって `function` も必須で、mapping でなければならない。
- `name` は `task_config.get("name", task_config["id"])` と明示的に既定値へ落ちる。したがって missing name は不正にせず、従来どおり id を使う。
- `inputs` は executor が `task.function(**task.inputs)` と展開する。mapping かつ string key でなければ正しい task にならない。
- `dependencies`、`retry_count`、`timeout`、`priority`、`tags` は `BatchTask` dataclass が `List[str]`、`int`、`Optional[float]`、`int`、`List[str]` と宣言している。priority は queue で `-task.priority` に使われ、timeout は `Future.result(timeout=...)` に渡され、tags は `list(task.tags)` で metadata 化される。したがって scalar/array の型は dataclass 契約に従う。
- `function.type` は `builtin`/`lambda`/`script` の分岐名、builtin は `module`/`name`、lambda は `expression`、script は `path` を必要とする。`type` と `module` には現行どおり既定値があるため、欠損だけは必須にしない。
- script 内の `float(timeout)`、`bool(shell)`、path-like object の stringification は現行コードが明示的に行う変換なので、今回は締めない。
- unknown key、値域（空文字 id、負の retry_count、finite かどうか）、builder が読まない `outputs` は今回の形検査に含めない。これらは現行の受理/無視の設計を推測で変えないためである。
- direct Python config の tuple は既存 reader が iterating できるため、dependencies/tags の container を exact `list` には締めなかった。JSON/YAML array は従来どおり list として受理される。

## 3. 修正内容

`batch_automation.py` の `WorkflowBuilder.from_dict` に、要素ごとの `_validate_task_config` を追加した。direct dict、JSON、YAML はすべてこの入口に集約する。

主な挙動:

- 要素が mapping でなければ `ValueError: Workflow tasks[index] must be an object, got <type>`。
- `id`/`function` 欠損、function type 別の必須キー欠損を、要素位置つき `ValueError` にする。
- `id`/`name`/nested string field の型、`inputs` の mapping/string-key、`dependencies`/`tags` の array-like container と string 要素、`retry_count`/`priority`/`timeout` の scalar type を検査する。
- bool は Python では int subclass だが、JSON schema 的な integer/number として意味を持たないため `retry_count`/`priority`/`timeout` では拒否する。
- unknown `function.type` も従来どおり `ValueError` だが、要素位置と field を含むメッセージにする。
- 正しい workflow の構築は変えない。missing optional key は従来どおり既定値が入る。

## 4. 修正後の実測

### probe

§1 の表の「修正後」列のとおり、非 object 要素・必須キー欠損・型違いは要素位置つき `ValueError` になった。valid task object、name 欠損 task、tuple で渡した direct Python tasks collection は受理されたままだった。

JSON/YAML loader smoke:

```text
yaml ValueError Workflow tasks[0] must be an object, got str
json ValueError Workflow tasks[0] must be an object, got str
```

module demo に含まれる valid DAG workflow も実行した。

```text
Batch Automation Framework
Created workflow: Audio Processing Pipeline
Executed 3 tasks
  load_audio: completed
  enhance_audio: completed
  transcode: completed
```

### 回帰テストの負の確認

`tests/test_workflow_task_shape.py` を pristine archive へコピーして実行した。3構成とも同じ結果だった。

| 構成 | pristine archive での結果 |
| --- | --- |
| bare | `50 failed, 2 passed` |
| numpy-only | `50 failed, 2 passed` |
| numpy+scipy | `50 failed, 2 passed` |

pass した2件は valid minimal/complete shape の control であり、追加テストが無条件に赤い空テストではない。修正後は3構成とも `52 passed` だった。

既存 `tests/test_batch_automation.py` と新規ファイルをあわせた targeted run は bare で `77 passed`、`-W error::RuntimeWarning` 付きでも `77 passed` だった。

## 5. 3構成の全走

numpy-only は full venv に lane-local blocker `/tmp/ch-blockers/numpy_only` を重ね、scipy/librosa/soundfile を import 不可にした。この full venv には librosa/soundfile/fastapi はもともと入っていないため、「full」は実効的に numpy+scipy 構成である。

### collected 件数

| 構成 | 指示された基点 collected | 今回 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 666 | 718 | +52 |
| numpy-only | 756 | 808 | +52 |
| numpy+scipy | 833 | 885 | +52 |

追加した test 件数は52件で、どの構成でも collected は減っていない。

### pytest 全走

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 693 passed, 38 skipped, 5 warnings, 11 subtests passed in 565.39s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 776 passed, 38 skipped, 3 warnings, 11 subtests passed in 607.22s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 871 passed, 14 skipped, 1 warning, 11 subtests passed in 725.19s` | 既知の chmod/root 3件のみ |

3構成とも失敗集合は完全に同じだった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

いずれも chmod で read/write を禁止する前提のテストだが、この VM は root 実行で権限ビットを回避できるため失敗する。レーン指示にあった既知3件と一致し、今回の変更による追加失敗はない。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- `git diff --check`: exit 0

今回は DSP アルゴリズムや sample 値の数値変換を変更していない。入力 shape 検査だけなので `-W error::RuntimeWarning` の全走は行わず、targeted batch automation tests への適用に留めた。

## 6. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| 非 mapping 要素だけを検査する | 第52波の残件そのものは潰れるが、必須キー欠損の `KeyError` や nested function の `TypeError` が残る。入口の形検査として不十分。 |
| `try: ... except Exception` で全部 `ValueError` に包む | 実装 bug まで malformed input として隠し、原因と位置情報を失う。検査は既知の入力契約に限定する。 |
| unknown key を全部拒否する厳格 schema にする | 現行は unknown key を黙って無視する設計で、拡張や前方互換の意図を推測で潰せない。今回の対象は形違いであって未知キー禁止ではない。 |
| 空文字 id、負の retry_count、finite timeout などの値域まで締める | 型ではなく意味論の validation であり、現行コードに根拠となる制約がない。正常 workflow を誤って拒否する危険がある。 |
| dependencies/tags を exact `list` に限定する | direct Python config では tuple も現行 reader が正しく iterate できる。JSON/YAML array は list なので、file workflow の意味を変えずに tolerance を保った。 |
| `outputs` や unknown key の型まで検査する | builder が `outputs` を読んでおらず、unknown key も消費されない。入口で意味のある形として一意に決まらない。 |
| tasks collection 自体（null/string/dict/empty string）も同時に締める | 今回の種は要素レベル P-02。collection レベルは probe で残存を確認したが、受理範囲の設計が別にあるため次の種として分離した。 |

## 7. 暗黙の不変条件

このレーンで維持した前提は次のとおり。

- テストを弱めない。assertion 削除、skip 追加、失敗の mock 隠蔽をしない。
- 新規依存を追加しない。検査は標準ライブラリの型判定だけで実装した。
- valid workflow、既存テストが使う workflow、missing optional key に対する既定値の受理を変えない。
- `name` は欠損時に id へ落ちる。`inputs`/`dependencies`/`retry_count`/`timeout`/`priority`/`tags` も欠損時は従来の既定値を使う。
- script 内の `float(timeout)`、`bool(shell)`、path-like object の stringification は変えない。
- unknown key、`outputs`、semantic range、workflow top-level の他 field の挙動を変えない。
- manifest 検査、normalize/mono/trim/effects/convert 等他機能、README、version、依存定義、`.github/workflows` に触れない。
- PR は作らない。main へ直接 push しない。

## 8. 未検証・残っている観測

- `tasks` 自体が null の場合は依然として素の `TypeError`、empty string/dict のように iter 可能だが array でない collection の扱いも未検証/未修正である。これは要素レベルではなく collection レベルの形なので次の種に分けた。
- builtin module/name の許可リスト違反（例: `os`/`system`）は従来どおり理由つき `ValueError` だが、task index は含まない。型 shape は正しく、値 domain の拒否なので今回の要素 shape エラーとは分けた。
- lambda expression の文字列としての構文妥当性は build 時に検査していない。expression は実行時 evaluator の入力であり、文字列型までが今回の形検査である。
- batch_automation は repo の記録どおり orphan module で、CLI dispatcher に直接 wire されていない。library entry point の例外契約として修正した。
- full venv には numpy/scipy はあるが librosa/soundfile/fastapi は入っていない。numpy+scipy 構成としての結果であり、audio/api extra の full install ではない。
- chmod 前提3件について non-root 環境での再実行はしていない。pristine 既知集合との一致で切り分けた。
- Windows/macOS 実機では実行していない。今回の変更は platform 非依存の type validation だが、検証はこの Linux VM のみ。
- `.github/workflows/ci-cd.yml` は repo の記録どおり stale/broken とみなし、触れていない。CI 実行もしていない。

## 9. 自己レビュー

- 変更対象は `batch_automation.py`、新規 `tests/test_workflow_task_shape.py`、`CHARTER.md` §9、lane artifacts だけである。`git diff --check` は exit 0。
- 実装を再読し、validation が `_create_function` へ入る前に行われ、direct dict/JSON/YAML が同じ入口を通ることを確認した。
- missing name が引き続き受理されること、valid minimal/complete shape が受理されることをテストで固定した。
- 既存テストを書き換えず、失敗を skip/mock で隠していない。追加テストは pristine archive で3構成とも実際に赤いことを確認した。
- scalar field の検査は executor crash の有無だけでなく `BatchTask` の明示型契約に根拠を置いた。反対に、builder が読まない `outputs` や unknown key、range validation には踏み込まなかった。この線引きは `CHARTER.md` §9 に記録した。
- 残る最大の境界は tasks collection 自体の形である。要素レベルの指示を超えて推測で締めず、probe 結果と次の種に明示した。

## 10. ループへの還元

### 分類

P-02（入力境界で内部表現の attribute/key access に到達し、利用者入力の形違いが素の `AttributeError`/`KeyError`/`TypeError` として出る）。今回は array の element level で、第52波の top-level object 検査の一段内側だった。

### 再発点検

workflow の direct dict、JSON、YAML、および `BatchAutomation.create_workflow` の dict/file 分岐を読み、いずれも `WorkflowBuilder.from_dict` に集約することを確認した。この入口で要素検査を行ったため、少なくとも workflow loading 内に同じ要素レベルの別経路はない。残る同型候補は `tasks` collection 自体の型であり、probe で null の素の `TypeError` を確認した。

### 次の種

1. `tasks` collection 自体の形（null/string/dict/empty string、tuple/generator の受理範囲）を別レーンで実測し、要素レベルと同じ入口検査に揃えるか決める。
2. RSI 台帳の既存候補どおり、normalize 以外の audio writer（mono/trim/denoise/effects/convert）の direct write を個別に実測する。
3. `PRODUCT_ANALYSIS.md` のテスト件数が古いという文書ドリフト（P-12）は本体側判断のまま残っている。

## 11. git / push 状態

- 実装コミット: `0d0de808f9d2bbfcdf1ccf7c51a5d666b6b281b2`（`fix(input): reject malformed workflow task entries`）
- push 実行コマンド: `git push origin lane/chameleon-tasks-shape`
- push 結果: 失敗（exit 128）。stderr は `fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。
- レーン指示どおり、HTTPS 認証失敗を記録して停止する。PR は作成していない。main へも push していない。branch 内容の取り込み/transport 対処は本体側へ委ねる。

`REPORT.md` 自身をコミットすると最終 branch tip はこの handoff/docs commit へ進む。自分自身を含む commit の full hash をその file 内に固定することはできないため、ここでは検証対象となった実装コミットの full hash を記録している。
