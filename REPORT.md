# Chameleon mono 出力原子的書き込みレポート

- レーン: `lane/chameleon-mono-atomic`
- 基点: pristine main `fb4a9626d0d96783cb2a7779a65f52e9f08605a4`
- 実装コミット（検証対象の先端）: `1454f7356ae5db15d1a94ac7c5b2c4f96bc84af2`
- 実測日: 2026-12-18
- 実施範囲: mono の出力書き込みに関わる `core.py`、その回帰テスト `tests/test_mono_atomic.py`、`CHARTER.md` §9 の判断記録、このレポートとチェックポイントだけ。normalize、trim、denoise、effects、convert、manifest/workflow、README、version、依存定義、CI 定義には触れていない。

## 1. mono の書き込み経路と pristine 実測

### 経路の特定

mono の出力生成経路は2つあった。

1. stereo/multichannel の streaming downmix: `WAVProcessor.convert_to_mono` → `_convert_to_mono` が `open_secure(output_path, "wb")` で destination を直接開き、header を書いてから frame ごとに mono sample を書いていた。
2. input が既に mono の copy-through: `convert_to_mono` が `shutil.copyfile(input_path, output_path)` で destination を直接上書きしていた。

numpy 経路は存在しなかった。`main.py` の `_process_single_file` は numpy の有無にかかわらず `mono` を `_process_single_file_stdlib` に回し、そこから core の `to_mono` / `WAVProcessor.convert_to_mono` に集約されている。public `core.to_mono`、async wrapper、`BatchProcessor`、CLI のいずれも最終的にはこの2経路に到達する。したがって mono だけで揃えられる構造であり、trim 以降へ範囲を広げる必要はなかった。

### pristine での失敗注入

修正前の tree（mono は基点 `fb4a962` のまま）に対し、repo 外の一時 script から次を注入した。

- streaming downmix: `WAVProcessor._encode_sample_value` が最初の sample 変換で `RuntimeError("simulated mid-processing failure")` を投げる。
- already-mono copy: `shutil.copyfile` が destination に `b"partial-mono-copy"` を書いてから `OSError("simulated mid-copy failure")` を投げる。

どちらの case でも destination には事前に完整な 4,454 byte の WAV を置いた。実測結果は次のとおりだった。

| 経路 | 失敗後の destination | 既存出力の保全 | 残滓 |
| --- | --- | --- | --- |
| streaming downmix | 44 byte の header-only fragment | 壊れた（`preserved=False`） | staging file なし（direct write のため） |
| already-mono copy | 17 byte の `partial-mono-copy` | 壊れた（`preserved=False`） | staging file なし（direct write のため） |

つまり pristine では、mono の途中失敗が既存の良い出力を partial write に置き換える P-06 再発を両経路で再現できた。実装する条件が成立した。

## 2. 追加した回帰テストと負の確認

`tests/test_mono_atomic.py` は6ケースを固定する。

- streaming downmix が処理途中で失敗しても、既存の完全な出力 bytes が残り、staging file が残らない。
- already-mono copy が copy 途中で失敗しても、既存の完全な出力 bytes が残り、staging file が残らない。
- streaming downmix の成功時には既存出力が新しい mono 出力へ置き換わり、staging file が残らない。
- already-mono copy の成功時には既存出力が input と同じ bytes へ置き換わり、staging file が残らない。
- mono input / stereo input の両方で symlinked output を拒否し、symlink と victim の両方が残る。

未修正コードに対する bare venv での初回実行は `3 failed, 3 passed` だった。失敗は次の3件で、成功時置換の control は pass した。

- `test_failed_core_mono_downmix_preserves_existing_output`
- `test_failed_already_mono_copy_preserves_existing_output`
- `test_core_mono_refuses_symlinked_output[write_sine_wave]`

最初の2件は partial write そのものを示す。3件目は already-mono copy が従来 `shutil.copyfile` 経由で symlink 先を書いていたことを示す。streaming writer は従来 `open_secure` / `O_NOFOLLOW` で拒否していたため、stereo input case は pristine でも pass した。追加テストが無条件に赤い空テストではないことを確認している。

## 3. 修正内容

`core.py` だけを変更した。

- already-mono copy: `atomic_output_path(output_path)` が返す sibling staging path に `shutil.copyfile` し、copy 成功後にだけ `os.replace` で destination を公開する。
- streaming downmix: `_convert_to_mono` が destination を直接開かず、同じ staging path を `open_secure(..., "wb")` で開く。header patch、channel 数、sample averaging、encoding、pad byte の処理は変えていない。
- `atomic_output_path` 自体と normalize 側の呼び出しには手を入れていない。第55波の共通 helper をそのまま共有した。

失敗時は helper の `finally` が staging file を unlink する。成功時の論理 output path、出力ファイル名、WAV format、mono 化の sample 内容、CLI の終了コードの意味は変えていない。

