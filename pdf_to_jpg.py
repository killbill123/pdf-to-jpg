"""
PDF to JPG Converter
Drag & drop (or browse for) PDF files and every page is saved as a JPG.

Output: a folder next to each PDF named "<pdf name>_JPG" containing
        <pdf name>_page_001.jpg, <pdf name>_page_002.jpg, ...
"""

import os
import re
import sys
import json
import tempfile
import threading
import subprocess
import urllib.request
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import pymupdf
from PIL import Image

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    DND_AVAILABLE = True
except Exception:
    DND_AVAILABLE = False


# Version + update source. build_info.py is generated automatically by the
# GitHub build (see .github/workflows/build.yml). When it is missing (e.g. you
# run the script directly) the update check is simply switched off.
try:
    from build_info import VERSION, GITHUB_REPO
except Exception:
    VERSION, GITHUB_REPO = "dev", ""


# ----------------------------------------------------------------------
# Auto-update (GitHub Releases)
# ----------------------------------------------------------------------
def parse_version(v):
    """'v1.2.3' -> (1, 2, 3). Anything unparsable -> ()."""
    try:
        return tuple(int(x) for x in v.strip().lstrip("vV").split("."))
    except ValueError:
        return ()


def is_newer(latest, current):
    a, b = parse_version(latest), parse_version(current)
    return bool(a) and bool(b) and a > b


