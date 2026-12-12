# Robot Reconstruction

English: [../README.md](../README.md)

このプロジェクトでは、小型の差動二輪ロボットを実測し、その寸法を基に参照用の 3D モデルを作成します。現在の手順では Blender とその Python API（`bpy`）を使い、バックグラウンドモードで形状を生成します。モデルは治具や追加部品の設計に利用できます。部品の嵌合に関わる寸法には実測値を使用してください。

## ロボットベースの生成

Blender 4.0.2 に PATH を通した状態で、リポジトリのルートから現在メンテナンスされているベースモデル用スクリプトを実行します。

```sh
blender --background --python-exit-code 1 \
  --python scripts/m17_model/build_robot_base.py -- --out-dir out
```

スクリプトは STL と OBJ を出力し、等角図、上面図、側面図をレンダリングします。基準寸法は[実測記録](m16-02-results/README.md)に記載しています。

## 過去の再構築実験

このリポジトリには、iPhone の RGB 画像と ARKit の LiDAR データを使った画像・深度再構築実験のスクリプトと記録も含まれています。撮影、再構築、評価、CAD エクスポートに関する作業は[ロードマップ](roadmap.md)を参照してください。`~/` を使う過去の実験設定では、関連する依存ファイルが現在のユーザーのホームディレクトリ配下にあることを前提としています。

## ライセンス

[MIT](../LICENSE)
