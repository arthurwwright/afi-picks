import os
import io
import json
import zipfile
import threading
from datetime import datetime, date, timedelta
from flask import Flask, render_template, request, redirect, url_for
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

load_dotenv()

import sys
sys.path.insert(0, os.path.dirname(__file__))

from src.letterboxd import build_taste_profile
from src.afi_scraper import scrape_afi_schedule
from src.suns_scraper import scrape_suns_schedule
from src.matcher import rank_films
from src.claude_scorer import score_with_claude, apply_claude_scores

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50MB upload limit

CACHE_FILE = "cache.json"
DATA_DIR = os.environ.get("DATA_DIR", "data")
_cache_lock = threading.Lock()


def has_letterboxd_data():
    """Check if the required Letterboxd CSV files exist."""
    return os.path.exists(os.path.join(DATA_DIR, "ratings.csv"))


def load_cache():
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE) as f:
            return json.load(f)
    return None


def save_cache(data):
    with open(CACHE_FILE, "w") as f:
        json.dump(data, f)


def refresh_data():
    print("Refreshing data...")
    try:
        taste_profile = build_taste_profile(limit=100)

        afi_films = scrape_afi_schedule(fetch_showtime_details=True)
        print(f"AFI Silver: {len(afi_films)} films")

        suns_films = scrape_suns_schedule()
        print(f"Suns Cinema: {len(suns_films)} films")

        all_films = afi_films + suns_films
        ranked = rank_films(all_films, taste_profile)

        # Apply Claude scoring on top of the base ranking (falls back gracefully on error)
        try:
            scores_lookup = score_with_claude(ranked)
            if scores_lookup:
                ranked = apply_claude_scores(ranked, scores_lookup)
        except Exception as e:
            print(f"Claude scoring failed, using algorithmic scores: {e}")

        updated = datetime.now().strftime("%B %d, %Y at %I:%M %p")
        data = {"films": ranked, "updated": updated}
        with _cache_lock:
            save_cache(data)
        print(f"Done. {len(ranked)} films ranked.")
    except Exception as e:
        import traceback
        print(f"Error refreshing data: {e}")
        traceback.print_exc()


# --- Week utilities ---

def get_week_ranges():
    today = date.today()
    days_until_sunday = (6 - today.weekday()) % 7
    week0_end = today + timedelta(days=days_until_sunday)

    weeks = []
    for i in range(10):
        if i == 0:
            start = today
            end = week0_end
        else:
            start = week0_end + timedelta(days=1 + (i - 1) * 7)
            end = start + timedelta(days=6)

        label = f"{start.strftime('%b %-d')} – {end.strftime('%b %-d')}"
        if i == 0:
            label = f"This Week ({label})"
        elif i == 1:
            label = f"Next Week ({label})"

        weeks.append({"index": i, "start": start, "end": end, "label": label})
    return weeks


def parse_showtime_date(date_str):
    try:
        return datetime.strptime(date_str.strip(), "%A, %B %d, %Y").date()
    except Exception:
        return None


def filter_films_for_week(films, week):
    result = []
    for film in films:
        filtered_screenings = []
        for screening in film.get("screenings", []):
            week_showtimes = [
                st for st in screening.get("showtimes", [])
                if week["start"] <= (parse_showtime_date(st["date"]) or date.min) <= week["end"]
            ]
            if week_showtimes:
                filtered_screenings.append({**screening, "showtimes": week_showtimes})
        if filtered_screenings:
            result.append({**film, "screenings": filtered_screenings})
    return result


def get_active_weeks(films):
    all_weeks = get_week_ranges()
    active = []
    for week in all_weeks:
        if filter_films_for_week(films, week):
            active.append(week)
    return active


# --- Routes ---

@app.route("/")
def index():
    if not has_letterboxd_data():
        return redirect(url_for("setup"))

    with _cache_lock:
        cache = load_cache()

    if not cache:
        return render_template("index.html", films=[], updated="Never — refresh in progress",
                               weeks=[], current_week=None, week_index=0)

    all_films = cache["films"]
    all_weeks = get_active_weeks(all_films)

    week_index = int(request.args.get("week", 0))
    if not all_weeks:
        current_week = None
        films = all_films
    else:
        week_index = min(week_index, len(all_weeks) - 1)
        current_week = all_weeks[week_index]
        films = filter_films_for_week(all_films, current_week)

    return render_template(
        "index.html",
        films=films,
        updated=cache["updated"],
        weeks=all_weeks,
        current_week=current_week,
        week_index=week_index,
    )


@app.route("/setup", methods=["GET", "POST"])
def setup():
    error = None
    if request.method == "POST":
        f = request.files.get("letterboxd_zip")
        if not f or not f.filename.endswith(".zip"):
            error = "Please upload a .zip file."
        else:
            try:
                os.makedirs(DATA_DIR, exist_ok=True)
                zip_bytes = f.read()
                with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                    # Extract only the CSV files we care about
                    wanted = {"ratings.csv", "watchlist.csv", "diary.csv", "reviews.csv", "comments.csv"}
                    extracted = []
                    for name in zf.namelist():
                        basename = os.path.basename(name)
                        if basename in wanted:
                            dest = os.path.join(DATA_DIR, basename)
                            with zf.open(name) as src, open(dest, "wb") as dst:
                                dst.write(src.read())
                            extracted.append(basename)

                if not extracted:
                    error = "No Letterboxd CSV files found in that ZIP. Make sure it's a Letterboxd export."
                else:
                    print(f"Extracted: {extracted}")
                    # Wipe cache so the page doesn't show stale data while refreshing
                    if os.path.exists(CACHE_FILE):
                        os.remove(CACHE_FILE)
                    threading.Thread(target=refresh_data).start()
                    return redirect(url_for("index"))
            except zipfile.BadZipFile:
                error = "That doesn't look like a valid ZIP file."
            except Exception as e:
                error = f"Something went wrong: {e}"

    return render_template("setup.html", error=error)


@app.route("/refresh")
def manual_refresh():
    threading.Thread(target=refresh_data).start()
    return "Refresh started. Check back in a few minutes.", 202


if __name__ == "__main__":
    if has_letterboxd_data() and not os.path.exists(CACHE_FILE):
        threading.Thread(target=refresh_data).start()

    scheduler = BackgroundScheduler()
    scheduler.add_job(refresh_data, "cron", hour=8, minute=0)
    scheduler.start()

    port = int(os.environ.get("PORT", 5001))
    debug = os.environ.get("DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=port, debug=debug)
