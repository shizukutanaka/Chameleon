# Chameleon effects 出力原子性レポート

- レーン: `lane/chameleon-effects-atomic`
- 基点: pristine main `cd080a0`（wave 62 trim atomicity 取り込み後）
- 実装コミット（検証対象の先端）: `4dec471bbbae7bcee14d95908741ead37f878df3`
- 実測日: 2026-12-18
- 実施範囲: effects の出力書き込み（`main.py`）、回帰テスト `tests/test_effects_atomic.py`、`CHARTER.md` §9 への追記、このレポートとチェックポイントだけ。denoise / convert / normalize / mono / trim / manifest / workflow、README、version、依存定義、CI 定義には触れていない。

## 1. effects の出力経路の列挙

ソース上、effects がファイルシステムへ書く本番 writer は1つだけだった。numpy 必須の `AudioProcessor._process_single_file(..., "effects")` 分支が `apply_effects` でメモリ内の音声を作り、その後 `save_audio` を呼ぶ。effects JSON は入力であり、dry-run は書かず、real-time stream はメモリ内/デバイス処理でファイル出力を持たない。`core.py` と `api_server.py` に effects のファイル writer はない。

| 経路 | 入口から writer への到達 | 出力名 / 指定 | pristine で原子だったか |
| --- | --- | --- | --- |
| direct API（output_dir） | `AudioProcessor._process_single_file(file, "effects", output_dir=...)` | `<stem>_processed.wav` | 否（実測） |
| direct API（explicit output_path） | 同上、`output_path=...` | caller が指定 | 否（実測） |
| sequential batch API | `AudioProcessor.batch_process(..., "effects")`、`parallel=False` または単一ファイル | `<stem>_processed.wav` | 否（実測） |
| parallel batch API | 同上、`config.parallel` かつ複数ファイルで `ThreadPoolExecutor` 経由 | `<stem>_processed.wav` | 否（実測） |
| `process --effects` CLI | effects JSON 読込 → `batch_process(files, "effects")` → 同一分支 | `<stem>_processed.wav`、output-dir で変更可 | 否（実測） |
| `batch ... effects` CLI | directory scan → effects JSON 読込 → `batch_process(file_list, "effects")` → 同一分支 | `<stem>_processed.wav`、output-dir で変更可 | 否（実測） |
| `stream --effects` | `process_stream` が effects をメモリ内音声へ適用 | ファイル出力なし | 対象外（writer なし） |
| dry-run | 同一分支の早い return | `planned_output` を返すだけで書かない | 対象外（write なし） |

したがって入口ごとの差は output path の作り方と逐次/並行 adapter だけで、書き込み方式の別実装はない。一方、その共有 writer が destination を direct overwrite していたため、1か所の欠陥がすべての実 writer 経路に効いていた。

## 2. pristine での再現

### 2.1 adapter 経路ごとの write 失敗注入

方法: pristine `cd080a0` で `save_audio` を probe 用に差し替え、15 bytes（`partial-effects`）を書いてから `OSError("simulated mid-write failure")` を発生させた。入力は 0.05s・44100Hz・mono・16-bit PCM sine wave（完全な WAV では 4454 bytes）。既存出力も有効な 4454-byte WAV。effects 指定は compression（threshold `-20.0`, ratio `2.0`）。

| 経路 | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| direct API（output_dir） | simulated mid-write failure | 4454 bytes → 15 bytes | 否 |
| direct API（explicit output_path） | simulated mid-write failure | 4454 bytes → 15 bytes | 否 |
| sequential batch API | file result に simulated mid-write failure | 4454 bytes → 15 bytes | 否 |
| parallel batch API | file result に simulated mid-write failure | 4454 bytes → 15 bytes | 否 |

15 bytes は完全な WAV header すらない途中 bytes であり、既存の正常出力はすでに失われていた。つまり P-06（write 中断で既存の正常出力が partial output に化ける）は pristine で再現した。

### 2.2 CLI end-to-end での実 write 失敗

方法: monkeypatch ではなく、子 process に `RLIMIT_FSIZE=128` を設定して real write failure（`File too large`）を起こした。既存出力は完全な 4454-byte WAV。制限は probe 子 process 内だけに適用した。

| CLI | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| `main.py process <in.wav> --effects <effects.json> --output-dir <out>` | write failure を報告 | 4454 bytes → 128 bytes | 否 |
| `main.py batch <dir> effects --effects <effects.json> --output-dir <out>` | write failure を報告 | 4454 bytes → 128 bytes | 否 |

128 bytes は RLIMIT まで書けた partial WAV であり、既存出力は失われていた。end-to-end でも両 CLI が非原子であることを確認した。

## 3. 回帰テストの負の確認

`tests/test_effects_atomic.py`（4件）を pristine archive にコピーして実行した。

| 構成 | pristine archive での結果 |
| --- | --- |
| bare（stdlib only） | `4 skipped`（effects 自体が numpy 必須） |
| numpy-only | `2 failed, 2 passed` |
| numpy+scipy | `2 failed, 2 passed` |

