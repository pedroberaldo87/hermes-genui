# Real-browser regression: inside a Hermes Desktop reply, a board's tables and paragraphs keep the sizes the blocks set.
#
# Two of Desktop's own rules reach into anything drawn inside a reply (copied below from
# apps/desktop/src/styles.css and components/assistant-ui/thread/redesign.css):
#   [data-slot='aui_assistant-message-content'] .aui-md :where(p, li, blockquote, table, pre) { font-size: inherit }
#   :root[data-shell='portal'] :is(...) .aui-md table { font-size: var(--conversation-tool-font-size) }
# The second moved a table's cells to the chat's smaller "tool" size (12px at 100% instead of 13.5px), and the first
# flattened the sizes blocks set on their own <p> and <li> to the board's 14px (a 10px card tag drew at 14px).
#
# This probe feeds headless Chrome the plugin's OWN stylesheets, in the order web/src/styles/index.ts joins them,
# and one board drawn twice:
# - bare: no host at all (hermes dashboard, a page): the sizes the blocks have always shipped;
# - desktop: inside a reply at 100%, with both Desktop rules: every size must equal bare.
# Skips only when no Chrome/Chromium binary exists on this machine.
from __future__ import annotations

import html as html_mod
import json
import re
import subprocess
import tempfile
from pathlib import Path

import pytest

from test_table_pick_width import find_chrome

SRC = Path(__file__).resolve().parents[1] / "web" / "src"

DESKTOP_RULES = """
[data-slot='aui_assistant-message-content'] .aui-md :where(p, li, blockquote, table, pre) { font-size: inherit; }
:root[data-shell='portal'] :is([data-slot='aui_assistant-message-content'], [data-room-transcript]) .aui-md table {
  font-size: var(--conversation-tool-font-size);
}
"""

# (probe name, CSS selector inside the board) -> each is a piece the reader sees.
PROBES = {
    "heading": ".hb-heading",
    "text": ".hb-text",
    "table caption": ".hb-table-caption",
    "table header": ".hb-table th button",
    "table cell": ".hb-table td.hb-wrap",
    "structured cell": ".hb-table-grid td",
    "briefing line (p)": "p.hb-brief-line",
    "result body (p)": "p.hb-result-body",
    "steps text (p)": "p.hb-steps-text",
    "card tag (li)": "li.hb-card-tag",
}

BOARD = """
<div class="hb-blocks">
  <div class="hb-heading">Facts</div>
  <div class="hb-text">A line of board text.</div>
  <div class="hb-card hb-table-card">
    <div class="hb-chart-title hb-table-caption">Caption</div>
    <div class="hb-table-scroll"><table class="hb-table"><thead><tr><th><button type="button">Topic</button></th>
      </tr></thead><tbody><tr><td class="hb-first">Today</td><td class="hb-wrap">A cell that may wrap.</td></tr>
    </tbody></table></div>
  </div>
  <div class="hb-card hb-table-structured"><table class="hb-table-grid"><tbody><tr><td>Typed cell</td></tr>
  </tbody></table></div>
  <p class="hb-brief-line">Briefing line</p>
  <p class="hb-result-body">Result body</p>
  <p class="hb-steps-text">Step text</p>
  <ul class="hb-card-tags"><li class="hb-card-tag">tag</li></ul>
</div>
"""


def stylesheet() -> str:
    index = (SRC / "styles" / "index.ts").read_text(encoding="utf-8")
    files = re.findall(r'^import \w+ from "(\.[^"]+\.css)";', index, re.M)
    assert len(files) > 30, "styles/index.ts changed shape; this probe reads its import list"
    return "\n".join((SRC / "styles" / f).resolve().read_text(encoding="utf-8") for f in files)


def fixture_html() -> str:
    def reply(host_id: str, text: str, tool: str) -> str:
        return (f'<div id="{host_id}" data-slot="aui_assistant-message-content" '
                f'style="--conversation-text-font-size:{text};--conversation-tool-font-size:{tool}">'
                f'<div class="aui-md prose">{BOARD}</div></div>')

    probes = json.dumps(PROBES)
    return f"""<!doctype html><html data-shell="portal"><head><meta charset="utf-8">
<style>{stylesheet()}</style><style>{DESKTOP_RULES}</style></head><body style="width:1100px">
<div id="bare">{BOARD}</div>
{reply("desktop", "14px", "12px")}
<pre id="out"></pre>
<script>
const probes = {probes};
const out = {{}};
for (const host of ["bare", "desktop"]) {{
  out[host] = {{}};
  for (const [name, sel] of Object.entries(probes)) {{
    const el = document.querySelector("#" + host + " " + sel);
    const cs = el && getComputedStyle(el);
    out[host][name] = el ? [parseFloat(cs.fontSize), parseFloat(cs.lineHeight) || null] : null;
  }}
}}
document.getElementById("out").textContent = JSON.stringify(out);
</script></body></html>"""


@pytest.fixture(scope="module")
def m() -> dict:
    chrome = find_chrome()
    if chrome is None:
        pytest.skip("no Chrome/Chromium binary on this machine")
    with tempfile.TemporaryDirectory() as work:
        page = Path(work) / "probe.html"
        page.write_text(fixture_html(), encoding="utf-8")
        profile = Path(work) / "profile"
        profile.mkdir()
        cmd = [
            str(chrome), "--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars",
            "--force-device-scale-factor=1", "--window-size=1400,1000", f"--user-data-dir={profile}",
            "--virtual-time-budget=2000", "--dump-dom", page.as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        found = re.search(r'<pre id="out"[^>]*>(.*?)</pre>', proc.stdout, re.S)
        assert found, f"probe never reported; chrome said: {proc.stderr[-500:]}"
        data = json.loads(html_mod.unescape(found.group(1)))
    missing = [f"{h}/{n}" for h, row in data.items() for n, v in row.items() if v is None]
    assert not missing, f"probe markup no longer matches the blocks: {missing}"
    return data


def test_a_board_outside_desktop_draws_the_sizes_it_always_shipped(m):
    # The px the blocks have always drawn; a host without Desktop's variables must see no change at all.
    assert m["bare"]["heading"][0] == 16
    assert m["bare"]["text"][0] == 14
    assert m["bare"]["table cell"][0] == 13.5
    assert m["bare"]["card tag (li)"][0] == 10


@pytest.mark.parametrize("name", list(PROBES))
def test_inside_a_reply_at_100_percent_every_piece_keeps_its_size(m, name):
    assert m["desktop"][name] == pytest.approx(m["bare"][name], abs=0.05), name

