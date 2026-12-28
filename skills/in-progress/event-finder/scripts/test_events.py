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

    def test_a_link_must_be_a_web_address(self):
        self.event["link"] = "javascript:alert(1)"
        self.assertIn("link must be a web address", self.errors())

    def test_old_checks_passed_deadlines_and_clashes_need_a_look(self):
        other = copy.deepcopy(self.event)
        other.update(id="other", lead="Kim")
        self.data["events"].append(other)
        self.event["checked"] = "2030-11-01"
        self.event["deadline"]["date"] = "2031-01-01"
        text = self.warnings()
        self.assertIn("founders-night: last checked 2030-11-01, 62 days ago", text)
        self.assertIn("deadline 2031-01-01 has passed", text)
        self.assertIn("2 Go events on one day: founders-night, other (Kim)", text)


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
        maybe.update(id="fair", name="Trade fair", short="An endless label", verdict="maybe", lead="Kim",
                     dates=["2031-05-06", "2031-05-07"], span=True, weekday="Tue")
        self.data["events"][0]["lead"] = "Ada"
        self.data["events"].append(maybe)
        code, _ = run_main("build", "--no-pdf", self.write(), str(self.dir))
        self.assertEqual(code, 0)
        code, out = run_main("page", str(self.dir / "events.html"))
        self.assertIn("1280 px: 2 cards, 4 marked days, filters {'All 2': 2, 'Go 1': 1, 'Maybe 1': 1, "
                      "'Everyone 2': 2, 'Ada 1': 1, 'Kim 1': 1}", out)
        self.assertEqual(code, 1)
        faults = {line for line in out.splitlines() if line.startswith("FAULT")}
        self.assertEqual(len(faults), 1)
        self.assertIn("'An endless label' is cut off", faults.pop())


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
        self.assertIn("Doors open at seven.", out)
        self.assertNotIn("Menu words", out)

    def test_one_event_written_twice_counts_once(self):
        blocks = [json.dumps({"@type": "Event", "name": "Night", "startDate": "2031-02-05T19:00:00.000+01:00"}),
                  json.dumps({"event": {"name": "Night", "start_at": "2031-02-05T18:00:00.000Z"}, "guest_count": 9})]
        found = events.events_in(blocks)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["guests"], 9)

    def test_find_prints_only_the_text_around_a_match(self):
        out = self.read("<p>" + "word " * 200 + "Tickets cost 12 euros. " + "word " * 200 + "</p>", find="tickets")
        self.assertIn("Tickets cost 12 euros.", out)
        self.assertLess(len(out), 600)
        self.assertIn("found: nothing", self.read("<p>word</p>", find="tickets"))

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
        self.assertIn("added: New fair", result["added"][0])
        self.assertIn("gone: Old fair", result["gone"][0])


if __name__ == "__main__":
    unittest.main()
