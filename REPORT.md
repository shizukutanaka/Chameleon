# Chameleon workflow collection 形検査レポート

- レーン: `lane/chameleon-tasks-collection-null`
- 基点: pristine `cd080a06fcb8e781ba6a097be15a2bc2187876cd`
- 実装コミット: `e0f28f77e48ac29ad1f64d2c8a03a684ac6f9fc7`
- 実測日: 2026-12-18
- 実施範囲: `batch_automation.py` の workflow definition 読み込み検証、新規回帰テスト `tests/test_workflow_collection_shape.py`、`CHARTER.md` §9、このレポートとチェックポイントだけ。effects / denoise / convert / normalize / mono / trim / manifest、README、version、依存定義、CI 定義には触れていない。

## 1. probe 方法と CLI 写像の前提

pristine tree は `git archive cd080a0` を `/tmp/ch-tasksnull-pristine.ndqHSs` に展開したものである。前回中断後は同じ commit から `/tmp/ch-tasksnull-pristine.L2JS5H` へ再展開し、表の probe と負の確認を再実行して同じ結果を確認した。probe は bare venv の Python 3.12.3 で `WorkflowBuilder.from_dict` / `WorkflowEngine.execute_workflow` を直接呼んだ。YAML loader は full venv（PyYAML あり）でも同じ入口を probe した。

`batch_automation` は source header どおり standalone/orphan module で、CLI/REST に wire されていない。実測では `main.py --help` の command が `analyze,process,stream,batch,midi,plugins,server` だけであり、`import batch_automation` / `BatchAutomation` の参照も module 自身と tests にしかなかった。したがって workflow definition をそのまま CLI へ渡して INPUT(3) を観測する live path は存在しない。表の CLI 写像は「該当なし（未配線）」である。

ただし修正後の例外型が codebase の入力分類規約に合うことは実測した。`main._error_kind` は `ValueError` を `input` と分類する。修正後の `tasks: null` と `conditions: null` について、この分類器へ渡すとどちらも `input` だった。これは live CLI exit code の実測ではなく、既存分類規約との整合確認である。

## 2. pristine 再現: `tasks` collection 自体

入力は原則 `{"id": "w", "tasks": <値>}`。valid task は builtin `math.sqrt` の正しい object。`OK n` は build が返り task 数 n になったことだけを意味する。

| `tasks` の形 | pristine の挙動 | CLI 写像 | 修正後の挙動 |
| --- | --- | --- | --- |
| missing | `OK 0`（既定値） | 該当なし | `OK 0` |
| null | `TypeError: 'NoneType' object is not iterable` | 該当なし | `ValueError: Workflow field 'tasks' must be an array of task objects, got NoneType` |
| int `3` | `TypeError: 'int' object is not iterable` | 該当なし | `ValueError`（field と `int` を明示） |
| float `1.5` | `TypeError: 'float' object is not iterable` | 該当なし | `ValueError`（field と `float` を明示） |
| bool `true` | `TypeError: 'bool' object is not iterable` | 該当なし | `ValueError`（field と `bool` を明示） |
| empty string | `OK 0`（空 workflow へ誤読） | 該当なし | `ValueError`（field と `str` を明示） |
| string `"bad"` | `ValueError: Workflow tasks[0] must be an object, got str`（collection でなく最初の文字を要素扱い） | 該当なし | `ValueError`（collection field を明示） |
| empty bytes | `OK 0`（空 workflow へ誤読） | 該当なし | `ValueError`（field と `bytes` を明示） |
| bytes `b"bad"` | `ValueError: Workflow tasks[0] must be an object, got int`（最初の byte を要素扱い） | 該当なし | `ValueError`（collection field を明示） |
| empty dict | `OK 0`（空 workflow へ誤読） | 該当なし | `ValueError`（field と `dict` を明示） |
| dict `{"x": valid}` | `ValueError: Workflow tasks[0] must be an object, got str`（最初の key を要素扱い） | 該当なし | `ValueError`（collection field を明示） |
| empty list | `OK 0` | 該当なし | `OK 0` |
| valid list | `OK 1` | 該当なし | `OK 1` |
| valid tuple | `OK 1` | 該当なし | `OK 1` |
| valid generator | `OK 1` | 該当なし | `OK 1` |

