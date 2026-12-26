# In-memory text buffer
import io
# Passes results safely between threads
import queue
# Runs the scan in the background
import threading
# The GUI library
import tkinter as tk
# Captures print() output
from contextlib import redirect_stdout
# Handles file paths
from pathlib import Path
# Folder picker, pop-ups and themed widgets
from tkinter import filedialog, messagebox, simpledialog, ttk

# Your title logic (engine.py)
import engine

# Try the optional drag-and-drop package
try: 
    # Import its tools
    from tkinterdnd2 import DND_FILES, TkinterDnD
    # Window type that accepts drops
    Base = TkinterDnD.Tk
# Package not installed
except ImportError:
    # Use a normal window, dropping off
    DND_FILES, Base = None, tk.Tk


# The app window, built on Base
class App(Base):
    # Runs once when the app is created
    def __init__(self):
        # Set up the underlying window
        super().__init__()
        # Window title
        self.title("Smart File Renamer")
        # Starting size in pixels
        self.geometry("950x520")
        # No folder yet, no scan running
        self.folder, self.busy = None, False
        # Result queue and cancel signal
        self.events, self.stop = queue.Queue(), threading.Event()
        # Max name length, linked to the number box
        self.length = tk.IntVar(value=45)
        # Default name pattern
        self.pattern = tk.StringVar(value="{unit} - {title}")
        # Two switches, both off
        self.subfolders, self.use_ai = tk.BooleanVar(), tk.BooleanVar()

        # Top bar
        top = ttk.Frame(self, padding=8)
        # Stretch it across the window
        top.pack(fill="x")
        # Folder button
        ttk.Button(top, text="Choose Folder", command=self.choose).pack(side="left")
        # Label
        ttk.Label(top, text="  Max length").pack(side="left")
        # Number box from 15 to 100
        ttk.Spinbox(top, from_=15, to=100, width=5, textvariable=self.length).pack(side="left")
        # Pattern switch, on by default
        self.use_pattern = tk.BooleanVar(value=True)
        # Pattern checkbox
        ttk.Checkbutton(top, text="Pattern", variable=self.use_pattern,
                        # Clicking it updates the controls
                        command=self.update_buttons).pack(side="left", padx=(8, 2))
        # Text box for the pattern
        self.pattern_box = ttk.Entry(top, width=20, textvariable=self.pattern)
        # Place it
        self.pattern_box.pack(side="left")
        # Include subfolders
        ttk.Checkbutton(top, text="Subfolders", variable=self.subfolders).pack(side="left", padx=6)
        # Smart titles checkbox
        ttk.Checkbutton(top, text="Smart titles", variable=self.use_ai,
                        # Ticking it shows a warning
                        command=self.warn_ai).pack(side="left")
        # Scan button
        ttk.Button(top, text="Scan", command=self.scan).pack(side="left", padx=6)

        # Remember top controls so they can be disabled together
        self.settings_widgets = top.winfo_children()
        # Shows the chosen folder
        self.folder_label = ttk.Label(self, text="Folder: none chosen", padding=(8, 0, 8, 6))
        # Place it
        self.folder_label.pack(fill="x")

        # Bottom bar
        bottom = ttk.Frame(self, padding=8)
        # Pin it to the bottom
        bottom.pack(side="bottom", fill="x")
        # Status message
        self.status = ttk.Label(bottom, text="Choose a folder to begin.")
        # Place it on the left
        self.status.pack(side="left")
        # Stores buttons by name
        self.buttons = {}
        # Each button's label and action
        for text, command in (("Rename ticked", self.apply), ("Undo", self.undo),
                              # Last pair in the list
                              ("Cancel scan", self.cancel)):
            # Create the button
            button = ttk.Button(bottom, text=text, command=command)
            # Place from the right
            button.pack(side="right", padx=4)
            # Save it for later
            self.buttons[text] = button
        # Progress bar
        self.bar = ttk.Progressbar(self)
        # Place it above the bottom bar
        self.bar.pack(side="bottom", fill="x", padx=8)

        # Preview table with four columns
        self.table = ttk.Treeview(self, columns=("use", "old", "new", "note"), show="headings")
        # Each column's ID, heading and width
        for column, heading, width in (("use", "Use", 40), ("old", "Current name", 390),
                                       # The other two columns
                                       ("new", "New name (double-click)", 300), ("note", "Note", 180)):
            # Set the heading
            self.table.heading(column, text=heading)
            # Set the width; "use" does not stretch
            self.table.column(column, width=width, stretch=column != "use")
        # Fill the remaining space
        self.table.pack(fill="both", expand=True, padx=8)
        # Single click ticks or unticks
        self.table.bind("<Button-1>", self.toggle)
        # Double-click edits a name
        self.table.bind("<Double-1>", self.edit)
        # Only if dropping is available
        if DND_FILES:
            # Accept dropped files
            self.drop_target_register(DND_FILES)
            # Open the first dropped path
            self.dnd_bind("<<Drop>>", lambda e: self.set_folder(self.tk.splitlist(e.data)[0]))
        # The close button asks first
        self.protocol("WM_DELETE_WINDOW", self.close)
        # Set the starting button states
        self.update_buttons()

    # Enables or grays out controls
    def update_buttons(self):
        
        # Small helper for one widget
        def set_state(widget, on):
            # Turn it on or off
            widget.state(["!disabled" if on else "disabled"])
        # Go through the top controls
        for widget in self.settings_widgets:
            # Skip labels
            if not isinstance(widget, ttk.Label):
                # Disable while scanning
                set_state(widget, not self.busy)
        # Needs the pattern switch on and no scan
        set_state(self.pattern_box, not self.busy and self.use_pattern.get())
        # Is there an undo log in this folder?
        has_log = bool(self.folder) and (self.folder / engine.core.LOG_NAME).exists()
        # Cancel works only during a scan
        set_state(self.buttons["Cancel scan"], self.busy and not self.stop.is_set())
        # Undo needs a log
        set_state(self.buttons["Undo"], not self.busy and has_log)
        # Rename needs rows
        set_state(self.buttons["Rename ticked"], not self.busy and bool(self.table.get_children()))

    # Cancel button
    def cancel(self):
        # Only during a scan, ask first
        if self.busy and messagebox.askyesno(
                # Question shown
                "Cancel scan", "Stop scanning? Files not yet read will be left out.",
                # Warning icon, default answer No
                icon="warning", default="no"):
            # Tell the scan to stop
            self.stop.set()
            # Gray out Cancel
            self.update_buttons()

    # Closing the window
    def close(self):
        # Message while scanning
        message = ("A scan is still running. Close anyway?" if self.busy
                   # Message otherwise
                   else "Close the app? Suggested names not yet applied will be lost.")
        # Ask to confirm
        if messagebox.askyesno("Close", message, icon="warning", default="no"):
            # Stop any scan
            self.stop.set()
            # Close the window
            self.destroy()

    # Smart titles warning
    def warn_ai(self):
        # Only when the box was just ticked
        if self.use_ai.get() and not messagebox.askokcancel(
                # Pop-up title
                "Smart titles warning",
                # Pop-up text
                "Smart titles are a best guess from the page's main words and can be wrong.\n\n"
                # More pop-up text
                "Check every name before renaming.\n\nTurn on Smart titles?",
                # Warning icon
                icon="warning"):
            # Untick if you cancel
            self.use_ai.set(False)

    # Choose Folder button
    def choose(self):
        # Open the picker and pass on the choice
        self.set_folder(filedialog.askdirectory(title="Choose a folder"))

    # Used by both picking and dropping
    def set_folder(self, chosen):
        # Must be a real folder, with no scan running
        if chosen and Path(chosen).is_dir() and not self.busy:
            # Save it
            self.folder = Path(chosen)
            # Show it
            self.folder_label.config(text=f"Folder: {self.folder}")
            # Scan straight away
            self.scan()

    # Starts a scan
    def scan(self):
        # Nothing to do
        if self.busy or not self.folder:
            # Leave
            return
        # Settings may be invalid
        try:
            # Your pattern, or just the title
            pattern = self.pattern.get() if self.use_pattern.get() else "{title}"
            # Bundle the three settings
            settings = (pattern, self.length.get(), self.use_ai.get())
        # The number box holds text
        except tk.TclError:
            # Show the error
            return messagebox.showerror("Settings", "Max length must be a number.")
        # The pattern needs a title
        if "{title}" not in settings[0]:
            # Show the error
            return messagebox.showerror("Settings", "The pattern must contain {title}.")
        # Clear old rows
        self.table.delete(*self.table.get_children())
        # Reset cancel
        self.stop.clear()
        # Mark as scanning
        self.busy = True
        # Lock the settings
        self.update_buttons()
        # Inputs for the background job
        args = (self.folder, self.subfolders.get(), settings)
        # Start it; daemon means it won't keep the app open
        threading.Thread(target=self.work, args=args, daemon=True).start()
        # Start checking for results
        self.poll()

    # Background thread: never touches the window
    def work(self, folder, subfolders, settings):
        # Catch errors affecting the whole scan
        try:
            # Files to read, and names already used
            files, taken = engine.list_files(folder, subfolders), set()
            # Count from 1
            for i, path in enumerate(files, 1):
                # Was cancel pressed?
                if self.stop.is_set():
                    # Stop the loop
                    break
                # Report progress
                self.events.put(("progress", i, len(files)))
                # Name relative to the folder
                old = str(path.relative_to(folder))
                # Catch errors for this one file
                try:
                    # Ask the engine for a name
                    name, note = engine.suggest(path, *settings)
                    # Add (2), (3) if needed
                    new = engine.unique(folder, old, name, taken) if name else ""
                # This file failed
                except Exception as e:
                    # Record why
                    new, note = "", f"error: {e}"
                # Tick only if the name changes
                use = "☑" if new and new != old else "☐"
                # Send the table row
                self.events.put(("row", (use, old, new, note)))
        # The whole scan failed
        except Exception as e:
            # Report it
            self.events.put(("error", str(e)))
        # Signal the end
        self.events.put(("done",))

    # Main thread: shows results
    def poll(self):
        # Handle every waiting message
        while not self.events.empty():
            # Split message type from its contents
            kind, *data = self.events.get()
            # Progress message
            if kind == "progress":
                # Move the bar
                self.bar.config(value=data[0], maximum=data[1])
                # Update the text
                self.status.config(text=f"Reading file {data[0]} of {data[1]}")
            # A finished file
            elif kind == "row":
                # Add it to the table
                self.table.insert("", "end", values=data[0])
            # A scan error
            elif kind == "error":
                # Show it
                messagebox.showerror("Error", data[0])
            # The "done" message
            else:
                # Scan finished
                self.busy = False
                # Unlock the controls
                self.update_buttons()
                # Show the file count
                self.status.config(text=f"Finished: {len(self.table.get_children())} file(s).")
                # Stop polling
                return
        # Check again in 100 ms
        self.after(100, self.poll)

    # Handles a single click
    def toggle(self, event):
        # Which row was clicked
        row = self.table.identify_row(event.y)
        # Only the Use column, and only with a new name
        if row and self.table.identify_column(event.x) == "#1" and self.table.set(row, "new"):
            # Switch the tick
            self.table.set(row, "use", "☐" if self.table.set(row, "use") == "☑" else "☑")

    # Handles a double-click
    def edit(self, event):
        # Which row
        row = self.table.identify_row(event.y)
        # Ignore empty space, scanning, or the Use column
        if not row or self.busy or self.table.identify_column(event.x) == "#1":
            # Leave
            return
        # Original path
        old = Path(self.table.set(row, "old"))
        # Suggested name, or the original
        current = Path(self.table.set(row, "new") or old)
        # Ask for a new name
        text = simpledialog.askstring("Edit name", "New name (without extension):",
                                      # Box is prefilled
                                      initialvalue=current.stem, parent=self)
        # Manual names may be up to 100 characters
        engine.core.MAX_LEN = 100
        # Remove invalid characters
        name = engine.core.safe_name(text or "")
        # Only if something is left
        if name:
            # Keep the folder and extension
            self.table.set(row, "new", str(old.with_name(name + old.suffix)))
            # Tick the row
            self.table.set(row, "use", "☑")

    # Rename ticked button
    def apply(self):
        # Not during a scan
        if self.busy:
            # Leave
            return
        # Read every row
        rows = [self.table.set(r) for r in self.table.get_children()]
        # Rename list and used names
        plan, taken = [], set()
        # Check each row
        for r in rows:
            # Ticked and actually changed
            if r["use"] == "☑" and r["new"] != r["old"]:
                # Recheck for clashes
                new = engine.unique(self.folder, r["old"], Path(r["new"]).name, taken)
                # Add (old, new)
                plan.append((r["old"], new))
        # Confirm with the user
        if plan and messagebox.askyesno("Confirm", f"Rename {len(plan)} file(s)?"):
            # Do the rename
            self.report(engine.core.rename, self.folder, plan)

    # Undo button
    def undo(self):
        # Needs a folder, no scan, and a yes
        if self.folder and not self.busy and messagebox.askyesno(
                # Question shown
                "Undo", "Undo the last rename? Files will get their previous names back.",
                # Default answer No
                icon="warning", default="no"):
            # Undo the last batch
            self.report(engine.core.undo, self.folder)

    # Runs rename or undo and shows the outcome
    def report(self, action, *args):
        # Buffer for messages
        log = io.StringIO()
        # The action may fail
        try:
            # Collect print() output
            with redirect_stdout(log):
                # Run it
                action(*args)
        # If it failed
        except Exception as e:
            # Record the error
            log.write(str(e))
        # Clear the old preview
        self.table.delete(*self.table.get_children())
        # Refresh the buttons
        self.update_buttons()
        # Show messages, or "Done."
        messagebox.showinfo("Result", log.getvalue() or "Done.")


# Only when this file is run directly
if __name__ == "__main__":
    # Open the window and wait for clicks
    App().mainloop()