"""The Wikidata fields of a POI pack: labels, short descriptions and Wikipedia article titles (cs, en).

Asks Wikidata's entity API (`wbgetentities`) for 50 items per request, one request at a time and at most one a second,
with an identifying User-Agent, and waits on 429 and 5xx (Retry-After, else at least 5 s and longer each time), as
the Wikimedia API terms ask (ADR-0014 of trackpilot-android). It sends no `maxlag`: the requests only read, and
Wikidata's maxlag counts the lag of its query service, which stayed above 5 s for hours (December 2026) and stopped two
builds. An error answer is tried again a few times; a `maxlag` one, should it come, up to about 75 minutes.
"""
import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.wikidata.org/w/api.php"
USER_AGENT = "TrackPilotPoiBuild/1.0 (https://github.com/dvdmchl/trackpilot-routing-data)"
LANGUAGES = ("cs", "en")
BATCH = 50
PAUSE_SECONDS = 1.0
TRIES = 8
MAXLAG_TRIES = 20
MAX_WAIT_SECONDS = 300


def _get(url, sleep):
    """The body of a GET of url; retries on 429, 5xx and lost connections."""
    for attempt in range(TRIES):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                body = response.read()
                return gzip.decompress(body) if response.headers.get("Content-Encoding") == "gzip" else body
        except urllib.error.HTTPError as error:
            if error.code != 429 and error.code < 500 or attempt == TRIES - 1:
                raise
            retry_after = error.headers.get("Retry-After") or ""
            wait = int(retry_after) if retry_after.isdigit() else 5 * 2 ** attempt
            print(f"  Wikidata answered HTTP {error.code}, waiting {wait} s", flush=True)
            sleep(max(wait, 5))
        except OSError as error:  # no connection, reset, timeout
            if attempt == TRIES - 1:
                raise
            print(f"  Wikidata: {error}, trying again", flush=True)
            sleep(5 * 2 ** attempt)
    raise AssertionError("unreachable")


def _fields(entity):
    """The pack's fields of one entity: labels, descriptions and articles by language, blank values left out."""
    links = entity.get("sitelinks", {})
    fields = {
        "labels": {k: v["value"] for k, v in entity.get("labels", {}).items() if k in LANGUAGES and v["value"].strip()},
        "descriptions": {
            k: v["value"] for k, v in entity.get("descriptions", {}).items() if k in LANGUAGES and v["value"].strip()
        },
        "articles": {
            language: links[language + "wiki"]["title"]
            for language in LANGUAGES
            if language + "wiki" in links and links[language + "wiki"]["title"].strip()
        },
    }
    return {k: v for k, v in fields.items() if v}


def fetch_entities(qids, get=None, sleep=time.sleep, log_every=5000):
    """{qid: fields} of the items qids that Wikidata has; a merged item is kept under the id asked for."""
    get = get or (lambda url: _get(url, sleep))
    result, qids = {}, sorted(set(qids))
    for start in range(0, len(qids), BATCH):
        batch = qids[start:start + BATCH]
        query = urllib.parse.urlencode({
            "action": "wbgetentities", "format": "json", "ids": "|".join(batch),
            "props": "sitelinks|labels|descriptions", "sitefilter": "|".join(f"{lang}wiki" for lang in LANGUAGES),
            "languages": "|".join(LANGUAGES),
        })
        for attempt in range(MAXLAG_TRIES):
            answer = json.loads(get(f"{API}?{query}"))
            if "entities" in answer:
                break
            # maxlag and other API errors come as HTTP 200 with an error object.
            code = answer.get("error", {}).get("code")
            if code != "maxlag" and attempt >= TRIES - 1:
                break
            wait = min(5 * 2 ** attempt, MAX_WAIT_SECONDS)
            print(f"  Wikidata: {code}, waiting {wait} s", flush=True)
            sleep(wait)
        if "entities" not in answer:
            raise RuntimeError(f"Wikidata gave no entities for {batch[0]}…: {answer.get('error')}")
        for key, entity in answer["entities"].items():
            if "missing" in entity:
                continue
            # A merged item answers under its new id; keep it under the id OSM has.
            result[entity.get("redirects", {}).get("from", key)] = _fields(entity)
        done = start + len(batch)
        if done % log_every < BATCH or done == len(qids):
            print(f"  Wikidata {done}/{len(qids)} items", flush=True)
        sleep(PAUSE_SECONDS)
    return result
