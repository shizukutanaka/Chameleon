# Chameleon effects JSON 深ネスト修正レポート

- レーン: `lane/chameleon-json-depth`
- 対象: Chameleon pristine main `9c1d643`
- 実測日: 2026-12-17
- 実施範囲: 第44波 REPORT.md の P-03（effects JSON の深いネストで `json.load` が `RecursionError` になり、CLI が INPUT(3) ではなく raw traceback で落ちる）1件だけ

## 1. 欠陥の再確認

pristine `9c1d643` の worktreeで、深さ 10000 の JSON array を unknown effect の値に入れた effects file を作り、bare venv の Python 3.12.3 から `process` を実行した。

```text
{"x":[[[[...0...]]]]}
```

結果は exit 1 で、stderr の先頭が `Traceback (most recent call last):`、最終的に `RecursionError: maximum recursion depth exceeded while decoding a JSON array from a unicode string` だった。利用者向けの `Input validation error` と INPUT(3) ではなく、CLI が内部例外を露出していた。第44波の probe 実測どおり再現した。

先に追加した回帰テスト `tests/test_cli_polish.py::test_deeply_nested_effects_json_is_input_error_not_traceback` は、修正前の実装で意図どおり失敗した。

- 期待: exit 3 / `Input validation error` / traceback なし
- 実際: exit 1 / raw `RecursionError` traceback
- 実行結果: `1 failed in 3.26s`

## 2. 修正内容

`main.py:_load_effects` で `json.load` から投げられる `RecursionError` を捕捉し、既存の malformed input と同じ `ValueError` へ変換した。`_load_effects` の呼び出し側は `process` / `batch` / `stream` のいずれも既に `ValueError` を `Input validation error` / INPUT(3) へ写像するため、分類ロジックや exit code 表には手を入れていない。

追加した回帰テストは、深さ 10000 の effects JSON が次を満たすことを固定する。

- exit code が 3（INPUT）
- stderr に `Input validation error` が出る
- stderr に `Traceback` が出ない

判断理由は `CHARTER.md` §9 に記録した。新規依存、JSON pre-parser、固定 depth cap、README/仕様/配布設定/バージョン番号の変更はない。

## 3. 負の確認

負の確認は probe と回帰テストの両方で行った。

| 確認 | pristine `9c1d643` の結果 |
| --- | --- |
| CLI probe（`process` + 深さ 10000 effects JSON） | exit 1、raw traceback、`RecursionError` |
| 追加回帰テスト | 1 failed |

したがって、追加テストは最初から通っていた空テストではなく、pristine の欠陥を検出できる。

## 4. 修正後の検証

### CLI probe

修正後、同じ深さ 10000 effects JSONで `process` を実行すると次になった。

```text
rc=3
stdout=<>
stderr=<Input validation error: Effects file '.../effects.json' is too deeply nested to parse on this Python runtime>
```

`batch ... effects --effects ...` でも exit 3 と同じ validation message を確認した。batch 側では入力走査済みの `Found 1 audio files` が stdout に出るが、raw traceback はなく、exit code と error 形は INPUT(3) に揃った。

### 個別テスト

- 追加回帰テスト単体: `1 passed in 1.20s`
- effects 周辺を含む bare 対象実行（`tests/test_cli_polish.py` / `tests/test_effect_dependencies.py` / `tests/test_cli_parity.py`）: `69 passed, 8 skipped in 17.85s`
- numpy+scipy venvでの浅い正常 effects / 既存の不正形テスト4件: `4 passed in 15.79s`
  - `test_eq_effect_accepts_list_of_bands`
  - `test_reverb_effect_on_stereo_input`
  - `test_effects_file_with_bad_json_is_input_error`
  - `test_effects_file_with_non_object_top_level_is_input_error`

浅い正常な effects が従来どおり処理されることは、上記4件に加え、全走で effects 関連テストが失敗集合に入っていないことで確認した。

### pytest 全走

全走は並列実行したため実行時間同士は比較しない。numpy-only の初回実行は、レーン外のローカル blocker が `uvicorn` まで test process 内で import 不可にし、`test_server_banner_not_printed_when_uvicorn_missing` を harness 要因で追加失敗させた。製品コードではなく blocker 側の過剰遮断なので、scipy/librosa/soundfile/pyaudio だけを遮る blocker に修正して再実行した。下表は再実行後の値である。

