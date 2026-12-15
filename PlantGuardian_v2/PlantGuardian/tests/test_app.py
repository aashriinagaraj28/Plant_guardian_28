import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import create_app  # noqa: E402
import database as dbm  # noqa: E402

rng = np.random.default_rng(7)


def leaf_photo(green=1.0, yellow=0.0, brown=0.0):
    a = np.full((300, 300, 3), 235, dtype="uint8")
    cols = [(50, 150, 60)] * int(green * 100) + [(230, 200, 40)] * int(yellow * 100) + [(120, 70, 30)] * int(brown * 100)
    for i in range(100):
        x, y = 40 + (i % 10) * 22, 40 + (i // 10) * 22
        a[y:y + 20, x:x + 20] = cols[i] if i < len(cols) else (50, 150, 60)
    a = np.clip(a.astype(int) + rng.integers(-12, 12, a.shape), 0, 255).astype("uint8")
    buf = io.BytesIO()
    Image.fromarray(a).save(buf, "PNG")
    buf.seek(0)
    return buf


def blank_photo():
    buf = io.BytesIO()
    Image.new("RGB", (200, 200), (200, 200, 200)).save(buf, "PNG")
    buf.seek(0)
    return buf


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app({"DATA_DIR": self.tmp.name, "TESTING": True})
        self.c = self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def token(self, client=None):
        client = client or self.c
        client.get("/login")
        with client.session_transaction() as s:
            return s["csrf"]

    def post(self, url, data=None, client=None, **kw):
        client = client or self.c
        data = dict(data or {})
        data["csrf_token"] = self.token(client)
        return client.post(url, data=data, **kw)

    def register(self, email="a@example.com", name="Ana", client=None):
        return self.post("/register", {"name": name, "email": email, "password": "supersecret1", "confirm": "supersecret1"},
                         client=client, follow_redirects=True)

    def add_plant(self, name="Kitchen Pothos", client=None, **extra):
        data = {"name": name, "species_key": "money_plant", "pot_size": "Medium"}
        data.update(extra)
        return self.post("/plants", data, client=client)

    def plant_id(self, client=None):
        with self.app.app_context():
            return dbm.q("SELECT id FROM plants ORDER BY id DESC LIMIT 1")[0]["id"]


class AuthTests(Base):
    def test_pages_require_login(self):
        for url in ["/", "/plants", "/detection", "/vacation", "/recovery", "/mistakes", "/account", "/export.json"]:
            r = self.c.get(url)
            self.assertEqual(r.status_code, 302, url)
            self.assertIn("/login", r.headers["Location"])

    def test_healthz_and_login_page_public(self):
        self.assertEqual(self.c.get("/healthz").get_json(), {"status": "ok"})
        self.assertEqual(self.c.get("/login").status_code, 200)

    def test_register_login_logout(self):
        r = self.register()
        self.assertIn(b"Welcome, Ana", r.data)
        self.post("/logout")
        self.assertEqual(self.c.get("/").status_code, 302)
        r = self.post("/login", {"email": "A@Example.com", "password": "supersecret1"}, follow_redirects=True)
        self.assertIn(b"Hello, Ana", r.data)

    def test_bad_registration_and_login(self):
        self.assertEqual(self.post("/register", {"name": "x", "email": "bad", "password": "supersecret1", "confirm": "supersecret1"}).status_code, 400)
        self.assertEqual(self.post("/register", {"name": "x", "email": "x@y.com", "password": "short", "confirm": "short"}).status_code, 400)
        self.register()
        self.post("/logout")
        r = self.register()
        self.assertIn(b"already exists", r.data)
        r = self.post("/login", {"email": "a@example.com", "password": "wrong"})
        self.assertIn(b"do not match", r.data)

    def test_csrf_required(self):
        self.register()
        r = self.c.post("/plants", data={"name": "Sneaky"})
        self.assertEqual(r.status_code, 400)
        r = self.c.post("/plants", data={"name": "Sneaky", "csrf_token": "wrong"})
        self.assertEqual(r.status_code, 400)

    def test_open_redirect_blocked(self):
        self.register(); self.post("/logout")
        r = self.post("/login?next=//evil.com", {"email": "a@example.com", "password": "supersecret1"})
        self.assertNotIn("evil.com", r.headers["Location"])

    def test_security_headers(self):
        r = self.c.get("/login")
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])
        self.assertNotIn(b"onclick", r.data)

    def test_guest_demo(self):
        r = self.post("/guest", follow_redirects=True)
        self.assertIn(b"Money Plant", r.data)
        self.assertIn(b"demo garden", r.data.lower())

    def test_account_delete_and_export(self):
        self.register(); self.add_plant()
        data = json.loads(self.c.get("/export.json").data)
        self.assertEqual(data["plants"][0]["name"], "Kitchen Pothos")
        r = self.post("/account/delete", {"password": "nope"}, follow_redirects=True)
        self.assertIn(b"not deleted", r.data)
        self.post("/account/delete", {"password": "supersecret1"})
        with self.app.app_context():
            self.assertEqual(dbm.q("SELECT * FROM users"), [])
            self.assertEqual(dbm.q("SELECT * FROM plants"), [])