symlinked destination は staging 前に拒否される。これは streaming writer が従来持っていた `O_NOFOLLOW` 拒否を弱めないためであり、already-mono copy 側も同じ output-safety contract に揃えた。symlink victim を経由した partial write を残さない意図的な強化であり、`CHARTER.md` §9 に記録した。

## 4. 修正後の実測

### 対象テスト

| 構成 | `tests/test_mono_atomic.py` |
| --- | --- |
| bare | `6 passed in 0.60s` |
| numpy-only | `6 passed in 0.28s` |
| numpy+scipy | `6 passed in 0.40s` |

関連する normalize/stdlib/chunk 回帰も bare で実行し、`39 passed, 4 skipped in 20.02s` だった。

対象:

```text
tests/test_mono_atomic.py
tests/test_normalize_atomic.py
tests/test_stdlib_operations.py
tests/test_wav_chunks.py
```

### CLI smoke

bare venv で stereo input に対して次を実行した。

```text
python main.py process <tmp>/in.wav --mono --output-dir <tmp>/out
```

結果は exit 0、出力 `in_mono.wav` 生成、表示は従来どおり `Processed ... -> .../in_mono.wav` だった。directory 内に staging file は残らなかった。

## 5. 3構成のテスト件数比較

pristine 側は `git archive fb4a962` を展開した tree で `--collect-only` を再実行した。numpy-only は full venv に `/tmp/ch-mono-blockers/numpy_only/sitecustomize.py` を重ね、scipy/librosa/soundfile/pyaudio を import 不可にした。この full venv には librosa/soundfile/fastapi はもともと入っていないので、実効的には numpy を残して scipy を遮る構成である。

| 構成 | pristine `fb4a962` collected | 修正後 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 666 | 672 | +6 |
| numpy-only | 756 | 762 | +6 |
| numpy+scipy | 833 | 839 | +6 |

追加した test case は6件で、件数はどの構成でも減っていない。

