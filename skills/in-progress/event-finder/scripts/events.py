#!/usr/bin/env python3
"""Read event pages, and check, build and compare an events.json calendar.

    events.py read <url-or-file> ...        what a page says about its event, or its links
    events.py check <events.json> ...       every rule in RECORD.md, plus clashes, also between files
    events.py links <events.json>           open every link, list the ones that fail
    events.py build <events.json> <outdir>  events.html, events.ics and, with Chrome, events.pdf
    events.py page <events.html>            open the built page and test it (needs Chrome)
    events.py diff <old.json> <new.json>    added, changed, moved, gone

Python 3.9+, standard library only (on Windows also the tzdata package). RECORD.md describes the data file.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HERE = Path(__file__).resolve().parent
VERDICTS = {"go": "Go", "talk": "Only to speak", "maybe": "Maybe"}
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
PARTS = ("events", "undated", "skip")
FILE_KEYS = ("title", "year", "timezone", "checked", "events")
EVENT_KEYS = ("id", "name", "city", "verdict", "dates", "place", "price", "expect",
              "target", "pro", "con", "action", "source", "checked")
ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
STALE_DAYS = 45
AGENT = "Mozilla/5.0 (compatible; event-finder)"
MAX_BYTES = 8_000_000

Json = Dict[str, Any]


# Data


def load(path: str) -> Json:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise SystemExit(f"{path}: needs an object with an \"events\" list")
    return data


def day(value: Any) -> Optional[dt.date]:
    """The date in a YYYY-MM-DD string, or None."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def slug(text: str) -> str:
    plain = text.lower()
    for old, new in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        plain = plain.replace(old, new)
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "events"


# check


def check(data: Json, today: dt.date) -> Tuple[List[str], List[str]]:
    """(errors, warnings). Errors make the calendar wrong; warnings need a look."""
    errors: List[str] = []
    warnings: List[str] = []
    for key in FILE_KEYS:
        if data.get(key) in (None, ""):
            errors.append(f"file: \"{key}\" is missing")
    try:
        ZoneInfo(str(data.get("timezone")))
    except (ZoneInfoNotFoundError, ValueError):
        errors.append(f"file: unknown timezone {data.get('timezone')!r} (on Windows: pip install tzdata)")
    if day(data.get("checked")) is None:
        errors.append("file: \"checked\" must be YYYY-MM-DD")
    year = data.get("year")
    seen: Dict[str, int] = {}
    for number, event in enumerate(data["events"], 1):
        name = str(event.get("id") or f"event {number}")
        for key in EVENT_KEYS:
            if event.get(key) in (None, "", []):
                errors.append(f"{name}: \"{key}\" is missing")
        if not ID_RE.match(name):
            errors.append(f"{name}: id must be kebab-case")
        if name in seen:
            errors.append(f"{name}: id is used twice (events {seen[name]} and {number})")
        seen[name] = number
        if event.get("verdict") not in VERDICTS:
            errors.append(f"{name}: verdict must be one of {', '.join(VERDICTS)}")
        errors += check_dates(name, event, year)
        errors += check_times(name, event)
        for key in ("source", "link"):
            if event.get(key) and not str(event[key]).startswith(("https://", "http://")):
                errors.append(f"{name}: {key} must be a web address")
        checked = day(event.get("checked"))
        if checked is None:
            errors.append(f"{name}: \"checked\" must be YYYY-MM-DD")
        elif checked > today:
            errors.append(f"{name}: checked {checked} is in the future")
        dates = [d for d in map(day, event.get("dates") or []) if d]
        if checked and dates and max(dates) >= today and (today - checked).days > STALE_DAYS:
            warnings.append(f"{name}: last checked {checked}, {(today - checked).days} days ago")
        if not all(isinstance(who, str) and who for who in leads(event)):
            errors.append(f"{name}: lead must be a name or a list of names")
        settled = event.get("clash_ok") or []
        if not isinstance(settled, list) or not all(isinstance(key, str) for key in settled):
            errors.append(f"{name}: clash_ok must be a list of ids")
    for part in ("undated", "skip"):
        for entry in data.get(part) or []:
            if not entry.get("name"):
                errors.append(f"{part}: an entry has no name")
            key = entry.get("id")
            if key and key in seen:
                errors.append(f"{key}: id is used twice, once in {part}")
            seen[key] = 0
    for owner in data["events"] + (data.get("undated") or []):
        errors += check_deadline(owner, warnings, today)
    return errors, warnings


