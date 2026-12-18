# Chameleon restore / master 出力原子性レポート

- レーン: `lane/chameleon-restoremaster-atomic`
- 基点: pristine main `b79efe9`（第65波 denoise atomic 取り込み後）
- 実装コミット（検証対象の先端）: `14a0334c49b7a0c5e4bca5c9e80a28b674399fa0`
- 実測日: 2026-12-18
- 実施範囲: restore / master の出力書き込み（`main.py`）、回帰テスト `tests/test_restore_master_atomic.py`、`CHARTER.md` §9 への判断記録追加、このレポートとチェックポイントだけ。effects / convert / normalize / mono / trim / denoise / manifest / workflow、README、version、依存定義、CI 定義には触れていない。

## 1. restore / master の出力経路の列挙

### 1.1 ファイルを書く production 経路

ソース上、restore と master がファイル出力へ到達する本番経路は、それぞれ `AudioProcessor._process_single_file` の1か所だけだった。`core.py` の `ALLOWED_BATCH_OPERATIONS` は `analyze|normalize|mono|trim` であり、restore/master は core batch にない。`api_server.py` の batch operation も `analyze|normalize` に制限されている。`batch_automation.py` は CLI/REST API に配線されていない orphan で、独自の restore/master writer も持たない。`audio_restoration.py` と `mastering_chain.py` の公開処理は ndarray を返す in-memory 処理で、ここではファイルを書かない。両 module の `__main__` demo もファイル出力しない。

| 経路 | 入口から writer への到達 | 出力名 / 指定 | writer 分岐 |
| --- | --- | --- | --- |
| Python API direct restore | `AudioProcessor._process_single_file(..., "restore")` → `repair_audio` → `save_audio` | 既定 `<stem>_restored.wav`。`output_path` / `output_dir` で変更可 | `save_audio` 内で conditional soundfile backend または stdlib fallback |
| main CLI `process --declip` / `--dehum` | CLI dispatcher が operation `restore` を立てる → `AudioProcessor.batch_process` → `_process_single_file` | 既定 `<stem>_restored.wav`、`--output-dir` で変更可。CLI に output-file 指定はない | 同上。入力1件なら sequential、複数なら ThreadPoolExecutor 経由だが writer は同じ |
| main CLI `batch <dir> restore` | batch dispatcher → file gather → `AudioProcessor.batch_process` → `_process_single_file` | `<stem>_restored.wav`、`--output-dir` または input 隣接 | 同上。複数入力では parallel adapter を通るが writer は同じ |
| Python API direct master | `AudioProcessor._process_single_file(..., "master")` → `MasteringChain.process` → `save_audio` | 既定 `<stem>_mastered.wav`。`output_path` / `output_dir` で変更可 | restore と同じ `save_audio` |
| main CLI `process --master ...` | CLI dispatcher が operation `master` を立てる → `AudioProcessor.batch_process` → `_process_single_file` | 既定 `<stem>_mastered.wav`、`--output-dir` で変更可 | 同上。複数入力では parallel adapter を通るが writer は同じ |

`batch` command の operation choices には master がないため、master の batch command 経路は存在しない。master の parallel 経路は複数ファイルを `process` に渡した場合である。personal aliases には restore/master 専用 alias はなく、`audio-batch` alias は `main.py batch <library>` への前置にすぎず独立した writer を持たない。したがって atomicity の意味では adapter ごとの writer 差はなく、restore/master それぞれ1つの logical production call site に収束する。分岐があるのは `save_audio` の内部 backend だけである。

### 1.2 依存構成ごとの到達性

| 構成 | restore writer への到達 | master writer への到達 | 本環境の writer backend |
| --- | --- | --- | --- |
| bare（stdlib only） | 到達しない。numpy 不在で `UnsupportedOperationError` | 到達しない。numpy 不在で `UnsupportedOperationError` | 非到達 |
| numpy-only（scipy/librosa/soundfile blocked） | 到達しない。`repair_audio` が writer 前に `Audio restoration requires SciPy` を出す | 到達する。mastering chain は scipy 不在でも degraded path で動く | この venv には soundfile がないため stdlib fallback `_save_wav_basic` |
| numpy+scipy（full venv） | 到達する | 到達する | この venv には soundfile/librosa がないため stdlib fallback。soundfile conditional branch は fake backend probe で別途確認 |

