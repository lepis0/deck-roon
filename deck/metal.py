"""Genre, themes and home country of metal bands from Metal Archives."""

from __future__ import annotations

import html
import logging
import re
import time

import httpx

from . import lists
from .names import normalize, strip_brackets

log = logging.getLogger(__name__)

SITE = "https://www.metal-archives.com"
SEARCH = f"{SITE}/search/ajax-advanced/searching"
# robots.txt asks for this many seconds between requests.
CRAWL_DELAY = 3
# Bands sharing one name whose discographies are read to find the right one.
MAX_NAMESAKES = 6


class MetalArchivesError(Exception):
    pass


class Blocked(MetalArchivesError):
    """The site refuses this client, so more requests would not help."""


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>|<!--.*?-->", "", fragment, flags=re.S)).split())


def _links(cell: str, kind: str) -> list[tuple[str, str]]:
    """The (id, name) of every band or album link in a search result cell."""
    return [(id, _text(name)) for id, name in
            re.findall(rf'<a href="[^"]*/{kind}/[^"]*/(\d+)"[^>]*>(.*?)</a>', cell, flags=re.S)]


def bands_with_album(rows: list[list[str]], artist: str, album: str) -> list[str]:
    """Band ids in album search results where both names match."""
    ids = [id for row in rows
           if any(normalize(title) == normalize(album) for _, title in _links(row[1], "albums"))
           for id, name in _links(row[0], "bands") if normalize(name) == normalize(artist)]
    return list(dict.fromkeys(ids))


def bands_with_name(rows: list[list[str]], artist: str) -> list[str]:
    ids = [id for row in rows for id, name in _links(row[0], "bands") if normalize(name) == normalize(artist)]
    return list(dict.fromkeys(ids))


def has_album(discography: str, album: str, year: int | None) -> bool:
    """Whether the discography has the album from about the same year."""
    for row in re.findall(r"<tr>(.*?)</tr>", discography, flags=re.S):
        titles = _links(row, "albums")
        released = re.search(r"<td[^>]*>\s*(\d{4})\s*</td>", row)
        if (titles and normalize(titles[0][1]) == normalize(album)
                and (not year or not released or abs(int(released[1]) - year) <= 1)):
            return True
    return False


def parse_band(page: str) -> dict:
    fields = {_text(k).rstrip(":").lower(): v
              for k, v in re.findall(r"<dt>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, flags=re.S)}
    genre = _text(fields.get("genre", ""))
    if not genre:
        raise MetalArchivesError("bändin sivulta ei löytynyt genreä")
    country = re.search(r"/lists/([A-Z]{2})\b", fields.get("country of origin", ""))
    themes = _text(fields.get("themes") or fields.get("lyrical themes") or "")
    return {"genre": genre, "country": country[1] if country else "",
            "themes": "" if themes in ("N/A", "Unknown") else themes}


class MetalArchives:
    def __init__(self) -> None:
        # Cloudflare challenges HTTP/1.1 clients here.
        self.http = httpx.Client(http2=True, timeout=30, follow_redirects=True,
                                 headers={"user-agent": "deck-roon"})
        self.next_request = 0.0

    def _get(self, url: str, **params: str | int) -> httpx.Response:
        time.sleep(max(0.0, self.next_request - time.monotonic()))
        try:
            r = self.http.get(url, params=params or None)
            if r.status_code in (403, 429):
                raise Blocked(f"Metal Archives esti haun ({r.status_code})")
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise MetalArchivesError(f"Metal Archives: {e}") from e
        finally:
            self.next_request = time.monotonic() + CRAWL_DELAY
        return r

    def _search(self, kind: str, **params: str | int) -> list[list[str]]:
        try:
            return self._get(f"{SEARCH}/{kind}/", **params).json()["aaData"]
        except (ValueError, KeyError) as e:
            raise MetalArchivesError("Metal Archives: haun vastaus ei ole odotettua JSONia") from e

    def band_id(self, artist: str, album: str, year: int | None) -> str | None:
        """The band that made the album. A name alone is not enough: many bands
        share one, also with artists who play something else than metal."""
        title = strip_brackets(album).strip() or album
        ids = bands_with_album(self._search("albums", bandName=artist, releaseTitle=title), artist, album)
        if len(ids) == 1:
            return ids[0]
        ids = ids or bands_with_name(self._search("bands", bandName=artist, exactBandMatch=1), artist)
        for id in ids[:MAX_NAMESAKES]:
            if has_album(self._get(f"{SITE}/band/discography/id/{id}/tab/all").text, album, year):
                return id
        return None

    def lookup(self, artist: str, album: str, year: int | None) -> dict | None:
        """The band's details, None when Metal Archives does not have the album."""
        id = self.band_id(artist, album, year)
        if not id:
            return None
        url = f"{SITE}/bands/_/{id}"
        return {**parse_band(self._get(url).text), "url": url}


def add_details(archives: MetalArchives | None = None) -> str:
    """`deck genres`: looks up the albums of the weekly list that have not been looked
    up yet. Saves after each one, so that an interrupted run continues where it was."""
    albums = [a for a in (lists.load_curated() or {}).get("albums", []) if "metal" not in a]
    archives = archives or MetalArchives()
    found = failed = 0
    for a in albums:
        try:
            details = archives.lookup((a.get("artists") or [a["artist"]])[0], a["album"], a.get("year"))
        except Blocked as e:
            return f"{e}. Puuttuvat tiedot voi hakea myöhemmin komennolla deck genres."
        except MetalArchivesError as e:
            log.warning("%s – %s: %s", a["artist"], a["album"], e)
            failed += 1
            continue
        lists.update_album(a["id"], metal=details)
        found += details is not None
    status = f"Metal Archives: {found}/{len(albums)} albumia löytyi"
    return f"{status}, {failed} hakua epäonnistui" if failed else status
