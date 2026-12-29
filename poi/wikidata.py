"""The Wikidata fields of a POI pack: labels, short descriptions, Wikipedia article titles (cs, en) and facts.

The facts (trackpilot-android #261) are the statements that the app's audio guide tells, in the form of
docs/architecture/poi-pack-format.md; the labels of the items they link are asked for afterwards. They follow the rules
of the app's live adapter (`WikidataEnricher`, `WikidataValues`), so that a place is told the same with and without a
connection.

Asks Wikidata's entity API (`wbgetentities`) for 50 items per request, one request at a time and at most one a second,
with an identifying User-Agent, and waits on 429 and 5xx (Retry-After, else at least 5 s and longer each time), as
the Wikimedia API terms ask (ADR-0014 of trackpilot-android). It sends no `maxlag`: the requests only read, and
Wikidata's maxlag counts the lag of its query service, which stayed above 5 s for hours (December 2026) and stopped two
builds. An error answer is tried again a few times; a `maxlag` one, should it come, up to about 75 minutes.
"""
import decimal
import gzip
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.wikidata.org/w/api.php"
USER_AGENT = "TrackPilotPoiBuild/1.0 (https://github.com/dvdmchl/trackpilot-routing-data)"
LANGUAGES = ("cs", "en")
ANY_LANGUAGE = "mul"  # Wikidata's default label, which stands for the languages without their own.
BATCH = 50
PAUSE_SECONDS = 1.0
TRIES = 8
MAXLAG_TRIES = 20
MAX_WAIT_SECONDS = 300

# The properties of the app's fact sheet (`FactKind`), in the order in which its live adapter gives them.
DATES = ("P571", "P576", "P1619")
METRES = ("P2048", "P2044", "P2043", "P4511")
FACTS = ("P571", "P576", "P84", "P149", "P1435", "P2048", "P2044", "P1619", "P170", "P112", "P186", "P547", "P2043",
         "P4511", "P4552", "P131", "P138")
_ENTITY = "http://www.wikidata.org/entity/"
_METRES_PER_UNIT = {_ENTITY + "Q11573": decimal.Decimal(1), _ENTITY + "Q3710": decimal.Decimal("0.3048")}
_TIME = re.compile(r"([+-])(\d+)-(\d{2})-(\d{2})T.*")
_DAY, _MONTH, _YEAR, _DECADE, _CENTURY = 11, 10, 9, 8, 7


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


def date_of(time_text, precision):
    """A Wikidata time as precise as it is: `1348-05-12`, `1348-05`, `1348`, `1340s`, `C14`; None for a vaguer one."""
    match = _TIME.fullmatch(time_text)
    if not match:
        return None
    sign, year, month, day = match[1], int(match[2]), match[3], match[4]
    if sign == "-":
        return None  # The fact sheet has no years BCE.
    if precision >= _DAY and month != "00" and day != "00":
        return f"{year}-{month}-{day}"
    if precision >= _MONTH and month != "00":
        return f"{year}-{month}"
    if precision >= _YEAR:
        return str(year)
    if precision == _DECADE:
        return f"{year // 10 * 10}s"
    if precision == _CENTURY and year > 0:
        return f"C{(year + 99) // 100}"
    return None


def metres_of(amount, unit):
    """A Wikidata quantity in metres as a plain number, converted from feet; None in another unit."""
    if unit not in _METRES_PER_UNIT:
        return None
    text = f"{decimal.Decimal(amount) * _METRES_PER_UNIT[unit]:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _fact(prop, claim):
    """The pack's fact of one statement, without the labels of a linked item; None for a value it cannot carry."""
    snak = claim.get("mainsnak", {})
    if snak.get("snaktype") != "value":
        return None
    value = snak["datavalue"]["value"]
    if prop in DATES:
        date = date_of(value["time"], value["precision"])
        return date and {"value": date}
    if prop in METRES:
        metres = metres_of(value["amount"], value["unit"])
        return metres and {"value": metres, "unit": "m"}
    return {"item": value["id"]} if value.get("id", "").startswith("Q") else None


def _facts(entity):
    """{property: [fact]} of the statements of FACTS: the preferred ones where there are any, never deprecated ones."""
    claims, facts = entity.get("claims") or {}, {}
    for prop in FACTS:
        ranked = [c for c in claims.get(prop, []) if c.get("rank") != "deprecated"]
        chosen = [c for c in ranked if c.get("rank") == "preferred"] or ranked
        found = []
        for fact in (_fact(prop, claim) for claim in chosen):
            if fact and fact not in found:
                found.append(fact)
        if found:
            facts[prop] = found
    return facts


def _labels(entity):
    """The labels of an entity by language; the default one for a language that has none of its own."""
    labels = {k: v["value"] for k, v in (entity.get("labels") or {}).items() if v["value"].strip()}
    found = {language: labels.get(language) or labels.get(ANY_LANGUAGE) for language in LANGUAGES}
    return {language: label for language, label in found.items() if label}


def _fields(entity):
    """The pack's fields of one entity: labels, descriptions and articles by language, blank values left out, facts."""
    links = entity.get("sitelinks", {})
    fields = {
        "labels": _labels(entity),
        "descriptions": {
            k: v["value"] for k, v in entity.get("descriptions", {}).items() if k in LANGUAGES and v["value"].strip()
        },
        "articles": {
            language: links[language + "wiki"]["title"]
            for language in LANGUAGES
            if language + "wiki" in links and links[language + "wiki"]["title"].strip()
        },
        "facts": _facts(entity),
    }
    return {k: v for k, v in fields.items() if v}


def _entities(qids, props, get, sleep, log_every):
    """Yields (id asked for, entity) of the items qids that Wikidata has, with the props of the request."""
    qids = sorted(set(qids))
    for start in range(0, len(qids), BATCH):
        batch = qids[start:start + BATCH]
        query = urllib.parse.urlencode({
            "action": "wbgetentities", "format": "json", "ids": "|".join(batch),
            "languages": "|".join((*LANGUAGES, ANY_LANGUAGE)), **props,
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
            yield entity.get("redirects", {}).get("from", key), entity
        done = start + len(batch)
        if done % log_every < BATCH or done == len(qids):
            print(f"  Wikidata {done}/{len(qids)} items", flush=True)
        sleep(PAUSE_SECONDS)


def fetch_entities(qids, get=None, sleep=time.sleep, log_every=5000):
    """{qid: fields} of the items qids that Wikidata has; a merged item is kept under the id asked for.

    A fact whose linked item has no label in LANGUAGES is left out: there is nothing to tell.
    """
    get = get or (lambda url: _get(url, sleep))
    props = {"props": "sitelinks|labels|descriptions|claims",
             "sitefilter": "|".join(f"{lang}wiki" for lang in LANGUAGES)}
    result = {qid: _fields(entity) for qid, entity in _entities(qids, props, get, sleep, log_every)}
    linked = {fact["item"] for fields in result.values() for facts in fields.get("facts", {}).values()
              for fact in facts if "item" in fact}
    print(f"  {len(linked)} linked items", flush=True)
    labels = {qid: _labels(entity) for qid, entity in _entities(linked, {"props": "labels"}, get, sleep, log_every)}
    for fields in result.values():
        facts = {
            prop: [fact | {"labels": labels[fact["item"]]} if "item" in fact else fact
                   for fact in facts if "item" not in fact or labels.get(fact["item"])]
            for prop, facts in fields.pop("facts", {}).items()
        }
        facts = {prop: found for prop, found in facts.items() if found}
        if facts:
            fields["facts"] = facts
    return result