追加の direct-Python probe では、empty `bytearray` / empty `memoryview` / empty `set` / empty `frozenset` も pristine では `OK 0` だった。非 empty の bytes-like/set 系は最初の数値や文字列が要素扱いされた。修正後はこれらも collection-level `ValueError` である。set/frozenset は順序を持たず、`tasks` は sequential workflow で順序の意味を持つため array representation として扱わない。

素の `TypeError` が残っていたのは null と非 iterable scalar である。string/dict/bytes は非 empty では既に `ValueError` だったが、それは collection を誤って要素列として解釈した結果の位置違いのエラーであり、empty では受理されていた。両方とも probe で再現した collection shape の欠陥なので、今回の検証対象に含めた。tuple/generator は正しい task object を正しく構成できたため、推測で締めず受理を維持した。

## 3. pristine 再現: 他の collection-valued top-level field

`Workflow` dataclass で collection-valued な top-level field は `tasks`、`conditions`、`metadata` である。`conditions`/`metadata` は pristine では build 時にすべての型を受理した。実行時の挙動は次のとおりだった。

### `conditions`（`type="conditional"`、valid task 1件）

| `conditions` | pristine build | pristine conditional execution | 修正後 |
| --- | --- | --- | --- |
| missing | `OK` | `{'t': 'completed'}` | 同じ |
| null | `OK` | `AttributeError: 'NoneType' object has no attribute 'get'` | build 時 `ValueError: Workflow field 'conditions' must be an object, got NoneType` |
| empty dict / object-valued dict | `OK` | completed | 同じ |
| empty list / list | `OK` | `AttributeError: 'list' object has no attribute 'get'` | build 時 `ValueError` |
| empty string / string | `OK` | `AttributeError: 'str' object has no attribute 'get'` | build 時 `ValueError` |
| int / bool | `OK` | `AttributeError`（同型） | build 時 `ValueError` |

### `metadata`（`type="loop"`、valid task 1件）

| `metadata` | pristine build | pristine loop execution | 修正後 |
| --- | --- | --- | --- |
| missing | `OK` | `{'t_iter_0': 'completed'}` | 同じ |
| null | `OK` | `AttributeError: 'NoneType' object has no attribute 'get'` | build 時 `ValueError: Workflow field 'metadata' must be an object, got NoneType` |
| empty dict / dict | `OK` | completed | 同じ |
| empty list / list | `OK` | `AttributeError: 'list' object has no attribute 'get'` | build 時 `ValueError` |
| empty string / string | `OK` | `AttributeError: 'str' object has no attribute 'get'` | build 時 `ValueError` |
| int / bool | `OK` | `AttributeError`（同型） | build 時 `ValueError` |

### `conditions` の要素

上表の pristine probe で使った `{"x": 1}` は collection 自体は dict だが value が object ではない。key `x` は task `t` に対応しないため pristine execution では消費されず completed だったが、修正後は condition entry の shape error として build 時に拒否される。unknown key 自身の許否や task id reference の意味論は変えていないが、conditions map に置かれた値の object shape は検査する。

collection item 側も probe した。`conditions={"t": <値>}` の truthy な list/string/int/bool は `_evaluate_condition` 内で素の `AttributeError: '<type>' object has no attribute 'get'` になった。falsy な null/empty list/empty string/0/False は条件なしとして task を実行した。修正後は null を含む非 object entry を build 時に `ValueError: Workflow field 'conditions' entry for task 't' must be an object, got <type>` で拒否する。empty dict と object condition は従来どおり load できる。empty dict が truthiness により実際の guard として働くかどうかは shape ではなく condition semantics の問題なので変えていない。

## 4. file loader probe

`from_json` / `from_yaml` はどちらも `from_dict` に集約する。pristine では JSON/YAML とも `tasks: null`・`tasks: 3` が素の `TypeError` で、`tasks: {}`・`tasks: ""` が `tasks=0` として受理された。修正後は full venv で次を実測した。

