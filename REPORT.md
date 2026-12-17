# Chameleon normalize 出力原子的書き込みレポート

- レーン: `lane/chameleon-normalize-atomic`
- 基点: pristine main `89d13a9fc721253df83b68a1e9677cddf8b5eb1f`
- 実装コミット（検証対象の先端）: `7cdfe41c9b76f7bfe964976e7f564e288754583d`
- 実測日: 2026-12-18
- 実施範囲: normalize の出力書き込み2経路とその回帰テスト、`CHARTER.md` §9 の判断記録、このレポートとチェックポイントだけ。mono/trim/effects/convert/manifest/workflow など normalize 以外の writer には触れていない。

## 1. 直接書き込みの実測

pristine `89d13a9` では、normalize の出力は少なくとも次の2経路で出力先へ直接書かれていた。

1. dependency-free core: `WAVProcessor.normalize` → `_apply_gain_safe` が `open_secure(output_path, "wb")` で destination を開き、header を書いてから sample を streaming 変換していた。
2. numpy が使える `main.AudioProcessor._process_single_file` の normalize 分岐: `save_audio(processed, str(output_path), sr)` が destination を直接受け取っていた。

どちらも「先に destination を truncate し、後から内容を埋める」形なので、途中失敗では古い正常出力も新しい完整出力も残らない。

### pristine での再現

pristine tree を `git archive 89d13a9` から `/tmp/ch-atomic-pristine` に展開し、今回追加した `tests/test_normalize_atomic.py` だけをそこへコピーして実行した。

bare venv:

```text
1 failed, 2 passed, 1 skipped in 0.31s
FAILED tests/test_normalize_atomic.py::test_failed_core_normalize_preserves_existing_output
```

失敗した assertion は、事前に置いた完全な `out.wav` と中途失敗後の `out.wav` の不一致だった。pristine では `_encode_sample_value` に注入した例外が header 書き込み後に発生し、既存出力は既に新しい header 系 bytes で上書きされていた。

numpy-only blocker 構成:

```text
2 failed, 2 passed in 0.34s
FAILED tests/test_normalize_atomic.py::test_failed_core_normalize_preserves_existing_output
FAILED tests/test_normalize_atomic.py::test_failed_numpy_normalize_preserves_existing_output
```

numpy+scipy 構成:

```text
2 failed, 2 passed in 1.44s
FAILED tests/test_normalize_atomic.py::test_failed_core_normalize_preserves_existing_output
FAILED tests/test_normalize_atomic.py::test_failed_numpy_normalize_preserves_existing_output
```

numpy 側の pristine 失敗では、注入した `save_audio` が `b"partial-normalized"` を書いてから `OSError` を投げた結果、destination には既存 WAV ではなくその partial bytes が残った。symlink 拒否と成功時上書きの control は pristine でも pass し、追加テストが無条件に赤い空テストではないことを確認した。

## 2. 修正内容

### 共通 helper

`core.py` に `atomic_output_path(output_path)` を追加した。

- destination と同じ directory に `tempfile.mkstemp` で sibling temporary file を作る。同じ directory なので最後の `os.replace` は same-filesystem rename になる。
- writer が正常終了した後にだけ `os.replace(temp_name, destination)` で publish する。
- writer または publish が例外で終わった場合は temporary file を unlink する。
- temporary name は固定の短い prefix `.chameleon-normalize-` と random 部分を持ち、衝突を避ける。suffix は destination の suffix（通常 `.wav`）を保つ。soundfile が拡張子から container format を推測する経路を変えないためである。
- destination が既に symlink の場合は staging 前に拒否する。従来の direct writer は `open_secure` の `O_NOFOLLOW` で symlink を拒否していたので、atomic 化でその非race時の挙動を弱めない。

### core normalize

`_apply_gain_safe` は destination を直接開かず、`atomic_output_path(output_path)` が返す staged path を `open_secure(..., "wb")` で開く。sample 変換・header patch・pad byte の内容は変えていない。writer close 後にだけ destination が差し替わる。

この変更は次の入口をまとめてカバーする。`core.py` CLI、public `normalize()`、async wrapper、`BatchProcessor` の normalize はすべて `WAVProcessor.normalize` に集約されている。

### numpy normalize

`main.py` の numpy がある場合の normalize 分岐も、`save_audio` に destination を渡さず staged path を渡す。戻り値の `"output"` は従来どおり論理 destination `output_path` を返す。`normalize_audio` 自体、sample 値、CLI 引数、出力ファイル名、exit code の意味は変えていない。

numpy が無い場合の `main.py` normalize は従来どおり `_process_single_file_stdlib` 経由で core normalize に委譲されるため、core 側の修正でカバーされる。

## 3. 修正後の対象テスト

`tests/test_normalize_atomic.py` は次を固定する。

