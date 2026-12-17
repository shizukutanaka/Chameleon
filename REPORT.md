# Chameleon RSI 初回実測レポート

- レーン: `lane/chameleon-rsi-measure`
- 対象: Chameleon pristine main `1bbe76c`
- 実測日: 2026-12-17
- 実施範囲: pristine 実測、`~/workspace/github-rsi/patterns.md` P-01〜P-13 の適用、実証済み欠陥のうち 1 件だけ修正

## 1. pristine 実測

### 実行環境と入口

- Python: 3.12.3。この VM の PATH には `python` がなく、system Python には pytest がなかったため、worktree 外に venv を作って実行した。
  - bare: `~/workspace/tmp-work/chameleon-venvs/bare/bin/python`（pytest 9.2.0 のみ）
  - numpy/scipy: `~/workspace/tmp-work/chameleon-venvs/full/bin/python`（pytest 9.2.0 / numpy 1.26.4 / scipy 1.11.4）
- numpy-only 構成は `tests/test_stdlib_operations.py` と同じ `sitecustomize` blocker を `.tmp/blockers/numpy_only` に置き、scipy 等を import 不可にして実行した。
- この VM の `/tmp` は 512MB tmpfs なので、`TMPDIR` と pytest の `--basetemp` は worktree 内 `.tmp` へ向けた。
- 実行コマンドの形:
  - bare: `python -m pytest -q --tb=short`
  - numpy-only: `PYTHONPATH=.tmp/blockers/numpy_only python -m pytest -q --tb=short`
  - numpy+scipy: `python -m pytest -q --tb=short`
- 入口は pytest で成立した。依存導入に 3 回失敗するような詰まりはなかった。

### pristine main `1bbe76c` の結果

| 構成 | collected（`--collect-only`） | passed | failed | skipped | 実行時間 | exit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| bare（stdlib のみ） | 646 | 622 | 3 | 37 | 254.70s | 1 |
| numpy-only | 736 | 704 | 3 | 38 | 272.66s | 1 |
| numpy+scipy | 813 | 799 | 3 | 14 | 349.66s | 1 |

いずれの構成でも同じ 3 件だけが失敗した。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

3 件とも chmod した読み取り/書き込み禁止を前提にするが、この VM の実行ユーザーは root であり、root はその権限ビットを無視して読み書きできる。Chameleon 自身の `CHARTER.md` §9 にも、chmod-555 系と chmod-000 系が POSIX 非 root 前提のテストである旨の記録がある。pristine と修正後で同一の 3 件に固定されていて製品欠陥としては増えていないため、今回は環境要因として扱った。

`python validation_test.py` は pristine で 6 passed / 0 failed、exit 0 だった。

## 2. patterns.md 適用結果

「当たった」は、probe または既存テストで裏が取れたものだけを示す。実装は最大 1 件の指示なので、当たったものの全ては直していない。

