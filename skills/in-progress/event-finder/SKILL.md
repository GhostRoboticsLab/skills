---
name: event-finder
description: Find the events worth going to around a city for a stated purpose, and build a calendar page, PDF and .ics file from them. Use when the user wants meetups, conferences, fairs or founder events for a place, or when an event calendar this skill built is due for an update.
---

# Event finder

A city has hundreds of events and a person has time for a few a month. This skill reads the organisers' own pages, keeps the events that serve one stated purpose, and says for each one who to meet, what speaks against it and what to do. The result is a data file, `events.json`, and a page, a PDF and a calendar file built from it. The data file is what lasts: the next run updates it instead of starting again.

The failure to prevent is a confident wrong entry. A date from last year's page or a price from a listing site costs somebody a day.

The tool is [scripts/events.py](scripts/events.py): Python 3.9 or later, nothing to install (on Windows, `pip install tzdata`). Chrome is needed for the PDF and the page test. [RECORD.md](RECORD.md) describes the data file.

## Project notes

Facts about the user live in `docs/agents/event-finder.md` in their project. Read it first. If it is missing, ask for these in one message, each with your recommendation, and write the file:

- **Purpose**: what an event must lead to (customers, a job, users, partners), and the kinds of people who bring it. List each kind separately, because each is found in different places.
- **Who goes**, where each person lives, and how far they travel on a weekday evening.
- **Budget** for tickets, and what to leave out.
- **Folder** for each calendar: one per city and year, such as `events/<city>-<year>/`.
- **Sources**: empty on the first run. Step 1 fills it.

## Steps

For an update, copy the current `events.json` to a scratch folder first. Then do every step, starting from the sources in the notes and the records in the file.

### 1. Find the calendars

Look for the pages that list events, before looking for events. Check each kind, for the city and for its neighbours within reach:

- the regional and state startup calendars, and the city's business office
- the chamber of commerce
- universities and their founder centres
- digital, innovation and coworking centres
- Meetup, Luma and Eventbrite
- the trade fair grounds, and the main fair of each target group's field, even in another city
- open source, developer and professional groups

Search once for each kind of person in the notes. A search for startup events does not find the robotics people.

Done when: the notes list at least one source for every kind above, or say "none found", and every listing was read to its last page.

### 2. Read each organiser's page

```sh
python3 scripts/events.py read <url> <url> ...
python3 scripts/events.py read --find 'price|ticket|deadline|register' <url> ...
```

`read` prints the event data a page carries and its text. Many pages at once is fine. For each candidate, find the date, times, address, price, sign-up deadline, and whether talks can still be proposed.

- The organiser's page decides. When only a listing gives a fact, say so in the record.
- Check that the year is the one you want. The data inside a page is often still last year's while its text is new.
- A price has terms: until when it holds, for whom, with or without tax, and any offer running this week.
- `BLOCKED` means the site wants a person. Leave it closed to the tool: use another source, name that source in the record, and give the user the link.
- An event that was held last year and has no new date goes in `undated`, with the last date.

Done when: every candidate is a record with a `source` you read and today's `checked` date, an entry in `undated`, or an entry in `skip` with the reason.

### 3. Judge

Give each record a verdict: `go`, `talk` (worth it only on stage) or `maybe`. Write `target`, `pro`, `con` and `action` for this user's purpose. The `con` is the honest reason to stay home, and the `action` starts with a verb and fits in one evening's work.

An `action` that reaches people who do not know the user goes through a door they opened: a call for talks, the sign-up page, a fair's appointment tool, or a talk in the room. Advertising by email to strangers needs their consent first in some countries, Germany among them, also between companies.

When several people go, set `lead` on every record, so each person can filter for their own list. Two people in one room is a cost: put them together only where that pays.

Done when: every `go` names somebody to meet and one thing to do, no person has two `go` events at the same time in any of their calendars, and nobody has more `go` events in a month than the notes allow.

### 4. Build and test

```sh
python3 scripts/events.py check <folder>/events.json
python3 scripts/events.py build <folder>/events.json <folder>
python3 scripts/events.py page <folder>/events.html
python3 scripts/events.py links <folder>/events.json
```

Then look at the page and the PDF yourself.

Done when: `check` prints no error and you settled every `look` line, `page` prints no `FAULT`, `links` prints 0 broken, and you have seen the page and the PDF.

### 5. Report

For an update, run `python3 scripts/events.py diff <old.json> <folder>/events.json` and report from it. An event that is gone from the web gets a sentence: cancelled, moved, or only no longer listed.

Tell the user, in this order: the deadlines in the next two weeks, the events to go to first, what changed, and what you could not read yourself. Signing up, paying and writing to organisers stay with the user.

Done when: every deadline in the next two weeks and every link to open by hand is in the message.

### 6. Leave the next run better off

In the notes, add each source that gave a record and mark each that gave none. Write down what this run got wrong first and what set it right.

Done when: somebody with only the notes and `events.json` could run the update.
