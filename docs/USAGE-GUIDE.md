# AI usage: tokens, cost and a budget

Bookhound writes down every call it makes to a model. The page **AI usage** in the sidebar shows what the calls were for, how many tokens they took and what they cost. With the standard setup every model runs on your own computer and the cost is zero. The habit pays off on the day you point `.env` at a paid service.

## Read the page

| Part | What it answers |
|---|---|
| **Cost** | What the period cost. "No price" means that a paid model was used and its price is not known yet. It is never shown as zero |
| **Tokens** and **Calls** | How much was used. With a service that keeps earlier input, the share that was cached |
| **A typical question** | The middle value of all tokens that one question took, from the plan to the check |
| **Without a usable answer** | Calls that failed or gave something that could not be read, and the tokens they took. A rising number is waste |
| **What it was for** | Reading new books, Ask, Search and so on. Quality tests are kept apart |
| **Steps** | The same tokens by the step of the work. The place to look first when a question is expensive |
| **Readers** | Shown to the owner when there is more than one |

The owner sees everything. Another reader sees only the calls that were made for them.

## Before you use a paid service

1. Open **AI usage**, **Prices**, **Add a price**. Enter the name of the model exactly as it will stand in `.env`, and the prices from the page of the service.
2. Look at **This work would cost**. It takes the tokens of the period you chose and holds that price against them. Reading a whole library once is by far the largest part, so look at a period that has it in.
3. Set a **budget for a month**, and leave **Stop paid calls when it is spent** on.
4. Only then change `MODEL_BASE_URL`, `MODEL_API_KEY` and the model names, and restart the services.

Text from your books goes to that service from then on. That is a decision about privacy, not only about cost.

## How it is counted

- **One row for each call,** in the table `model_calls`, written by `model_call` in `ai/bookhound/tracing.py`. Every call goes through it, so a new feature is counted without doing anything. A second try is a second row.
- **Who and what for are stamped when the call is made.** The outermost run decides: a search inside a question counts as Ask.
- **The price of that day counts.** A price has a date. When it changes, add it again with the new date, and older calls keep their cost. The same date again corrects a mistake.
- **Own computers cost nothing.** That is an address on this computer, in your home network or on your tailnet. A model that has a price is always counted, because a program on this computer may pass the call on to a paid service.
- **Thinking counts as output,** as services bill it.
- **A stopped answer is estimated.** The service sends its count at the end. When you stop before that, the tokens written so far are counted, with about four characters for a token of input.
- **Deleting a book or a question does not delete what it cost.** Rows hold numbers, names of models and ids, and never a question or book text.

## What a budget does

When this month's cost has reached the budget and stopping is on, the next paid call is refused. A question then says that the budget is spent. A book that is being read waits and goes on by itself later. Nothing is marked as failed. Models on your own computers go on.

Calls that are already running are finished, so the cost can pass the budget by a little. The limit of the service itself is the last safeguard: set one there too.

## What is not counted

- The MCP connector. It reads the database without the right to write, so its searches leave no row.
- Costs of a service other than tokens, taxes, and electricity.
- Where older calls ran. They were made before this was kept, so they show tokens and "not recorded".

## Questions in SQL

```sql
-- The ten most expensive questions
SELECT run_id, sum(input_tokens + output_tokens) AS tokens, sum(cost_usd) AS usd
FROM model_calls WHERE feature = 'ask' GROUP BY run_id ORDER BY tokens DESC LIMIT 10;

-- Models that were paid for and have no price
SELECT DISTINCT model FROM model_calls WHERE own = false AND cost_usd IS NULL;
```
