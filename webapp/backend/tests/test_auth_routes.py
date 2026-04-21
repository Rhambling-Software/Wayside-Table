from app.routers import auth


def test_cookie_secure_disabled_for_http_app_url(monkeypatch):
    monkeypatch.setattr(auth.settings, "app_url", "http://10.1.1.14:15173")

    assert auth._cookie_secure() is False
    assert auth._cookie_opts()["secure"] is False


def test_cookie_secure_enabled_for_https_app_url(monkeypatch):
    monkeypatch.setattr(auth.settings, "app_url", "https://questboard.example.com")

    assert auth._cookie_secure() is True
    assert auth._cookie_opts()["secure"] is True
