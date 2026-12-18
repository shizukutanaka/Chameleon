# Chameleon convert 出力原子性レポート

- レーン: `lane/chameleon-convert-atomic`
- 基点: pristine main `b79efe9`（第65波 denoise atomic 取り込み後）
- 実装コミット（検証対象の先端）: `9ad6bc11402d494f513bc1069e79c55781de1bf4`
- 実測日: 2026-12-18
- 実施範囲: convert の出力書き込み（`main.py`）、回帰テスト `tests/test_convert_atomic.py`、`CHARTER.md` §9 への判断記録追加、このレポートとチェックポイントだけ。effects / tasks / restore / master / normalize / mono / trim / denoise / manifest / workflow、README、version、依存定義、CI 定義には触れていない。

## 1. convert の出力経路の列挙

### 1.1 ファイルを書く production 経路

ソース上、convert がファイル出力へ到達する本番経路は1系統だけだった。入口の違いはあっても、最後はすべて `AudioProcessor._process_single_file(..., "convert")` に収束し、そこで `convert_audio` の in-memory conversion の後に `save_audio` が呼ばれる。

| 経路 | 入口から writer への到達 | 出力名 / 指定 | writer 分岐 |
| --- | --- | --- | --- |
| Python API direct | `AudioProcessor._process_single_file(..., "convert")` → `convert_audio` → `save_audio` | 既定 `<stem>_converted[_<rate>Hz]_<bits>bit.wav`。`output_path` / `output_dir` で変更可 | `save_audio` 内で soundfile backend または stdlib fallback |
| main CLI `process --convert` | CLI dispatcher → `AudioProcessor.batch_process` → `_process_single_file` | 既定名、`--output-dir` で変更可 | 同上。入力1件なら sequential、複数なら parallel adapter |
| main CLI `batch <dir> convert` | batch dispatcher → file gather → `AudioProcessor.batch_process` → `_process_single_file` | 既定名、`--output-dir` で変更可 | 同上。複数入力では ThreadPoolExecutor 経由だが writer は同じ |

convert らしさによる writer 経路の分裂はなかった。same-rate/bit-depth conversion と resample conversion は、どちらも `convert_audio` の内部処理と出力命名が違うだけで、同じ `save_audio` call に進む。`target_format` は `wav` だけが受け付けられ、それ以外は output write 前に `convert_audio` で reject される。CLI の `--convert-format` / `batch --format` も `wav` だけを受け付ける。

`output_path` explicit destination は Python API の形であり、任意 suffix（例 `.flac`）を指定できる。これも writer に到達する前の path resolution が違うだけで、同じ `save_audio` call だった。また numpy path は入力を decode してから書くため、explicit `output_path` が入力自身である in-place conversion も writer に到達する。

### 1.2 非経路

- `core.py` の `ALLOWED_BATCH_OPERATIONS` は `analyze / normalize / mono / trim` であり、dependency-free core batch に convert operation はない。`convert_to_mono` は mono downmix であって、この format/resolution convert ではない。
- `core.BatchProcessor` / `ParallelBatchProcessor` に convert operation はない。
- API server の batch operation は `analyze|normalize` に制限され、convert を受けない。
- batch automation / workflow / personal aliases に convert の独立 writer はなかった。

### 1.3 依存構成ごとの到達性

| 構成 | convert writer への到達 | この lane 環境の backend 到達性 |
| --- | --- | --- |
| bare（stdlib only） | 到達しない。numpy 不在で `UnsupportedOperationError` が processing 前に出る | writer 非到達 |
| numpy-only（scipy/librosa/soundfile blocked） | 到達する。resample は built-in windowed-sinc fallback を使う | soundfile がないため stdlib fallback `_save_wav_basic` |
| numpy+scipy（full venv） | 到達する。resample は scipy `resample_poly` を使う | この venv には soundfile/librosa がないため stdlib fallback。soundfile を実装した環境では conditional soundfile branch になるが、その実 backend は本環境では非到達 |

