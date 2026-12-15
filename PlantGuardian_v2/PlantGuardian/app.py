"""Plant Guardian v2: accounts, care schedules, plant scanner, recovery tracker, vacation planner."""
import csv
import io
import json
import re
import secrets
import shutil
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, send_from_directory, session, url_for)
from markupsafe import Markup
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash, generate_password_hash

import care_data as care
import database as db
from config import build_config
from plant_ai import analyze_image, compare_scores

Image.MAX_IMAGE_PIXELS = 50_000_000
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PUBLIC_ENDPOINTS = {"login", "register", "guest", "healthz", "static"}


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(build_config(overrides))
    db.init_db(app)
    app.teardown_appcontext(db.close_db)
    rate_hits = {}

    # ------------------------------------------------------------ helpers
    def to_int(value, default, low, high):
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            return default
        return max(low, min(high, number))

    def parse_date(value, default=None):
        try:
            return date.fromisoformat(str(value).strip())
        except (TypeError, ValueError):
            return default

    def rate_limited(bucket, limit=10, window=600):
        key = (bucket, request.remote_addr)
        now = time.time()
        hits = [t for t in rate_hits.get(key, []) if now - t < window]
        if len(hits) >= limit:
            rate_hits[key] = hits
            return True
        hits.append(now)
        rate_hits[key] = hits
        return False

    def user_dir(uid):
        d = Path(app.config["UPLOAD_DIR"]) / str(uid)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def remove_files(uid, *names):
        for name in names:
            if name:
                (Path(app.config["UPLOAD_DIR"]) / str(uid) / Path(name).name).unlink(missing_ok=True)

    def save_photo(file, uid):
        """Validate, re-encode (strips metadata, fixes rotation) and store a photo. Returns file name."""
        if not file or not file.filename:
            raise ValueError("Choose a photo first.")
        ext = file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else ""
        if ext not in app.config["ALLOWED_EXTENSIONS"]:
            raise ValueError("Use a PNG, JPG, JPEG or WEBP photo.")
        data = file.read()
        try:
            Image.open(io.BytesIO(data)).verify()
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        except Exception:
            raise ValueError("That file could not be read as an image.")
        img.thumbnail((1280, 1280))
        name = f"{datetime.now(timezone.utc):%Y%m%d}_{uuid.uuid4().hex[:10]}.jpg"
        img.save(user_dir(uid) / name, "JPEG", quality=88)
        return name

    def owned_plant(plant_id):
        pid = to_int(plant_id, None, 1, 10**12)
        if pid is None:
            return None
        return db.one("SELECT * FROM plants WHERE id=? AND user_id=?", (pid, g.user["id"]))

    def plants_with_status():
        rows = db.q("""
            SELECT p.*,
              (SELECT score FROM health_records h WHERE h.plant_id=p.id ORDER BY h.id DESC LIMIT 1) AS score,
              (SELECT condition_label FROM health_records h WHERE h.plant_id=p.id ORDER BY h.id DESC LIMIT 1) AS label,
              (SELECT created_at FROM health_records h WHERE h.plant_id=p.id ORDER BY h.id DESC LIMIT 1) AS scanned_at,
              (SELECT image_path FROM health_records h WHERE h.plant_id=p.id AND h.image_path!='' ORDER BY h.id DESC LIMIT 1) AS thumb
            FROM plants p WHERE p.user_id=? ORDER BY p.name COLLATE NOCASE""", (g.user["id"],))
        today = date.today()
        for p in rows:
            p["sched"] = care.schedule(p, today)
            p["sched_text"] = care.schedule_text(p["sched"])
            p["species_name"] = care.species(p["species_key"])["name"]
        return rows

    def purge_old_guests():
        cutoff = (datetime.now(timezone.utc) - timedelta(days=app.config["GUEST_TTL_DAYS"])).strftime("%Y-%m-%d %H:%M:%S")
        old = db.q("SELECT id FROM users WHERE is_guest=1 AND created_at < ?", (cutoff,))
        for u in old:
            shutil.rmtree(Path(app.config["UPLOAD_DIR"]) / str(u["id"]), ignore_errors=True)
            db.run("DELETE FROM users WHERE id=?", (u["id"],))

    def login_user(uid):
        session.clear()
        session["uid"] = uid
        session["csrf"] = secrets.token_hex(16)
        session.permanent = True

    def safe_next(target):
        return target if target and target.startswith("/") and not target.startswith("//") else url_for("dashboard")

    # ------------------------------------------------- request lifecycle
    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        uid = session.get("uid")
        if uid:
            g.user = db.one("SELECT id, email, name, is_guest FROM users WHERE id=?", (uid,))
            if not g.user:
                session.clear()
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
            expected = session.get("csrf", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, "Your session expired. Reload the page and try again.")
        if request.endpoint and request.endpoint not in PUBLIC_ENDPOINTS and not g.user:
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return None

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; script-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'self'")
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.context_processor
    def inject_globals():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        due = 0
        if g.get("user"):
            today = date.today()
            for p in db.q("SELECT species_key, pot_size, water_every, last_watered, added_at FROM plants WHERE user_id=?", (g.user["id"],)):
                if care.schedule(p, today)["days_left"] <= 0:
                    due += 1
        return {"csrf_token": session["csrf"],
                "csrf_field": Markup(f'<input type="hidden" name="csrf_token" value="{session["csrf"]}">'), "current_user": g.get("user"), "nav_due": due, "today": date.today(),
                "species_choices": care.species_choices()}

    @app.template_filter("pretty_date")
    def pretty_date(value):
        try:
            d = datetime.fromisoformat(str(value)[:19]) if len(str(value)) > 10 else datetime.fromisoformat(str(value))
            return f"{d.day} {d:%b %Y}"
        except ValueError:
            return str(value)

    @app.template_filter("score_class")
    def score_class(score):
        if score is None:
            return "none"
        return "good" if score >= app.config["HEALTHY_SCORE"] else "mid" if score >= 50 else "low"

    @app.template_filter("img")
    def img_url(name):
        return url_for("uploaded_file", uid=g.user["id"], filename=name) if name else ""

    # ------------------------------------------------------------- auth
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            if rate_limited("login"):
                flash("Too many attempts. Wait a few minutes and try again.", "error")
                return render_template("login.html"), 429
            email = request.form.get("email", "").strip().lower()
            user = db.one("SELECT * FROM users WHERE email=?", (email,))
            if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
                login_user(user["id"])
                return redirect(safe_next(request.args.get("next")))
            flash("That email and password do not match.", "error")
        return render_template("login.html")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            if rate_limited("register"):
                flash("Too many attempts. Wait a few minutes and try again.", "error")
                return render_template("register.html"), 429
            name = request.form.get("name", "").strip()[:60]
            email = request.form.get("email", "").strip().lower()
            pw, pw2 = request.form.get("password", ""), request.form.get("confirm", "")
            error = None
            if not name:
                error = "Enter your name."
            elif not EMAIL_RE.match(email):
                error = "Enter a valid email address."
            elif len(pw) < 8:
                error = "Use a password with at least 8 characters."
            elif pw != pw2:
                error = "The two passwords do not match."
            elif db.one("SELECT 1 AS x FROM users WHERE email=?", (email,)):
                error = "An account with that email already exists. Sign in instead."
            if error:
                flash(error, "error")
                return render_template("register.html", name=name, email=email), 400
            uid = db.run("INSERT INTO users (email, name, password_hash) VALUES (?,?,?)",
                         (email, name, generate_password_hash(pw)))
            login_user(uid)
            flash(f"Welcome, {name}. Add your first plant to get started.", "success")
            return redirect(url_for("plants"))
        return render_template("register.html")

    @app.route("/guest", methods=["POST"])
    def guest():
        if rate_limited("guest", limit=5):
            flash("Too many demo accounts from this connection. Try again later.", "error")
            return redirect(url_for("login"))
        purge_old_guests()
        token = secrets.token_hex(5)
        uid = db.run("INSERT INTO users (email, name, password_hash, is_guest) VALUES (?,?,?,1)",
                     (f"guest-{token}@guest.local", "Guest", generate_password_hash(secrets.token_hex(16))))
        today = date.today()
        demo = [("Money Plant", "money_plant", "Living room", "Medium", 3, 86, "Looks healthy"),
                ("Peace Lily", "peace_lily", "Bedroom", "Medium", 7, 58, "Some stress visible"),
                ("Aloe Vera", "aloe_vera", "Balcony", "Small", 10, None, None)]
        for name, key, loc, pot, ago, score, label in demo:
            pid = db.run("INSERT INTO plants (user_id,name,species_key,location,pot_size,last_watered) VALUES (?,?,?,?,?,?)",
                         (uid, name, key, loc, pot, (today - timedelta(days=ago)).isoformat()))
            if score is not None:
                note = {"observations": [{"title": "Sample scan", "detail": "This is demo data. Scan a real photo to see your own result.", "level": "note"}],
                        "steps": ["Add your own plants and scan their leaves."], "quality": [], "ratios": {}, "coverage": 0, "risk": "Low", "demo": True}
                db.run("INSERT INTO health_records (user_id,plant_id,condition_label,score,confidence,details) VALUES (?,?,?,?,?,?)",
                       (uid, pid, label, score, "Demo", json.dumps(note)))
        login_user(uid)
        flash("You are exploring a demo garden. Create an account any time to keep your own plants.", "success")
        return redirect(url_for("dashboard"))

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been signed out.", "success")
        return redirect(url_for("login"))

    # -------------------------------------------------------- dashboard
    @app.route("/")
    def dashboard():
        plants = plants_with_status()
        scored = [p for p in plants if p["score"] is not None]
        healthy_cut = app.config["HEALTHY_SCORE"]
        healthy = sum(1 for p in scored if p["score"] >= healthy_cut)
        attention = sum(1 for p in scored if p["score"] < healthy_cut)
        average = round(sum(p["score"] for p in scored) / len(scored)) if scored else None
        tasks = []
        today = date.today()
        for p in plants:
            if p["sched"]["status"] in ("overdue", "today", "soon"):
                tasks.append({"kind": "water", "plant": p, "text": p["sched_text"], "urgent": p["sched"]["status"] != "soon",
                              "sort": p["sched"]["days_left"]})
            last_scan = p["scanned_at"][:10] if p["scanned_at"] else None
            if not last_scan or (today - date.fromisoformat(last_scan)).days >= 14:
                tasks.append({"kind": "scan", "plant": p, "urgent": False, "sort": 5,
                              "text": "Never scanned" if not last_scan else f"Last scan {(today - date.fromisoformat(last_scan)).days} days ago"})
        tasks.sort(key=lambda t: t["sort"])
        activity = db.q("""SELECT 'scan' AS kind, h.created_at AS at, p.name AS plant, h.score AS value, h.id AS ref
                           FROM health_records h LEFT JOIN plants p ON p.id=h.plant_id WHERE h.user_id=?
                           UNION ALL
                           SELECT 'water', w.created_at, p.name, NULL, w.id FROM watering_logs w JOIN plants p ON p.id=w.plant_id WHERE w.user_id=?
                           ORDER BY at DESC LIMIT 6""", (g.user["id"], g.user["id"]))
        chart = {"type": "bar", "labels": [p["name"] for p in scored], "series": [{"name": "Score", "values": [p["score"] for p in scored]}], "max": 100}
        title, body = care.tip_for()
        return render_template("dashboard.html", plants=plants, total=len(plants), healthy=healthy, attention=attention,
                               average=average, tasks=tasks, activity=activity, chart=chart, tip_title=title, tip_body=body)

    # ----------------------------------------------------------- plants
    @app.route("/plants", methods=["GET", "POST"])
    def plants():
        if request.method == "POST":
            name = request.form.get("name", "").strip()[:60]
            key = request.form.get("species_key", "other")
            if key not in care.SPECIES:
                key = "other"
            pot = request.form.get("pot_size", "Medium")
            pot = pot if pot in care.POT_FACTOR else "Medium"
            if not name:
                flash("Give your plant a name.", "error")
            else:
                every = to_int(request.form.get("water_every"), None, 1, 90) if request.form.get("water_every") else None
                last = parse_date(request.form.get("last_watered"), None)
                if last and last > date.today():
                    last = date.today()
                pid = db.run("""INSERT INTO plants (user_id,name,species_key,location,pot_size,water_every,last_watered,notes)
                                VALUES (?,?,?,?,?,?,?,?)""",
                             (g.user["id"], name, key, request.form.get("location", "").strip()[:60], pot, every,
                              last.isoformat() if last else None, request.form.get("notes", "").strip()[:500]))
                flash(f"{name} added to your garden.", "success")
                return redirect(url_for("plant_detail", plant_id=pid))
        return render_template("plants.html", plants=plants_with_status())

    @app.route("/plants/<int:plant_id>")
    def plant_detail(plant_id):
        plant = owned_plant(plant_id)
        if not plant:
            abort(404)
        plant["sched"] = care.schedule(plant)
        plant["sched_text"] = care.schedule_text(plant["sched"])
        sp = care.species(plant["species_key"])
        scans = db.q("SELECT * FROM health_records WHERE plant_id=? ORDER BY id DESC LIMIT 20", (plant_id,))
        waterings = db.q("SELECT * FROM watering_logs WHERE plant_id=? ORDER BY watered_on DESC, id DESC LIMIT 10", (plant_id,))
        asc = list(reversed(scans))
        chart = {"type": "line", "labels": [s["created_at"][5:10] for s in asc],
                 "series": [{"name": "Score", "values": [s["score"] for s in asc]}], "max": 100}
        return render_template("plant_detail.html", plant=plant, sp=sp, scans=scans, waterings=waterings, chart=chart,
                               healthy_cut=app.config["HEALTHY_SCORE"])

    @app.route("/plants/<int:plant_id>/edit", methods=["POST"])
    def plant_edit(plant_id):
        plant = owned_plant(plant_id)
        if not plant:
            abort(404)
        name = request.form.get("name", "").strip()[:60] or plant["name"]
        key = request.form.get("species_key", plant["species_key"])
        key = key if key in care.SPECIES else "other"
        pot = request.form.get("pot_size", "Medium")
        pot = pot if pot in care.POT_FACTOR else "Medium"
        every = to_int(request.form.get("water_every"), None, 1, 90) if request.form.get("water_every") else None
        db.run("UPDATE plants SET name=?, species_key=?, location=?, pot_size=?, water_every=?, notes=? WHERE id=?",
               (name, key, request.form.get("location", "").strip()[:60], pot, every,
                request.form.get("notes", "").strip()[:500], plant_id))
        flash("Plant details saved.", "success")
        return redirect(url_for("plant_detail", plant_id=plant_id))

    @app.route("/plants/<int:plant_id>/water", methods=["POST"])
    def plant_water(plant_id):
        plant = owned_plant(plant_id)
        if not plant:
            abort(404)
        when = parse_date(request.form.get("watered_on"), date.today())
        if when > date.today():
            when = date.today()
        db.run("INSERT INTO watering_logs (user_id, plant_id, watered_on) VALUES (?,?,?)", (g.user["id"], plant_id, when.isoformat()))
        latest = db.one("SELECT MAX(watered_on) AS d FROM watering_logs WHERE plant_id=?", (plant_id,))["d"]
        db.run("UPDATE plants SET last_watered=? WHERE id=?", (latest, plant_id))
        flash(f"{plant['name']} marked as watered.", "success")
        return redirect(request.form.get("back") if (request.form.get("back") or "").startswith("/") and not (request.form.get("back") or "").startswith("//") else url_for("dashboard"))

    @app.route("/plants/<int:plant_id>/delete", methods=["POST"])
    def plant_delete(plant_id):
        plant = owned_plant(plant_id)
        if not plant:
            abort(404)
        files = db.q("SELECT image_path, map_path FROM health_records WHERE plant_id=?", (plant_id,))
        files += db.q("SELECT before_image AS image_path, after_image AS map_path FROM recovery_records WHERE plant_id=?", (plant_id,))
        for f in files:
            remove_files(g.user["id"], f["image_path"], f["map_path"])
        db.run("DELETE FROM plants WHERE id=?", (plant_id,))
        flash(f"{plant['name']} and its history were removed.", "success")
        return redirect(url_for("plants"))

    # ------------------------------------------------------------- scan
    @app.route("/detection", methods=["GET", "POST"])
    def detection():
        plants_list = plants_with_status()
        if request.method == "POST":
            plant = owned_plant(request.form.get("plant_id")) if request.form.get("plant_id") else None
            saved = []
            try:
                name = save_photo(request.files.get("plant_image"), g.user["id"])
                saved.append(name)
                map_name = name.replace(".jpg", "_map.jpg")
                result = analyze_image(user_dir(g.user["id"]) / name, user_dir(g.user["id"]) / map_name)
                saved.append(map_name)
            except ValueError as exc:
                remove_files(g.user["id"], *saved)
                flash(str(exc), "error")
                return render_template("detection.html", plants=plants_list, recent=recent_scans()), 400
            if result["status"] == "no_plant":
                remove_files(g.user["id"], *saved)
                flash(result["message"], "error")
                return render_template("detection.html", plants=plants_list, recent=recent_scans()), 422
            details = {k: result[k] for k in ("observations", "steps", "quality", "ratios", "coverage", "risk", "brightness")}
            rid = db.run("""INSERT INTO health_records (user_id, plant_id, image_path, map_path, condition_label, score, confidence, details)
                            VALUES (?,?,?,?,?,?,?,?)""",
                         (g.user["id"], plant["id"] if plant else None, name, map_name, result["label"], result["score"],
                          result["confidence"], json.dumps(details)))
            return redirect(url_for("scan_result", scan_id=rid))
        return render_template("detection.html", plants=plants_list, recent=recent_scans(),
                               preselect=request.args.get("plant", ""))

    def recent_scans():
        return db.q("""SELECT h.*, p.name AS plant_name FROM health_records h LEFT JOIN plants p ON p.id=h.plant_id
                       WHERE h.user_id=? ORDER BY h.id DESC LIMIT 6""", (g.user["id"],))

    @app.route("/scans/<int:scan_id>")
    def scan_result(scan_id):
        rec = db.one("""SELECT h.*, p.name AS plant_name FROM health_records h LEFT JOIN plants p ON p.id=h.plant_id
                        WHERE h.id=? AND h.user_id=?""", (scan_id, g.user["id"]))
        if not rec:
            abort(404)
        rec["details"] = json.loads(rec["details"] or "{}")
        return render_template("scan_result.html", rec=rec)

    @app.route("/scans/<int:scan_id>/delete", methods=["POST"])
    def scan_delete(scan_id):
        rec = db.one("SELECT * FROM health_records WHERE id=? AND user_id=?", (scan_id, g.user["id"]))
        if not rec:
            abort(404)
        remove_files(g.user["id"], rec["image_path"], rec["map_path"])
        db.run("DELETE FROM health_records WHERE id=?", (scan_id,))
        flash("Scan deleted.", "success")
        return redirect(url_for("plant_detail", plant_id=rec["plant_id"]) if rec["plant_id"] else url_for("detection"))

    # --------------------------------------------------------- recovery
    @app.route("/recovery", methods=["GET", "POST"])
    def recovery():
        if request.method == "POST":
            plant = owned_plant(request.form.get("plant_id")) if request.form.get("plant_id") else None
            saved = []
            try:
                uid = g.user["id"]
                b_name = save_photo(request.files.get("before_image"), uid); saved.append(b_name)
                a_name = save_photo(request.files.get("after_image"), uid); saved.append(a_name)
                before = analyze_image(user_dir(uid) / b_name)
                after = analyze_image(user_dir(uid) / a_name)
                if before["status"] != "ok" or after["status"] != "ok":
                    raise ValueError("The scanner could not find clear leaves in one of the photos. Use close-ups of the plant in daylight.")
            except ValueError as exc:
                remove_files(g.user["id"], *saved)
                flash(str(exc), "error")
                return render_template("recovery.html", plants=plants_with_status(), history=recovery_history()), 400
            outcome = compare_scores(before, after)
            note = " ".join([outcome["summary"]] + outcome["notes"])
            rid = db.run("""INSERT INTO recovery_records (user_id, plant_id, status, before_score, after_score, before_image, after_image, notes)
                            VALUES (?,?,?,?,?,?,?,?)""",
                         (g.user["id"], plant["id"] if plant else None, outcome["status"], before["score"], after["score"], b_name, a_name, note))
            return redirect(url_for("recovery", id=rid))
        current = None
        if request.args.get("id"):
            current = db.one("""SELECT r.*, p.name AS plant_name FROM recovery_records r LEFT JOIN plants p ON p.id=r.plant_id
                                WHERE r.id=? AND r.user_id=?""", (to_int(request.args.get("id"), 0, 0, 10**12), g.user["id"]))
        return render_template("recovery.html", plants=plants_with_status(), history=recovery_history(), current=current)

    def recovery_history():
        return db.q("""SELECT r.*, p.name AS plant_name FROM recovery_records r LEFT JOIN plants p ON p.id=r.plant_id
                       WHERE r.user_id=? ORDER BY r.id DESC LIMIT 10""", (g.user["id"],))

    @app.route("/recovery/<int:rid>/delete", methods=["POST"])
    def recovery_delete(rid):
        rec = db.one("SELECT * FROM recovery_records WHERE id=? AND user_id=?", (rid, g.user["id"]))
        if not rec:
            abort(404)
        remove_files(g.user["id"], rec["before_image"], rec["after_image"])
        db.run("DELETE FROM recovery_records WHERE id=?", (rid,))
        flash("Recovery check deleted.", "success")
        return redirect(url_for("recovery"))

    # --------------------------------------------------------- vacation
    @app.route("/vacation", methods=["GET", "POST"])
    def vacation():
        if request.method == "POST":
            plant = owned_plant(request.form.get("plant_id")) if request.form.get("plant_id") else None
            days = to_int(request.form.get("days_away"), 7, 1, 90)
            depart = parse_date(request.form.get("depart_on"), date.today() + timedelta(days=1))
            if plant:
                key, pot, override = plant["species_key"], plant["pot_size"], plant["water_every"]
                last = plant["last_watered"]
            else:
                key = request.form.get("species_key", "other")
                key = key if key in care.SPECIES else "other"
                pot = request.form.get("pot_size", "Medium")
                pot = pot if pot in care.POT_FACTOR else "Medium"
                override, last = None, None
            plan = care.vacation_plan(key, days, pot, override, depart, last)
            if plant:
                plan["plant_name"] = plant["name"]
            rid = db.run("INSERT INTO vacation_plans (user_id, plant_name, days_away, plan) VALUES (?,?,?,?)",
                         (g.user["id"], plan["plant_name"], days, json.dumps(plan)))
            return redirect(url_for("vacation", id=rid))
        current = None
        if request.args.get("id"):
            row = db.one("SELECT * FROM vacation_plans WHERE id=? AND user_id=?",
                         (to_int(request.args.get("id"), 0, 0, 10**12), g.user["id"]))
            if row:
                current = json.loads(row["plan"]); current["id"] = row["id"]
        history = db.q("SELECT id, plant_name, days_away, created_at FROM vacation_plans WHERE user_id=? ORDER BY id DESC LIMIT 5", (g.user["id"],))
        return render_template("vacation.html", plants=plants_with_status(), plan=current, history=history,
                               default_depart=(date.today() + timedelta(days=1)).isoformat())

    @app.route("/vacation/<int:rid>/delete", methods=["POST"])
    def vacation_delete(rid):
        db.run("DELETE FROM vacation_plans WHERE id=? AND user_id=?", (rid, g.user["id"]))
        flash("Vacation plan deleted.", "success")
        return redirect(url_for("vacation"))

    # --------------------------------------------------------- insights
    @app.route("/mistakes", methods=["GET", "POST"])
    def mistakes():
        review, chosen = None, None
        plants_list = plants_with_status()
        if request.method == "POST":
            chosen = owned_plant(request.form.get("plant_id")) if request.form.get("plant_id") else None
            key = chosen["species_key"] if chosen else request.form.get("species_key", "other")
            key = key if key in care.SPECIES else "other"
            pot = chosen["pot_size"] if chosen else request.form.get("pot_size", "Medium")
            pot = pot if pot in care.POT_FACTOR else "Medium"
            source = "you entered"
            interval = to_int(request.form.get("your_interval"), None, 1, 90) if request.form.get("your_interval") else None
            if interval is None and chosen:
                logs = db.q("SELECT watered_on FROM watering_logs WHERE plant_id=? ORDER BY watered_on", (chosen["id"],))
                dates = [date.fromisoformat(l["watered_on"]) for l in logs]
                gaps = [(b - a).days for a, b in zip(dates, dates[1:]) if (b - a).days > 0]
                if len(gaps) >= 2:
                    interval, source = round(sum(gaps) / len(gaps)), f"averaged from your {len(dates)} logged waterings"
            if interval is None:
                flash("Enter how often you water, or pick a plant with at least three logged waterings.", "error")
            else:
                review = care.review_watering(key, pot, interval)
                review.update(interval=interval, source=source, species=care.species(key), plant=chosen["name"] if chosen else None)
        return render_template("mistakes.html", plants=plants_list, review=review, symptoms=care.SYMPTOMS)

    # ---------------------------------------------------------- account
    @app.route("/account", methods=["GET", "POST"])
    def account():
        if request.method == "POST":
            action = request.form.get("action")
            if action == "profile":
                name = request.form.get("name", "").strip()[:60]
                if name:
                    db.run("UPDATE users SET name=? WHERE id=?", (name, g.user["id"]))
                    flash("Profile updated.", "success")
            elif action == "password":
                row = db.one("SELECT password_hash FROM users WHERE id=?", (g.user["id"],))
                new = request.form.get("new_password", "")
                if not check_password_hash(row["password_hash"], request.form.get("current_password", "")):
                    flash("Your current password is not correct.", "error")
                elif len(new) < 8:
                    flash("Use a new password with at least 8 characters.", "error")
                else:
                    db.run("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new), g.user["id"]))
                    flash("Password changed.", "success")
            return redirect(url_for("account"))
        return render_template("account.html")

    @app.route("/account/delete", methods=["POST"])
    def account_delete():
        row = db.one("SELECT password_hash, is_guest FROM users WHERE id=?", (g.user["id"],))
        if not row["is_guest"] and not check_password_hash(row["password_hash"], request.form.get("password", "")):
            flash("Password incorrect. Your account was not deleted.", "error")
            return redirect(url_for("account"))
        uid = g.user["id"]
        shutil.rmtree(Path(app.config["UPLOAD_DIR"]) / str(uid), ignore_errors=True)
        db.run("DELETE FROM users WHERE id=?", (uid,))
        session.clear()
        flash("Your account and all its data were deleted.", "success")
        return redirect(url_for("login"))

    @app.route("/export.json")
    def export_json():
        uid = g.user["id"]
        data = {
            "exported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "user": {"name": g.user["name"], "email": g.user["email"]},
            "plants": db.q("SELECT * FROM plants WHERE user_id=?", (uid,)),
            "scans": [dict(r, details=json.loads(r["details"] or "{}")) for r in db.q("SELECT * FROM health_records WHERE user_id=?", (uid,))],
            "watering_logs": db.q("SELECT * FROM watering_logs WHERE user_id=?", (uid,)),
            "recovery_checks": db.q("SELECT * FROM recovery_records WHERE user_id=?", (uid,)),
            "vacation_plans": [dict(r, plan=json.loads(r["plan"])) for r in db.q("SELECT * FROM vacation_plans WHERE user_id=?", (uid,))],
        }
        return Response(json.dumps(data, indent=2), mimetype="application/json",
                        headers={"Content-Disposition": "attachment; filename=plant-guardian-export.json"})

    @app.route("/export.csv")
    def export_csv():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["plant", "species", "location", "last_watered", "next_due", "latest_score", "latest_label"])
        for p in plants_with_status():
            w.writerow([p["name"], p["species_name"], p["location"], p["last_watered"] or "", p["sched"]["due"].isoformat(),
                        p["score"] if p["score"] is not None else "", p["label"] or ""])
        return Response(buf.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=my-plants.csv"})

    # ---------------------------------------------------------- uploads
    @app.route("/uploads/<int:uid>/<path:filename>")
    def uploaded_file(uid, filename):
        if not g.user or g.user["id"] != uid:
            abort(404)
        return send_from_directory(Path(app.config["UPLOAD_DIR"]) / str(uid), Path(filename).name)

    @app.route("/healthz")
    def healthz():
        return jsonify(status="ok")

    # ----------------------------------------------------------- errors
    def error_page(code, title, message):
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(e):
        return error_page(400, "That did not work", getattr(e, "description", "") or "The request was not valid. Go back and try again.")

    @app.errorhandler(404)
    def not_found(_e):
        return error_page(404, "Page not found", "We could not find that page. It may have been removed.")

    @app.errorhandler(413)
    def too_large(_e):
        return error_page(413, "Photo too large", "Photos can be up to 10 MB. Choose a smaller one or take it at a lower resolution.")

    @app.errorhandler(500)
    def server_error(_e):
        return error_page(500, "Something went wrong", "An unexpected error happened. Your data is safe. Try again in a moment.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5000)
