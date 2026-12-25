# 3. The check of the plan is code, not another model

Accepted, December 2026.

## The question

A small model makes things up. A common answer is a second prompt in which a model judges the work of the first. Here the
second model would be the same small one.

## Decision

The model gets twelve numbered pieces of evidence and may cite nothing else: the numbers are part of the schema that its
answer is forced into. What it writes in its own words is then checked by code, against the graph:

| What is checked | What happens |
|---|---|
| Every file, function or class that the plan names exists in this commit, or the plan says that it is new | the plan goes back to the model with the exact name |
| Every piece of code marked "most likely to change" has a step | the plan goes back |
| The plan has steps at all | the plan goes back |
| Something that directly uses the edited code was never shown to the model | a warning for the person |
| Something marked "not affected" directly uses the edited code | a warning for the person |
| The ticket or the code contains text that reads like an instruction to the model | a warning for the person |

A plan goes back at most twice. If it still names something that does not exist, the step is taken out of the plan and
shown apart, the brief says that the check still objects, and approving it takes an extra confirmation that is written to
the audit log.

## What this does not do

It checks names and coverage. **It does not check whether the plan is right.** A plan can pass that names only real files
and still fixes the wrong thing. That judgement is left to the person, and the brief is written so that it can be made
quickly.

The demo plants a wrong file name on purpose, so that the check can be seen at work. It says so on the screen, in the
brief and in the trace.
