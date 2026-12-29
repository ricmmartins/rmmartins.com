"""Falha se alguma página publicada aponta para uma imagem local que não existe.

Uso: python3 scripts/check_images.py <host>   (depois do build do Hugo, na raiz do repo)
"""
import glob
import html
import os
import re
import sys
from urllib.parse import unquote, urljoin, urlparse

HOST = sys.argv[1]
KNOWN = "scripts/known_missing_images.txt"  # ausências já conhecidas, uma por linha
known = set(open(KNOWN, encoding="utf-8").read().split()) if os.path.isfile(KNOWN) else set()
IMG = re.compile(r'(?:src|href)="?([^"\s>]+\.(?:png|jpe?g|gif|webp|svg))(?=["\s>?])', re.I)
missing = {}
for page in glob.glob("public/**/index.html", recursive=True):
    base = f"https://{HOST}" + page[len("public"):-len("index.html")]
    with open(page, encoding="utf-8", errors="replace") as fh:
        for raw in IMG.findall(fh.read()):
            url = urlparse(urljoin(base, html.unescape(raw)))
            if url.netloc.removeprefix("www.") != HOST:
                continue
            path = unquote(url.path)
            if path not in known and not os.path.isfile("public" + path):
                missing.setdefault(path, base)

for path, base in sorted(missing.items()):
    print(f"imagem ausente: {path}  (em {base})")
if missing:
    sys.exit(1)
print("Imagens OK")
