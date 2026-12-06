"""Talks to a Tela server (`tela serve`) that the user started on this computer. Used only by H3 Engine SY.

Audited exception to the no-network rule (docs/SY-NODE-STANDARD.md, section 3): this file may use `urllib`, but
only when the user picks the Tela engine on the node, and only to 127.0.0.1 or localhost. Any other host is refused.
No file is downloaded, nothing is uploaded off the computer: Tela reads the first frame from disk and writes the
mp4 to the ComfyUI temp folder itself.
"""
import json
import urllib.error
import urllib.request

LOCAL_HOSTS = ("127.0.0.1", "localhost")
HEALTH_TIMEOUT = 3
RENDER_TIMEOUT = 3600


class TelaError(RuntimeError):
    """Tela could not be reached or refused the job. The message is plain words."""


def base_url(address):
    """'127.0.0.1:8765' -> 'http://127.0.0.1:8765'. Refuses any host that is not this computer."""
    addr = str(address or "").strip()
    for prefix in ("http://", "https://"):
        if addr.lower().startswith(prefix):
            addr = addr[len(prefix):]
    addr = addr.rstrip("/")
    host, _, port = addr.partition(":")
    if host not in LOCAL_HOSTS:
        raise TelaError("the Tela address must be on this computer (127.0.0.1 or localhost), got '%s'." % address)
    if not port.isdigit() or not (0 < int(port) < 65536):
        raise TelaError("the Tela address needs a port, for example 127.0.0.1:8765 (got '%s')." % address)
    return "http://%s:%s" % (host, port)


def _call(url, body=None, timeout=HEALTH_TIMEOUT):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", "replace")[:600]
        try:
            text = json.loads(text).get("error", text)
        except Exception:  # not JSON: keep the raw text
            pass
        raise TelaError("Tela refused the job (HTTP %d): %s" % (e.code, text))
    except (urllib.error.URLError, OSError) as e:
        raise TelaError("no Tela server answers at %s (%s). Start it with `tela serve`." % (url.rsplit("/", 1)[0], e))
    except ValueError:
        raise TelaError("Tela sent an answer that is not JSON.")


def health(address):
    """The server's /health answer. Raises TelaError when no ready server answers."""
    res = _call(base_url(address) + "/health")
    if not res.get("ok") or not res.get("ready", True):
        raise TelaError("the Tela server answers but is not ready yet: %s" % json.dumps(res)[:300])
    return res


def render(address, request):
    """POST /render. Returns Tela's JSON answer (out, wall_ms, dit_ms ...). Raises TelaError."""
    res = _call(base_url(address) + "/render", request, timeout=RENDER_TIMEOUT)
    if not res.get("ok"):
        raise TelaError("Tela could not render: %s" % (res.get("error") or json.dumps(res)[:400]))
    return res


def free(address):
    """POST /free: Tela gives most of its card memory back (it reloads in under a second next time)."""
    return _call(base_url(address) + "/free", {}, timeout=60)
