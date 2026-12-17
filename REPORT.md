# Chameleon trim 出力原子性レポート

- レーン: `lane/chameleon-trim-atomic`
- 基点: pristine main `6b6e726f98e59edcf9180dcacae9045f95b7fee4`
- 実装コミット（検証対象の先端）: `0e21dd239c533144ce2805782fb070392d36dd7d`
- 実測日: 2026-12-18
- 実施範囲: trim の出力書き込み（`core.py`）、回帰テスト `tests/test_trim_atomic.py`、`CHARTER.md` §9 への追記、このレポートとチェックポイントだけ。denoise / effects / convert / normalize / mono / manifest / workflow、README、version、依存定義、CI 定義には触れていない。

## 1. trim の出力経路の列挙

ソース上、trim の本番 writer は1つだけだった。`WAVProcessor.trim_silence` が `_extract_audio_range` を呼び、`_extract_audio_range` の呼び出し元はこの1か所だけである。したがって入口ごとの差は出力名と呼び出し adapter だけで、書き込み方式の分岐（別の streaming writer や copy-through writer）は存在しない。

| 経路 | 入口から writer への到達 | 出力名 / 指定 |
| --- | --- | --- |
| core 同期 API | `core.trim_silence` → `_processor.trim_silence` → `_extract_audio_range` | caller が指定 |
| core 非同期 API | `core.trim_silence_async` → executor 内の同じ sync method | caller が指定 |
| core CLI | `python core.py trim` → module API | caller が指定 |
| main CLI / processor | `process --trim` → `_process_single_file_stdlib` → `_STDLIB_FILE_OPERATIONS["trim"]` → `core.trim_silence` | 既定 `*_trimmed.wav`、output path/dir で変更可。numpy の有無に関わらず stdlib core へ行く |
| BatchProcessor 同期 | `process_directory` → `_build_operation_runner` → `processor.trim_silence` | `trimmed_<input name>` |
| BatchProcessor 非同期 | `process_directory_async` / `batch_process_async` → 同じ `_build_operation_runner` | `trimmed_<input name>` |
| ParallelBatchProcessor | `process_directory_async` → `processor.trim_silence_async` | input 隣接の `<stem>.trimmed.wav` |

## 2. pristine での再現

### 2.1 adapter 経路ごとの write 失敗注入

方法: pristine archive `/tmp/ch-trim-pristine` で `core.open_secure` を probe 用 wrapper に差し替え、1回目の write（WAV header）は成功させ、2回目の write で 17 bytes だけ書いて `OSError("simulated disk failure after partial write")` を発生させた。既存出力は有効な 844-byte WAV。入力は 0.1s silence + tone + 0.1s silence の 8000Hz mono WAV。

| 経路 | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| core 同期 API | `success=False` / simulated disk failure | 844 bytes → 61 bytes | 否 |
| core 非同期 API | `success=False` / simulated disk failure | 844 bytes → 61 bytes | 否 |
| main process stdlib | `error=Silence trimming failed...`, `kind=input` | 844 bytes → 61 bytes | 否 |
| BatchProcessor 同期 | file result failure、summary つき | 844 bytes → 61 bytes | 否 |
| BatchProcessor 非同期 | file result failure、summary つき | 844 bytes → 61 bytes | 否 |
| ParallelBatchProcessor async | 対象 input の result failure | 844 bytes → 61 bytes | 否 |

61 bytes は header 44 bytes + 注入が書き残した payload 17 bytes であり、既存の正常出力はすでに失われていた。つまり P-06 は pristine で再現した。

ParallelBatchProcessor では、出力が input と同じ directory に `<stem>.trimmed.wav` として作られるため、probe で事前に置いた既存出力自体も `*.wav` scan に拾われる。この adapter 固有の scan 挙動は今回の対象外で変更していない。原子性の測定対象である `<stem>.trimmed.wav` への write は、他経路と同じ `_extract_audio_range` に到達した。

### 2.2 CLI end-to-end での実 write 失敗

方法: 子 process に `RLIMIT_FSIZE=64` を設定し、real write failure (`Errno 27 File too large`) を起こした。既存出力は 20 bytes。制限は probe 子 process 内だけに適用し、bytecode 書き込みは無効化した。

| CLI | pristine return code | pristine stderr/stdout | 既存出力の前 → 後 | 原子だったか |
| --- | ---: | --- | --- | --- |
| `python core.py trim in.wav out.wav 0.05` | 1 | `Silence trimming failed: [Errno 27] File too large` | 20 bytes → 64 bytes | 否 |
| `python main.py process in.wav --trim --threshold 0.05 --output-dir outdir` | 3 | 同じ failure を `Error:` として報告 | 20 bytes → 64 bytes | 否 |