full venv は numpy 1.26.4 / scipy 1.11.4 / pytest 9.2.0 を持ち、soundfile/librosa は入っていない。numpy-only は同じ full venv に lane-local blocker `/tmp/ch-convert-blockers/numpy_only` を重ね、scipy/librosa/soundfile を import 不可にした。bare venv には numpy/scipy/librosa/soundfile がなく、pytest だけがある。

## 2. pristine での再現

pristine archive `/tmp/ch-convert-pristine`（`git archive b79efe9`）を使った。既存出力は有効な 52-byte WAV（4 frames）として置いた。再開後の確認 probe では注入 payload を `partial-convert-write`（21 bytes）に揃え、in-place 入力は 8,864 bytes の valid WAV とした。

### 2.1 `save_audio` 途中失敗の注入

方法: `_process_single_file` 内の writer 呼び出しが disk failure 相当の例外を途中で受けた状況を再現するため、`processor.save_audio` を probe 用に差し替え、destination に `partial-convert-write` を書いてから `OSError("simulated mid-write failure")` を出した。

| 構成 / 形 | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| numpy-only / same-rate | `OSError: simulated mid-write failure` | 52 bytes → 21 bytes partial | 否 |
| numpy-only / resample 22050Hz | 同じ | 52 bytes → 21 bytes partial | 否 |
| numpy-only / explicit `output_path=explicit-output.flac` | 同じ | 52 bytes → 21 bytes partial | 否 |
| numpy-only / in-place `output_path=input` | 同じ | 8,864 bytes complete input → 21 bytes partial | 否 |
| numpy+scipy / same-rate | 同じ | 52 bytes → 21 bytes partial | 否 |
| numpy+scipy / resample 22050Hz | 同じ | 52 bytes → 21 bytes partial | 否 |
| numpy+scipy / explicit `.flac` | 同じ | 52 bytes → 21 bytes partial | 否 |
| numpy+scipy / in-place | 同じ | 8,864 bytes complete input → 21 bytes partial | 否 |
| bare / same-rate | `UnsupportedOperationError: Operation 'convert' requires numpy...` | 52 bytes → 52 bytes unchanged | writer 非到達 |

numpy-only / numpy+scipy のどちらでも、既存の正常出力は失敗時点ですでに失われていた。bare ではそもそも writer に到達せず、出力は変わらなかった。

### 2.2 stdlib fallback writer 内での失敗注入

方法: `main.open_secure` を probe wrapper に差し替え、累計61 bytes までは実際に書き、それ以降の write で `OSError("simulated mid-write failure")` を出した。61 bytes は header と一部 payload が残る torn write で、open 前失敗ではない。

| 構成 / conversion 形 | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| numpy-only / same-rate | `OSError: simulated mid-write failure` | 52 bytes → 61 bytes partial WAV | 否 |
| numpy-only / resample | 同じ | 52 bytes → 61 bytes partial WAV | 否 |
| numpy+scipy / same-rate | 同じ | 52 bytes → 61 bytes partial WAV | 否 |
| numpy+scipy / resample | 同じ | 52 bytes → 61 bytes partial WAV | 否 |

### 2.3 soundfile conditional branch の source-level probe

方法: 本 venv には real soundfile がないため、`main.HAS_SOUNDFILE=True` と fake `sf.write` を注入し、fake が destination に partial bytes を書いて失敗した後、stdlib fallback も失敗する条件を作った。これは real soundfile backend の測定ではなく、conditional branch が final path を direct に受けていたことの確認である。

| 形 | pristine での fake soundfile path | pristine での結果 | 既存出力の前 → 後 |
| --- | --- | --- | --- |
| 既定 `.wav` output | final destination そのもの（`sf_path_is_destination=true`） | fallback の `OSError` | 52 bytes → 17 bytes partial |
| explicit `.flac` output | final destination そのもの、suffix `.flac` | fallback の `OSError` | 52 bytes → 17 bytes partial |

