import os
import re
import json
import pandas as pd
import anthropic
from dotenv import load_dotenv

load_dotenv()


def _build_taste_summary(ratings_path=None, limit=60):
    if ratings_path is None:
        data_dir = os.environ.get("DATA_DIR", "data")
        ratings_path = os.path.join(data_dir, "ratings.csv")
    """Format top-rated films into a compact summary for the prompt."""
    df = pd.read_csv(ratings_path)
    df = df[df["Rating"] >= 3.5].sort_values("Rating", ascending=False).head(limit)
    lines = []
    for _, row in df.iterrows():
        lines.append(f"- {row['Name']} ({int(row['Year']) if pd.notna(row.get('Year')) else '?'}) — {row['Rating']}★")
    return "\n".join(lines)


def score_with_claude(afi_films):
    """
    Send all AFI films to Claude in a single API call and return scored results.
    Each film gets a score 0-100 and a brief reason.
    Falls back gracefully if no API key is set.
    """
    load_dotenv(override=True)  # re-read .env in case it changed after startup
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or api_key == "your_anthropic_key_here":
        print("No Anthropic API key found — skipping Claude scoring.")
        return {}

    print("Scoring films with Claude...")
    taste_summary = _build_taste_summary()

    # Build the film list for the prompt
    films_text = ""
    for i, film in enumerate(afi_films):
        genres = ", ".join(film.get("genres") or [])
        director = film.get("director") or "Unknown"
        year = film.get("year") or "?"
        overview = (film.get("overview") or "")[:180]
        keywords = ", ".join((film.get("keywords") or [])[:6])
        films_text += f"{i + 1}. {film['title']} ({year})\n"
        films_text += f"   Director: {director} | Genres: {genres}\n"
        if keywords:
            films_text += f"   Themes: {keywords}\n"
        if overview:
            films_text += f"   {overview}\n"
        films_text += "\n"

    prompt = f"""You are helping me decide which films to see at a local art-house theater.

Here are my top-rated films on Letterboxd — these define my taste:
{taste_summary}

Based on my taste above, score each of the following films from 0-100 on how much I would personally enjoy seeing them. Be honest and discriminating — not everything deserves a high score.

For each film, write exactly two sentences:
1. A spoiler-free hook or tagline — the kind of thing you'd see on a showtime listing. Describe what kind of film it is and why it's worth seeing, without revealing plot twists or endings.
2. A note on the mood/vibe of the film and how it connects (or doesn't) to my taste — draw specific links to directors, themes, or films I've rated highly. Be direct and specific.

Tone: earnest and intelligent, but not fawning or pretentious. Write like a knowledgeable friend, not a press kit. Avoid AI writing hallmarks: no em-dashes for effect, no words like "delves," "tapestry," "nuanced," "poignant," "hauntingly," or "formally innovative." Don't address me directly (no "you'll love" or "your taste"). Just describe and connect.

Films to score:
{films_text}
Return ONLY a valid JSON array, no other text. Format:
[{{"title": "exact title as listed above", "score": 85, "reason": "Sentence one: spoiler-free hook. Sentence two: mood/vibe and taste connections."}}]"""

    client = anthropic.Anthropic(api_key=api_key)
    message = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=16000,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = message.content[0].text.strip()

    # Strip markdown code fences if present
    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]
        raw = raw.strip()

    scored = json.loads(raw)

    # Build lookup by title — strip year in parens Claude sometimes appends
    lookup = {}
    for item in scored:
        key = re.sub(r"\s*\(\d{4}\)\s*$", "", item["title"]).strip().upper()
        lookup[key] = {
            "score": item.get("score", 50),
            "reason": item.get("reason", ""),
        }

    return lookup


def apply_claude_scores(afi_films, scores_lookup):
    """Apply Claude scores to the film list and re-sort."""
    for film in afi_films:
        key = film["title"].upper()
        if key in scores_lookup:
            film["score"] = scores_lookup[key]["score"]
            film["claude_reason"] = scores_lookup[key]["reason"]
        else:
            film["score"] = film.get("raw_score", 0)
            film["claude_reason"] = ""

    afi_films.sort(key=lambda x: x["score"], reverse=True)
    return afi_films
