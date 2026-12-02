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
src.new_page().insert_text((72, 120), "Item code KEY-0000123A", fontsize=28)
png = src[0].get_pixmap(dpi=200).tobytes("png")
scan = pymupdf.open()
page = scan.new_page()
page.insert_image(page.rect, stream=png)          # an image-only page, like a scan
codes, used_ocr = p.page_codes(scan[0], p.compile_code_pattern(""))
assert used_ocr and codes == ["KEY-0000123A"], (codes, used_ocr)
print("OCR ok:", codes)
