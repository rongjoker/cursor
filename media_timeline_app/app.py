from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Flask, abort, jsonify, render_template, request, send_file, session
from PIL import Image, ImageOps

app = Flask(__name__)
app.secret_key = "media-timeline-local-secret"

BASE_DIR = Path(__file__).resolve().parent
CACHE_DIR = BASE_DIR / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".avi", ".mkv", ".m4v"}


def format_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M:%S")


def get_selected_root() -> Path | None:
    root = session.get("selected_root")
    return Path(root) if root else None


def validate_and_resolve(path_value: str, root: Path) -> Path:
    target = Path(path_value).resolve()
    try:
        target.relative_to(root)
    except ValueError as error:
        raise ValueError("路径超出已选根目录范围") from error
    return target


def classify_file(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return "file"


def scan_directory(directory: Path, root: Path) -> list[dict[str, Any]]:
    timeline: list[dict[str, Any]] = []
    for entry in os.scandir(directory):
        entry_path = Path(entry.path)
        stats = entry.stat()
        created_at = stats.st_ctime
        item_type = "folder" if entry.is_dir() else classify_file(entry_path)
        relative_path = entry_path.relative_to(root).as_posix()
        timeline.append(
            {
                "name": entry.name,
                "type": item_type,
                "created_at": created_at,
                "created_at_text": format_time(created_at),
                "relative_path": relative_path,
                "size": stats.st_size,
            }
        )
    timeline.sort(key=lambda item: item["created_at"], reverse=True)
    return timeline


@app.route("/", methods=["GET", "POST"])
def index():
    error = None
    current_directory = None
    timeline: list[dict[str, Any]] = []

    if request.method == "POST":
        selected_root = request.form.get("selected_root", "").strip()
        if not selected_root:
            error = "请输入有效目录路径"
        else:
            selected_path = Path(selected_root).resolve()
            if not selected_path.exists() or not selected_path.is_dir():
                error = "目录不存在，或不是一个有效文件夹"
            else:
                session["selected_root"] = str(selected_path)

    root = get_selected_root()
    if root:
        relative = request.args.get("path", "").strip()
        target_dir = root
        try:
            if relative:
                target_dir = validate_and_resolve(str(root / Path(relative)), root)
            current_directory = target_dir
            timeline = scan_directory(target_dir, root)
        except (ValueError, FileNotFoundError, PermissionError):
            error = "无法访问该目录，请检查路径和权限"

    return render_template(
        "index.html",
        error=error,
        selected_root=str(root) if root else "",
        current_directory=str(current_directory) if current_directory else "",
        timeline=timeline,
        current_relative=request.args.get("path", "").strip(),
    )


@app.route("/media")
def media():
    root = get_selected_root()
    if not root:
        abort(404)
    relative = request.args.get("path", "")
    if not relative:
        abort(404)
    try:
        target = validate_and_resolve(str(root / Path(relative)), root)
    except ValueError:
        abort(403)

    if not target.exists() or target.is_dir():
        abort(404)
    return send_file(target)


@app.route("/thumbnail")
def thumbnail():
    root = get_selected_root()
    if not root:
        abort(404)
    relative = request.args.get("path", "")
    if not relative:
        abort(404)

    try:
        target = validate_and_resolve(str(root / Path(relative)), root)
    except ValueError:
        abort(403)

    if not target.exists() or target.suffix.lower() not in IMAGE_EXTENSIONS:
        abort(404)

    cache_key = hashlib.md5(str(target).encode("utf-8"), usedforsecurity=False).hexdigest()
    cached_thumbnail = CACHE_DIR / f"{cache_key}.jpg"
    source_mtime = int(target.stat().st_mtime)

    if cached_thumbnail.exists() and int(cached_thumbnail.stat().st_mtime) >= source_mtime:
        return send_file(cached_thumbnail, mimetype="image/jpeg")

    with Image.open(target) as img:
        corrected = ImageOps.exif_transpose(img)
        corrected.thumbnail((280, 280))
        corrected.convert("RGB").save(cached_thumbnail, format="JPEG", quality=85)

    os.utime(cached_thumbnail, (source_mtime, source_mtime))
    return send_file(cached_thumbnail, mimetype="image/jpeg")


@app.route("/browse-folder", methods=["POST"])
def browse_folder():
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception:
        return jsonify({"ok": False, "message": "当前环境不支持系统文件夹选择框"}), 500

    root_window = tk.Tk()
    root_window.withdraw()
    root_window.attributes("-topmost", True)
    selected = filedialog.askdirectory(title="请选择媒体根目录")
    root_window.destroy()

    if not selected:
        return jsonify({"ok": False, "message": "未选择目录"}), 200
    return jsonify({"ok": True, "path": selected}), 200


if __name__ == "__main__":
    app.run(debug=True, port=5000)
