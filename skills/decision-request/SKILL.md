---
name: decision-request
description: Apply whenever asking the person a question or for an approval, and while working to decide whether to ask or assume. Covers the five cases that require a question, context first, splitting a decision into the things that actually have to be decided, labelled options with real before/after examples, one recommendation with a default, and one kind and level of question per message. Labelled options also make acceptance measurable (collab_metrics.py). Triggers - question, approval, decide, confirm, assumption.
input: an open choice in the task
output: decision request
rule-sources: exempt
---

# Decision request

A question exists to get the person's decision, or the way they judge something, that the record cannot supply. It is not a request for permission to continue.

## 1. When a question is required

Do not fill these with an assumption:

| Case | Example |
|---|---|
| A premise that decides the output cannot be confirmed at any source | which version a teammate last saw; a value set in another tool. Search the repo, past sessions and attachments first |
| The request reads two ways and the results differ | does "keep the content" include the layout? |
| An approved rule is about to be applied in many places | show three real before/after examples, get approval, then apply the rest |
| The request conflicts with an earlier decision | quote the decision and ask whether the new request replaces it |
| You want to narrow the work to save effort | "only change the text instead of redoing the layout" is the person's call |

Anything else (running checks, reading, comparing, editing files, recording) goes ahead without asking.

## 2. Shape of one request

1. **Context first.** One to three plain sentences on a line that starts with `Situation:` — who is affected, on which screen or in which file, doing what, how it works today, and why it has to be decided now. Assume the person does not remember the last exchange.
2. **Split what has to be decided.** A request that bundles several choices gets an answer to one of them plus conditions. Separate the parts — *what* (target), *how* (method), *where and in what form*, *before and after what* — and ask about the one that is open.
3. **Labelled options with real examples.** `A.` `B.` `C.` Each option says where the real artefact (page, screen, file) changes and how, with actual text or values. An option that changes several places gets at least three before/after examples. Never ask on the name of a principle alone.
4. **One recommendation and a default.** Say which option you recommend and why, and what you will do if there is no answer. If only one option is sensible, do not invent others; say what you will do.
5. **Checked and unchecked.** State risks you confirmed and their source type (source, code, hearsay, judgment). List the rest as `unconfirmed: <what to check>`.
6. **Whose idea.** If the thing being decided was your proposal, say so. Do not record your own earlier proposal as the person's decision.
7. **Fit.** Drop any option that meets only part of the stated goal and conditions.

## 3. One message

- One kind and one level of question per message. Questions of different levels in the same message go unanswered.
- At most three questions about judgment per message. When there are several, put a one-line index at the top (`Request 1: <choice> — recommend A`) and use the same numbers below.
- If an earlier answer shapes a later question, ask only the earlier one.
- Define any term, number or abbreviation the first time it appears in the session.
- With three or more requests, or after the person asked what a request meant, have a fresh reader (a subagent with no context) read the draft and point out unclear words before sending.

## 4. Measuring it

Labelled options plus a question let `collab_metrics.py` count how often the person picks an option as offered, picks one with additions, or answers outside the options. Additions show what the options missed; read them in the task retro.
