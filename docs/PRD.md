# Product requirements

What a feature is for, what it must do, and how to tell that it does. How it is built is in [ARCHITECTURE.md](ARCHITECTURE.md), why it is built that way is in [DECISIONS.md](DECISIONS.md), and what comes next is in the [roadmap](../ROADMAP.md).

This document starts with one feature. Older features are described in their own guides and are added here when they change.

## Recently opened

**State:** built, not yet released.

### The need

A reader searches, opens a book, and moves on. A day later they want that book again and remember roughly when they had it open, or what they searched for, but not its title. The list of recent searches holds the words and not the books. **Continue reading** holds only books in which a page was read.

### What it must do

| Number | Requirement |
|---|---|
| R1 | The home page shows a horizontal line of the books opened last, newest first, below the search box |
| R2 | It holds up to ten books. The oldest drops off when another is opened |
| R3 | Each book appears once, at the time it was last opened. Opening it again moves it to the front |
| R4 | Each entry shows the day and time, the cover and the title. Today and yesterday are named, and older days show the date |
| R5 | When a search led to the book, its words are shown, and pressing them runs that search again |
| R6 | It counts a book opened from anywhere in the app: search results, the library, a shelf, a suggestion or a citation |
| R7 | A new opening shows without reloading the page, also when it happened in another tab |
| R8 | It works by touch, trackpad and keyboard, on a phone and in dark mode |

"Books" means every kind of document in the library, papers and articles included.

### Where the data comes from

The recorded clicks, and nothing else. No new table and no second record of what someone did. The query is described in the [clicks guide](CLICKSTREAM-GUIDE.md#how-recently-opened-is-made).

### Privacy

- A reader sees only their own books, and never one they may no longer open.
- With recording off, nothing is added, and the section says so.
- Deleting the activity empties it. Taking a search out of **Recent** removes its words here.

### Left out

- Books opened by typing an address or from another program, because no click is recorded.
- More than ten books, filters, and removing a single book. The **Activity** page has the latest clicks.
- The section on the search results page, where it would push the results down.

### How to tell that it works

The automated test is "recently opened shows each book once" in `api/test/activity.test.ts`. It covers R2, R3, R5 and the privacy rules. By hand:

1. Search for something, open a result, and go back to the home page. The book is first, with today's time and the words of the search.
2. Open an older book from the line and go back. It has moved to the front and appears once.
3. Turn recording off on the **Activity** page and open another book. The line does not change, and says that recording is off.
