import json
import re
import sys
from pathlib import Path

LOG_NAME = ".rename_log.json"
MAX_LEN = 45
JUNK = re.compile(r"^(untitled.*|document\d*|presentation\d*|slide\s*\d+|microsoft word.*|page \d+|\d+)$", re.I)
RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{i}" for p in ("COM", "LPT") for i in range(1, 10)}


def good(text):
    """Return tidied text if it looks like a title, else None."""
    text = " ".join((text or "").split())
    if len(text) < 3 or JUNK.match(text) or not any(c.isalpha() for c in text):
        return None
    return text


def first_good(lines):
    return next((t for t in map(good, lines) if t), None)


def largest_line(page, textpage=None):
    lines = []  # (font size, text)
    for block in page.get_text("dict", textpage=textpage)["blocks"]:
        for line in block.get("lines", []):
            text = good("".join(s["text"] for s in line["spans"]))
            if text:
                lines.append((round(max(s["size"] for s in line["spans"])), text))
    if not lines:
        return None
    biggest = max(size for size, _ in lines)
    # join a title that wraps over up to 3 lines
    return " ".join([t for s, t in lines if s == biggest][:3])


def heading_from_lines(text):
    """First heading on the page, skipping ID, creator and email lines."""
    lines = [" ".join(l.split()) for l in text.splitlines()]
    lines = [l for l in lines if good(l) and "@" not in l
             and not re.match(r"(ID\b|Creator\b)", l, re.I)]
    if not lines:
        return None
    title = lines[0]
    for nxt in lines[1:3]:
        if not re.search(r"(,|&|:|-|\band|\bof)$", title):
            break
        title += " " + nxt
    return title


def title_from_pdf(path):
    import pymupdf
    with pymupdf.open(path) as doc:
        if not doc.page_count:
            return None
        page = doc[0]
        title = heading_from_lines(page.get_text(sort=True))
        if not title:  # probably a scanned page, so read it with OCR
            tp = page.get_textpage_ocr(dpi=300, full=True)
            title = heading_from_lines(page.get_text(textpage=tp, sort=True))
        return title


def title_from_docx(path):
    from docx import Document
    doc = Document(path)
    for p in doc.paragraphs:
        if p.style.name in ("Title", "Heading 1") and good(p.text):
            return good(p.text)
    return first_good(p.text for p in doc.paragraphs) or good(doc.core_properties.title)


def title_from_pptx(path):
    from pptx import Presentation
    slides = Presentation(path).slides
    if not len(slides):
        return None
    first = slides[0]
    if first.shapes.title is not None and good(first.shapes.title.text):
        return good(first.shapes.title.text)
    return first_good(s.text_frame.text for s in first.shapes if s.has_text_frame)


def title_from_text(path):
    with open(path, encoding="utf-8-sig", errors="ignore") as f:
        lines = f.read(5000).splitlines()
    return first_good(line.lstrip("# ") for line in lines)


READERS = {
    ".pdf": title_from_pdf,
    ".docx": title_from_docx,
    ".pptx": title_from_pptx,
    ".txt": title_from_text,
    ".md": title_from_text,
}


def safe_name(title):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)
    name = " ".join(name.split())
    if len(name) > MAX_LEN:
        cut = name[:MAX_LEN + 1]
        if "," in cut:  # keep only complete topics
            name = cut.rsplit(",", 1)[0]
        elif " " in cut:  # otherwise keep complete words
            name = cut.rsplit(" ", 1)[0]
        else:
            name = cut[:MAX_LEN]
    name = re.sub(r"(\s+(and|or|of|the|to))+$", "", name.strip(" .,&-"), flags=re.I)
    name = name.strip(" .,&-")
    if name.split(".")[0].upper() in RESERVED:
        name = "_" + name
    return name


def make_plan(folder):
    plan, taken = [], {p.name.lower() for p in folder.iterdir()}
    for path in sorted(folder.iterdir()):
        reader = READERS.get(path.suffix.lower())
        if not path.is_file() or not reader or path.name.startswith(("~$", ".")):
            continue
        try:
            name = safe_name(reader(path) or "")
        except Exception as e:
            print(f"SKIP  {path.name}: could not read ({e})")
            continue
        if not name:
            print(f"SKIP  {path.name}: no title found")
            continue
        unit = re.match(r"unit\s*\d+", path.stem, re.I)
        if unit and not name.lower().startswith("unit"):
            name = safe_name(f"{unit.group()} - {name}")
        new, n = name + path.suffix, 2
        while new.lower() != path.name.lower() and new.lower() in taken:
            new, n = f"{name} ({n}){path.suffix}", n + 1
        if new != path.name:
            taken.add(new.lower())
            plan.append((path.name, new))
    return plan


def rename(folder, plan):
    log = folder / LOG_NAME
    history = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
    history.append([])
    for old, new in plan:
        try:
            (folder / old).rename(folder / new)
        except OSError as e:
            print(f"FAILED  {old}: {e}")
            continue
        history[-1].append([old, new])
        log.write_text(json.dumps(history, indent=2), encoding="utf-8")


def undo(folder):
    log = folder / LOG_NAME
    history = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
    if not history:
        print("Nothing to undo.")
        return
    left = []
    for old, new in reversed(history.pop()):
        src, dst = folder / new, folder / old
        if src.exists() and (not dst.exists() or old.lower() == new.lower()):
            src.rename(dst)
            print(f"{new}  ->  {old}")
        else:
            print(f"SKIP  {new}: cannot restore")
            left.insert(0, [old, new])
    if left:
        history.append(left)
    log.write_text(json.dumps(history, indent=2), encoding="utf-8")


def pick_folder():
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    chosen = filedialog.askdirectory(title="Choose a folder")
    root.destroy()
    return chosen


def main():
    args = [a for a in sys.argv[1:] if a != "--undo"]
    chosen = args[0] if args else pick_folder()
    if not chosen or not Path(chosen).is_dir():
        sys.exit("No valid folder chosen.")
    folder = Path(chosen)
    if "--undo" in sys.argv:
        return undo(folder)
    plan = make_plan(folder)
    if not plan:
        return print("Nothing to rename.")
    for old, new in plan:
        print(f"{old}  ->  {new}")
    if input(f"\nRename {len(plan)} file(s)? (y/n): ").strip().lower() == "y":
        rename(folder, plan)
        print("Done.")


if __name__ == "__main__":
    main()