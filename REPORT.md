# Chameleon denoise 出力原子性レポート

- レーン: `lane/chameleon-denoise-atomic`
- 基点: pristine main `cd080a0`（第62波 trim atomic 取り込み後）
- 実装コミット（検証対象の先端）: `a554ed42b194c49d80c1d33c1cae30e9ff9a2d77`
- 実測日: 2026-12-18
- 実施範囲: denoise の出力書き込み（`main.py`）、回帰テスト `tests/test_denoise_atomic.py`、`CHARTER.md` §9 への判断記録追加、このレポートとチェックポイントだけ。effects / convert / normalize / mono / trim / manifest / workflow、README、version、依存定義、CI 定義には触れていない。

## 1. denoise の出力経路の列挙

### 1.1 ファイルを書く production 経路

ソース上、denoise がファイル出力へ到達する本番経路は1系統だけだった。`core.py` には denoise 実装がなく、`ALLOWED_BATCH_OPERATIONS` にも denoise はない。`audio_restoration.py` の `AdaptiveDenoiser` / `AudioRestorer` は ndarray を返す in-memory 処理で、ここではファイルを書かない。API server の batch operation は `analyze|normalize` に制限され、denoise を受けない。

| 経路 | 入口から writer への到達 | 出力名 / 指定 | writer 分岐 |
| --- | --- | --- | --- |
| Python API direct | `AudioProcessor._process_single_file(..., "denoise")` → `remove_noise` → `save_audio` | 既定 `<stem>_denoised.wav`。`output_path` / `output_dir` で変更可 | `save_audio` 内で soundfile backend または stdlib fallback |
| main CLI `process --denoise` | CLI dispatcher → `AudioProcessor.batch_process` → `_process_single_file` | 既定 `<stem>_denoised.wav`、 `--output-dir` で変更可 | 同上。入力1件なら sequential、複数なら parallel adapter |
| main CLI `batch <dir> denoise` | batch dispatcher → file gather → `AudioProcessor.batch_process` → `_process_single_file` | `<stem>_denoised.wav`、 `--output-dir` または input 隣接 | 同上。複数入力では ThreadPoolExecutor 経由だが writer は同じ |
| personal aliases / workflow guidance | `audio-denoise` alias 等 → `main.py process --denoise` | alias は独立した writer を持たない | main CLI と同じ |

したがって atomicity の意味では adapter ごとの writer 差はない。分岐があるのは `save_audio` の内部 backend だけである。

### 1.2 依存構成ごとの到達性

| 構成 | denoise writer への到達 | 今回の backend 到達性 |
| --- | --- | --- |
| bare（stdlib only） | 到達しない。numpy 不在で `UnsupportedOperationError` が processing 前に出る | writer 非到達 |
| numpy-only（scipy/librosa/soundfile blocked） | 到達する。`remove_noise` は scipy 不在で入力をそのまま返し、それでも output は書かれる | この venv には soundfile がないため stdlib fallback `_save_wav_basic` |
| numpy+scipy（full venv） | 到達する。`remove_noise` の実 spectral subtraction が走る | この venv には soundfile/librosa がないため stdlib fallback。soundfile を実装した環境では conditional soundfile branch になるが、その実 backend は本環境では非到達 |

soundfile branch は本環境の2つの numpy 構成では実 backend として再現できなかった。ただし pristine では denoise が final destination をそのまま `save_audio` に渡していたため、source 上は soundfile branch も direct final path を受け取る。修正は `save_audio` 呼び出し全体を包むので backend ごとの分岐を増やしていない。

## 2. pristine での再現

pristine archive `/tmp/ch-denoise-pristine`（`git archive HEAD`、HEAD=`cd080a0`）を使った。既存出力は有効な 52-byte WAV（4 samples）として置いた。

### 2.1 `save_audio` 途中失敗の注入

方法: `_process_single_file` 内の writer 呼び出しが disk failure 相当の例外を途中で受けた状況を再現するため、`processor.save_audio` を probe 用に差し替え、destination に `partial-denoise-write` を書いてから `OSError("simulated mid-write failure")` を出した。