class PlantTests(Base):
    def setUp(self):
        super().setUp(); self.register()

    def test_add_edit_water_delete(self):
        r = self.add_plant(last_watered="2020-01-01")
        self.assertEqual(r.status_code, 302)
        pid = self.plant_id()
        page = self.c.get(f"/plants/{pid}").data
        self.assertIn(b"Kitchen Pothos", page)
        self.assertIn(b"Overdue", page)
        self.post(f"/plants/{pid}/water", {"back": f"/plants/{pid}"})
        self.assertNotIn(b"Overdue", self.c.get(f"/plants/{pid}").data)
        self.post(f"/plants/{pid}/edit", {"name": "Renamed", "species_key": "cactus", "pot_size": "Large", "water_every": "junk"})
        self.assertIn(b"Renamed", self.c.get("/plants").data)
        self.post(f"/plants/{pid}/delete")
        self.assertEqual(self.c.get(f"/plants/{pid}").status_code, 404)

    def test_blank_name_rejected(self):
        r = self.post("/plants", {"name": "  ", "species_key": "other"}, follow_redirects=True)
        self.assertIn(b"Give your plant a name", r.data)

    def test_schedule_math(self):
        import care_data as care
        from datetime import date, timedelta
        p = {"species_key": "aloe_vera", "pot_size": "Medium", "water_every": None,
             "last_watered": (date.today() - timedelta(days=18)).isoformat(), "added_at": "2020-01-01"}
        self.assertEqual(care.schedule(p)["status"], "today")
        p["water_every"] = 30
        self.assertEqual(care.schedule(p)["days_left"], 12)

    def test_users_cannot_see_each_other(self):
        self.add_plant("Secret Plant")
        pid = self.plant_id()
        other = self.app.test_client()
        self.register("b@example.com", "Bo", client=other)
        self.assertEqual(other.get(f"/plants/{pid}").status_code, 404)
        self.assertNotIn(b"Secret Plant", other.get("/plants").data)
        self.assertEqual(self.post(f"/plants/{pid}/water", client=other).status_code, 404)
        self.assertEqual(self.post(f"/plants/{pid}/delete", client=other).status_code, 404)