| pattern | 結果 | 実測・観察 |
| --- | --- | --- |
| P-01 読み込み経路が複数あり、片方だけ守りが直っている | **独立には当たらなかった** | 同一データに複数の読込入口があり片方だけ検証を通る、という構造は今回確認できなかった。`WorkflowBuilder.from_file` は `from_dict` へ集約されていた。effects/manifest/workflow の JSON で守りの差は見つかったが、それらは同一データの複数経路ではないため P-02/P-04 側に分類した。 |
| P-02 配列は検証するが要素は検証しない | **当たった（未修正、orphan module）** | `WorkflowBuilder.from_dict` は `tasks` の要素形を見ない。`tasks` 内に文字列を置く probe で `'str' object has no attribute 'get'` の raw `AttributeError` になった。空 dict を `tasks` に置くと task 0 件の workflow として受理されることも確認した。`batch_automation` は repo 自身が standalone/orphan と注記する module なので影響面は限定的。 |
| P-03 形の検証に深さ上限がない | **当たった（未修正）** | effects JSON の深い配列ネスト probe で、深さ 100/1000/2000 では形状検査の `ValueError` まで到達するが、深さ 10000/100000 では `json.load` 自体が `RecursionError` になった。CLI 実走でも exit 1、raw traceback 付きで `INPUT(3)` にならなかった。 |
| P-04 保存データの形を、読み込み入口で検証していない | **当たった（未修正）** | manifest top-level list、workflow top-level list、workflow task 非 object が、利用者向けの入力エラーではなく `AttributeError` になることを probe で確認した。P-02 の要素検査漏れと同じ根だが、永続化/設定データの入口で形を見ていない点が直接該当する。 |
| P-05 書き込み側の不変条件を、読み込み側が呼んでいない | **独立には当たらなかった** | `PersonalConfig` と library DB は atomic write と load 時の JSON/object 検査を持ち、backup manifest も atomic write だった。書込側だけにある正規化を読込側が素通しする独立例は、今回の probe では確認できなかった。形検査不足は P-04 側に分類した。 |
| P-06 バックアップは作るが、復元できることを確かめていない | **当たらなかった** | `PersonalWorkflow.backup_workflow` は copy 後に source ではなく destination を再検査し、破損 copy と intact copy の既存テストがあった。restore 用の公開機能自体は今回確認した範囲になく、未検証の復元実装を probe で壊せなかった。 |
| P-07 生成ファイルの権限・属性が、複製や移動で伝播しない | **観察あり・欠陥とは断定しなかった** | `PersonalConfig` 出力と state file は probe で 0644、state dir は 0755 だった。一方で manifest は 0600 に固定され、backup copy は `copy2` で元の mode を保持する。personal config に秘密値が入る仕様は見つからず、権限低下の実害は証明できなかった。 |
| P-08 境界チェックが Host だけで、Origin を見ていない | **当たらなかった** | API は `TrustedHostMiddleware` に加えて `CORSMiddleware` を使い、allowed origins も `urllib.parse` で scheme/host/path を検査していた。default は `https://localhost:3000` で wildcard ではなかった。 |
| P-09 手書きパーサーは実パーサーに負ける | **当たらなかった** | URL 分解の確認できた箇所は `urllib.parse.urlparse` だった。`@` や文字列 split で host を取る手書き分解は見つからなかった。 |
| P-10 特殊用途 IP 範囲の素通り | **対象外／当たらなかった** | SSRF guard や outbound URL fetch のような IP 拒否境界を今回のコード探索では見つけられなかった。TrustedHost/CORS は文字列 host/origin の allowlist であり、特殊用途 IP 判定の適用面ではなかった。 |
| P-11 ストレージ例外の無言化 | **対象外／当たらなかった** | browser storage はない。Python 側の主要な JSON load では `PersonalConfig` / library DB が `ValueError` に揃えていた。無言化の実証はなかった。 |
| P-12 看板と実態のずれ | **当たった（未修正・報告へ分離）** | `PRODUCT_ANALYSIS.md` 冒頭は 2026-11-03 時点で 615/729/836 passed、2026-11-24 partial re-run で 622/798 passed 等と記録する一方、§1 の「Real verification gate」には古い 324/365/454 tests が残っている。今回の実測も 622/704/799 passed であり、少なくとも 324/365/454 は現態と一致しない。文書の約束側なので今回の 1 件の実装対象から外した。 |
| P-13 壊れた1行・1値での全滅と無言の化け | **当たった（1件修正）** | stdlib fallback の normalize が入力全体を見ず、先頭 1,000,000 channel samples だけで peak/RMS と gain を決めていた。静かな開頭部の後に full-scale peak を置いた probe で、pristine は gain 0.95 ではなく 95.19755351681957 を掛け、開頭部をほぼ full scale まで増幅した。さらに `_apply_gain_safe` は 10,000,000 channel samples で `ValueError` を出し、partial output を残しうる構造だった。この 1 件を修正した。 |

## 3. 実装した 1 件

### 内容

`core.py` の stdlib fallback normalize から、入力長に依存する固定 sample cap を除去した。

- `_calculate_levels_safe`: 先頭 1,000,000 channel samples で走査を打ち切らず、WAV data chunk の末尾まで peak/RMS を計算する。
- `_apply_gain_safe`: 10,000,000 channel samples で中断せず、宣言どおり data chunk 全体へ gain を適用する。

