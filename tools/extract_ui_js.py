"""Write the <script> part of ui/index.html to a .js file, so CI can syntax-check it with `node --check`.

Usage: python tools/extract_ui_js.py build/ui.js
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(out):
    with open(os.path.join(ROOT, "ui", "index.html"), encoding="utf-8") as f:
        html = f.read()
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    if not scripts:
        sys.exit("no <script> found in ui/index.html")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n;\n".join(scripts))
    print(f"wrote {out} ({sum(map(len, scripts))} chars)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "build", "ui.js"))
