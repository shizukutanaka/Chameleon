# Chameleon manifest／workflow top-level 形検査レポート

- レーン: `lane/chameleon-manifest-shape`
- 対象: Chameleon pristine main `5bb4181`
- 実測日: 2026-12-18
- 実施範囲: 第3サイクル next_focus (1) の、manifest／workflow 読み込みで top-level が想定外でも検査されず raw `AttributeError` になる欠陥（P-04）1件だけ

## 1. 欠陥の再確認

pristine `5bb4181` と同じコードに対し、bare venv の Python から直接 probe した。初回実測レポートが「manifest top-level list」として記録していた対象は `advanced_validation.py:IntegrityVerifier.verify_manifest`、workflow 側は `batch_automation.py:WorkflowBuilder` だったため、この1件の欠陥群として両方の入口を確認した。

pristine の結果は次のとおりだった。

```text
workflow json top-level list:  AttributeError: 'list' object has no attribute 'get'
workflow json top-level scalar: AttributeError: 'int' object has no attribute 'get'
workflow dict top-level list:  AttributeError: 'list' object has no attribute 'get'
manifest top-level list:       AttributeError: 'list' object has no attribute 'items'
workflow valid empty dict-shaped: OK ('w', 'w', 0, 'sequential')
```

JSON としては valid でも、workflow/manifest の意味では object ではない入力が、理由を示す入力エラーではなく dict-only の `.get`／`.items` アクセスから素の `AttributeError` になっていた。第3サイクルの patterns 実測どおり再現した。

先に追加した回帰テストも pristine 相当の実装で意図どおり失敗した。

```text
12 failed, 2 passed, 30 deselected in 0.48s
```

失敗12件は workflow JSON top-level 4形、workflow direct input 4形、manifest JSON top-level 4形。pass した2件は後述する正常系 control で、追加テストが最初から通る空テストではないことを確認した。

## 2. 修正内容

### workflow (`batch_automation.py`)

`WorkflowBuilder.from_dict` の入口で、top-level が `collections.abc.Mapping` でない入力を次の形の `ValueError` で拒否するようにした。

```text
Workflow configuration top-level must be an object, got list
```

`from_json` と `from_yaml` はどちらも `from_dict` に集約されているため、JSON/YAML/direct dict の3入口で同じ判定になる。新しい依存、schema ライブラリ、独自 parser は追加していない。`dict` だけでなく `MappingProxyType` のような mapping input は従来どおり受理されることを別途 probe で確認した。

### manifest (`advanced_validation.py`)

`IntegrityVerifier.verify_manifest` で `json.load` 直後に top-level を検査し、dict/object でない入力を次の形の `ValueError` で拒否するようにした。

```text
Manifest top-level must be an object, got list
```

### 入力エラー分類の解釈

これらは CLI dispatcher に wired されていない library/orphan 入口なので、main.py の `ExitCode.INPUT` を直接返す経路は存在しない。そのため、既存の malformed input と同じ Python レベルの入力エラー分類である `ValueError` に揃え、呼び出し側が INPUT(3) へ写像できる理由つきエラーにした。素の `AttributeError`／`TypeError` を内部実装の事故として漏らさないことが今回の境界である。判断は `CHARTER.md` §9 に記録した。

## 3. 負の確認

| 確認 | pristine `5bb4181` の結果 |
| --- | --- |
| direct probe: workflow top-level list/scalar | raw `AttributeError` |
| direct probe: manifest top-level list | raw `AttributeError` |
| 追加回帰テスト14件のうち不正形12件 | 12 failed |
| 正常系 control 2件 | pass（欠陥とは無関係に従来挙動） |

修正後は同じ probe で次を確認した。

```text
workflow json top-level list:  ValueError: Workflow configuration top-level must be an object, got list
workflow json top-level scalar: ValueError: Workflow configuration top-level must be an object, got int
workflow dict top-level list:  ValueError: Workflow configuration top-level must be an object, got list
manifest top-level list:       ValueError: Manifest top-level must be an object, got list
workflow valid empty dict-shaped: OK ('w', 'w', 0, 'sequential')
```

