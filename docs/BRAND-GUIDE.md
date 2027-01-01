# Brand guide

**Name:** Bookhound, one word. **Tagline:** Finds the right data in your own books and documents. **Motto:** *Exploro.* I search it out.

The mark is a scent hound over an open book. It is drawn in flat colours, without gradients, sparkles or paw prints.

## Which picture where

| Place | Picture |
|---|---|
| Header, sign-in, browser tab, installed web app | The round badge: `web/components/badge-light.svg` and `badge-dark.svg`, `web/app/icon.svg`, `web/app/favicon.ico`, `web/public/icons/` |
| README and documents | The lockup: `docs/images/bookhound-light.svg` and `bookhound-dark.svg` |
| A shared link | `docs/images/bookhound-social.png`. The owner uploads it under Settings, Social preview, on GitHub |
| Mac app | `desktop/build/icon.icns`, the light badge on a full white square |
| Phone home screen | `web/app/apple-icon.png`, a full navy square |

The light badge goes on light pages and the dark one on dark pages. The browser tab and the README choose by the system's setting, and the app by the theme that is picked in it.

**The square pictures are never cut.** Rounded corners, a margin, a ring or a shadow in the file would show twice, because macOS and iOS add their own. A round badge inside the square is wrong for the same reason.

## Change it

The drawings are in `docs/brand/`: two square masters, `master-navy.svg` and `master-white.svg`, and the name, tagline and motto as shapes. `icon-navy-1024.png` and `icon-white-1024.png` are the masters as pictures, for Icon Composer or Xcode. After a change, this makes every other file again:

```bash
brew install librsvg
node infra/brand.mjs
```

The name in the header is the same drawing, written into `Wordmark` in `web/components/Icon.tsx`. The lettering is Literata, which is under the SIL Open Font License.

## The Mac icon and its looks

The `.icns` holds one picture, and macOS cuts its corners. macOS 26 and later can also show an icon as Dark, Clear or Tinted. A `.icns` has no pictures of its own for these, so macOS works them out. To choose them, make a `.icon` file in Icon Composer, which needs Xcode 26: the badge on white for Default, navy for Dark. Then set `mac.icon` to it in both `electron-builder` files. The computer that builds the app needs Xcode 26 as well. macOS 14 and 15 do not cut the corners, so the icon is a plain square there.

## Colours in the light theme

All are variables at the top of `web/app/globals.css`, with the dark value beside each.

| Use | Colour |
|---|---|
| Navy, for the mark and initials | `#101B35` |
| Blue, for links, buttons and the box in use | `#0066D6` |
| Soft blue, for the chosen item and chips | `#E8F1FF` |
| Page and cards, sidebar, quiet surface | `#FFFFFF`, `#F5F7FA`, `#F8FAFC` |
| Text, and quieter text and icons | `#17181A`, `#626B78` |
| Quoted passage | `#E8F1FF` |
| Verified match, and a target that was met | `#16803C` on `#EDF8F1` |
| Warning, and a target that was missed | `#A85B00` on `#FFF4E5` |
| Error | `#C43232` on `#FDECEC` |
| Borders | `#E3E7ED`, `#CDD4DD` |
| Keyboard focus ring | `#0066D6` |

Text has a contrast of at least 4.5 to 1. The typeface is the one of the computer, such as San Francisco on a Mac, and figures have equal width. The lettering of the name and the text of books use Literata, which comes with the app.
