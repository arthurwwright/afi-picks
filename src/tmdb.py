import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("TMDB_API_KEY")
BASE_URL = "https://api.themoviedb.org/3"


def search_movie(title, year=None):
    params = {"api_key": API_KEY, "query": title, "language": "en-US"}
    if year:
        params["year"] = year
    resp = requests.get(f"{BASE_URL}/search/movie", params=params)
    results = resp.json().get("results", [])
    if not results:
        return None

    # Prefer results whose title closely matches the query and have meaningful vote counts.
    # This prevents obscure or wrong-match results from winning over well-known films.
    title_upper = title.upper()
    def match_score(r):
        title_match = r.get("title", "").upper() == title_upper
        has_votes = r.get("vote_count", 0) > 50
        popularity = r.get("popularity", 0)
        return (title_match, has_votes, popularity)

    results.sort(key=match_score, reverse=True)
    return results[0]


def get_movie_details(tmdb_id):
    params = {"api_key": API_KEY, "append_to_response": "credits,keywords"}
    resp = requests.get(f"{BASE_URL}/movie/{tmdb_id}", params=params)
    time.sleep(0.25)
    return resp.json()


def get_movie_info(title, year=None):
    result = search_movie(title, year)
    if not result:
        return None
    details = get_movie_details(result["id"])
    genres = [g["name"] for g in details.get("genres", [])]
    director = next(
        (c["name"] for c in details.get("credits", {}).get("crew", []) if c["job"] == "Director"),
        None,
    )
    cast = [c["name"] for c in details.get("credits", {}).get("cast", [])[:5]]
    keywords = [k["name"] for k in details.get("keywords", {}).get("keywords", [])]
    release_year = int(details.get("release_date", "0000")[:4]) if details.get("release_date") else None
    decade = f"{(release_year // 10) * 10}s" if release_year else None
    return {
        "tmdb_id": details["id"],
        "title": details.get("title"),
        "year": release_year,
        "decade": decade,
        "genres": genres,
        "director": director,
        "cast": cast,
        "keywords": keywords,
        "overview": details.get("overview"),
        "poster_path": details.get("poster_path"),
        "origin_country": details.get("origin_country", []),
    }


if __name__ == "__main__":
    info = get_movie_info("The Master", 2012)
    print(info)
