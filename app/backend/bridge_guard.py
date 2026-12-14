"""Linux only (pywebview with GTK/WebKit): only the launcher's own page may call the launcher.

WebKit gives EVERY frame in the window access to pywebview's message channel "jsBridge" -
also the sandboxed plugin frames. pywebview cannot tell from which frame a message came,
so a plugin could call any launcher function directly (tested 2026-12-06 on Ubuntu).
On Windows (WebView2) frames have no such access; this module is not used there.

Fix: at start a random key is created. pywebview injects its script only into the main
page; we add a small piece there that puts the key into every message. Messages without
the right key (= from a plugin frame or any other foreign script) are dropped.
The key lives only in Python and in a closure of the main page - a cross-origin frame
cannot read either.

install() must run before the first window is created. If pywebview changed and the
patch does not fit, install() returns False and plugins stay off on Linux."""
import hmac
import json
import logging
import secrets

log = logging.getLogger("siccora.bridge")

TOKEN = secrets.token_urlsafe(32)
ACTIVE = False
_dropped = 0

# Runs in the main page right after pywebview's api.js: replaces the function that sends
# messages to Python with one that adds the key. The key only exists inside this closure.
_SNIPPET = """
;(function () {
  var t = %s;
  var h = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.jsBridge;
  if (!h || !window.pywebview) return;
  var post = h.postMessage.bind(h);
  var stringify = window.pywebview.stringify;
  window.pywebview._jsApiCallback = function (funcName, params, id) {
    return post(stringify({ funcName: funcName, params: params, id: id, t: t }));
  };
})();
"""


def install():
    """Patch pywebview's GTK bridge. Returns True when the protection is active."""
    global ACTIVE
    if ACTIVE:
        return True
    try:
        from webview import util
        from webview.platforms import gtk
        orig_load = util.load_js_files
        view_cls = gtk.BrowserView
        bridge_call = gtk.js_bridge_call
        if not callable(orig_load) or not hasattr(view_cls, "on_js_bridge_call"):
            raise RuntimeError("pywebview layout changed")
    except Exception as e:  # noqa: BLE001 - any mismatch means: stay safe, plugins stay off
        log.warning("bridge guard not installed: %r", e)
        return False

    snippet = _SNIPPET % json.dumps(TOKEN)

    def load_js_files(window, platform):
        js_code, finish_script = orig_load(window, platform)
        return js_code + snippet, finish_script

    def on_js_bridge_call(self, manager, message):
        global _dropped
        try:
            body = json.loads(message.get_js_value().to_string())
        except Exception:  # noqa: BLE001
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("t"), str) \
                or not hmac.compare_digest(body["t"], TOKEN):
            _dropped += 1
            if _dropped <= 5:
                name = body.get("funcName") if isinstance(body, dict) else None
                log.warning("dropped a launcher call without key (from a frame or foreign script): %r", str(name)[:60])
            return
        if body.get("funcName") == "_pywebviewAlert":
            return  # the launcher does not use alert(); nothing may open dialogs this way
        bridge_call(self.pywebview_window, body["funcName"], body["params"], body["id"])

    util.load_js_files = load_js_files
    view_cls.on_js_bridge_call = on_js_bridge_call
    ACTIVE = True
    return True


def plugins_supported():
    """Plugins are allowed on Windows (WebView2 keeps frames away from the bridge) and on
    Linux only while this guard is active."""
    import os
    return os.name == "nt" or ACTIVE
