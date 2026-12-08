# M17-02 Blender-first実行経路の検証 — 結果

## 目的

主系統をBlender（bpy、headless）に置く方針（M17の方針変更）で、寸法駆動のモデリングが
無人実行できるかを検証する。対象はベース板＋4穴のテスト部品で、形状の正確さの主張はしない。

## 結論

**成立。** 同一スクリプトの再実行でモデルを再生成でき、パラメータ表の板幅だけを
+5 mm変えた再実行で、bounding boxのY寸法が正確に+5.000 mm変化し、他寸法は不変だった。
パラメトリックな寸法変更は必須ではない（再生成はスクリプト再実行でよい）という前提でも、
寸法→モデルの反映が決定的に効くことを確認した。

## 対象スクリプト

`scripts/m17_blender_plate.py`（Blender内で実行するbpyスクリプト）

- パラメータ表はスクリプト冒頭にmm単位で置く。Blender内部はメートルとし、変換は `MM = 0.001` で明示する
- 板の長さ 206.3 mm（X）・幅 99.3 mm（Y）は **M16-02の実測値**
- 板厚 6.0 mm、穴径 4.0 mm、穴位置（角からのinset 20.0 / 15.0 mm）は **実測ではない仮置きのテスト値**で、
  スクリプト内コメントにもその旨を明記した。実物の穴位置として主張しない
- 出力: STL / OBJ export、固定カメラ（Workbench、640×480）でのPNGレンダリング、bounding boxの印字

## 実行環境と導入経路

- 実行ホスト: DGX Spark（arm64、Ubuntu noble系ユーザーランド）
- Blender **4.0.2**。システムへインストールせず、ユーザースペースへdebを展開して実行した
  - 本体: Ubuntu nobleの `blender_4.0.2+dfsg-1ubuntu8_arm64.deb`
    （sha256: `8ce64b2bea8a12ddf6874a40e36b10733b6c9cb374eb90bc240df18d231a424d`）を `dpkg -x` で展開
  - 依存deb（約400パッケージ）は ports.ubuntu.com のみを参照するapt設定で取得し、同様に展開
  - 実行時は `LD_LIBRARY_PATH`（展開した依存ライブラリとopenblas-pthreadのblas/lapackを含む）と
    `BLENDER_SYSTEM_SCRIPTS` / `BLENDER_SYSTEM_DATAFILES`（展開先のshare/blender配下）を設定する
- 起動時に colour management の fallback 警告とEGL警告が出るが、Workbenchレンダリングは正常に完了した

## 実行コマンド

```bash
# (a) パラメータ表どおり
blender --background --python-exit-code 1 --python scripts/m17_blender_plate.py -- --out-dir out-a --prefix plate-a
# (b) 板幅のみ +5 mm（99.3 -> 104.3）
blender --background --python-exit-code 1 --python scripts/m17_blender_plate.py -- --out-dir out-b --prefix plate-b --plate-width-mm 104.3
```

（実際は上記の環境変数を設定するラッパー経由で実行した）

## 結果

| 項目 | (a) 幅 99.3 mm | (b) 幅 104.3 mm |
| --- | --- | --- |
| Bounding box (mm) | X 206.300 / Y 99.300 / Z 6.000 | X 206.300 / Y **104.300** / Z 6.000 |
| 三角形数（メッシュ） | 1,052 | 1,052 |
| ポリゴン数 | 270 | 270 |
| STL面数（バイナリヘッダから実測） | 1,052 | 1,052 |
| レンダリングPNG（640×480） | 生成あり | 生成あり |
| OBJ生成（面数） | あり（270面） | あり（270面） |
| 所要時間（起動含む壁時計） | 約1.5秒 | 約0.8秒 |

- 判定: (b) のY寸法は期待どおり +5.000 mm、X・Zは不変。**寸法変更の反映は正確**
- 生成物（STL / OBJ / PNG）はGit管理外に置き、本リポジトリには入れない

## 残件（ブロッカーではない）

- Fusion 360側の検証は、Macへのインストールが別途必要なため後回しとする。
  STEPが必要になった時点で補助系統として検証する。今回のBlender経路の成立はそれに依存しない
- 板厚と穴仕様の実寸は未実測のまま。実物の治具・追加部品の設計に進む段階で、
  取り合い寸法は実測値に置き換える（M13の運用どおり、画像推定では確定しない）