real soundfile package はこの lane 環境に入っていないため、その実装自身の partial-write 挙動は未測定である。ただし pristine source では soundfile branch にも final destination が direct に渡されていた。

### 2.4 CLI end-to-end real write failure

方法: monkeypatch を使わず、`RLIMIT_FSIZE=64` と `SIGXFSZ` ignore を child process に設定し、`process --convert` と `batch ... convert`（2 inputs、default parallel）を実行した。これは write syscall が `EFBIG` で失敗する real write failure である。

| 構成 / CLI | pristine return code | pristine の既存出力 |
| --- | ---: | --- |
| numpy-only / `process --convert` | 1 | 52 bytes → 64 bytes partial |
| numpy-only / `batch ... convert`（2件 parallel） | 1 | 両方とも 52 bytes → 64 bytes partial |
| numpy+scipy / `process --convert` | 1 | 52 bytes → 64 bytes partial |
| numpy+scipy / `batch ... convert`（2件 parallel） | 1 | 両方とも 52 bytes → 64 bytes partial |

## 3. 回帰テストの負の確認

追加した `tests/test_convert_atomic.py` は5件である。pristine archive には test file だけをコピーし、production code は `b79efe9` のまま実行した。

| 構成 | pristine | 修正後 |
| --- | --- | --- |
| bare | `5 skipped` | `5 skipped` |
| numpy-only | `3 failed, 2 passed` | `5 passed` |
| numpy+scipy | `3 failed, 2 passed` | `5 passed` |

pristine で落ちたのは direct、parallel-batch、in-place の3つの failure preservation test であり、successful replacement と symlink refusal の2件は pristine でも通った。bare の skip は convert が numpy を要求する既存依存境界によるもので、失敗を隠すための skip ではない。

## 4. 修正内容

`main.py` の convert branch で、`save_audio` に final destination を直接渡すのをやめ、既存の `core.atomic_output_path` が返す同 directory の temporary path に書かせた。writer が正常に戻った後だけ、helper が `os.replace` で final destination に publish する。writer が例外を出した場合は temporary file が残っていても final destination は触られず、helper が temporary file を best-effort で unlink する。

差分は次の形だけである。

```python
converted, converted_sr, resolved_bit_depth = self.convert_audio(...)
with core.atomic_output_path(output_path) as staged_output_path:
    saved_bit_depth = self.save_audio(
        converted,
        str(staged_output_path),
        converted_sr,
        bit_depth=resolved_bit_depth,
    )
```

`atomic_output_path` 自体は変更していない。normalize / mono / trim / denoise と同じ same-directory staging + `os.replace` で必要十分で、新しい atomicity 機構は作らなかった。staging は `save_audio` の外側にあるため、soundfile backend と stdlib fallback の両方を backend-specific code なしに覆う。suffix は destination suffix（`.wav` または explicit `.flac`）を保つ。

成功時の byte 互換も実測した。同じ入力に対する pristine と修正後の出力は両構成とも byte-for-byte identical だった。なおこの環境には soundfile がないため、24-bit request は既存 fallback 挙動により実出力 bit depth は16である。これは pristine/fixed で同じであり、この lane が変えたものではない。

| 構成 / conversion 形 | output size / SHA-256（pristine = 修正後） |
| --- | --- |
| numpy-only / same-rate 16-bit | 8,864 bytes / `9d780823d7558ded35576d56ba576cf1c5542c732ce80a9ce962507d0a1f6e53` |
| numpy-only / resample 22050Hz | 4,454 bytes / `ca3ed78638ab84a35f96b10bd6d2c8663bfbcc3666bb7108ce640f1b06f933f6` |
| numpy-only / requested 24-bit（fallback 16-bit） | 8,864 bytes / `9d780823d7558ded35576d56ba576cf1c5542c732ce80a9ce962507d0a1f6e53` |
| numpy+scipy / same-rate 16-bit | 8,864 bytes / `9d780823d7558ded35576d56ba576cf1c5542c732ce80a9ce962507d0a1f6e53` |
| numpy+scipy / resample 22050Hz | 4,454 bytes / `16247fe4eac44a01ded4c543a82c821f5e28fbb4f308b009d909cb428dbbd91b` |
| numpy+scipy / requested 24-bit（fallback 16-bit） | 8,864 bytes / `9d780823d7558ded35576d56ba576cf1c5542c732ce80a9ce962507d0a1f6e53` |

