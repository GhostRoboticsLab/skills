# The data file

`events.json` holds one calendar: one city with its surroundings, one year. `events.py check` applies every rule here.

## The file

| Key | Needed | What it holds |
|---|---|---|
| `title` | yes | Heading of the page and name of the calendar |
| `year` | yes | A number. Every date must be in it |
| `timezone` | yes | Such as `Europe/Berlin` |
| `checked` | yes | The day of this run, `YYYY-MM-DD` |
| `events` | yes | The records below |
| `intro` | | One or two sentences: whose list it is and what for |
| `language` | | Language code of the text, `en` if left out |
| `sections` | | Bands under the planner: `[{"title", "items": [{"title", "text"}]}]` |
| `undated` | | Events without a new date: `[{"id", "name", "text", "link"}]`, plus `deadline` if one applies |
| `skip` | | Events you ruled out: `[{"id", "name", "text", "link"}]`, the reason in `text` |
| `footer` | | Paragraphs about costs and sources |
| `uid_domain` | | Your domain, for the ids in the calendar file. Keep it the same in every run |

An `id` belongs to one event for good. It is optional in `undated` and `skip`, but with it `diff` can say that an event moved there or back:

- Got a date: from `undated` to `events`, same `id`.
- Cancelled or ruled out: from `events` to `skip`, same `id`, the reason in `text`.
- New date for the same event: same `id`, new `dates`.
- Over: it stays in `events`.

## A record

| Key | Needed | What it holds |
|---|---|---|
| `id` | yes | Kebab-case. Keep it the same in every run: `diff` and people's calendars match on it |
| `name`, `city`, `place` | yes | `city` is `Online` for an online event |
| `verdict` | yes | `go`, `talk` or `maybe` |
| `dates` | yes | Every day, `YYYY-MM-DD`, in order |
| `price` | yes | The price open now to this user, or one of the words below |
| `expect` | yes | What happens there |
| `target`, `pro`, `con`, `action` | yes | Who to meet, the reasons for and against, what to do |
| `source` | yes | The page the facts come from |
| `checked` | yes | The day somebody last read `source` |
| `short` | | Label in the planner: about ten characters, or seven on a day with several events, where "+1" follows. `page` tells you when it is cut off |
| `weekday` | | `Mon` to `Sun`, copied from the page. `check` compares it with the date, so a weekday worked out from the date tests nothing: leave the key out |
| `span` | | `true` when `dates` is one event over several days. Without it, each date is its own evening |
| `start`, `end` | | `HH:MM`, local time. Without an `end`, the calendar entry says it is not published |
| `address`, `price_note`, `note` | | Details. `price_note` holds the terms, and where a price came from if not from `source` |
| `lead` | | Who goes: a name, or a list of names when several go together. The page filters by person when there are two or more, and `check` looks for clashes per person |
| `deadline` | | `{"date", "text"}`: the next date by which this user must act. Shown at the top of the page and added to the calendar. Other dates go in `note` |
| `clash_ok` | | Ids of `go` events at the same time that you settled. `check` stops naming them |
| `link` | | The page to open, if it is not `source` |

Leave out a key you know nothing about. A guess reads like a fact.

Words for `price`, each with one meaning:

| Word | Use it when |
|---|---|
| `Free` | A page says so |
| `Free with a code` | The organiser gives the code to everyone. Put the code or its page in `price_note` |
| `No price shown` | You read the ticket page and it says nothing |
| `Not published` | The organiser says the price comes later |
| `Not checked` | You did not look, or could not |

A series is one record while place, price and verdict are the same on every date. When one of them differs, that date gets its own record. For a weekly open evening, list the one or two dates worth going to and write "every Friday" in `note`.

## What settles a `look` line

| `check` says | Settled when |
|---|---|
| last checked N days ago | You read the source again |
| deadline has passed | The next deadline is in its place, or the key is gone |
| both Go at the same time | One is no longer `go` or has another `lead`, or `clash_ok` names the other and `action` says how both fit |

## An example

```json
{
  "title": "Rivertown events 2031",
  "year": 2031,
  "timezone": "Europe/Berlin",
  "checked": "2031-01-02",
  "events": [
    {
      "id": "founders-night",
      "name": "Founders' Night",
      "short": "Founders",
      "city": "Rivertown",
      "verdict": "go",
      "dates": ["2031-02-05", "2031-03-05"],
      "weekday": "Wed",
      "start": "19:00",
      "place": "The Old Mill",
      "address": "Mill Lane 1, Rivertown",
      "price": "Free",
      "price_note": "Sign-up is required.",
      "expect": "Short pitches on an open stage, then drinks.",
      "target": "Founders whose product already has users.",
      "pro": "Monthly, so people start to recognise you.",
      "con": "Many guests only have an idea.",
      "action": "Pitch once in March. Ask the host who else to meet.",
      "deadline": {"date": "2031-02-01", "text": "Sign-up closes for February."},
      "source": "https://example.org/founders-night",
      "checked": "2031-01-02"
    }
  ]
}
```
