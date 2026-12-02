# PDF to JPG Converter

Drag and drop PDF files and every page is saved as its own image (JPG, PNG, WebP or TIFF).
You can pick which pages to convert, choose the file name pattern, and your settings are remembered.
Optionally, each image is named after the item code printed on its page (scanned pages are read with offline OCR).
Comes with a Windows installer and automatic updates through GitHub Releases.

## One-time setup

1. Sign in to github.com and create a new **public** repository (for example `pdf-to-jpg`).
2. Upload everything in this folder to it, including the `.github` folder
   (on the repository page: **Add file > Upload files**, then drag all the files and folders in).

## Publishing a version (first release and every update)

1. On the repository page, open **Releases > Draft a new release**.
2. In **Choose a tag**, type a version such as `v1.0.0` and pick **Create new tag**.
3. Click **Publish release**.
4. Wait about 3 to 5 minutes. GitHub builds the app and attaches
   `PDF-to-JPG-Setup-1.0.0.exe` to the release (progress is under the **Actions** tab).
5. Download that file and install it, or send it to anyone who needs the app.

## Releasing an update

1. Change the code (edit `pdf_to_jpg.py` on GitHub or upload the new file).
2. Publish a new release with a higher tag, for example `v1.0.1`.

Installed copies check GitHub each time they start. When a newer version exists they
ask the user, download the new installer, install it silently and restart.
There is also a **Check for updates** button in the app.

## Notes

- The version number comes from the release tag. Tags must look like `v1.0.0`.
- The repository must be public, otherwise the app cannot see the releases.
- The installer is not code-signed, so Windows SmartScreen may show
  "Windows protected your PC" the first time. Click **More info > Run anyway**.
- `BUILD_EXE.bat` still builds a standalone .exe on your own PC for quick testing.
  That local build has no update check.