def leads(event: Json) -> List[Any]:
    """Who goes: lead holds one name or a list of names."""
    lead = event.get("lead")
    if lead in (None, ""):
        return []
    return lead if isinstance(lead, list) else [lead]


def clashes(records: List[Json], today: dt.date) -> List[str]:
    """Pairs of Go events that one person cannot both go to. An event without a lead is for everyone."""
    going = [e for e in records if e.get("verdict") == "go"]
    out: List[str] = []
    for number, one in enumerate(going):
        for other in going[number + 1:]:
            if other["id"] in (one.get("clash_ok") or []) or one["id"] in (other.get("clash_ok") or []):
                continue
            mine, theirs = leads(one), leads(other)
            if mine and theirs and not set(mine) & set(theirs):
                continue
            (start, end), (other_start, other_end) = hours(one), hours(other)
            shared = sorted(d for d in set(all_days(one)) & set(all_days(other)) if d >= today)
            if shared and start < other_end and other_start < end:
                who = [name for name in mine or theirs if name in (theirs or mine)]
                out.append(f"{shared[0]}: {one['id']} and {other['id']} are both Go at the same time"
                           + (f" for {' and '.join(who)}" if who else ""))
    return sorted(out)


def hours(event: Json) -> Tuple[str, str]:
    """When an event can take up a person's day. What is not published counts as the whole of it."""
    if event.get("span"):
        return "00:00", "24:00"
    return event.get("start") or "00:00", event.get("end") or "24:00"


def check_dates(name: str, event: Json, year: Any) -> List[str]:
    out: List[str] = []
    raw = event.get("dates") or []
    dates = [day(d) for d in raw]
    for text, value in zip(raw, dates):
        if value is None:
            out.append(f"{name}: {text!r} is not a date (YYYY-MM-DD)")
        elif value.year != year:
            out.append(f"{name}: {text} is outside {year}")
    good = [d for d in dates if d]
    if good != sorted(set(good)):
        out.append(f"{name}: dates must be in order, each once")
    if event.get("span") and len(good) > 1:
        want = [good[0] + dt.timedelta(n) for n in range(len(good))]
        if good != want:
            out.append(f"{name}: a span lists every day from first to last")
    if good and event.get("weekday"):
        real = WEEKDAYS[good[0].weekday()]
        if event["weekday"] != real:
            out.append(f"{name}: the page says {event['weekday']}, but {good[0]} is a {real}")
    return out


def check_times(name: str, event: Json) -> List[str]:
    start, end = event.get("start"), event.get("end")
    out = [f"{name}: {key} must be HH:MM" for key, value in (("start", start), ("end", end))
           if value and not TIME_RE.match(str(value))]
    if end and not start:
        out.append(f"{name}: has an end but no start")
    if start and end and not out and end <= start:
        out.append(f"{name}: ends at {end}, before it starts at {start}")
    return out


def check_deadline(owner: Json, warnings: List[str], today: dt.date) -> List[str]:
    deadline = owner.get("deadline")
    if not deadline:
        return []
    name = owner.get("id") or owner.get("name")
    value = day(deadline.get("date")) if isinstance(deadline, dict) else None
    if value is None or not deadline.get("text"):
        return [f"{name}: deadline needs a date (YYYY-MM-DD) and a text"]
    if not ID_RE.match(str(owner.get("id") or "")):
        return [f"{name}: an entry with a deadline needs a kebab-case id"]
    if value < today:
        warnings.append(f"{name}: deadline {value} has passed ({deadline['text']})")
    return []


def all_days(event: Json) -> List[dt.date]:
    return [d for d in map(day, event.get("dates") or []) if d]


# build: calendar file


def ics_text(value: str) -> str:
    return (value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
            .replace("\r\n", "\\n").replace("\n", "\\n"))


def ics_fold(line: str) -> bytes:
    """One content line in pieces of at most 75 bytes, never cutting a character."""
    rest = line.encode("utf-8")
    out = []
    limit = 75
    while len(rest) > limit:
        cut = limit
        while rest[cut] & 0xC0 == 0x80:
            cut -= 1
        out.append(rest[:cut])
        rest = b" " + rest[cut:]
    return b"\r\n".join(out + [rest])


