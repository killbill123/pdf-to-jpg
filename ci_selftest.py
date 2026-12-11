"""Run by the GitHub build on Windows: checks the window opens and item-code OCR works."""
import pymupdf
import pdf_to_jpg as p
from tkinterdnd2 import TkinterDnD

root = TkinterDnD.Tk()
app = p.App(root)
root.update()
app.on_close()
print("UI ok")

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