メモリ上限を外したわけではない。両関数とも変更前から固定サイズ chunk で streaming しており、cap はメモリ使用量ではなく correctness を削っていた。ファイルサイズ上限は既存の `security_validator.validate_file_size` が担う。

`tests/test_long_file_normalization.py` に回帰テスト 1 件を追加した。44.1kHz stereo の 500,001 frame（= 1,000,002 channel samples）で、開頭部は小さい振幅、最終 frame だけ full-scale にした入力を使う。正しい normalize では gain は約 0.95 であり、開頭部が大きく増幅されず、最終 peak も full scale を超えない。

### 負の確認（修正前）

追加テストを pristine 実装へ当てると、意図どおり失敗した。

- `tests/test_long_file_normalization.py`: 1 failed in 10.70s
- pristine probe の実測値: `gain_applied = 95.19755351681957`（正しくは約 0.95）、`original_peak = 0.009979248046875`（後半の full-scale peak を見ていない）

この失敗は numpy/scipy ありの fast path ではなく、製品の看板である zero-dependency stdlib fallback で再現したものである。

### 修正後の個別確認

- `tests/test_long_file_normalization.py`: 1 passed in 2.95s
- CLI 実走でも `process --normalize` が exit 0 で、出力の先頭 sample は `(311, 311)`、最終 sample は `(31130, 31130)` だった（開頭部の静かな信号が full scale に化けず、後端 peak は 0.95 相当に抑えられる）。
- write 側 cap は、10,008,000 samples の mono WAV で pristine/fixed を実走比較した。pristine は 18.95s 後に `Too many samples processed` で失敗し、20,016,044 bytes の input に対し 19,988,524 bytes の partial output を残した。修正後は 30.09s で成功し、output size は input と同じ 20,016,044 bytes だった。この大入力 probe は 30 秒級なので通常 suite には入れていない。

## 4. 修正後の全走と検証ゲート

### pytest 全走

| 構成 | collected（`--collect-only`） | passed | failed | skipped | 実行時間 | exit |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| bare（stdlib のみ） | 647 | 623 | 3 | 37 | 361.10s | 1 |
| numpy-only | 737 | 705 | 3 | 38 | 386.57s | 1 |
| numpy+scipy | 814 | 800 | 3 | 14 | 510.68s | 1 |
| numpy+scipy, `-W error::RuntimeWarning` | 814 | 800 | 3 | 14 | 510.91s | 1 |

pristine との比較では、3 構成とも collected +1、passed +1、failed/skip は同じだった。追加した回帰テストが増えた分だけ増えており、テスト件数は減っていない。失敗 3 件は pristine と同一の root 環境要因で、修正による新規失敗ではない。

`-W error::RuntimeWarning` でも同じ 3 件だけであり、今回の DSP 変更で RuntimeWarning が error 化して増えた失敗はなかった。

### その他のゲート

- `python validation_test.py`: 6 passed / 0 failed、exit 0。
- `python -m compileall -q .`: exit 0。途中で一度 exit 1 になったのは、pytest の `--basetemp` を `.tmp` に置いたためテストが意図的に生成する broken plugin fixture（`def oops(:`）を compileall が拾ったからである。生成済み `.tmp/pytest-*` を除去したうえで、素のコマンド形で exit 0 を確認した。

## 5. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| effects JSON の深さ上限と CLI exit code 整備 | raw traceback は実害だが、サービス全体ではなく単一 CLI 入力の異常終了に留まる。長い WAV が静かに壊れる P-13 より直接性が低い。 |
| manifest / workflow JSON の形検査 | raw `AttributeError` は確認できたが、`batch_automation` は repo 自身が standalone/orphan と明示しており、主 CLI の処理経路ではない。manifest 側も被害は入力エラー表示の質が中心。 |
| personal config/state の権限固定 | mode は観察できたが、秘密値を含む仕様や権限低下の実害が証明できなかった。設計判断を要する。 |
| `PRODUCT_ANALYSIS.md` のテスト件数更新 | 実態とのずれは確認できたが、文書・看板側の修正であり、今回の「最も直接的な実害 1 件」としては採用しなかった。 |
| normalize 出力の atomic write 化 | `_apply_gain_safe` は直接 output を `O_TRUNC` で開くため、書込途中の障害や中断では partial output が残りうる。重要な残観測だが、cap による deterministic な全曲破壊と分離して直すと変更が 2 件になる。今回は cap 除去だけに限定した。 |