| file / input | 修正後 |
| --- | --- |
| JSON `tasks:null` | `ValueError: Workflow field 'tasks' must be an array of task objects, got NoneType` |
| JSON `tasks:3` | `ValueError`（`int`） |
| JSON `tasks:{}` | `ValueError`（`dict`） |
| JSON `tasks:""` | `ValueError`（`str`） |
| JSON valid array | `OK tasks=1` |
| YAML `tasks:null` | `ValueError`（`NoneType`） |
| YAML `tasks:3` | `ValueError`（`int`） |
| YAML `tasks:{}` | `ValueError`（`dict`） |
| YAML `tasks:""` | `ValueError`（`str`） |
| YAML valid array | `OK tasks=1` |

bare venv には PyYAML がないため YAML smoke は full venvのみ。JSON は direct dict と同じ boundary error になることを回帰テストにも固定した。

`BatchAutomation.create_workflow` の `.json` 分岐でも `tasks:null` を probe し、同じ `ValueError: Workflow field 'tasks' must be an array of task objects, got NoneType` になることを確認した。

## 5. 正しい形の根拠

- `tasks` は builder が繰り返し、各要素を task object へ変換する ordered input collection である。JSON/YAML array は list になる。direct Python では tuple/generator も現行 reader が正しく消耗し、builder は結果を workflow の list へ materialize するため受理を維持した。
- string/bytes/mapping は iterable でも、自然な要素は文字、整数 byte、key であり task object の列ではない。set/frozenset は順序を持たない。これらを task array representation とみなさない。
- missing `tasks` は現行コードが明示的に `config.get("tasks", [])` で既定値を与えているため、empty list と同じく受理する。
- `conditions` / `metadata` は `Workflow` dataclass で `Dict[str, Any]` と宣言され、executor が `.get` を使う。したがって mapping が形である。
- `conditions` の各値は `_evaluate_condition(condition: Dict[str, Any], ...)` が `.get` で読む object である。entry なしは key を書かないことで表すので、非 object entry を nullable とはみなさなかった。
- unknown key、condition key と task id の対応、object condition の truthiness semantics、metadata の中身、scalar top-level field（`type`、`max_parallel` など）は今回の collection shape 検査に含めない。

## 6. 修正内容

`WorkflowBuilder.from_dict` の要素検証より前段に collection-level validation を追加した。

- `tasks` を text/binary/mapping/set 系と非 iterable に対して拒否し、理由つき `ValueError` にする。通過した iterable は従来どおり一度だけ列挙し、各要素を `_validate_task_config` で検査する。builder が作る workflow の task list は従来どおり list。
- `conditions` / `metadata` を mapping に限定し、非 mapping は field 名と observed type つき `ValueError` にする。
- `conditions` の各 entry を mapping に限定し、entry のある task key と observed type つき `ValueError` にする。
- direct dict、JSON、YAML、`BatchAutomation.create_workflow` は従来どおり `from_dict` に集約するため、別経路を追加していない。

正常入力への影響確認として、module example (`python batch_automation.py`) を pristine/修正後で実行した。どちらも exit 0 で、stdout は完全一致した。

```text
Batch Automation Framework
Created workflow: Audio Processing Pipeline
Executed 3 tasks
  load_audio: completed
  enhance_audio: completed
  transcode: completed
```

## 7. 回帰テストの負の確認と修正後 targeted test

`tests/test_workflow_collection_shape.py` は51件。同じ file を pristine archive にコピーして実行した負の確認は3構成とも同じだった。

| 構成 | pristine archive | 修正後 worktree |
| --- | --- | --- |
| bare | `41 failed, 10 passed` | `51 passed` |
| numpy-only | `41 failed, 10 passed` | `51 passed` |
| numpy+scipy | `41 failed, 10 passed` | `51 passed` |

pass した10件は valid list/tuple/iterator、missing/default、valid JSON array などの control であり、無条件に赤い空テストではない。fail した41件は null/scalar/string/dict/binary/unordered collection、非 object `conditions`/`metadata`、非 object condition entry、JSON loader 経路で、実際に pristine の raw exception・誤受理・要素扱いを踏んだ。

既存 `tests/test_batch_automation.py`・`tests/test_workflow_task_shape.py` をあわせた targeted run は修正後 bare で `128 passed`。`-W error::RuntimeWarning` 付きでも `128 passed` だった。