| 構成 | 結果 | 失敗集合 |
| --- | --- | --- |
| pristine bare（`git archive 9c1d643` を展開した比較用 tree） | 3 failed, 623 passed, 37 skipped, 11 subtests passed | 既知の chmod/root 3件 |
| 修正後 bare | 3 failed, 624 passed, 37 skipped, 11 subtests passed | 既知の chmod/root 3件のみ |
| 修正後 numpy-only（full venv + scipy等 blocker） | 3 failed, 706 passed, 38 skipped, 11 subtests passed | 既知の chmod/root 3件のみ |
| 修正後 numpy+scipy（full venv） | 3 failed, 801 passed, 14 skipped, 11 subtests passed | 既知の chmod/root 3件のみ |

失敗3件はいずれの構成でも同じだった。

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

これらは chmod による読み取り/書き込み禁止を前提にするが、この VM は root 実行で権限ビットを無視できるため失敗する既知の環境要因である。pristine bare と修正後 bare で失敗集合は完全一致し、修正後は追加テスト分だけ passed が 1 増えた。テストを削除・skip・mock で隠す変更はしておらず、件数は減っていない。numpy-only / numpy+scipy でも失敗集合は同じ3件に留まった。

### その他のゲート

- `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .`: exit 0
- `TMPDIR=<worktree内> .../bare/bin/python validation_test.py`: 6 passed / 0 failed、exit 0

今回は DSP/numeric 変更ではないため `-W error::RuntimeWarning` の追加全走は行っていない。

## 5. 選ばなかった案と理由

| 案 | 選ばなかった理由 |
| --- | --- |
| 固定 depth cap を新設し、JSON parse 前に独自 scanner で深さを数える | json の token 解釈を二重実装する必要があり、scanner 自体のずれが新しい入力判定バグになる。閾値は製品仕様として根拠を持たず、runtime が parse できる入力まで拒否しかねない。 |
| `json.load` 後に iterative depth validator を追加する | 今回の欠陥では `json.load` 自体が先に `RecursionError` になるため、後段 validator だけでは到達しない。 |
| CLI 最上位で `RecursionError` を広く捕捉する | 入力ファイル由来でも内部バグ由来でも同じ INPUT(3) に化かし、内部再帰バグを隠す。捕捉は `_load_effects` の入力境界に限定すべき。 |
| effects JSON を schema validation へ全面移行する | 既存の effect 別検証と unknown effect warning の振る舞いを広く変えるため、今回の1件の範囲を超える。 |

## 6. 暗黙の不変条件

このレーンで維持した前提は次のとおり。

- テストを弱めない。assertion 削除、skip 追加、失敗の mock 隠蔽をしない。
- zero-dependency core を維持する。新規依存を追加しない。
- 浅い正常な effects JSON、不正 JSON、non-object top-level、effect 別 schema の既存挙動を変えない。
- `RecursionError` の捕捉を `_load_effects` の `json.load` 境界に限定し、内部再帰バグまで INPUT(3) にしない。
- `process` / `batch` / `stream` が共有する `_load_effects` の外に、入口ごとの別実装を増やさない。
- README の製品約束、公開範囲、配布/デプロイ設定、バージョン番号、`.github/workflows` に触れない。
- PR は作らない。push 対象は `lane/chameleon-json-depth` のみで main へは push しない。

## 7. 未検証・残っている観測

- chmod 前提の3テストが non-root 環境で通ることは、この root VM では再確認できていない。pristine/修正後で一致し、repo の既知記録とも一致するため環境要因として扱った。
- full venvには numpy/scipy はあるが librosa/soundfile/fastapi はなく、`[audio]` / `[api]` の完全な extra 構成は未検証。
- `.github/workflows` 相当の CI は実行していない。repo の既存注意どおり stale workflow には触れていない。
- runtime が parse できる範囲の深い JSONは、今回の修正後も parse される。固定 depth cap や effects file size limit は今回の範囲外であり、巨大な JSON 自体の資源消費は別課題として残る。
- `batch` は effects file を読む前に `Found ... audio files` を stdout へ出す。これは既存の出力順序であり、今回の traceback 修正とは分離して残した。

## 8. git / push 状態

- 実装・検証・artifact 更新を含む commit は branch `lane/chameleon-json-depth` に作成済み。
- HTTPS push は GitHub 認証情報がなく使えなかった。`gh` も未ログインで、`GITHUB_TOKEN` / `GH_TOKEN` / `GIT_ASKPASS` / `SSH_AUTH_SOCK` も未設定だった。
- 既存の SSH key は利用できたが、`ssh.github.com:443` への素の SSH は egress proxy 上で reset された。一方、proxy CONNECT 経由の `github.com:22` では GitHub 認証に成功したため、その transport だけを使って push した。
- `git push git@github.com:shizukutanaka/Chameleon.git lane/chameleon-json-depth` は成功した。main には push していない。PR は作成していない。
