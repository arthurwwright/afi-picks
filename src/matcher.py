import os
import pandas as pd
from src.tmdb import get_movie_info
from concurrent.futures import ThreadPoolExecutor, as_completed

MAX_WORKERS = 8


def _load_letterboxd_lookup():
    data_dir = os.environ.get("DATA_DIR", "data")
    lookup = {}
    try:
        ratings = pd.read_csv(os.path.join(data_dir, "ratings.csv"))
        for _, row in ratings.iterrows():
            key = row["Name"].strip().upper()
            lookup[key] = {"seen": True, "rating": row["Rating"]}
    except Exception:
        pass
    try:
        watchlist = pd.read_csv(os.path.join(data_dir, "watchlist.csv"))
        for _, row in watchlist.iterrows():
            key = row["Name"].strip().upper()
            if key not in lookup:
                lookup[key] = {"seen": False, "rating": None}
            lookup[key]["watchlisted"] = True
    except Exception:
        pass
    return lookup


def _max_val(profile, category):
    scores = profile.get(category, {})
    return max(scores.values()) if scores else 1


def score_film(film_info, taste_profile):
    """
    Score an AFI film against the taste profile.

    Each category contributes up to a fixed point budget:
      Genres:   up to 10 pts each  (multiple genres accumulate)
      Director: up to 25 pts
      Cast:     up to 8 pts each   (top 3 cast members considered)
      Keywords: up to 4 pts each   (top 10 keywords considered)
      Decade:   up to 8 pts
      Country:  up to 5 pts each

    Scores are later min-max normalized to 0-100 across the full AFI batch,
    so what matters is relative ordering, not the absolute values here.
    """
    if not film_info:
        return 0

    score = 0
    max_genre    = _max_val(taste_profile, "genres")
    max_director = _max_val(taste_profile, "directors")
    max_cast     = _max_val(taste_profile, "cast")
    max_keyword  = _max_val(taste_profile, "keywords")
    max_decade   = _max_val(taste_profile, "decades")
    max_country  = _max_val(taste_profile, "countries")

    genres_p   = taste_profile.get("genres", {})
    directors_p = taste_profile.get("directors", {})
    cast_p     = taste_profile.get("cast", {})
    keywords_p = taste_profile.get("keywords", {})
    decades_p  = taste_profile.get("decades", {})
    countries_p = taste_profile.get("countries", {})

    for genre in film_info.get("genres", []):
        score += (genres_p.get(genre, 0) / max_genre) * 10

    director = film_info.get("director")
    if director:
        score += (directors_p.get(director, 0) / max_director) * 25

    for actor in film_info.get("cast", [])[:3]:
        score += (cast_p.get(actor, 0) / max_cast) * 8

    for kw in film_info.get("keywords", [])[:10]:
        score += (keywords_p.get(kw, 0) / max_keyword) * 4

    decade = film_info.get("decade")
    if decade:
        score += (decades_p.get(decade, 0) / max_decade) * 8

    for country in film_info.get("origin_country", []):
        score += (countries_p.get(country, 0) / max_country) * 5

    return score


def rank_films(films, taste_profile):
    letterboxd = _load_letterboxd_lookup()
    ranked = []

    def process(film):
        info = get_movie_info(film["title"], film.get("year")) or {}
        raw_score = score_film(info, taste_profile)
        lb_key = film["title"].strip().upper()
        lb_data = letterboxd.get(lb_key, {})
        return {
            **film, **info,
            "raw_score": raw_score,
            "score": 0,  # will be filled in after normalization
            "your_rating": lb_data.get("rating"),
            "seen": lb_data.get("seen", False),
            "watchlisted": lb_data.get("watchlisted", False),
        }

    theaters = set(f.get("theater", "?") for f in films)
    print(f"Looking up {len(films)} films from {', '.join(sorted(theaters))} on TMDB...")
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(process, f): f for f in films}
        for future in as_completed(futures):
            try:
                ranked.append(future.result())
            except Exception as e:
                print(f"  Warning: {e}")

    # Min-max normalize raw scores to 0-100 so the best match = 100
    if ranked:
        scores = [f["raw_score"] for f in ranked]
        min_s, max_s = min(scores), max(scores)
        score_range = max_s - min_s or 1
        for film in ranked:
            film["score"] = round((film["raw_score"] - min_s) / score_range * 100, 1)

    ranked.sort(key=lambda x: x["score"], reverse=True)
    return ranked


# Backwards-compatible alias
def rank_afi_films(afi_films, taste_profile):
    return rank_films(afi_films, taste_profile)