full venv は numpy/scipy を含むが librosa/soundfile/fastapi を含まない。したがって本レーンの「full」は numpy+scipy 構成であり、audio/api extra を全部入れた install ではない。

## 2. pristine での再現

pristine archive `/tmp/ch-restoremaster-pristine-check` を `git archive b79efe9` で作り、production/test tree は pristine のまま使った。負の確認のためだけに、後述の新規 test file を pristine archive の `tests/` へコピーした。既存出力は有効な 52-byte WAV（4 samples）として置いた。

### 2.1 `save_audio` 途中失敗の注入

方法: writer 呼び出しが disk failure 相当の例外を途中で受けた状況を再現するため、`processor.save_audio` を probe/test 用に差し替え、destination に `partial-restoremaster`（21 bytes）を書いてから `OSError("simulated mid-write failure")` を出した。direct は `_process_single_file`、parallel は `config.parallel=True` の `batch_process` に2入力を渡した。

| 構成 / operation / adapter | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| numpy+scipy / restore / direct | `OSError: simulated mid-write failure` | 52 bytes → 21 bytes partial | 否 |
| numpy+scipy / restore / parallel batch adapter | 両入力とも同じ `OSError` | 両方とも 52 bytes → 21 bytes partial | 否 |
| numpy+scipy / master / direct | `OSError: simulated mid-write failure` | 52 bytes → 21 bytes partial | 否 |
| numpy+scipy / master / parallel batch adapter | 両入力とも同じ `OSError` | 両方とも 52 bytes → 21 bytes partial | 否 |
| numpy-only / restore / direct・parallel | `Audio restoration requires SciPy` | 52 bytes → 52 bytes unchanged | writer 非到達 |
| numpy-only / master / direct | `OSError: simulated mid-write failure` | 52 bytes → 21 bytes partial | 否 |
| numpy-only / master / parallel batch adapter | 両入力とも同じ `OSError` | 両方とも 52 bytes → 21 bytes partial | 否 |
| bare / restore・master | numpy 不在の unsupported error | 52 bytes → 52 bytes unchanged | writer 非到達 |

numpy-only の restore と bare の両 operation が壊れなかったのは atomic だからではなく、writer に到達する前に依存関係で止まるからである。

### 2.2 stdlib fallback writer 内での失敗注入

方法: `main.open_secure` を probe wrapper に差し替え、累計61 bytes までは実際に書き、それ以降の write で `OSError("simulated mid-write failure")` を出した。61 bytes は RIFF header と一部 payload が残る torn write で、open 前失敗ではない。

| 構成 / operation | pristine での結果 | 既存出力の前 → 後 | 原子だったか |
| --- | --- | --- | --- |
| numpy+scipy / restore | `OSError: simulated mid-write failure` | 52 bytes → 61 bytes partial WAV | 否 |
| numpy+scipy / master | `OSError: simulated mid-write failure` | 52 bytes → 61 bytes partial WAV | 否 |
| numpy-only / restore | `RuntimeError: Audio restoration requires SciPy` | 52 bytes → 52 bytes unchanged | writer 非到達 |
| numpy-only / master | `OSError: simulated mid-write failure` | 52 bytes → 61 bytes partial WAV | 否 |

### 2.3 soundfile conditional branch の source-level probe

方法: 本 venv には real soundfile backend がないため、`main.HAS_SOUNDFILE=True` と fake `sf.write` を注入した。fake は destination に `partial-soundfile-write`（23 bytes）を書いてから失敗する。`save_audio` は soundfile 失敗後に stdlib fallback へ進むので、fallback が partial を上書きして成功する遮蔽を防ぐため、この probe では fallback を即座に失敗する stub にした。これは real libsndfile の測定ではなく、conditional soundfile branch が final path を direct に受けていたことの確認である。

| 構成 / operation | pristine での結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| numpy+scipy + fake soundfile / restore | fallback stub の `OSError` | 52 bytes → 23 bytes partial |
| numpy+scipy + fake soundfile / master | fallback stub の `OSError` | 52 bytes → 23 bytes partial |

