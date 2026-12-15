"""SteamGridDB (https://www.steamgriddb.com) - community covers, backgrounds and logos.

Needs a free API key from https://www.steamgriddb.com/profile/preferences/api
Only game names / Steam app ids are sent, together with the user's key.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.steamgriddb.com/api/v2"
KEY_PAGE = "https://www.steamgriddb.com/profile/preferences/api"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GameLauncher/2.0"

# what each picker tab asks for
KINDS = {
    "cover": ("grids", {"dimensions": "600x900,342x482,660x930"}),
    "hero": ("heroes", {}),
    "logo": ("logos", {}),
}


class SGDBError(ValueError):
    """Shown to the user as-is (the server turns ValueErrors into error messages)."""


def _get(key, path, params=None):
    if not key:
        raise SGDBError("Add your SteamGridDB API key in Settings first.")
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}", "User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SGDBError("SteamGridDB rejected the API key. Check it in Settings.") from None
        if e.code == 404:
            return []
        raise SGDBError(f"SteamGridDB error {e.code}") from None
    except (OSError, ValueError) as e:
        raise SGDBError(f"Couldn't reach SteamGridDB ({e.__class__.__name__}).") from None
    if not data.get("success", True):
        raise SGDBError("; ".join(data.get("errors") or ["SteamGridDB request failed"]))
    return data.get("data") or []


def check_key(key):
    """Raises SGDBError if the key doesn't work."""
    _get(key, "/search/autocomplete/" + urllib.parse.quote("portal"))


def _game(g):
    year = ""
    if g.get("release_date"):
        try:
            import datetime
            year = str(datetime.datetime.fromtimestamp(int(g["release_date"]), datetime.timezone.utc).year)
        except (ValueError, OSError, OverflowError):
            pass
    return {"id": g.get("id"), "name": g.get("name") or "", "year": year, "verified": bool(g.get("verified"))}


def search(key, term):
    term = (term or "").strip()
    if not term:
        return []
    return [_game(g) for g in _get(key, "/search/autocomplete/" + urllib.parse.quote(term))[:12]]


def by_steam(key, appid):
    data = _get(key, f"/games/steam/{int(appid)}")
    return _game(data) if isinstance(data, dict) and data.get("id") else None


def images(key, game_id, kind):
    """Static, safe-for-work images for one game: [{url, thumb, w, h, style, score}]."""
    endpoint, extra = KINDS[kind]
    try:
        game_id = int(game_id)
    except (TypeError, ValueError):
        raise SGDBError("Pick a game first.") from None
    params = {"types": "static", "nsfw": "false", "humor": "any", **extra}
    out = []
    for page in (0, 1):
        items = _get(key, f"/{endpoint}/game/{int(game_id)}", {**params, "page": page})
        for it in items:
            if it.get("url"):
                out.append({"url": it["url"], "thumb": it.get("thumb") or it["url"], "w": it.get("width"),
                            "h": it.get("height"), "style": it.get("style") or "", "score": it.get("score", 0)})
        if len(items) < 50:
            break
    return out
