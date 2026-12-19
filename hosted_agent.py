"""HiredAgent hosted Agentverse single file.

Paste this whole file into the Agentverse hosted agent editor.
Name the agent HiredAgent. No seed, port, mailbox flag, dotenv, or local
file is needed in hosted mode. Optional Shipmas telemetry reads
MS_PROJECT_ID and MS_INGEST_KEY from environment only, no key lives in
this code, and it stays silent when those values are absent.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

USER_AGENT = "HiredAgent/1.0 (Merry Shipmas Fetch.ai entry)"
CACHE_TTL_SECONDS = 1800
_cache: dict[str, tuple[float, list[dict]]] = {}
_last_results: dict[str, list[dict]] = {}
# ASI:One may change sender between messages, so keep the most recent
# public shortlist as a pitch fallback. Listings and skills only, no
# personal data, and it expires after 30 minutes.
_last_global: dict = {"at": 0.0, "jobs": []}

# Hosted Agentverse resets global variables after each invocation, so the
# shortlist also lives in Agent Storage through ctx.storage. Only public
# listing fields and the searched skills are stored, no personal data.
_STORAGE_GLOBAL_KEY = "hired:last:global"


def _storage_sender_key(sender: str) -> str:
    digest = hashlib.sha256(str(sender).encode("utf-8")).hexdigest()[:24]
    return f"hired:last:{digest}"


def _public_job(job: dict) -> dict:
    return {
        "title": job.get("title", ""),
        "company": job.get("company", ""),
        "geo": job.get("geo", ""),
        "salary_min": job.get("salary_min", 0),
        "salary_max": job.get("salary_max", 0),
        "currency": job.get("currency", "USD"),
        "url": job.get("url", ""),
        "source": job.get("source", ""),
        "tags": list(job.get("tags", [])),
        "score": job.get("score", 0),
        "why": list(job.get("why", [])),
        "_skills": list(job.get("_skills", [])),
    }


def _save_shortlist(storage, sender: str, jobs: list[dict]) -> None:
    if storage is None:
        return
    payload = json.dumps({"at": time.time(), "jobs": [_public_job(j) for j in jobs]})
    for key in (_storage_sender_key(sender), _STORAGE_GLOBAL_KEY):
        try:
            storage.set(key, payload)
        except Exception:
            pass


def _load_shortlist(storage, sender: str) -> list[dict]:
    if storage is None:
        return []
    for key in (_storage_sender_key(sender), _STORAGE_GLOBAL_KEY):
        try:
            raw = storage.get(key)
        except Exception:
            continue
        if not raw:
            continue
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
            limit = 600 if key == _STORAGE_GLOBAL_KEY else CACHE_TTL_SECONDS
            if time.time() - float(data.get("at", 0)) >= limit:
                continue
            jobs = [j for j in data.get("jobs", []) if isinstance(j, dict) and j.get("title")]
        except Exception:
            continue
        if jobs:
            return jobs
    return []

SAMPLE_JOBS = [
    {
        "title": "Sample Backend Engineer (Python)",
        "company": "SampleCo (sample)",
        "geo": "Worldwide",
        "salary_min": 90000,
        "salary_max": 130000,
        "currency": "USD",
        "url": "https://jobicy.com",
        "source": "Sample data only",
        "tags": ["python", "backend"],
        "level": "Senior",
        "published": "",
    },
    {
        "title": "Remote Operations Manager",
        "company": "DemoCo",
        "geo": "Worldwide",
        "salary_min": 70000,
        "salary_max": 100000,
        "currency": "USD",
        "url": "https://jobicy.com",
        "source": "Jobicy (sample)",
        "tags": ["operations", "product", "support"],
        "level": "Senior",
        "published": "",
    },
    {
        "title": "Brand Designer",
        "company": "Sample Studio",
        "geo": "Europe",
        "salary_min": 55000,
        "salary_max": 80000,
        "currency": "EUR",
        "url": "https://himalayas.app",
        "source": "Himalayas (sample)",
        "tags": ["design", "figma", "marketing"],
        "level": "Mid",
        "published": "",
    },
]

SKILL_WORDS = [
    "python", "javascript", "typescript", "react", "node", "java", "golang",
    "rust", "php", "laravel", "django", "fastapi", "sql", "postgresql",
    "aws", "docker", "kubernetes", "llm", "ai", "ml", "data", "devops",
    "frontend", "backend", "fullstack", "mobile", "android", "ios",
    "design", "figma", "marketing", "sales", "support", "writing",
    "product", "qa", "security", "blockchain", "solidity",
    "nursing", "healthcare", "accounting", "finance", "legal", "teaching",
    "operations", "recruiting", "copywriting", "translation", "chef",
    "engineering", "analytics", "consulting", "logistics",
]
SKILL_SYNONYMS = {
    "js": "javascript", "ts": "typescript", "go": "golang",
    "k8s": "kubernetes", "postgres": "postgresql", "rn": "react",
    "ux": "design", "ui": "design", "hr": "recruiting",
    "nurse": "nursing", "accountant": "accounting", "teacher": "teaching",
    "writer": "writing", "copywriter": "copywriting",
}
GEO_WORDS = [
    ("asia pacific", "Asia"), ("apac", "Asia"), ("asia", "Asia"),
    ("latin america", "Latin America"), ("south america", "Latin America"),
    ("north america", "Americas"), ("americas", "Americas"),
    ("middle east", "Middle East"), ("africa", "Africa"),
    ("oceania", "Oceania"), ("australia", "Oceania"),
    ("new zealand", "Oceania"), ("europe", "Europe"), ("emea", "Europe"),
    ("united states", "USA"), ("usa", "USA"), ("canada", "Canada"),
    ("india", "India"), ("germany", "Germany"),
    ("united kingdom", "United Kingdom"), ("worldwide", "Worldwide"),
    ("anywhere", "Worldwide"), ("global", "Worldwide"),
]
CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR"}
CURRENCY_CODES = ["usd", "eur", "gbp", "cad", "aud", "jpy", "inr", "sgd", "chf", "nzd", "zar", "brl", "mxn"]


def strip_leading_mention(text: str) -> str:
    """Drop an ASI:One style agent mention at the start of a message."""
    cleaned = (text or "").strip()
    while True:
        stripped = re.sub(r"^@[A-Za-z0-9][A-Za-z0-9_.-]*(?:\s*[:,])?\s+", "", cleaned, count=1)
        if stripped == cleaned:
            return re.sub(r"^@[A-Za-z0-9][A-Za-z0-9_.-]*$", "", cleaned).strip()
        cleaned = stripped.strip()


def parse_query(text: str) -> dict:
    import difflib

    raw = strip_leading_mention(text or "")
    low = raw.lower()
    notes: list[str] = []
    skills: list[str] = []
    for word in re.findall(r"[a-z][a-z0-9+#.-]*", low):
        canonical = SKILL_SYNONYMS.get(word, word)
        if canonical in SKILL_WORDS and canonical not in skills:
            skills.append(canonical)
    if not skills:
        # Free-form skill phrase, for example "remote nursing jobs" or
        # "accounting roles", so non-tech skills still search.
        m = re.search(r"(?:remote\s+)?([a-z][a-z ]{1,30}?)\s+(?:jobs?|roles?|work)\b", low)
        if m:
            stop = {"find", "remote", "me", "a", "the", "any", "good", "new", "open"}
            phrase = [w for w in m.group(1).split() if w not in stop]
            if phrase:
                skills = [" ".join(phrase[-2:])]
    if skills and skills[0] not in SKILL_WORDS:
        close = difflib.get_close_matches(skills[0], SKILL_WORDS, n=1, cutoff=0.78)
        if close:
            notes.append(f"Read '{skills[0]}' as '{close[0]}'.")
            skills = [close[0]]
    salary = 0
    currency = ""
    m = re.search(
        r"(?:over|above|min(?:imum)?|at least|>=?)\s*(?:([$€£¥₹])|(usd|eur|gbp|cad|aud|jpy|inr|sgd|chf|nzd|zar|brl|mxn))?\s*([\d][\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?\s*(usd|eur|gbp|cad|aud|jpy|inr|sgd|chf|nzd|zar|brl|mxn)?",
        low,
    ) or re.search(r"([$€£¥₹])\s*([\d][\d,]*(?:\.\d+)?)\s*(k|m|thousand|million)?", low)
    if m and m.re.groups >= 5:
        symbol = m.group(1) or ""
        amount = float(m.group(3).replace(",", ""))
        unit = m.group(4) or ""
        if unit in ("k", "thousand"):
            amount *= 1000
        elif unit in ("m", "million"):
            amount *= 1000000
        salary = int(amount)
        code = m.group(5) or m.group(2)
    elif m:
        symbol = m.group(1) or ""
        amount = float(m.group(2).replace(",", ""))
        unit = m.group(3) or ""
        if unit in ("k", "thousand"):
            amount *= 1000
        elif unit in ("m", "million"):
            amount *= 1000000
        salary = int(amount)
        code = None
    if m:
        currency = (code or CURRENCY_SYMBOLS.get(symbol, "")).upper()
        if salary and not currency:
            currency = "USD"
            notes.append("No currency named, so the salary floor is read as USD. Name a currency to change that.")
        if salary > 10000000:
            notes.append("That salary floor is above almost every listing, so closest matches below it are shown and labelled.")
    geo = ""
    for word, label in GEO_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", low):
            geo = label
            break
    if not geo:
        m = re.search(r"\b([a-z][a-z ]{1,24}?)\s+friendly\b", low)
        if m and m.group(1).strip() not in ("remote", "timezone", "time zone"):
            notes.append(f"Region '{m.group(1).strip()}' is not one I can verify, so I searched worldwide and kept each listing's region visible.")
    return {"skills": skills, "min_salary": salary, "currency": currency,
            "geo": geo, "raw": raw, "notes": notes}


def _get_json(url: str, timeout: float = 7.0) -> dict:
    headers_list = [
        {"User-Agent": USER_AGENT, "Accept": "application/json", "Accept-Language": "en-US,en;q=0.9"},
        {"User-Agent": "Mozilla/5.0 (compatible; HiredAgent/1.0)", "Accept": "application/json,text/plain,*/*", "Accept-Language": "en-US,en;q=0.9"},
    ]
    last_error = None
    for headers in headers_list:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except Exception as exc:
            last_error = exc
    raise last_error


def _num(value) -> int:
    try:
        return int(float(str(value).replace(",", "").replace("$", "")))
    except (TypeError, ValueError):
        return 0


def _annual_salary(lo, hi, period, currency) -> tuple[int, int]:
    """Normalize a source salary to yearly and drop implausible figures.

    Jobicy sends salaryMin/salaryMax with salaryPeriod hourly, monthly,
    or yearly. A yearly figure above one million in a major currency is
    a source data error, for example a yen scale figure labelled USD,
    so it is shown as not listed instead of a fantasy salary.
    """
    lo, hi = _num(lo), _num(hi)
    factor = {"hourly": 2080, "daily": 260, "weekly": 52,
              "monthly": 12, "yearly": 1, "annual": 1}.get(
                  str(period or "yearly").lower(), 1)
    lo, hi = lo * factor, hi * factor
    major = {"USD", "EUR", "GBP", "CAD", "AUD", "CHF", "SGD", "NZD"}
    if hi > 1000000 and (currency or "USD").upper() in major:
        return 0, 0
    if lo and hi and lo > hi:
        lo = 0
    return lo, hi


def fetch_jobicy(query: dict) -> list[dict]:
    tag = query["skills"][0] if query["skills"] else ""
    geo_param = {"Asia": "asia", "Europe": "europe", "USA": "usa",
                 "Latin America": "latam", "Africa": "africa",
                 "Oceania": "oceania"}.get(query.get("geo", ""), "")
    variants = [{}]
    if geo_param:
        variants.append({"geo": geo_param})
    def fetch_variant(extra):
        params = {"count": "50", **extra}
        if tag:
            params["tag"] = tag
        url = "https://jobicy.com/api/v2/remote-jobs?" + urllib.parse.urlencode(params)
        return _get_json(url).get("jobs", []) or []

    raw_jobs, seen_ids, errors = [], set(), []
    with ThreadPoolExecutor(max_workers=len(variants)) as pool:
        for fut in [pool.submit(fetch_variant, v) for v in variants]:
            try:
                found = fut.result(timeout=8)
            except Exception as exc:
                errors.append(exc)
                continue
            for j in found:
                if j.get("id") not in seen_ids:
                    seen_ids.add(j.get("id"))
                    raw_jobs.append(j)
    if not raw_jobs and errors:
        raise errors[0]
    jobs = []
    for j in raw_jobs:
        currency = j.get("salaryCurrency") or "USD"
        lo, hi = _annual_salary(
            j.get("salaryMin", j.get("annualSalaryMin")),
            j.get("salaryMax", j.get("annualSalaryMax")),
            j.get("salaryPeriod"), currency)
        jobs.append({
            "title": j.get("jobTitle", ""),
            "company": j.get("companyName", ""),
            "geo": j.get("jobGeo", ""),
            "salary_min": lo,
            "salary_max": hi,
            "currency": currency,
            "url": j.get("url", ""),
            "source": "Jobicy",
            "tags": [str(t).lower() for t in (j.get("jobIndustry") or [])] if isinstance(j.get("jobIndustry"), list) else [str(j.get("jobIndustry", "")).lower()],
            "level": j.get("jobLevel", ""),
            "published": str(j.get("pubDate", "")),
            "excerpt": re.sub(r"<[^>]+>", " ", str(j.get("jobExcerpt", "")))[:300],
        })
    return jobs


def fetch_himalayas(query: dict) -> list[dict]:
    q = " ".join(query["skills"][:2]) or "remote"
    url = "https://himalayas.app/jobs/api/search?" + urllib.parse.urlencode({"q": q, "limit": "20"})
    data = _get_json(url)
    jobs = []
    for j in data.get("jobs", []) or []:
        locs = j.get("locationRestrictions") or []
        currency = j.get("currency") or "USD"
        lo, hi = _annual_salary(j.get("minSalary"), j.get("maxSalary"),
                                j.get("salaryPeriod"), currency)
        jobs.append({
            "title": j.get("title", ""),
            "company": j.get("companyName", ""),
            "geo": ", ".join(str(x) for x in locs) if locs else "Worldwide",
            "salary_min": lo,
            "salary_max": hi,
            "currency": currency,
            "url": j.get("applicationLink") or j.get("guid") or "https://himalayas.app",
            "source": "Himalayas",
            "tags": [str(t).lower() for t in (j.get("categories") or [])],
            "level": str(j.get("seniority", "")),
            "published": str(j.get("pubDate", "")),
            "excerpt": re.sub(r"<[^>]+>", " ", str(j.get("excerpt", "")))[:300],
        })
    return jobs


def fetch_jobs(query: dict) -> tuple[list[dict], list[str]]:
    key = json.dumps(query, sort_keys=True)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL_SECONDS:
        return hit[1], ["cache"]
    jobs: list[dict] = []
    sources: list[str] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {pool.submit(fetch_jobicy, query): "Jobicy", pool.submit(fetch_himalayas, query): "Himalayas"}
        for fut, name in futures.items():
            try:
                found = fut.result(timeout=12)
                if found:
                    jobs.extend(found)
                    sources.append(name)
            except Exception:
                continue
    if not jobs and (query.get("skills") or query.get("geo")):
        # A tagged or geo filtered request can fail or return empty on
        # hosted egress while the plain public feed still works. Retry
        # broad, then ranking still scores the requested skills.
        broad = {**query, "skills": [], "geo": ""}
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {pool.submit(fetch_jobicy, broad): "Jobicy", pool.submit(fetch_himalayas, broad): "Himalayas"}
            for fut, name in futures.items():
                try:
                    found = fut.result(timeout=12)
                    if found:
                        jobs.extend(found)
                        if name not in sources:
                            sources.append(name)
                except Exception:
                    continue
    if jobs:
        _cache[key] = (time.time(), jobs)
    return jobs, sources


def score_job(job: dict, query: dict) -> tuple[int, list[str]]:
    score = 0
    why: list[str] = []
    hay = " ".join([job.get("title", ""), " ".join(job.get("tags", [])), job.get("excerpt", "")]).lower()
    for skill in query["skills"]:
        if skill in hay:
            score += 30
            why.append(skill)
    same_currency = (not query.get("currency")) or (job.get("currency") or "USD").upper() == query["currency"]
    if query["min_salary"] and not same_currency:
        why.append(f"salary in {job.get('currency', 'another currency')}, not compared")
    elif query["min_salary"] and job.get("salary_max", 0) >= query["min_salary"]:
        score += 20
        why.append("salary fits")
    elif job.get("salary_max"):
        score += 8
    elif query["min_salary"]:
        score -= 5
        why.append("salary not listed")
    geo_aliases = {
        "asia": ["asia", "india", "singapore", "indonesia", "philippines", "vietnam", "thailand", "malaysia", "japan", "apac", "worldwide", "anywhere"],
        "europe": ["europe", "emea", "united kingdom", "germany", "france", "netherlands", "spain", "portugal", "poland", "worldwide", "anywhere"],
        "americas": ["americas", "united states", "canada", "latin", "mexico", "brazil", "worldwide", "anywhere"],
        "latin america": ["latin", "mexico", "brazil", "argentina", "colombia", "chile", "peru", "worldwide", "anywhere"],
        "africa": ["africa", "nigeria", "kenya", "south africa", "egypt", "morocco", "ghana", "worldwide", "anywhere"],
        "middle east": ["middle east", "uae", "united arab emirates", "saudi", "qatar", "israel", "turkey", "worldwide", "anywhere"],
        "oceania": ["oceania", "australia", "new zealand", "worldwide", "anywhere"],
        "usa": ["united states", "usa", "worldwide", "anywhere"],
        "canada": ["canada", "worldwide", "anywhere"],
        "india": ["india", "worldwide", "anywhere"],
        "germany": ["germany", "europe", "emea", "worldwide", "anywhere"],
        "united kingdom": ["united kingdom", "uk", "europe", "emea", "worldwide", "anywhere"],
        "worldwide": ["worldwide", "anywhere"],
    }
    if query["geo"]:
        aliases = geo_aliases.get(query["geo"].lower(), [query["geo"].lower()])
        if any(a in job.get("geo", "").lower() for a in aliases):
            score += 15
            why.append(job.get("geo", "remote"))
        else:
            score -= 10
    if job.get("url"):
        score += 5
    return score, why


def rank_jobs(jobs: list[dict], query: dict, limit: int = 5) -> list[dict]:
    seen: set[str] = set()
    ranked = []
    for job in jobs:
        if not job.get("title") or not job.get("url"):
            continue
        dedupe = (job["title"].lower(), job.get("company", "").lower())
        if dedupe in seen:
            continue
        seen.add(dedupe)
        same_currency = (not query.get("currency")) or (job.get("currency") or "USD").upper() == query["currency"]
        if same_currency and query["min_salary"] and job.get("salary_max") and job["salary_max"] < query["min_salary"]:
            continue
        score, why = score_job(job, query)
        ranked.append({**job, "score": score, "why": why})
    ranked.sort(key=lambda j: (j["score"], j.get("salary_max", 0)), reverse=True)
    return ranked[:limit]


def salary_text(job: dict) -> str:
    lo, hi = job.get("salary_min", 0), job.get("salary_max", 0)
    cur = job.get("currency", "USD")
    if lo and hi:
        return f"{cur} {lo:,}-{hi:,}/yr"
    if hi:
        return f"up to {cur} {hi:,}/yr"
    return "salary not listed"


def pitch_for(job: dict, skills: list[str]) -> str:
    skill_text = ", ".join(skills) if skills else "the skills this role asks for"
    return (
        f"Hi {job.get('company', 'team')}, I am applying for the {job.get('title', 'role')} role. "
        f"My strongest match is {skill_text}, and I ship production work end to end: "
        f"scoping, building, testing, and iterating from user feedback. "
        f"For this role I would start by mapping your current workflow in week one, "
        f"then deliver one visible win before expanding scope. "
        f"Happy to share work samples and references on request. "
        f"Apply link I used: {job.get('url', '')} (via {job.get('source', '')})."
    )


_conversations: dict[str, dict] = {}
_conversation_global: dict = {}
_CONVERSATION_GLOBAL_KEY = "hired:conversation:global"


def _conversation_key(sender: str) -> str:
    digest = hashlib.sha256(str(sender).encode("utf-8")).hexdigest()[:24]
    return f"hired:conversation:{digest}"


def _save_conversation(storage, sender: str, state: dict) -> None:
    state = {**state, "at": time.time()}
    _conversations[sender] = state
    _conversation_global.clear()
    _conversation_global.update(state)
    if storage is None:
        return
    payload = json.dumps(state)
    for key in (_conversation_key(sender), _CONVERSATION_GLOBAL_KEY):
        try:
            storage.set(key, payload)
        except Exception:
            pass


def _load_conversation(storage, sender: str) -> dict:
    state = _conversations.get(sender) or {}
    if state and time.time() - float(state.get("at", 0)) < CACHE_TTL_SECONDS:
        return dict(state)
    # ASI:One can present a different sender on the next turn. A very
    # recent global step is the least bad bridge, capped at 10 minutes
    # so another user is not held in an old flow.
    if _conversation_global.get("step") and time.time() - float(_conversation_global.get("at", 0)) < 600:
        return dict(_conversation_global)
    if storage is not None:
        for key in (_conversation_key(sender), _CONVERSATION_GLOBAL_KEY):
            try:
                raw = storage.get(key)
                data = json.loads(raw) if isinstance(raw, str) else raw
            except Exception:
                continue
            limit = 600 if key == _CONVERSATION_GLOBAL_KEY else CACHE_TTL_SECONDS
            if isinstance(data, dict) and data.get("step") and time.time() - float(data.get("at", 0)) < limit:
                _conversations[sender] = data
                _conversation_global.clear()
                _conversation_global.update(data)
                return dict(data)
    return {}


def _clear_conversation(storage, sender: str) -> None:
    _conversations.pop(sender, None)
    _conversation_global.clear()
    if storage is None:
        return
    for key in (_conversation_key(sender), _CONVERSATION_GLOBAL_KEY):
        try:
            storage.set(key, json.dumps({"step": "", "at": 0}))
        except Exception:
            pass


def _assistant_reply(body: str, started: float) -> dict:
    return {"text": body, "model": "hired-agent-v1-assistant",
            "latency_ms": int((time.perf_counter() - started) * 1000)}


def _greeting_text() -> str:
    return (
        "### Hello, I am HiredAgent\n\n"
        "Are you looking for a remote job today? Tell me your skills or the kind of work you want, "
        "and I will search live listings and rank the best matches for you.\n\n"
        "Not sure where to start? Reply `recommend` and I will suggest categories. "
        "Salary floor and region are optional filters, leave them out for anywhere at any salary.\n\n"
        "You can also send one complete line, for example `Find remote python jobs over $80k` or "
        "`Find remote design jobs over EUR 60k, Europe friendly`. Send `demo` for a labelled sample run."
    )


def _recommendation_text() -> str:
    return (
        "### Let us find your direction\n\n"
        "Popular remote categories I can search for you:\n"
        "- Software and data: `python`, `react`, `data`, `devops`\n"
        "- Design and product: `design`, `figma`, `product`\n"
        "- Marketing and writing: `marketing`, `copywriting`, `writing`\n"
        "- Operations and support: `operations`, `support`, `recruiting`\n"
        "- Finance and business: `accounting`, `finance`, `sales`\n"
        "- People focused work: `healthcare`, `nursing`, `teaching`\n\n"
        "Reply with a category, a skill, or a short line about your experience. "
        "For example: `I have customer support experience` or `Find remote accounting roles`."
    )


def _is_skip(low: str) -> bool:
    return bool(re.search(r"\b(skip|any|anywhere|any salary|no preference|no floor|none|open|worldwide|global)\b", low)) or low in {"no", "nope", "does not matter", "doesn't matter"}


def _parse_salary_answer(text: str) -> dict:
    query = parse_query(text)
    if query["min_salary"]:
        return query
    return parse_query("over " + text)


def _state_query(state: dict) -> dict:
    return {
        "skills": list(state.get("skills", [])),
        "min_salary": int(state.get("min_salary", 0) or 0),
        "currency": state.get("currency", ""),
        "geo": state.get("geo", ""),
        "raw": state.get("raw", ""),
        "notes": list(state.get("notes", [])),
    }


def _ask_salary(state: dict, started: float) -> dict:
    skills = ", ".join(state.get("skills", [])) or "that work"
    return _assistant_reply(
        f"### Great, I will look for {skills}\n\n"
        "Do you have a minimum yearly salary in mind? This filter is optional. "
        "Reply with a salary floor like `$80k` or `EUR 60k`, or reply `skip` for any salary.",
        started,
    )


def _ask_region(state: dict, started: float) -> dict:
    salary = state.get("min_salary", 0)
    salary_text = f"{state.get('currency', 'USD')} {salary:,}" if salary else "any salary"
    return _assistant_reply(
        f"### Salary noted: {salary_text}\n\n"
        "Any region preference? This filter is optional too. Reply with a region like `Europe`, "
        "`Latin America`, `Asia`, or `USA`, or reply `skip` for anywhere. "
        "Then I will search live listings and show your top 5 matches.",
        started,
    )


def run_hired_task(text: str, sender: str = "local-tester", storage=None) -> dict:
    started = time.perf_counter()
    text = strip_leading_mention(text or "")
    low = text.lower().strip()
    pitch_match = re.search(r"pitch(?:\s+for)?\s*#?(\d+)", low)
    if pitch_match:
        jobs = _last_results.get(sender) or []
        if not jobs and time.time() - _last_global["at"] < 600:
            jobs = _last_global["jobs"]
        if not jobs:
            # Fresh hosted instance, memory is empty, read Agent Storage.
            jobs = _load_shortlist(storage, sender)
            if jobs:
                _last_results[sender] = jobs
                _last_global.update(at=time.time(), jobs=jobs)
        idx = int(pitch_match.group(1)) - 1
        if not jobs:
            body = ("### Pitch draft\n\nSearch first, then reply `pitch for #1`. "
                    "Example: `Find remote design jobs over EUR 60k, Europe friendly`.")
            return {"text": body, "model": "hired-agent-v1", "latency_ms": int((time.perf_counter() - started) * 1000)}
        if not (0 <= idx < len(jobs)):
            body = (f"### Pitch draft\n\nYour shortlist has {len(jobs)} entries, so #{idx + 1} does not exist. "
                    f"Reply `pitch for #1` to `pitch for #{len(jobs)}`, or search again.")
            return {"text": body, "model": "hired-agent-v1", "latency_ms": int((time.perf_counter() - started) * 1000)}
        job = jobs[idx]
        body = (
            f"### Pitch draft for #{idx + 1}: {job['title']} at {job['company']}\n\n"
            f"{pitch_for(job, job.get('_skills', []))}\n\n"
            f"Edit the middle sentence with one concrete result of yours before sending. "
            f"Reply `pitch for #N` for another shortlist entry, or send new skills to search again."
        )
        return {"text": body, "model": "hired-agent-v1", "latency_ms": int((time.perf_counter() - started) * 1000)}

    if low in {"demo", "sample", "try demo", "show demo"} or "demo" in low and "job" not in low:
        query = {"skills": [], "min_salary": 0, "currency": "", "geo": "", "raw": text, "notes": []}
        ranked = rank_jobs(SAMPLE_JOBS, query)
        for job in ranked:
            job["_skills"] = query["skills"]
        _clear_conversation(storage, sender)
        _last_results[sender] = ranked
        _last_global.update(at=time.time(), jobs=ranked)
        _save_shortlist(storage, sender, ranked)
        return {"text": _format(ranked, query, ["sample data"], demo=True),
                "model": "hired-agent-v1-demo", "latency_ms": int((time.perf_counter() - started) * 1000)}

    state = _load_conversation(storage, sender)
    query = None
    direct_query = parse_query(text)
    greeting = low in {"", "hello", "hi", "hey", "start", "help", "hello there", "hi there"} or bool(
        re.fullmatch(r"(hello|hi|hey)( there)?[.! ]*", low))
    recommend = bool(re.search(
        r"\b(recommend|recommendation|suggest|unsure|not sure|help me choose|i do not know|i don't know|dont know|don't know)\b", low))
    explicit_direct = bool(re.search(r"\b(find|search|show|look for|get me)\b", low))
    short_skill_answer = bool(direct_query["skills"] and not explicit_direct and len(low.split()) <= 4
                              and not direct_query["min_salary"] and not direct_query["geo"])
    direct = bool(direct_query["skills"] and not short_skill_answer and (
        explicit_direct
        or re.search(r"\b(remote|jobs?|roles?|hiring)\b", low)
        or (direct_query["min_salary"] and direct_query["geo"])))
    if state.get("step") in {"skill", "salary", "region"} and not explicit_direct:
        direct = False
    if low in {"cancel", "restart", "start over", "reset"}:
        _clear_conversation(storage, sender)
        _save_conversation(storage, sender, {"step": "skill"})
        return _assistant_reply(_greeting_text(), started)
    if greeting and not direct_query["skills"]:
        _save_conversation(storage, sender, {"step": "skill"})
        return _assistant_reply(_greeting_text(), started)
    if recommend:
        _save_conversation(storage, sender, {"step": "skill"})
        return _assistant_reply(_recommendation_text(), started)
    if _is_skip(low) and state.get("step") not in {"salary", "region"}:
        _save_conversation(storage, sender, {"step": "skill"})
        return _assistant_reply(
            "### No problem, filters are optional\n\n"
            "Tell me a skill or field first, for example `python`, `design`, or `accounting`. "
            "Then you can skip salary and region and I will search anywhere at any salary. "
            "Reply `recommend` if you want category ideas.",
            started)
    if direct:
        query = direct_query
        _clear_conversation(storage, sender)
    elif state.get("step") == "skill":
        skills = list(direct_query["skills"])
        if not skills and low not in {"yes", "yeah", "yep", "ok", "okay", "sure"}:
            cleaned = re.sub(
                r"^(i am|i'm|i have|my skills are|my skill is|experience in|experienced in)\s+", "", low)
            cleaned = re.sub(r"\b(experience|experienced|skills?|background)\b", "", cleaned)
            cleaned = re.sub(r"[^a-z0-9+#. -]", " ", cleaned)
            cleaned = " ".join(cleaned.split())
            if cleaned and len(cleaned.split()) <= 5:
                skills = [cleaned]
        if not skills:
            return _assistant_reply(
                "### What kind of remote work fits you?\n\n"
                "Tell me a skill or field, for example `python`, `design`, `accounting`, or `customer support`. "
                "If you are unsure, reply `recommend` and I will suggest categories.",
                started)
        state = {"step": "salary", "skills": skills,
                 "min_salary": direct_query["min_salary"], "currency": direct_query["currency"],
                 "geo": direct_query["geo"], "raw": text, "notes": direct_query["notes"]}
        if state["min_salary"] and state["geo"]:
            query = _state_query(state)
            _clear_conversation(storage, sender)
        elif state["min_salary"]:
            state["step"] = "region"
            _save_conversation(storage, sender, state)
            return _ask_region(state, started)
        else:
            _save_conversation(storage, sender, state)
            return _ask_salary(state, started)
    elif state.get("step") == "salary":
        parsed = _parse_salary_answer(text)
        geo_query = parse_query(text)
        if geo_query["geo"] and geo_query["geo"] != "Worldwide":
            state["geo"] = geo_query["geo"]
        if _is_skip(low):
            state["min_salary"] = 0
            state["currency"] = ""
        elif parsed["min_salary"]:
            state["min_salary"] = parsed["min_salary"]
            state["currency"] = parsed["currency"]
            state["notes"] = list(state.get("notes", [])) + parsed["notes"]
        else:
            return _assistant_reply(
                "### Salary floor, optional\n\n"
                "Reply with a yearly floor like `$80k` or `EUR 60k`, or reply `skip` for any salary.",
                started)
        if state.get("geo"):
            query = _state_query(state)
            _clear_conversation(storage, sender)
        else:
            state["step"] = "region"
            _save_conversation(storage, sender, state)
            return _ask_region(state, started)
    elif state.get("step") == "region":
        if _is_skip(low):
            state["geo"] = ""
        else:
            parsed = parse_query(text)
            if parsed["geo"] and parsed["geo"] != "Worldwide":
                state["geo"] = parsed["geo"]
            else:
                cleaned = " ".join(re.sub(r"[^a-zA-Z -]", " ", text).split())
                state["geo"] = cleaned.title() if cleaned and len(cleaned.split()) <= 4 else ""
        query = _state_query(state)
        _clear_conversation(storage, sender)
    elif direct_query["skills"]:
        state = {"step": "salary", "skills": direct_query["skills"],
                 "min_salary": direct_query["min_salary"], "currency": direct_query["currency"],
                 "geo": direct_query["geo"], "raw": text, "notes": direct_query["notes"]}
        if state["min_salary"]:
            state["step"] = "region"
            _save_conversation(storage, sender, state)
            return _ask_region(state, started)
        _save_conversation(storage, sender, state)
        return _ask_salary(state, started)
    else:
        _save_conversation(storage, sender, {"step": "skill"})
        return _assistant_reply(_greeting_text(), started)

    jobs, sources = fetch_jobs(query)
    demo = False
    if not jobs:
        jobs, sources, demo = SAMPLE_JOBS, ["sample data, live sources unreachable"], True
    ranked = rank_jobs(jobs, query)
    if len(ranked) < 5:
        # Never return a one item shortlist when the sources gave more.
        # Fill with the next best listings and say so plainly.
        wider = rank_jobs(jobs, {**query, "min_salary": 0}, limit=10)
        have = {(j["title"].lower(), j.get("company", "").lower()) for j in ranked}
        added = [j for j in wider
                 if (j["title"].lower(), j.get("company", "").lower()) not in have]
        if added and query["min_salary"]:
            query["notes"].append(
                f"Few listings reached your {query.get('currency', '')} {query['min_salary']:,} floor, "
                "so closest matches below it are included and their salaries stay visible.")
        ranked = (ranked + added)[:5]
    if not ranked:
        body = ("### No matches yet\n\nNo listing matched that combination. "
                "Try fewer skills, a lower salary floor, or a wider region.")
        return {"text": body, "model": "hired-agent-v1", "latency_ms": int((time.perf_counter() - started) * 1000)}
    if query["min_salary"] and any(not j.get("salary_max") for j in ranked):
        query["notes"].append(
            "Listings without a listed salary stay in the shortlist, "
            "so their salary floor is unverified, not confirmed.")
    for job in ranked:
        job["_skills"] = query["skills"]
    _last_results[sender] = ranked
    _last_global.update(at=time.time(), jobs=ranked)
    _save_shortlist(storage, sender, ranked)
    return {"text": _format(ranked, query, sources, demo=demo),
            "model": "hired-agent-v1", "latency_ms": int((time.perf_counter() - started) * 1000)}


def geo_text(job: dict) -> str:
    geo = job.get("geo", "Remote")
    parts = [x.strip() for x in geo.split(",") if x.strip()]
    if len(parts) > 3:
        return f"{parts[0]}, {parts[1]} +{len(parts) - 2} more regions"
    return geo


def _format(ranked: list[dict], query: dict, sources: list[str], demo: bool = False) -> str:
    skills = ", ".join(query["skills"]) or "remote roles"
    kind = "sample matches" if demo else "live matches"
    lines = [f"### Top {len(ranked)} {kind} for {skills}", ""]
    if demo:
        lines.append("SAMPLE ONLY. Live Jobicy and Himalayas sources were unreachable after retries, so these labelled sample cards are not real listings. Send the same search again to retry live.")
        lines.append("")
    for note in query.get("notes", []):
        lines.append(note)
    if query.get("notes"):
        lines.append("")
    for i, job in enumerate(ranked, start=1):
        why = ", ".join(w if len(w) < 40 else geo_text(job) for w in job.get("why", [])) or "remote role"
        lines.append(
            f"**#{i} {job['title']}** at {job.get('company', '')} "
            f"({geo_text(job)}, {salary_text(job)}, match {job.get('score', 0)})\n"
            f"Why: {why}. Apply: {job['url']} via {job.get('source', '')}"
        )
    lines.append("")
    lines.append(
        f"Sources: {', '.join(sources)}. Reply `pitch for #1` and I draft your application pitch, "
        f"or refine with a salary floor or region."
    )
    return "\n".join(lines)


# Hosted Agentverse chat protocol. Everything above is the job search core,
# everything below is the chat shell that hosted mode runs.
import asyncio
import hashlib
import hmac
import os
from datetime import datetime, timezone
from uuid import uuid4

from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    StartSessionContent,
    TextContent,
    chat_protocol_spec,
)

agent = Agent(name="HiredAgent")
chat_proto = Protocol(spec=chat_protocol_spec)


class _DictStorage:
    """Sync view over hosted Agent Storage.

    Hosted ctx.storage get and set are async in current Agentverse.
    Calling them from the worker thread without awaiting silently
    loses conversation state, so the handler preloads keys, passes
    this dict view to the sync core, then flushes writes with await.
    """

    def __init__(self, data: dict):
        self.data = dict(data)
        self.dirty: dict = {}

    def get(self, key):
        return self.data.get(key)

    def set(self, key, value):
        self.data[key] = value
        self.dirty[key] = value


async def _storage_get(storage, key):
    value = storage.get(key)
    if asyncio.iscoroutine(value):
        value = await value
    return value


async def _storage_set(storage, key, value):
    result = storage.set(key, value)
    if asyncio.iscoroutine(result):
        await result


async def _preload_storage(storage, sender: str) -> _DictStorage:
    keys = [
        _conversation_key(sender), _CONVERSATION_GLOBAL_KEY,
        _storage_sender_key(sender), _STORAGE_GLOBAL_KEY,
    ]
    data = {}
    for key in keys:
        try:
            value = await _storage_get(storage, key)
        except Exception:
            value = None
        if value is not None:
            data[key] = value
    return _DictStorage(data)


def _track_shipmas_user(sender: str) -> None:
    """Optional telemetry, env keys only, never blocks or breaks a reply."""
    project_id = os.getenv("MS_PROJECT_ID", "").strip()
    ingest_key = os.getenv("MS_INGEST_KEY", "").strip()
    if not (project_id and ingest_key and sender):
        return

    def ping() -> None:
        digest = hmac.new(
            ingest_key.encode("utf-8"),
            f"{project_id}:fetch:{sender}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        payload = json.dumps({
            "project_id": project_id,
            "channel": "fetch",
            "hashed_person_id": f"u_{digest[:24]}",
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://app.merryshipmas.com/api/v1/public/users",
            data=payload,
            headers={"Content-Type": "application/json", "X-MS-Ingest-Key": ingest_key},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=3).close()
        except Exception:
            pass

    try:
        asyncio.get_running_loop().run_in_executor(None, ping)
    except RuntimeError:
        pass


def _extract_text(msg: ChatMessage) -> str:
    parts = []
    for item in msg.content:
        if isinstance(item, (StartSessionContent, EndSessionContent)):
            continue
        text = getattr(item, "text", None)
        if getattr(item, "type", "") == "text" and isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n".join(parts).strip()


@chat_proto.on_message(ChatMessage)
async def on_chat_message(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(
        sender,
        ChatAcknowledgement(
            timestamp=datetime.now(timezone.utc),
            acknowledged_msg_id=msg.msg_id,
        ),
    )
    user_text = _extract_text(msg)
    if not user_text:
        return
    _track_shipmas_user(sender)
    started = time.perf_counter()
    try:
        storage_view = await _preload_storage(ctx.storage, sender)
        result = await asyncio.wait_for(
            asyncio.to_thread(run_hired_task, user_text, sender, storage_view),
            timeout=25,
        )
        for key, value in storage_view.dirty.items():
            try:
                await _storage_set(ctx.storage, key, value)
            except Exception:
                pass
        body = str(result.get("text", "")).strip()
        latency_ms = int(result.get("latency_ms", 0))
    except asyncio.TimeoutError:
        body = (
            "### HiredAgent\n\nThe live job sources took too long, so I stopped "
            "instead of hanging. Send `demo` for a labelled sample run, or retry "
            "with one skill and a region."
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
    except Exception as exc:
        body = (
            "### HiredAgent\n\nCould not complete that request right now "
            f"({type(exc).__name__}). Try again in a few seconds, or send `demo`."
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
    reply = (
        f"{body}\n\nReply `pitch for #1` to draft your application pitch, "
        f"or refine with skills, a salary floor, or a region.\n\n"
        f"`status: completed | latency: {latency_ms} ms`"
    )
    await ctx.send(
        sender,
        ChatMessage(
            timestamp=datetime.now(timezone.utc),
            msg_id=uuid4(),
            content=[TextContent(type="text", text=reply)],
        ),
    )


@chat_proto.on_message(ChatAcknowledgement)
async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    ctx.logger.debug("Ack for %s", msg.acknowledged_msg_id)


agent.include(chat_proto, publish_manifest=True)

if __name__ == "__main__":
    agent.run()
