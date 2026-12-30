from fastapi.testclient import TestClient


def test_browser_checks_static_files_for_updates(monkeypatch, tmp_path):
    monkeypatch.setenv("DECK_DATA", str(tmp_path))
    from deck.web import app

    client = TestClient(app)
    first = client.get("/static/app.js")
    assert first.status_code == 200
    assert first.headers["cache-control"] == "no-cache"

    again = client.get("/static/app.js", headers={"if-none-match": first.headers["etag"]})
    assert again.status_code == 304
    assert again.headers["cache-control"] == "no-cache"