YAML についても full venv で `[]` を読ませ、`ValueError: Workflow configuration top-level must be an object, got list` になることを確認した。`id: y`・`tasks: []` の正常 YAML は従来どおり `Workflow(id='y', tasks=[], type=sequential)` として読めた。

なお、workflow の `tasks` 要素そのものが object でない場合（例: `tasks: ["bad"]`）は、今回の top-level 対象外の残観察として raw `AttributeError` が残る。これは初回実測では P-02 側にも分類されていた要素検査の問題であり、今回の「top-level 形検査」1件に混ぜない。

## 4. 修正後の検証

### 対象テスト

bare venv:

```text
PYTHONPATH=. .../bare/bin/python -m pytest -q tests/test_batch_automation.py tests/test_advanced_validation_integration.py
44 passed in 1.04s
```

full venv（numpy+scipy）:

```text
PYTHONPATH=. .../full/bin/python -m pytest -q tests/test_batch_automation.py tests/test_advanced_validation_integration.py
44 passed in 1.24s
```

追加した正常系 control は、valid object workflow が従来どおり build できること、valid manifest が `(True, [])` で verify できることを固定する。MappingProxyType の workflow も手動 probe で受理されることを確認した。

### pytest 件数

レーン指示には基点 collected として bare 647 / numpy-only 737 / numpy+scipy 814 とあったが、CLAUDE.md の「re-run, never trust」に従い `git archive 5bb4181` を展開した pristine tree で同じ venv・blocker を使って再測定した。実測は bare 648 / numpy-only 738 / numpy+scipy 815 collected だった。以下はこの再測定値を基点にする。

| 構成 | pristine collected | 修正後 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 648 | 662 | +14 |
| numpy-only | 738 | 752 | +14 |
| numpy+scipy | 815 | 829 | +14 |

追加した test case は workflow 9件（JSON 4、direct input 4、正常系1）と manifest 5件（不正形4、正常系1）の計14件なので、collected の増分と一致する。テスト件数は減っていない。

### pytest 全走

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | 3 failed, 638 passed, 37 skipped, 11 subtests passed in 291.21s | 既知の chmod/root 3件のみ |
| numpy-only（full venv + scipy/librosa/soundfile/pyaudio blocker） | 3 failed, 720 passed, 38 skipped, 11 subtests passed in 158.32s | 既知の chmod/root 3件のみ |
| numpy+scipy（full venv） | 3 failed, 815 passed, 14 skipped, 11 subtests passed in 393.92s | 既知の chmod/root 3件のみ |

失敗3件は全構成で同一だった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

これらは chmod による読み取り/書き込み禁止を前提にするが、この VM は root 実行で権限ビットを無視できるため失敗する既知の環境要因である。pristine の失敗集合としてレーン指示に明示された3件と一致し、今回の変更による追加失敗はない。

numpy-only は最初、レーン外の既存 blocker `~/workspace/tmp-work/.chameleon-blockers/numpy_only` が `uvicorn` まで test process 内で import 不可にするため、`test_server_banner_not_printed_when_uvicorn_missing` が harness 要因で追加失敗した（4 failed, 719 passed）。製品コードではなく blocker 側の過剰遮断なので、scipy/librosa/soundfile/pyaudio だけを遮る lane-local blocker `/tmp/ch-shape-blockers/numpy_only` を作って再実行した。表は再実行後の値である。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: 6 passed / 0 failed、exit 0
- `git diff --check`: exit 0

今回は DSP/numeric 変更ではないため `-W error::RuntimeWarning` の追加全走は行っていない。

## 5. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| top-level 不正を空 object として読み替える | 壊れた設定を silent success にし、P-04 の「黙って誤動作する」側へ悪化させる。 |
| JSON/YAML schema validator を新規導入する | zero-dependency core の方針に反し、今回の top-level 欠陥1件に対して過剰。既存の effect スキーマや workflow 実行意味論まで触れる。 |
| `tasks` 要素・manifest entry 値の深い schema まで同時に検査する | 初回実測では残る P-02/要素検査側の問題で、今回の top-level 形検査という指示範囲を超える。tuple/generator など direct API の従来受理形まで巻き込む設計判断が必要。 |
| batch_automation 側に独自の exit code を足す | orphan library に CLI 終了コードを持ち込むと製品全体の `ExitCode` 設計と分岐する。caller が INPUT(3) へ写像できる `ValueError` に留める。 |
| `AttributeError` を broad catch して `ValueError` に包む | 内部バグまで入力エラーに化かす。今回はアクセス前の入口で形を検査し、例外変換ではなく fail-closed validation にした。 |

