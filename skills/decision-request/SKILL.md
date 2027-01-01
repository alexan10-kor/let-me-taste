---
name: decision-request
description: Apply whenever asking the person a question or for an approval, and while working to decide whether to ask or assume. Covers the cases that require a question, context first, splitting a decision into the things that actually have to be decided, labelled options with real before/after examples, one recommendation with a default, and one kind and level of question per message. Triggers - question, approval, decide, confirm, assumption.
input: an open choice in the task
output: decision request
rule-sources: exempt
---

# Decision request

A question exists to get the person's decision, or the way they judge something, that the record cannot supply. It is not a request for permission to continue. A sentence like "X is waiting for a decision" is read as a request too: write it only about something they have to decide. When `workflow.json` names `stage_notes`, read that file first: it holds what this project adds.

## 1. When a question is required

Do not fill these with an assumption:

| Case | Example |
|---|---|
| A premise that decides the output cannot be confirmed at any source | which version a reviewer last saw; what a customer was promised. Search the repo, past sessions and attachments first |
| The request reads two ways and the results differ | does "last quarter" mean the calendar or the fiscal one? does "keep the content" include the order? |
| The next step is hard to undo or reaches outside the project | a release, a migration on live data, a message to other people, anything paid for |
| An approved rule is about to be applied in many places | show three real before/after examples, get approval, then apply the rest |
| The request conflicts with an earlier decision | quote the decision and ask whether the new request replaces it. When a subagent or another session raises a settled question again, answer it with the decision |
| Two sources disagree: a design file, a table, a decision | show both. A rule about which one wins is your recommendation, not a reason to skip the question |
| You want to narrow the work to save effort | "sample 100 rows instead of all of them" is the person's call |

| The result depends on something only they have: whom it is for, what they want the reader to do, how they judge it, what happened to them, a sample they like | see "Asking for what is missing" in section 2 |
| A correction says that something is wrong and not what would be right, or the same thing is corrected again | show the two readings on one real place; do not make a third attempt |
| You made something and could not solve a part of it | say which part, what you tried, and ask for a better way. Do not cover it with more words |

Full automation is not the goal. What an assistant judges badly and cannot learn to judge from what it has is the person's to say; the work is to find those places and make them cheap to answer.
Never ask which tool or step to use, or about something small that is easy to change: decide it and say so in one line.

A fact that a file, a tool or an earlier session can supply is looked up and put in the question. When two places disagree about it, tell the person, also when you can go on without an answer. Anything else (running checks, reading, comparing, editing files, recording) goes ahead without asking.

## 2. Shape of one request

In Define and Develop the part that `direction_compare.py` prints is the request; nothing below is added to it. Everywhere else:

1. **The question that comes first.** With two or more open questions, `python3 ${CLAUDE_SKILL_DIR}/../../tools/next_question.py questions.json` puts them in order: what other questions and work wait on, then what is hard to undo. It also says whether you can recommend an answer or have to find something out before asking, and prints the request in the shape below; put that in the message as it is. Tell the person in one line why this one comes first and which questions come after it.
2. **Context first.** One to three plain sentences on a line that starts with `Situation:` — who is affected, where (which file, page, service or step), how it works today, **what is already decided about it, and what will differ depending on the answer**. Assume the person does not remember the last exchange.
3. **Split what has to be decided.** A request that bundles several choices gets an answer to one of them plus conditions. Separate the parts — *what* (target), *how* (method), *where and in what form*, *before and after what* — and ask about the one that is open.
4. **Labelled options, all on the same example.** Take one real case (a page, a query, a paragraph, with its actual text or values) and show what happens to it under `A.`, `B.` and `C.`, then what each gains and costs. Options with an example each differ in two things at once and cannot be compared. An option that changes several places gets at least three before/after examples. Never ask on the name of a principle alone.
5. **One recommendation and a default.** Say which option you recommend and why, and what you will do if there is no answer. Candidates in Develop are the exception: nobody knows yet which one is right, so say only how they differ (`"candidates": true`). If only one option is sensible, do not invent others; say what you will do.
6. **Checked and unchecked.** State risks you confirmed and their source type (source, code, hearsay, judgment). List the rest as `unconfirmed: <what to check>`.
7. **Whose idea.** If the thing being decided was your proposal, say so. Do not record your own earlier proposal as the person's decision.
8. **Fit.** Drop an option that breaks a condition the person set. If every option breaks one, say which breaks which.

Not every question is a choice between options:

| You need | Ask like this |
|---|---|
| how they see or judge something | state the facts and their source, then "do you see X as A or as B?", and ask for the reason |
| why they did something once | name the event in their own words, and ask what they saw at that moment and what they judged by |
| approval of something made | what it is, what you chose yourself, and for each place what it is now and what it becomes |
| a fact confirmed | one sentence they can answer with yes or no |

**Asking for what is missing.** Four short parts, so that they can answer without reading the work again:

1. What you understood, and the two ways it can be read, each as the result it leads to.
2. Where you looked and what was not there.
3. What you need, in the form that is easiest to give: one sentence, one sample they like, a picture, one moment they remember. Never "please give more context".
4. What you do meanwhile, and what you will take for granted without an answer.

*"I read 'the card should stand out' in two ways: say first what a card is, or draw it larger. Your decisions and the last two sessions say nothing about it. Is it one of these? A page where it stood out well for you would do too. I go on with the text below it."*

## 3. One message

- One question per message, the one that comes first. If an earlier answer shapes a later question, ask only the earlier one.
- Several only when they are of one kind and one level and none depends on another: at most three, with a one-line index at the top (`Request 1: <choice> — recommend A`) and the same numbers below. Questions of different levels in one message go unanswered.
- Go on with everything the answer does not affect, and say in one line under the question what that is.
- Define any term, number or abbreviation the first time it appears in the session.
- With three or more requests, or after the person asked what a request meant, have a fresh reader (a subagent with no context) read the draft and point out unclear words before sending.

## 4. Keeping the answer

An answer that settles something is written to `decisions/` in the same turn: the person's words, what it applies to (files, a command, or `"**"` for the whole problem), and the decision it replaces. `applies_to` reaches as far as the person's words do and no further: an answer about one case is not a rule for every case. When the answer is only a letter or a "yes", save the option it stands for with it, and say that the proposal was yours. Where the `decision_notice.py` hook is on, an answer that settles nothing gets the line `No decision to save: <reason>`: the hook looks for one of the two, reminds you with the next message when both are missing, and recognizes your question by the `Situation:` line. Keep these two markers as they are in any language, or set your own in `workflow.json`.

An option taken as offered is not the goal; a decision that holds is. When the person adds a condition or answers outside the options, the addition is what the options missed. Save it with the decision and read it in the task retro.
