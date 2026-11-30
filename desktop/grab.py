"""Text from anywhere on the screen (the Windows program; desktop/app.py starts it): Ctrl+Alt+H freezes the screen under
the mouse, the user drags a box around some text, and Windows' own reader (server/engines/windows_engine.py) reads
it; the text is copied to the clipboard and shown until Esc or a click beside it.
The keys are also listed in the program's keyboard shortcuts sheet (web/js/app.js keys)."""
from __future__ import annotations

import base64
import ctypes
import io
import json
import threading
import time
import traceback
from ctypes import wintypes

MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, WM_HOTKEY, VK_H = 0x1, 0x2, 0x4000, 0x0312, 0x48  # Ctrl+Alt+H

PAGE = """<!doctype html><html lang="$LANG" dir="$DIR"><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;overflow:hidden;cursor:crosshair;user-select:none;font:15px "Segoe UI",Tahoma,sans-serif}
body{background:#000 url(data:image/jpeg;base64,$SHOT) 0 0/100% 100% no-repeat}
#dim{position:fixed;inset:0;background:#0007}
#box{position:fixed;display:none;border:2px solid #6ea8fe;box-shadow:0 0 0 9999px #0007}
#hint,#card{position:fixed;inset-inline:0;margin:auto;width:max-content;max-width:min(40rem,90vw);background:#1f2328;color:#f3f4f6;
border-radius:10px;box-shadow:0 8px 30px #0008}
#hint{top:1.25rem;padding:.55rem 1rem}
#card{top:50%;transform:translateY(-50%);display:none;padding:1rem 1.1rem;cursor:default;user-select:text}
#card p{margin:0 0 .6rem;color:#9ca3af;font-size:13px}
#card pre{margin:0;max-height:50vh;overflow:auto;white-space:pre-wrap;unicode-bidi:plaintext;font:inherit;font-size:16px;line-height:1.6}
</style></head><body><div id="dim"></div><div id="box"></div><div id="hint"></div>
<div id="card" role="dialog"><p id="say"></p><pre id="text"></pre></div>
<script>
const T = $TEXT, $ = (id) => document.getElementById(id);
const box = $('box'), card = $('card'), dim = $('dim');
$('hint').textContent = T.hint;
let start = null, busy = false, done = false;
const close = () => window.pywebview.api.close();
addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
addEventListener('pointerdown', (e) => {
  if (done) { if (!card.contains(e.target)) close(); return; }
  if (busy) return;
  start = [e.clientX, e.clientY]; dim.style.display = 'none'; box.style.display = 'block'; draw(e);
});
addEventListener('pointermove', (e) => { if (start) draw(e); });
function draw(e) {
  Object.assign(box.style, { left: Math.min(start[0], e.clientX) + 'px', top: Math.min(start[1], e.clientY) + 'px',
    width: Math.abs(e.clientX - start[0]) + 'px', height: Math.abs(e.clientY - start[1]) + 'px' });
}
addEventListener('pointerup', async (e) => {
  if (!start) return;
  const W = innerWidth, H = innerHeight, [x0, y0] = start;
  start = null;
  if (Math.abs(e.clientX - x0) < 6 || Math.abs(e.clientY - y0) < 6) { box.style.display = 'none'; dim.style.display = 'block'; return; }
  busy = true; $('hint').textContent = T.reading;
  const got = await window.pywebview.api.read(Math.min(x0, e.clientX) / W, Math.min(y0, e.clientY) / H,
    Math.max(x0, e.clientX) / W, Math.max(y0, e.clientY) / H);
  $('hint').style.display = 'none';
  $('say').textContent = got.error || (got.text ? T.copied : T.nothing);
  $('text').textContent = got.text || '';
  card.style.display = 'block'; done = true; busy = false;
});
</script></body></html>"""


def copy_text(text: str) -> bool:
    """Onto Windows' clipboard, as Unicode text."""
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    k.GlobalAlloc.restype = k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    u.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    data = text.encode("utf-16-le") + b"\0\0"
    h = k.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
    ctypes.memmove(k.GlobalLock(h), data, len(data))
    k.GlobalUnlock(h)
    for _ in range(10):  # another program may hold the clipboard for a moment
        if u.OpenClipboard(None):
            try:
                u.EmptyClipboard()
                return bool(u.SetClipboardData(13, h))  # CF_UNICODETEXT; the clipboard owns h from here
            finally:
                u.CloseClipboard()
        time.sleep(0.05)
    return False


def _screen_under_mouse(screens):
    pt = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    for s in screens:
        if s.x <= pt.x < s.x + s.width and s.y <= pt.y < s.y + s.height:
            return s
    return screens[0]


class _Api:
    """What the frozen screen's page asks of Python (pywebview js_api; fields starting with _ are not exposed)."""

    def __init__(self, shot, texts):
        self._shot, self._texts, self._window = shot, texts, None

    def read(self, x0, y0, x1, y1):
        from engines import EngineError, windows_engine
        W, H = self._shot.size
        part = self._shot.crop((round(x0 * W), round(y0 * H), round(x1 * W), round(y1 * H)))
        try:
            lines = windows_engine.run(part)
        except EngineError as e:
            return {"error": str(e)}
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return {"error": str(e)}
        # the reader gives each line's words in an Arabic page's order (a number ending an English line comes
        # first): an English line goes left to right, for pasting anywhere
        text = "\n".join(" ".join(w.text for w in (sorted(ln.words, key=lambda w: w.box[0])
                                                    if windows_engine._latin(ln.words) else ln.words))
                         for ln in lines).strip()
        if text and not copy_text(text):
            return {"text": text, "error": self._texts["notCopied"]}
        return {"text": text}

    def close(self):
        if self._window:
            self._window.destroy()


def grab(texts: dict, lang: str, direction: str, busy: threading.Lock) -> None:
    """The screen under the mouse, frozen in a window over it, to drag a box on. One at a time (busy)."""
    import webview
    from PIL import ImageGrab

    if not busy.acquire(blocking=False):
        return
    try:
        s = _screen_under_mouse(webview.screens)
        shot = ImageGrab.grab(bbox=(s.x, s.y, s.x + s.width, s.y + s.height), all_screens=True).convert("RGB")
        buf = io.BytesIO()
        shot.save(buf, "JPEG", quality=90)
        page = (PAGE.replace("$LANG", lang).replace("$DIR", direction).replace("$TEXT", json.dumps(texts))
                .replace("$SHOT", base64.b64encode(buf.getvalue()).decode()))
        api = _Api(shot, texts)
        win = api._window = webview.create_window("Harf OCR", html=page, js_api=api, screen=s, fullscreen=True,
                                                 frameless=True, on_top=True, focus=True, background_color="#000000")
        win.events.closed += busy.release
    except Exception:
        traceback.print_exc()
        busy.release()


def start(texts: dict, lang: str, direction: str) -> bool:
    """Listens for the keys while the program runs, on a thread of its own with the message loop Windows posts them
    to. texts: {hint, reading, copied, nothing, notCopied}, in the interface's language. False when another program
    holds the keys."""
    busy, ready, ok = threading.Lock(), threading.Event(), []

    def listen():
        u = ctypes.windll.user32
        ok.append(bool(u.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_H)))
        ready.set()
        if not ok[0]:
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                threading.Thread(target=grab, args=(texts, lang, direction, busy), daemon=True, name="grab").start()

    threading.Thread(target=listen, daemon=True, name="grab-keys").start()
    ready.wait(5)
    return bool(ok and ok[0])