## 6. 暗黙の不変条件

このレーンで維持した前提は次のとおり。

- テストを弱めない。assertion 削除、skip 追加、失敗の mock 隠蔽をしない。
- zero-dependency core を維持する。新規依存を追加しない。
- 正常な object top-level の workflow/manifest、valid YAML/JSON、Mapping 実装を渡す direct input の挙動を変えない。
- workflow engine の実行意味論、scheduler、AST evaluator、manifest の checksum/size 判定には触れない。
- 入口で shape を検査するだけで、`tasks` 要素や manifest entry 値の深い schema には踏み込まない。
- README の製品約束、公開範囲、配布/デプロイ設定、バージョン番号、`.github/workflows` に触れない。
- `CHARTER.md` には判断記録だけを追記し、PRODUCT_ANALYSIS.md の件数問題など他の next_focus には触れない。
- PR は作らない。push 対象は `lane/chameleon-manifest-shape` のみで main へは push しない。

## 7. 未検証・残っている観測

- chmod 前提3件について、non-root 環境での再実行はしていない。pristine 既知集合との一致と repo の既存記録から環境要因と切り分けた。
- `.github/workflows/ci-cd.yml` は repo の記録どおり stale/broken とみなし、触れていない。CI 実行もしていない。
- `[audio]` extra の librosa/soundfile、PyAudio streaming、FastAPI/uvicorn を実際に入れた API 構成は未検証。full venv には今回 numpy/scipy はあるが librosa/soundfile/fastapi/uvicorn は入っていない。
- workflow `tasks` の要素形、manifest entry 値の内部形など top-level より深い schema は未検証・未修正。特に `tasks: ["bad"]` は依然 raw `AttributeError` になることを probe で確認している。今回の範囲外の残観察である。
- これらの入口は CLI dispatcher に接続されていないため、`ValueError` が実際に INPUT(3) へ写像される end-to-end 経路は検証できない。写像可能な例外種別と理由文字列までが今回の検証範囲。

## 8. ループへの還元（RSI の型として効きそうな学び）

1. **「top-level」「要素」「値域」を分けて欠陥票に書く。** Chameleon では top-level object の欠陥と `tasks` 要素 object の欠陥が近接しているが、修正範囲と残観察を分けないと、1件のレーンが schema 全体へ膨らむ。
2. **orphan module でも入力境界の例外型は製品作法に揃える。** CLI に wired されていないことは raw traceback を許す理由にならない。ただし exit code までは library に持ち込まず、caller が写像できる `ValueError` に留めるのが境界だった。
3. **blocker は必要最小限にしないと製品欠陥ではなく harness 欠陥を作る。** 今回の numpy-only 初回失敗は `uvicorn` まで遮る blocker が原因で、製品コードと無関係だった。依存構成テストでは blocker の対象リストも検証記録に残す必要がある。
4. **基点件数は再測定する。** 指示文の collected 647/737/814 と、実際の pristine `5bb4181` の 648/738/815 が1件ずつずれていた。レーン内で archive から再測定したおかげで、追加14件の判定を実測同士で行えた。

## 9. git / push 状態

- 実装・検証・初版レポート commit: `f572b5a`（`fix(input): reject non-object manifest and workflow roots`）
- push 実行コマンド: `git push origin lane/chameleon-manifest-shape`
- push 結果: 失敗（exit 128）。この clone の origin は HTTPS で、non-interactive 環境では認証情報を読めず `fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。
- レーン指示どおり、認証失敗を記録してここで停止する。PR は作成していない。main へも push していない。branch 内容の取り込み/transport 対処は本体側へ委ねる。
