# The Mac app: runbook

There are two Mac apps, made from the same code in `desktop/`.

| | Light app | Full app |
|---|---|---|
| For | A Mac that shows a library kept on another computer | A Mac that keeps the library itself |
| Contains | A window | A window, Postgres, Python and the services |
| Build | `make mac-app` | `make pack` |
| Updates | By itself | By hand |

This page is about the light app. It keeps no books, no database and no models on your Mac, only the address of the library, the place of the window, and what a browser would keep.

## Install it, or change it and deploy again

You need Apple silicon, Node 22.18 or later, and the [GitHub command](https://cli.github.com) signed in (`gh auth login`). Tailscale must be on, if that is how you reach the library.

```bash
make mac-app-deploy SERVER=https://computer.your-tailnet.ts.net   # the first time
make mac-app-deploy                                               # after that
```

It builds the app, runs its tests, closes Bookhound if it is open, puts the new one over the old one in Applications, and opens it again. If a test fails, nothing is installed. Without `SERVER`, the app keeps the address that it has, or asks for one. You can change it later under **File**, then **Library address**.

## How a change reaches your Mac

```
a change in desktop/ is merged to main
  -> GitHub builds the app on a Mac and runs its tests          .github/workflows/mac-app.yml
  -> GitHub signs a statement of where the build came from, and makes the release mac-<number>
  -> your Mac looks for a newer number every 15 minutes         desktop/scripts/update.sh
  -> it checks the statement, the number and that the app is whole
  -> Bookhound is closed: the build goes in now
     Bookhound is open: a message says it is ready. It goes in when you quit, or when you click to restart
```

The pages of the app come from the library's own computer. A change in `web/` shows after that computer is updated, and needs no new app.

An app that you deployed by hand stays until a build is published that is newer than the newest one at that time.

## One app, one icon

macOS lists every folder that ends in `.app` as an application, and an app that is deleted and copied again can leave a second icon behind. So:

- An update changes what is inside `/Applications/Bookhound.app`. The folder itself stays, so the Dock keeps its icon.
- A build that waits, and the build before this one, are zip files.
- `make mac-app-deploy` removes the copy that it built.
- A second start of the app shows the window that is already open.

To see every copy that macOS knows: `mdfind 'kMDItemCFBundleIdentifier == "com.deenugengiti.bookhound"'`

## Commands

| Command | What it does |
|---|---|
| `make mac-app-deploy` | Rebuild, test, and replace the app on this Mac |
| `make mac-app` | Build and test only |
| `make mac-app-status` | The builds that are installed and waiting, and the last lines of the log |
| `make mac-app-rollback` | Go back to the build before this one. Close the app first. The build you left is not installed again, a newer one is |
| `make mac-app-updates-off` | Stop the automatic updates. `make mac-app-deploy` turns them on again |

**Bookhound**, then **About Bookhound** shows the number of the build and its commit.

## Where things are

| Path | Holds |
|---|---|
| `/Applications/Bookhound.app` | The app, with the update script inside |
| `~/Library/Application Support/Bookhound/server.json` | The address of the library |
| `~/Library/Application Support/Bookhound/update/` | The build that waits, the build before this one, and the number to skip |
| `~/Library/LaunchAgents/com.bookhound.mac-app-update.plist` | Runs the update script at login and every 15 minutes |
| `~/Library/Logs/Bookhound/update.log` | What the updates did |

## Security

- The app is signed only by itself, because there is no Apple Developer account. Apple's check would stop a copy that was downloaded with a browser. The update script does not download with a browser, so it makes a stronger check of its own.
- **Where a build came from is proved, not assumed.** `gh attestation verify` accepts a build only if this repository's `mac-app.yml` made it, on GitHub's own computers, from `main`. Someone who can upload a file to a release can not pass that check.
- The part of the workflow that runs other people's packages can only read. The part that can publish runs none of them.
- Who can merge to `main` can change the app on your Mac. Protect the branch and the GitHub account.
- The window can not leave the library's address, and its pages have no way to files or programs. Only the app's own start page can choose the address.

## When something is wrong

| What you see | What to do |
|---|---|
| "Can't reach" your library | Check Tailscale on this Mac, and that the other computer is awake. The app keeps trying |
| It asks for the address again | `server.json` is gone. Enter the address that you open in the browser |
| "was not proved to come from" in the log | The build was not installed. Look at the release on GitHub before anything else |
| "GitHub did not answer" in the log | It tries again. If it stays, run `gh auth status` |
| "macOS did not allow a change" in the log | System Settings, Privacy & Security, App Management: allow `bash`, or run `make mac-app-deploy` in the terminal |
| A new build is bad | `make mac-app-rollback` |

## Remove it

Run `make mac-app-updates-off`, then move Bookhound to the Bin. The library is on the other computer and is not touched.
