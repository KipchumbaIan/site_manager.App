def test_manifest_declares_installable_android_app(client):
    response = client.get("/static/manifest.webmanifest")

    assert response.status_code == 200
    manifest = response.json()
    assert manifest["display"] == "standalone"
    assert manifest["start_url"] == "/"
    assert {icon["sizes"] for icon in manifest["icons"]} >= {"192x192", "512x512"}
    for icon in manifest["icons"]:
        icon_response = client.get(icon["src"])
        assert icon_response.status_code == 200
        assert icon_response.content.startswith(b"\x89PNG\r\n\x1a\n")


def test_service_worker_has_root_scope(client):
    response = client.get("/service-worker.js")

    assert response.status_code == 200
    assert response.headers["service-worker-allowed"] == "/"
    assert "url.pathname.startsWith('/api/')" in response.text


def test_static_app_files_are_revalidated(client):
    for path in ("/static/ops.js", "/static/manifest.webmanifest"):
        response = client.get(path)

        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache, must-revalidate"