### 2.4 real write failure（`RLIMIT_FSIZE`）による end-to-end probe

方法: CLI subprocess の `RLIMIT_FSIZE` を 64 bytes に設定し、writer が実際に `Errno 27 File too large` を受けるようにした。既存出力は52 bytes、新規出力は64 bytesを超える入力を使った。`process` の複数入力と `batch` の2入力は default `parallel=True` であり、parallel adapter を通る。

| 構成 / CLI 経路 | exit | 既存出力の前 → 後 | 原子だったか |
| --- | ---: | --- | --- |
| numpy+scipy / `process in.wav --declip` | 1 | 52 bytes → 64 bytes partial | 否 |
| numpy+scipy / `process a.wav b.wav --declip`（parallel） | 1 | 両方とも 52 bytes → 64 bytes partial | 否 |
| numpy+scipy / `process in.wav --master default` | 1 | 52 bytes → 64 bytes partial | 否 |
| numpy+scipy / `process a.wav b.wav --master default`（parallel） | 1 | 両方とも 52 bytes → 64 bytes partial | 否 |
| numpy+scipy / `batch <dir> restore`（2件 parallel） | 1 | 両方とも 52 bytes → 64 bytes partial | 否 |
| numpy-only / `process --declip`・`batch restore` | 1 | 52 bytes → 52 bytes unchanged | writer 非到達（scipy 不在） |
| numpy-only / `process in.wav --master default` | 1 | 52 bytes → 64 bytes partial | 否 |
| numpy-only / `process a.wav b.wav --master default`（parallel） | 1 | 両方とも 52 bytes → 64 bytes partial | 否 |
| bare / restore・master の各 CLI | 1 | 52 bytes → 52 bytes unchanged | writer 非到達（numpy 不在） |

結論として、P-06（書き込み途中失敗で既存の正常出力が部分データに化ける）は restore/master の reachable output path で pristine に再現した。したがってレーンの実装条件が成立した。

## 3. 回帰テストの負の確認

`tests/test_restore_master_atomic.py`（8件）を pristine archive にコピーして実行した。

| 構成 | pristine archive での結果 |
| --- | --- |
| bare | `8 skipped`（restore/master とも numpy を要求するため） |
| numpy-only | `2 failed, 2 passed, 4 skipped` |
| numpy+scipy | `4 failed, 4 passed` |

fail した件は、partial-write 時に direct API / parallel batch adapter が既存出力を保持することを要求するテストで、pristine では実際に出力が `partial-restoremaster` に書き換えられていた。pass した件は successful replacement と symlink refusal であり、無条件に赤い空テストではない。numpy-only で fail した2件は master の direct/parallel で、restore 4件は scipy 不在により dependency boundary どおり skip だった。修正後は numpy+scipy で `8 passed`、numpy-only で `4 passed, 4 skipped`、bare で `8 skipped`。

## 4. 修正内容

`main.py` の restore branch と master branch で、`save_audio` に final destination を直接渡すのをやめ、既存の `core.atomic_output_path` が返す同 directory の temporary path に書かせた。writer が正常に戻った後だけ、helper が `os.replace` で final destination に publish する。

差分は次の形だけである。

```python
processed = self.repair_audio(audio, sr, repairs)
with core.atomic_output_path(output_path) as staged_output_path:
    self.save_audio(processed, str(staged_output_path), sr)
```

```python
processed, info = chain.process(audio)
with core.atomic_output_path(output_path) as staged_output_path:
    self.save_audio(processed, str(staged_output_path), sr)
```

`atomic_output_path` 自体、normalize / mono / trim / denoise、effects、convert、manifest、workflow、README、version、依存定義、CI 定義には触れていない。restore/master の DSP、出力名、dry-run、result shape、error classification も変えていない。staging は `save_audio` の外側にあるため、soundfile backend と stdlib fallback の両方を backend-specific code なしに覆う。

成功時の出力が変わっていないことも実測した。master は `mastering_chain` の既存 dither が legacy global RNG を使うため、比較時だけ両 tree で `np.random.seed(0)` を与えた。同じ入力に対する pristine と修正後の出力は、seeded 条件で byte-for-byte identical だった。

