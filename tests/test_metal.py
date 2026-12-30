import pytest

from deck import lists
from deck.metal import (Blocked, MetalArchives, MetalArchivesError, add_details, bands_with_album,
                        bands_with_name, has_album, parse_band)

SITE = "https://www.metal-archives.com"


def band(name, id):
    return f'<a href="{SITE}/bands/{name}/{id}" title="{name} (SE)">{name}</a>'


def release(title, id):
    return f'<a href="{SITE}/albums/X/Y/{id}">{title}</a> <!-- 18.05 -->'


def disc_row(title, year):
    return f'<tr>\n<td><a href="{SITE}/albums/X/Y/1" class="album">{title}</a></td>' \
           f'<td class="album">Full-length</td><td class="album">{year}</td></tr>'


BAND_PAGE = f"""<dl><dt>Country of origin:</dt> <dd><a href="{SITE}/lists/SE">Sweden</a></dd>
<dt>Status:</dt><dd class="active">Active</dd></dl>
<dl><dt>Genre:</dt><dd>Melodic Black Metal</dd> <dt>Themes:</dt><dd>Evil, Death &amp; Darkness</dd></dl>"""


def test_album_search_needs_both_names():
    rows = [[band("Naglfar", 618), release("Pariah", 1), "Full-length"],
            [band("Naglfar", 9), release("Pariah's Return", 2), "Demo"],
            [band("Naglfar Cult", 7), release("Pariah", 3), "Demo"]]
    assert bands_with_album(rows, "Naglfar", "Pariah (Remastered)") == ["618"]


def test_band_search_skips_similar_names():
    rows = [[band("Stone", 5552), "Thrash Metal"], [band("Stone Age", 1), "Doom Metal"]]
    assert bands_with_name(rows, "STONE") == ["5552"]


def test_discography_checks_title_and_year():
    page = disc_row("Vittra", 1995) + disc_row("Triade II: Hemera", 2022)
    assert has_album(page, "Triade II : Hemera", 2022)
    assert not has_album(page, "Vittra", 1974)
    assert not has_album(page, "Pariah", 1995)


def test_parse_band():
    assert parse_band(BAND_PAGE) == {"genre": "Melodic Black Metal", "country": "SE",
                                     "themes": "Evil, Death & Darkness"}
    assert parse_band(BAND_PAGE.replace("Evil, Death &amp; Darkness", "N/A"))["themes"] == ""
    with pytest.raises(MetalArchivesError):
        parse_band("<html>Just a moment...</html>")


def test_namesakes_are_told_apart_by_discography(monkeypatch):
    archives = MetalArchives()
    monkeypatch.setattr(archives, "_search", lambda kind, **_: [] if kind == "albums" else [
        [band("AARA", 1), ""], [band("Aara", 2), ""]])

    class Page:
        def __init__(self, text):
            self.text = text

    monkeypatch.setattr(archives, "_get", lambda url: Page(
        disc_row("Triade II: Hemera", 2022) if "/id/2/" in url else disc_row("Other", 2022)))
    assert archives.band_id("AARA", "Triade II : Hemera", 2022) == "2"
    assert archives.band_id("AARA", "Unknown", 2022) is None


def test_add_details_keeps_misses_and_retries_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("DECK_DATA", str(tmp_path))
    lists.publish([{"id": str(i), "artist": name, "album": "A", "year": 2000}
                   for i, name in enumerate(["Naglfar", "Kraftwerk", "Stone"])])

    class Fake:
        def lookup(self, artist, album, year):
            if artist == "Stone":
                raise MetalArchivesError("503")
            return {"genre": "Black Metal"} if artist == "Naglfar" else None

    assert add_details(Fake()) == "Metal Archives: 1/3 albumia löytyi, 1 hakua epäonnistui"
    albums = lists.load_curated()["albums"]
    assert albums[0]["metal"] == {"genre": "Black Metal"}
    assert albums[1]["metal"] is None
    assert "metal" not in albums[2]


def test_a_block_stops_the_run(monkeypatch, tmp_path):
    monkeypatch.setenv("DECK_DATA", str(tmp_path))
    lists.publish([{"id": str(i), "artist": "X", "album": "A"} for i in range(3)])
    calls = []

    class Fake:
        def lookup(self, artist, album, year):
            calls.append(artist)
            raise Blocked("esto")

    assert add_details(Fake()).startswith("esto.")
    assert len(calls) == 1
