# Chameleon PRODUCT_ANALYSIS.md 数値陳腐化レポート（第74波）

- レーン: `lane/chameleon-analysis-counts`
- 基点: main `2ed5966`（`Merge lane/chameleon-effects-atomic: route effects output writes through atomic_output_path`）
- 実測日: 2026-12-18
- 実測 Python: 3.12.3（bare/full 両 venv とも）
- 触れた範囲: `PRODUCT_ANALYSIS.md`、`REPORT.md`、`LANE-CHECKPOINT.md` だけ。production code、test、README、CHARTER、version、依存定義、CI 定義には触れていない。

## 1. 結論

失敗条件（数値的主張が存在しない／全て一致）は成立しなかった。実測可能な現行値のうち、少なくとも次は食い違っていた。

1. pytest の現行件数: 文書は 615/729/836 passed 等を現行値のようにヘッダへ出していたが、現行 main の root collection は bare 800 / numpy-only 890 / numpy+scipy 967。
2. `personal_config.py` のテスト数: 文書 23、現行 collection は 39。
3. reachability 行数: 2026-08-25 値のままだった。現行は CLI 11,480 / API-only 1,577 / orphan 2,321 non-blank lines（総計 15,378）。
4. true-peak cost と loudness prefix: `~0.4 s per 65k` は現行環境・現行実装に対して古く、さらに `analyze --loudness` の prefix cap は 65k ではなく 720,000 samples/channel。
5. §4 の恒久化コマンド comment が `324 / 365 / 454` を指したままだった。
6. true-peak backlog 行が §2 の旧 `~0.4 s per 65k` を参照したままだった。

これらを実測値へ直し、近くに 2026-12-18 の実測日と方法を残した。日付つきの historical measurement（例: 2026-08-08 の修復前後値）は現行値へ置き換えず、歴史として据え置いた。

## 2. 実測環境と test count の定義

### 2.1 venv

- bare: `/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python`
  - numpy/scipy/librosa/soundfile/fastapi/pyloudnorm なし、pytest あり
- full: `/home/hatch/workspace/tmp-work/chameleon-venvs/full/bin/python`
  - numpy 1.26.4 / scipy 1.11.4 あり、pytest あり
  - librosa/soundfile/fastapi/uvicorn/pydantic/pyloudnorm なし
- numpy-only: full venv に、`scipy`/`librosa`/`soundfile` だけを `ModuleNotFoundError` にする `sitecustomize.py` を `PYTHONPATH` で前置

最初の numpy-only 走では blocker に fastapi/uvicorn/pydantic まで入れてしまい、`test_server_banner_not_printed_when_uvicorn_missing` が blocker 自身の `find_spec` 挙動で fail した。これは測定器の欠陥なので採用せず、文書が指定する構成どおり scipy/librosa/soundfile だけを block して全走し直した。正しい方の結果だけを以下に使う。

### 2.2 root collection

実行コマンド:

```bash
# bare
/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python \
  -m pytest --collect-only -q -p no:cacheprovider

# numpy-only（正しい blocker を PYTHONPATH に置く）
PYTHONPATH=/tmp/ch-counts-numpy-only-correct \
/home/hatch/workspace/tmp-work/chameleon-venvs/full/bin/python \
  -m pytest --collect-only -q -p no:cacheprovider

# numpy+scipy
/home/hatch/workspace/tmp-work/chameleon-venvs/full/bin/python \
  -m pytest --collect-only -q -p no:cacheprovider
```

結果:

| 構成 | collected |
| --- | ---: |
| bare | 800 |
| numpy-only | 890 |
| numpy+scipy | 967 |

numpy-only blocker:

```python
import sys
from importlib.abc import MetaPathFinder
class _Absent(MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split('.')[0] in ('scipy','librosa','soundfile'):
            raise ModuleNotFoundError(f'No module named {name!r}', name=name)
        return None
sys.meta_path.insert(0, _Absent())
```

### 2.3 pytest 全走

実行コマンドは collection と同じだが `--collect-only` を外したもの:

```bash
python -m pytest -q -p no:cacheprovider
```

結果は pytest の出力どおり:

| 構成 | pytest summary | fail した test |
| --- | --- | --- |
| bare | `3 failed, 754 passed, 59 skipped, 5 warnings, 11 subtests passed in 339.23s` | 下記3件 |
| numpy-only | `3 failed, 854 passed, 42 skipped, 3 warnings, 11 subtests passed in 236.70s` | 下記3件 |
| numpy+scipy | `3 failed, 953 passed, 14 skipped, 1 warning, 11 subtests passed in 440.46s` | 下記3件 |

