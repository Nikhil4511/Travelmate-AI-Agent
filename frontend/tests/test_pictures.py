from components import pictures


def test_only_public_https_hosts_are_fetched(monkeypatch) -> None:
    import socket

    def fake(host, port, proto=0):
        return [(2, 1, 6, "", ({"cdn.example.com": "93.184.216.34", "internal": "10.0.0.5",
                                "meta": "169.254.169.254", "local": "127.0.0.1"}[host], port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    assert pictures.public_host("https://cdn.example.com/a.jpg")
    for bad in ("http://cdn.example.com/a.jpg", "https://internal/a.jpg", "https://meta/x", "https://local/x"):
        assert not pictures.public_host(bad)


def test_non_https_and_private_urls_download_nothing() -> None:
    assert pictures.download_data_uri("http://example.com/a.jpg") == ""
    assert pictures.download_data_uri("https://127.0.0.1/a.jpg") == ""
