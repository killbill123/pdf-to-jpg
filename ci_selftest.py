"""Run by the GitHub build on Windows: checks the window opens and item-code OCR works."""
import pymupdf
import pdf_to_jpg as p
from tkinterdnd2 import TkinterDnD

import os
import tempfile
import threading
import time
import http.server
import functools

root = TkinterDnD.Tk()
app = p.App(root)
root.update()

# --- update download in the background, from a local test server ---
tmp = tempfile.mkdtemp()
payload = os.urandom(3 * 1048576)
with open(os.path.join(tmp, "setup.exe"), "wb") as f:
    f.write(payload)
handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=tmp)
server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
offered = []
app.offer_install = lambda: offered.append(app.update_file)
app.update_version = "9.9.9"
app.update_file = os.path.join(tmp, "PDF-to-JPG-Setup-9.9.9.exe")
app.busy = True                                   # pretend a conversion is running
app.start_download(f"http://127.0.0.1:{server.server_address[1]}/setup.exe", len(payload))
end = time.time() + 30
while app.update_state != "ready" and time.time() < end:
    root.update()
    time.sleep(0.02)
assert app.update_state == "ready", app.update_state
with open(app.update_file, "rb") as f:
    assert f.read() == payload, "downloaded file differs"
assert not offered and app.offer_after_job, "must wait for the conversion to finish"
app.finish(0, 0, [])                              # conversion ends -> install is offered
assert offered == [app.update_file], offered
app.show_download(10 * 1048576, 50 * 1048576, 5.0)
root.update()
assert "10.0 of 50.0 MB" in app.upd_lbl.cget("text") and "s left" in app.upd_lbl.cget("text"), app.upd_lbl.cget("text")
server.shutdown()
app.on_close()
print("UI ok, background update download ok")

assert p.tessdata_dir(), "tessdata/eng.traineddata is missing"
src = pymupdf.open()
pg = src.new_page()
pg.insert_text((72, 120), "Itemcode: KEY-0000123A", fontsize=28)
pg.insert_text((72, 200), "COM-025984  TAG-000031", fontsize=28)
png = src[0].get_pixmap(dpi=200).tobytes("png")
scan = pymupdf.open()
page = scan.new_page()
page.insert_image(page.rect, stream=png)          # an image-only page, like a scan
code, used_ocr = p.page_code(scan[0], p.compile_code_pattern(""))
assert used_ocr and code == "KEY-0000123A", (code, used_ocr)
print("OCR ok:", code)

rep = pymupdf.open()
for n, item in enumerate(["Itemcode: BRT-0000007A", None, "Itemcode: BRT-0000009A", None], start=1):
    pg = rep.new_page()
    pg.insert_text((200, 40), "CEBU RICORDI, INC.", fontsize=12)
    pg.insert_text((400, 60), f"Page {n} of 4", fontsize=10)
    if item:
        pg.insert_text((40, 100), item, fontsize=12)
        pg.insert_text((40, 130), "FIGURINE CAT FAT LARGE", fontsize=12)
hdr = p.header_lines(rep)
rx = p.compile_code_pattern("")
assert [p.is_blank(pg, rx, hdr) for pg in rep] == [False, True, False, True], "blank page check failed"
assert not p.is_blank(scan[0], rx, hdr), "scanned item page must not be blank"
print("Blank page check ok")

out_root = tempfile.mkdtemp()
pdf_path = os.path.join(out_root, "report.pdf")
rep.save(pdf_path)
for fmt, ext in p.FORMATS.items():               # every format still works after trimming
    out, n, r = p.convert_pdf(pdf_path, out_root=out_root, fmt=fmt, dpi=50, by_code=True)
    assert n == 2 and sorted(os.listdir(out)) == [f"BRT-0000007A.{ext}", f"BRT-0000009A.{ext}"], (fmt, os.listdir(out))
print("Convert ok:", ", ".join(p.FORMATS))