- core normalize が処理途中で失敗しても、既存の完全な出力 bytes が残り、staging file が残らない。
- 成功時は既存出力が新しい normalize 済み出力へ置き換わり、staging file が残らない。
- symlinked output を拒否し、symlink と link 先 victim の両方が残る。
- numpy normalize の save 途中失敗でも、既存の完全な出力 bytes が残り、staging file が残らない。

修正後の実行結果:

| 構成 | 実行結果 |
| --- | --- |
| bare | `3 passed, 1 skipped in 0.29s`（numpy 経路のみ skip） |
| numpy-only | `4 passed in 0.27s` |
| numpy+scipy | `4 passed in 0.84s` |

CLI smoke も実行した。

- bare venv `core.py normalize in.wav out.wav 0.95`: exit 0、`Normalized to 0.95 peak`、出力 `out.wav` 生成。
- numpy+scipy venv `main.py --no-parallel batch <dir> normalize --output-dir <out>`: exit 0、`Processed 1/1 files successfully`、`in_normalized.wav` 生成。

## 4. 3構成の全走

numpy-only は full venv に lane-local blocker `/tmp/ch-atomic-blockers/numpy_only` を重ね、scipy/librosa/soundfile/pyaudio を import 不可にした。この full venv には librosa/soundfile はもともと入っていないので、実効的には numpy を残して scipy を遮る構成である。

### collected 件数

| 構成 | 指示された基点 collected | 今回 collected | 差 |
| --- | ---: | ---: | ---: |
| bare | 662 | 666 | +4 |
| numpy-only | 752 | 756 | +4 |
| numpy+scipy | 829 | 833 | +4 |

追加した test function は4件で、件数はどの構成でも減っていない。bare では numpy 経路テストが実行時に skip されるが、collection 上は数えられる。

### pytest 全走

| 構成 | 実行結果 | 失敗集合 |
| --- | --- | --- |
| bare | `3 failed, 641 passed, 38 skipped, 5 warnings, 11 subtests passed in 295.04s` | 既知の chmod/root 3件のみ |
| numpy-only | `3 failed, 724 passed, 38 skipped, 3 warnings, 11 subtests passed in 315.22s` | 既知の chmod/root 3件のみ |
| numpy+scipy | `3 failed, 819 passed, 14 skipped, 1 warning, 11 subtests passed in 403.53s` | 既知の chmod/root 3件のみ |

3構成とも失敗集合は完全に同じだった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