class ScanTests(Base):
    def setUp(self):
        super().setUp(); self.register(); self.add_plant(); self.pid = self.plant_id()

    def scan(self, photo, name="leaf.png", **data):
        data = dict(data, plant_image=(photo, name))
        return self.post("/detection", data, content_type="multipart/form-data")

    def test_good_scan_saves_and_shows(self):
        r = self.scan(leaf_photo(), plant_id=str(self.pid))
        self.assertEqual(r.status_code, 302)
        page = self.c.get(r.headers["Location"]).data
        self.assertIn(b"Looks healthy", page)
        self.assertIn(b"What was seen", page)
        self.assertIn(b"/uploads/", page)
        self.assertIn(b"Kitchen Pothos", self.c.get("/").data)

    def test_yellow_scores_lower(self):
        self.scan(leaf_photo(green=0.3, yellow=0.7), plant_id=str(self.pid))
        with self.app.app_context():
            s = dbm.q("SELECT score FROM health_records")[0]["score"]
        self.assertLess(s, 60)

    def test_no_plant_not_saved(self):
        r = self.scan(blank_photo())
        self.assertEqual(r.status_code, 422)
        with self.app.app_context():
            self.assertEqual(dbm.q("SELECT * FROM health_records"), [])
        self.assertEqual(list((Path(self.tmp.name) / "uploads").rglob("*.jpg")), [])

    def test_bad_files(self):
        self.assertEqual(self.scan(io.BytesIO(b"not an image")).status_code, 400)
        self.assertEqual(self.scan(io.BytesIO(b"x"), "a.gif").status_code, 400)
        r = self.post("/detection", {}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)

    def test_foreign_plant_id_ignored(self):
        other = self.app.test_client()
        self.register("b@example.com", "Bo", client=other)
        r = self.post("/detection", {"plant_image": (leaf_photo(), "l.png"), "plant_id": str(self.pid)},
                      client=other, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(dbm.q("SELECT plant_id FROM health_records")[0]["plant_id"])

    def test_uploads_are_private(self):
        r = self.scan(leaf_photo())
        scan_id = r.headers["Location"].rsplit("/", 1)[1]
        page = self.c.get(f"/scans/{scan_id}").data.decode()
        url = page.split('src="')[1].split('"')[0]
        r = self.c.get(url); self.assertEqual(r.status_code, 200); r.close()
        other = self.app.test_client()
        self.register("b@example.com", "Bo", client=other)
        self.assertEqual(other.get(url).status_code, 404)
        self.assertEqual(self.app.test_client().get(url).status_code, 302)
        self.assertEqual(other.get(f"/scans/{scan_id}").status_code, 404)

    def test_delete_plant_removes_photos(self):
        self.scan(leaf_photo(), plant_id=str(self.pid))
        up = Path(self.tmp.name) / "uploads"
        self.assertTrue(list(up.rglob("*.jpg")))
        self.post(f"/plants/{self.pid}/delete")
        self.assertFalse(list(up.rglob("*.jpg")))
        with self.app.app_context():
            self.assertEqual(dbm.q("SELECT * FROM health_records"), [])

    def test_too_large(self):
        self.app.config["MAX_CONTENT_LENGTH"] = 1000
        r = self.scan(leaf_photo())
        self.assertEqual(r.status_code, 413)


class ToolTests(Base):
    def setUp(self):
        super().setUp(); self.register(); self.add_plant(); self.pid = self.plant_id()

    def test_recovery_flow(self):
        r = self.post("/recovery", {"before_image": (leaf_photo(green=0.3, yellow=0.7), "b.png"),
                                    "after_image": (leaf_photo(), "a.png"), "plant_id": str(self.pid)},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        page = self.c.get(r.headers["Location"]).data
        self.assertIn(b"Improving", page)
        self.assertIn(b"Kitchen Pothos", page)
        rid = r.headers["Location"].split("id=")[1]
        self.post(f"/recovery/{rid}/delete")
        self.assertFalse(list((Path(self.tmp.name) / "uploads").rglob("*.jpg")))

    def test_recovery_rejects_blank(self):
        r = self.post("/recovery", {"before_image": (blank_photo(), "b.png"), "after_image": (leaf_photo(), "a.png")},
                      content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(list((Path(self.tmp.name) / "uploads").rglob("*.jpg")))

    def test_vacation_variants_and_junk(self):
        r = self.post("/vacation", {"plant_id": str(self.pid), "days_away": "21", "depart_on": "2030-05-01"})
        page = self.c.get(r.headers["Location"]).data
        self.assertIn(b"Dated checklist", page)
        self.assertIn(b"1 May 2030", page)
        for data in ({"days_away": "abc", "depart_on": "nonsense"}, {"days_away": "-5"}, {"days_away": "9999", "species_key": "bogus"}, {"plant_id": "zzz"}):
            self.assertEqual(self.post("/vacation", data).status_code, 302, data)
        r = self.post("/vacation", {"days_away": "5", "species_key": "cactus"})
        self.assertIn(b"Low risk", self.c.get(r.headers["Location"]).data)

    def test_insights(self):
        r = self.post("/mistakes", {"plant_id": str(self.pid), "your_interval": "1"})
        self.assertIn(b"too often", r.data)
        r = self.post("/mistakes", {"species_key": "cactus", "your_interval": "abc"})
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Enter how often", r.data)
        r = self.post("/mistakes", {"species_key": "cactus", "pot_size": "Medium", "your_interval": "20"})
        self.assertIn(b"sensible range", r.data)

    def test_insights_from_logs(self):
        for d in ["2030-01-01", "2030-01-02", "2030-01-03"]:
            self.post(f"/plants/{self.pid}/water", {"watered_on": d})
        # future dates are clamped to today, so use past dates directly in DB
        with self.app.app_context():
            dbm.run("DELETE FROM watering_logs")
            for d in ["2024-01-01", "2024-01-02", "2024-01-03"]:
                dbm.run("INSERT INTO watering_logs (user_id, plant_id, watered_on) VALUES (1,?,?)", (self.pid, d))
        r = self.post("/mistakes", {"plant_id": str(self.pid), "your_interval": ""})
        self.assertIn(b"logged waterings", r.data)

    def test_error_pages(self):
        self.assertEqual(self.c.get("/nope").status_code, 404)
        self.assertEqual(self.c.get("/scans/99999").status_code, 404)

    def test_every_page_renders(self):
        for url in ["/", "/plants", f"/plants/{self.pid}", "/detection", "/recovery", "/vacation", "/mistakes", "/account", "/export.csv"]:
            self.assertEqual(self.c.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main(verbosity=2)