3件とも全構成で同じ:

- `tests/test_exit_codes.py::test_output_dir_that_is_unwritable_exits_input`
- `tests/test_midi.py::test_midi_output_into_unwritable_dir_exits_input`
- `tests/test_personal_config.py::test_an_unreadable_config_file_is_a_clear_error`

この audit VM は root 実行なので、chmod で落とした read/write bit を root が無視する。旧文書が言う 3 permission failures は現行でも再現した。一方、旧文書の「numpy+scipy で `test_personal_config` alias test がもう1件 fail する」は現行では再現しなかった（full の fail は上記3件だけ）。

ドキュメント編集後の最終確認として、同じ3構成を `TMPDIR=/home/hatch/workspace/tmp-work/chameleon-count-scratch/tmp` で全走し直した。summary は時間だけ変わり、件数と fail 集合は完全に同じだった: bare `3 failed, 754 passed, 59 skipped, 5 warnings, 11 subtests passed in 246.79s`、numpy-only `3 failed, 854 passed, 42 skipped, 3 warnings, 11 subtests passed in 265.71s`、numpy+scipy `3 failed, 953 passed, 14 skipped, 1 warning, 11 subtests passed in 341.46s`。

なお pytest 9 の summary の passed+failed+skipped は collection 数とそのまま一致しない。本レーンは件数の基調を指示どおり root collection（800/890/967）に置き、全走 summary は pytest の生の報告値として併記した。summary 側を手計算で正規化して別の「総数」を作らなかった。

## 3. 主張の全件一覧と判定

「一致」は現行 main で同じ値を実測したもの、「修正」は文書を実測値へ変えたもの、「歴史」は日付と条件が固定された過去の記録なので現行値へ直さないもの、「定義不明」は現行実測方法を一意に決められないもの、「範囲外」は数値だけ直すと文章の前提ごと誤るため本レーンの正の範囲では直せないもの。

列挙の境界: 日付、節番号、P1-P4 の priority label、`file:line` citation、BS.1770-4 / Tech 3341 / Tech 3342 のような規格識別子は、それ自体が測定値ではない限り数値的主張に数えていない。反対に、件数・行数・比率・dB/LU/秒・倍数・bit depth・exit code・test count は数値的主張として扱った。1回の修復実験に属する before/after 値は、実験ごとに1行へまとめた。

