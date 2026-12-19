"""Cover / hero / logo artwork for games.

1. Steam's own local cache (Steam\\appcache\\librarycache\\<appid>\\...) - no network.
2. Optional: Steam's public CDN. For non-Steam games (cracked, Epic, local...) the game *name*
   is looked up with Steam's store search to find a matching app id. Only the name is sent.
3. Games that aren't on Steam (Xbox / Store apps, Roblox, Fortnite, Minecraft…) are looked up in
   the Microsoft Store catalog (Poster -> cover, SuperHeroArt -> background). CurseForge modpacks
   keep their own thumbnails.
4. The user can set their own cover / background (image file or web link) per game.
Everything downloaded is cached in %APPDATA%\\GameLauncher\\art.
"""

import hashlib
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

import scanner
from library import APP_DIR, display_name

ART_DIR = os.path.join(APP_DIR, "art")
APPID_CACHE = os.path.join(ART_DIR, "appids.json")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) GameLauncher/2.0"}

LOCAL_FILES = {
    "cover": ["library_600x900.jpg", "library_capsule.jpg", "library_600x900_2x.jpg"],
    "hero": ["library_hero.jpg"],
    "logo": ["logo.png"],
}
REMOTE_FILES = {"cover": ["library_600x900.jpg"], "hero": ["library_hero.jpg", "header.jpg"],
                "logo": ["logo.png"]}
CDNS = ["https://shared.cloudflare.steamstatic.com/store_item_assets/steam/apps/{a}/{f}",
        "https://cdn.cloudflare.steamstatic.com/steam/apps/{a}/{f}"]


MS_API = "https://displaycatalog.mp.microsoft.com/v7.0/"
MS_CACHE = os.path.join(ART_DIR, "msstore.json")
# local name -> the title the Microsoft Store sells it under
MS_ALIASES = {"minecraftjavaedition": "Minecraft: Java & Bedrock Edition for PC",
              "minecraftjava": "Minecraft: Java & Bedrock Edition for PC"}


def _ms_clean(title):
    """'Roblox - Xbox' / 'Minecraft for Windows' style store suffixes -> bare title."""
    prev = None
    while prev != title:
        prev = title
        title = re.sub(r"\s*[-–:]?\s*(xbox( one| series x\|s)?|for (windows( 1[01])?|pc)|\(pc\)|"
                       r"windows( 1[01])? edition|pc|windows)\s*$", "", title.strip(), flags=re.I)
    return title