## 5. 修正後 probe

### 5.1 失敗注入

§2.1–§2.3 と同じ注入を修正後 tree に適用した。

| 構成 / 注入 | 修正後の結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| numpy-only / `save_audio` partial write 後失敗（same/resample/explicit/in-place） | `OSError: simulated mid-write failure` | 52 bytes output または 8,864 bytes input → byte-for-byte unchanged |
| numpy+scipy / 同じ | 同じ | byte-for-byte unchanged |
| numpy-only / stdlib writer 61 bytes 後失敗（same/resample） | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy+scipy / 同じ | 同じ | 52 bytes → 52 bytes unchanged |
| numpy-only / fake soundfile + fallback failure（既定 `.wav` / explicit `.flac`） | fallback writer の `OSError` | 52 bytes → 52 bytes unchanged |

fake soundfile probe では、修正後の fake backend が受け取る path は final destination ではなく、destination と同じ directory・同じ suffix の staged sibling だった（`.wav` / `.flac` とも `sf_path_is_destination=false`）。どの失敗 probe でも output directory に temporary file は残らなかった。

### 5.2 CLI end-to-end

§2.4 と同じ `RLIMIT_FSIZE=64` probe を修正後 tree に適用した。

| 構成 / CLI | 修正後 return code | 修正後の既存出力 |
| --- | ---: | --- |
| numpy-only / `process --convert` | 1 | 52 bytes → 52 bytes unchanged |
| numpy-only / `batch ... convert`（2件 parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged |
| numpy+scipy / `process --convert` | 1 | 52 bytes → 52 bytes unchanged |
| numpy+scipy / `batch ... convert`（2件 parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged |

monkeypatch によらない real write failure でも、reachable numpy 構成では既存の正常出力が壊れないことを確認した。

## 6. テスト件数と全走

### collected 件数

| 構成 | 指示された基点 collected | 今回 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 732 | 737 | +5 |
| numpy-only | 822 | 827 | +5 |
| numpy+scipy | 899 | 904 | +5 |

追加した test 件数は5件で、どの構成でも collected は減っていない。bare では新規5件は convert の dependency gate により skip されるが、test 自体は collect されている。

### pristine baseline の扱い

基点 `b79efe9` は第65波 merge であり、第65波 REPORT の全走対象 `a554ed4` から `b79efe9` への差分は `REPORT.md` と `LANE-CHECKPOINT.md` だけであることを `git diff --name-only a554ed4 b79efe9` で確認した。production/test tree は同じなので、指示された第65波取り込み後の collected 732 / 822 / 899 と、既知 chmod/root 環境失敗3件だけという baseline をそのまま比較基点に使える。

さらにこの lane でも pristine archive `b79efe9` に対し、観測対象の3件だけを3構成で targeted に実行した。結果は3構成とも exit 1 / `3 failed` で、失敗 ID は次の同一集合だった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

これらは chmod で権限を落としても root 実行のため書き込み/読み込みを拒否できない、レーン指示どおりの環境失敗である。

### pytest 全走（修正後）