| 箇所 / 文書の主張 | 実測・確認 | 判定 | 実測コマンド / 方法 |
| --- | --- | --- | --- |
| header: Version 1.1.0 | `chameleon 1.1.0` | 一致、注記追加 | `bare/bin/python main.py --version` |
| header: 615/729/836 passed、35/35/5 skipped | collection は 800/890/967。全走 summary は上表 | **修正** | §2.2/§2.3 |
| header: 2026-11-24 partial rerun の 622/620/798 等 | 当日の記録としては再計算しない。現行値としては superseded | 歴史へ明確化 | 文書編集。現行値は §2 |
| header: 3 permission tests fail | 同じ3件が3構成で fail | 一致 | §2.3 |
| header: numpy+scipy で `test_personal_config` alias test がもう1件 fail | 現行 full は permission 3件だけ | **修正**（現行注記で消えた） | §2.3 |
| header: 2 fastapi-gated modules | `tests/test_api_fallback.py` と `tests/test_api_routes.py` が `pytest.importorskip("fastapi")` | 一致 | `grep -R -l 'importorskip(.*fastapi' tests/*.py` |
| §1 zero-dependency core: generative MIDI は2つ、extract/analyze は exit 1 | compose/generate は rc0 + MIDI 出力、extract/analyze は rc1 | 一致、注記追加 | bare venv で `main.py midi compose/generate/extract/analyze` を実行 |
| §1 true-peak scipy cross-check `<0.05 dB` | 3つの spot check で 0.005527/0.005527/0.007577 dB。ただし元の cross-check corpus は文書にない | 値は sanity-check 一致、厳密には定義不明 | `dsp_spotchecks.py`（§5） |
| §1 verification gate: 324/365/454 tests | 現行 collection 800/890/967 | **修正** | §2.2 |
| §1 verification gate: up from 22 tests / 十二 test modules が unguarded だった | 22 は hardening 起点、12 は 2026-08-25 修正前の記録。現行値の主張ではない | 歴史 | 文脈確認 |
| §1 `"445 tests pass"` | mutation testing の説明に使う引用句で、現在の test total を主張していない | 数値主張ではないと分類 | 文脈確認 |
| §1b/§3 loudness: M/S/I/LRA の full set | 10秒 sine に対して Integrated、Max Momentary、Max Short-term、Loudness Range が出力された | 一致 | bare venv `main.py analyze --loudness`（出力は scratch `loudness-fullset.out`） |
| §1 mutation audit: six fixes、0.1%、all six、three assertion-free tests | 2026-08-25 の監査記録。production code を mutate する再検証はこのレーンの触範囲外 | 歴史/未再検証 | 実測せず |
| §1 DSP ground truth: 14.5 dB、0.043 LU | 0.043 は pyloudnorm が full venv にない。14.5 は対応する入力定義が文書だけでは一意でない | 定義不明/環境不足で据え置き | pyloudnorm import 確認 |
| §1b reachability: 10,432/1,572/2,296・73.0/11.0/16.1% | 11,480/1,577/2,321・74.7/10.3/15.1%、total 15,378 | **修正** | §4 の AST closure script |
| §1b prose: orphan が roughly one line in four から one line in six | 22.2% は約1/4.5、15.1% は約1/6.6。後者は one in six より one in seven が近い | **修正** | `2321 / 15378` と `3121 / (9367+1600+3121)` の除算 |
| §1b old baseline: 9,367/1,600/3,121・66.5/11.4/22.2% | 2026-08-08 の固定記録 | 歴史 | 再測対象外 |
| §1b: ~800 lines deleted、530 lines moved | 2026-08-25 の deletions/wiring に関する固定記録 | 歴史 | 再測対象外 |
| §1b/§2: spectral subtraction は3 implementations | `main.py:remove_noise`、`audio_restoration.py:AdaptiveDenoiser`、`spectral_editor.py:noise_reduce_selection` が存在 | 一致 | `grep -n 'def remove_noise\|class AdaptiveDenoiser\|def noise_reduce_selection' main.py audio_restoration.py spectral_editor.py` |
| §1b: declipper clean sine 880 regions、performance_optimizer ~100%、~34% FS、phantom imports 3/6/3、~18 nonexistent commands | 修正前または削除済み対象の過去値 | 歴史 | 再測対象外 |
| §2 `api_server.py:27-34` が fastapi/pydantic/uvicorn を unconditional import | 現行は fastapi/pydantic が module scope（26-47）、uvicorn は `if __name__ == "__main__"` 内 1865。3者を指す正しい単一 line range は存在しない | **範囲外で据え置き**。数値だけ直せず、文章自体が obsolete | `nl -ba api_server.py`、`grep -n uvicorn api_server.py` |
| §2 click detector: 354 clicks、0.473→0.325 | seed 0 noise で 354、0.4731957689→0.3250958524 | 一致、注記追加 | §5 |
| §2 second-difference/MAD: 1,764 | その detector は現行 tree にない audit experiment。入力定義も文書だけでは不十分 | 歴史/定義不明で据え置き | tree 内確認 |
| §2 declipper: 0/24/60 regions、40Hz+2 harmonics は0 | 0/24/60/0（40Hz pureも0、40Hz+2 harmonicsも0） | 一致、注記追加 | §5 |
| §2 coverage: `personal_config` 23 tests | 39 collected | **修正** | `bare/bin/python -m pytest --collect-only -q -p no:cacheprovider tests/test_personal_config.py` |
| §2/§3 personal_config: three defects、two more、one unmocked e2e、initial 18 tests | 2026-08-25/2026-09-14 の audit 記録。現行 total は別行どおり 39 | 歴史（現行 total だけ修正） | 文脈確認 + collection |
| §2 CI: `actions/upload-artifact@v3`、nonexistent paths | 現行 `.github/workflows/ci-cd.yml` に `upload-artifact` も `deployment_manager.py`/`tests/smoke`/`tests/health` 参照もない。v3 を別値へ直す問題ではなく bullet 全体が obsolete | **範囲外で据え置き**（非数値の書換が必要） | `grep -n ... .github/workflows/ci-cd.yml` |
| §2 loudness surround +1.5 dB | `_SURROUND_WEIGHT = 10 ** (1.5 / 10.0)` | 一致 | `grep -n '1.5' bs1770_loudness.py` |
| §2 true-peak `~0.4 s per 65k` | 65,536 samples で median 0.627 CPU s / 0.994 wall s。現行 cap は 720,000 samples/channel | **修正** | §6 |
| orphan assets: 3 modules | `batch_automation`、`spectral_editor`、`personal_config` の3つ | 一致 | §4 AST closure、`tests/test_no_orphan_modules.py` は 8 passed |
| orphan assets: openapi_spec.yaml は line 28 で unparseable、PR #23、2026-09-07 deletion | 現行 tree に `openapi_spec.yaml` はない。line/PR番号は削除済みファイルの過去記録 | 歴史 | `test ! -e openapi_spec.yaml` |
| honesty residue: three overclaims | 現行文書にも3個の記録 bullet がある。2026-07-18 resolved の件数 | 歴史/文書内一致 | §2 の bullet 数 |
| dead code `core.py` ~470 lines | 対象7 definition の AST span で 461 non-blank / 545 physical lines | 近似値として一致、注記追加 | §7 |
| MemoryManager 64 MB cache | `self.max_cache_size = 64 * 1024 * 1024` | 一致 | `grep -n 'max_cache_size' core.py` |
| stray root MIDI: 6 files、参照なし | 6 files、指定外参照 0 | 一致、注記追加 | `python -c 'import glob; print(len(glob.glob("*.mid")))'` + `grep -R` |
| backlog: LRA cross-check 0.000 LU | abs diff 5.329e-15（小数3桁では 0.000） | 一致 | §5 |
| backlog: compression waveshaper −13 dB 3rd harmonic → now ~−100 dB | −98.613 dB | 近似値として一致 | §5 |
| backlog: shaped dither LF 11x / HF:LF 26x | spot check では 12.119x / 27.180x。ただし dither は random で、元の seed が書かれていない | 定義不明として据え置き（値は同程度） | §5 |
| backlog: shaped dither は first-order error feedback / 16-bit grid | `mastering_chain.py` に first-order error feedback の記述、`lsb = 1.0 / 32768.0`、dither scaling `/ 65536` がある | 一致 | `grep -n 'first-order\|lsb =\|65536' mastering_chain.py` |
| backlog: alias −5.69→−62.70/scipy −62.63、quantisation −0.4999→−0.0002、EQ 0.00/−26.7→+6.00/+0.27、tempo 120→30 and 40-240 folding、key 11/12 wrong→24 correct、denoise −19.4→−0.1、compressor knee drop 2 dB | 2026-08-08 に固定された before/after 記録。before は現行 tree に存在しない | 歴史 | 再測対象外 |
| backlog: orphaned assets deleted(2)/wired(1)/allow-listed(3) | allow-list 3 は現行一致。deleted/wired は過去の disposition 件数 | 一部一致・一部歴史 | `tests/test_no_orphan_modules.py` |
| backlog: spectral subtraction shared part 4 lines / dedupe ~4 lines | 「shared part」の境界が文書だけでは一意でない | 定義不明として据え置き | なし |
| §4: header says 324/365/454 | 現行 800/890/967 | **修正** | §2.2 |
| §4: six mutation pairs、×1.001 | 再検には production mutation が必要で範囲外。2026-08-25 verified の記録 | 歴史/未再検証 | 実測せず |
| §4: four greps zero hits、three false statements、0.0Hz/0.0dB | 2026-08-25 の固定記録 | 歴史 | 再測対象外 |

