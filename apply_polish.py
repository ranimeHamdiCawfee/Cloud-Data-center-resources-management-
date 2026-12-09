"""Run once from the project root:  python apply_polish.py
Adds the shared style to ui_common.setup_page (so every page gets it). Safe to run twice."""
import re
import sys

path = "ui_common.py"
src = open(path, encoding="utf-8").read()
if "apply_style" in src:
    print("ui_common.py already uses apply_style: nothing to do.")
    sys.exit(0)
if "import streamlit as st" not in src or "st.set_page_config(" not in src:
    print("Could not find 'import streamlit as st' and 'st.set_page_config(' in ui_common.py.")
    print("Do it by hand: add  'from ui_style import apply_style'  at the top, and call  apply_style()  "
          "just after st.set_page_config(...) in setup_page.")
    sys.exit(1)
src = src.replace("import streamlit as st\n", "import streamlit as st\n\nfrom ui_style import apply_style\n", 1)
src = re.sub(r"^(\s*)st\.set_page_config\([^\n]*\)\n",
             lambda m: (f'{m.group(1)}st.set_page_config(page_title="Cloud resource management", '
                        f'page_icon="🌐", layout="wide")\n{m.group(1)}apply_style()\n'),
             src, count=1, flags=re.M)
if "apply_style()" not in src:
    print("The call to st.set_page_config is written on several lines, so I did not change anything.")
    print("Do it by hand: add  'from ui_style import apply_style'  at the top, and call  apply_style()  "
          "just after st.set_page_config(...) in setup_page.")
    sys.exit(1)
open(path, "w", encoding="utf-8").write(src)
print("ui_common.py updated.")