| 構成 | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| numpy-only | `OSError: simulated mid-write failure` | 52 bytes → 21 bytes partial | 否 |
| numpy+scipy | `OSError: simulated mid-write failure` | 52 bytes → 21 bytes partial | 否 |

numpy-only / numpy+scipy のどちらでも、既存の正常出力は失敗時点ですでに失われていた。

### 2.2 stdlib fallback writer 内での失敗注入

方法: `main.open_secure` を probe wrapper に差し替え、累計61 bytes までは実際に書き、それ以降の write で `OSError("simulated mid-write failure")` を出した。61 bytes は header と一部 payload が残る torn write で、open 前失敗ではない。

| 構成 | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| numpy-only | `OSError: simulated mid-write failure` | 52 bytes → 61 bytes partial WAV | 否 |
| numpy+scipy | `OSError: simulated mid-write failure` | 52 bytes → 61 bytes partial WAV | 否 |

### 2.3 soundfile conditional branch の source-level probe

方法: 本 venv には soundfile がないため、`main.HAS_SOUNDFILE=True` と fake `sf.write` を注入し、fake が destination に partial bytes を書いて失敗した後、stdlib fallback も同じく途中失敗する条件を作った。これは real soundfile backend の測定ではなく、conditional branch が final path を direct に受けていたことの確認である。

| 構成 | pristine での結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| numpy-only + fake soundfile branch | fallback writer の `OSError` | 52 bytes → 61 bytes partial |
| numpy+scipy + fake soundfile branch | fallback writer の `OSError` | 52 bytes → 61 bytes partial |

real soundfile 自体の失敗時の部分書き込み挙動は今回の環境では非検証。少なくとも pristine では、soundfile branch と fallback のどちらにも atomic staging がなかった。

### 2.4 CLI end-to-end での実 write 失敗

方法: 子 process に `RLIMIT_FSIZE=64` を設定し、monkeypatch ではない real write failure（`Errno 27 File too large`）を起こした。制限は probe 子 process 内だけに適用し、bytecode 書き込みは無効化した。`process` は入力1件、`batch` は入力2件で parallel batch adapter を通した。

| 構成 / CLI | pristine return code | pristine での既存出力 | 原子だったか |
| --- | ---: | --- | --- |
| numpy-only / `process --denoise` | 1 | 52 bytes → 64 bytes partial | 否 |
| numpy-only / `batch ... denoise`（2件 parallel） | 1 | 両方とも 52 bytes → 64 bytes partial | 否 |
| numpy+scipy / `process --denoise` | 1 | 52 bytes → 64 bytes partial | 否 |
| numpy+scipy / `batch ... denoise`（2件 parallel） | 1 | 両方とも 52 bytes → 64 bytes partial | 否 |
| bare / `process --denoise` | 1 | 52 bytes → 52 bytes unchanged | writer 非到達 |
| bare / `batch ... denoise` | 1 | 両方とも 52 bytes → 52 bytes unchanged | writer 非到達 |

bare では `Operation 'denoise' requires numpy` となり、writer に到達しないため出力は壊れなかった。壊れないのは atomic だからではなく、処理が始まらないからである。

結論として、P-06（書き込み途中失敗で既存の正常出力が部分データに化ける）は denoise の reachable output path で pristine に再現した。したがってレーンの実装条件が成立した。

## 3. 回帰テストの負の確認

`tests/test_denoise_atomic.py`（4件）を pristine archive にコピーして実行した。

| 構成 | pristine archive での結果 |
| --- | --- |
| bare | `4 skipped`（denoise 自体が numpy を要求するため） |
| numpy-only | `2 failed, 2 passed` |
| numpy+scipy | `2 failed, 2 passed` |

fail した2件は、partial-write 時に direct API / parallel batch API が既存出力を保持することを要求するテストで、pristine では実際に出力が `partial-denoised` に書き換えられていた。pass した2件は successful replacement と symlink refusal であり、無条件に赤い空テストではない。修正後は numpy-only / numpy+scipy で `4 passed`、bare で `4 skipped`。

