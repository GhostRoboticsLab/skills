"""Tests for events.py.

Run from the repository root:
    python3 -m unittest discover -s skills/in-progress/event-finder/scripts -v

Nothing here touches the network. The page test needs Chrome and is skipped without it.
"""

import contextlib
import copy
import datetime as dt
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import events  # noqa: E402

TODAY = dt.date(2031, 1, 2)


def example():
    """The example in RECORD.md, so the documentation is tested too."""
    text = (HERE.parent / "RECORD.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))


def run_main(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = events.main(list(argv))
    return code, out.getvalue()


class Check(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.event = self.data["events"][0]

    def errors(self):
        return "\n".join(events.check(self.data, TODAY)[0])

    def warnings(self):
        return "\n".join(events.check(self.data, TODAY)[1])

    def test_the_documented_example_is_clean(self):
        self.assertEqual(events.check(self.data, TODAY), ([], []))

    def test_every_needed_key_is_reported(self):
        for key in events.EVENT_KEYS:
            data = example()
            del data["events"][0][key]
            self.assertIn(f'"{key}" is missing', "\n".join(events.check(data, TODAY)[0]))

    def test_weekday_on_the_page_must_match_the_date(self):
        self.event["weekday"] = "Thu"
        self.assertIn("the page says Thu, but 2031-02-05 is a Wed", self.errors())

    def test_dates(self):
        for dates, message in ((["2030-02-06"], "outside 2031"), (["2031-02-30"], "is not a date"),
                               (["2031-03-05", "2031-02-05"], "in order")):
            self.event.update(dates=dates, weekday=None)
            self.assertIn(message, self.errors())

    def test_a_span_has_no_gaps(self):
        self.event["span"] = True
        self.assertIn("every day from first to last", self.errors())

    def test_times(self):
        self.event.update(start="19:00", end="18:00")
        self.assertIn("before it starts", self.errors())
        self.event.update(start="7pm", end=None)
        self.assertIn("start must be HH:MM", self.errors())

    def test_two_records_cannot_share_an_id(self):
        self.data["events"].append(copy.deepcopy(self.event))
        self.assertIn("used twice", self.errors())

    def test_an_id_belongs_to_one_part_of_the_file(self):
        self.data["skip"] = [{"id": "founders-night", "name": "Founders' Night", "text": "Cancelled."}]
        self.assertIn("used twice, once in skip", self.errors())

    def test_a_link_must_be_a_web_address(self):
        self.event["link"] = "javascript:alert(1)"
        self.assertIn("link must be a web address", self.errors())

    def test_a_lead_is_a_name_or_names(self):
        self.event["lead"] = ["Ada", "Kim"]
        self.assertEqual(self.errors(), "")
        self.event["lead"] = ["Ada", 3]
        self.assertIn("lead must be a name or a list of names", self.errors())

    def test_old_checks_and_passed_deadlines_need_a_look(self):
        self.event["checked"] = "2030-11-01"
        self.event["deadline"]["date"] = "2031-01-01"
        text = self.warnings()
        self.assertIn("founders-night: last checked 2030-11-01, 62 days ago", text)
        self.assertIn("deadline 2031-01-01 has passed", text)


class Clashes(unittest.TestCase):
    def clash(self, one, other):
        first, second = (dict(example()["events"][0], id=key, **more) for key, more in (("a", one), ("b", other)))
        return events.clashes([first, second], TODAY)

    def test_only_a_person_who_goes_to_both_has_a_clash(self):
        self.assertEqual(self.clash({"lead": "Ada"}, {"lead": "Kim"}), [])
        self.assertEqual(self.clash({"lead": "Ada"}, {"lead": ["Ada", "Kim"]}),
                         ["2031-02-05: a and b are both Go at the same time for Ada"])
        self.assertEqual(self.clash({"lead": "Ada"}, {}), ["2031-02-05: a and b are both Go at the same time for Ada"])
        self.assertEqual(self.clash({}, {}), ["2031-02-05: a and b are both Go at the same time"])

    def test_hours_that_do_not_meet_are_no_clash(self):
        self.assertEqual(self.clash({}, {"start": "09:00", "end": "13:00"}), [])
        self.assertEqual(len(self.clash({}, {"start": "09:00", "end": None})), 1)

    def test_a_settled_clash_stays_quiet(self):
        self.assertEqual(self.clash({"clash_ok": ["b"]}, {}), [])
        self.assertEqual(self.clash({}, {"clash_ok": ["a"]}), [])
        self.assertEqual(len(self.clash({"clash_ok": ["c"]}, {})), 1)

    def test_past_days_and_other_verdicts_do_not_count(self):
        self.assertEqual(self.clash({}, {"verdict": "maybe"}), [])
        self.assertEqual(self.clash({"dates": ["2031-01-01"]}, {"dates": ["2031-01-01"]}), [])


class Calendar(unittest.TestCase):
    def setUp(self):
        self.data = example()
        self.event = self.data["events"][0]

    def lines(self):
        return events.ics(self.data).decode("utf-8").replace("\r\n ", "").split("\r\n")

    def test_local_times_follow_the_clock_change(self):
        self.event.update(dates=["2031-03-05", "2031-04-02"], end="21:00")
        lines = self.lines()
        self.assertIn("DTSTART:20310305T180000Z", lines)
        self.assertIn("DTSTART:20310402T170000Z", lines)

    def test_an_end_nobody_published_is_not_invented(self):
        lines = self.lines()
        self.assertFalse(any(line.startswith("DTEND:") for line in lines))
        self.assertTrue(any("End time not published" in line for line in lines))
        self.event["end"] = "21:00"
        lines = self.lines()
        self.assertIn("DTEND:20310205T200000Z", lines)
        self.assertFalse(any("End time not published" in line for line in lines))

    def test_a_span_is_one_entry_that_ends_the_day_after(self):
        self.event.update(dates=["2031-02-05", "2031-02-06"], span=True)
        lines = self.lines()
        self.assertEqual(sum(line.startswith("UID:founders-night@") for line in lines), 1)
        self.assertIn("DTSTART;VALUE=DATE:20310205", lines)
        self.assertIn("DTEND;VALUE=DATE:20310207", lines)

    def test_separate_dates_and_deadlines_get_their_own_ids(self):
        ids = [line for line in self.lines() if line.startswith("UID:")]
        self.assertEqual(len(ids), 3)
        self.assertEqual(len(set(ids)), 3)

    def test_lines_are_short_enough_and_keep_their_characters(self):
        self.event["expect"] = self.event["action"] = "Grüße, 5 € für alle; " * 20
        raw = events.ics(self.data)
        self.assertLessEqual(max(map(len, raw.split(b"\r\n"))), 75)
        self.assertIn("Grüße\\, 5 € für alle\\; ", "\n".join(self.lines()))

    def test_the_same_data_builds_the_same_file_and_a_later_check_is_newer(self):
        first = events.ics(self.data)
        self.assertEqual(first, events.ics(self.data))
        self.event["checked"] = "2031-01-20"

        def sequence(raw):
            return int(re.search(rb"SEQUENCE:(\d+)", raw).group(1))
        self.assertGreater(sequence(events.ics(self.data)), sequence(first))


class Build(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.data = example()
        # main() asks the real clock, and a check in the future is an error.
        self.data["events"][0]["checked"] = "2020-01-01"

    def write(self, name="events.json"):
        path = self.dir / name
        path.write_text(json.dumps(self.data), encoding="utf-8")
        return str(path)

    def test_text_in_the_data_cannot_close_the_script(self):
        self.data["events"][0]["expect"] = "</script><script>alert(1)</script>"
        page = events.page(self.data)
        self.assertEqual(page.count("</script>"), 1)
        self.assertNotIn("{{", page)

    def test_check_finds_a_clash_between_two_files(self):
        self.data["events"][0]["dates"] = ["2099-02-04"]
        del self.data["events"][0]["weekday"], self.data["events"][0]["deadline"]
        self.data["year"] = 2099
        first = self.write("one.json")
        self.data["events"][0].update(id="other", checked=dt.date.today().isoformat())
        second = self.write("two.json")
        code, out = run_main("check", first, second)
        self.assertEqual(code, 0, out)
        self.assertIn("founders-night and other are both Go at the same time", out)
        self.assertIn("2 events", out)

    def test_nothing_is_built_from_data_with_errors(self):
        self.data["events"][0]["verdict"] = "yes"
        code, out = run_main("build", self.write(), str(self.dir / "out"))
        self.assertEqual(code, 1)
        self.assertIn("nothing was built", out)
        self.assertFalse((self.dir / "out").exists())

    def test_an_old_pdf_does_not_pass_for_a_new_one(self):
        old = self.dir / "events.pdf"

        def stops_early(*flags):
            target = next(f for f in flags if f.startswith("--print-to-pdf="))
            Path(target.split("=", 1)[1]).write_bytes(b"%PDF-1.4 half")
            return ""
        for chrome_run in (mock.Mock(return_value=""), mock.Mock(side_effect=stops_early),
                           mock.Mock(side_effect=events.subprocess.TimeoutExpired("chrome", 60))):
            old.write_bytes(b"old")
            with mock.patch.object(events, "chrome", return_value="chrome"), \
                    mock.patch.object(events, "run_chrome", chrome_run):
                made = events.build(self.data, str(self.dir), True)
            self.assertIn("NO PDF", made[-1])
            self.assertIn("from an earlier build", made[-1])
            self.assertEqual(old.read_bytes(), b"old")
            self.assertFalse((self.dir / "events.pdf.new").exists())

    @unittest.skipUnless(events.chrome(), "needs Chrome")
    def test_the_built_page_works_in_a_browser(self):
        maybe = copy.deepcopy(self.data["events"][0])
        maybe.update(id="fair", name="Trade fair", short="An endless label", verdict="maybe", lead=["Kim", "Ada"],
                     dates=["2031-05-06", "2031-05-07"], span=True, weekday="Tue")
        self.data["events"][0]["lead"] = "Ada"
        self.data["events"].append(maybe)
        code, _ = run_main("build", "--no-pdf", self.write(), str(self.dir))
        self.assertEqual(code, 0)
        code, out = run_main("page", str(self.dir / "events.html"))
        self.assertIn("1280 px: 2 cards, 4 marked days, filters {'All 2': 2, 'Go 1': 1, 'Maybe 1': 1, "
                      "'Everyone 2': 2, 'Ada 2': 2, 'Kim 1': 1}", out)
        self.assertEqual(code, 1)
        faults = {line for line in out.splitlines() if line.startswith("FAULT")}
        self.assertEqual(len(faults), 1)
        self.assertIn("'An endless label' is cut off", faults.pop())
        _, out = run_main("page", "--shots", str(self.dir / "shots"), str(self.dir / "events.html"))
        self.assertNotIn("NO PICTURE", out)
        self.assertEqual({p.name for p in (self.dir / "shots").iterdir()}, {"page-1280.png", "page-500.png"})


class Read(unittest.TestCase):
    def read(self, body, status=200, **options):
        with mock.patch.object(events, "fetch", return_value=(status, "https://example.org/e", body)):
            return events.read("https://example.org/e", 1500, **options)

    def test_event_data_and_text_without_the_menu(self):
        block = {"@type": "MusicEvent", "name": "Night", "startDate": "2031-02-05T19:00:00+01:00",
                 "location": {"name": "The Old Mill", "address": {"streetAddress": "Mill Lane 1"}},
                 "offers": {"price": "5", "priceCurrency": "EUR"}}
        out = self.read(f'<title>Night</title><nav>Menu words</nav><script type="application/ld+json">'
                        f'{json.dumps(block)}</script><p>{"Doors open at seven. " * 15}</p>')
        self.assertIn('"place": "The Old Mill, Mill Lane 1"', out)
        self.assertIn('"price": ["5 EUR"]', out)
        self.assertNotIn("look:", out)
        self.assertNotIn("cut:", out)
        self.assertIn("Doors open at seven.", out)
        self.assertNotIn("Menu words", out)

    def test_one_event_written_twice_counts_once(self):
        blocks = [json.dumps({"@type": "Event", "name": "Night", "startDate": "2031-02-05T19:00:00.000+01:00"}),
                  json.dumps({"event": {"name": "Night", "start_at": "2031-02-05T18:00:00.000Z"}, "guest_count": 9})]
        found = events.events_in(blocks)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["guests"], 9)

    def test_a_cancelled_event_and_the_terms_of_a_price_are_named(self):
        block = {"@type": "Event", "name": "Camp", "startDate": "2031-02-05",
                 "eventStatus": "https://schema.org/EventCancelled",
                 "offers": [{"lowPrice": 5, "highPrice": 9, "priceCurrency": "EUR",
                             "availabilityEnds": "2031-02-01", "availability": "http://schema.org/SoldOut"}]}
        out = self.read(f'<script type="application/ld+json">{json.dumps(block)}</script><p>Cancelled</p><p>Camp</p>'
                        f'<p>{"Bring a laptop. " * 20}</p>')
        self.assertIn('"status": "EventCancelled"', out)
        self.assertIn("5 to 9 EUR, sale ends 2031-02-01, SoldOut", out)
        self.assertIn("look: the page says 'Cancelled' near its top", out)

    def test_utc_becomes_local_time_or_is_marked(self):
        self.assertEqual(events.clock("2031-01-13T17:00:00.000Z", "Europe/Berlin"), "2031-01-13T18:00:00+01:00")
        self.assertEqual(events.clock("2031-01-13T17:00Z", None), "2031-01-13T17:00Z (UTC, not local time)")
        for local in ("2031-01-13T18:00:00+01:00", "2031-01-13T18:00", "2031-01-13"):
            self.assertEqual(events.clock(local, None), local)

    def test_an_empty_page_and_a_cut_text_say_so(self):
        self.assertIn("probably built by JavaScript", self.read("<div id=app></div><script src=a.js></script>"))
        self.assertIn("cut: 1500 of 2499 characters shown", self.read("<p>" + "word " * 500 + "</p>"))
        many = self.read("<p>" + ("ticket " + "word " * 60) * 12 + "</p>", find="ticket")
        self.assertIn("found: 4 more", many)

    def test_find_prints_only_the_text_around_a_match(self):
        out = self.read("<p>" + "word " * 200 + "Tickets cost 12 euros. " + "word " * 200 + "</p>", find="tickets")
        self.assertIn("Tickets cost 12 euros.", out)
        self.assertLess(len(out), 600)
        self.assertIn("found: nothing", self.read("<p>word</p>", find="tickets"))

    def test_links_come_with_their_text_and_full_address(self):
        body = ('<nav><a href="/list?page=2">Next page</a></nav><a href="#top">Top</a><a href="mailto:a@example.org">'
                'Mail</a><a href="night"><b>Sign</b> up</a><a href="/e/night"></a>')
        out = self.read(body, links_only=True)
        self.assertIn("link: Next page -> https://example.org/list?page=2", out)
        self.assertIn("link: Sign up -> https://example.org/night", out)
        self.assertIn("link: (no text) -> https://example.org/e/night", out)
        self.assertNotIn("mailto", out)
        only = self.read(body, links_only=True, find="page")
        self.assertIn("Next page", only)
        self.assertNotIn("Sign up", only)
        self.assertIn("links: 4, listed with --links", self.read(body))

    def test_a_page_that_asks_for_a_person_is_left_alone(self):
        self.assertIn("BLOCKED", self.read("", status=403))
        self.assertIn("BLOCKED", self.read("<title>Making sure you&#39;re not a bot!</title>"))
        self.assertIn("FAILED: 404", self.read("", status=404))

    def test_addresses_with_umlauts_are_encoded(self):
        self.assertEqual(events.ascii_url("https://bücher.example/größe?q=a b"),
                         "https://xn--bcher-kva.example/gr%C3%B6%C3%9Fe?q=a%20b")


class Links(unittest.TestCase):
    def test_broken_and_blocked_links_are_told_apart(self):
        data = example()
        data["events"][0]["link"] = "https://example.org/gone"
        data["undated"] = [{"name": "Later", "text": "", "link": "https://example.org/guarded"}]
        answers = {"https://example.org/founders-night": 200, "https://example.org/gone": 404,
                   "https://example.org/guarded": 403}
        with mock.patch.object(events, "fetch", side_effect=lambda url, *_: (answers[url], url, "")):
            self.assertEqual([state for state, _ in events.links(data)], ["ok", "broken (404)", "by hand"])


class Diff(unittest.TestCase):
    def test_added_changed_and_gone(self):
        old, new = example(), example()
        gone = copy.deepcopy(old["events"][0])
        gone.update(id="gone", name="Old fair")
        old["events"].append(gone)
        added = copy.deepcopy(new["events"][0])
        added.update(id="added", name="New fair")
        new["events"].append(added)
        new["events"][0].update(price="€5", checked="2031-01-20")
        result = events.diff(old, new)
        self.assertEqual(result["changed"], ["founders-night: price: Free -> €5"])
        self.assertEqual(result["moved"], [])
        self.assertIn("added: New fair", result["added"][0])
        self.assertIn("gone: Old fair", result["gone"][0])

    def test_events_without_a_date_and_ruled_out_ones_are_compared_too(self):
        old, new = example(), example()
        old["undated"] = [{"name": "Fair", "text": "Last held in May."}, {"name": "Forum", "text": "Soon."}]
        new["undated"] = [{"name": "Fair", "text": "Date comes in June."}]
        new["skip"] = [{"name": "Forum", "text": "Too expensive."}]
        self.assertEqual(events.diff(old, new), {
            "added": [],
            "changed": ["undated: Fair: text: Last held in May. -> Date comes in June."],
            "moved": ["Forum: undated -> skip: Too expensive."],
            "gone": []})

    def test_an_entry_that_gets_a_date_or_is_ruled_out_has_moved(self):
        old, new = example(), example()
        night = old["events"][0]
        old["undated"] = [{"id": "fair", "name": "Fair", "text": "Soon."}, {"name": "Forum", "text": "Soon."}]
        new["events"] = [dict(night, id="fair", name="Fair 2031"), dict(night, id="forum", name="Forum")]
        new["skip"] = [{"id": "founders-night", "name": "Founders' Night", "text": "Cancelled."}]
        result = events.diff(old, new)
        self.assertEqual((result["added"], result["gone"]), ([], []))
        self.assertEqual([line.split(": ")[:2] for line in result["moved"]],
                         [["fair", "undated -> events"], ["forum", "undated -> events"],
                          ["founders-night", "events -> skip"]])


if __name__ == "__main__":
    unittest.main()
