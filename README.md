# Smart File Renamer

Renames files in a folder using the title found inside each file. It supports PDF, Word, PowerPoint, text, Markdown and image files (Windows).

## Download
Get `SmartRenamer.exe` from the **Releases** section of this page and double-click it. Python is not needed.

Windows may warn about an unknown publisher. Choose **More info → Run anyway** only if you downloaded it from this page.

## Extra setup
**Scanned PDFs and images** need Tesseract OCR:
1. Install it (search "Tesseract UB Mannheim installer") in the default location.
2. In PowerShell, run `setx TESSDATA_PREFIX "C:\Program Files\Tesseract-OCR\tessdata"`
3. Restart your computer.

**AI titles** (optional) need [Ollama](https://ollama.com/download). Then run `ollama pull llama3.2`.

## How to use
1. Click **Choose Folder**.
2. Check the new names. Double-click to edit, or untick a file to skip it.
3. Click **Rename ticked**. Use **Undo** to restore the last rename.

Try it on a copy of your folder first. Suggested names can be wrong.

## Run from source
```
pip install pymupdf python-docx python-pptx tkinterdnd2
python app.py
```