いずれも chmod で read/write を禁止する前提のテストだが、この VM は root 実行で権限ビットを回避できるため失敗する。レーン指示にあった pristine 既知3件と一致し、今回の変更による追加失敗はない。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py`: `6 passed, 0 failed`、exit 0
- `git diff --check`: exit 0

今回は sample 値・DSP アルゴリズム・数値変換を変更していないため、`-W error::RuntimeWarning` の追加全走は行っていない。変更は出力ファイルの公開方法だけである。

## 5. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| direct write のまま、失敗後に destination を検査して修復する | 修復時点では古い出力は既に truncate されており、完整な old/new のどちらも再構成できない。P-06 の根本原因を残す。 |
| system temporary directory に書いてから rename/copy する | `/tmp` と出力先が別 filesystem だと rename できず、copy は再び非atomic になる。output directory 内 staging が必要。 |
| `output.wav.tmp` のような固定名を使う | 並行 normalize 同士が衝突し、symlink attack も予測可能になる。`mkstemp` の random 名が必要。 |
| suffix を付けず `.tmp` だけにする | soundfile は拡張子から WAV container を推測する。normalize の出力形式や backend 選択を変えないため、destination suffix を保つ。 |
| write 後に毎回 fsync して power-loss durability まで保証する | 今回の欠陥は reader に見える partial state であって、電源断後の耐久性保証ではない。fsync 律動は大きな性能影響と別設計になる。`CHARTER.md` に atomic visibility の範囲として記録した。 |
| mono/trim/denoise/effects/convert も同時に atomic 化する | 指示範囲は normalize のみ。同じ欠陥パターンの再発点検として記録はしたが、今回は触らない。 |

## 6. 暗黙の不変条件

このレーンで維持した前提は次のとおり。

- テストを弱めない。assertion 削除、skip 追加、失敗の mock 隠蔽をしない。
- 新規依存を追加しない。`atomic_output_path` は標準ライブラリだけで実装した。
- normalize の入力解釈、gain 計算、sample encoding、出力 WAV format、CLI 引数、出力名、exit code の意味を変えない。
- normalize 成功時には従来どおり既存 destination が新しい出力へ置き換わる。
- normalize 失敗時には destination が partial write にならず、既存 destination があればそれが残る。
- symlinked output に対して victim を書かず、非race時の拒否挙動を維持する。
- batch/async/CLI の戻り値が指す論理 output path は変えない。
- mono/trim/denoise/effects/convert/manifest/workflow など、normalize 以外の writer の挙動を変えない。
- README の製品約束、公開範囲、バージョン番号、`.github/workflows` に触れない。
- PR は作らない。main へ push しない。

## 7. 未検証・残っている観測

- この atomicity は destination の atomic visibility であり、power-loss durability ではない。write/publish 後の fsync はしていない。
- kill -9 や OS crash では finally cleanup が走らないため、`.chameleon-normalize-*.wav` という staging 残滓が残り得る。destination が partial になることはないが、staging file 自体の寿命管理はしていない。
- destination symlink の検査と rename の間には POSIX/標準ライブラリ上避けられない TOCTOU 窓がある。ただし rename は symlink 先へ書き込むのではなく symlink 自体を置き換えるので、victim file が partial write される従来型の被害にはならない。非race時の拒否はテストで固定した。
- atomic publish は directory write permission を必要とする。既存 file を開いて truncate する direct write とは必要権限が同じではあり得るが、atomic rename の必然的な前提である。
- full venv には numpy/scipy はあるが librosa/soundfile は入っていない。soundfile 固有の実写込み backend は未検証。ただし backend を monkeypatch した中途失敗テストは `save_audio` の呼び出し境界で固定しており、atomic wrapper は backend 非依存である。
- Windows/macOS 実機では実行していない。`os.replace` と `mkstemp` は標準ライブラリ範囲だが、検証はこの Linux VM のみ。
- chmod 前提3件について non-root 環境での再実行はしていない。pristine 既知集合との一致で切り分けた。
- `.github/workflows/ci-cd.yml` は repo の記録どおり stale/broken とみなし、触れていない。CI 実行もしていない。

## 8. 自己レビュー

- 変更対象は `core.py` の helper と normalize writer、`main.py` の numpy normalize 分岐、`tests/test_normalize_atomic.py`、`CHARTER.md` §9、lane artifacts だけである。`git diff --check` は exit 0。
- 実装を再読し、失敗時に staging file が残る経路は writer 例外・publish 例外とも `finally` で unlink されることを確認した。成功時にだけ `replaced=True` になる。
- staging file は output directory 内なので cross-device rename にはならない。suffix 維持以外の出力 format 変更はない。
- dependency-free core に import を足したのは標準ライブラリ `contextlib` のみである。
- 既存テストを書き換えず、失敗を skip/mock で隠していない。追加テストは pristine archive 上で実際に赤いことを3構成で確認した。
- 残る設計上の弱さは §7 の staging 残滓と symlink check/rename の TOCTOU 窓であり、どちらも destination partial write の再発ではない。範囲を広げずに今回の欠陥を閉じる判断として `CHARTER.md` に記録した。

## 9. ループへの還元

### 分類

P-06（部分書き込みが既存の良い状態を壊す）。原因は normalize が出力を「作成物」としてではなく、destination を直接 truncate する mutable target として扱っていたことにある。atomic publication を持たない writer では、処理失敗と出力破壊が分離できない。

### 再発点検

repo 内を `os.replace` / `mkstemp` / direct writer で点検した。personal config と manifest state には既存の temp+replace 作法がある一方、mono/trim/denoise/effects/convert など normalize 以外の audio writer には direct write が残っている。今回の指示範囲では触らなかったが、同じ P-06 型で再発点検すべき候補である。

### 次の種

1. mono/trim など core streaming writer の出力について、normalize と同じ atomic publication に揃えるかどうかを個別に実測する。特に mono は既存出力がある状態での中途失敗を再現し、影響を確認してから範囲を決める。
2. numpy backend の denoise/effects/convert writer についても同様に、失敗注入が destination partial write になるかを測る。
3. staging 残滓の扱い（起動時 cleanup、suffix policy、batch が staging file を拾う意味）を atomic write policy として分けて検討する。今回の destination atomicity と混ぜない。

## 10. git / push 状態

- 実装コミット: `7cdfe41c9b76f7bfe964976e7f564e288754583d`（`fix(normalize): publish output files atomically`）
- push 実行コマンド: `git push origin lane/chameleon-normalize-atomic`
- push 結果: 失敗（exit 128）。stderr は `fatal: could not read Username for 'https://github.com': terminal prompts disabled` だった。
- レーン指示どおり、HTTPS 認証失敗を記録して停止する。PR は作成していない。main へも push していない。branch 内容の取り込み/transport 対処は本体側へ委ねる。

`REPORT.md` 自身をコミットすると最終 branch tip はその handoff/docs commit へ進む。自分自身を含む commit の full hash をその file 内に固定することはできないため、ここでは検証対象となった実装コミットの full hash を記録している。