def ics(data: Json) -> bytes:
    zone = ZoneInfo(data["timezone"])
    domain = data.get("uid_domain") or slug(data["title"]) + ".invalid"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//event-finder//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:" + ics_text(data["title"])]

    def moment(date: str, time: str) -> str:
        local = dt.datetime.fromisoformat(f"{date}T{time}").replace(tzinfo=zone)
        return local.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def whole(date: str, plus: int = 0) -> str:
        return (dt.date.fromisoformat(date) + dt.timedelta(plus)).strftime("%Y%m%d")

    def add(uid: str, checked: str, begin: str, end: Optional[str], title: str, place: str,
            text: str, link: str) -> None:
        # The stamp and the sequence come from the day the record was checked. The same data
        # builds the same file, and a calendar app sees a later check as the newer version.
        sequence = (dt.date.fromisoformat(checked) - dt.date(2020, 1, 1)).days
        lines.extend(["BEGIN:VEVENT", f"UID:{uid}@{domain}", f"DTSTAMP:{whole(checked)}T120000Z",
                      f"SEQUENCE:{sequence}", begin, *([end] if end else []), "SUMMARY:" + ics_text(title)])
        if place:
            lines.append("LOCATION:" + ics_text(place))
        lines.append("DESCRIPTION:" + ics_text(text))
        if link:
            lines.append("URL:" + link)
        lines.append("END:VEVENT")

    for event in data["events"]:
        dates = event["dates"]
        one_entry = event.get("span") or len(dates) == 1
        facts = [VERDICTS[event["verdict"]],
                 "Price: " + ". ".join(filter(None, [event["price"], event.get("price_note")])),
                 "Meet: " + event["target"], "Do: " + event["action"], event.get("note") or "",
                 "End time not published" if event.get("start") and not event.get("end") else "",
                 event.get("link") or event["source"], "Checked: " + event["checked"]]
        for date in dates[:1] if one_entry else dates:
            if event.get("start") and not event.get("span"):
                # Without a published end the entry has none: calendars show it as a moment.
                begin = "DTSTART:" + moment(date, event["start"])
                finish = "DTEND:" + moment(date, event["end"]) if event.get("end") else None
            else:
                last = dates[-1] if event.get("span") else date
                begin = "DTSTART;VALUE=DATE:" + whole(date)
                finish = "DTEND;VALUE=DATE:" + whole(last, 1)
            add(event["id"] if one_entry else f"{event['id']}-{date}", event["checked"], begin,
                finish, f"[{VERDICTS[event['verdict']]}] {event['name']}",
                ", ".join(filter(None, [event["place"], event.get("address")])),
                "\n".join(filter(None, facts)), event.get("link") or event["source"])
    for owner in data["events"] + (data.get("undated") or []):
        deadline = owner.get("deadline")
        if deadline:
            add(f"{owner['id']}-deadline", owner.get("checked") or data["checked"],
                "DTSTART;VALUE=DATE:" + whole(deadline["date"]),
                "DTEND;VALUE=DATE:" + whole(deadline["date"], 1),
                f"Deadline: {owner['name']}", "", deadline["text"],
                owner.get("link") or owner.get("source") or "")
    lines.append("END:VCALENDAR")
    return b"\r\n".join(map(ics_fold, lines)) + b"\r\n"


# build: page


def page(data: Json) -> str:
    template = (HERE / "page.html").read_text(encoding="utf-8")
    shown = dict(data, events=sorted(data["events"], key=lambda e: (e["dates"][0], e.get("start") or "")),
                 verdicts=VERDICTS)
    # "<" is escaped so no text in the data can close the script tag it sits in.
    packed = json.dumps(shown, ensure_ascii=False).replace("<", "\\u003c")
    return (template.replace("{{title}}", html.escape(data["title"]))
            .replace("{{lang}}", html.escape(data.get("language") or "en"))
            .replace("/*DATA*/null", packed))


def chrome() -> Optional[str]:
    named = os.environ.get("CHROME")
    if named:
        return named
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    for path in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                 "/Applications/Chromium.app/Contents/MacOS/Chromium",
                 "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "C:/Program Files/Google/Chrome/Application/chrome.exe"):
        if os.path.exists(path):
            return path
    return None


