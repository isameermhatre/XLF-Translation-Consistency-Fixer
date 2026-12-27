"""XLF Translation Consistency Fixer

Review repeated source strings with differing targets, choose one target per group,
and copy its exact XML content into the other matching target elements.
Uses only Python's standard library.
"""

import os
import re
import html
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from xml.parsers import expat
from collections import defaultdict

APP_TITLE = "XLF Translation Consistency Fixer"


def local_name(expat_name):
    """Return the local part of an Expat namespace-expanded element name."""
    return expat_name.rsplit("}", 1)[-1] if "}" in expat_name else expat_name.split(":")[-1]


def tag_end(data, start):
    """Find the end of an XML start tag, respecting quoted '>' characters."""
    quote = None
    i = start
    while i < len(data):
        ch = data[i]
        if quote:
            if ch == quote:
                quote = None
        elif ch in (34, 39):
            quote = ch
        elif ch == 62:  # >
            return i + 1
        i += 1
    raise ValueError("Could not find the end of an XML start tag.")


def decode_xml_bytes(data):
    """Decode XML bytes using the BOM/XML declaration when available."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    declaration = re.match(br"\s*<\?xml[^>]*encoding=[\"']([^\"']+)[\"']", data[:300], re.I)
    encoding = declaration.group(1).decode("ascii", errors="ignore") if declaration else "utf-8"
    return data.decode(encoding, errors="replace")


def scan_xlf(raw):
    """Find inconsistent sources only among trans-units whose tm_score is 100.0.

    Source/target inner XML is captured as original bytes. This deliberately keeps
    whitespace, entities, inline tags and their attributes significant.
    """
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    stack = []
    units = []
    current_unit = None
    current_field = None

    def start(name, attrs):
        nonlocal current_unit, current_field
        lname = local_name(name)
        start_index = parser.CurrentByteIndex
        opening_end = tag_end(raw, start_index)
        frame = {"name": lname, "start": start_index, "content_start": opening_end}
        stack.append(frame)
        if lname == "trans-unit":
            current_unit = {
                "start": start_index,
                "id": attrs.get("id", ""),
                "tm_score": attrs.get("tm_score"),
                "eligible": False,
                "source_range": None,
                "target_range": None,
            }
        elif current_unit is not None and lname == "segment-metadata":
            # In this XLIFF format tm_score is stored on iws:segment-metadata,
            # not directly on trans-unit. Also accept it on trans-unit itself.
            current_unit["tm_score"] = attrs.get("tm_score", current_unit.get("tm_score"))
        elif current_unit is not None and lname in ("source", "target"):
            parent_names = [x["name"] for x in stack[:-1]]
            if parent_names and parent_names[-1] == "trans-unit":
                current_field = lname
                frame["field"] = lname
                frame["range_start"] = opening_end

    def end(name):
        nonlocal current_unit, current_field
        lname = local_name(name)
        if not stack:
            return
        frame = stack.pop()
        end_index = parser.CurrentByteIndex
        if frame.get("field") in ("source", "target"):
            field = frame["field"]
            if current_unit is not None:
                current_unit[field + "_range"] = (frame["range_start"], end_index)
            if current_field == field:
                current_field = None
        if lname == "trans-unit" and current_unit is not None:
            current_unit["end"] = parser.CurrentByteIndex
            try:
                current_unit["eligible"] = float(current_unit.get("tm_score")) == 100.0
            except (TypeError, ValueError):
                current_unit["eligible"] = False
            if current_unit.get("source_range") and current_unit.get("target_range"):
                units.append(current_unit)
            current_unit = None
            current_field = None

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(raw, True)

    eligible_units = [u for u in units if u["eligible"]]
    groups = defaultdict(list)
    for unit in eligible_units:
        ss, se = unit["source_range"]
        ts, te = unit["target_range"]
        source_inner = raw[ss:se]
        target_inner = raw[ts:te]
        # Empty source/target content cannot establish a useful inconsistency.
        if source_inner and target_inner.strip():
            unit["source_bytes"] = source_inner
            unit["target_bytes"] = target_inner
            groups[source_inner].append(unit)

    inconsistent = []
    for source_bytes, entries in groups.items():
        variants = []
        for entry in entries:
            if entry["target_bytes"] not in variants:
                variants.append(entry["target_bytes"])
        if len(variants) > 1:
            inconsistent.append({
                "source_bytes": source_bytes,
                "source": decode_xml_bytes(source_bytes),
                "entries": entries,
                "variants": variants,
            })
    return inconsistent, len(units), len(eligible_units)


def visible_xml_text(fragment):
    """Return readable text from an XML inner fragment for whitespace checking."""
    text = decode_xml_bytes(fragment or b"")
    text = re.sub(r"<[^>]*>", "", text)
    return html.unescape(text)


def edge_whitespace(text):
    """Return exact leading and trailing whitespace strings."""
    leading = re.match(r"^\s*", text).group(0)
    trailing = re.search(r"\s*$", text).group(0)
    return leading, trailing


def describe_whitespace(value):
    """Describe whitespace in plain language, without symbolic markers."""
    if not value:
        return "no extra whitespace"
    parts = []
    spaces = value.count(" ")
    tabs = value.count("\t")
    linebreaks = value.count("\n") + value.count("\r")
    if spaces:
        parts.append(f"{spaces} space{'s' if spaces != 1 else ''}")
    if tabs:
        parts.append(f"{tabs} tab{'s' if tabs != 1 else ''}")
    if linebreaks:
        parts.append(f"{linebreaks} line break{'s' if linebreaks != 1 else ''}")
    other = len(value) - spaces - tabs - linebreaks
    if other:
        parts.append(f"{other} other whitespace character(s)")
    return ", ".join(parts)


def whitespace_validation(source_fragment, target_fragment):
    """Compare leading/trailing whitespace only; translation wording is language-dependent."""
    source_text = visible_xml_text(source_fragment)
    target_text = visible_xml_text(target_fragment)
    source_leading, source_trailing = edge_whitespace(source_text)
    target_leading, target_trailing = edge_whitespace(target_text)

    issues = []
    if source_leading != target_leading:
        issues.append(
            f"Beginning: source has {describe_whitespace(source_leading)}; "
            f"target has {describe_whitespace(target_leading)}."
        )
    if source_trailing != target_trailing:
        issues.append(
            f"Ending: source has {describe_whitespace(source_trailing)}; "
            f"target has {describe_whitespace(target_trailing)}."
        )
    return not issues, issues


def replace_group_targets(raw, group, selected_bytes):
    """Replace only target inner-content byte ranges for one source group."""
    replacements = []
    for entry in group["entries"]:
        start, end = entry["target_range"]
        if raw[start:end] != selected_bytes:
            replacements.append((start, end, selected_bytes))
    for start, end, value in sorted(replacements, reverse=True):
        raw = raw[:start] + value + raw[end:]
    return raw, len(replacements)


class XlfFixerApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1060x720")
        self.root.minsize(850, 580)
        self.dark = False
        self.file_path = None
        self.raw = None
        self.groups = []
        self.reviewed = set()
        self.current_index = None
        self.changed_count = 0
        self.has_unsaved_changes = False
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.exit_application)
        self.apply_theme()

    def _build_ui(self):
        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except tk.TclError:
            pass

        self.main = ttk.Frame(self.root, padding=12)
        self.main.pack(fill="both", expand=True)

        top = ttk.Frame(self.main)
        top.pack(fill="x")
        ttk.Label(top, text=APP_TITLE, font=("Segoe UI", 17, "bold")).pack(side="left")
        filebar = ttk.Frame(self.main)
        filebar.pack(fill="x", pady=(12, 8))
        self.browse_btn = ttk.Button(filebar, text="Open XLF file", command=self.open_file)
        self.browse_btn.pack(side="left")
        self.file_label = ttk.Label(filebar, text="No file selected")
        self.file_label.pack(side="left", padx=10)
        self.theme_btn = ttk.Button(filebar, text="🌙 Dark mode", command=self.toggle_theme)
        self.theme_btn.pack(side="right", padx=(8, 0))
        self.scan_btn = ttk.Button(filebar, text="Scan again", command=self.rescan, state="disabled")
        self.scan_btn.pack(side="right")

        self.summary = ttk.Label(self.main, text="Open an XLF file to find translation inconsistencies.")
        self.summary.pack(anchor="w", pady=(2, 8))

        content = ttk.Panedwindow(self.main, orient="horizontal")
        content.pack(fill="both", expand=True)
        left = ttk.Frame(content, padding=(0, 0, 8, 0))
        right = ttk.Frame(content, padding=(8, 0, 0, 0))
        content.add(left, weight=1)
        content.add(right, weight=3)

        ttk.Label(left, text="Inconsistency groups", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.group_list = tk.Listbox(left, exportselection=False, activestyle="none", font=("Segoe UI", 9), height=20)
        self.group_list.pack(fill="both", expand=True, pady=(6, 4))
        self.group_list.bind("<<ListboxSelect>>", self.on_group_select)
        self.progress = ttk.Label(left, text="Reviewed: 0 / 0")
        self.progress.pack(anchor="w", pady=4)

        ttk.Label(right, text="Source text (original XML content, including inline tags and whitespace)", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.source_box = tk.Text(right, height=4, wrap="word", font=("Segoe UI", 10), relief="solid", bd=1)
        self.source_box.pack(fill="x", pady=(5, 12))
        self.source_box.configure(state="disabled")

        ttk.Label(right, text="Choose the preferred target translation", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.variant_frame = ttk.Frame(right)
        self.variant_frame.pack(fill="both", expand=True, pady=6)
        self.variant_var = tk.IntVar(value=-1)
        self.variant_buttons = []
        self.variant_texts = []

        self.preview_label = ttk.Label(right, text="Selected translation preview")
        self.preview_label.pack(anchor="w", pady=(8, 3))
        self.preview = tk.Text(right, height=5, wrap="word", font=("Segoe UI", 9), relief="solid", bd=1)
        self.preview.pack(fill="x")
        self.preview.configure(state="disabled")

        actions = ttk.Frame(self.main)
        actions.pack(fill="x", pady=(12, 0))
        self.prev_btn = ttk.Button(actions, text="← Previous", command=self.previous_group, state="disabled")
        self.prev_btn.pack(side="left")
        self.skip_btn = ttk.Button(actions, text="Skip", command=self.skip_group, state="disabled")
        self.skip_btn.pack(side="left", padx=6)
        self.apply_btn = ttk.Button(actions, text="Apply selected translation", command=self.apply_selected, state="disabled")
        self.apply_btn.pack(side="left", padx=6)
        self.next_btn = ttk.Button(actions, text="Next →", command=self.next_group, state="disabled")
        self.next_btn.pack(side="left")
        self.exit_btn = ttk.Button(actions, text="Exit application", command=self.exit_application)
        self.exit_btn.pack(side="right", padx=(6, 0))
        self.save_btn = ttk.Button(actions, text="Save corrected XLF as…", command=self.save_file, state="disabled")
        self.save_btn.pack(side="right", padx=(0, 6))
        self.compare_btn = ttk.Button(actions, text="Compare XLF files online", command=self.open_compare_tool)
        self.compare_btn.pack(side="right", padx=(0, 6))

        self.status = ttk.Label(self.main, text="Ready", anchor="w")
        self.status.pack(fill="x", pady=(8, 0))

    def open_file(self):
        path = filedialog.askopenfilename(title="Select XLF file", filetypes=[("XLIFF files", "*.xlf *.xliff"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, "rb") as f:
                raw = f.read()
            groups, total, eligible = scan_xlf(raw)
        except Exception as exc:
            messagebox.showerror("Unable to read XLF", f"The selected file could not be scanned.\n\n{exc}")
            return
        self.file_path = path
        self.raw = raw
        self.groups = groups
        self.reviewed = set()
        self.changed_count = 0
        self.file_label.config(text=os.path.basename(path))
        self.scan_btn.config(state="normal")
        self.save_btn.config(state="normal")
        self.group_list.delete(0, "end")
        for i, group in enumerate(groups, 1):
            self.group_list.insert("end", f"{i:03d}. {group['source'][:42]}")
        self.summary.config(text=f"Scanned {total} translation units • {eligible} with tm_score=100.0 • Found {len(groups)} inconsistent source groups")
        self.update_progress()
        if groups:
            self.group_list.selection_set(0)
            self.show_group(0)
            self.status.config(text="Scan complete. Review each group and choose its preferred translation.")
        else:
            self.clear_details()
            self.status.config(text="No differing target translations were found in this file.")
            messagebox.showinfo("Scan complete", "No translation inconsistencies were found. You can still save a copy of the file.")

    def rescan(self):
        if self.file_path:
            self.open_same_file()

    def open_same_file(self):
        try:
            with open(self.file_path, "rb") as f:
                self.raw = f.read()
            self.groups, total, eligible = scan_xlf(self.raw)
            self.reviewed.clear()
            self.changed_count = 0
            self.group_list.delete(0, "end")
            for i, group in enumerate(self.groups, 1):
                self.group_list.insert("end", f"{i:03d}. {group['source'][:42]}")
            self.summary.config(text=f"Scanned {total} translation units • {eligible} with tm_score=100.0 • Found {len(self.groups)} inconsistent source groups")
            self.update_progress()
            if self.groups:
                self.group_list.selection_set(0)
                self.show_group(0)
            else:
                self.clear_details()
        except Exception as exc:
            messagebox.showerror("Scan error", str(exc))

    def on_group_select(self, _event=None):
        selection = self.group_list.curselection()
        if selection:
            self.show_group(selection[0])

    def show_group(self, index):
        if not (0 <= index < len(self.groups)):
            return
        self.current_index = index
        group = self.groups[index]
        self.source_box.configure(state="normal")
        self.source_box.delete("1.0", "end")
        self.source_box.insert("1.0", group["source"])
        self.source_box.configure(state="disabled")
        for widget in self.variant_frame.winfo_children():
            widget.destroy()
        self.variant_buttons = []
        self.variant_texts = []
        self.variant_var.set(-1)
        for i, variant in enumerate(group["variants"]):
            text = self.target_preview_text(variant)
            self.variant_texts.append(text)
            matching_entries = [e for e in group["entries"] if e["target_bytes"] == variant]
            ids = ", ".join(str(e["id"] or "(no ID)") for e in matching_entries)
            rb = ttk.Radiobutton(
                self.variant_frame,
                text=f"Translation {i + 1}  •  trans-unit ID(s): {ids}  •  {len(matching_entries)} occurrence(s)",
                value=i,
                variable=self.variant_var,
                command=self.update_preview,
            )
            rb.pack(anchor="w", pady=(4, 1))
            box = tk.Text(self.variant_frame, height=3, wrap="word", font=("Segoe UI", 9), relief="solid", bd=1)
            box.pack(fill="x", padx=(22, 0), pady=(0, 5))
            box.insert("1.0", text)
            box.configure(state="disabled")
            self.variant_buttons.append(rb)

            matches, issues = whitespace_validation(group["source_bytes"], variant)
            if matches:
                validation_text = "✓ SPACING MATCHES SOURCE — leading and trailing whitespace are consistent."
                validation_color = "#16803c"
            else:
                validation_text = "✗ SPACING MISMATCH — " + " ".join(issues)
                validation_color = "#c62828"
            validation = tk.Label(
                self.variant_frame,
                text=validation_text,
                anchor="w",
                justify="left",
                wraplength=680,
                font=("Segoe UI", 9, "bold"),
                fg=validation_color,
                bg=self.root.cget("bg"),
            )
            validation.pack(fill="x", padx=(22, 0), pady=(0, 7))
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", "Select a translation above to preview the replacement.")
        self.preview.configure(state="disabled")
        self.apply_btn.config(state="normal")
        self.skip_btn.config(state="normal")
        self.prev_btn.config(state="normal" if index > 0 else "disabled")
        self.next_btn.config(state="normal" if index < len(self.groups) - 1 else "disabled")
        self.status.config(text=f"Group {index + 1} of {len(self.groups)} • {len(group['entries'])} matching translation units")

    def target_preview_text(self, target_bytes):
        # Show the exact original target XML fragment, including inline tags,
        # entities and leading/trailing whitespace. The same bytes are used on save.
        return decode_xml_bytes(target_bytes) if target_bytes else "[Empty target]"

    def update_preview(self):
        index = self.variant_var.get()
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        if self.current_index is not None and 0 <= index < len(self.groups[self.current_index]["variants"]):
            self.preview.insert("1.0", self.variant_texts[index])
        else:
            self.preview.insert("1.0", "Select a translation above to preview the replacement.")
        self.preview.configure(state="disabled")

    def apply_selected(self):
        if self.current_index is None:
            return
        selected = self.variant_var.get()
        group = self.groups[self.current_index]
        if selected < 0:
            messagebox.showwarning("Choose a translation", "Please select the preferred target translation first.")
            return
        preferred = group["variants"][selected]
        count = sum(1 for e in group["entries"] if e["target_bytes"] != preferred)
        if not messagebox.askyesno("Confirm replacement", f"Use the selected translation for this source and replace {count} other occurrence(s)?"):
            return
        try:
            self.raw, changed = replace_group_targets(self.raw, group, preferred)
            self.changed_count += changed
            if changed:
                self.has_unsaved_changes = True
            self.reviewed.add(self.current_index)
            self.status.config(text=f"Applied selected translation. Updated {changed} target occurrence(s).")
            # Re-scan current in-memory XML so byte ranges remain correct after edits.
            self.groups, total, eligible = scan_xlf(self.raw)
            self.group_list.delete(0, "end")
            for i, item in enumerate(self.groups, 1):
                self.group_list.insert("end", f"{i:03d}. {item['source'][:42]}")
            self.summary.config(text=f"Scanned {total} translation units • {len(self.groups)} inconsistent groups remain • {self.changed_count} replacements made")
            self.update_progress()
            if self.groups:
                next_index = min(self.current_index, len(self.groups) - 1)
                self.group_list.selection_set(next_index)
                self.show_group(next_index)
            else:
                self.clear_details()
                self.status.config(text=f"All detected inconsistencies have been resolved. {self.changed_count} target occurrence(s) updated.")
                messagebox.showinfo("Review complete", "No translation inconsistencies remain in the current in-memory file.")
        except Exception as exc:
            messagebox.showerror("Replacement error", f"The replacement could not be completed.\n\n{exc}")

    def skip_group(self):
        if self.current_index is not None:
            self.reviewed.add(self.current_index)
            self.update_progress()
            self.next_group()

    def previous_group(self):
        if self.current_index is not None and self.current_index > 0:
            self.group_list.selection_clear(0, "end")
            self.group_list.selection_set(self.current_index - 1)
            self.show_group(self.current_index - 1)

    def next_group(self):
        if self.current_index is not None and self.current_index < len(self.groups) - 1:
            self.group_list.selection_clear(0, "end")
            self.group_list.selection_set(self.current_index + 1)
            self.show_group(self.current_index + 1)

    def update_progress(self):
        self.progress.config(text=f"Reviewed: {len(self.reviewed)} / {len(self.groups)}")

    def clear_details(self):
        self.current_index = None
        self.source_box.configure(state="normal")
        self.source_box.delete("1.0", "end")
        self.source_box.configure(state="disabled")
        for widget in self.variant_frame.winfo_children():
            widget.destroy()
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.configure(state="disabled")
        for btn in (self.prev_btn, self.next_btn, self.skip_btn, self.apply_btn):
            btn.config(state="disabled")

    def open_compare_tool(self):
        """Open the external XLIFF comparison website after a privacy reminder."""
        url = "https://xliff.ai/xliff-compare/"
        proceed = messagebox.askyesno(
            "Open online XLF comparison tool",
            "This will open xliff.ai in your web browser.\n\n"
            "You will need to upload both XLF files yourself. Files uploaded to an external "
            "website may be processed by that service. Do not upload confidential, "
            "customer, or company files unless you are authorized to do so.\n\n"
            "Would you like to continue?",
            icon="warning",
        )
        if not proceed:
            return
        try:
            opened = webbrowser.open(url)
            if opened:
                self.status.config(text="Opened the online XLF comparison tool in your browser.")
            else:
                messagebox.showwarning(
                    "Browser not opened",
                    "Your browser could not be opened automatically.\n\n"
                    f"You can visit this address manually:\n{url}",
                )
        except Exception as exc:
            messagebox.showerror("Unable to open website", f"Could not open the comparison website.\n\n{exc}")

    def save_file(self):
        if self.raw is None:
            return
        base = os.path.splitext(self.file_path or "corrected.xlf")[0]
        path = filedialog.asksaveasfilename(title="Save corrected XLF", initialfile=os.path.basename(base) + "_corrected.xlf", defaultextension=".xlf", filetypes=[("XLIFF files", "*.xlf"), ("All files", "*.*")])
        if not path:
            return
        try:
            # Validate the final XML before writing; do not reserialize it.
            parser = expat.ParserCreate()
            parser.Parse(self.raw, True)
            with open(path, "wb") as f:
                f.write(self.raw)
            self.has_unsaved_changes = False
            messagebox.showinfo("Saved", f"Corrected XLF saved successfully.\n\n{path}\n\nTarget occurrences updated in this session: {self.changed_count}")
            self.status.config(text=f"Saved: {os.path.basename(path)}")
        except Exception as exc:
            messagebox.showerror("Save failed", f"The file was not saved.\n\n{exc}")

    def exit_application(self):
        """Close the application, warning if replacements have not been saved."""
        if self.has_unsaved_changes:
            leave = messagebox.askyesno(
                "Unsaved changes",
                "You have applied translation replacements that have not been saved.\n\n"
                "Are you sure you want to exit without saving?",
                icon="warning",
            )
            if not leave:
                return
        self.root.destroy()

    def toggle_theme(self):
        self.dark = not self.dark
        self.apply_theme()

    def apply_theme(self):
        if self.dark:
            bg, fg, field, select = "#20242b", "#f1f3f5", "#2b313b", "#3b4655"
            button_bg, button_active = "#343c48", "#465365"
            self.theme_btn.config(text="☀ Light mode")
        else:
            bg, fg, field, select = "#f4f6f8", "#20252b", "#ffffff", "#dce8f5"
            button_bg, button_active = "#e5e9ef", "#d4dce6"
            self.theme_btn.config(text="🌙 Dark mode")
        self.root.configure(bg=bg)
        self.style.configure("TFrame", background=bg)
        self.style.configure("TLabel", background=bg, foreground=fg)
        self.style.configure(
            "TButton",
            padding=6,
            background=button_bg,
            foreground=fg,
            bordercolor=button_bg,
            lightcolor=button_bg,
            darkcolor=button_bg,
            focuscolor=button_bg,
        )
        self.style.map(
            "TButton",
            background=[("disabled", bg), ("pressed", button_active), ("active", button_active)],
            foreground=[("disabled", "#858b94" if self.dark else "#9299a3"), ("!disabled", fg)],
        )
        self.style.configure("TRadiobutton", background=bg, foreground=fg)
        self.style.map("TRadiobutton", background=[("active", bg)], foreground=[("active", fg)])
        # Listbox does not support the Text/Entry-only ``insertbackground`` option.
        # Style each widget with options supported by its Tk widget class.
        self.group_list.configure(
            bg=field,
            fg=fg,
            selectbackground=select,
            selectforeground=fg,
        )
        for widget in (self.source_box, self.preview):
            widget.configure(
                bg=field,
                fg=fg,
                insertbackground=fg,
                selectbackground=select,
                selectforeground=fg,
            )
        for child in self.variant_frame.winfo_children():
            if isinstance(child, tk.Text):
                child.configure(
                    bg=field,
                    fg=fg,
                    insertbackground=fg,
                    selectbackground=select,
                    selectforeground=fg,
                )
            elif isinstance(child, tk.Label):
                child.configure(bg=bg)


def main():
    root = tk.Tk()
    XlfFixerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