### pytest 全走

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 647 passed, 38 skipped, 5 warnings, 11 subtests passed in 548.72s (0:09:08)` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 730 passed, 38 skipped, 3 warnings, 11 subtests passed in 628.20s (0:10:28)` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 825 passed, 14 skipped, 1 warning, 11 subtests passed in 908.73s (0:15:08)` | 既知の chmod/root 3件のみ |

3構成とも失敗集合は完全に同じだった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

いずれも chmod で read/write を禁止する前提のテストだが、この VM は root 実行で権限ビットを回避できるため失敗する。レーン指示にあった pristine 既知3件と一致し、今回の変更による追加失敗はない。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- `git diff --check`: exit 0

今回は sample averaging、bit depth、quantization、その他の DSP 数値変換を変更していない。変更は出力ファイルの公開方法だけなので、`-W error::RuntimeWarning` の追加全走は行っていない。

## 6. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| direct write のまま、失敗後に destination を修復する | 修復時点では古い出力は既に truncate/copy 先頭で壊れており、完整な old/new のどちらも再構成できない。P-06 の根本原因を残す。 |
| input を全部 memory に読んでから destination へ書く | メモリ上限のない WAV で resource-exhaustion 境界を悪化させるうえ、最後の書き込みが direct write なら atomicity は解決しない。 |
| system temporary directory に書いてから rename/copy する | `/tmp` と出力先が別 filesystem だと rename できず、copy は再び非atomic になる。output directory 内 staging が必要。 |
| `output.wav.tmp` のような固定名を使う | 並行 mono 処理同士が衝突し、予測可能な staging path になる。`mkstemp` の random 名が必要。 |
| mono 専用の別 helper を作る | normalize と同じ欠陥・同じ publish 要件であり、レーン指示も共通 helper の使用を指定していた。複製すると今後の修正が divergence する。 |
| trim/denoise/effects/convert も同時に atomic 化する | 今回の指示範囲は mono のみ。同じ P-06 型の候補であることは再発点検として記録するが、範囲を広げない。 |
| write/publish 後に毎回 fsync する | 今回の欠陥は reader に見える partial state であり、power-loss durability 保証ではない。性能影響と設計が別になる。 |

## 7. 暗黙の不変条件

このレーンで維持した前提は次のとおり。

- テストを弱めない。assertion 削除、skip 追加、失敗の mock 隠蔽をしない。
- 新規依存を追加しない。変更は標準ライブラリの既存 helper の利用だけである。
- mono の入力解釈、channel averaging、sample encoding、出力 WAV format、CLI 引数、出力名、exit code の意味を変えない。
- mono 成功時には従来どおり既存 destination が新しい出力へ置き換わる。
- mono 失敗時には destination が partial write にならず、既存 destination があればそれが残る。
- symlinked output に対して victim を書かず、streaming writer 従来の拒否挙動を弱めない。
- batch/async/CLI/public API の戻り値が指す論理 output path は変えない。
- normalize、trim、denoise、effects、convert、manifest/workflow の挙動を変えない。
- README の製品約束、公開範囲、バージョン番号、依存定義、`.github/workflows` に触れない。
- PR は作らない。main へ push しない。

## 8. 未検証・残っている観測

- この atomicity は destination の atomic visibility であり、power-loss durability ではない。write/publish 後の fsync はしていない。
- kill -9 や OS crash では finally cleanup が走らないため、`.chameleon-normalize-*.wav` という staging 残滓が残り得る。destination が partial になることはないが、staging file 自体の寿命管理はしていない。helper は normalize 由来の prefix を共有している。
- atomic publish は directory entry の置換なので、destination へ硬リンクしていた別 path は direct write のように内容を共有しない。これは temp+replace 方式の必然的な境界である。
- staging file は mkstemp/open_secure 系の restrictive permission を持つ。既存 destination の permission を個別に保存・復元する仕組みはない。今回の要求で固定されたのは内容・形式・ファイル名・終了コードであり、metadata 互換性は別 policy の問題である。
- atomic publish は directory write permission を必要とする。既存 file を開いて truncate する direct write とは必要権限が同じではあり得るが、atomic rename の必然的な前提である。
- destination symlink の検査と rename の間には POSIX/標準ライブラリ上避けられない TOCTOU 窓がある。ただし rename は symlink 先へ書き込むのではなく symlink 自体を置き換えるので、victim file が partial write される従来型の被害にはならない。非race時の拒否はテストで固定した。
- full venv には numpy/scipy はあるが librosa/soundfile/fastapi は入っていない。mono は numpy backend を通らないため、この欠けは mono の検証範囲を変えない。
- Windows/macOS 実機では実行していない。`os.replace` と `mkstemp` は標準ライブラリ範囲だが、検証はこの Linux VM のみ。
- chmod 前提の既知失敗について non-root 環境での再実行はしていない。pristine 既知集合との一致で切り分けた。
- `.github/workflows/ci-cd.yml` は repo の記録どおり stale/broken とみなし、触れていない。CI 実行もしていない。

## 9. 自己レビュー

- 変更対象は `core.py` の mono writer 2箇所、`tests/test_mono_atomic.py`、`CHARTER.md` §9、lane artifacts だけである。`git diff --check` は exit 0。
- 実装を再読し、copy/write 例外時は staging file が unlink され、writer close 成功後にだけ `os.replace` へ進むことを確認した。
- staging file は output directory 内なので cross-device rename にはならない。
- mono は numpy の有無にかかわらず core に集約されることを `main.py` で確認した。別 backend に同じ欠陥を残していない。
- 既存テストを書き換えず、失敗を skip/mock で隠していない。追加テストは未修正コードで実際に赤いことを確認した。
- 残る設計上の弱さは staging 残滓、hardlink/permission metadata の置換 semantics、symlink check/rename の TOCTOU 窓であり、destination partial write の再発ではない。範囲を広げずに今回の欠陥を閉じる判断として `CHARTER.md` に記録した。

## 10. ループへの還元

### 分類

P-06（部分書き込みが既存の良い状態を壊す）。原因は mono が出力を「作成物」としてではなく、destination を直接 truncate/copy する mutable target として扱っていたことにある。atomic publication を持たない writer では、処理失敗と出力破壊が分離できない。normalize と同型であり、今回は mono の2経路で実測してから閉じた。

### 再発点検

第55波の再発点検どおり、trim/denoise/effects/convert など mono 以外の audio writer には direct write が残っている。今回は範囲外なので触っていない。mono については streaming downmix と already-mono copy の両方を点検し、numpy mono backend が存在しないことも確認した。

### 次の種

1. trim の core streaming writer について、mono と同じ失敗注入で既存出力が壊れるかを個別に実測し、再現した場合だけ atomic publication に揃える。
2. numpy backend の denoise/effects/convert writer について、失敗注入が destination partial write になるかを測る。
3. staging 残滓の命名と cleanup policy を検討する。現状の helper prefix は normalize 由来で、mono でも `.chameleon-normalize-*` になる。atomicity 自体とは分けて扱う。
4. atomic publish における permission/hardlink metadata の期待値を policy として決める。destination bytes の atomicity と混ぜない。

## 11. git / push 状態

- 実装コミット: `1454f7356ae5db15d1a94ac7c5b2c4f96bc84af2`（`fix(mono): publish output files atomically`）
- push 実行コマンド: `git push origin lane/chameleon-mono-atomic`
- push 結果: 失敗（exit 128）。stderr は `fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。レーン指示どおり、HTTPS 認証失敗を記録して停止する。PR は作成していない。main へも push していない。branch 内容の取り込み/transport 対処は本体側へ委ねる。

`REPORT.md` 自身をコミットすると最終 branch tip はその handoff/docs commit へ進む。自分自身を含む commit の full hash をその file 内に固定することはできないため、ここでは検証対象となった実装コミットの full hash を記録している。
