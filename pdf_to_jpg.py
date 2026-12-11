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
import queue
import tempfile
import threading
import time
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
    asset = next((a for a in data.get("assets", [])
                  if a["name"].lower().endswith(".exe")), None)
    if not asset:
        return data.get("tag_name", "").lstrip("vV"), None, 0
    return data.get("tag_name", "").lstrip("vV"), asset["browser_download_url"], int(asset.get("size") or 0)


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
DEFAULT_CODE_PATTERN = "[A-Z]{2,6}-[0-9]{3,8}[A-Z]{0,2}"
DEFAULT_CODE_LABEL = "Itemcode"
MAX_NAME = 150          # keeps joined item codes inside Windows' path limit


def resource_dir():
    """Folder holding bundled files (the OCR language data) - also inside the .exe."""
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))


def tessdata_dir():
    path = os.path.join(resource_dir(), "tessdata")
    return path if os.path.isfile(os.path.join(path, "eng.traineddata")) else None


def compile_code_pattern(pattern):
    """The user's item code pattern, matched as a whole word, case-insensitive."""
    pattern = (pattern or "").strip() or DEFAULT_CODE_PATTERN
    try:
        return re.compile(r"(?<![A-Za-z0-9])(?:" + pattern + r")(?![A-Za-z0-9])", re.IGNORECASE)
    except re.error as e:
        raise ValueError(f"The item code pattern is not valid: {e}")


def codes_in_text(text, rx):
    """Item codes in reading order, each once, upper case."""
    text = re.sub(r"[ \t]*[-\u2010-\u2015][ \t]*", "-", text or "")   # 'KEY - 123' -> 'KEY-123'
    found = []
    for m in rx.finditer(text):
        code = re.sub(r"\s+", "", m.group(0)).upper()
        if code not in found:
            found.append(code)
    return found


def _norm(s):
    return re.sub(r"[\s:#.]", "", s or "").lower()


def code_after_label(words, rx, label):
    """The item code written right after the label on the same line, e.g. 'Itemcode: FIG-0000534A'."""
    target = _norm(label)
    if not target:
        return None
    words = sorted(words, key=lambda w: (round(w[1]), w[0]))
    for i, w in enumerate(words):
        cy = (w[1] + w[3]) / 2
        same_line = [v for v in words if v[1] <= cy <= v[3]]
        for span in (1, 2, 3):                      # 'Itemcode:' or 'Item Code:' or 'Item Code No.'
            parts = sorted([v for v in same_line if v[0] >= w[0] - 1], key=lambda v: v[0])[:span]
            if len(parts) < span or _norm("".join(v[4] for v in parts)) != target:
                continue
            after = [v for v in same_line if v[0] >= parts[-1][2] - 1 and v not in parts]
            for v in sorted(after, key=lambda v: v[0]):
                text = v[4].strip(" :;,.")
                if rx.fullmatch(text) or rx.fullmatch(text.upper()):
                    return text.upper()
            return None
    return None


def page_code(page, rx, label=DEFAULT_CODE_LABEL, use_ocr=True):
    """The page's item code: the code after the label, else the first code on the page.
    Scanned pages (no code in the text) are read with OCR. Returns (code or None, used_ocr)."""
    def pick(textpage=None):
        words = page.get_text("words", textpage=textpage)
        code = code_after_label(words, rx, label)
        if code:
            return code
        found = codes_in_text(page.get_text(sort=True, textpage=textpage), rx)
        return found[0] if found else None

    code = pick()
    if code or not use_ocr:
        return code, False
    tess = tessdata_dir()
    if not tess:
        return None, False
    try:
        return pick(page.get_textpage_ocr(dpi=300, full=True, tessdata=tess)), True
    except Exception:
        return None, False


def _line_key(line):
    return re.sub(r"\d+", "#", " ".join(line.split()).lower())


