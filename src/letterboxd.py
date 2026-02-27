import os
import math
import pandas as pd
from collections import defaultdict
from src.tmdb import get_movie_info
from concurrent.futures import ThreadPoolExecutor, as_completed

DATA_DIR = os.environ.get("DATA_DIR", "data")
DATA_PATH = os.path.join(DATA_DIR, "ratings.csv")
MAX_WORKERS = 8


def load_ratings():
    df = pd.read_csv(DATA_PATH)
    df = df[df["Rating"] >= 3.5]
    return df


def _feature_scores(ratings_dict):
    """
    Convert {feature: [rating1, rating2, ...]} into {feature: score}.

    Score = average_rating * frequency_boost
    frequency_boost = 1 + 0.5 * log(n)

    This rewards features the user both loves deeply AND encounters often,
    without letting frequency alone dominate (a director seen once at 5 stars
    still scores higher than a director seen 5 times at 3.5 stars).
    """
    scores = {}
    for feature, ratings in ratings_dict.items():
        avg = sum(ratings) / len(ratings)
        boost = 1 + 0.5 * math.log1p(len(ratings))
        scores[feature] = avg * boost
    return scores


def build_taste_profile(limit=100):
    df = load_ratings().sort_values("Rating", ascending=False).head(limit)
    print(f"Building taste profile from {len(df)} films...")

    genre_ratings    = defaultdict(list)
    director_ratings = defaultdict(list)
    cast_ratings     = defaultdict(list)
    keyword_ratings  = defaultdict(list)
    decade_ratings   = defaultdict(list)
    country_ratings  = defaultdict(list)

    def fetch(row_tuple):
        _, row = row_tuple
        return row["Rating"], get_movie_info(row["Name"], row.get("Year"))

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(fetch, r): r for r in df.iterrows()}
        for future in as_completed(futures):
            try:
                rating, info = future.result()
                if not info:
                    continue
                for genre in info["genres"]:
                    genre_ratings[genre].append(rating)
                if info["director"]:
                    director_ratings[info["director"]].append(rating)
                for actor in info["cast"][:3]:
                    cast_ratings[actor].append(rating)
                for kw in info.get("keywords", [])[:10]:
                    keyword_ratings[kw].append(rating)
                if info["decade"]:
                    decade_ratings[info["decade"]].append(rating)
                for country in info["origin_country"]:
                    country_ratings[country].append(rating)
            except Exception as e:
                print(f"  Warning: {e}")

    return {
        "genres":    _feature_scores(genre_ratings),
        "directors": _feature_scores(director_ratings),
        "cast":      _feature_scores(cast_ratings),
        "keywords":  _feature_scores(keyword_ratings),
        "decades":   _feature_scores(decade_ratings),
        "countries": _feature_scores(country_ratings),
    }


if __name__ == "__main__":
    profile = build_taste_profile(limit=20)
    print("\n=== TASTE PROFILE ===")
    for category, scores in profile.items():
        top = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:5]
        print(f"\nTop {category}: {top}")