全走は isolated copy `/tmp/ch-convert-fixed-{bare,numpy,full}-run` で実行し、HOME も run ごとに隔離した。実行コマンドは各 copy の root で `python -m pytest -q`（numpy-only だけ `PYTHONPATH=/tmp/ch-convert-blockers/numpy_only`）である。

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 703 passed, 47 skipped, 5 warnings, 11 subtests passed in 1086.48s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 795 passed, 38 skipped, 3 warnings, 11 subtests passed in 1163.93s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 890 passed, 14 skipped, 1 warning, 11 subtests passed in 1409.68s` | `既知の chmod/root 3件のみ` |

bare は baseline から passed が同じ703、skipped が42→47で、追加5件が dependency gate で skip された形になっている。numpy-only は baseline から passed が790→795で、追加5件が実行された形になっている。numpy+scipy も baseline から passed が885→890で、同じ増分だった。失敗集合はいずれも pristine の既知環境失敗3件だけであり、convert 変更による新規失敗も既存失敗の隠蔽もない。

### その他のゲート

- `~/workspace/tmp-work/chameleon-venvs/full/bin/python -m compileall -q .`: exit 0
- `~/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- `~/workspace/tmp-work/chameleon-venvs/full/bin/python validation_test.py`: exit 0
- targeted RuntimeWarning gate: `pytest -q -W error::RuntimeWarning tests/test_normalize_atomic.py tests/test_mono_atomic.py tests/test_trim_atomic.py tests/test_denoise_atomic.py tests/test_convert_atomic.py` は numpy-only で `23 passed`、exit 0
- `git diff --check`: exit 0

## 7. 選ばなかった案と理由

- **`save_audio` 全体を atomic 化しない**: それなら restore / effects / master まで同時に変わる。それらは今回のレーン範囲外で、別レーンの種として残っている。convert の call site だけを包むのが最小差分である。
- **convert 専用の atomic 仕組みを作らない**: normalize / mono / trim / denoise と同じ same-directory staging + `os.replace` で必要十分であり、convert だけ別方式にすると cleanup、symlink 拒否、suffix 保持、parallel 実行の検証面が増える。helper の変更は不要だった。
- **stdlib fallback だけ atomic にしない**: soundfile backend がある install では direct write が残り、依存構成によって安全性が変わる。`save_audio` の外側で包む方が backend 非依存である。
- **format conversion 全体を再設計しない**: target format は現状 `wav` だけで、非 wav output は explicit `output_path` の suffix によって backend が解釈し得るにすぎない。この product scope / naming / backend capability を変えるのは atomicity とは独立であり、今回は触らない。
- **失敗分類や convert DSP を変えない**: bit depth fallback、resampler の選択、output naming、dry-run、result shape、error kind、exit code の意味は今回の atomicity とは独立である。scope を広げず変更しなかった。
- **write 後 fsync は採らない**: 本レーンの欠陥は readers に partial file が見える atomicity であり、power-loss durability ではない。fsync は既存 helper の約束にもなく、性能と scope を変える。

## 8. 暗黙の不変条件

- `atomic_output_path` は同じ directory に temporary file を作るので、rename は同 filesystem 内で行われる。
- temporary file は destination suffix（通常 `.wav`、explicit output ではその suffix）を保つ。soundfile backend が suffix から container format を推測しても壊れない。
- write が例外で中断した場合、temporary file は best-effort で unlink される。process 自体が kill された場合の orphan temp 掃除までは保証しないが、destination の atomic visibility は保たれる。
- atomicity は「旧 complete output か新 complete output のどちらかが見える」ことであって、power-loss 後の durability 保証ではない。
- symlink refusal は pre-staging check であり、check 後に symlink を置き換える攻撃者まで防ぐものではない。normalize/mono/trim/denoise と同じ脅威モデルである。
- parallel batch では複数 thread が同時に staging するが、temporary name は `tempfile.mkstemp` により一意である。今回の parallel probe で両 output が保持されることを確認した。
- atomic publication は新しい inode の rename なので、上書き対象の metadata を引き継がない。実測上、staged file は `mkstemp` / `open_secure` 由来の restrictive mode になる。hardlink alias も rename では切れる。これは既存 helper の契約で、convert 固有の新方針ではない。
- bare install では convert はこれまでどおり unsupported であり、出力を書かずに失敗する。この挙動は変えていない。
- in-place conversion は numpy path が入力を decode してから write するため到達し得る。atomic化は失敗時に入力を壊さないことを保証するが、成功時に入力が新 output に置き換わる既存意味論は変えない。

