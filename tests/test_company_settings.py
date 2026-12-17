import base64
import struct
import zlib

from test_core import TODAY, site_by_name


def _png_data_uri():
    def chunk(name, data):
        body = name + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    image = (b"\x89PNG\r\n\x1a\n"
             + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
             + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff"))
             + chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(image).decode("ascii")


def test_company_name_and_logo_settings(client, admin, mgr1):
    initial = client.get("/api/settings", headers=admin).json()
    assert initial["company_name"] == "" and initial["has_logo"] is False
    assert client.get("/api/settings/company", headers=mgr1).status_code == 403

    logo = _png_data_uri()
    saved = client.put("/api/settings/company", headers=admin, json={
        "company_name": "  Northshore   Construction ", "logo_data": logo,
    })
    assert saved.status_code == 200
    assert saved.json() == {"company_name": "Northshore Construction", "has_logo": True}
    assert client.get("/api/settings/company", headers=admin).json() == {
        "company_name": "Northshore Construction", "logo_data": logo,
    }

    renamed = client.put("/api/settings/company", headers=admin, json={"company_name": "Northshore Build"})
    assert renamed.status_code == 200 and renamed.json()["has_logo"] is True
    assert client.get("/api/settings", headers=mgr1).json()["company_name"] == "Northshore Build"

    removed = client.put("/api/settings/company", headers=admin, json={
        "company_name": "Northshore Build", "logo_data": None,
    })
    assert removed.status_code == 200 and removed.json()["has_logo"] is False
    assert client.put("/api/settings/company", headers=admin, json={
        "company_name": "Northshore Build", "logo_data": "data:image/svg+xml;base64,PHN2Zy8+",
    }).status_code == 422
    assert client.put("/api/settings/company", headers=admin, json={
        "company_name": "Rejected Logo", "logo_data": "data:image/png;base64,invalid",
    }).status_code == 422
    assert client.get("/api/settings/company", headers=admin).json()["company_name"] == "Northshore Build"


def test_uploaded_logo_is_rendered_on_pay_sheet(client, admin):
    logo = _png_data_uri()
    assert client.put("/api/settings/company", headers=admin, json={
        "company_name": "Northshore Construction", "logo_data": logo,
    }).status_code == 200
    site = site_by_name(client, admin, "Riverside Apartments")
    pdf = client.get(f"/api/reports/paysheet?start={TODAY}&end={TODAY}&site_id={site['id']}", headers=admin)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert b"/XObject" in pdf.content