## 8. 検証ゲートと3構成全走

numpy-only は full venv に `/tmp/ch-blockers/numpy_only/sitecustomize.py` を `PYTHONPATH` で重ね、scipy/librosa/soundfile を import 不可にした。この full venv には numpy/scipy/PyYAML はあるが librosa/soundfile/fastapi はない。したがって「full」は numpy+scipy 構成であり、audio/api extra の完全な install ではない。

### collect 件数

| 構成 | pristine collected | 修正後 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 728 | 779 | +51 |
| numpy-only | 818 | 869 | +51 |
| numpy+scipy | 895 | 946 | +51 |

### pytest 全走

pristine と修正後の両方を同じ3構成で実行した。pristine の結果は中断前に完了した全走で、失敗集合は3構成とも既知 chmod/root 3件だけだった。修正後は worktree を `/tmp/ch-tasksnull-fixed-runs.WnaQqG/{bare,numpy,full}` へ分けて copy し、それぞれ孤立した `HOME` で実行した。修正後の失敗集合も3構成とも pristine と完全一致した。

| 構成 | pristine pytest 全走 | pristine の失敗集合 | 修正後 pytest 全走 | 修正後の失敗集合 |
| --- | --- | --- | --- | --- |
| bare | `3 failed, 703 passed, 38 skipped` | 既知3件のみ | `3 failed, 754 passed, 38 skipped, 5 warnings, 11 subtests passed in 1000.71s` | 既知3件のみ |
| numpy-only | `3 failed, 786 passed, 38 skipped` | 既知3件のみ | `3 failed, 837 passed, 38 skipped, 3 warnings, 11 subtests passed in 1105.68s` | 既知3件のみ |
| numpy+scipy | `3 failed, 881 passed, 14 skipped` | 既知3件のみ | `3 failed, 932 passed, 14 skipped, 1 warning, 11 subtests passed in 1292.06s` | 既知3件のみ |

既知3件は `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`、`tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`、`tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`。この VM は root 実行で chmod による read/write 禁止を回避できるため、pristine でも同じ集合が出る。

### その他のゲート

- `python -m compileall -q .`: exit 0
- `python validation_test.py`: `6 passed, 0 failed`、exit 0
- `git diff --check`: exit 0

## 9. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| null/non-iterable だけを `try/except TypeError` で包む | empty string/dict/bytes が 0 件 workflow として受理され、非 empty でも collection でなく要素へ誤帰属する実測が残る。collection shape の入口検査として不十分。 |
| `tasks` を exact `list` に限定する | direct Python tuple/generator は現行 reader が正しく処理し、builder 出力の形も正しい。第58波の「正しく扱える alternate representation を推測で締めない」方針と衝突する。 |
| すべての iterable を無条件に許す | string/bytes/mapping の自然な要素は task object ではなく、set は ordered task sequence を表せない。empty の場合に誤受理する。 |
| unknown key や semantic validation まで行う | condition key が存在する task を指すか、empty dict condition をどう扱うか、`max_parallel` の値域などは shape ではなく意味論である。正常 workflow の設計を推測で変えない。 |
| `conditions` 要素を truthy な場合だけ拒否する | truthiness は validation の型契約ではなく、同じ形の値が falsy かどうかで受理が変わる。`_evaluate_condition` の mapping 契約に揃えた。 |
| executor が実際に消費する task key を持つ entry だけを検査する | validation が key matching と truthiness に依存し、条件定義 map に置かれた malformed object を見逃す。`conditions` は任意 metadata ではなく condition definition の map なので、entry 自体の object shape を検査する。 |
| executor 側で防御する | malformed input の拒否は file/direct/python API が集約する loading boundary に置くのが第52/58波の作法である。executor は既に構築済み object を信頼できる。 |

## 10. 暗黙の不変条件

- テストを弱めない。assertion 削除、skip 追加、失敗の mock 隠蔽をしない。
- 新規依存を追加しない。validation は標準ライブラリの型判定だけ。
- valid list-based workflow、empty/missing `tasks`、missing/empty object `conditions`/`metadata`、valid tuple/generator direct input の挙動を変えない。
- 第58波の per-task validation とその error message 契約を変えない。collection validation はその前段。
- object である `conditions` entry の意味論（truthiness、task id reference、expression/simple condition の評価）、`metadata` の中身、unknown key、scalar top-level field を変えない。
- effects / denoise / convert / normalize / mono / trim / manifest、README、version、依存定義、CI 定義に触れない。
- `.github/workflows` を作らない。PR は作らない。main へ直接 push しない。