## 4. reachability の実測方法

`tests/test_no_orphan_modules.py` と同じく、`pyproject.toml` の `py-modules` を対象に AST import closure を辿る。行数は非空白 physical line。`main` closure を CLI reachable、`main`+`api_server` の closureから `main` closureを除いたものを API-only、残りを orphan とした。

実行した script（`/home/hatch/workspace/tmp-work/chameleon-count-scratch/reachability.py` に同じものを保存）:

```python
import ast, tomllib
from pathlib import Path
root = Path('.')
packaged = set(tomllib.load(open('pyproject.toml','rb'))['tool']['setuptools']['py-modules'])
def imports(module):
    tree = ast.parse((root / f'{module}.py').read_text(encoding='utf-8'))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split('.')[0])
    return found & packaged
def closure(entries):
    reached = set(entries)
    pending = list(entries)
    while pending:
        for dep in imports(pending.pop()):
            if dep not in reached:
                reached.add(dep); pending.append(dep)
    return reached
def nonblank(modules):
    return sum(
        bool(line.strip())
        for module in modules
        for line in (root / f'{module}.py').read_text(encoding='utf-8').splitlines()
    )
main = closure(['main'])
all_reached = closure(['main', 'api_server'])
api_only = all_reached - main
orphans = packaged - all_reached
total = nonblank(packaged)
for label, modules in [('cli', main), ('api-only', api_only), ('orphaned', orphans)]:
    count = nonblank(modules)
    print(f'{label}: {count} ({100*count/total:.1f}%) modules={",".join(sorted(modules))}')
print(f'total: {total}')
```

