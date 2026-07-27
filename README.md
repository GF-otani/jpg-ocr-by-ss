# JPG_OCR_by_SS

PDF_OCR_by_SS v3の画像フォルダ版です。

## 機能
- 選択フォルダ直下の画像を自然順で表示
- JPG/JPEG/PNG/WEBP/BMP/TIF/TIFF対応
- 複数OCR範囲
- 全画像、奇数番目、偶数番目の適用対象
- 画像ごとの範囲微調整
- NDLOCR-Liteによる一括OCR
- 行座標付きTEI/XML出力
- ヘッダーで進捗表示

## セットアップ
NDLOCR-Liteを `vendor/ndlocr-lite` に配置してください。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r .endor
dlocr-liteequirements.txt
python -m pip install -r .equirements.txt
python app.py
```

日本語を含まないパスへの配置を推奨します。

## 出力
TEI/XMLは `data/batch_results` に保存されます。画像順の1番目を奇数、2番目を偶数として扱います。
