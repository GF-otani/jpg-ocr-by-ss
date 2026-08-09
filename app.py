from __future__ import annotations

import base64
import copy
import json
import mimetypes
import re
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import webview
from PIL import Image

from tei_export import write_tei_xml

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
CROPS_DIR = DATA_DIR / "crops"
BATCH_DIR = DATA_DIR / "batch_results"
SELECTION_FILE = DATA_DIR / "selections.json"
NDLOCR_SCRIPT = APP_DIR / "vendor" / "ndlocr-lite" / "src" / "ocr.py"
SUPPORTED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

for directory in (DATA_DIR, CROPS_DIR, BATCH_DIR):
    directory.mkdir(parents=True, exist_ok=True)


class Api:
    def __init__(self):
        self.pages: list[Path] = []
        self.image_folder: Path | None = None
        self.source_name: str | None = None
        self.CROPS_DIR = CROPS_DIR
        self._batch_lock = threading.Lock()
        self._batch_status = self._empty_batch_status()

    @staticmethod
    def _empty_batch_status():
        return {
            "running": False,
            "completed": 0,
            "total": 0,
            "message": "待機中",
            "xmlPath": None,
            "errors": [],
        }

    @staticmethod
    def _natural_sort_key(path: Path):
        parts = re.split(r"(\d+)", path.name.lower())
        return [int(part) if part.isdigit() else part for part in parts]

    def select_image_folder(self, current_project=None):
        # 新しいフォルダへ切り替える前に、現在の共通OCR範囲を退避する。
        # ページ別微調整(overrides)はフォルダ間でページ対応が保証できないため引き継がない。
        inherited_regions = []
        if isinstance(current_project, dict):
            current_regions = current_project.get("regions", [])
            if isinstance(current_regions, list):
                inherited_regions = copy.deepcopy(current_regions)

        result = webview.active_window().create_file_dialog(webview.FileDialog.FOLDER)
        if not result:
            return {"cancelled": True}

        selected_folder = Path(result[0])
        image_files = sorted(
            (
                path for path in selected_folder.iterdir()
                if path.is_file() and path.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS
            ),
            key=self._natural_sort_key,
        )

        valid_images = []
        invalid_images = []
        for image_path in image_files:
            try:
                with Image.open(image_path) as image:
                    image.verify()
                valid_images.append(image_path)
            except Exception:
                invalid_images.append(image_path.name)

        if not valid_images:
            formats = ", ".join(sorted(SUPPORTED_IMAGE_EXTENSIONS))
            raise RuntimeError(f"選択したフォルダに読み込み可能な画像がありません。対応形式: {formats}")

        self.image_folder = selected_folder
        self.source_name = selected_folder.name
        self.pages = valid_images

        project = {
            "version": 4,
            "sourceType": "image-folder",
            "sourceFolder": str(selected_folder),
            "sourceName": self.source_name,
            "pageCount": len(self.pages),
            "regions": inherited_regions,
            "overrides": {},
        }
        self.save_project(project)

        return {
            "cancelled": False,
            "name": selected_folder.name,
            "folderPath": str(selected_folder),
            "pageCount": len(self.pages),
            "page": self.get_page(0),
            "project": project,
            "invalidImages": invalid_images,
            "continuedRegionCount": len(inherited_regions),
        }

    def get_page(self, index):
        index = int(index)
        if not 0 <= index < len(self.pages):
            raise ValueError("画像番号が範囲外です")

        image_path = self.pages[index]
        with Image.open(image_path) as image:
            width, height = image.size
            image_format = (image.format or "").lower()

        mime_type, _ = mimetypes.guess_type(image_path.name)
        if not mime_type:
            mime_type = {
                "jpeg": "image/jpeg", "jpg": "image/jpeg", "png": "image/png",
                "webp": "image/webp", "bmp": "image/bmp", "tiff": "image/tiff",
            }.get(image_format, "application/octet-stream")

        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        return {
            "index": index,
            "fileName": image_path.name,
            "filePath": str(image_path),
            "url": f"data:{mime_type};base64,{encoded}",
            "width": width,
            "height": height,
        }

    def save_project(self, project):
        self._validate_project(project)
        SELECTION_FILE.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True}

    @staticmethod
    def _validate_project(project):
        if not isinstance(project, dict) or not isinstance(project.get("regions"), list):
            raise ValueError("選択範囲データが不正です")
        for region in project["regions"]:
            if region.get("scope", "all") not in {"all", "odd", "even"}:
                raise ValueError("適用対象はall、odd、evenのいずれかです")
            for key in ("x", "y", "width", "height"):
                value = float(region.get(key, 0))
                if value < 0 or value > 1 or (key in ("width", "height") and value <= 0):
                    raise ValueError("範囲座標は0から1の間で指定してください")

    @staticmethod
    def _region_applies_to_page(region, page_index):
        page_number = page_index + 1
        scope = region.get("scope", "all")
        if scope == "odd":
            return page_number % 2 == 1
        if scope == "even":
            return page_number % 2 == 0
        return True

    def _count_batch_tasks(self, regions):
        return sum(
            1 for page_index in range(len(self.pages)) for region in regions
            if self._region_applies_to_page(region, page_index)
        )

    def start_batch_ocr(self, project):
        if not self.pages or self.image_folder is None:
            raise RuntimeError("先に画像フォルダを選択してください")
        self._validate_project(project)
        if not project["regions"]:
            raise RuntimeError("OCR範囲がありません")

        ordered = sorted(project["regions"], key=lambda item: int(item.get("order", 0)))
        total = self._count_batch_tasks(ordered)
        if total == 0:
            raise RuntimeError("OCR対象となる画像と範囲の組み合わせがありません")

        with self._batch_lock:
            if self._batch_status["running"]:
                raise RuntimeError("一括OCRは既に実行中です")
            self._batch_status = {
                "running": True, "completed": 0, "total": total,
                "message": f"0file完了/{total}file中", "xmlPath": None, "errors": [],
            }

        self.save_project(project)
        threading.Thread(target=self._batch_worker, args=(project,), daemon=True).start()
        return self.get_batch_status()

    def get_batch_status(self):
        with self._batch_lock:
            return dict(self._batch_status)

    def _set_progress(self, completed, total, **extra):
        with self._batch_lock:
            self._batch_status.update(
                completed=completed,
                total=total,
                message=f"{completed}file完了/{total}file中",
                **extra,
            )

    def _batch_worker(self, project):
        try:
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            file_id = self._safe_id(self.source_name or "document")
            xml_path = BATCH_DIR / f"{file_id}_{stamp}.xml"
            errors = write_tei_xml(self, project, xml_path)
            with self._batch_lock:
                self._batch_status.update(
                    running=False,
                    message=f"{self._batch_status['completed']}file完了/{self._batch_status['total']}file中",
                    xmlPath=str(xml_path),
                    errors=errors,
                )
        except Exception as error:
            with self._batch_lock:
                self._batch_status.update(running=False, message=f"一括OCR失敗: {error}", errors=[str(error)])

    def _run_ndlocr(self, image_path):
        if not NDLOCR_SCRIPT.exists():
            raise RuntimeError("NDLOCR-Liteが見つかりません。vendor/ndlocr-liteへ配置してください")
        output_dir = Path(tempfile.mkdtemp(prefix="ndlocr_", dir=DATA_DIR))
        command = [sys.executable, str(NDLOCR_SCRIPT), "--sourceimg", str(image_path), "--output", str(output_dir)]
        result = subprocess.run(
            command, cwd=NDLOCR_SCRIPT.parent, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
        )
        if result.returncode:
            raise RuntimeError("NDLOCR-Lite実行失敗: " + result.stderr[-1200:])

        json_files = sorted(output_dir.rglob("*.json"))
        if not json_files:
            raise RuntimeError("行座標を含むJSONが生成されませんでした")
        data = json.loads(json_files[0].read_text(encoding="utf-8"))
        lines = []
        self._collect_lines(data.get("contents", []), lines)
        return [line for line in lines if line["text"].strip()]

    def _collect_lines(self, value, output):
        if isinstance(value, dict):
            text = value.get("text")
            box = value.get("boundingBox")
            is_line = value.get("isTextline")
            if text is not None and box and is_line in (True, "true", "True", 1, None):
                output.append({"text": str(text), "boundingBox": box})
            else:
                for child in value.values():
                    self._collect_lines(child, output)
        elif isinstance(value, list):
            for child in value:
                self._collect_lines(child, output)

    @staticmethod
    def _line_rect(box):
        points = [(float(point[0]), float(point[1])) for point in box if isinstance(point, (list, tuple)) and len(point) >= 2]
        if not points:
            raise ValueError("行のboundingBoxが不正です")
        xs = [point[0] for point in points]
        ys = [point[1] for point in points]
        left, top = round(min(xs)), round(min(ys))
        right, bottom = round(max(xs)), round(max(ys))
        return left, top, max(1, right - left), max(1, bottom - top)

    @staticmethod
    def _safe_id(value):
        cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "_", value).strip("._") or "document"
        return "f_" + cleaned if cleaned[0].isdigit() else cleaned

    @staticmethod
    def _alpha_code(index):
        result = ""
        index += 1
        while index:
            index, remainder = divmod(index - 1, 26)
            result = chr(97 + remainder) + result
        return result

    def open_result_folder(self):
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(BATCH_DIR)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(BATCH_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(BATCH_DIR)])
        return str(BATCH_DIR)


if __name__ == "__main__":
    api = Api()
    webview.create_window(
        "JPG_OCR_by_SS", str(APP_DIR / "frontend" / "index.html"), js_api=api,
        width=1500, height=920, min_size=(1050, 650),
    )
    webview.start(debug=True)