出力:

```text
cli: 11480 (74.7%) modules=accel,advanced_validation,audio_restoration,bs1770_loudness,core,main,mastering_chain,midi_analysis,plugin_system,security_validator,spectral_utils,ux_improvements
api-only: 1577 (10.3%) modules=api_server
orphaned: 2321 (15.1%) modules=batch_automation,personal_config,spectral_editor
total: 15378
```

旧表の 2026-08-25 値は消えたが、これは削除ではなく現行値欄の更新である。旧値は git history と本レーンの diff に残る。2026-08-08 の基礎値は歴史列として残した。

## 5. DSP spot checks

次を1つの script として実行した。

```bash
CHAMELEON_ACCEL=0 PYTHONPATH=. \
/home/hatch/workspace/tmp-work/chameleon-venvs/full/bin/python \
/home/hatch/workspace/tmp-work/chameleon-count-scratch/dsp_spotchecks.py
```

出力:

```text
click_count=354 peak_before=0.4731957689 peak_after=0.3250958524
declip_35hz_regions=0
declip_32hz_regions=24
declip_30hz_regions=60
declip_40hz_regions=0
declip_40hz_two_harmonics_regions=0
lra_absdiff=5.3290705182e-15 ours=12.041199826559 reference=12.041199826559
compression_3rd_relative_db=-98.613385
dither_lf_suppression=12.119 shaped_hf_lf=27.180 note=random-input-spot-check
truepeak_sine997_absdiff=0.005527
truepeak_noise_absdiff=0.005527
truepeak_phase_sine_absdiff=0.007577
```

dither だけ `np.random` の seed が元文書にないため、11x/26x を「不一致」と断定はしなかった。現行の test は exact 値ではなく shaped HF:LF が flat の 4倍超であることだけを pin している。

## 6. true-peak cost / cap

実行コマンド:

```bash
CHAMELEON_ACCEL=0 /home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python - <<'PY'
import math,time,statistics
import bs1770_loudness as b
x=[0.5*math.sin(2*math.pi*997*i/48000) for i in range(65536)]
cs=[]; ws=[]
for _ in range(5):
    w=time.perf_counter(); c=time.process_time(); b.measure_true_peak(x)
    ws.append(time.perf_counter()-w); cs.append(time.process_time()-c)
print('wall_times', ','.join(f'{t:.3f}' for t in ws), 'wall_min', f'{min(ws):.3f}', 'wall_median', f'{statistics.median(ws):.3f}')
print('cpu_times', ','.join(f'{t:.3f}' for t in cs), 'cpu_min', f'{min(cs):.3f}', 'cpu_median', f'{statistics.median(cs):.3f}')
PY
```

出力:

```text
wall_times 0.922,0.994,1.026,0.987,1.072 wall_min 0.922 wall_median 0.994
cpu_times 0.595,0.627,0.656,0.617,0.677 cpu_min 0.595 cpu_median 0.627
```

この共有 audit VM は load average が高い時間帯があったため、文書には CPU time median 0.63 s を主値、wall median 0.99 s を併記した。`CHAMELEON_ACCEL=0` なので optional Rust accelerator は使っていない。

cap は次で確認:

```bash
grep -n 'LOUDNESS_MAX_SAMPLES' main.py
```

現行は `LOUDNESS_MAX_SAMPLES = 15 * 48000`、つまり 720,000 samples。`core.get_samples_for_analysis(..., separate_channels=True)` に渡るため、文書には samples per channel と書いた。

## 7. dead code行数・ stray artifacts

