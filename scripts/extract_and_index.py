import csv
import io
import json
import os
import sys
import urllib.parse
import zipfile
from pathlib import Path
from PIL import Image

OUTPUT_DIR = Path("extracted")
IMAGE_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".webp", ".gif",
    ".bmp", ".tiff", ".tif", ".svg", ".avif", ".ico"
}
JUNK_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}

REPO = os.environ.get("GITHUB_REPOSITORY", "USERNAME/REPO")
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")
RAW_BASE = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"


def is_junk(entry_name: str) -> bool:
    parts = Path(entry_name).parts
    if any(p == "__MACOSX" or p.startswith("._") for p in parts):
        return True
    if Path(entry_name).name.lower() in JUNK_NAMES:
        return True
    return False


def detect_format(data: bytes, ext: str) -> tuple[str, str]:
    if ext == ".svg" or b"<svg" in data[:500].lower():
        return "SVG", "Vector"
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = img.format or ext.lstrip(".").upper()
            res = f"{img.width}x{img.height}"
            return fmt, res
    except Exception:
        return ext.lstrip(".").upper() or "UNKNOWN", "N/A"


def process_nested_zip(zip_bytes: bytes, category_name: str, records: list):
    category_dir = OUTPUT_DIR / category_name
    category_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as nzf:
        for info in nzf.infolist():
            if info.is_dir() or is_junk(info.filename):
                continue

            ext = Path(info.filename).suffix.lower()
            if ext not in IMAGE_EXTENSIONS:
                continue

            rel_inner = Path(*[p for p in Path(info.filename).parts if p not in ("", ".", "..")])
            target_file = category_dir / rel_inner

            data = nzf.read(info.filename)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            with open(target_file, "wb") as f:
                f.write(data)

            fmt, res = detect_format(data, ext)
            rel_repo_path = target_file.as_posix()
            encoded_path = urllib.parse.quote(rel_repo_path, safe="/")

            records.append({
                "category_folder": category_name,
                "image_name": target_file.name,
                "folder_path": rel_repo_path,
                "extension": ext,
                "verified_format": fmt,
                "resolution": res,
                "size_kb": round(len(data) / 1024, 2),
                "direct_image_url": f"{RAW_BASE}/{encoded_path}",
            })


def find_all_zips() -> list[Path]:
    zips = []
    # Root (.) এবং uploads/ ফোল্ডার—উভয় জায়গায় .zip খুঁজবে
    search_dirs = [Path("."), Path("uploads")]
    for d in search_dirs:
        if d.exists() and d.is_dir():
            for p in d.iterdir():
                if p.is_file() and p.suffix.lower() == ".zip":
                    zips.append(p)
    return sorted(set(zips))


def main():
    zip_files = find_all_zips()
    print(f"Found ZIP files: {[str(z) for z in zip_files]}")

    if not zip_files:
        print("ERROR: Root বা uploads/ কোনো ফোল্ডারেই .zip ফাইল পাওয়া যায়নি!")
        print("Current root files:", [p.name for p in Path(".").iterdir()])
        sys.exit(1)

    records = []

    for main_zip in zip_files:
        print(f"Processing: {main_zip} (Size: {main_zip.stat().st_size} bytes)")
        if not zipfile.is_zipfile(main_zip):
            print(f"ERROR: {main_zip} সঠিক ZIP ফাইল নয় (Git LFS বা আপলোড সমস্যা হতে পারে)।")
            sys.exit(1)

        with zipfile.ZipFile(main_zip, "r") as zf:
            for info in zf.infolist():
                if info.is_dir() or is_junk(info.filename):
                    continue

                inner_path = Path(info.filename)
                ext = inner_path.suffix.lower()

                if ext == ".zip":
                    category_name = inner_path.stem
                    print(f"  -> Extracting nested ZIP: {inner_path.name} -> {OUTPUT_DIR / category_name}/")
                    nested_bytes = zf.read(info.filename)
                    process_nested_zip(nested_bytes, category_name, records)

                elif ext in IMAGE_EXTENSIONS:
                    category_name = main_zip.stem
                    rel_inner = Path(*[p for p in inner_path.parts if p not in ("", ".", "..")])
                    target_file = OUTPUT_DIR / category_name / rel_inner
                    data = zf.read(info.filename)
                    target_file.parent.mkdir(parents=True, exist_ok=True)
                    with open(target_file, "wb") as f:
                        f.write(data)

                    fmt, res = detect_format(data, ext)
                    rel_repo_path = target_file.as_posix()
                    encoded_path = urllib.parse.quote(rel_repo_path, safe="/")
                    records.append({
                        "category_folder": category_name,
                        "image_name": target_file.name,
                        "folder_path": rel_repo_path,
                        "extension": ext,
                        "verified_format": fmt,
                        "resolution": res,
                        "size_kb": round(len(data) / 1024, 2),
                        "direct_image_url": f"{RAW_BASE}/{encoded_path}",
                    })

    if not records:
        print("ERROR: ZIP ফাইলের ভেতর কোনো ছবি পাওয়া যায়নি!")
        sys.exit(1)

    with open("index.csv", "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0].keys()))
        writer.writeheader()
        writer.writerows(records)

    with open("index.json", "w", encoding="utf-8") as f:
        json.dump(records, f, indent=2, ensure_ascii=False)

    with open("INDEX.md", "w", encoding="utf-8") as f:
        f.write(f"# Extracted Image Index (মোট ছবি: {len(records)})\n\n")
        f.write("| Category Folder | Image Name | Format | Resolution | Folder Path | Direct Image URL |\n")
        f.write("| :--- | :--- | :---: | :---: | :--- | :--- |\n")
        for r in records:
            f.write(
                f"| `{r['category_folder']}` | `{r['image_name']}` | {r['verified_format']} | "
                f"{r['resolution']} | `{r['folder_path']}` | [Direct Link]({r['direct_image_url']}) |\n"
            )

    print(f"SUCCESS: মোট {len(records)}টি ছবি এক্সট্র্যাক্ট ও ইনডেক্স করা হয়েছে।")


if __name__ == "__main__":
    main()
