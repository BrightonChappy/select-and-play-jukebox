"""Spotify, YouTube and TikTok inside the jukebox window, logged in to your own accounts.

These sites refuse to load inside a web page, so each one gets its own WebView2 browser
control, added to the jukebox's window and laid over the page area on its page (#/site/<name>).
They share the jukebox's browser storage, so you log in once and it is remembered.
Leaving the page only hides the site: whatever it is playing carries on.
The jukebox music pauses when one of them starts playing, and they pause when the music starts.
"""
import threading
import time

import server

SITES = {
    "spotify": "https://open.spotify.com/",
    "youtube": "https://www.youtube.com/",
    "tiktok": "https://www.tiktok.com/",
}
PAUSE_JS = {
    "spotify": """(() => {
  const b = document.querySelector('[data-testid=control-button-playpause]');
  let on = false; try { on = navigator.mediaSession.playbackState === 'playing'; } catch (e) {}
  if (b && (on || /pause/i.test(b.getAttribute('aria-label') || ''))) b.click();
})()""",
}
PAUSE_ALL = "document.querySelectorAll('audio,video').forEach(m => { try { m.pause(); } catch (e) {} })"

_main = None   # the pywebview window
_views = {}    # name -> WebView2 control
_shown = None
_lock = threading.Lock()


def _ui(fn):
    """Run fn on the window's own thread (WinForms controls may only be touched there)."""
    from System import Func, Type
    form = _main.native
    out = {}

    def call():
        out["r"] = fn(form)
    form.Invoke(Func[Type](call))
    return out.get("r")


def _make(form, name):
    from System import Uri
    from webview.platforms.edgechromium import WebView2
    main = form.browser.webview
    wv = WebView2()
    wv.CreationProperties = main.CreationProperties  # same storage and settings as the jukebox, so logins are kept
    wv.Visible = False
    form.Controls.Add(wv)

    def ready(sender, args):
        try:
            wv.CoreWebView2.IsDocumentPlayingAudioChanged += lambda s, a: _audio_changed()
        except Exception:
            pass
    wv.CoreWebView2InitializationCompleted += ready
    wv.Source = Uri(SITES[name])
    _views[name] = wv
    return wv


def show(name, x, y, w, h, vw, vh):
    """Lay the site over the page area: x, y, w, h in page pixels, vw x vh = the page's size."""
    global _shown
    if name not in SITES or _main is None or _main.native is None:
        return False

    def do(form):
        from System.Drawing import Rectangle
        wv = _views.get(name) or _make(form, name)
        cs = form.browser.webview.ClientSize
        sx, sy = cs.Width / max(vw, 1), cs.Height / max(vh, 1)
        wv.Bounds = Rectangle(int(x * sx), int(y * sy), max(1, int(w * sx)), max(1, int(h * sy)))
        for n, v in _views.items():
            v.Visible = n == name
        wv.BringToFront()
        return True
    with _lock:
        ok = _ui(do)
        _shown = name if ok else None
    return ok


def hide():
    global _shown
    if not _views or _main is None or _main.native is None:
        return

    def do(form):
        for v in _views.values():
            v.Visible = False
    with _lock:
        _ui(do)
        _shown = None


def reload(name):
    def do(form):
        from System import Uri
        wv = _views.get(name)
        if wv is not None:
            wv.Source = Uri(SITES[name])
    _ui(do)


def back(name):
    def do(form):
        wv = _views.get(name)
        if wv is not None and wv.CanGoBack:
            wv.GoBack()
    _ui(do)


def _playing():
    def do(form):
        out = []
        for n, v in _views.items():
            try:
                if v.CoreWebView2 is not None and v.CoreWebView2.IsDocumentPlayingAudio:
                    out.append(n)
            except Exception:
                pass
        return out
    try:
        return _ui(do) or []
    except Exception:
        return []


def _audio_changed():
    # this runs on the window's thread already; read the state just after it settles
    threading.Timer(0.2, lambda: setattr(server, "SITES_PLAYING", _playing())).start()


def pause_all():
    def do(form):
        for n, v in _views.items():
            try:
                if v.CoreWebView2 is not None:
                    v.CoreWebView2.ExecuteScriptAsync(PAUSE_JS.get(n, PAUSE_ALL))
            except Exception:
                pass
    try:
        _ui(do)
    except Exception:
        pass
    server.SITES_PLAYING = []


def _watch():
    while True:
        time.sleep(2)
        if _views:
            server.SITES_PLAYING = _playing()


def install(main_window):
    """Call before webview.start(): hooks the sites into the jukebox server."""
    global _main
    _main = main_window
    server.SITE_SHOW = show
    server.SITE_HIDE = hide
    server.SITE_PAUSE = pause_all
    server.SITE_RELOAD = reload
    server.SITE_BACK = back
    threading.Thread(target=_watch, daemon=True).start()
