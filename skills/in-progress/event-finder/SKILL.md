---
name: event-finder
description: Find the events worth going to around a city for a stated purpose, and build a calendar page, PDF and .ics file from them. Use when the user wants meetups, conferences, fairs or founder events for a place, or when an event calendar this skill built is due for an update.
---

# Event finder

A city has hundreds of events and a person has time for a few a month. This skill reads the organisers' own pages, keeps the events that serve one stated purpose, and says for each one who to meet, what speaks against it and what to do. The result is a data file, `events.json`, and a page, a PDF and a calendar file built from it. The data file is what lasts: the next run updates it instead of starting again.

The failure to prevent is a confident wrong entry. A date from last year's page or a price from a listing site costs somebody a day.

The tool is [scripts/events.py](scripts/events.py), written `events.py` below. Run it as `python3 <this skill's folder>/scripts/events.py <command>`. It needs Python 3.9 or later and nothing to install (on Windows, `pip install tzdata`). Chrome is needed for the PDF and the page test. [RECORD.md](RECORD.md) describes the data file.

## Project notes

Facts about the user live in `docs/agents/event-finder.md` in their project. Read it first. If the file or one of these facts is missing, ask for what is missing in one message, each with your recommendation, and write it down:

- **Purpose**: what an event must lead to (customers, a job, users, partners), and the kinds of people who bring it. List each kind separately, because each is found in different places.
- **Who goes**, where each person lives, and how far they travel on a weekday evening.
- **Monthly limit**: how many `go` events one person can do. Four if nobody says otherwise.
- **Budget** for tickets, and what to leave out.
- **Next run**: how often the calendar gets an update. Every six weeks if nobody says otherwise.
- **Folder** for each calendar: one per city and year, such as `events/<city>-<year>/`.
- **Sources**: empty on the first run. Step 6 fills it.

## Steps

For an update, copy the current `events.json` to a scratch folder first. Then do every step, starting from the sources in the notes and the records in the file.

### 1. Find the calendars

Look for the pages that list events, before looking for events. Check each kind, for the city and for its neighbours within reach:

- the regional and state startup calendars, and the city's business office
- the chamber of commerce
- universities and their founder centres
- digital, innovation and coworking centres
- the trade fair grounds, and the main fair of each target group's field, even in another city
- open source, developer and professional groups
- search sites: Meetup, Luma and Eventbrite

Search once for each kind of person in the notes. A search for startup events does not find the robotics people.

Read an organiser's calendar to its last page: `events.py read --links --find 'page|seite' <url>` shows whether there is one more. A search site has no last page: read its first page of results for each city and each kind of person.

Done when: the notes list at least one source for every kind above, or say "none found", and each was read that far.

### 2. Read each organiser's page

```sh
events.py read <url> <url> ...
events.py read --find 'price|ticket|deadline|register' <url> ...
events.py read --links --find 'ticket|visitor|terms' <url> ...
```

`read` prints the event data a page carries, its text, and `look:` lines for what is easy to miss. Many pages at once is fine. For each candidate, find the date, times, address, price, sign-up deadline, and whether talks can still be proposed. Open the ticket or visitor page and the terms too: the home page rarely holds the price, the free code or the refund rule.

- The organiser's page decides. When only a listing gives a fact, say so in the record.
- When two pages of one organiser disagree, the page where people sign up goes in the field and the other value goes in `note`.
- Check that the year is the one you want. The data inside a page is often still last year's while its text is new.
- A price has terms: until when it holds, for whom, with or without tax, and any offer running this week. Ticket pages often print every sale phase, the expired one first. Take the phase open today and the buyer group this user is in.
- `BLOCKED` means the site wants a person. Leave it closed to the tool: use another source, name that source in the record, and give the user the link.
- An event that was held last year and has no new date goes in `undated`, with the last date.

For an update, read the source of every coming event again, whatever its `checked` date, and look at every entry in `undated` for a new date:

- A fact that is no longer on the page stays only with "seen on <date>, not found again on <date>" in `note`.
- When a page cannot be opened, the old `checked` date stays.
- An event that moved, was cancelled or got a date keeps its `id`. RECORD.md says where it goes.

Done when: every candidate is a record with a `source` you read and the date you read it, an entry in `undated`, or an entry in `skip` with the reason.

### 3. Judge

Give each record a verdict: `go`, `talk` (worth it only on stage) or `maybe`. Write `target`, `pro`, `con` and `action` for this user's purpose. The `con` is the honest reason to stay home, and the `action` starts with a verb and fits in one evening's work.

An `action` must be open to this user. Read who may do it: some calls for talks, prices and evenings are for members, students or founders only.

An `action` that reaches people who do not know the user goes through a door they opened: a call for talks, the sign-up page, a fair's appointment tool, or a talk in the room. Advertising by email to strangers needs their consent first in some countries, Germany among them, also between companies.

When several people go, set `lead` on every record, so each person can filter for their own list. Two people in one room is a cost: put them together only where that pays.

Other people will read the calendar. A private reason to go belongs in your message to the user, not in the file.

For an update, change a verdict only for a reason you can name, and name it in the report.

Done when: every `go` names somebody to meet and one thing to do, no person has two `go` events at the same time in any of their calendars, and nobody has more `go` events in a month than the notes allow.

### 4. Compare, build and test

First hold each new or changed record against its page once more: name, date, weekday, times, address, price, numbers. This is where your own slips show.

```sh
events.py check <folder>/events.json <other folder>/events.json
events.py build <folder>/events.json <folder>
events.py page <folder>/events.html --shots <scratch folder>
events.py links <folder>/events.json
```

Give `check` every calendar these people use, so it finds clashes between them. Then open the two pictures `page` saved, and `events.pdf`, with your file viewer.

Done when: every new or changed record matched its page, `check` prints no error and every `look` line is settled as RECORD.md describes, `page` prints no `FAULT`, `links` prints 0 broken, and you have seen both pictures and the PDF.

### 5. Report

For an update, run `events.py diff <old.json> <folder>/events.json` and report from it. An event that left the list gets a sentence: cancelled, moved, or only no longer listed. A calendar app keeps entries it once imported, so tell people which ones to delete.

Tell the user, in this order: every deadline before the next run, and at least those of the next two weeks; the events to go to first; what changed; what you could not read yourself. Signing up, paying and writing to organisers stay with the user.

Done when: each of those deadlines and every link to open by hand is in the message.

### 6. Leave the next run better off

In the notes, add each source that gave a record, as the full address that worked, and mark each that gave none. "Luma, by location" cannot be repeated; the address can. Write down what this run got wrong first and what set it right.

Done when: somebody with only the notes and `events.json` could run the update.
