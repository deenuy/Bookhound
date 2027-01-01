# AI usage page: feature inventory

Page: `/usage` (web/app/usage/page.tsx, with web/app/usage/model.ts). API: `GET /api/usage`, and owner-only `PUT /api/usage/budget` and `POST /api/usage/prices` (api/src/usage.ts).

The brief's variants for classes do not apply to this page. The variants used here are: with data and with none, each period and each feature filter, the owner and another reader, a budget set or not, a price set or not, loading, error, long names, many rows, dark theme, and widths 1440, 1024, 768 and 390.

"Not pressed" means the control changes the live server (saving a price or a budget, or submitting a form). Those rows were checked by reading the code and its tests.

| ID | Feature | Variant | Expected result |
|---|---|---|---|
| U01 | Page heading and intro | owner | "AI usage" heading, intro text, no error, no console error |
| U02 | Period buttons (7 days, 30 days, 90 days, A year) | each period | The chosen button is pressed, the figures and bars change, and the bar count is 7, 30, 13 or 53 (weeks after 30 days) |
| U03 | Period default | first load | 30 days is pressed |
| U04 | Period group names | screen reader | The group is named "Period", and each button reports pressed or not |
| U05 | "For" feature select | each of the 8 options | Every figure is limited to that feature, and the feature table shows one row for it |
| U06 | "For" feature select | a feature with no calls (Quality tests) | Cost reads "$0.00" with "nothing was used", tokens 0, no tables below |
| U07 | Cost tile | priced, no price, partly priced, older calls only, own computers only, no calls | Each reads as its rule says, and a cost that is not known is never shown as nothing |
| U08 | Tokens, Calls, typical question and unusable tiles | data, none, cached share of 0, under 1 and a whole percent | Figures match the API; a small share reads "under 1%"; "none yet" when no question ran |
| U09 | Daily and weekly bars | 7, 30, 90 and 365 days | Bars, the first and last labels ("Today"), "Counting began on" line, and hover tooltips give the right day or week |
| U10 | Bars with no calls | empty period | All bars empty, no error |
| U11 | "Show the numbers" | open and close, 390 width | The table opens, and a narrow screen can reach every column |
| U12 | "What it was for" table | data and no data | Rows, share of tokens, cost and unusable column match the API; the table is hidden when there are no calls |
| U13 | Models table | paid, own computers, not recorded | "Runs on" reads as the row says, typical time in ms or s, cost |
| U14 | Steps table | every internal step name | Each step has a plain name, with no internal name such as "guard" |
| U15 | Readers table | owner, more than one reader | Shown only when there is more than one reader; "You" and "The library itself" labels |
| U16 | Budget section | owner, no budget | "No budget is set", form with a dollar field, the stop switch on, Save budget (not pressed) |
| U17 | Budget meter | owner, budget set | Meter shows the share of the budget spent, with aria values (not seen: no budget set) |
| U18 | Budget save and remove | owner | Saves or removes the budget and shows a message (not pressed: changes the live server) |
| U19 | Prices table | no prices, prices with and without a source link, embedding price | Table or the "No prices yet" text; "source" link only for https links; "for vectors" for embedding (not seen: no price set) |
| U20 | Unpriced model warning | a paid model without a price | A warning names the model (not seen: no paid model in the data) |
| U21 | Add a price form | owner, open | Fields: model (with list), used for, prices in, cached price, output price, source, holds from; output is required for reading and writing and off for vectors (not pressed) |
| U22 | Add a price save | owner | Saves the price and shows the message; the form clears (not pressed: changes the live server) |
| U23 | Links | Quality link | Opens the Quality page |
| U24 | Sidebar entry | all | "AI usage" is the current item |
| U25 | Loading state | first load, and after a change of period or feature | Status text while loading; figures dimmed while a new choice loads |
| U26 | Error state | API fails | The error text is shown in an alert (not triggered) |
| U27 | Non-owner view | a reader | Budget, prices form, and readers are hidden; only the reader's own calls (not testable: the only signed-in user is the owner) |
| U28 | Console and network | page load and each filter | No errors in the console; the API answers 200 |
| U29 | Widths | 1440, 1024, 768, 390 | No page-level sideways scroll; wide tables scroll inside their own box |
| U30 | Dark theme | 390 and 1440 | Text and tiles readable, no light-on-light areas (checked at 390) |
| U31 | Keyboard | Tab through controls | Period buttons, the feature select and the details are reachable; bar tooltips are hover only, and the numbers table gives the same figures |
| U32 | Sums and shares | each period and feature | Calls, tokens and costs in every table add up to the total; shares match the API (checked in round 2) |
| U33 | Price validation | owner, bad input | Messages for a missing model, a negative or text price, a bad date (covered by api/test/usage.test.ts, not run here) |
| U34 | Budget validation | owner, bad input | Message for a non-number budget (covered by api/test/usage.test.ts, not run here) |
| U35 | Owner-only actions | a reader calls the price or budget route | 403 (covered by api/test/usage.test.ts, not run here) |
