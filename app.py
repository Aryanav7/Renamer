"""Smart File Renamer window. Keep beside engine.py and NewRenamer.py."""
import io
import queue
import threading
import tkinter as tk
from contextlib import redirect_stdout
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import engine

try:  # optional drag and drop
    from tkinterdnd2 import DND_FILES, TkinterDnD
    Base = TkinterDnD.Tk
except ImportError:
    DND_FILES, Base = None, tk.Tk


class App(Base):
    def __init__(self):
        super().__init__()
        self.title("Smart File Renamer")
        self.geometry("950x520")
        self.folder, self.busy = None, False
        self.events, self.stop = queue.Queue(), threading.Event()
        self.length = tk.IntVar(value=45)
        self.pattern = tk.StringVar(value="{unit} - {title}")
        self.subfolders, self.use_ai = tk.BooleanVar(), tk.BooleanVar()

        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        ttk.Button(top, text="Choose Folder", command=self.choose).pack(side="left")
        ttk.Label(top, text="  Max length").pack(side="left")
        ttk.Spinbox(top, from_=15, to=100, width=5, textvariable=self.length).pack(side="left")
        self.use_pattern = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Pattern", variable=self.use_pattern,
                        command=self.update_buttons).pack(side="left", padx=(8, 2))
        self.pattern_box = ttk.Entry(top, width=20, textvariable=self.pattern)
        self.pattern_box.pack(side="left")
        ttk.Checkbutton(top, text="Subfolders", variable=self.subfolders).pack(side="left", padx=6)
        ttk.Checkbutton(top, text="AI titles", variable=self.use_ai,
                        command=self.warn_ai).pack(side="left")
        ttk.Button(top, text="Scan", command=self.scan).pack(side="left", padx=6)

        self.settings_widgets = top.winfo_children()
        self.folder_label = ttk.Label(self, text="Folder: none chosen", padding=(8, 0, 8, 6))
        self.folder_label.pack(fill="x")

        bottom = ttk.Frame(self, padding=8)
        bottom.pack(side="bottom", fill="x")
        self.status = ttk.Label(bottom, text="Choose a folder to begin.")
        self.status.pack(side="left")
        self.buttons = {}
        for text, command in (("Rename ticked", self.apply), ("Undo", self.undo),
                              ("Cancel scan", self.cancel)):
            button = ttk.Button(bottom, text=text, command=command)
            button.pack(side="right", padx=4)
            self.buttons[text] = button
        self.bar = ttk.Progressbar(self)
        self.bar.pack(side="bottom", fill="x", padx=8)

        self.table = ttk.Treeview(self, columns=("use", "old", "new", "note"), show="headings")
        for column, heading, width in (("use", "Use", 40), ("old", "Current name", 390),
                                       ("new", "New name (double-click)", 300), ("note", "Note", 180)):
            self.table.heading(column, text=heading)
            self.table.column(column, width=width, stretch=column != "use")
        self.table.pack(fill="both", expand=True, padx=8)
        self.table.bind("<Button-1>", self.toggle)
        self.table.bind("<Double-1>", self.edit)
        if DND_FILES:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", lambda e: self.set_folder(self.tk.splitlist(e.data)[0]))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.update_buttons()

    def update_buttons(self):
        """Gray out whatever can't be used right now."""
        def set_state(widget, on):
            widget.state(["!disabled" if on else "disabled"])
        for widget in self.settings_widgets:
            if not isinstance(widget, ttk.Label):
                set_state(widget, not self.busy)
        set_state(self.pattern_box, not self.busy and self.use_pattern.get())
        has_log = bool(self.folder) and (self.folder / engine.core.LOG_NAME).exists()
        set_state(self.buttons["Cancel scan"], self.busy and not self.stop.is_set())
        set_state(self.buttons["Undo"], not self.busy and has_log)
        set_state(self.buttons["Rename ticked"], not self.busy and bool(self.table.get_children()))

    def cancel(self):
        if self.busy and messagebox.askyesno(
                "Cancel scan", "Stop scanning? Files not yet read will be left out.",
                icon="warning", default="no"):
            self.stop.set()
            self.update_buttons()

    def close(self):
        message = ("A scan is still running. Close anyway?" if self.busy
                   else "Close the app? Suggested names not yet applied will be lost.")
        if messagebox.askyesno("Close", message, icon="warning", default="no"):
            self.stop.set()
            self.destroy()

    def warn_ai(self):
        if self.use_ai.get() and not messagebox.askokcancel(
                "AI titles warning",
                "AI titles can be wrong or made up. Check every name before renaming.\n\n"
                "Scanning will also be slower. Ollama must be running.\n\nTurn on AI titles?",
                icon="warning"):
            self.use_ai.set(False)

    def choose(self):
        self.set_folder(filedialog.askdirectory(title="Choose a folder"))

    def set_folder(self, chosen):
        if chosen and Path(chosen).is_dir() and not self.busy:
            self.folder = Path(chosen)
            self.folder_label.config(text=f"Folder: {self.folder}")
            self.scan()

    def scan(self):
        if self.busy or not self.folder:
            return
        try:
            pattern = self.pattern.get() if self.use_pattern.get() else "{title}"
            settings = (pattern, self.length.get(), self.use_ai.get())
        except tk.TclError:
            return messagebox.showerror("Settings", "Max length must be a number.")
        if "{title}" not in settings[0]:
            return messagebox.showerror("Settings", "The pattern must contain {title}.")
        self.table.delete(*self.table.get_children())
        self.stop.clear()
        self.busy = True
        self.update_buttons()
        args = (self.folder, self.subfolders.get(), settings)
        threading.Thread(target=self.work, args=args, daemon=True).start()
        self.poll()

    def work(self, folder, subfolders, settings):
        try:
            files, taken = engine.list_files(folder, subfolders), set()
            for i, path in enumerate(files, 1):
                if self.stop.is_set():
                    break
                self.events.put(("progress", i, len(files)))
                old = str(path.relative_to(folder))
                try:
                    name, note = engine.suggest(path, *settings)
                    new = engine.unique(folder, old, name, taken) if name else ""
                except Exception as e:
                    new, note = "", f"error: {e}"
                use = "☑" if new and new != old else "☐"
                self.events.put(("row", (use, old, new, note)))
        except Exception as e:
            self.events.put(("error", str(e)))
        self.events.put(("done",))

    def poll(self):
        while not self.events.empty():
            kind, *data = self.events.get()
            if kind == "progress":
                self.bar.config(value=data[0], maximum=data[1])
                self.status.config(text=f"Reading file {data[0]} of {data[1]}")
            elif kind == "row":
                self.table.insert("", "end", values=data[0])
            elif kind == "error":
                messagebox.showerror("Error", data[0])
            else:
                self.busy = False
                self.update_buttons()
                self.status.config(text=f"Finished: {len(self.table.get_children())} file(s).")
                return
        self.after(100, self.poll)

    def toggle(self, event):
        row = self.table.identify_row(event.y)
        if row and self.table.identify_column(event.x) == "#1" and self.table.set(row, "new"):
            self.table.set(row, "use", "☐" if self.table.set(row, "use") == "☑" else "☑")

    def edit(self, event):
        row = self.table.identify_row(event.y)
        if not row or self.busy or self.table.identify_column(event.x) == "#1":
            return
        old = Path(self.table.set(row, "old"))
        current = Path(self.table.set(row, "new") or old)
        text = simpledialog.askstring("Edit name", "New name (without extension):",
                                      initialvalue=current.stem, parent=self)
        engine.core.MAX_LEN = 100
        name = engine.core.safe_name(text or "")
        if name:
            self.table.set(row, "new", str(old.with_name(name + old.suffix)))
            self.table.set(row, "use", "☑")

    def apply(self):
        if self.busy:
            return
        rows = [self.table.set(r) for r in self.table.get_children()]
        plan, taken = [], set()
        for r in rows:
            if r["use"] == "☑" and r["new"] != r["old"]:
                new = engine.unique(self.folder, r["old"], Path(r["new"]).name, taken)
                plan.append((r["old"], new))
        if plan and messagebox.askyesno("Confirm", f"Rename {len(plan)} file(s)?"):
            self.report(engine.core.rename, self.folder, plan)

    def undo(self):
        if self.folder and not self.busy and messagebox.askyesno(
                "Undo", "Undo the last rename? Files will get their previous names back.",
                icon="warning", default="no"):
            self.report(engine.core.undo, self.folder)

    def report(self, action, *args):
        log = io.StringIO()
        try:
            with redirect_stdout(log):
                action(*args)
        except Exception as e:
            log.write(str(e))
        self.table.delete(*self.table.get_children())
        self.update_buttons()
        messagebox.showinfo("Result", log.getvalue() or "Done.")


if __name__ == "__main__":
    App().mainloop()
