# The Mac app: runbook

There are two Mac apps, made from the same code in `desktop/`.

| | Light app | Full app |
|---|---|---|
| For | A Mac that shows a library kept on another computer | A Mac that keeps the library itself |
| Contains | A window | A window, Postgres, Python and the services |
| Build | `make mac-app` | `make pack` |
| Updates | Before a push that changes it, or with one command | By hand |

This page is about the light app. It keeps no books, no database and no models on your Mac, only the address of the library, the place of the window, and what a browser would keep.

## Install it, or change it and deploy again

You need Apple silicon and Node 22.18 or later. Tailscale must be on, if that is how you reach the library.

```bash
make mac-app-deploy SERVER=https://computer.your-tailnet.ts.net   # the first time
make mac-app-deploy                                               # after that
```

It builds the app, runs its tests, closes Bookhound if it is open, puts the new one over the old one in Applications, and opens it again. If a test fails, nothing is installed. Without `SERVER`, the app keeps the address that it has, or asks for one. You can change it later under **File**, then **Library address**.

## How a change reaches your Mac

Turn this on once, in your copy of the repository:

```bash
make mac-app-on-push
```

After that, git looks at every push before it leaves your Mac:

```
git push
  -> does it change desktop/?                    .githooks/pre-push
     no:  it is pushed, nothing else happens
     yes: make mac-app-deploy builds the app, runs its tests, and installs it
          a test fails: nothing is installed and nothing is pushed
```

- It builds what is on your disk. If `desktop/` holds something that is not in the push, it says so and leaves the app alone.
- A push that changes the app takes a minute or two longer, and closes Bookhound for a moment.
- `git push --no-verify` leaves it out once. `make mac-app-on-push OFF=1` turns it off.
- It works only on the Mac you push from. On another Mac, get the code and run `make mac-app-deploy`.

The pages of the app come from the library's own computer. A change in `web/` shows after that computer is updated, and needs no new app.

## One app, one icon

macOS lists every folder that ends in `.app` as an application, and an app that is deleted and copied again can leave a second icon behind. So:

- A new build changes what is inside `/Applications/Bookhound.app`. The folder itself stays, so the Dock keeps its icon.
- The build before this one is kept as a zip file.
- `make mac-app-deploy` removes the copy that it built.
- A second start of the app shows the window that is already open.

To see every copy that macOS knows: `mdfind 'kMDItemCFBundleIdentifier == "com.deenugengiti.bookhound"'`

## Commands

| Command | What it does |
|---|---|
| `make mac-app-deploy` | Rebuild, test, and replace the app on this Mac |
| `make mac-app` | Build and test only |
| `make mac-app-on-push` | Do that before each push that changes the app |
| `make mac-app-status` | The build that is installed, and whether an earlier one is kept |
| `make mac-app-rollback` | Go back to the build before this one. Again brings the newer one back |

**Bookhound**, then **About Bookhound** shows the number of the build and its commit. The number counts the commits behind it, so a later build has a higher one.

## Where things are

| Path | Holds |
|---|---|
| `/Applications/Bookhound.app` | The app |
| `~/Library/Application Support/Bookhound/server.json` | The address of the library |
| `~/Library/Application Support/Bookhound/earlier.zip` | The build before this one |

## Security

- The app is signed only by itself, because there is no Apple Developer account. It never leaves the Mac that built it, so nothing has to prove where it came from.
- Building it runs the code of the packages in `desktop/package-lock.json` on your Mac, with your rights. Read a change to that file before you push or deploy it.
- Nothing runs in the background, and the app does not look for updates.
- The window can not leave the library's address, and its pages have no way to files or programs. Only the app's own start page can choose the address.

## When something is wrong

| What you see | What to do |
|---|---|
| "Can't reach" your library | Check Tailscale on this Mac, and that the other computer is awake. The app keeps trying |
| It asks for the address again | `server.json` is gone. Enter the address that you open in the browser |
| A push stops with "The Mac app was not built" | The lines above it name the test that failed. Repair it, or push with `--no-verify` |
| The app was not rebuilt by a push | `git config core.hooksPath` must say `.githooks`. If not, run `make mac-app-on-push` |
| "Operation not permitted" while it is installed | System Settings, Privacy & Security, App Management: allow your terminal |
| A new build is bad | `make mac-app-rollback` |

## Remove it

Move Bookhound to the Bin, and run `make mac-app-on-push OFF=1`. The library is on the other computer and is not touched.