## 4. 修正内容

`main.py` の denoise branch で、`save_audio` に final destination を直接渡すのをやめ、既存の `core.atomic_output_path` が返す同 directory の temporary path に書かせた。writer が正常に戻った後だけ、helper が `os.replace` で final destination に publish する。

差分は次の形だけである。

```python
processed = self.remove_noise(audio, sr)
with core.atomic_output_path(output_path) as staged_output_path:
    self.save_audio(processed, str(staged_output_path), sr)
```

`atomic_output_path` 自体、normalize / mono / trim、effects、convert、manifest、workflow、README、version、依存定義、CI 定義には触れていない。denoise DSP、出力名、dry-run、result shape、error classification も変えていない。staging は `save_audio` の外側にあるため、soundfile backend と stdlib fallback の両方を backend-specific code なしに覆う。

成功時の byte 互換も実測した。同じ入力に対する pristine と修正後の出力は両構成とも byte-for-byte identical だった。

| 構成 | output size / SHA-256（pristine = 修正後） |
| --- | --- |
| numpy-only | 4844 bytes / `48cb35f43022df6ab0db781233f3a768a5de131c5cdbbc386886a226e195285d` |
| numpy+scipy | 4844 bytes / `df608c61b7d21a33b794c27e7632c54f734955f7cd527261b8c0e17038436385` |

## 5. 修正後 probe

### 5.1 失敗注入

§2.1–§2.3 と同じ注入を修正後 tree に適用した。

| 構成 / 注入 | 修正後の結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| numpy-only / `save_audio` partial write 後失敗 | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy+scipy / 同じ | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy-only / stdlib writer 61 bytes 後失敗 | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy+scipy / 同じ | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy-only / fake soundfile + fallback failure | fallback writer の `OSError` | 52 bytes → 52 bytes unchanged |
| numpy+scipy / 同じ | fallback writer の `OSError` | 52 bytes → 52 bytes unchanged |

どの場合も output directory に残るのは `input_denoised.wav` だけで、temporary file は残らなかった。

### 5.2 CLI end-to-end

§2.4 と同じ `RLIMIT_FSIZE=64` probe を修正後 tree に適用した。

| 構成 / CLI | 修正後 return code | 修正後の既存出力 |
| --- | ---: | --- |
| numpy-only / `process --denoise` | 1 | 52 bytes → 52 bytes unchanged |
| numpy-only / `batch ... denoise`（2件 parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged |
| numpy+scipy / `process --denoise` | 1 | 52 bytes → 52 bytes unchanged |
| numpy+scipy / `batch ... denoise`（2件 parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged |
| bare / 両 CLI | 1 | 52 bytes unchanged（pristine と同じく writer 非到達） |

monkeypatch によらない real write failure でも、reachable numpy 構成では既存の正常出力が壊れないことを確認した。

## 6. テスト件数と全走

numpy-only は full venv に lane-local blocker `/tmp/ch-denoise-blockers/numpy_only` を重ね、scipy/librosa/soundfile を import 不可にした。full venv には librosa/soundfile/fastapi はもともと入っていないため、「numpy+scipy」構成としての結果である。

### collected 件数

| 構成 | 指示された基点 collected | 今回 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 728 | 732 | +4 |
| numpy-only | 818 | 822 | +4 |
| numpy+scipy | 895 | 899 | +4 |

追加した test 件数は4件で、どの構成でも collected は減っていない。bare では新規4件は denoise の dependency gate により skip されるが、test 自体は collect されている。