| 構成 / operation | output size / SHA-256（pristine = 修正後） |
| --- | --- |
| numpy+scipy / restore | 17684 bytes / `8e7f27bed06b17523dd89a83c59fa7de7ccff08d8930a4c06c6d209623e73482` |
| numpy+scipy / master | 35324 bytes / `1e1121334cd76d565564ad689e530172e10918094edb49e9a782119934548779` |
| numpy-only / master | 35324 bytes / `46fce0bf83d225b30c7aff7b5db92e2552ae08cc94d535d622f5c8cfaf1e5df6` |

numpy-only / restore は writer 以前に scipy を要求するため成功出力比較の対象外である。full と numpy-only で master hash が異なるのは atomicity ではなく、scipy 有無による既存 mastering path の差である。

## 5. 修正後 probe

### 5.1 失敗注入

§2.1–§2.3 と同じ注入を修正後 tree に適用した。

| 構成 / 注入 | 修正後の結果 | 既存出力の前 → 後 |
| --- | --- | --- |
| numpy+scipy / `save_audio` partial write 後失敗、restore/master direct・parallel | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged（parallel は両 output） |
| numpy-only / 同じ、master direct・parallel | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged（parallel は両 output） |
| numpy+scipy / stdlib writer 61 bytes 後失敗、restore/master | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy-only / stdlib writer 61 bytes 後失敗、master | `OSError: simulated mid-write failure` | 52 bytes → 52 bytes unchanged |
| numpy+scipy + fake soundfile / restore/master | fallback stub の `OSError` | 52 bytes → 52 bytes unchanged |

いずれの probe でも output directory に `.chameleon-*` temporary file は残らなかった。

### 5.2 real write failure（`RLIMIT_FSIZE`）

§2.4 と同じ CLI probe を修正後 tree に適用した。

| 構成 / CLI 経路 | exit | 既存出力の前 → 後 | temp file |
| --- | ---: | --- | --- |
| numpy+scipy / `process in.wav --declip` | 1 | 52 bytes → 52 bytes unchanged | なし |
| numpy+scipy / `process a.wav b.wav --declip`（parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged | なし |
| numpy+scipy / `process in.wav --master default` | 1 | 52 bytes → 52 bytes unchanged | なし |
| numpy+scipy / `process a.wav b.wav --master default`（parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged | なし |
| numpy+scipy / `batch <dir> restore`（2件 parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged | なし |
| numpy-only / `process --declip`・`batch restore` | 1 | 52 bytes → 52 bytes unchanged | なし（writer 非到達） |
| numpy-only / `process in.wav --master default` | 1 | 52 bytes → 52 bytes unchanged | なし |
| numpy-only / `process a.wav b.wav --master default`（parallel） | 1 | 両方とも 52 bytes → 52 bytes unchanged | なし |
| bare / restore・master の各 CLI | 1 | 52 bytes → 52 bytes unchanged | なし（writer 非到達） |

これにより、欠陥が再現した全 reachable 経路について、書き込み途中失敗で既存の正常出力が壊れないことが probe で示された。

## 6. 3構成テストと verification gate

### 6.1 collected test count の前後

pristine archive で `pytest --collect-only` を再実行し、基点は bare 732 / numpy-only 822 / numpy+scipy 899 件であることを確認した（レーン指示の値と一致）。今回の8件追加後の collected 件数は次のとおりで、3構成とも減っていない。

| 構成 | 基点 collected | 修正後 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 732 | 740 | +8 |
| numpy-only | 822 | 830 | +8 |
| numpy+scipy | 899 | 907 | +8 |