## 11. 未検証・残っている観測

- `batch_automation` は CLI/REST に未配線なので、workflow definition に対する live CLI exit code 3 は検証できない。`ValueError` が `_error_kind` で `input` に分類されることは確認したが、これは wiring 後の経路ではない。
- full venv は numpy+scipy 構成で、librosa/soundfile/fastapi を含む full extra ではない。
- chmod/root 前提の既知失敗について non-root 環境での再実行はしていない。
- Windows/macOS 実機では実行していない。変更は platform 非依存の type validation。
- direct Python の任意の custom iterable について、空だった場合に semantic な task array かどうかを完全には判定できない。今回の検査は JSON/YAML/native scalar と明示的に誤りと分かる text/binary/mapping/unordered container を拒否する境界であり、schema 全体ではない。
- empty dict condition が truthiness により guard として扱われない問題は shape ではなく semantics のため未変更。
- scalar top-level field（例: `max_parallel` の型）は今回の collection scope 外。

## 12. 自己レビュー

- 変更対象は `batch_automation.py`、新規 `tests/test_workflow_collection_shape.py`、`CHARTER.md` §9、lane artifacts だけである。
- validation が `_create_function` や `_validate_task_config` より前に走り、direct dict/JSON/YAML が同じ入口を通ることを確認した。
- empty string/dict/bytes を拒否する一方、empty list、missing tasks、valid tuple/generator、valid list workflow は control test と probe で維持した。
- `main.py --help` と import search を確認し、live CLI exit code があるかのように報告していない。
- 既存テストを書き換えず、失敗を skip/mock で隠していない。追加テストは pristine archive で3構成とも赤いことを確認した。
- 残る疑義は `conditions` entry の null である。旧来は falsy なので無条件実行だったが、`_evaluate_condition` の object 契約に従って拒否した。この線引きは CHARTER.md §9 に記録した。

## 13. ループへの還元

### 分類

P-02（入力境界で内部表現の iteration/attribute access に到達し、利用者入力の形違いが素の `TypeError`/`AttributeError` として出る）と、その亜型である P-02b（iterable だが誤った collection が empty なら受理され、非 empty なら要素エラーへ誤帰属する）。

### 再発点検

workflow loading は direct dict、JSON、YAML、`BatchAutomation.create_workflow` が `WorkflowBuilder.from_dict` に集約することを再確認した。collection-level の同型候補として `tasks` / `conditions` / `metadata` を probe し、raw exception が再現したものは同じ入口で検査した。あわせて `conditions` entry を reference probe し、condition definition map の値として object shape を要ることを確認した。`inputs` / `dependencies` / `tags` / nested `function` は第58波の per-task validation で既に覆われていることを smoke probe で確認した。

### 次の種

1. `batch_automation` を CLI/REST に wire するか orphan のままにするかは product scope 判断である。wire する場合に初めて live INPUT(3) 経路を e2e 検証できる。
2. empty dict condition の truthiness semantics（empty object を no-op condition とみなすか、simple condition として評価するか）を別レーンで実測する。
3. scalar top-level workflow field（`type` enum、`max_parallel`、`schedule` など）の shape/semantic validation は collection scope 外の別件。
4. RSI 台帳の既存候補どおり、残る direct-write writer（effects、convert、restore/master）と `PRODUCT_ANALYSIS.md` の stale test counts は並行・次以降の種のまま。

## 14. git / push 状態

実装コミット `e0f28f77e48ac29ad1f64d2c8a03a684ac6f9fc7`（production code、回帰テスト、CHARTER §9）を作成済み。この REPORT.md と LANE-CHECKPOINT.md は handoff/docs コミットへ分ける。`git push origin lane/chameleon-tasks-collection-null` は HTTPS 認証不可で exit 128、stderr は `fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。branch commit までがこのレーンの成果で、push/取り込み/PR は本体側に残る。
