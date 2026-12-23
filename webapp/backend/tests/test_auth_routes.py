from app.auth import cookies


def test_cookie_secure_disabled_for_http_app_url(monkeypatch):
    monkeypatch.setattr(cookies.settings, "app_url", "http://10.1.1.14:15173")

    assert cookies.cookie_secure() is False
    assert cookies.cookie_options()["secure"] is False


def test_cookie_secure_enabled_for_https_app_url(monkeypatch):
    monkeypatch.setattr(cookies.settings, "app_url", "https://questboard.example.com")

    assert cookies.cookie_secure() is True
    assert cookies.cookie_options()["secure"] is True
