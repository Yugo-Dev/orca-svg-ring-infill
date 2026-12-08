# SVG Ring Infill — OrcaSlicer プラグイン

SVG に描いた線のまわりを、等間隔の輪（周回）でぐるぐる囲むインフィルを作る OrcaSlicer 用プラグインです。
インフィルの中心（SVG を置く位置）は、オブジェクトの中心から好きな位置へ動かせます。

| 中心のまま | 中心を X+6 / Y+4 mm 移動し 30° 回転 |
|---|---|
| ![](docs/slice_center.svg) | ![](docs/slice_offset_rotated.svg) |

上の図は OrcaSlicer 2.6.0-dev で 30×30×6 mm のキューブを実際にスライスした G-code の Z=3.0 mm 層です（同梱の [examples/wave.svg](examples/wave.svg) を使用）。緑が本プラグインのインフィル、灰色が壁です。

## 動作環境

- **プラグイン機能（Python プラグイン）のある OrcaSlicer**。2.6.0-dev（macOS）で動作を確認しました。2.5 系にもプラグイン機能はありますが、動作は未確認です。2.4 系以前は対象外です。
- 依存パッケージ（numpy・shapely・svgelements）は、初回読み込み時に OrcaSlicer が自動で入れます（[PEP 723](https://peps.python.org/pep-0723/) ヘッダーで宣言済み）。

## インストール

### ほかの人に渡す（配布用 zip）

```bash
.venv/bin/python tools/build_dist.py
```

`dist/SVG_Ring_Infill_v<バージョン>.zip` ができます。中身はプラグイン本体・利用者向けの説明（`README_en.html` / `README_ja.html`）・サンプル SVG です。同時に Orca Cloud 用のファイル一式（`dist/orca-cloud/`）もできます（下の「Orca Cloud で公開する」参照）。受け取った人は **ファイル > プラグイン > ローカルプラグインをインストール** で `svg_ring_infill.py` を選び、アクティブ化します（インストール直後は非アクティブ）。初回の読み込み時に依存パッケージをダウンロードするため、インターネット接続が必要です。

### 自分の環境に入れる

macOS / Linux:

```bash
./install.sh
```

手動で入れる場合は、`svg_ring_infill/svg_ring_infill.py` を次の場所に置きます（1フォルダに `.py` は1つだけ）。

- macOS: `~/Library/Application Support/OrcaSlicer/orca_plugins/svg_ring_infill/svg_ring_infill.py`
- Windows: `%APPDATA%\OrcaSlicer\orca_plugins\svg_ring_infill\svg_ring_infill.py`
- Linux: `~/.config/OrcaSlicer/orca_plugins/svg_ring_infill/svg_ring_infill.py`

## 使い方

1. OrcaSlicer を再起動し、**ファイル > プラグイン** で「SVG Ring Infill」を有効にします。
2. 同じ画面の **設定** タブを開きます（専用の設定画面が出ます）。
   - 「SVG ファイルを選択…」で SVG を読み込みます。テキストの貼り付けや、ファイルのパス指定でも読み込めます。
     OrcaSlicer の設定画面は、ファイルのドラッグ&ドロップを受け付けません（OrcaSlicer 側の仕様）。
   - プレビュー上を**ドラッグすると中心が動きます**（Shift を押しながらだと 1 mm 単位）。数値でも指定できます。
   - 変更は自動で保存されます（「保存」ボタンでも保存できます）。
3. プロセス設定の **その他** ページにある **スライスパイプラインプラグイン** で「SVG Ring Infill」を選びます。項目が見えないときは、設定の表示を詳細モードにしてください。
4. 通常どおりスライスします。スパースインフィルの部分が、SVG の周回パターンに置き換わります。
   充填密度を 100 % にすると、内部を周回で隙間なく埋めます（下の「充填密度との関係」参照）。

## 表示言語（英語・日本語）

設定画面とスライス時のメッセージは、英語と日本語に対応しています。

- 初期値の「自動」では、OrcaSlicer の表示言語に合わせます。日本語なら日本語、それ以外は英語です。
- 設定画面の **表示言語**（`language`: `auto` / `en` / `ja`）で固定することもできます。
- OrcaSlicer の言語は `orca.host.app_info()` で取得します。この API は UI スレッドでしか使えないため、設定画面を開いたときと、スライス開始などのアプリのイベントのときに取得して覚えておき、スライス中はそれを使います。取得前は OS の言語、それもなければ英語です。OrcaSlicer の設定ファイル（`OrcaSlicer.conf`）はサインイン情報なども含むため、読みません。
- 設定画面の文言は `CONFIG_UI_HTML` 内の `I18N`、Python 側のメッセージは `MESSAGES` にまとめてあります。言語を増やすときは両方に同じキーを足し、`LANGUAGES` に加えてください（テストで両言語のキーがそろっているか確認しています）。

## オブジェクトごとの設定

複数のオブジェクトに、それぞれ別の SVG・中心・回転・間隔などを設定できます。

![](docs/slice_per_object.svg)

上の図は、同じ大きさのキューブ2つ（左：A、右：B）を1枚のプレートでスライスした結果です。A は共通の設定、B は専用の設定（中心 X+8 / Y−5 mm、45° 回転）です。

1. 設定画面の **「設定の対象」** で、オブジェクトを選びます。一覧は、設定画面を開いた時点のシーンのオブジェクトです。
2. **「このオブジェクト専用の設定を作る」** を押します。共通の設定がコピーされ、そのオブジェクト用に編集できるようになります。プレビューの四角も、そのオブジェクトの実際の大きさになります。
3. SVG・中心（ドラッグも可）・拡大率・回転・基準点・間隔・帯の幅・有効/無効などを変えます。
4. 共通の設定に戻すときは **「専用の設定を削除」** を押します。

注意点:

- オブジェクトは**名前**で見分けます（オブジェクトリストに出る名前）。名前を変えると専用の設定は使われなくなるので、設定画面で付け直してください。同じ名前のオブジェクトは同じ設定になります。
- 1つのオブジェクトのコピー（インスタンス）は、すべて同じ設定です。
- 充填密度はプラグインの設定ではなく、OrcaSlicer のオブジェクトごとの設定（オブジェクトを右クリック → 設定を追加）で変えられます。プラグインはオブジェクトごとの充填密度に合わせて間隔を決めます。
- 形も設定もまったく同じオブジェクトは、OrcaSlicer がスライス結果を使い回すことがあります。その場合、2つ目のオブジェクトは1つ目と同じパターンになり、ログに「reused the slices」と出ます。どちらかのオブジェクトで OrcaSlicer の設定（壁の数など）を1つ変えると、別々にスライスされます。

## 設定項目

設定画面の内容は次のキーで保存されます（設定画面の代わりに JSON エディタで直接編集もできます）。

| キー | 初期値 | 内容 |
|---|---|---|
| `svg_data` | サンプル SVG | SVG のテキスト。設定画面で読み込むとここに入ります |
| `svg_path` | `""` | SVG ファイルのパス。指定すると `svg_data` より優先します（下の「ファイルパスで指定する場合」参照） |
| `center_offset_x_mm` / `center_offset_y_mm` | `0` | **インフィル中心の移動量**。オブジェクトの外形の中心からの距離（mm）。+X が右、+Y が奥（ベッドを上から見た向き） |
| `scale` | `1.0` | SVG の実寸に掛ける倍率 |
| `rotation_deg` | `0` | 回転（度、上から見て反時計回り） |
| `anchor` | `bbox_center` | SVG のどの点を中心に合わせるか。`bbox_center`＝描画範囲の中心、`document_center`＝用紙の中心、`origin`＝SVG の原点 (0,0) |
| `ring_spacing_mm` | `0`（自動） | 周回の間隔（mm）。0 のときは充填密度から自動で決まります（下を参照） |
| `band_width_mm` | `0`（自動） | 1本の周回の帯の幅。0 のときは「内部ソリッドインフィルの線幅 × 2」 |
| `include_source_lines` | `true` | SVG の線そのものの上にも帯を置くか |
| `max_rings` | `400` | 1オブジェクトあたりの周回数の上限（安全のため） |
| `enabled` | `true` | 一時的に無効にするとき `false` |
| `preview_size_mm` | `60` | 設定画面のプレビューで描く四角（オブジェクトの仮の大きさ）。スライスには影響しません |
| `preview_density_pct` | `15` | 設定画面のプレビューで仮定する充填密度。スライスには影響しません |
| `language` | `auto` | 表示言語。`auto`（OrcaSlicer に合わせる）・`en`・`ja` |
| `objects` | `{}` | オブジェクトごとの設定。`{"オブジェクト名": {"center_offset_x_mm": 8, ...}}` の形で、`enabled`・`svg_data`・`svg_path`・`scale`・`rotation_deg`・`anchor`・`center_offset_x_mm`・`center_offset_y_mm`・`ring_spacing_mm`・`band_width_mm`・`include_source_lines`・`max_rings` を上書きできます |

### 充填密度との関係

| 充填密度 | 周回の間隔 | 置き換える範囲 |
|---|---|---|
| 0 % より大きく 100 % 未満 | `ring_spacing_mm`。0 なら「帯の幅 ÷ 充填密度」（例：帯 0.96 mm・15 % → 6.4 mm） | スパースインフィル |
| 100 % | 設定に関係なく、帯を隙間なく並べる（帯の間は 0.05 mm） | 内部ソリッドインフィル全体（上下の殻の内側を含む） |

充填密度 100 % では、OrcaSlicer がプラグインの処理より前にスパースインフィルをすべて内部ソリッドインフィルに変えます。そのため、100 % のときは内部ソリッドインフィルを周回に置き換えます。
帯の間に 0.05 mm の隙間を残すのは、帯どうしが接すると OrcaSlicer が1つの領域にまとめてしまい、外形に沿った同心円になるためです。

SVG の単位は SVG の `width` / `height`（`mm` など）に従います。単位が無い場合は 96 dpi の px（1 px = 0.2646 mm）として扱います。
描画されている**線（輪郭）だけ**を使い、塗りは無視します。対応要素は `path`・`line`・`polyline`・`polygon`・`rect`・`circle`・`ellipse` で、`transform` も反映します。`text` は対象外なので、文字を使う場合はアウトライン化（パス化）してください。

### ファイルパスで指定する場合

`svg_path` を使うと、スライスのたびにそのファイルを読みます。OrcaSlicer はプラグインのファイル読み込みを権限で制限しているため、初回に許可を求められるか、読めずにエラーになります。その場合は **ファイル > プラグイン** の「権限」タブ でそのフォルダの読み取りを許可してから、もう一度スライスしてください。設定画面で読み込む方法（`svg_data`）なら権限は不要です。

## 仕組みと制約

OrcaSlicer のプラグイン API では、インフィルの**経路（`LayerRegion.fills`）は読み取り専用**です。プラグインが書き換えられるのは、インフィルを作る直前（`Step.posPrepareInfill`）の **「どこを埋めるか」（`fill_surfaces`）** だけです。そこで本プラグインは次のように動きます。

1. SVG の線から、距離 0・s・2s・3s…（s＝周回の間隔）の位置に幅の決まった帯を作ります（shapely の buffer）。
2. 各層のスパースインフィル領域（`stInternal`）と帯の重なりだけを残し、**内部ソリッドインフィル（`stInternalSolid`）** として書き戻します。帯と帯の間は空洞になります。
3. 帯は細いので、OrcaSlicer の「狭い内部ソリッドインフィルを検出」によって同心円パターンで描かれ、**帯に沿って周回する経路**になります。

このため、次の点に注意してください。

- 周回部分の速度・流量・加速度・線幅は「**内部ソリッドインフィル**」の設定が使われます。統計にも「Internal solid infill」として出ます。
- プロセス設定の **「狭い内部ソリッドインフィルを検出」（`detect_narrow_internal_solid_infill`）はオン**のままにしてください（初期値はオン）。オフにすると、帯の中を内部ソリッドインフィルのパターン（例：単調）で往復して埋めます。
- 帯の幅は内部ソリッドインフィルの線幅以上、周回の間隔（指定する場合）は「帯の幅 + 0.05 mm」以上が必要です。満たさない場合はスライス時にエラーで止まります。
- オフセットは**各オブジェクトの外形の中心から**の距離です。オブジェクトごとに変えたいときは「オブジェクトごとの設定」を使ってください。
- 設定画面のプレビューは目安です。帯の幅が自動（0）のときは 0.9 mm として描きます（実際の幅は線幅から決まります）。四角はオブジェクトの仮の外形です。
- プラグイン API は OrcaSlicer 側で「実験的」とされています。今後のバージョンで動かなくなる可能性があります。

## Orca Cloud で公開する

Orca Cloud の **Plugin Hub** に公開すると、ほかの人は Orca Cloud で購読するだけで使えます（[Orca Cloud Help Guide](https://cloud.orcaslicer.com/wiki/) の Plugins の章に沿っています）。公開はご自身の Orca Cloud アカウントで行います。

### 準備（毎回）

1. `svg_ring_infill/svg_ring_infill.py` 先頭の `version` を上げ、`CHANGELOG.md` にそのバージョンの節を書きます。
2. 必要なら先頭の `author`（作者名）を、公開したい名前に変えます。
3. `.venv/bin/python tools/build_dist.py` を実行すると、`dist/orca-cloud/` に次のものができます。

| ファイル | Orca Cloud での使い道 |
|---|---|
| `svg_ring_infill_any.py` | Plugin files。名前末尾の `_any` は「全 OS 共通」の印（Orca Cloud はファイル名に OS の印を求めます） |
| `icon.png` | Upload icon（512×512、2 MB 以下） |
| `description.md` | Plugin Description（英語＋日本語、100〜10,000 文字） |
| `images/*.png` | 説明に入れるスライス図 |
| `changelog.txt` | Changelog |

### 初回：Web で作る

1. [cloud.orcaslicer.com](https://cloud.orcaslicer.com/) にサインインし、**Plugins > Shared** の **+** を押します。
2. **Type** に Slicing-pipeline を選び、**Plugin files** に `svg_ring_infill_any.py` を入れます。
3. **Upload icon** に `icon.png`、**Plugin Description** に `description.md` の内容を入れます（画像は編集ツールバーから `images/*.png` を挿入）。
4. **Version**（例 `0.3.0`）、**Min. OrcaSlicer version**、**Tags**（例 `infill, svg, pattern`）、**Changelog** を入れます。
   Min. OrcaSlicer version は、動作を確認した 2.6.0（nightly）以上で選べる版にしてください。2.5 以前では確認していません。
5. 公開するなら **Public plugin** をオンにし、**Create plugin** を押します。自動審査の結果を見てから公開されます。

### 2回目以降：GitHub の Release で自動公開（任意）

このフォルダを GitHub のリポジトリにしてあれば、Release を出すだけで新しい版を公開できます。

1. Orca Cloud でプラグインを開き、**Edit plugin > GitHub publishing** でリポジトリ（`owner/repository`）を **Connect** します。
2. そこに出る **Release workflow URL** を、[.github/workflows/publish-orcacloud.yml](.github/workflows/publish-orcacloud.yml) の `PUBLISH_URL` に貼ります。
3. バージョンを上げて push し、`v0.3.0` のようなタグで GitHub Release を公開します。ワークフローがファイルを作り、タグとプラグインのバージョンが一致するか確かめてから Orca Cloud に送ります。説明文は `docs/orca-cloud.md`、Release の本文が Changelog になります。

トークンや秘密情報は不要です（GitHub の OIDC で認証）。公開リポジトリでは、説明文の画像（`docs/images/`）も GitHub から表示されます。

### 公開版と手元の版について

- Orca Cloud から購読した版は `orca_plugins/_subscribed/` に入り、手元に入れた版（`orca_plugins/svg_ring_infill/`）とは別のプラグインとして扱われます。同じ種類の機能は名前が重ならないようにする決まりがあるため（OrcaSlicer の開発ガイド）、どちらか片方だけを有効にしてください。
- プラグインの設定（SVG や中心）はプラグインごとに保存されるため、購読版に切り替えたら設定画面で SVG を読み込み直してください。

## 開発者向け

```bash
uv venv --python /Applications/OrcaSlicer.app/Contents/MacOS/python/bin/python3 .venv
uv pip install --python .venv/bin/python numpy shapely svgelements pytest
.venv/bin/python -m pytest -q tests
```

- `tests/fake_orca.py` は、プラグインが使う `orca` API だけを真似た模擬モジュールです。OrcaSlicer なしで `execute()` まで試せます。
- `tools/gcode_layer_svg.py` は、書き出した G-code の1層を種類別に色分けして SVG にします（`--z 3.0 -o layer.svg`）。
- 実機での確認は、OrcaSlicer を `--datadir <別フォルダ> --run <script.py>` で起動し、スクリプトから `orca.host.tools.call(...)` でプリンタ導入・キューブ追加・`slicing_pipeline_plugin` 設定・スライス・G-code 書き出しを行いました。プラグインのログは `<datadir>/log/python_*.log` に `[svg_ring_infill]` で始まる行として出ます。

## ライセンス

[Apache License 2.0](LICENSE)。Copyright 2026 Yugo Itami.