def fetch_latest_release(repo=None):
    """Returns (version, installer_url) of the newest GitHub release."""
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo or GITHUB_REPO}/releases/latest",
        headers={"User-Agent": "pdf-to-jpg-updater",
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    url = next((a["browser_download_url"] for a in data.get("assets", [])
                if a["name"].lower().endswith(".exe")), None)
    return data.get("tag_name", "").lstrip("vV"), url


def download_file(url, dest, progress=None):
    req = urllib.request.Request(url, headers={"User-Agent": "pdf-to-jpg-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if progress:
                progress(got, total)


# ----------------------------------------------------------------------
# Core conversion (no UI) - usable on its own
# ----------------------------------------------------------------------
FORMATS = {"JPG": "jpg", "PNG": "png", "WebP": "webp", "TIFF": "tif"}
DEFAULT_PATTERN = "{name}_page_{num}"


def parse_pages(spec, total):
    """'1-5, 8, 12-' -> [1, 2, 3, 4, 5, 8, 12, ...]. Empty or 'all' -> every page."""
    spec = (spec or "").strip().lower()
    if spec in ("", "all"):
        return list(range(1, total + 1))
    pages = set()
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*-\s*(\d*)", part)
        if m:
            a = int(m.group(1)) if m.group(1) else 1
            b = int(m.group(2)) if m.group(2) else total
            if a > b:
                a, b = b, a
            pages.update(range(max(a, 1), min(b, total) + 1))
        elif part.isdigit():
            pages.add(int(part))
        else:
            raise ValueError(f'Cannot understand pages "{part}". Use something like 1-5, 8, 12')
    pages = sorted(p for p in pages if 1 <= p <= total)
    if not pages:
        raise ValueError(f"None of the selected pages exist (the PDF has {total} page(s)).")
    return pages


def build_name(pattern, base, page, digits):
    """File name (without extension) for one page."""
    pattern = (pattern or "").strip() or DEFAULT_PATTERN
    if "{num}" not in pattern and "{n}" not in pattern:
        pattern += "_{num}"          # keeps every file name unique
    name = (pattern.replace("{name}", base)
                   .replace("{num}", f"{page:0{digits}d}")
                   .replace("{n}", str(page)))
    return re.sub(r'[\\/:*?"<>|]', "_", name)


def convert_pdf(pdf_path, out_root=None, dpi=200, quality=90, progress=None,
                fmt="JPG", pages="", pattern=DEFAULT_PATTERN):
    """Convert pages of pdf_path to images. Returns (output_folder, image_count)."""
    ext = FORMATS[fmt]
    base = os.path.splitext(os.path.basename(pdf_path))[0]
    parent = out_root or os.path.dirname(os.path.abspath(pdf_path))
    out_dir = os.path.join(parent, f"{base}_{fmt.upper()}")

    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)

    with pymupdf.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError("This PDF is password-protected.")
        selected = parse_pages(pages, doc.page_count)
        digits = max(3, len(str(doc.page_count)))
        os.makedirs(out_dir, exist_ok=True)
        for i, number in enumerate(selected, start=1):
            pix = doc[number - 1].get_pixmap(matrix=matrix, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            out_file = os.path.join(out_dir, build_name(pattern, base, number, digits) + "." + ext)
            if fmt == "JPG":
                img.save(out_file, "JPEG", quality=quality, dpi=(dpi, dpi))
            elif fmt == "WebP":
                img.save(out_file, "WEBP", quality=quality)
            elif fmt == "TIFF":
                img.save(out_file, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
            else:
                img.save(out_file, "PNG", dpi=(dpi, dpi))
            if progress:
                progress(i, len(selected))
    return out_dir, len(selected)


# ----------------------------------------------------------------------
# Remembered settings
# ----------------------------------------------------------------------
def settings_path():
    root = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(root, "PDF to JPG Converter", "settings.json")


def load_settings():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_settings(data):
    try:
        os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
        with open(settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


def open_folder(path):
    if sys.platform.startswith("win"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ----------------------------------------------------------------------
# UI
# ----------------------------------------------------------------------
BG = "#f4f6fa"
ACCENT = "#2f6fed"
DROP_BG = "#ffffff"
DROP_HOVER = "#e8f0ff"


class App:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self.last_output = None
        s = load_settings()
        out = s.get("output_folder", "")
        self.custom_out = tk.StringVar(value=out if out and os.path.isdir(out) else "")
        self.dpi = tk.StringVar(value=str(s.get("dpi", "200")))
        try:
            q = min(100, max(50, int(s.get("quality", 90))))
        except (TypeError, ValueError):
            q = 90
        self.quality = tk.IntVar(value=q)
        fmt = s.get("format", "JPG")
        self.fmt = tk.StringVar(value=fmt if fmt in FORMATS else "JPG")
        self.pattern = tk.StringVar(value=str(s.get("pattern") or DEFAULT_PATTERN))
        self.pages = tk.StringVar(value="")
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        root.title("PDF to JPG Converter")
        root.geometry("600x680")
        root.minsize(560, 660)
        root.configure(bg=BG)

        style = ttk.Style()
        try:
            style.theme_use("vista" if sys.platform.startswith("win") else "clam")
        except tk.TclError:
            pass
        style.configure("TLabel", background=BG)
        style.configure("TFrame", background=BG)
        style.configure("TLabelframe", background=BG)
        style.configure("TLabelframe.Label", background=BG)

        main = ttk.Frame(root, padding=16)
        main.pack(fill="both", expand=True)

        ttk.Label(main, text="PDF to JPG Converter",
                  font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(main, text="Every page of your PDF becomes its own image.",
                  foreground="#555").pack(anchor="w", pady=(0, 12))

        # Drop zone
        self.drop = tk.Label(
            main,
            text=("Drag & drop PDF files here\n\nor click to browse"
                  if DND_AVAILABLE else "Click here to choose PDF files"),
            bg=DROP_BG, fg="#444", font=("Segoe UI", 12),
            relief="groove", bd=2, cursor="hand2", height=7,
        )
        self.drop.pack(fill="x", pady=(0, 12))
        self.drop.bind("<Button-1>", lambda e: self.browse())
        if DND_AVAILABLE:
            self.drop.drop_target_register(DND_FILES)
            self.drop.dnd_bind("<<Drop>>", self.on_drop)
            self.drop.dnd_bind("<<DropEnter>>", lambda e: self._hover(True))
            self.drop.dnd_bind("<<DropLeave>>", lambda e: self._hover(False))

        # Settings
        opts = ttk.LabelFrame(main, text="Settings", padding=10)
        opts.pack(fill="x", pady=(0, 12))
        hint = {"foreground": "#777"}

        ttk.Label(opts, text="Format:").grid(row=0, column=0, sticky="w")
        ttk.Combobox(opts, textvariable=self.fmt, width=8, state="readonly",
                     values=list(FORMATS)).grid(row=0, column=1, sticky="w", padx=(6, 20))
        ttk.Label(opts, text="PNG = sharpest, WebP = smallest", **hint).grid(
            row=0, column=2, sticky="w")

        ttk.Label(opts, text="Pages:").grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(opts, textvariable=self.pages, width=18).grid(
            row=1, column=1, sticky="we", padx=(6, 20), pady=(8, 0))
        ttk.Label(opts, text="Empty = all pages.  Example: 1-5, 8, 12", **hint).grid(
            row=1, column=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="File name:").grid(row=2, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(opts, textvariable=self.pattern, width=18).grid(
            row=2, column=1, sticky="we", padx=(6, 20), pady=(8, 0))
        ttk.Label(opts, text="{name} = PDF name, {num} = 001, {n} = 1", **hint).grid(
            row=2, column=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="Resolution (DPI):").grid(row=3, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(opts, textvariable=self.dpi, width=8,
                     values=["72", "150", "200", "300", "600"]).grid(
            row=3, column=1, sticky="w", padx=(6, 20), pady=(8, 0))
        ttk.Label(opts, text="150 = screen, 300 = print", **hint).grid(
            row=3, column=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="Quality:").grid(row=4, column=0, sticky="w", pady=(8, 0))
        ttk.Scale(opts, from_=50, to=100, variable=self.quality,
                  command=lambda v: self.q_lbl.config(
                      text=f"{int(float(v))}%  (JPG and WebP only)")).grid(
            row=4, column=1, sticky="we", padx=(6, 20), pady=(8, 0))
        self.q_lbl = ttk.Label(opts, text=f"{self.quality.get()}%  (JPG and WebP only)")
        self.q_lbl.grid(row=4, column=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="Save to:").grid(row=5, column=0, sticky="w", pady=(8, 0))
        self.out_lbl = ttk.Label(opts, text=self.custom_out.get() or "Same folder as the PDF",
                                 foreground="#555")
        self.out_lbl.grid(row=5, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(8, 0))
        btns = ttk.Frame(opts)
        btns.grid(row=6, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(4, 0))
        ttk.Button(btns, text="Change...", command=self.choose_out).pack(side="left")
        ttk.Button(btns, text="Reset", command=self.reset_out).pack(side="left", padx=6)
        opts.columnconfigure(1, weight=1)

        # Progress
        self.status = ttk.Label(main, text="Ready.")
        self.status.pack(anchor="w")
        self.bar = ttk.Progressbar(main, mode="determinate")
        self.bar.pack(fill="x", pady=(4, 12))

        footer = ttk.Frame(main)
        footer.pack(fill="x")
        ttk.Label(footer, text=f"Version {VERSION}", foreground="#888").pack(side="left")
        if GITHUB_REPO:
            self.upd_btn = ttk.Button(footer, text="Check for updates",
                                      command=lambda: self.check_updates(manual=True))
            self.upd_btn.pack(side="left", padx=10)
        self.open_btn = ttk.Button(footer, text="Open output folder",
                                   command=self.open_last, state="disabled")
        self.open_btn.pack(side="right")

        if GITHUB_REPO:
            root.after(1500, self.check_updates)   # silent check on startup

    # ---------- auto-update ----------
    def check_updates(self, manual=False):
        def work():
            try:
                latest, url = fetch_latest_release()
                self.root.after(0, self.on_update_info, latest, url, manual)
            except Exception as e:
                if manual:
                    self.root.after(0, messagebox.showerror, "Update check failed",
                                    f"Could not check for updates.\n\n{e}")
        threading.Thread(target=work, daemon=True).start()

    def on_update_info(self, latest, url, manual):
        if not (url and is_newer(latest, VERSION)):
            if manual:
                messagebox.showinfo("Up to date",
                                    f"You have the latest version ({VERSION}).")
            return
        if self.busy:
            return  # don't interrupt a conversion; we'll ask next time
        if not messagebox.askyesno(
                "Update available",
                f"Version {latest} is available (you have {VERSION}).\n\n"
                "Download and install it now? The app will restart."):
            return
        self.busy = True
        self.status.config(text="Downloading update…")
        dest = os.path.join(tempfile.gettempdir(), f"PDF-to-JPG-Setup-{latest}.exe")

        def prog(got, total):
            if total:
                self.root.after(0, lambda: self.bar.config(maximum=total, value=got))

        def work():
            try:
                download_file(url, dest, prog)
                self.root.after(0, self.run_installer, dest)
            except Exception as e:
                self.root.after(0, self.update_failed, e)
        threading.Thread(target=work, daemon=True).start()

    def update_failed(self, err):
        self.busy = False
        self.status.config(text="Update failed.")
        messagebox.showerror("Update failed", f"Could not download the update.\n\n{err}")

    def run_installer(self, path):
        # The installer updates the files silently and relaunches the app.
        subprocess.Popen([path, "/SILENT", "/NORESTART"])
        self.root.destroy()

    # ---------- helpers ----------
    def _hover(self, on):
        if not self.busy:
            self.drop.config(bg=DROP_HOVER if on else DROP_BG)

    def choose_out(self):
        d = filedialog.askdirectory(title="Choose output folder")
        if d:
            self.custom_out.set(d)
            self.out_lbl.config(text=d)

    def reset_out(self):
        self.custom_out.set("")
        self.out_lbl.config(text="Same folder as the PDF")

    def browse(self):
        if self.busy:
            return
        files = filedialog.askopenfilenames(
            title="Select PDF files", filetypes=[("PDF files", "*.pdf")])
        if files:
            self.start(list(files))

    def on_drop(self, event):
        self._hover(False)
        if self.busy:
            return
        files = [f for f in self.root.tk.splitlist(event.data)
                 if f.lower().endswith(".pdf")]
        if not files:
            messagebox.showwarning("No PDF", "Please drop PDF files only.")
            return
        self.start(files)

    def open_last(self):
        if self.last_output and os.path.isdir(self.last_output):
            open_folder(self.last_output)

    # ---------- settings ----------
    def current_settings(self):
        return {"dpi": self.dpi.get(), "quality": int(self.quality.get()),
                "format": self.fmt.get(), "pattern": self.pattern.get(),
                "output_folder": self.custom_out.get()}

    def on_close(self):
        save_settings(self.current_settings())
        self.root.destroy()

    # ---------- conversion ----------
    def start(self, files):
        try:
            dpi = int(self.dpi.get())
            if not 36 <= dpi <= 1200:
                raise ValueError
        except ValueError:
            messagebox.showerror("Invalid DPI", "DPI must be a number between 36 and 1200.")
            return
        try:
            parse_pages(self.pages.get(), 100000)      # check the text before starting
        except ValueError as e:
            messagebox.showerror("Invalid pages", str(e))
            return
        save_settings(self.current_settings())
        self.busy = True
        self.open_btn.config(state="disabled")
        self.drop.config(text="Converting... please wait", cursor="watch")
        job = dict(dpi=dpi, quality=int(self.quality.get()), fmt=self.fmt.get(),
                   pages=self.pages.get(), pattern=self.pattern.get(),
                   out_root=self.custom_out.get() or None)
        threading.Thread(target=self.worker, args=(files, job), daemon=True).start()

    def worker(self, files, job):
        done, errors, pages = 0, [], 0
        for idx, f in enumerate(files, start=1):
            name = os.path.basename(f)

            def prog(i, total, name=name, idx=idx):
                self.root.after(0, self.update_progress, name, idx, len(files), i, total)
            try:
                out_dir, n = convert_pdf(f, progress=prog, **job)
                self.last_output = out_dir
                pages += n
                done += 1
            except Exception as e:
                errors.append(f"{name}: {e}")
        self.root.after(0, self.finish, done, pages, errors)

    def update_progress(self, name, fidx, fcount, page, total):
        self.bar.config(maximum=total, value=page)
        prefix = f"[{fidx}/{fcount}] " if fcount > 1 else ""
        self.status.config(text=f"{prefix}{name} — page {page} of {total}")

    def finish(self, done, pages, errors):
        self.busy = False
        self.drop.config(
            text=("Drag & drop PDF files here\n\nor click to browse"
                  if DND_AVAILABLE else "Click here to choose PDF files"),
            cursor="hand2", bg=DROP_BG)
        if done:
            self.status.config(text=f"Done! {pages} image(s) created from {done} PDF(s).")
            self.open_btn.config(state="normal")
        else:
            self.status.config(text="Nothing was converted.")
        if errors:
            messagebox.showerror("Some files failed", "\n".join(errors))
        elif done:
            if messagebox.askyesno("Finished",
                                   f"{pages} image(s) created.\n\nOpen the output folder?"):
                self.open_last()


def main():
    root = TkinterDnD.Tk() if DND_AVAILABLE else tk.Tk()
    try:
        if getattr(sys, "frozen", False):          # show the app icon in the title bar
            root.iconbitmap(default=sys.executable)
    except Exception:
        pass
    app = App(root)
    # Also works when PDFs are dropped onto the .exe icon itself
    args = [a for a in sys.argv[1:] if a.lower().endswith(".pdf") and os.path.isfile(a)]
    if args:
        root.after(300, lambda: app.start(args))
    root.mainloop()


if __name__ == "__main__":
    main()
