import requests
import time
from bs4 import BeautifulSoup
from datetime import datetime, date
import re

SUNS_BASE_URL = "https://sunscinema.com"
SUNS_HOME_URL = "https://sunscinema.com/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}


def _parse_suns_date(date_str):
    """
    Parse Suns Cinema date strings like 'Sat, Feb 28' or 'Saturday, February 28'
    into "Saturday, February 28, 2026" format (matching AFI's format for app.py).
    Adds current year; bumps to next year if month has already passed by >1 month.
    """
    date_str = date_str.strip()
    # Try short format: "Sat, Feb 28"
    for fmt in ("%a, %b %d", "%A, %B %d", "%B %d"):
        try:
            parsed = datetime.strptime(date_str, fmt)
            today = date.today()
            year = today.year
            # If the month is more than 1 month in the past, assume next year
            if parsed.month < today.month - 1:
                year += 1
            full = parsed.replace(year=year)
            return full.strftime("%A, %B %d, %Y")
        except ValueError:
            continue
    return None


def _fetch_film_page(url):
    """Fetch a Suns Cinema film detail page and extract title + showtimes."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        time.sleep(0.3)

        # Title: look for h1 first, then h2
        title = None
        for tag in ["h1", "h2"]:
            el = soup.find(tag)
            if el:
                title = el.get_text(strip=True)
                break

        # Showtimes: FilmBot puts dates in <p> and times in <a href="/purchase/...">
        # Structure is typically a <p>Sat, Feb 28</p> followed by a <ul> with <li> times
        showtimes_by_date = {}
        current_date = None

        # Look for the showtimes section — FilmBot uses a div.showtimes or similar
        # Try to find date+time pairs anywhere in the page body
        body = soup.find("body")
        if not body:
            return title, []

        # Walk through elements looking for date strings and time links
        for el in body.find_all(["p", "li", "a", "span"]):
            text = el.get_text(strip=True)

            # Detect date patterns like "Sat, Feb 28" or "Saturday, February 28"
            if re.match(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+\w+\s+\d{1,2}$", text, re.IGNORECASE):
                normalized = _parse_suns_date(text)
                if normalized:
                    current_date = normalized
                    if current_date not in showtimes_by_date:
                        showtimes_by_date[current_date] = []

            # Detect time patterns — either in purchase links OR plain text (sold-out shows)
            else:
                time_match = re.search(r"\b(\d{1,2}:\d{2}\s*(?:am|pm))", text, re.IGNORECASE)
                if time_match and current_date:
                    # Only add if this element is small (not a big text block)
                    # and the time isn't already recorded for this date
                    t = time_match.group(1)
                    if len(text) < 60 and t not in showtimes_by_date.get(current_date, []):
                        if current_date not in showtimes_by_date:
                            showtimes_by_date[current_date] = []
                        showtimes_by_date[current_date].append(t)

        # Convert to list of {date, times}
        showtimes = [
            {"date": d, "times": times}
            for d, times in showtimes_by_date.items()
            if times
        ]

        return title, showtimes

    except Exception as e:
        print(f"  Warning: could not fetch Suns Cinema page {url}: {e}")
        return None, []


def scrape_suns_schedule():
    """
    Scrape Suns Cinema's homepage to find currently playing films,
    then fetch each film's detail page for showtimes.
    Returns a list of film dicts in the same format as the AFI scraper.
    """
    try:
        resp = requests.get(SUNS_HOME_URL, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
    except Exception as e:
        print(f"  Warning: could not fetch Suns Cinema homepage: {e}")
        return []

    # Find all links to /movies/ detail pages
    film_links = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        # Match paths like /movies/film-slug/ or https://sunscinema.com/movies/film-slug/
        if re.search(r"/movies/[^/]+/?$", href):
            if href.startswith("http"):
                film_links.add(href.rstrip("/") + "/")
            else:
                film_links.add(SUNS_BASE_URL + href.rstrip("/") + "/")

    if not film_links:
        print("  Warning: no film links found on Suns Cinema homepage")
        return []

    print(f"Found {len(film_links)} films on Suns Cinema homepage, fetching details...")
    films = []
    for url in sorted(film_links):
        title, showtimes = _fetch_film_page(url)
        if not title:
            continue

        # Extract year from title if present: "Film Title (2023)"
        year = None
        year_match = re.search(r"\((\d{4})\)\s*$", title)
        if year_match:
            year = int(year_match.group(1))
            title = re.sub(r"\s*\(\d{4}\)\s*$", "", title).strip()

        if not showtimes:
            print(f"  No showtimes found for: {title}")
            continue

        films.append({
            "title": title,
            "year": year,
            "theater": "Suns Cinema",
            "screenings": [
                {
                    "format": None,
                    "detail_url": url,
                    "showtimes": showtimes,
                }
            ],
        })
        print(f"  {title}: {len(showtimes)} showtime date(s)")

    return films


if __name__ == "__main__":
    films = scrape_suns_schedule()
    print(f"\nFound {len(films)} films at Suns Cinema:\n")
    for f in films:
        print(f"  {f['title']}")
        for s in f["screenings"]:
            for st in s["showtimes"]:
                print(f"    {st['date']}: {', '.join(st['times'])}")