dead code は対象7 definition（`MemoryManager`, `PerformanceTracker.get_stats`, `WAVProcessor.convert_to_mono_async`, `EnhancedSecurityValidator`, `to_mono_async`, `ParallelBatchProcessor`, `StructuredLogger`）の AST line spanを数えた。

出力:

```text
spans: MemoryManager:249-430,get_stats:470-472,convert_to_mono_async:655-662,EnhancedSecurityValidator:2375-2544,to_mono_async:2607-2609,ParallelBatchProcessor:2709-2813,StructuredLogger:2816-2889
raw: 545; nonblank: 461
```

`~470` は nonblank 461 に対する近似として残し、注記だけ足した。physical lines まで含めると 545 なので、「行数」の定義が必要な数値である。

stray artifacts:

```bash
ls -1 *.mid | wc -l   # 6
```

6件は `demo_chords.mid`, `demo_composition.mid`, `demo_melody.mid`, `demo_scale.mid`, `test_composition.mid`, `test_scale.mid`。これらの名前を `.git`、`.pytest_cache`、`PRODUCT_ANALYSIS.md`、`REPORT.md`、`LANE-CHECKPOINT.md`、および `*.mid` 自身を除いて `grep -R` した結果は 0件だった。

## 8. その他の検証

実施済み:

```bash
/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python -m compileall -q .
# exit 0

/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python validation_test.py
/home/hatch/workspace/tmp-work/chameleon-venvs/full/bin/python validation_test.py
# both: Test Results: 6 passed, 0 failed; exit 0

/home/hatch/workspace/tmp-work/chameleon-venvs/bare/bin/python \
  -m pytest -q -p no:cacheprovider tests/test_no_orphan_modules.py
# 8 passed
```

3構成 pytest 全走は §2.3 のとおり実施した。いずれも exit 1 だが、fail 集合は root/chmod の同じ3件だけである。

## 9. 修正内容

`PRODUCT_ANALYSIS.md` に行った変更:

- header を 2026-12-18 の collection / full-run summary へ更新し、旧 2026-11-03 / 2026-11-24 の数値を superseded historical record として分離。
- Version 1.1.0 の再測方法を注記。
- dependency-free MIDI operations の再測結果（compose/generate rc0、extract/analyze rc1）を注記。
- §1 verification gate の 324/365/454 を collection 800/890/967 へ更新。
- §1b reachability table を 2026-12-18 値 11,480/1,577/2,321・74.7/10.3/15.1% へ更新し、行数定義と方法を注記。あわせて派生比較を "one in six" から "about one line in seven (22.2% to 15.1%)" へ更新。
- click/declipper の再現した数値に seed/入力条件と日付を注記。MAD detector 1,764 は歴史と明記。
- `personal_config` tests 23 → 39。
- true-peak cost を 0.63 CPU s / 65,536 samples（wall 0.99 s 併記）へ更新し、prefix cap 720,000 samples/channel を追加。
- dead code ~470 lines に AST span 461 nonblank / 545 physical の注記。
- stray MIDI six files に count/reference command の注記。
- true-peak backlog row の §2 参照を現行値へ合わせた。
- §4 の comment `324 / 365 / 454` を `800 / 890 / 967` へ更新。

意図的に直さなかったもの:

- `api_server.py:27-34` と CI `upload-artifact@v3` は、数値そのものより文の前提が obsolete で、直すには非数値の rewrite が必要。本レーンの正の範囲外なので据え置き、次の種に回す。
- 日付つき修復前後値（alias −5.69→−62.70、120 BPM→30、11/12 keys、など）は historical record として据え置き。
- pytest summary を自分で正規化した「総数」は作らなかった。root collection を基点にする指示に従った。

## 10. 選ばなかった案と理由

- **full `[audio]`/`[api]` を作るために venv へ install しない**: lane 指定は既存 venv の使用で、依存を変えない。現行 full venvは numpy+scipy 構成として正直に記す。
- **pytest の passed+skipped だけを「総数」と呼ばない**: pytest 9 の summary は subtests を別報告し、collection と単純に一致しない。指示された基点は root collection なので、収集数と全走 summaryを分けた。
- **古い数値を文書から完全に消さない**: 2026-11-03/2026-11-24 の記録は dated history なので、現行値と混ざらないよう superseded と明示して残した。
- **production mutation testを再実行しない**: production code に触らない lane 条件と両立しない。
- **CI/api_server の obsolete bulletをついでに直さない**: 数値更正の lane scope を超え、評価・結論の rewrite になる。
- **wall timeだけで true-peak costを書かない**: shared VMの loadに左右される。CPU timeとwall timeを分けた。