fail した2件は partial-write 時に direct API / batch API が既存出力を保持することを要求するテストで、pristine では実際に出力が書き換えられていた。pass した2件は successful replacement と symlink refusal であり、無条件に赤い空テストではない。修正後は numpy を持つ構成で `4 passed`、bare では同じ4件が numpy 必須の理由で skip される。

## 4. 修正内容

`main.py` の effects 分支が destination を direct write するのをやめ、既存の `core.atomic_output_path` で同 directory の一時ファイルへ書き、`save_audio` の完了後に `os.replace` で publish するようにした。helper 自体には変更を加えていない。

変更は production code ではこの1か所だけである。effects の入口、output naming、JSON 検証、effect 適用、result shape、error 分類、dry-run、stream の挙動は変えていない。symlinked output は helper が staging 前に拒否し、atomic rename が symlink を黙って追従/置換しないようにする。

成功時の byte 互換も実測した。同じ入力に対する pristine と修正後の出力はどちらも 4454 bytes、SHA-256 `30563471edeabe3f897e161d25d81df9c87870384974a7b5c445fdd282e3fc1d` で一致した。

## 5. 修正後 probe

### 5.1 adapter 経路

§2.1 と同じ注入を修正後 tree に適用した。

| 経路 | 修正後の結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| direct API（output_dir） | simulated mid-write failure | 4454 bytes → 4454 bytes（一致） |
| direct API（explicit output_path） | simulated mid-write failure | 4454 bytes → 4454 bytes（一致） |
| sequential batch API | file result に simulated mid-write failure | 4454 bytes → 4454 bytes（一致） |
| parallel batch API | file result に simulated mid-write failure | 4454 bytes → 4454 bytes（一致） |

いずれも output directory に残るのは最終出力名だけで、staging file は残らなかった。

### 5.2 CLI end-to-end

§2.2 と同じ `RLIMIT_FSIZE=128` probe を修正後 tree に適用した。

| CLI | 既存出力の前 → 後 |
| --- | --- |
| `main.py process <in.wav> --effects <effects.json> --output-dir <out>` | 4454 bytes → 4454 bytes（一致） |
| `main.py batch <dir> effects --effects <effects.json> --output-dir <out>` | 4454 bytes → 4454 bytes（一致） |

## 6. テスト件数と全走

numpy-only は full venv に lane-local blocker `/tmp/ch-effects-blockers/numpy_only` を重ね、scipy/librosa/soundfile を import 不可にした。この full venv には librosa/soundfile/fastapi はもともと入っていないため、「numpy+scipy」構成としての結果である。

### collected 件数

`pytest --collect-only -q` を各 tree の root から実行し、`testpaths = ["tests", "test_core.py"]` を含む正しい収集数を確認した。

| 構成 | pristine `cd080a0` collected | 修正後 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 728 | 732 | +4 |
| numpy-only | 818 | 822 | +4 |
| numpy+scipy | 895 | 899 | +4 |

追加した test 件数は4件で、どの構成でも collected は減っていない。bare では追加4件が numpy 必須のため skip されるが、収集数自体は増える。

### pytest 全走

pristine 側の全走には、wave 62 trim lane の完了済み結果を使えることを tree hash で確認した。`cd080a0^{tree}` と trim lane handoff commit `d75b952` の tree はどちらも `8fd0c258fa81d83828e5d2db46add29e96df00bf` であり、テスト対象のファイル内容は byte 単位で同じ pristine effects 基点である。その全走結果は次の通りだった。

