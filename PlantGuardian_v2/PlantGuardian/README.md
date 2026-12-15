# Plant Guardian v2

Plant care app: accounts, per-plant watering schedules, a leaf-colour scanner with a visible colour map,
a before/after recovery tracker, a dated vacation planner, care insights and a symptom guide.

## Run locally
```
pip install -r requirements.txt
python app.py          # http://localhost:5000
python -m unittest discover -s tests -v
```
Data (database + photos) is stored in `./data`. Set `DATA_DIR` to move it.

## Deploy on Render
1. Push this folder to GitHub, create a **Web Service** (or use `render.yaml` as a Blueprint).
2. Build: `pip install -r requirements.txt` · Start: `gunicorn app:app --workers 2 --timeout 60`
3. Environment: `SECRET_KEY` (long random string) and `DATA_DIR=/var/data`.
4. **Attach a persistent disk mounted at `/var/data`** (paid plan). Without a disk, Render wipes the
   database and photos on every restart or redeploy.

## Notes
- SQLite only (MySQL support from v1 was dropped to keep one tested code path).
- Scanner = leaf-colour analysis, not a trained disease model. Watering schedules are typical values per species and pot size.
- Demo ("guest") accounts are deleted after 7 days.
- Dates use the server's clock (UTC on Render), so "today" can differ slightly from your local date.
