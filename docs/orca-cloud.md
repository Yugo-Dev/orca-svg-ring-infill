## SVG Ring Infill

Draw lines in an SVG and get infill that **orbits those lines**: rings at a set spacing around every line, like contour lines. Move the center of the pattern, rotate and scale it, and give each object its own pattern.

| Pattern at the object center | Center moved and rotated 45° | A different pattern per object |
|---|---|---|
| ![Rings around an S curve and a circle](images/slice_center.png) | ![The same pattern, moved and rotated](images/slice_offset_rotated.png) | ![Two cubes with different patterns](images/slice_per_object.png) |

*Pictures: real G-code from OrcaSlicer, one layer of a 30 × 30 mm cube.*

### Features

- **Any SVG**: paths, lines, polylines, polygons, rects, circles and ellipses, with their transforms. Only the outlines count; fills are ignored.
- **Movable center**: drag the pattern in the live preview, or type the offset. Scale, rotation and the SVG's reference point are adjustable too.
- **Follows your infill density**: leave the ring spacing at 0 and it comes from the sparse infill density. At 100 % the rings are packed with no gaps.
- **Per-object settings**: each object (by name) can have its own SVG, center, rotation and spacing.
- **English and Japanese**: follows OrcaSlicer's language, or pick one on the settings page.

### How to use

1. Activate the plugin in **File > Plugins**. The first load downloads numpy, shapely and svgelements, so be online once.
2. In the process settings, open **Others** and choose **SVG Ring Infill** under **Slicing Pipeline Plugin** (switch the settings to Advanced if you do not see it).
3. In **File > Plugins**, select SVG Ring Infill and open its **Config** tab (or press **Configure** next to Plugin Configuration in the process settings): load your SVG with **Choose SVG file…** and drag the preview to place the center.

   ![The settings page in the standard Configure window: live preview of the rings on top, settings below](images/settings_en.png)

4. Slice. The sparse infill becomes the ring pattern.

### Good to know

- The rings print as **internal solid infill**: its speed, flow and line width apply. Keep *Detect narrow internal solid infill* on (the default), so each band is printed as loops along the ring.
- OrcaSlicer's settings page does not accept dropped files: use the file button, paste the SVG text, or give a file path.
- Plugin settings are stored in your own OrcaSlicer, not in the 3MF: share the SVG along with a project.
- Text in an SVG must be converted to outlines (paths).
- Tested with OrcaSlicer 2.6.0 nightly on macOS. The slicing-pipeline API is marked experimental by OrcaSlicer.
- Open source under the Apache License 2.0: [github.com/Yugo-Dev/orca-svg-ring-infill](https://github.com/Yugo-Dev/orca-svg-ring-infill).

### 日本語

SVG に描いた線のまわりを、等間隔の輪でぐるぐる囲むインフィルを作ります。プレビューをドラッグしてパターンの中心を動かせ、オブジェクトごとに別の SVG・中心・回転を設定できます。周回の間隔を 0 にするとインフィル密度から自動で決まり、密度 100 % では隙間なく埋めます。表示は OrcaSlicer の言語に合わせて日本語になります（設定画面で切り替えも可）。

使い方：**ファイル > プラグイン** でアクティブ化 → プロセス設定の **その他** にある **スライスパイプラインプラグイン** で SVG Ring Infill を選択 → プラグインの **設定** タブで SVG を読み込み、中心を決めてスライス。初回の読み込み時だけインターネット接続が必要です。