### pytest 全走

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 703 passed, 42 skipped, 5 warnings, 11 subtests passed in 501.78s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 790 passed, 38 skipped, 3 warnings, 11 subtests passed in 634.60s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 885 passed, 14 skipped, 1 warning, 11 subtests passed in 888.66s` | 既知の chmod/root 3件のみ |

失敗3件は `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`、`tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`、`tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`。chmod で権限を落としても root 実行のため書き込み/読み込みを拒否できない、レーン指示どおりの環境失敗である。pristine archive での targeted 確認結果は §6.1 に記す。

### 6.1 pristine との失敗集合比較

第62波 REPORT に記録された numpy+scipy 全走は `3 failed, 881 passed, 14 skipped, 1 warning, 11 subtests passed` で、失敗は同じ chmod/root 環境3件だけだった。その全走は第62波の docs handoff 前に行われたが、pytest が読む production/test tree は merge 後の pristine main `cd080a0` と同一である。実際、`cd080a0^{tree}` と docs handoff commit `d75b952^{tree}` はどちらも `8fd0c258fa81d83828e5d2db46add29e96df00bf` であり、第62波の production/test 差分はその tree に含まれている。今回の numpy+scipy 全走では passed が 881 から 885 に増えたが、差の4件は追加した `tests/test_denoise_atomic.py` であり、failed の集合と skipped 件数は変わっていない。bare では第62波から passed 703 が同じで skipped 38→42、numpy-only では passed 786→790 で、いずれも追加4件の dependency 到達性どおりである。

さらにこのレーンでも `git archive cd080a0` で再構成した `/tmp/ch-denoise-pristine-check` に対し、full venv で観測された3件だけを targeted に実行した。結果は exit 1 / `3 failed in 10.78s` で、失敗 ID は `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`、`tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`、`tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error` の3件だった。したがって今回の全走失敗集合は pristine の既知環境失敗集合と一致し、denoise 変更による新規失敗も既存失敗の隠蔽もない。

### その他のゲート

- `~/workspace/tmp-work/chameleon-venvs/full/bin/python -m compileall -q .`: exit 0
- `~/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0（full venv でも同じく exit 0）
- targeted RuntimeWarning gate: `pytest -q -W error::RuntimeWarning tests/test_denoise_atomic.py` は numpy+scipy で `4 passed`、exit 0
- `git diff --check`: exit 0

## 7. 選ばなかった案と理由

- **`save_audio` 全体を atomic 化しない**: それなら restore / effects / master / convert まで同時に変わる。それらは今回のレーン範囲外で、別レーンの種として残っている。denoise の call site だけを包むのが最小差分である。
- **denoise 専用の atomic 仕組みを作らない**: normalize / mono / trim と同じ same-directory staging + `os.replace` で必要十分であり、denoise だけ別方式にすると cleanup、symlink 拒否、suffix 保持、parallel 実行の検証面が増える。helper の変更は不要だった。
- **stdlib fallback だけ atomic にしない**: soundfile backend がある install では direct write が残り、依存構成によって安全性が変わる。`save_audio` の外側で包む方が backend 非依存である。
- **失敗分類や denoise DSP を変えない**: numpy-only で scipy がない場合に input をそのまま書く既存挙動、error kind、exit code の意味は今回の atomicity とは独立である。scope を広げず変更しなかった。
- **write 後 fsync は採らない**: 本レーンの欠陥は readers に partial file が見える atomicity であり、power-loss durability ではない。fsync は既存 helper の約束にもなく、性能と scope を変える。

## 8. 暗黙の不変条件

- `atomic_output_path` は同じ directory に temporary file を作るので、rename は同 filesystem 内で行われる。
- temporary file は destination suffix（通常 `.wav`）を保つ。soundfile backend が suffix から container format を推測しても壊れない。
- write が例外で中断した場合、temporary file は best-effort で unlink される。process 自体が kill された場合の orphan temp 掃除までは保証しないが、destination の atomic visibility は保たれる。
- atomicity は「旧 complete output か新 complete output のどちらかが見える」ことであって、power-loss 後の durability 保証ではない。
- symlink refusal は pre-staging check であり、check 後に symlink を置き換える攻撃者まで防ぐものではない。normalize/mono/trim と同じ脅威モデルである。
- parallel batch では複数 thread が同時に staging するが、temporary name は `tempfile.mkstemp` により一意である。今回の parallel probe で両 output が保持されることを確認した。
- atomic publication は新しい inode の rename なので、上書き対象の metadata を引き継がない。実測上、staged file は `mkstemp` / `open_secure` 由来の restrictive mode になる。hardlink alias も rename では切れる。これは既存 helper の契約で、denoise 固有の新方針ではない。
- bare install では denoise はこれまでどおり unsupported であり、出力を書かずに失敗する。この挙動は変えていない。