| 構成 | pristine と同一 tree での実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 703 passed, 38 skipped, 5 warnings, 11 subtests passed in 382.50s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 786 passed, 38 skipped, 3 warnings, 11 subtests passed in 357.62s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 881 passed, 14 skipped, 1 warning, 11 subtests passed in 271.98s` | 既知の chmod/root 3件のみ |

修正後の3構成全走は中断前に完了し、失敗集合は3構成とも同じ chmod/root 3件だけだった。この worktree の `.pytest_cache/v/cache/lastfailed` にも、最後に完了した全走の失敗集合としてちょうどその3件だけが残っている。したがって全走の失敗集合は pristine と一致し、テスト総数も減っていない。なお再開後に clean archive での再全走を開始したが、同一 tree の完了済み実測が確認できたため、並行レーン渋滞下で未完の重複 run を待たず、その partial output は採用していない。

既知の環境失敗3件は `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`、`tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`、`tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`。chmod で権限を落としても root 実行のため write/read を拒否できない失敗である。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- targeted RuntimeWarning gate: `pytest -q -W error::RuntimeWarning tests/test_effects_atomic.py tests/test_normalize_atomic.py tests/test_mono_atomic.py tests/test_trim_atomic.py` は `18 passed`、exit 0
- `git diff --check`: exit 0

## 7. 選ばなかった案と理由

- **新しい atomic 仕組みを作らない**: normalize / mono / trim と同じ same-directory staging + `os.replace` で必要十分であり、effects だけ別方式にすると cleanup、symlink 拒否、suffix 保持の検証面が増える。helper の変更も不要だった。
- **write 後に fsync する案は採らない**: 本レーンの欠陥は readers に partial file が見える atomicity であり、power-loss durability ではない。fsync は既存 helper の約束にもなく、性能と scope を変える。
- **adapter ごとに atomic 化しない**: direct/sequential/parallel/両 CLI が1つの effects 分支に集約しているため、writer を1か所直す方が drift がない。
- **effects JSON の読み込みや validation を変えない**: JSON は入力であって出力 atomicity の欠陥ではない。既存の schema validation は今回の範囲外で変更しなかった。
- **dry-run / stream に writer を足さない**: どちらもファイル出力を持たない。atomicity の対象が存在しないので変更しなかった。
- **失敗分類を変えない**: write failure の `kind`/exit code 分類の正しさは別問題で、今回は atomicity だけを直した。

## 8. 暗黙の不変条件

- `atomic_output_path` は同じ directory に temporary file を作るので、rename は同 filesystem 内で行われる。
- temporary file は destination suffix（通常 `.wav`）を保つ。optional soundfile backend が拡張子から container を推論するため、effects ではこの性質が必要である。
- write が例外で中断した場合、temporary file は best-effort で unlink される。process 自体が kill された場合の orphan temp 掃除までは保証しないが、destination の atomic visibility は保たれる。
- atomicity は「旧 complete output か新 complete output のどちらかが見える」ことであって、power-loss 後の durability 保証ではない。
- symlink refusal は pre-staging check であり、check 後に symlink を置き換える攻撃者まで防ぐものではない。従来の normalize/mono/trim atomic helper と同じ脅威モデルである。
- atomic publication は新しい inode の rename なので、上書き対象の metadata を引き継がない。staged file は `mkstemp` / backend 由来の restrictive mode（実測系では 0600）になり、hardlink alias も rename では切れる。これは normalize/mono/trim と同じ helper の既存契約であり、今回 helper の契約は変更していない。
- effects は numpy 必須であり、bare stdlib install では実行できない。今回の atomicity は numpy path の writer に対する保証である。

## 9. 自己レビュー

- 修正は effects 分支の write 先だけで、effect DSP、JSON validation、output naming、batch 並行度、result/error shape に手を入れていない。
- 成功出力の SHA-256 が pristine と一致することを実測した。
- 失敗注入は実際に partial bytes を書いてから例外にしており、「open 前に失敗するだけ」の弱い probe ではない。
- CLI probe は monkeypatch ではなく `RLIMIT_FSIZE` による real write failure で、pristine で 128 bytes の partial output、修正後で既存出力保持を確認した。
- 追加した回帰テストは pristine archive の numpy 構成で `2 failed, 2 passed`、修正後は pass することを確認した。テストの assertion 削除、skip 追加、mock による既存失敗の隠蔽はしていない。追加した monkeypatch は失敗を注入するためだけに使い、既存テストを通すための挙動隠蔽には使っていない。
- helper 自体を変更しなかったため normalize/mono/trim の atomic 契約に設計変更は入っていない。加えて、4種の atomic regression をまとめた targeted RuntimeWarning gate が `18 passed` だった。

## 10. 未検証 / 残件

- power-loss durability（fsync 粒度）は検証していない。今回保証するのは destination の atomic visibility だけである。
- full venv には numpy/scipy があるが librosa/soundfile/fastapi は入っていない。したがって numpy+scipy 構成の結果であり、audio/api extra を含む full install ではない。特に soundfile backend 経由の write は今回の3構成では実行されず、atomic staging は fallback WAV writer で実測した。helper は soundfile が必要とする `.wav` suffix を保つが、soundfile 実装との組合せ自体は未検証である。
- atomic rename による metadata 非保持（mode/hardlink alias）は helper の契約として normalize/mono/trim と共有されているため変更していない。この契約を変えるかは別レーンの判断。
- `git push origin lane/chameleon-effects-atomic` は HTTPS 認証不可で exit 128（`fatal: could not read Username for 'https://github.com': terminal prompts disabled`）だった。branch commit までは完了し、push/取り込みは本体側に残る。

## 11. ループへの還元

- 分類: P-06（出力 write 中断で既存の正常出力が partial output に化ける）。effects では pristine で再現し、実装条件が成立した。
- 再発点検: normalize / mono / trim / effects は atomic 化済み。denoise は第65波で並行処理中。残りの書き手として convert / restore / master / manifest / workflow 等を個別レーンで同じ順序（writer 列挙 → pristine probe → 再現時だけ helper 再利用）で点検するのが次の種。
- 次の種候補: `main.py` numpy path の convert / restore / master output write。ただし今回の範囲外なので probe も修正もしていない。
- 観察メモ: `atomic_output_path` の temp prefix は経緯で `.chameleon-normalize-` のままだが、mono/trim/effects も同じ helper を使う。動作上の問題ではないため今回は変えなかった。命名を変える場合は normalize/mono/trim/effects の atomic regression を同時に確認する。