monkeypatch によらない end-to-end でも、両 CLI で既存出力が部分ファイルに化けることを確認した。

## 3. 回帰テストの負の確認

`tests/test_trim_atomic.py`（4件）を pristine archive にコピーして実行した。3構成とも同じ結果だった。

| 構成 | pristine archive での結果 |
| --- | --- |
| bare | `2 failed, 2 passed` |
| numpy-only | `2 failed, 2 passed` |
| numpy+scipy | `2 failed, 2 passed` |

fail した2件は partial-write 時に core API / batch API が既存出力を保持することを要求するテストで、pristine では実際に出力が書き換えられていた。pass した2件は successful replacement と symlink refusal であり、無条件に赤い空テストではない。修正後は3構成とも `4 passed`。

## 4. 修正内容

`_extract_audio_range` が destination を direct open するのをやめ、既存の `core.atomic_output_path` で同 directory の一時ファイルへ書き、writer の close 成功後に `os.replace` で publish するようにした。helper 自体には変更を加えていない。

変更は production code ではこの writer だけである。trim の入口、output naming、threshold 判定、boundary 検出、WAV header patching、sample-range copy、pad byte、成功/失敗 result の形は変えていない。symlinked output は helper が staging 前に拒否し、従来の `O_NOFOLLOW` writer が持っていた symlink 非追随を atomic rename が回避しないようにした。

成功時の byte 互換も実測した。同じ入力に対する pristine と修正後の出力はどちらも 6442 bytes、SHA-256 `a06cc062598d8f5b1e75d5b1078939fcec26b34ee57f8422b535ed1e81ade82a` で一致した。

## 5. 修正後 probe

### 5.1 adapter 経路

§2.1 と同じ注入を修正後 tree に適用した。

| 経路 | 修正後の結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| core 同期 API | `success=False` / simulated disk failure | 844 bytes → 844 bytes（一致） |
| core 非同期 API | `success=False` / simulated disk failure | 844 bytes → 844 bytes（一致） |
| main process stdlib | `error=Silence trimming failed...`, `kind=input` | 844 bytes → 844 bytes（一致） |
| BatchProcessor 同期 | file result failure、summary つき | 844 bytes → 844 bytes（一致） |
| BatchProcessor 非同期 | file result failure、summary つき | 844 bytes → 844 bytes（一致） |
| ParallelBatchProcessor async | 対象 input の result failure | 844 bytes → 844 bytes（一致） |

### 5.2 CLI end-to-end

§2.2 と同じ `RLIMIT_FSIZE=64` probe を修正後 tree に適用した。

| CLI | 修正後 return code | 既存出力の前 → 後 |
| --- | ---: | --- |
| `python core.py trim in.wav out.wav 0.05` | 1 | 20 bytes → 20 bytes（一致） |
| `python main.py process in.wav --trim --threshold 0.05 --output-dir outdir` | 3 | 20 bytes → 20 bytes（一致） |

## 6. テスト件数と全走

numpy-only は full venv に lane-local blocker `/tmp/ch-blockers/numpy_only` を重ね、scipy/librosa/soundfile を import 不可にした。この full venv には librosa/soundfile/fastapi はもともと入っていないため、「numpy+scipy」構成としての結果である。

### collected 件数

| 構成 | 指示された基点 collected | 今回 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 724 | 728 | +4 |
| numpy-only | 814 | 818 | +4 |
| numpy+scipy | 891 | 895 | +4 |

追加した test 件数は4件で、どの構成でも collected は減っていない。

### pytest 全走