def _norm(s):
    s = re.sub(r"[™®©]", "", s.lower())
    s = re.sub(r"\b(the|edition|goty|game of the year|definitive|remastered|deluxe|complete)\b", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def _name_entry_ok(v):
    """A cached Steam name: the name, or {"miss": unix time} when the store didn't know it."""
    if isinstance(v, str):
        return bool(v)  # an empty name is damage: drop it so the name is looked up again
    miss = v.get("miss") if isinstance(v, dict) else None
    return isinstance(miss, (int, float)) and not isinstance(miss, bool)


class Art:
    def __init__(self):
        os.makedirs(ART_DIR, exist_ok=True)
        self.steam = scanner.steam_path()
        self.lock = threading.RLock()  # re-entrant: _load_names() takes it, also when called with it held
        self.key_locks = {}
        try:
            with open(APPID_CACHE, "r", encoding="utf-8") as f:
                self.appids = json.load(f)
        except (OSError, ValueError):
            self.appids = {}

    def _klock(self, key):
        with self.lock:
            return self.key_locks.setdefault(key, threading.Lock())

    # ------------------------------------------------------------ local
    def _local(self, appid, kind):
        if not self.steam:
            return None
        cache = os.path.join(self.steam, "appcache", "librarycache")
        d = os.path.join(cache, appid)
        if os.path.isdir(d):
            for name in LOCAL_FILES[kind]:
                for root, _dirs, files in os.walk(d):
                    if name in files:
                        return os.path.join(root, name)
        for name in LOCAL_FILES[kind]:  # old flat layout: <appid>_library_600x900.jpg
            p = os.path.join(cache, f"{appid}_{name}")
            if os.path.isfile(p):
                return p
        return None

    # ------------------------------------------------------------ remote
    def _remote(self, appid, kind):
        base = os.path.join(ART_DIR, f"{appid}_{kind}")
        for ext in (".jpg", ".png"):
            if os.path.isfile(base + ext):
                return base + ext
        if os.path.isfile(base + ".miss"):
            return None
        with self._klock(base):
            for ext in (".jpg", ".png"):
                if os.path.isfile(base + ext):
                    return base + ext
            for fname in REMOTE_FILES[kind]:
                for cdn in CDNS:
                    try:
                        req = urllib.request.Request(cdn.format(a=appid, f=fname), headers=UA)
                        with urllib.request.urlopen(req, timeout=8) as r:
                            data = r.read()
                        if len(data) > 2000:
                            out = base + os.path.splitext(fname)[1]
                            with open(out, "wb") as f:
                                f.write(data)
                            return out
                    except Exception:
                        continue
            open(base + ".miss", "w").close()
        return None

    def _lookup_appid(self, name):
        key = _norm(name)
        if not key:
            return None
        if key in self.appids:
            return self.appids[key]
        with self._klock("appid:" + key):
            if key in self.appids:
                return self.appids[key]
            found = None
            try:
                q = urllib.parse.urlencode({"term": name, "l": "english", "cc": "US"})
                req = urllib.request.Request("https://store.steampowered.com/api/storesearch/?" + q, headers=UA)
                with urllib.request.urlopen(req, timeout=8) as r:
                    items = json.load(r).get("items", [])
                found = next((str(it["id"]) for it in items if _norm(it.get("name", "")) == key), None)
                if not found:
                    for it in items:
                        n = _norm(it.get("name", ""))
                        short, long_ = sorted((n, key), key=len)
                        extra = long_[len(short):]
                        # "subnautica" must not match "subnautica2" (a different game)
                        if len(short) >= 5 and long_.startswith(short) and len(short) / len(long_) > 0.75 \
                                and not re.fullmatch(r"\d+|i{1,3}|iv|v|vi{0,3}|remake|2077", extra):
                            found = str(it["id"])
                            break
            except Exception:
                return None  # network problem: don't cache, try again later
            with self.lock:
                self.appids[key] = found
                try:
                    with open(APPID_CACHE, "w", encoding="utf-8") as f:
                        json.dump(self.appids, f)
                except OSError:
                    pass
            return found

    # ------------------------------------------------------------ VR info
    def _load_vr(self):
        if not hasattr(self, "vrcats"):
            try:
                with open(os.path.join(ART_DIR, "vrcats.json"), "r", encoding="utf-8") as f:
                    self.vrcats = json.load(f)
            except (OSError, ValueError):
                self.vrcats = {}
        return self.vrcats

    # ------------------------------------------------------------ real names for "appid_123" Steam games
    def _load_names(self):
        with self.lock:  # loaded once, even when two threads ask at the same time
            if not hasattr(self, "steamnames"):
                try:
                    with open(os.path.join(ART_DIR, "steamnames.json"), "r", encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    data = {}
                # a damaged or hand-edited file: keep only names and {"miss": time} entries
                self.steamnames = {k: v for k, v in data.items() if _name_entry_ok(v)} if isinstance(data, dict) else {}
            return self.steamnames

    def steam_name(self, appid):
        """The store name of a Steam app from the cache, or None (no network)."""
        v = self._load_names().get(str(appid))
        return v if isinstance(v, str) and v else None

    NAME_RETRY = 24 * 3600  # an app the store doesn't know (or no internet): ask again a day later

    def fetch_steam_name(self, appid):
        """Ask Steam's store for an app's name (only the app id is sent). Cached; None if unknown."""
        appid = str(appid)
        with self.lock:
            names = self._load_names()
            v = names.get(appid)
        if isinstance(v, str) and v:
            return v
        if isinstance(v, dict) and time.time() - v.get("miss", 0) < self.NAME_RETRY:
            return None
        name = ""
        try:
            url = f"https://store.steampowered.com/api/appdetails?appids={urllib.parse.quote(appid)}&filters=basic"
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10) as r:
                data = json.load(r).get(appid) or {}
            name = ((data.get("data") or {}).get("name") or "").strip() if data.get("success") else ""
        except Exception:
            pass
        with self.lock:
            names[appid] = name or {"miss": time.time()}
            path = os.path.join(ART_DIR, "steamnames.json")
            try:
                os.makedirs(ART_DIR, exist_ok=True)
                with open(path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(names, f, ensure_ascii=False)
                os.replace(path + ".tmp", path)
            except OSError:
                pass
        return name or None

    def appid_of(self, g, online):
        appid = g.get("appid") or (g["id"][6:] if g.get("id", "").startswith("steam:") else None)
        if appid or g.get("art_lookup") is False or g.get("cover_url") or not online:
            return appid
        return self._lookup_appid(display_name(g))

    def vr_category(self, appid):
        """'only' | 'supported' | 'none' from the cache, or None if not fetched yet."""
        return self._load_vr().get(appid) if appid else "none"

    def fetch_vr_category(self, appid):
        cats = self._load_vr()
        if appid in cats:
            return cats[appid]
        try:
            url = f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=categories"
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10) as r:
                data = json.load(r).get(str(appid)) or {}
        except Exception:
            return None
        ids = {c.get("id") for c in (data.get("data") or {}).get("categories", [])} if data.get("success") else set()
        val = "only" if 54 in ids else "supported" if ids & {31, 53} else "none"
        with self.lock:
            cats[appid] = val
            try:
                with open(os.path.join(ART_DIR, "vrcats.json"), "w", encoding="utf-8") as f:
                    json.dump(cats, f)
            except OSError:
                pass
        return val

    # ------------------------------------------------------------ public
    def _url(self, url, key):
        """Download an image from a known URL (e.g. a CurseForge modpack thumbnail), cached."""
        base = os.path.join(ART_DIR, "u_" + re.sub(r"[^a-z0-9]", "_", key.lower())[-60:])

        def cached():
            for e in (".jpg", ".png", ".webp", ".gif"):
                if os.path.isfile(base + e):
                    return base + e
            return None
        hit = cached()
        if hit:
            return hit
        if os.path.isfile(base + ".miss"):
            return None
        with self._klock(base):
            hit = cached()
            if hit:
                return hit
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=15) as r:
                    data = r.read(25 * 1024 * 1024)
                # the extension comes from the bytes: store / CDN links often have none
                ext = (".jpg" if data[:3] == b"\xff\xd8\xff" else ".png" if data[:8] == b"\x89PNG\r\n\x1a\n"
                       else ".webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP"
                       else ".gif" if data[:4] == b"GIF8" else None)
                if ext and len(data) > 500:
                    with open(base + ext, "wb") as f:
                        f.write(data)
                    return base + ext
            except Exception:
                return None
            open(base + ".miss", "w").close()
        return None

    # ------------------------------------------------------------ Microsoft Store
    def _ms_cache(self):
        if not hasattr(self, "ms"):
            try:
                with open(MS_CACHE, "r", encoding="utf-8") as f:
                    self.ms = json.load(f)
            except (OSError, ValueError):
                self.ms = {}
        return self.ms

    @staticmethod
    def _ms_json(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10) as r:
            return json.load(r)

    def _ms_images(self, g):
        """{'cover': url, 'hero': url} from the Microsoft Store catalog (no account / key needed).

        Xbox / Store apps are looked up by their package family name; anything else by name.
        """
        gid = g.get("id", "")
        if gid.startswith("xbox:"):
            key = "pfn:" + gid[5:]
        else:
            name = display_name(g)
            key = _norm(name)
            if not key:
                return None
        cache = self._ms_cache()
        if key in cache:
            return cache[key]
        with self._klock("ms:" + key):
            if key in cache:
                return cache[key]
            try:
                product = None
                if key.startswith("pfn:"):
                    q = urllib.parse.urlencode({"alternateId": "PackageFamilyName", "value": key[4:], "market": "US",
                                                "languages": "en-US", "fieldsTemplate": "details"})
                    products = self._ms_json(MS_API + "products/lookup?" + q).get("Products") or []
                    product = products[0] if products else None
                else:
                    query = MS_ALIASES.get(key, name)
                    want = _norm(_ms_clean(query))
                    q = urllib.parse.urlencode({"market": "US", "languages": "en-US",
                                                "productFamilyNames": "Games,Apps", "query": query})
                    data = self._ms_json(MS_API + "productFamilies/autosuggest?" + q)
                    pid = next((p["ProductId"] for res in data.get("Results", []) for p in res.get("Products", [])
                                if p.get("Type") in ("Game", "Application") and _norm(_ms_clean(p.get("Title", ""))) == want),
                               None)
                    if pid:
                        q = urllib.parse.urlencode({"bigIds": pid, "market": "US", "languages": "en-US"})
                        products = self._ms_json(MS_API + "products?" + q).get("Products") or []
                        product = products[0] if products else None
            except Exception:
                return None  # network problem: try again later
            found = None
            if product:
                imgs = {}
                for im in (product.get("LocalizedProperties") or [{}])[0].get("Images", []):
                    imgs.setdefault(im.get("ImagePurpose"), im)
                pick = {"cover": imgs.get("Poster"), "hero": imgs.get("SuperHeroArt") or imgs.get("TitledHeroArt")}
                found = {k: "https:" + v["Uri"] if v["Uri"].startswith("//") else v["Uri"]
                         for k, v in pick.items() if v and v.get("Uri")} or None
            with self.lock:
                cache[key] = found
                try:
                    with open(MS_CACHE, "w", encoding="utf-8") as f:
                        json.dump(cache, f)
                except OSError:
                    pass
            return found

    # ------------------------------------------------------------ public
    def get(self, g, kind, online=True):
        custom = g.get(kind + "_override")  # picked by the user: an image file or a web link
        if custom:
            if re.match(r"https?://", custom, re.I):
                p = self._url(custom, f"c_{g['id']}_{kind}_{hashlib.md5(custom.encode('utf-8')).hexdigest()[:10]}")
                if p:
                    return p
            elif os.path.isfile(custom):
                return custom
        local = g.get(kind + "_path")  # artwork shipped by a launcher (e.g. Meta store assets)
        if local and os.path.isfile(local):
            return local
        if g.get("cover_url") or g.get("id", "").startswith("curseforge:"):  # modpacks keep their own thumbnail
            return self._url(g["cover_url"], g["id"]) if g.get("cover_url") and kind == "cover" and online else None
        appid = None
        if g.get("art_lookup") is not False and not g.get("id", "").startswith("xbox:"):
            appid = g.get("appid") or (g["id"][6:] if g.get("id", "").startswith("steam:") else None)
            if appid:
                p = self._local(appid, kind)
                if p:
                    return p
            if not online:
                return None
            if not appid:
                appid = self._lookup_appid(display_name(g))
                if appid:
                    p = self._local(appid, kind)
                    if p:
                        return p
            if appid:
                p = self._remote(appid, kind)
                if p:
                    return p
        if not online or kind == "logo" or (appid and g.get("id", "").startswith("steam:")):
            return None
        # not on Steam: try the Microsoft Store catalog (Xbox / Minecraft / Roblox / Fortnite…)
        imgs = self._ms_images(g)
        url = (imgs or {}).get(kind)
        return self._url(url, f"ms_{_norm(display_name(g))}_{kind}") if url else None
