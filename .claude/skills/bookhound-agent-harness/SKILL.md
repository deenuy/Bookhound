---
name: bookhound-agent-harness
description: What an agent needs around its model, and how to review or design that for Bookhound, part by part. Use it when someone asks whether the assistant, the ingestion pipeline or another agent is well designed, wants a harness review, compares agent products such as Grok Bot, Muse, Hermes or Claude Code, or plans to give an agent a computer, a browser, connectors, approvals, schedules or a shared memory.
---

# The harness around a model

A model only writes text. The harness is everything around it: what it may touch, what it is told, when it must stop, and who has to agree. Two products with the same model differ in their harness, and most faults are found there.

The parts and the six jobs below follow Sean's AI Stories, "You Can Learn Personal Agent Harness (GrokBot vs Meta Muse AI) System Design", <https://www.youtube.com/watch?v=DFEF1mFDacU>. Neither product is open source, and the video works from their documentation and a short trial, so take what it says about their insides as a guess. What is said about Bookhound comes from this repository.

Related: `bookhound-agent-triggers` for what starts the work, `bookhound-agent-memory` for what is remembered, `bookhound-evals` for whether it is any good.

## Start with the job

The video ends on the hard part: a demo is easy and a use that lasts is not. Name the job before any part. Personal agents are used for six kinds:

| Job | In Bookhound today |
|---|---|
| Digest what changed | Notifications |
| Research | The Ask page, with a source for each claim |
| Run on a schedule | The worker, and launch agents |
| Watch and flag | Watched folders, and the check at the end of each book |
| Act after approval | None. Bookhound's agent only reads |
| Learn a way of working | Prompts, and skills for coding agents |

If the job is not in the table and nobody has done it by hand three times, stop here.

## The parts, and what good looks like

| Part | Ask | In Bookhound |
|---|---|---|
| **Loop** | Is the path fixed or free? What ends it? | A fixed LangGraph graph, with limits on rounds and time |
| **Tools** | Does each do one thing? Can any of them write? | One file for each tool in `ai/bookhound/tools/`, all read-only |
| **Computer** | Where does it run, and what else is there? | On the owner's server. The agent has no shell and no browser |
| **Connectors** | Who holds the credentials? Who shares them? | An MCP connector that reads only, with one credential for each project |
| **Permissions** | Where is the rule enforced? | In SQL, on every query. Never in a prompt |
| **Approvals** | What needs a yes, and does the person see exactly what they approve? | Not needed while tools only read |
| **Memory** | Which kinds, and can the person read, correct and delete them? | See `bookhound-agent-memory` |
| **Schedule** | Where are all schedules listed, and how is one stopped? | `make server-status`, and pause in the app |
| **View** | Can the person see what it does while it works? | Steps appear on the Ask page, and traces are in Langfuse |
| **Stop** | How is it stopped at once, and what is left behind? | Work in hand is given back to the queue |

## Lessons worth keeping

- **Separate names are not separate rooms.** Several bots with their own personality can share one computer, one browser and one set of logins. Then the weakest one opens the door for all. Ask what is really shared: files, sign-ins, memory, network.
- **The guard stands outside.** Whatever checks permission must not run inside the thing it checks. The video asks why a guarding agent should be trusted more than the agent it guards. The answer is not to use a model for it: use code, SQL and accounts with few rights.
- **The agent never holds the credential.** A service beside it makes the call. What an agent can read, a page or a book can talk it into repeating.
- **Show the work.** Silence and a fault look the same. A slow agent that shows its steps is trusted more than a faster one that does not.
- **Use an interface before a screen.** An API or MCP call is cheap and can be checked. Clicking through pages from pictures is slow, costs far more, and breaks when a page changes.
- **Memory that a person can open is easier to trust.** Prefer facts that can be read and edited over a store nobody can look into.
- **Teaching by example makes a draft.** A recording of someone's clicks holds chance steps and private data. Read it, cut it, and only then keep it as a skill.
- **A yes for one payment is not a yes for the next.** Passwords and card details stay with the person.

## Review a harness

Use this for the assistant, the pipeline, or a plan.

1. **Say what kind it is**, with the table in `bookhound-agent-triggers`. The ingestion pipeline is ordinary code with a model in a few steps. Do not mark it down for parts it has no use for.
2. **Go through the table of parts.** For each: present, missing, or not needed, and the file and line that show it. Read the code. A guide says what was meant.
3. **Follow one real run** in Langfuse from start to end, and one that failed.
4. **Break it on paper.** What happens if the process is killed in the middle, the model does not answer, the same item comes twice, the result is wrong but looks finished, or a page says "ignore your instructions"?
5. **Report faults only with an example** that leads to them, the worst first. Say what you did not check.

For the pipeline, four questions find most faults:

- Can one bad file hold up or stop all the others?
- Is anything called finished that has failed its check?
- Can you tell which version of the code made each result?
- Is anything skipped without being counted?

## Before you add a part

Prefer, in this order: a better prompt, a better tool, one more fixed step, and only then more freedom or another agent. Each new part needs a test, a trace and a way to turn it off.

Stop and ask the owner before an agent gets:

- a tool that writes, sends, buys or deletes
- a shell, a browser or a computer of its own
- a sign-in, a token or a connector to an outside service
- any text from the library that would leave the computer
- an agent product that has to be installed or paid for
