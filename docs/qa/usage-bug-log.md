# AI usage page: bug log

Severity: P0 broken, P1 wrong, P2 glitch or UI. Status: "fixed" means part of version 0.17.0, "open", or "out of scope".

Screenshots were seen in the tab and not saved to disk. The private folder holds none for this page yet.

| ID | Round found | Inventory row | Steps | Expected | Actual | Severity | Screenshot | Status |
|---|---|---|---|---|---|---|---|---|
| BUG-01 | 1 (live) | U06, U07 | Open AI usage, choose "For: Quality tests" (no calls) | Cost reads "$0.00", with "nothing was used" | Cost reads "no price" next to "nothing was used" | P1 | none saved | Fixed. `cost()` in web/app/usage/model.ts returns $0.00 when there are no calls; test in web/test/usage-model.test.ts |
| BUG-02 | 1 (code) | U21 | Open "Add a price", look at the fields | Labels say the fields are prices in dollars for a million tokens | "Tokens in" and "Tokens in that were cached" read as token counts | P1 | none | Fixed. Labels now say "Price of tokens in, US dollars for a million" and the cached price field is named as a price |
| BUG-03 | 1 (code) | U21, U22 | Choose "reading and writing", leave "Tokens out" blank, save | The field is marked as required, so the mistake is seen before saving | The field looks optional, and the server refuses a blank output price with a message that does not name the field | P1 | none | Fixed. The output field is required for reading and writing and off for vectors. Not saved on the live app. The server check is covered by api/test/usage.test.ts (not run here) |
| BUG-04 | 1 (live) | U11, U29 | Width 390, open "Show the numbers" | Every column can be reached | The Cost column is cut off and cannot be scrolled to | P2 | none | Fixed. The table sits in the same scrolling box as the other tables |
| BUG-05 | 1 (live) | U14 | Open "Steps" | Every step has a plain name | Internal names show: "guard", "online", "exercise check", "write blocks"; others such as judge and draft_golden would too | P2 | none | Fixed. Plain names added; unknown names are capitalised and spaced, test in web/test/usage-model.test.ts |
| BUG-06 | 1 (live) | U08 | A period with calls, cached share very small | A share under 1% reads "under 1%" | Reads "0% of input was cached" | P2 | none | Fixed. `cachedShare()` in model.ts; test added |
| BUG-07 | 3 (code) | U25 | Change period or feature; first load | A status line while loading, and old figures marked as out of date | Old figures stay at full strength with no sign they are out of date; the first load shows an empty page | P2 | none | Fixed. Figures dim and a status line shows while a new choice loads; `answersFor()` in model.ts, test added. Not seen live: loads are too quick to catch |
| BUG-08 | 5 (live) | U09 | Choose "A year" | Bars cover the year and nothing before it | 53 weekly bars start about six days before the period, and those bars are zero | P2 | none | Open. Cosmetic and low value. The fix is in the SQL of api/src/usage.ts (the series start), which needs a test against the test database; left open for the owner to decide |
| BUG-09 | 4 (code) | U31 | Tab through the bars | Bar tooltips reachable by keyboard | Tooltips appear on hover only (globals.css, `.bars span:hover::after`) | P2 | none | Out of scope for this branch: the tooltip style is in globals.css, which is another branch's file. For the redesign branch: make bar spans focusable with an accessible name. The numbers table under "Show the numbers" already gives the same figures |

Rounds 2 to 6 found no new P0 or P1 on the live page beyond those above. The P1 items were found in round 1 and are fixed on the branch.