def run_chrome(binary: str, *flags: str) -> str:
    profile = tempfile.mkdtemp()
    try:
        done = subprocess.run(
            [binary, "--headless=new", "--disable-gpu", "--no-first-run",
             f"--user-data-dir={profile}", "--virtual-time-budget=3000", *flags],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
    finally:
        # Chrome can still be writing its profile as it exits, so a leftover file is not an error.
        shutil.rmtree(profile, ignore_errors=True)
    return done.stdout.decode("utf-8", "replace")


def build(data: Json, outdir: str, want_pdf: bool) -> List[str]:
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    page_file, ics_file, pdf_file = out / "events.html", out / "events.ics", out / "events.pdf"
    page_file.write_text(page(data), encoding="utf-8")
    ics_file.write_bytes(ics(data))
    made = [str(page_file), str(ics_file)]
    if want_pdf:
        why = print_pdf(page_file, pdf_file)
        old = f". {pdf_file} is from an earlier build" if why and pdf_file.exists() else ""
        made.append(f"NO PDF: {why}{old}" if why else str(pdf_file))
    return made


def print_pdf(page_file: Path, pdf_file: Path) -> str:
    """Print the page to pdf_file. Returns why it could not, or an empty string.

    Chrome writes to a new name first, so a file left by an earlier build never passes for this one.
    """
    binary = chrome()
    if not binary:
        return "Chrome was not found (set CHROME to its path)"
    fresh = pdf_file.with_name(pdf_file.name + ".new")
    fresh.unlink(missing_ok=True)
    try:
        run_chrome(binary, "--no-pdf-header-footer", f"--print-to-pdf={fresh.resolve()}",
                   page_file.resolve().as_uri())
        if not fresh.exists() or not fresh.read_bytes().rstrip().endswith(b"%%EOF"):
            return "Chrome did not finish it"
        os.replace(fresh, pdf_file)
        return ""
    except (OSError, subprocess.TimeoutExpired) as error:
        return f"Chrome failed ({type(error).__name__})"
    finally:
        fresh.unlink(missing_ok=True)


# page: test the built file in a real browser

PROBE = """<script>addEventListener("load",()=>{const all=s=>[...document.querySelectorAll(s)];
const reset=()=>all(".keys [data-all]").forEach(b=>b.click());
const shown=()=>all(".ev:not([hidden])").length,out={cards:all(".ev").length,days:all(".plan a").length,filters:{}};
for(const b of all(".keys button")){reset();b.click();out.filters[b.textContent.trim()]=shown()}
reset();
out.clipped=all(".plan a span").filter(s=>s.offsetParent&&s.getBoundingClientRect().right>s.parentNode.getBoundingClientRect().right+1).map(s=>s.textContent);
out.dead=all(".plan a").filter(a=>!document.getElementById(a.hash.slice(1))).length;
out.overflow=document.documentElement.scrollWidth-innerWidth;
document.body.textContent="PROBE"+JSON.stringify(out)+"PROBE"})</script></body>"""


def probe(path: str) -> Dict[str, Json]:
    binary = chrome()
    if not binary:
        raise SystemExit("Chrome was not found (set CHROME to its path)")
    text = Path(path).read_text(encoding="utf-8")
    results: Dict[str, Json] = {}
    with tempfile.TemporaryDirectory() as folder:
        test = Path(folder) / "probe.html"
        test.write_text(text.replace("</body>", PROBE), encoding="utf-8")

        def at(width: int) -> Tuple[str, Json]:
            dom = run_chrome(binary, f"--window-size={width},1000", "--dump-dom", test.as_uri())
            match = re.search(r"PROBE(\{.*\})PROBE", dom, re.S)
            if not match:
                raise SystemExit(f"the page did not run at {width} px")
            return f"{width} px", json.loads(html.unescape(match.group(1)))

        # Chrome will not open a window narrower than about 500 px.
        with ThreadPoolExecutor(3) as pool:
            results.update(pool.map(at, (1280, 800, 500)))
    return results


def shots(path: str, folder: str) -> List[str]:
    """Pictures of the top of the page, wide and narrow, for whoever cannot open a browser."""
    binary = chrome()
    if not binary:
        raise SystemExit("Chrome was not found (set CHROME to its path)")
    Path(folder).mkdir(parents=True, exist_ok=True)

    def at(width: int) -> str:
        picture = Path(folder).resolve() / f"page-{width}.png"
        picture.unlink(missing_ok=True)
        run_chrome(binary, "--hide-scrollbars", f"--window-size={width},3000", f"--screenshot={picture}",
                   Path(path).resolve().as_uri())
        return str(picture) if picture.exists() else f"NO PICTURE at {width} px"

    with ThreadPoolExecutor(2) as pool:
        return list(pool.map(at, (1280, 500)))


def page_faults(results: Dict[str, Json], expected: int) -> List[str]:
    faults = []
    for width, got in results.items():
        if got["cards"] != expected:
            faults.append(f"{width}: {got['cards']} cards, the data has {expected}")
        if got["overflow"] > 0:
            faults.append(f"{width}: the page is {got['overflow']} px too wide")
        if got["dead"]:
            faults.append(f"{width}: {got['dead']} days link to no card")
        for name in got["clipped"]:
            faults.append(f"{width}: the label {name!r} is cut off, shorten its \"short\"")
        for name, count in got["filters"].items():
            if name.split()[-1] != str(count):
                faults.append(f"{width}: the filter {name!r} shows {count} cards")
    return faults


# links and read


def fetch(url: str, limit: int = MAX_BYTES) -> Tuple[int, str, str]:
    """(status, final address, text). Status 0 means no answer."""
    request = urllib.request.Request(ascii_url(url), headers={"User-Agent": AGENT, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:
            charset = answer.headers.get_content_charset() or "utf-8"
            return answer.status, answer.geturl(), answer.read(limit).decode(charset, "replace")
    except urllib.error.HTTPError as error:
        return error.code, url, ""
    except (OSError, ValueError) as error:
        return 0, url, str(error)


def ascii_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname.encode("idna").decode() if parts.hostname else ""
    host += f":{parts.port}" if parts.port else ""
    return urllib.parse.urlunsplit((parts.scheme, host, urllib.parse.quote(parts.path, safe="/%:@+,;=~!$&'()*"),
                                    urllib.parse.quote(parts.query, safe="=&%/:?+,;@~!$'()*"), parts.fragment))


def blocked(status: int, text: str) -> bool:
    """A page that answers with a check for people. Leave it: a person opens it by hand."""
    if status in (401, 403, 429):
        return True
    head = text[:20000].lower()
    signs = ("making sure you're not a bot", "making sure you&#39;re not a bot", "checking your request",
             "verifying your browser", "just a moment...", "attention required! | cloudflare")
    return any(sign in head for sign in signs)


def links(data: Json) -> List[Tuple[str, str]]:
    """(verdict, address) for each distinct link: ok, by hand, or broken."""
    found: List[str] = []
    for owner in data["events"] + (data.get("undated") or []):
        found += [str(owner[key]) for key in ("source", "link") if owner.get(key)]
    unique = sorted(set(found))

    def one(url: str) -> Tuple[str, str]:
        status, _, text = fetch(url, 40000)
        if blocked(status, text):
            return "by hand", url
        return ("ok" if 200 <= status < 300 else f"broken ({status or 'no answer'})"), url

    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(one, unique))


class Page(HTMLParser):
    """The visible text of a page, its title, and its JSON blocks."""

    SKIP = {"script", "style", "svg", "noscript", "template"}
    MENU = {"nav", "footer"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.words: List[str] = []
        self.body: List[str] = []
        self.data: List[str] = []
        self.title = ""
        self.links: List[List[str]] = []
        self._link: Optional[List[str]] = None
        self._stack: List[str] = []
        self._menus = 0
        self._json = False

    def text(self) -> str:
        """The words outside menus, or all of them when a page is nearly all menu."""
        body = " ".join(" ".join(self.body).split())
        return body if len(body) >= 200 else " ".join(" ".join(self.words).split())

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        if tag in self.MENU:
            self._menus += 1
        if tag == "a" and dict(attrs).get("href"):
            self._link = [str(dict(attrs)["href"]), str(dict(attrs).get("aria-label") or "")]
            self.links.append(self._link)
        if tag in self.SKIP or tag == "title":
            self._stack.append(tag)
            kind = dict(attrs)
            self._json = tag == "script" and ("json" in (kind.get("type") or ""))
            if self._json:
                self.data.append("")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.MENU:
            self._menus = max(0, self._menus - 1)
        if tag == "a":
            self._link = None
        if self._stack and self._stack[-1] == tag:
            self._stack.pop()
            self._json = False

    def handle_data(self, text: str) -> None:
        if self._json:
            self.data[-1] += text
        elif self._stack and self._stack[-1] == "title":
            self.title += text
        elif not self._stack and text.strip():
            self.words.append(text.strip())
            if self._link:
                self._link[1] = f"{self._link[1]} {text.strip()}".strip()
            if not self._menus:
                self.body.append(text.strip())


def walk(node: Any) -> Iterable[Json]:
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            yield item
            stack.extend(reversed(list(item.values())))
        elif isinstance(item, list):
            stack.extend(reversed(item))


def events_in(blocks: List[str]) -> List[Json]:
    """Events in a page's JSON: schema.org ones, and the shapes Luma and Meetup use."""
    found: Dict[Tuple[str, str], Json] = {}
    for block in blocks:
        try:
            tree = json.loads(block)
        except ValueError:
            continue
        for item in walk(tree):
            kind = item.get("@type")
            kinds = kind if isinstance(kind, list) else [kind]
            event: Json = {}
            if any(str(k).endswith("Event") for k in kinds) and item.get("startDate"):
                offers = item.get("offers") or []
                offers = offers if isinstance(offers, list) else [offers]
                event = {"name": item.get("name"), "status": plain(item.get("eventStatus")),
                         "start": item["startDate"], "end": item.get("endDate"),
                         "place": place_text(item.get("location")), "url": item.get("url"),
                         "price": [offer_text(o) for o in offers if isinstance(o, dict)]}
            elif isinstance(item.get("event"), dict) and item["event"].get("start_at"):
                inner = item["event"]
                spot = inner.get("geo_address_info") or {}
                event = {"name": inner.get("name"), "start": inner["start_at"], "end": inner.get("end_at"),
                         "timezone": inner.get("timezone"),
                         "place": spot.get("full_address") or spot.get("address"), "url": inner.get("url"),
                         "price": item.get("ticket_info"), "guests": item.get("guest_count")}
            elif item.get("dateTime") and item.get("title"):
                event = {"name": item["title"], "start": item["dateTime"], "end": item.get("endTime"),
                         "url": item.get("eventUrl")}
            if event:
                known = found.setdefault((str(event["name"]), instant(event["start"])), {})
                for name, value in event.items():
                    if value not in (None, "", []):
                        known.setdefault(name, value)
    for event in found.values():
        for name in ("start", "end"):
            if event.get(name):
                event[name] = clock(str(event[name]), event.get("timezone"))
    return list(found.values())


def plain(value: Any) -> str:
    """The last word of a schema.org address. The two that say all is normal say nothing."""
    word = str(value or "").rstrip("/").split("/")[-1]
    return "" if word in ("EventScheduled", "InStock") else word


def offer_text(offer: Json) -> str:
    """One price with its terms named, such as "5 EUR, sale ends 2031-02-01, SoldOut"."""
    low, high = offer.get("price", offer.get("lowPrice")), offer.get("highPrice")
    price = f"{low} to {high}" if high not in (None, low) else low
    parts = [" ".join(str(p) for p in (offer.get("name"), price, offer.get("priceCurrency")) if p not in (None, ""))]
    for words, keys in (("sale starts", ("availabilityStarts", "validFrom")),
                        ("sale ends", ("availabilityEnds", "validThrough", "priceValidUntil"))):
        when = next((offer[key] for key in keys if offer.get(key)), None)
        if when:
            parts.append(f"{words} {when}")
    return ", ".join(filter(None, parts + [plain(offer.get("availability"))]))


def clock(value: str, zone: Optional[str]) -> str:
    """A UTC time as local time when the page names its zone, and marked as UTC when it does not."""
    try:
        when = dt.datetime.fromisoformat(re.sub(r"\.\d+", "", value).replace("Z", "+00:00"))
    except ValueError:
        return value
    if when.tzinfo is None or when.utcoffset():
        return value
    try:
        return when.astimezone(ZoneInfo(zone)).isoformat() if zone else f"{value} (UTC, not local time)"
    except (ZoneInfoNotFoundError, ValueError):
        return f"{value} (UTC, not local time)"


def instant(value: Any) -> str:
    """One spelling for the same moment, so a page that gives it twice counts once."""
    try:
        when = dt.datetime.fromisoformat(re.sub(r"\.\d+", "", str(value)).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    return when.astimezone(dt.timezone.utc).isoformat() if when.tzinfo else when.isoformat()


def place_text(value: Any) -> str:
    if isinstance(value, list):
        return "; ".join(filter(None, map(place_text, value)))
    if not isinstance(value, dict):
        return str(value or "")
    address = value.get("address")
    if isinstance(address, dict):
        address = ", ".join(str(address[k]) for k in ("streetAddress", "postalCode", "addressLocality")
                            if address.get(k))
    return ", ".join(filter(None, [value.get("name"), address or value.get("url")]))


def around(text: str, pattern: str, width: int = 260, most: int = 8) -> List[str]:
    """The parts of a text around each match, without overlaps, as lines to print."""
    out: List[str] = []
    last = -width
    for match in re.finditer(pattern, text, re.I):
        if match.start() - last >= width:
            last = match.start()
            out.append(f"found: {text[max(0, last - 100):last + width]}")
    if len(out) > most:
        return out[:most] + [f"found: {len(out) - most} more, use a narrower --find"]
    return out or [f"found: nothing for {pattern!r}"]


OFF = re.compile(r"\b(cancell?ed|postponed|sold out|abgesagt|verschoben|ausgebucht|ausverkauft)\b", re.I)


def notices(parser: Page, raw: str) -> List[str]:
    """What a reader of the output could miss about the page itself."""
    text = parser.text()
    if len(text) < 80 and "<script" in raw.lower():
        return ["look: almost no text. The page is probably built by JavaScript: open it in a browser, "
                "or use another source"]
    word = OFF.search(f"{parser.title} {text[:300]}")
    return [f"look: the page says {word.group(0)!r} near its top"] if word else []


def page_links(found: List[List[str]], base: str) -> List[str]:
    """Each web address a page links to, once, with its text. Menus count: "next page" is often in one."""
    out: Dict[str, str] = {}
    for href, text in found:
        address = urllib.parse.urldefrag(urllib.parse.urljoin(base, href.strip())).url
        if address.startswith(("https://", "http://")) and not out.get(address):
            out[address] = " ".join(text.split())
    return [f"{text[:100] or '(no text)'} -> {address}" for address, text in out.items()]


def read(target: str, chars: int, find: Optional[str] = None, links_only: bool = False) -> str:
    if re.match(r"https?://", target):
        status, final, text = fetch(target)
        if blocked(status, text):
            return f"## {target}\nBLOCKED: the site checks for people. Open it by hand, or find another source.\n"
        if not 200 <= status < 300:
            return f"## {target}\nFAILED: {status or text}\n"
    else:
        final, text = target, Path(target).read_text(encoding="utf-8", errors="replace")
    parser = Page()
    parser.feed(text)
    lines = [f"## {final}", f"title: {' '.join(parser.title.split())}"]
    lines += ["event: " + json.dumps(event, ensure_ascii=False) for event in events_in(parser.data)]
    lines += notices(parser, text)
    found = page_links(parser.links, final)
    if links_only:
        lines += [f"link: {link}" for link in found if not find or re.search(find, link, re.I)] or ["link: none"]
    elif find:
        lines += around(parser.text(), find)
    else:
        whole = parser.text()
        lines.append("text: " + whole[:chars])
        if len(whole) > chars:
            lines.append(f"cut: {chars} of {len(whole)} characters shown, more with --chars or --find")
        lines.append(f"links: {len(found)}, listed with --links")
    return "\n".join(lines) + "\n"


# diff


def entries(data: Json) -> Dict[str, Tuple[str, Json]]:
    """Every entry of the file with the part it is in, by id. The name stands in where there is no id."""
    return {entry.get("id") or entry["name"]: (part, entry)
            for part in PARTS for entry in data.get(part) or []}


def diff(old: Json, new: Json) -> Dict[str, List[str]]:
    before, after = entries(old), entries(new)
    names = {entry["name"]: key for key, (_, entry) in before.items() if key not in after}
    out: Dict[str, List[str]] = {"added": [], "changed": [], "moved": [], "gone": []}
    found = set()
    for key, (part, entry) in after.items():
        known = key if key in before else names.get(entry["name"])
        if known is None:
            out["added"].append(f"{label(part, key)}: {gist(entry)}")
            continue
        found.add(known)
        was_part, was = before[known]
        if was_part != part:
            out["moved"].append(f"{key}: {was_part} -> {part}: {gist(entry)}")
            continue
        for field in sorted(set(entry) | set(was)):
            if field != "checked" and was.get(field) != entry.get(field):
                out["changed"].append(f"{label(part, key)}: {field}: {brief(was.get(field))}"
                                      f" -> {brief(entry.get(field))}")
    out["gone"] = [f"{label(part, key)}: {gist(entry)}" for key, (part, entry) in before.items() if key not in found]
    return out


def label(part: str, key: str) -> str:
    return key if part == "events" else f"{part}: {key}"


def gist(entry: Json) -> str:
    if entry.get("dates"):
        return f"{entry['name']}, {entry['dates'][0]}, {entry['city']}, {entry['price']} [{entry['verdict']}]"
    return brief(entry.get("text") or entry["name"])


def brief(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 90 else text[:87] + "..."


# Command line


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("read")
    one.add_argument("targets", nargs="+")
    one.add_argument("--chars", type=int, default=1500, help="how much page text to print")
    one.add_argument("--find", metavar="REGEX", help="print only the text around each match")
    one.add_argument("--links", action="store_true", help="print the page's links; --find then picks among them")
    sub.add_parser("check").add_argument("data", nargs="+")
    sub.add_parser("links").add_argument("data")
    one = sub.add_parser("build")
    one.add_argument("data")
    one.add_argument("outdir")
    one.add_argument("--no-pdf", action="store_true")
    one = sub.add_parser("page")
    one.add_argument("html")
    one.add_argument("--shots", metavar="FOLDER", help="also save pictures of the page there")
    one = sub.add_parser("diff")
    one.add_argument("old")
    one.add_argument("new")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.command == "read":
        with ThreadPoolExecutor(12) as pool:
            for text in pool.map(lambda target: read(target, args.chars, args.find, args.links), args.targets):
                print(text)
        return 0
    if args.command == "diff":
        for group, lines in diff(load(args.old), load(args.new)).items():
            print(f"{group} ({len(lines)})")
            for line in lines:
                print("  " + line)
        return 0
    if args.command == "page":
        results = probe(args.html)
        packed = re.search(r"const DATA=(\{.*\});?\n", Path(args.html).read_text(encoding="utf-8"))
        expected = len(json.loads(packed.group(1))["events"]) if packed else -1
        faults = page_faults(results, expected)
        for width, got in results.items():
            print(f"{width}: {got['cards']} cards, {got['days']} marked days, filters {got['filters']}")
        for fault in faults:
            print("FAULT " + fault)
        for picture in shots(args.html, args.shots) if args.shots else []:
            print(picture)
        return 1 if faults else 0

    if args.command == "check":
        return report([load(path) for path in args.data], args.data)

    data = load(args.data)
    if args.command == "links":
        rows = links(data)
        for state, url in rows:
            if state != "ok":
                print(f"{state}: {url}")
        broken = sum(state.startswith("broken") for state, _ in rows)
        print(f"{len(rows)} links, {broken} broken, {sum(s == 'by hand' for s, _ in rows)} to open by hand")
        return 1 if broken else 0

    if report([data], [args.data]):
        print("nothing was built")
        return 1
    for line in build(data, args.outdir, not args.no_pdf):
        print(line)
    return 0


def report(files: List[Json], names: List[str]) -> int:
    """Print what check found in each file, and the clashes in and between them."""
    today = dt.date.today()
    failed = looks = 0
    for name, data in zip(names, files):
        errors, warnings = check(data, today)
        where = f"{name}: " if len(files) > 1 else ""
        for line in errors:
            print(f"ERROR {where}{line}")
        for line in warnings:
            print(f"look  {where}{line}")
        failed += len(errors)
        looks += len(warnings)
    if failed:
        print(f"{failed} errors")
        return 1
    both = clashes([event for data in files for event in data["events"]], today)
    for line in both:
        print("look  " + line)
    print(f"{sum(len(data['events']) for data in files)} events, {looks + len(both)} to look at")
    return 0


if __name__ == "__main__":
    sys.exit(main())