def header_lines(doc):
    """Text lines printed on most pages (company name, 'Page # of #', run date ...)."""
    counts = {}
    for page in doc:
        for key in {_line_key(l) for l in page.get_text().splitlines() if l.strip()}:
            counts[key] = counts.get(key, 0) + 1
    need = max(2, doc.page_count // 2)
    return frozenset(k for k, c in counts.items() if c >= need)


def _ink(page):
    pix = page.get_pixmap(dpi=30, colorspace=pymupdf.csGRAY)
    return sum(1 for b in pix.samples if b < 200) / max(1, pix.width * pix.height)


def is_blank(page, rx=None, header=frozenset()):
    """True for a page with nothing on it but the repeated header.
    Never blank: a page with an item code, with text of its own, or with a picture that has content."""
    if rx is not None and codes_in_text(page.get_text(), rx):
        return False
    if page.get_images():
        return _ink(page) < 0.0005                  # a truly empty scan
    own_text = [l for l in page.get_text().splitlines() if l.strip() and _line_key(l) not in header]
    return not own_text and _ink(page) < 0.01


def code_name(code):
    name = re.sub(r'[\\/:*?"<>|]', "_", code)
    return name[:MAX_NAME].rstrip("_ .")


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
                fmt="JPG", pages="", pattern=DEFAULT_PATTERN,
                by_code=False, code_pattern=DEFAULT_CODE_PATTERN, code_label=DEFAULT_CODE_LABEL,
                skip_blank=True):
    """Convert pages of pdf_path to images. Returns (output_folder, image_count, report).

    by_code=True names each image after the item code on its page;
    pages with no code keep the normal file name pattern.
    skip_blank=True saves no image for blank pages (e.g. a page with only the header)."""
    ext = FORMATS[fmt]
    base = os.path.splitext(os.path.basename(pdf_path))[0]
    parent = out_root or os.path.dirname(os.path.abspath(pdf_path))
    out_dir = os.path.join(parent, f"{base}_{fmt.upper()}")
    rx = compile_code_pattern(code_pattern) if by_code else None
    saved = 0
    report = {"coded": 0, "ocr": 0, "no_code": [], "blank": []}
    used = set()

    zoom = dpi / 72.0
    matrix = pymupdf.Matrix(zoom, zoom)

    with pymupdf.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError("This PDF is password-protected.")
        selected = parse_pages(pages, doc.page_count)
        header = header_lines(doc) if skip_blank else frozenset()
        digits = max(3, len(str(doc.page_count)))
        os.makedirs(out_dir, exist_ok=True)
        for i, number in enumerate(selected, start=1):
            if skip_blank and is_blank(doc[number - 1], rx, header):
                report["blank"].append(number)
                if progress:
                    progress(i, len(selected))
                continue
            pix = doc[number - 1].get_pixmap(matrix=matrix, alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            name = build_name(pattern, base, number, digits)
            if rx:
                code, by_ocr = page_code(doc[number - 1], rx, code_label)
                if code:
                    name = code_name(code)
                    report["coded"] += 1
                    report["ocr"] += by_ocr
                else:
                    report["no_code"].append(number)
            final, k = name, 2
            while final.lower() in used:            # same code on two pages -> _2, _3 ...
                final, k = f"{name}_{k}", k + 1
            used.add(final.lower())
            out_file = os.path.join(out_dir, final + "." + ext)
            if fmt == "JPG":
                img.save(out_file, "JPEG", quality=quality, dpi=(dpi, dpi))
            elif fmt == "WebP":
                img.save(out_file, "WEBP", quality=quality)
            elif fmt == "TIFF":
                img.save(out_file, "TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
            else:
                img.save(out_file, "PNG", dpi=(dpi, dpi))
            saved += 1
            if progress:
                progress(i, len(selected))
    return out_dir, saved, report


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
        self.update_state = None        # None, "downloading" or "ready"
        self.update_version = None
        self.update_file = None
        self.offer_after_job = False
        self.ui_queue = queue.Queue()   # worker threads hand window updates to the main thread
        root.after(50, self._poll_ui)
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
        self.by_code = tk.BooleanVar(value=bool(s.get("by_code", False)))
        self.code_pattern = tk.StringVar(value=str(s.get("code_pattern") or DEFAULT_CODE_PATTERN))
        self.code_label = tk.StringVar(value=str(s.get("code_label") or DEFAULT_CODE_LABEL))
        self.skip_blank = tk.BooleanVar(value=bool(s.get("skip_blank", True)))
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        root.title("PDF to JPG Converter")
        root.geometry("640x880")
        root.minsize(600, 860)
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

        ttk.Checkbutton(opts, text="Name files by the item code on each page",
                        variable=self.by_code, command=self._toggle_code).grid(
            row=3, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(8, 0))
        ttk.Label(opts, text="Code after label:").grid(row=4, column=0, sticky="w", pady=(4, 0))
        self.label_entry = ttk.Entry(opts, textvariable=self.code_label, width=18)
        self.label_entry.grid(row=4, column=1, sticky="we", padx=(6, 20), pady=(4, 0))
        ttk.Label(opts, text="e.g. Itemcode:  FIG-0000534A", **hint).grid(
            row=4, column=2, sticky="w", pady=(4, 0))
        ttk.Label(opts, text="Item code pattern:").grid(row=5, column=0, sticky="w", pady=(4, 0))
        self.code_entry = ttk.Entry(opts, textvariable=self.code_pattern, width=18)
        self.code_entry.grid(row=5, column=1, sticky="we", padx=(6, 20), pady=(4, 0))
        ttk.Button(opts, text="Defaults", width=9, command=self._code_defaults).grid(
            row=5, column=2, sticky="w", pady=(4, 0))
        ttk.Label(opts, text="One code per page. No label on the page = first code found; "
                             "no code = normal name.", **hint).grid(
            row=6, column=1, columnspan=2, sticky="w", padx=(6, 0))
        self._toggle_code()

        ttk.Label(opts, text="Resolution (DPI):").grid(row=7, column=0, sticky="w", pady=(8, 0))
        ttk.Combobox(opts, textvariable=self.dpi, width=8,
                     values=["72", "150", "200", "300", "600"]).grid(
            row=7, column=1, sticky="w", padx=(6, 20), pady=(8, 0))
        ttk.Label(opts, text="150 = screen, 300 = print", **hint).grid(
            row=7, column=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="Quality:").grid(row=8, column=0, sticky="w", pady=(8, 0))
        ttk.Scale(opts, from_=50, to=100, variable=self.quality,
                  command=lambda v: self.q_lbl.config(
                      text=f"{int(float(v))}%  (JPG and WebP only)")).grid(
            row=8, column=1, sticky="we", padx=(6, 20), pady=(8, 0))
        self.q_lbl = ttk.Label(opts, text=f"{self.quality.get()}%  (JPG and WebP only)")
        self.q_lbl.grid(row=8, column=2, sticky="w", pady=(8, 0))

        ttk.Label(opts, text="Save to:").grid(row=9, column=0, sticky="w", pady=(8, 0))
        self.out_lbl = ttk.Label(opts, text=self.custom_out.get() or "Same folder as the PDF",
                                 foreground="#555")
        self.out_lbl.grid(row=9, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(8, 0))
        btns = ttk.Frame(opts)
        btns.grid(row=10, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(4, 0))
        ttk.Button(btns, text="Change...", command=self.choose_out).pack(side="left")
        ttk.Button(btns, text="Reset", command=self.reset_out).pack(side="left", padx=6)
        ttk.Checkbutton(opts, text="Skip blank pages (nothing but the header)",
                        variable=self.skip_blank).grid(
            row=11, column=1, columnspan=2, sticky="w", padx=(6, 0), pady=(8, 0))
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

        # update download status - shown only while an update downloads or waits
        self.upd_frame = ttk.Frame(main)
        self.upd_lbl = ttk.Label(self.upd_frame, text="", foreground="#555")
        self.upd_lbl.pack(anchor="w")
        self.upd_bar = ttk.Progressbar(self.upd_frame, mode="determinate")
        self.upd_bar.pack(fill="x", pady=(2, 0))

        if GITHUB_REPO:
            root.after(1500, self.check_updates)   # silent check on startup

    # ---------- thread-safe window updates ----------
    def ui(self, fn, *args):
        """Called from worker threads: run fn(*args) on the main (window) thread."""
        self.ui_queue.put((fn, args))

    def _poll_ui(self):
        try:
            while True:
                fn, args = self.ui_queue.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        try:
            self.root.after(50, self._poll_ui)
        except tk.TclError:
            pass                                    # window already closed

    # ---------- auto-update ----------
    def check_updates(self, manual=False):
        if self.update_state == "downloading":
            if manual:
                messagebox.showinfo("Update", "The update is already downloading.")
            return
        if self.update_state == "ready":
            if manual:
                self.offer_install()
            return

        def work():
            try:
                info = fetch_latest_release()
                self.ui(self.on_update_info, info, manual)
            except Exception as e:
                if manual:
                    self.ui(messagebox.showerror, "Update check failed",
                                    f"Could not check for updates.\n\n{e}")
        threading.Thread(target=work, daemon=True).start()

    def on_update_info(self, info, manual):
        latest, url, size = info
        if not (url and is_newer(latest, VERSION)):
            if manual:
                messagebox.showinfo("Up to date",
                                    f"You have the latest version ({VERSION}).")
            return
        self.update_version = latest
        self.update_file = os.path.join(tempfile.gettempdir(), f"PDF-to-JPG-Setup-{latest}.exe")
        if size and os.path.isfile(self.update_file) and os.path.getsize(self.update_file) == size:
            self.update_state = "ready"           # downloaded earlier, not installed yet
            self.offer_install()
            return
        mb = f" ({size / 1048576:.0f} MB)" if size else ""
        if not messagebox.askyesno(
                "Update available",
                f"Version {latest} is available (you have {VERSION}).\n\n"
                f"Download it now{mb}? It downloads in the background, "
                "so you can keep converting."):
            return
        self.start_download(url, size)

    def start_download(self, url, size):
        self.update_state = "downloading"
        self.upd_frame.pack(fill="x", pady=(10, 0))
        self.upd_bar.config(maximum=max(size, 1), value=0)
        self.upd_lbl.config(text=f"Downloading update {self.update_version}...")
        part = self.update_file + ".part"
        started = time.monotonic()
        last = [0.0]

        def prog(got, total):
            now = time.monotonic()
            if now - last[0] < 0.25 and got < (total or size):
                return                              # refresh the text 4 times a second
            last[0] = now
            self.ui(self.show_download, got, total or size, now - started)

        def work():
            try:
                download_file(url, part, prog)
                if size and os.path.getsize(part) != size:
                    raise IOError("The download was incomplete. Please try again.")
                os.replace(part, self.update_file)
                self.ui(self.download_done)
            except Exception as e:
                self.ui(self.update_failed, e)
        threading.Thread(target=work, daemon=True).start()

    def show_download(self, got, total, elapsed):
        mb = 1048576
        text = f"Downloading update {self.update_version}: {got / mb:.1f}"
        if total:
            self.upd_bar.config(maximum=total, value=got)
            text += f" of {total / mb:.1f} MB"
        else:
            text += " MB"
        speed = got / elapsed if elapsed > 0 else 0
        if speed:
            text += f"  ·  {speed / mb:.1f} MB/s"
            if total and got < total:
                left = int((total - got) / speed)
                text += f"  ·  {left // 60} min {left % 60} s left" if left >= 60 else f"  ·  {left} s left"
        self.upd_lbl.config(text=text)

    def download_done(self):
        self.update_state = "ready"
        self.upd_bar.config(value=self.upd_bar.cget("maximum"))
        self.upd_lbl.config(text=f"Update {self.update_version} downloaded and ready to install.")
        if self.busy:
            self.offer_after_job = True             # ask when the conversion is finished
            return
        self.offer_install()

    def offer_install(self):
        if messagebox.askyesno(
                "Update ready",
                f"Version {self.update_version} is downloaded.\n\n"
                "Install it now? The app closes and reopens in a few seconds."):
            self.run_installer(self.update_file)
        else:
            self.upd_frame.pack(fill="x", pady=(10, 0))
            self.upd_lbl.config(text=f"Update {self.update_version} is ready. "
                                     "Click 'Check for updates' to install it.")

    def update_failed(self, err):
        self.update_state = None
        self.upd_lbl.config(text="Update download failed. Click 'Check for updates' to try again.")
        messagebox.showerror("Update failed", f"Could not download the update.\n\n{err}")

    def run_installer(self, path):
        # The installer updates the files silently and relaunches the app.
        save_settings(self.current_settings())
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
    def _toggle_code(self):
        state = "normal" if self.by_code.get() else "disabled"
        self.code_entry.config(state=state)
        self.label_entry.config(state=state)

    def _code_defaults(self):
        self.code_pattern.set(DEFAULT_CODE_PATTERN)
        self.code_label.set(DEFAULT_CODE_LABEL)

    def current_settings(self):
        return {"dpi": self.dpi.get(), "quality": int(self.quality.get()),
                "format": self.fmt.get(), "pattern": self.pattern.get(),
                "output_folder": self.custom_out.get(),
                "by_code": bool(self.by_code.get()), "code_pattern": self.code_pattern.get(),
                "code_label": self.code_label.get(), "skip_blank": bool(self.skip_blank.get())}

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
        if self.by_code.get():
            try:
                compile_code_pattern(self.code_pattern.get())
            except ValueError as e:
                messagebox.showerror("Invalid item code pattern", str(e))
                return
        save_settings(self.current_settings())
        self.busy = True
        self.open_btn.config(state="disabled")
        self.drop.config(text="Converting... please wait", cursor="watch")
        job = dict(dpi=dpi, quality=int(self.quality.get()), fmt=self.fmt.get(),
                   pages=self.pages.get(), pattern=self.pattern.get(),
                   out_root=self.custom_out.get() or None,
                   by_code=bool(self.by_code.get()), code_pattern=self.code_pattern.get(),
                   code_label=self.code_label.get(), skip_blank=bool(self.skip_blank.get()))
        threading.Thread(target=self.worker, args=(files, job), daemon=True).start()

    def worker(self, files, job):
        done, errors, pages, notes = 0, [], 0, []
        for idx, f in enumerate(files, start=1):
            name = os.path.basename(f)

            def prog(i, total, name=name, idx=idx):
                self.ui(self.update_progress, name, idx, len(files), i, total)
            try:
                out_dir, n, rep = convert_pdf(f, progress=prog, **job)
                self.last_output = out_dir
                pages += n
                done += 1
                parts = []
                if job["by_code"]:
                    line = f"{rep['coded']} of {n} image(s) named by item code"
                    if rep["ocr"]:
                        line += f" ({rep['ocr']} read from scanned pages)"
                    if rep["no_code"]:
                        line += "; no code on page " + ", ".join(map(str, rep["no_code"][:20]))
                        if len(rep["no_code"]) > 20:
                            line += ", ..."
                    parts.append(line)
                if rep["blank"]:
                    parts.append(f"{len(rep['blank'])} blank page(s) skipped")
                if parts:
                    notes.append(f"{name}: " + "; ".join(parts))
            except Exception as e:
                errors.append(f"{name}: {e}")
        self.ui(self.finish, done, pages, errors, notes)

    def update_progress(self, name, fidx, fcount, page, total):
        self.bar.config(maximum=total, value=page)
        prefix = f"[{fidx}/{fcount}] " if fcount > 1 else ""
        self.status.config(text=f"{prefix}{name} — page {page} of {total}")

    def finish(self, done, pages, errors, notes=()):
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
            extra = ("\n\n" + "\n".join(notes)) if notes else ""
            if messagebox.askyesno("Finished",
                                   f"{pages} image(s) created.{extra}\n\nOpen the output folder?"):
                self.open_last()
        if self.offer_after_job and self.update_state == "ready":
            self.offer_after_job = False
            self.offer_install()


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