### 6.2 pytest 全走

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 703 passed, 50 skipped, 5 warnings, 11 subtests passed in 1030.40s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 794 passed, 42 skipped, 3 warnings, 11 subtests passed in 1172.07s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 893 passed, 14 skipped, 1 warning, 11 subtests passed in 1371.53s` | 既知の chmod/root 3件のみ |

3構成とも失敗 ID は `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`、`tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`、`tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error` だった。passed/skip は第65波報告から、追加した8件の dependency 到達性どおりに動いている（bare では8件とも skip、numpy-only では master 4件が pass・restore 4件が skip、numpy+scipy では8件とも pass）。

### 6.3 pristine の既知失敗集合との比較

pristine archive `/tmp/ch-restoremaster-pristine-check` で、既知の環境失敗3件だけを targeted に実行した。3構成とも exit 1 で、失敗 ID は同じ3件だけだった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

これらは chmod で権限を落としても root 実行のため書き込み/読み込みを拒否できない、レーン指示どおりの環境失敗である。今回の3構成全走の失敗集合はいずれもこの3件だけであり、pristine の既知環境失敗集合と一致した。restore/master 変更による新規失敗も既存失敗の隠蔽もない。

### 6.4 その他のゲート

- `~/workspace/tmp-work/chameleon-venvs/full/bin/python -m compileall -q .`: exit 0
- `~/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- `~/workspace/tmp-work/chameleon-venvs/full/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- targeted RuntimeWarning gate: `pytest -q -W error::RuntimeWarning tests/test_restore_master_atomic.py` は numpy+scipy で `8 passed`、exit 0
- 既存 atomic regression の確認: `tests/test_normalize_atomic.py` / `test_mono_atomic.py` / `test_trim_atomic.py` / `test_denoise_atomic.py` / `test_restore_master_atomic.py` を一緒に実行し、numpy+scipy で `26 passed`、numpy-only で `22 passed, 4 skipped`、いずれも exit 0。helper を変えていないことの確認として使った
- `git diff --check`: exit 0（最終 docs working tree で再実行）

## 7. 選ばなかった案と理由

- **`save_audio` 全体を atomic 化しない**: それなら effects / convert まで同時に変わる。それらは今回のレーン範囲外で、別レーンの種として残っている。restore/master の call site だけを包むのが最小差分である。
- **restore/master 専用の atomic 仕組みを作らない**: normalize / mono / trim / denoise と同じ same-directory staging + `os.replace` で必要十分であり、operation ごとに別方式にすると cleanup、symlink 拒否、suffix 保持、parallel 実行の検証面が増える。helper の変更は不要だった。
- **stdlib fallback だけ atomic にしない**: soundfile backend がある install では direct write が残り、依存構成によって安全性が変わる。`save_audio` の外側で包む方が backend 非依存である。
- **失敗分類や restore/master DSP を変えない**: numpy-only の restore が scipy を要求する境界、master の scipy 有無による品質差、error kind、exit code の意味は今回の atomicity とは独立である。scope を広げず変更しなかった。
- **write 後 fsync は採らない**: 本レーンの欠陥は readers に partial file が見える atomicity であり、power-loss durability ではない。fsync は既存 helper の約束にもなく、性能と scope を変える。
- **batch master を新設しない**: master の parallel 経路は複数入力 `process` に already 存在する。`batch` choices に master を足すのは機能追加であり、atomicity 修正の scope ではない。

## 8. 暗黙の不変条件

- `atomic_output_path` は同じ directory に temporary file を作るので、rename は同 filesystem 内で行われる。
- temporary file は destination suffix（通常 `.wav`）を保つ。soundfile backend が suffix から container format を推測しても壊れない。
- write が例外で中断した場合、temporary file は best-effort で unlink される。process 自体が kill された場合の orphan temp 掃除までは保証しないが、destination の atomic visibility は保たれる。
- atomicity は「旧 complete output か新 complete output のどちらかが見える」ことであって、power-loss 後の durability 保証ではない。
- symlink refusal は pre-staging check であり、check 後に symlink を置き換える攻撃者まで防ぐものではない。normalize/mono/trim/denoise と同じ脅威モデルである。
- parallel adapter では複数 thread が同時に staging するが、temporary name は `tempfile.mkstemp` により一意である。今回の parallel probe で両 output が保持されることを確認した。
- atomic publication は新しい inode の rename なので、上書き対象の metadata を引き継がない。実測上、staged file は `mkstemp` / `open_secure` 由来の restrictive mode になる。hardlink alias も rename では切れる。これは既存 helper の契約で、restore/master 固有の新方針ではない。
- bare install では restore/master はこれまでどおり unsupported であり、出力を書かずに失敗する。numpy-only の restore も scipy 不在で writer 前に失敗する。この挙動は変えていない。
- master の unseeded output bytes は既存 dither により run ごとに変わり得る。これは今回導入した差ではなく、成功出力比較では seeded RNG を使った。

## 9. 自己レビュー

- production diff は restore/master branch の `save_audio` 呼び出しを helper で包む4行だけで、`repair_audio`、`MasteringChain`、writer backend、output naming、batch parallelization に手を入れていない。
- 失敗注入は destination に bytes を書いた後で発生させており、「open 前に失敗するだけ」の弱い probe ではない。stdlib writer 内注入では header と一部 payload が残る61 bytes、fake soundfile probe では23 bytesを実際に書いた。
- CLI probe は monkeypatch ではなく `RLIMIT_FSIZE` による real write failure で、pristine では64 bytesの partial output、修正後では既存出力保持を確認した。
- 成功出力は seeded 条件で restore/master とも pristine と byte-for-byte identical だった。test の successful replacement case も通る。
- テストの assertion 削除、skip による既存失敗の隠蔽、mock による失敗隠蔽はしていない。追加した monkeypatch は失敗を注入するためだけに使っている。bare/numpy-only での skip は restore/master が要求する既存依存境界を表すもので、失敗を隠すための skip ではない。
- `tests/test_restore_master_atomic.py` は pristine archive で numpy+scipy `4 failed, 4 passed`、numpy-only `2 failed, 2 passed, 4 skipped`、bare `8 skipped` を確認し、負の確認を行った。

## 10. 未検証 / 残件

- real soundfile backend は本 venv に存在しないため、実 backend としては検証できなかった。fake branch による source-level probe と、staging が `save_audio` の外側にあることによる coverage を確認したにとどまる。
- librosa は restore/master のこの writer 経路では使われないが、本 venv には入っていない。full venv の結果は numpy+scipy 構成であり、audio/api extra 完全 install ではない。
- power-loss durability（fsync 粒度）は検証していない。今回保証するのは destination の atomic visibility だけである。
- atomic rename による metadata 非保持（mode/hardlink alias）は normalize/mono/trim/denoise と共通の helper 契約として残る。この契約を変えるかは別レーンの判断。
- effects / convert の direct `save_audio` は本レーンの対象外であり、未修正のまま残る。
- push 結果は §12 に記す。

## 11. ループへの還元

- 分類: P-06（出力 write 中断で既存の正常出力が partial output に化ける）。restore/master では pristine で再現し、実装条件が成立した。
- 再発点検: `main.py` の numpy output branches では normalize / denoise / restore / master が atomic 化済みで、mono / trim は stdlib core で atomic 化済み。`effects` / `convert` には `save_audio(... final output ...)` への direct call が残っており、同じ順序（writer 列挙 → pristine probe → 再現時だけ helper 再利用）で個別レーンの種にできる。effects は第66波、convert は第69波の対象として既に系譜がある。
- core batch には restore/master がないため、core 側の再発点はない。今後 core にこれらを追加する場合は、最初から `atomic_output_path` を使うべきである。
- 観察メモ: `atomic_output_path` の temp prefix は経緯で `.chameleon-normalize-` のままだが、restore/master も同じ helper を使う。動作上の問題ではないため今回は変えなかった。命名を変える場合は normalize/mono/trim/denoise/restore/master の atomic regression を同時に確認する。
- 次の種: effects / convert の残存 direct write の実測。もし両方とも既に別レーンで取り込まれた後なら、残る direct writer を `save_audio` 呼び出し単位で再grepし、API/server/batch_automation など非配線 module を含めて再列挙する。

## 12. git / push

- 実装コミット: `14a0334c49b7a0c5e4bca5c9e80a28b674399fa0` (`fix(restore/master): publish output files atomically`)。production/test/CHARTER を含む。
- この REPORT と完了済み checkpoint は、続く docs handoff コミットとして同じ local branch `lane/chameleon-restoremaster-atomic` に積む。
- `GIT_TERMINAL_PROMPT=0 git push origin lane/chameleon-restoremaster-atomic` は implementation commit 後に exit 128、`fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。HTTPS 認証がこのレーン環境にないため、push / 取り込み / PR 作成は本体側に残る。PR は作っていない。main へ直接 push もしていない。
