#!/usr/bin/env python3
"""Pull public job postings from company career boards and filter for NYC / San Diego.

Uses the public Greenhouse and Lever JSON APIs (no login needed).
Run on your own computer:

    python3 find_jobs.py                 # writes jobs.csv in this folder
    python3 find_jobs.py --keywords intern "new grad" analyst

Add companies to COMPANIES below. Board tokens are the part of the careers
URL after greenhouse.io/ or lever.co/ (e.g. boards.greenhouse.io/coinbase -> "coinbase").
"""

import argparse
import csv
import json
import os
import urllib.request

COMPANIES = [
    # (platform, board token)
    ("greenhouse", "coinbase"),
]

LOCATION_KEYWORDS = ["new york", "nyc", "san diego"]
DEFAULT_KEYWORDS = ["intern", "new grad", "analyst", "associate", "university"]


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "job-search-script/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_greenhouse(token):
    data = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs")
    for job in data.get("jobs", []):
        yield {
            "company": token,
            "title": job.get("title", ""),
            "location": (job.get("location") or {}).get("name", ""),
            "url": job.get("absolute_url", ""),
            "posted": job.get("updated_at", ""),
        }


def fetch_lever(token):
    data = fetch_json(f"https://api.lever.co/v0/postings/{token}?mode=json")
    for job in data:
        yield {
            "company": token,
            "title": job.get("text", ""),
            "location": (job.get("categories") or {}).get("location", ""),
            "url": job.get("hostedUrl", ""),
            "posted": job.get("createdAt", ""),
        }


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever}


def matches(job, keywords):
    loc = job["location"].lower()
    title = job["title"].lower()
    return any(k in loc for k in LOCATION_KEYWORDS) and any(k in title for k in keywords)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keywords", nargs="+", default=DEFAULT_KEYWORDS)
    parser.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "jobs.csv"))
    args = parser.parse_args()

    keywords = [k.lower() for k in args.keywords]
    rows = []
    for platform, token in COMPANIES:
        try:
            for job in FETCHERS[platform](token):
                if matches(job, keywords):
                    rows.append(job)
        except Exception as e:  # keep going if one board fails
            print(f"[warn] {platform}:{token} failed: {e}")

    with open(args.out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["company", "title", "location", "url", "posted", "status", "notes"])
        writer.writeheader()
        for row in rows:
            row.setdefault("status", "to apply")
            row.setdefault("notes", "")
            writer.writerow(row)

    print(f"Wrote {len(rows)} matching jobs to {args.out}")


if __name__ == "__main__":
    main()
