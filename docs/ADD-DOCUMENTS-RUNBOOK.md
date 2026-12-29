# Add documents

Start the app with `make start`. Then choose one way:

| Way | Do | Good for |
| --- | --- | --- |
| **Drop** | Drag files or a folder anywhere onto the window | A few files. They are copied into Bookhound's own folder |
| **Choose a folder** | **Add documents** in the sidebar, then **Choose a folder** | A library. The folder is watched, so new files arrive by themselves within ten minutes |
| **Terminal** | `make add FOLDER="/path/to/my/books"` while the app runs | The same, without the browser |

To try it without your own files, run `make demo`. It comes with sample documents.

## What it reads

| Kind | Files |
| --- | --- |
| Books and papers | PDF, EPUB. A scanned PDF is read with text recognition |
| Text | Plain text, Markdown, saved web pages |
| Mail | Saved messages, `.eml` |

Files with copy protection can not be read. Only add files that you may use.

## What happens next

```mermaid
flowchart LR
  a[Found] --> b[Identified<br/>find it by title and author] --> c[Text read<br/>find it by its words] --> d[Ready<br/>ask questions about it]
  a -. three failed attempts .-> f[Failed, with the reason]
```

- Look at **Ingestion** in the sidebar, or run `make progress`. Neither changes anything.
- New books are all identified first, then finished one at a time. A scan takes much longer than a book with text.
- A large library takes hours or days. You can use it meanwhile, and close the app: the work goes on at the next start.
- Each folder inside the one you chose becomes a collection.
- The same file twice is one document.

## Check that a book arrived

1. Search for a rare phrase from the middle of the book, in quotation marks.
2. Ask a question that only this book can answer, and open the page it cites.
3. Not there? Name the book under the search results. Bookhound shows which step lost it.

```bash
make verify                                 # is the pipeline itself all right? Uses the sample documents
cd ai && uv run bookhound eval ingestion    # checks every finished book in your library
```

## When a book does not arrive

| You see | Do |
| --- | --- |
| Waiting for models | `make models`. Nothing is lost, the work goes on by itself |
| Paused | **Continue** on the Add documents page |
| Failed | `make progress` says why. Then `cd ai && uv run bookhound retry-failed` |
| No text found in this file | The pages are pictures that could not be read. On Linux install `tesseract-ocr`, or try another copy |
| Your computer does not allow Bookhound to read that folder | On a Mac allow it under System Settings, Privacy and Security, Files and Folders |
| Ready, but something is missing | `cd ai && uv run bookhound reprocess-document ID` reads it again |
| The wrong title or kind | Correct it on the page of the book. Your correction always wins |

## Good to know

- **Your files are safe.** A folder you choose is only read. Bookhound never changes or deletes your originals. Only if you set `DUPLICATES_DIR` yourself are second copies moved there.
- **Keep a folder away from the models:** `cd ai && uv run bookhound set-collection "NAME" --no-ai`. You can still search it by words.
- **Everything stays here.** The text, the vectors and the models are on this computer.
- **After the first few thousand passages** the vector index is built by itself.

**More:** [the ingestion runbook](INGESTION-RUNBOOK.md) for large libraries, repairs and the live log · [run it](QUICKSTART.md) · [the architecture in pictures](ARCHITECTURE-AT-A-GLANCE.md)