3構成とも完了。失敗集合はいずれもレーン指示にあった pristine 既知の chmod/root 環境3件だけと一致した。

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 703 passed, 38 skipped, 5 warnings, 11 subtests passed in 382.50s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 786 passed, 38 skipped, 3 warnings, 11 subtests passed in 357.62s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 881 passed, 14 skipped, 1 warning, 11 subtests passed in 271.98s` | 既知の chmod/root 3件のみ |

3構成とも失敗3件は `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`、`tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`、`tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`。同じ3件を pristine archive でも targeted に実行し、`3 failed` を確認した（chmod で権限を落としても root 実行のため書き込み/読み込みを拒否できない既知の環境失敗）。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- targeted RuntimeWarning gate: `pytest -q -W error::RuntimeWarning tests/test_trim_atomic.py tests/test_normalize_atomic.py tests/test_mono_atomic.py` は `13 passed, 1 skipped`、exit 0
- `git diff --check`: exit 0

## 7. 選ばなかった案と理由

- **新しい atomic 仕組みを作らない**: normalize / mono と同じ same-directory staging + `os.replace` で必要十分であり、trim だけ別方式にすると cleanup、symlink 拒否、suffix 保持の検証面が増える。helper の変更も不要だった。
- **write 後に fsync する案は採らない**: 本レーンの欠陥は readers に partial file が見える atomicity であり、power-loss durability ではない。fsync は既存 helper の約束にもなく、性能と scope を変える。
- **adapter ごとに atomic 化しない**: 全入口が1つの `_extract_audio_range` に集約しているため、writer を1か所直す方が drift がない。
- **ParallelBatchProcessor の scan 挙動を変えない**: 既存 output-like file も batch input に拾われる点は probe で観察したが、trim atomicity と独立した挙動であり、レーン範囲外なので変更しなかった。
- **失敗分類を変えない**: main process は write failure を `kind=input` と返す。分類の正しさは別問題で、今回は atomicity だけを直した。

## 8. 暗黙の不変条件

- `atomic_output_path` は同じ directory に temporary file を作るので、rename は同 filesystem 内で行われる。
- temporary file は destination suffix（通常 `.wav`）を保つ。今回の writer は生 bytes を書くので suffix に semantic はないが、helper 契約を変えなかった。
- write が例外で中断した場合、temporary file は best-effort で unlink される。process 自体が kill された場合の orphan temp 掃除までは保証しないが、destination の atomic visibility は保たれる。
- atomicity は「旧 complete output か新 complete output のどちらかが見える」ことであって、power-loss 後の durability 保証ではない。
- symlink refusal は pre-staging check であり、check 後に symlink を置き換える攻撃者まで防ぐものではない。従来の normalize/mono atomic helper と同じ脅威モデルである。
- trim は入力と出力が同じ file の in-place processing を拒否する。この挙動は変更していない。
- atomic publication は新しい inode の rename なので、上書き対象の metadata を引き継がない。実測では mode 0644 の既存出力を trim で置き換えた場合、pristine direct write では 0644 が残り、修正後は `mkstemp` / `open_secure` 由来の 0600 になった。hardlink alias も rename では切れる。これは normalize/mono と同じ helper の既存契約であり、今回 helper の契約は変更していない。

## 9. 自己レビュー

- 修正は `_extract_audio_range` の open 先だけで、sample boundary / copy loop / pad byte / header patching に手を入れていない。
- 成功出力の SHA-256 が pristine と一致することを実測した。
- 失敗注入は header write 後の payload write で発生させており、「open 前に失敗するだけ」の弱い probe ではない。
- CLI probe は monkeypatch ではなく `RLIMIT_FSIZE` による real write failure で、pristine で 64 bytes の partial output、修正後で既存出力保持を確認した。
- テストの assertion 削除、skip 追加、mock による既存失敗の隠蔽はしていない。追加した monkeypatch は失敗を注入するためだけに使い、既存テストを通すための挙動隠蔽には使っていない。

## 10. 未検証 / 残件

- power-loss durability（fsync 粒度）は検証していない。今回保証するのは destination の atomic visibility だけである。
- full venv には numpy/scipy があるが librosa/soundfile/fastapi は入っていない。したがって numpy+scipy 構成の結果であり、audio/api extra を含む full install ではない。
- atomic rename による metadata 非保持（mode/hardlink alias）は実測・記録したが、helper の契約として normalize/mono と共有されているため変更していない。この契約を変えるかは別レーンの判断。
- `git push origin lane/chameleon-trim-atomic` は HTTPS 認証不可で exit 128（`fatal: could not read Username for 'https://github.com': terminal prompts disabled`）だった。branch commit までは完了し、push/取り込みは本体側に残る。

## 11. ループへの還元

- 分類: P-06（出力 write 中断で既存の正常出力が partial output に化ける）。trim では pristine で再現し、実装条件が成立した。
- 再発点検: normalize / mono / trim は atomic 化済み。残りの書き手として denoise / effects / convert / manifest / workflow 等を個別レーンで同じ順序（writer 列挙 → pristine probe → 再現時だけ helper 再利用）で点検するのが次の種。
- 次の種候補: `main.py` numpy path の denoise / convert output write。ただし今回の範囲外なので probe も修正もしていない。
- 観察メモ: `atomic_output_path` の temp prefix は経緯で `.chameleon-normalize-` のままだが、mono/trim も同じ helper を使う。動作上の問題ではないため今回は変えなかった。命名を変える場合は normalize/mono/trim の atomic regression を同時に確認する。
