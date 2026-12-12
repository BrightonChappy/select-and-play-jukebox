"""Spotify, YouTube and TikTok in their own jukebox windows, logged in to your own accounts.

The windows share the jukebox's browser storage, so you log in once and it is remembered.
Closing one only hides it (whatever it is playing carries on, like the jukebox itself);
its key on the jukebox brings it back. The jukebox music pauses when one of them starts
playing, and they pause when the jukebox music starts.
"""
import threading
import time

import webview

import server

SITES = {
    "spotify": ("Spotify", "https://open.spotify.com/"),
    "youtube": ("YouTube", "https://www.youtube.com/"),
    "tiktok": ("TikTok", "https://www.tiktok.com/"),
}

# is anything playing in the page? (media session first: Spotify's player isn't always in the page)
PLAYING_JS = """(() => {
  try { if (navigator.mediaSession && navigator.mediaSession.playbackState === 'playing') return true; } catch (e) {}
  return [...document.querySelectorAll('audio,video')].some(m => !m.paused && !m.ended && m.currentTime > 0 && !m.muted && m.volume > 0);
})()"""
PAUSE_JS = {
    "spotify": """(() => {
  const b = document.querySelector('[data-testid=control-button-playpause]');
  let on = false; try { on = navigator.mediaSession.playbackState === 'playing'; } catch (e) {}
  if (b && (on || /pause/i.test(b.getAttribute('aria-label') || ''))) b.click();
})()""",
}
PAUSE_ALL = "document.querySelectorAll('audio,video').forEach(m => { try { m.pause(); } catch (e) {} })"

_main = None
_wins = {}
_closing = False


def _keep_popups_inside():
    """Log-in buttons such as "Continue with Google" open a pop-up that has to talk back to the
    page that opened it. The jukebox sends pop-ups to your web browser, which breaks that, so
    in these windows WebView2 opens them itself instead."""
    try:
        from webview.platforms import edgechromium
    except Exception:
        return
    orig = edgechromium.EdgeChrome.on_new_window_request
    if getattr(orig, "_sites", False):
        return

    def on_new_window_request(self, sender, args):
        try:
            src = str(sender.Source)
            if not src.startswith("http://127.0.0.1") and not src.startswith("http://localhost"):
                return  # not handled: WebView2 opens its own pop-up window
        except Exception:
            pass
        return orig(self, sender, args)

    on_new_window_request._sites = True
    edgechromium.EdgeChrome.on_new_window_request = on_new_window_request


def open_site(name):
    """Show the site's window, opening it over the jukebox the first time."""
    if name not in SITES or _main is None:
        return False
    w = _wins.get(name)
    if w is not None:
        try:
            w.show()
            w.restore()
            w.on_top = True  # bring it to the front
            w.on_top = False
        except Exception:
            pass
        return True
    title, url = SITES[name]
    try:
        geo = dict(x=_main.x, y=_main.y, width=_main.width, height=_main.height)
    except Exception:
        geo = dict(width=1320, height=860)
    app = server.settings().get("name") if hasattr(server, "settings") else None
    w = webview.create_window(f"{title} · {app or 'Jukebox'}", url, min_size=(700, 500), background_color="#000000", **geo)

    def closing():
        if _closing:
            return True
        threading.Timer(0.05, w.hide).start()  # hide, don't close, so it keeps playing and stays logged in
        return False
    w.events.closing += closing
    w.events.closing._should_lock = True  # pywebview only honours "return False" when the handler runs in step
    _wins[name] = w
    return True


def pause_all():
    for name, w in list(_wins.items()):
        try:
            w.evaluate_js(PAUSE_JS.get(name, PAUSE_ALL))
        except Exception:
            pass
    server.SITES_PLAYING = []


def close_all(*_):
    global _closing
    _closing = True
    for w in list(_wins.values()):
        try:
            w.destroy()
        except Exception:
            pass


def _watch():
    while not _closing:
        playing = []
        for name, w in list(_wins.items()):
            try:
                if w.evaluate_js(PLAYING_JS) is True:
                    playing.append(name)
            except Exception:
                pass
        server.SITES_PLAYING = playing
        time.sleep(1.5)


def install(main_window):
    """Call before webview.start(): hooks the site windows into the jukebox server."""
    global _main
    _main = main_window
    _keep_popups_inside()
    server.SITE_OPEN = open_site
    server.SITE_PAUSE = pause_all
    main_window.events.closed += close_all
    threading.Thread(target=_watch, daemon=True).start()