## 11. 暗黙の不変条件

- root collection は `pyproject.toml` の `testpaths = ["tests", "test_core.py"]` に従う。
- reachability は packaged module (`py-modules`) だけを数え、`gui/`、`tests/`、rust source、docs は含めない。
- reachability の「lines」は非空白 physical linesで、コメントやdocstringを含む。物理行全体（blank込み）や logical LOCではない。
- dead code 461は上記7 definitionのAST span合計で、呼び出し側の1行（`WAVProcessor`内の instantiationなど）は別途数えていない。文書が列挙する definition群の大きさの近似である。
- true-peak CPU timeは機種・Python buildに依存する。0.63 sはこの audit VMでの再現値であり、普遍定数ではない。
- pytestの3件 failは root実行の環境因であり、製品 regressionと断定する証拠にはならない。非root CIでの green はこの lane では未検証。

## 12. 自己レビュー

- `git diff` を確認し、変更は `PRODUCT_ANALYSIS.md` とこの report/checkpointに限定している。production code/test/README/CHARTER/version/dependency/CIへの diffはない。
- 初回 numpy-only blockerのミス（uvicorn等までblock）を発見し、その runを採用せず正しい blockerで全走し直した。レポートには両者の区別を残した。
- 文書内の数値を「全て現在値化」するのではなく、日付つきの歴史と現在値を分けた。backlogの修復前後値を現在値へ書き換えていないのは意図的である。
- テストを弱めていない。test file自体にも触れていない。
- `REPORT.md` に残したコマンドで、collection、reachability、personal count、true-peak perf、DSP spot checksを再現できる。pytest全走は時間がかかるが同じコマンドである。

## 13. 未検証 / 残件

- 非root環境での全走 green は未検証。この VMでは root/chmod 3件が常に failする。
- librosa/soundfile/fastapi/pyloudnormを含む full `[audio]`/`[api]` 構成は未検証。既存 full venvには入っていない。
- mutation pairsの再検は production mutationを伴うため未実施。
- pyloudnormが必要な 0.043 LU は環境不足で未検証。
- `api_server.py` import bulletとCI bulletは数値以前に文章が obsolete。これは非数値rewriteを伴うため本レーンでは直していない。
- `/tmp` が512MB tmpfsで一杯になり、途中で scratchを `/home/hatch/workspace/tmp-work/chameleon-count-scratch` へ移した。測定自体は再現したが、後続の大型 test runでは `TMPDIR` を workspace側へ向ける必要がある。

## 14. ループへの還元

- P-12（文書側の件数陳腐化）は、少なくとも PRODUCT_ANALYSIS.md の test counts / personal count / reachability / true-peak cost&cap について現行 main で是正できた。
- 次の種候補1: PRODUCT_ANALYSIS.md の非数値の陳腐化。特に `.github/workflows/ci-cd.yml` は現行では少なくとも `upload-artifact@v3` 問題ではなくなっており、CI bullet全体の再監査が必要。`api_server.py` の unconditional uvicorn import bulletも obsolete。
- 次の種候補2: `bs1770_loudness.py` 自身の docstring/comment にも旧 `~0.4s per 65k samples` が残っている。production code側なのでこの laneでは触っていない。
- 次の種候補3: pytest 9 summaryとcollectionの関係（subtests accounting）を一意に定義し、docsに書く「総数」を collection/passed のどちらにするか明文化する。今回は指示どおり collectionを基点にした。

## 15. コミットと push

- `PRODUCT_ANALYSIS.md` の数値是正は commit `1cd02b0`（`docs: refresh PRODUCT_ANALYSIS numeric measurements`）と commit `e668ad0`（`docs: correct derived orphan-code ratio`）として積んだ。対象ファイルは `PRODUCT_ANALYSIS.md` だけ。
- その直後に `git push origin lane/chameleon-analysis-counts` を実行したが、remote は HTTPS (`https://github.com/shizukutanaka/Chameleon.git`) で、認証情報がなく `fatal: could not read Username for 'https://github.com': terminal prompts disabled`、exit code 128 で失敗した。lane 指示どおり PR は作らず、認証失敗を記録して終える。後続の report/checkpoint commit も同じ認証条件では push できない。
