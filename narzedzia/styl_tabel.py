"""Po przeliczeniu w LibreOffice: przywraca styl tabel Excela (LibreOffice go pomija), wartości zostają.

    python3 styl_tabel.py <plik.xlsx> [<plik.xlsx> …]
"""
import os
import re
import shutil
import sys
import zipfile

STYL = ('<tableStyleInfo name="TableStyleMedium2" showFirstColumn="0" showLastColumn="0" '
        'showRowStripes="1" showColumnStripes="0"/>')


def popraw(sciezka):
    tymczasowy = sciezka + ".tmp"
    with zipfile.ZipFile(sciezka) as zin, zipfile.ZipFile(tymczasowy, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            dane = zin.read(info.filename)
            if re.match(r"xl/tables/table\d+\.xml$", info.filename) and b"tableStyleInfo" not in dane:
                dane = dane.replace(b"</table>", STYL.encode() + b"</table>")
            zout.writestr(info, dane)
    shutil.move(tymczasowy, sciezka)


if __name__ == "__main__":
    for p in sys.argv[1:]:
        popraw(p)
        print("styl tabel:", os.path.basename(p))
