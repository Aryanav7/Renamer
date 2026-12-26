"""Scanning and title logic. Keep beside NewRenamer.py."""
import os
import re
import sys
from collections import Counter
from pathlib import Path

import NewRenamer as core

IMAGES = {".jpg", ".jpeg", ".png"}
TYPES = set(core.READERS) | IMAGES
STOP = set("the and for are with that this from what how why who can will into about "
           "important introduction meaning definition unit notes chapter page their they "
           "your you its has have was were not but also such these those".split())

# In the .exe, the OCR language data is packed inside the app
if getattr(sys, "frozen", False):
    os.environ["TESSDATA_PREFIX"] = str(Path(sys._MEIPASS) / "tessdata")


def page_text(path):
    """Text from the start of a file, using OCR for scans and images."""
    ext = path.suffix.lower()
    if ext == ".pdf" or ext in IMAGES:
        import pymupdf
        doc = pymupdf.open(path)
        if ext in IMAGES:
            doc = pymupdf.open("pdf", doc.convert_to_pdf())
        with doc:
            page = doc[0]
            text = page.get_text(sort=True)
            if ext in IMAGES or not core.heading_from_lines(text):
                tp = page.get_textpage_ocr(dpi=300, full=True)
                text = page.get_text(textpage=tp, sort=True)
        return text
    if ext == ".docx":
        from docx import Document
        return "\n".join(p.text for p in Document(path).paragraphs[:40])
    if ext == ".pptx":
        from pptx import Presentation
        slides = list(Presentation(path).slides)[:2]
        return "\n".join(s.text_frame.text for sl in slides for s in sl.shapes if s.has_text_frame)
    return path.read_text(encoding="utf-8-sig", errors="ignore")[:3000]


def smart_title(text, max_len):
    """Offline pick: the heading-like line that best matches the page's main words."""
    def words(line):
        return [w for w in re.findall(r"[a-z]{3,}", line.lower()) if w not in STOP]

    count, best, best_score = Counter(words(text)), None, 0
    lines = [" ".join(l.split()) for l in text.splitlines()]
    for position, line in enumerate(lines[:30]):
        line = re.sub(r"^(\d+(\.\d+)*[.)]|\d+(\.\d+)+)\s+", "", line)
        keys = words(line)
        if (not core.good(line) or not keys or "@" in line or len(line.split()) > 12
                or line.endswith((".", "?", "!", ";")) or re.match(r"(ID|Creator)\b", line, re.I)):
            continue
        score = sum(count[w] for w in keys) / (len(keys) + 1) / (1 + position / 8)
        if len(line) > max_len:
            score *= 0.7
        if score > best_score:
            best, best_score = line, score
    return best


def rule_title(path, text):
    if path.suffix.lower() == ".pdf" or path.suffix.lower() in IMAGES:
        return core.heading_from_lines(text)
    return core.READERS[path.suffix.lower()](path)


def list_files(folder, subfolders):
    found = folder.rglob("*") if subfolders else folder.iterdir()
    return sorted(
        p for p in found
        if p.is_file() and p.suffix.lower() in TYPES and not p.name.startswith("~$")
        and not any(part.startswith(".") for part in p.relative_to(folder).parts))


def suggest(path, pattern, max_len, use_ai):
    """Return (new file name or None, note)."""
    text, note, title = page_text(path), "", None
    core.MAX_LEN = max_len
    if use_ai and text.strip():
        title = smart_title(text, max_len)
    title = title or rule_title(path, text)
    if not title:
        return None, "no title found"
    unit = re.match(r"unit\s*\d+", path.stem, re.I)
    if unit:
        title = re.sub(r"^unit\s*\d+\s*[-:]*\s*", "", title, flags=re.I)
    title = re.sub(r"^(\d+(\.\d+)*[.)]|\d+(\.\d+)+)\s+", "", title)  # drop "2." or "1.2"
    title = pattern.replace("{unit}", unit.group() if unit else "").replace("{title}", title)
    title = title.strip(" -_:")
    name = core.safe_name(title)
    return (name + path.suffix if name else None), note


def unique(folder, old, name, taken):
    """Add (2), (3)... so that nothing is overwritten."""
    source = folder / old
    target, n = source.with_name(name), 2
    while str(target).lower() != str(source).lower() and (
            target.exists() or str(target).lower() in taken):
        target, n = source.with_name(f"{Path(name).stem} ({n}){source.suffix}"), n + 1
    taken.add(str(target).lower())
    return str(target.relative_to(folder))