## 9. 自己レビュー

- production diff は denoise branch の `save_audio` 呼び出しを helper で包む2行だけで、`remove_noise`、writer backend、output naming、batch parallelization に手を入れていない。
- 失敗注入は destination に bytes を書いた後で発生させており、「open 前に失敗するだけ」の弱い probe ではない。
- CLI probe は monkeypatch ではなく `RLIMIT_FSIZE` による real write failure で、pristine では 64 bytes の partial output、修正後では既存出力保持を確認した。
- 成功出力の SHA-256 が pristine と両 numpy 構成で一致することを実測した。
- テストの assertion 削除、skip による既存失敗の隠蔽、mock による失敗隠蔽はしていない。追加した monkeypatch は失敗を注入するためだけに使っている。bare での4件 skip は denoise がそもそも numpy を要求する既存依存境界を表すもので、失敗を隠すための skip ではない。
- `tests/test_denoise_atomic.py` は pristine archive で numpy-only/full とも `2 failed, 2 passed` を確認し、負の確認を行った。

## 10. 未検証 / 残件

- real soundfile backend は本 venv に存在しないため、実 backend としては検証できなかった。fake branch による source-level probe と、staging が `save_audio` の外側にあることによる coverage を確認したにとどまる。
- librosa が必要な `audio_restoration.AdaptiveDenoiser` も本 venv では非到達だが、それは CLI `--denoise` の writer ではなく、ファイルを直接書かない。
- power-loss durability（fsync 粒度）は検証していない。今回保証するのは destination の atomic visibility だけである。
- full venv には numpy/scipy があるが librosa/soundfile/fastapi は入っていない。したがって numpy+scipy 構成の結果であり、audio/api extra を含む full install ではない。
- atomic rename による metadata 非保持（mode/hardlink alias）は normalize/mono/trim と共通の helper 契約として残る。この契約を変えるかは別レーンの判断。
- push 結果は §12 に記す。

## 11. ループへの還元

- 分類: P-06（出力 write 中断で既存の正常出力が partial output に化ける）。denoise では pristine で再現し、実装条件が成立した。
- 再発点検: `main.py` の numpy output branches では normalize / denoise が atomic 化済みで、mono / trim は stdlib core で atomic 化済み。`restore` / `effects` / `master` / `convert` には `save_audio(... final output ...)` への direct call が残っており、同じ順序（writer 列挙 → pristine probe → 再現時だけ helper 再利用）で個別レーンの種にできる。特に effects / convert は本レーン指示でも次以降の種として明示されていた。
- core batch には denoise がないため、denoise については core 側の再発点はない。今後 core に denoise を追加する場合は、最初から `atomic_output_path` を使うべきである。
- 観察メモ: `atomic_output_path` の temp prefix は経緯で `.chameleon-normalize-` のままだが、denoise も同じ helper を使う。動作上の問題ではないため今回は変えなかった。命名を変える場合は normalize/mono/trim/denoise の atomic regression を同時に確認する。

## 12. git / push

- 実装コミット: `a554ed42b194c49d80c1d33c1cae30e9ff9a2d77` (`fix(denoise): publish output files atomically`)。production/test/CHARTER を含む。
- この REPORT と完了済み checkpoint は、続く docs handoff コミットとして同じ local branch `lane/chameleon-denoise-atomic` に積む。
- `GIT_TERMINAL_PROMPT=0 git push origin lane/chameleon-denoise-atomic` は exit 128、`fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。HTTPS 認証がこのレーン環境にないため、push / 取り込み / PR 作成は本体側に残る。PR は作っていない。main へ直接 push もしていない。