## 9. 自己レビュー

- production diff は convert branch の `save_audio` 呼び出しを helper で包む最小差分で、`convert_audio`、writer backend、output naming、batch parallelization に手を入れていない。
- 失敗注入は destination に bytes を書いた後で発生させており、「open 前に失敗するだけ」の弱い probe ではない。
- CLI probe は monkeypatch ではなく `RLIMIT_FSIZE` による real write failure で、pristine では 64 bytes の partial output、修正後では既存出力保持を確認した。
- 成功出力の SHA-256 が pristine と両 numpy 構成で一致することを実測した。
- テストの assertion 削除、skip による既存失敗の隠蔽、mock による失敗隠蔽はしていない。追加した monkeypatch は失敗を注入するためだけに使っている。bare での5件 skip は convert がそもそも numpy を要求する既存依存境界を表すもので、失敗を隠すための skip ではない。
- `tests/test_convert_atomic.py` は pristine archive で numpy-only/full とも `3 failed, 2 passed` を確認し、負の確認を行った。
- 一方で real soundfile backend は環境にないため fake branch probe にとどまる。これは §10 に残件として明記する。

## 10. 未検証 / 残件

- real soundfile backend は本 venv に存在しないため、実 backend としては検証できなかった。fake branch による source-level probe と、staging が `save_audio` の外側にあることによる coverage を確認したにとどまる。
- librosa も本 venv では非到達なので、librosa resampler経路の成功 byte は未検証である。ただし writer atomicity は `save_audio` の外側にあるため backend/resampler に依存しない。
- power-loss durability（fsync 粒度）は検証していない。今回保証するのは destination の atomic visibility だけである。
- full venv には numpy/scipy があるが librosa/soundfile/fastapi は入っていない。したがって numpy+scipy 構成の結果であり、audio/api extra を含む full install ではない。
- atomic rename による metadata 非保持（mode/hardlink alias）は normalize/mono/trim/denoise と共通の helper 契約として残る。この契約を変えるかは別レーンの判断。
- push 結果は §12 に記す。

## 11. ループへの還元

- 分類: P-06（出力 write 中断で既存の正常出力が partial output に化ける）。convert では pristine で再現し、実装条件が成立した。
- 再発点検: `main.py` の numpy output branches では normalize / denoise / convert が atomic 化済みで、mono / trim は stdlib core で atomic 化済み。`restore` / `effects` / `master` には `save_audio(... final output ...)` への direct call が残っており、同じ順序（writer 列挙 → pristine probe → 再現時だけ helper 再利用）で個別レーンの種にできる。effects と restore/master は並行レーンで扱われているため、この lane では触っていない。
- core batch には convert がないため、convert については core 側の再発点はない。今後 core に format convert を追加する場合は、最初から `atomic_output_path` を使うべきである。
- 観察メモ: `atomic_output_path` の temp prefix は経緯で `.chameleon-normalize-` のままだが、convert も同じ helperを使う。動作上の問題ではないため今回は変えなかった。命名を変える場合は normalize/mono/trim/denoise/convert の atomic regression を同時に確認する。
- 次の種: explicit `output_path` に非 `.wav` suffix を許す Python API shape と、target format が `wav` のみという product contract の関係は、atomicity とは別に整理余地がある。ただしこれは README/scope/backend capability に関わるので、この lane では判断しない。

## 12. git / push

- 実装コミット: `9ad6bc11402d494f513bc1069e79c55781de1bf4` (`fix(convert): publish output files atomically`)。production/test/CHARTER を含む。
- この REPORT と完了済み checkpoint は、続く docs handoff コミットとして同じ local branch `lane/chameleon-convert-atomic` に積む。
- push 結果: `GIT_TERMINAL_PROMPT=0 git push origin lane/chameleon-convert-atomic` は exit 128、`fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。HTTPS 認証がこのレーン環境にないため、push / 取り込み / PR 作成は本体側に残る。
- PR は作っていない。main へ直接 push もしていない。
