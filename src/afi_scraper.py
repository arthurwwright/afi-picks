import requests
import time
from bs4 import BeautifulSoup
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

AFI_NOW_PLAYING_URL = "https://silver.afi.com/now-playing/"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

SKIP_PREFIXES = ["CIFF", "Oscar®-Nominated Short", "Family Friendly", "Shorts Program"]


def _extract_year(raw_title):
    """Pull a 4-digit year from parentheses at the end of a title, e.g. 'THE MASTER (2012)' -> 2012."""
    m = re.search(r"\((\d{4})\)\s*$", raw_title)
    return int(m.group(1)) if m else None


def _clean_title(raw_title):
    """Strip format notes, presenter prefixes, and years to get a plain film title."""
    title = re.sub(r"^(Advance Screening:\s*)", "", raw_title, flags=re.IGNORECASE).strip()
    title = re.sub(r"^(.+ presents\s+)", "", title, flags=re.IGNORECASE).strip()
    # Remove year in parens at end BEFORE other format stripping
    title = re.sub(r"\s*\(\d{4}\)\s*$", "", title).strip()
    # Remove format suffixes: (Digital), in 70mm, in 35mm, – Director's Cut, (Chapters X-Y)
    title = re.sub(r"\s*[\(\-–]\s*(Digital|in \d+mm|\d+mm|Director.s Cut|Chapters?.+)\)?$", "", title, flags=re.IGNORECASE).strip()
    title = re.sub(r"\s+in \d+mm$", "", title, flags=re.IGNORECASE).strip()
    return title


def _detect_format(raw_title):
    """Extract screening format from raw title if present."""
    if re.search(r"70mm", raw_title, re.IGNORECASE):
        return "70mm"
    if re.search(r"35mm", raw_title, re.IGNORECASE):
        return "35mm"
    if re.search(r"digital", raw_title, re.IGNORECASE):
        return "Digital"
    return None


def fetch_showtimes(detail_url):
    """Fetch showtime info from a film's detail page."""
    try:
        resp = requests.get(detail_url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        time.sleep(0.3)

        showtimes = []
        for wrap in soup.select("div.show_wrap"):
            date_el = wrap.select_one("p")
            date = date_el.get_text(strip=True) if date_el else ""
            times = []
            for a in wrap.select("a.select_show"):
                # Time text is the first text node inside the inner span
                span = a.find("span")
                if span:
                    t = next((s for s in span.children if isinstance(s, str)), None)
                    if t and t.strip():
                        times.append(t.strip())
            if date and times:
                showtimes.append({"date": date, "times": times})

        return showtimes
    except Exception as e:
        print(f"  Warning: could not fetch showtimes for {detail_url}: {e}")
        return []


def scrape_afi_schedule(fetch_showtime_details=True):
    """
    Scrape the AFI Silver now-playing page and return a deduplicated list of films.
    Films showing in multiple formats (Digital + 70mm) are merged into one entry.
    """
    resp = requests.get(AFI_NOW_PLAYING_URL, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # First pass: collect all raw entries
    raw_entries = []
    for card in soup.select("div.item-details"):
        title_el = card.select_one("h3.item-title a")
        if not title_el:
            continue

        raw_title = title_el.get_text(strip=True)

        if any(raw_title.startswith(p) for p in SKIP_PREFIXES):
            continue

        clean = _clean_title(raw_title)
        year = _extract_year(raw_title)
        fmt = _detect_format(raw_title)

        blurb_el = card.select_one("p.blurb.subtext.dskp")
        blurb = blurb_el.get_text(strip=True) if blurb_el else ""
        # Clean trailing "read more"
        blurb = re.sub(r"read more$", "", blurb, flags=re.IGNORECASE).strip()

        detail_url = ""
        link = card.select_one("a[href*='/movies/detail/']")
        if link:
            detail_url = link["href"]

        raw_entries.append({
            "title": clean,
            "raw_title": raw_title,
            "year": year,
            "format": fmt,
            "blurb": blurb,
            "detail_url": detail_url,
        })

    # Second pass: merge format duplicates (same clean title, different format/URL)
    merged = {}
    for entry in raw_entries:
        key = entry["title"].upper()
        if key not in merged:
            merged[key] = {
                "title": entry["title"],
                "year": entry["year"],
                "blurb": entry["blurb"],
                "theater": "AFI Silver",
                "screenings": [],  # list of {format, detail_url, showtimes}
            }
        merged[key]["screenings"].append({
            "format": entry["format"],
            "detail_url": entry["detail_url"],
            "showtimes": [],
        })

    films = list(merged.values())

    # Third pass: fetch showtimes for all screenings in parallel
    if fetch_showtime_details:
        all_screenings = [s for f in films for s in f["screenings"] if s["detail_url"]]
        total = len(all_screenings)
        print(f"Fetching showtimes for {total} screenings across {len(films)} films...")

        def fetch_one(screening):
            screening["showtimes"] = fetch_showtimes(screening["detail_url"])
            return screening

        with ThreadPoolExecutor(max_workers=10) as executor:
            list(executor.map(fetch_one, all_screenings))

    return films


if __name__ == "__main__":
    films = scrape_afi_schedule(fetch_showtime_details=True)
    print(f"\nFound {len(films)} films at AFI Silver:\n")
    for f in films:
        print(f"  {f['title']}")
        for s in f["screenings"]:
            fmt = f"[{s['format']}] " if s["format"] else ""
            for st in s["showtimes"]:
                print(f"    {fmt}{st['date']}: {', '.join(st['times'])}")