## 6. 暗黙の不変条件

この repo で今回壊してはいけない前提として、少なくとも次を維持した。

- テストを弱めない。assertion 削除、skip 追加、mock での失敗隠蔽をしない。
- zero-dependency core の約束を壊さない。新規依存は追加していない。
- numpy/scipy がある環境の fast path を stdlib fallback で置き換えない。今回触ったのは stdlib fallback の cap だけである。
- 入力と出力が同じファイルの場合に拒否する既存の in-place guard を変えない。
- WAV chunk layout の扱い（data offset、frame 単位、RIFF pad）を変えない。
- セキュリティ境界はファイルサイズ validator と path validator が担い、sample cap を security boundary として再利用しない。
- README の製品約束、公開範囲、配布/デプロイ設定、バージョン番号には触れない。
- `.github/workflows` は作成も変更もしない。
- PR は作らない。`lane/chameleon-rsi-measure` にだけ commit/push する。

## 7. 未検証・残っている観測

- root 環境で失敗する chmod 前提の 3 テストは、non-root 実行での再確認ができていない。`/home/hatch` 以下のディレクトリ権限と実行ユーザー構成のため、今回は pristine/修正後の一致と既存記録から環境要因と判断した。
- `.github/workflows/ci-cd.yml` は repo の記録どおり stale/broken とみなし、今回は触れていない。CI 実行もしていない。
- normalize 出力は依然として atomic ではない。disk full、SIGINT、プロセス kill 等で partial output が残る可能性は残る。
- write 側 cap の大入力 probe は suite 外の手動確認なので、将来 cap が別形で再導入された場合を常時検出する CI 上の高速な回帰テストはない。通常 suite に入れたのは 1,000,000 samples 境界の late-peak テストである。
- stdlib fallback は全 sample を Python loop で処理するため、cap 除去後は長尺ファイルで確実に遅い。これは correctness を優先した意図的なトレードオフであり、性能最適化は未実施。
- `[audio]` extra の librosa/soundfile を含む構成、PyAudio streaming、実 FastAPI server 起動、実 MIDI 機器連携は今回の 3 構成では未検証。
- `PRODUCT_ANALYSIS.md` の件数記述は未修正のまま残っている。レーン指示どおり REPORT 側へ分離した。

## 8. ループへの還元（RSI の型として効きそうな学び）

1. **「safety limit」が correctness limit になっていないかを P-13 の確認手順へ足す価値がある。** 今回の cap はメモリを守っていなかった。streaming 済みの処理で固定 sample 数を返す上限は、サイズ上限ではなく「測り忘れ」になる。probe は「cap の直後にだけ異常値を置く」形が効いた。
2. **numpy ありで通る処理でも stdlib fallback だけが壊れている。** Chameleon のような zero-dependency を売りにする製品では、fast path の成功を負の確認に使えない。初回実測は blocker 付き bare 構成を必須にして正解だった。
3. **件数主張は snapshot 内でも腐る。** `PRODUCT_ANALYSIS.md` は再測定主義を明記しているのに、同じファイル内で 615/729/836 と 324/365/454 が併存していた。RSI では doc 内の数値を「最新」と「過去記録」に分けて読み、両方が現在値を自称していないか確認する必要がある。
4. **root での chmod 失敗は pristine 一致だけでなく repo の過去記録とも突き合わせる。** 今回は CHARTER §9 に同型の POSIX 非 root 前提が既に記録されていたため、実欠陥と混ぜずに済んだ。
5. **入力検査の probe は top-level・要素・深さを分けて記録する。** Chameleon では浅い JSON は `ValueError` まで来るが、深い JSON は `json.load` 段階で先に死ぬ。これは「検証がある」と「深さ上限がある」を混ぜると見逃す。
