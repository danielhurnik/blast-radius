# Results

Made by `npm run eval` from the `*.report.json` files in this folder. Do not edit it by hand.
[docs/evals.md](../../docs/evals.md) says how this is measured and what it cannot tell.

Recall at 10 is the share of the files edited by the real change that are among the first ten. A file that is affected by the change but needed no edit counts as a miss.

| Cases from | Cases | Text search | With the graph | Difference (95% interval) | Verdict |
|---|--:|--:|--:|--:|---|
| Hono (commit messages, written after the change) | 60 | 0.632 | 0.668 | +0.037 (+0.002 to +0.076) | no detectable difference |
| Requests (GitHub issues, collected by SWE-bench) | 44 | 0.832 | 0.880 | +0.048 (−0.011 to +0.107) | no detectable difference |
| Flask (GitHub issues, collected by SWE-bench) | 11 | 0.729 | 0.770 | +0.041 (0 to +0.100) | no detectable difference |
| Larkspur Ledger, tickets as somebody would report them (written before the change, by this project) | 20 | 0.667 | 0.614 | −0.054 (−0.172 to +0.026) | no detectable difference |
| Larkspur Ledger, tickets as a developer would write them (written before the change, by this project) | 20 | 0.809 | 0.752 | −0.057 (−0.133 to +0.008) | no detectable difference |

This table is about the question that the evals were made for. The sections below go into detail, and they hold so many comparisons that chance alone would make a few of them look clear.

## Hono

Code and tickets were written by strangers.

- Following the code graph after the text search moved recall at 10 from 0.632 to 0.668. If a coin decided for every case whether the graph helps or hurts, a difference this large would come up 6.2% of the time, so these cases do not show that the graph helps, or that it hurts.
- With 60 cases, a difference below about 0.037 would probably go unnoticed.
- An edited file or something defined in one is named in 25 of 60 tickets. For the rest, recall at 10 goes from 0.538 to 0.592 with the graph: no detectable difference.
- In 56 cases more than one file was edited. From the one with the most changes, the graph leads to 77% of the others, among 15 files on average. As many files with the most similar code contain 58% of them.
- This is the first time that these cases have been scored.

### All cases (60)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.487 | 0.371 | 0.333 | 0.443 | 0.376 |
| vector + graph | 0.525 | 0.379 | 0.333 | 0.440 | 0.399 |
| lexical | 0.665 | 0.592 | 0.583 | 0.680 | 0.601 |
| lexical + graph | 0.732 | 0.623 | 0.583 | 0.678 | 0.634 |
| hybrid | 0.632 | 0.509 | 0.467 | 0.567 | 0.514 |
| hybrid + graph | 0.668 | 0.505 | 0.467 | 0.564 | 0.535 |
| most often changed first | 0.014 | 0.010 | 0.000 | 0.028 | 0.009 |
| random order | 0.018 | 0.009 | 0.005 | 0.022 | 0.011 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | +0.037 | +0.002 to +0.076 | 0.062 | 7 / 51 / 2 | no detectable difference |
| vector | +0.038 | −0.013 to +0.090 | 0.162 | 10 / 46 / 4 | no detectable difference |
| lexical | +0.066 | +0.014 to +0.126 | 0.021 | 12 / 45 / 3 | better |

### Only tickets that do not name an edited file or a symbol in one (35)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.361 | 0.253 | 0.114 | 0.243 | 0.230 |
| vector + graph | 0.406 | 0.225 | 0.114 | 0.239 | 0.255 |
| lexical | 0.648 | 0.557 | 0.457 | 0.563 | 0.543 |
| lexical + graph | 0.675 | 0.557 | 0.457 | 0.561 | 0.557 |
| hybrid | 0.538 | 0.420 | 0.229 | 0.378 | 0.377 |
| hybrid + graph | 0.592 | 0.406 | 0.229 | 0.371 | 0.400 |
| most often changed first | 0.010 | 0.000 | 0.000 | 0.018 | 0.004 |
| random order | 0.018 | 0.009 | 0.005 | 0.020 | 0.011 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | +0.054 | +0.011 to +0.111 | 0.125 | 4 / 31 / 0 | no detectable difference |
| vector | +0.045 | −0.026 to +0.119 | 0.289 | 6 / 27 / 2 | no detectable difference |
| lexical | +0.027 | −0.025 to +0.081 | 0.438 | 4 / 30 / 1 | no detectable difference |

### Only code files (60)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.489 | 0.377 | 0.367 | 0.470 | 0.394 |
| vector + graph | 0.533 | 0.394 | 0.367 | 0.465 | 0.422 |
| lexical | 0.682 | 0.604 | 0.600 | 0.692 | 0.616 |
| lexical + graph | 0.743 | 0.637 | 0.600 | 0.690 | 0.646 |
| hybrid | 0.639 | 0.524 | 0.500 | 0.592 | 0.536 |
| hybrid + graph | 0.682 | 0.520 | 0.500 | 0.589 | 0.560 |
| most often changed first | 0.014 | 0.010 | 0.000 | 0.036 | 0.010 |
| random order | 0.023 | 0.012 | 0.006 | 0.027 | 0.014 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | +0.043 | +0.006 to +0.084 | 0.037 | 8 / 50 / 2 | better |
| vector | +0.045 | −0.009 to +0.099 | 0.114 | 11 / 44 / 5 | no detectable difference |
| lexical | +0.062 | +0.003 to +0.126 | 0.055 | 12 / 44 / 4 | no detectable difference |

### Where misses come from

Cases with an edited file among the ten files from which the graph walk starts: hybrid 78%, vector 67%, lexical 85%.

If one right file were known, in the 56 cases with more than one:

| Looking at | Leads to this share of the other edited files | Files looked at |
|---|--:|--:|
| files that use it, two steps | 5% | 3 |
| files it uses, two steps | 73% | 12 |
| both | 77% | 15 |
| as many files with the most similar code | 58% | 15 |
| files in the same folder | 79% | 10 |

- 60 cases, tickets: commit messages, written after the change.
- 557 indexed files on average, 2.8 of them edited.
- The parser could tie 73% of all calls and references to their target.
- Parameters `065b1965c990`, nomic-embed-text `0a109f422b47`, code `1e97780765a1`, measured 25 December 2026.
- Left out by the rules: a release or version bump (23), fewer than 5 words that say something (18), no existing code file edited (5), not exactly one parent (4), a revert (1).

## Requests

Code and tickets were written by strangers.

- Following the code graph after the text search moved recall at 10 from 0.832 to 0.880. The 95% interval of the difference, −0.011 to +0.107, contains zero, so these cases do not show that the graph helps, or that it hurts.
- With 44 cases, a difference below about 0.059 would probably go unnoticed.
- An edited file or something defined in one is named in 37 of 44 tickets. For the rest, recall at 10 goes from 0.786 to 0.857 with the graph: no detectable difference.
- In 43 cases more than one file was edited. From the one with the most changes, the graph leads to 96% of the others, among 22 files on average. As many files with the most similar code contain 93% of them.
- This is the first time that these cases have been scored.

### All cases (44)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.809 | 0.651 | 0.545 | 0.689 | 0.625 |
| vector + graph | 0.786 | 0.595 | 0.545 | 0.683 | 0.612 |
| lexical | 0.693 | 0.492 | 0.273 | 0.474 | 0.466 |
| lexical + graph | 0.734 | 0.520 | 0.273 | 0.464 | 0.488 |
| hybrid | 0.832 | 0.611 | 0.500 | 0.667 | 0.628 |
| hybrid + graph | 0.880 | 0.659 | 0.500 | 0.664 | 0.661 |
| most often changed first | 0.813 | 0.781 | 0.409 | 0.673 | 0.664 |
| random order | 0.088 | 0.045 | 0.022 | 0.083 | 0.052 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | +0.048 | −0.011 to +0.107 | 0.152 | 8 / 34 / 2 | no detectable difference |
| vector | −0.022 | −0.091 to +0.042 | 0.544 | 6 / 31 / 7 | no detectable difference |
| lexical | +0.041 | −0.027 to +0.108 | 0.248 | 8 / 32 / 4 | no detectable difference |

### Only tickets that do not name an edited file or a symbol in one (7)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.643 | 0.500 | 0.286 | 0.407 | 0.410 |
| vector + graph | 0.714 | 0.500 | 0.286 | 0.414 | 0.460 |
| lexical | 0.714 | 0.500 | 0.286 | 0.466 | 0.483 |
| lexical + graph | 0.643 | 0.571 | 0.286 | 0.455 | 0.470 |
| hybrid | 0.786 | 0.571 | 0.286 | 0.499 | 0.512 |
| hybrid + graph | 0.857 | 0.571 | 0.286 | 0.484 | 0.566 |
| most often changed first | 0.714 | 0.714 | 0.143 | 0.512 | 0.492 |
| random order | 0.083 | 0.042 | 0.017 | 0.068 | 0.046 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | +0.071 | 0 to +0.214 | 1.000 | 1 / 6 / 0 | no detectable difference |
| vector | +0.071 | 0 to +0.214 | 1.000 | 1 / 6 / 0 | no detectable difference |
| lexical | −0.071 | −0.214 to 0 | 1.000 | 0 / 6 / 1 | no detectable difference |

### Only code files (44)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.918 | 0.728 | 0.659 | 0.777 | 0.732 |
| vector + graph | 0.861 | 0.633 | 0.659 | 0.765 | 0.689 |
| lexical | 0.885 | 0.704 | 0.477 | 0.657 | 0.665 |
| lexical + graph | 0.806 | 0.672 | 0.477 | 0.634 | 0.619 |
| hybrid | 0.916 | 0.807 | 0.750 | 0.843 | 0.780 |
| hybrid + graph | 0.908 | 0.756 | 0.750 | 0.827 | 0.766 |
| most often changed first | 0.884 | 0.792 | 0.409 | 0.681 | 0.709 |
| random order | 0.146 | 0.075 | 0.036 | 0.124 | 0.086 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.008 | −0.057 to +0.042 | 0.812 | 3 / 38 / 3 | no detectable difference |
| vector | −0.057 | −0.119 to +0.002 | 0.070 | 2 / 34 / 8 | no detectable difference |
| lexical | −0.080 | −0.152 to −0.011 | 0.037 | 3 / 31 / 10 | worse |

### Where misses come from

Cases with an edited file among the ten files from which the graph walk starts: hybrid 100%, vector 95%, lexical 95%.

If one right file were known, in the 43 cases with more than one:

| Looking at | Leads to this share of the other edited files | Files looked at |
|---|--:|--:|
| files that use it, two steps | 16% | 2 |
| files it uses, two steps | 79% | 21 |
| both | 96% | 22 |
| as many files with the most similar code | 93% | 22 |
| files in the same folder | 5% | 11 |

- 44 cases, tickets: GitHub issues, collected by SWE-bench.
- 119 indexed files on average, 2.6 of them edited.
- The parser could tie 87% of all calls and references to their target.
- Parameters `065b1965c990`, nomic-embed-text `0a109f422b47`, code `1e97780765a1`, measured 25 December 2026.

## Flask

Code and tickets were written by strangers.

- Following the code graph after the text search moved recall at 10 from 0.729 to 0.770. The 95% interval of the difference, 0 to +0.100, contains zero, so these cases do not show that the graph helps, or that it hurts.
- With 11 cases, a difference below about 0.05 would probably go unnoticed.
- Every ticket names an edited file or something defined in one, so these cases say nothing about tickets that do not.
- In 11 cases more than one file was edited. From the one with the most changes, the graph leads to 95% of the others, among 26 files on average. As many files with the most similar code contain 98% of them.
- This is the first time that these cases have been scored.

### All cases (11)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.833 | 0.608 | 0.545 | 0.700 | 0.643 |
| vector + graph | 0.818 | 0.683 | 0.545 | 0.702 | 0.673 |
| lexical | 0.624 | 0.488 | 0.818 | 0.838 | 0.603 |
| lexical + graph | 0.706 | 0.624 | 0.818 | 0.838 | 0.666 |
| hybrid | 0.729 | 0.620 | 0.636 | 0.768 | 0.632 |
| hybrid + graph | 0.770 | 0.688 | 0.636 | 0.765 | 0.680 |
| most often changed first | 0.053 | 0.000 | 0.000 | 0.071 | 0.026 |
| random order | 0.043 | 0.022 | 0.012 | 0.049 | 0.027 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | +0.041 | 0 to +0.100 | 0.500 | 2 / 9 / 0 | no detectable difference |
| vector | −0.015 | −0.136 to +0.091 | 1.000 | 1 / 9 / 1 | no detectable difference |
| lexical | +0.082 | 0 to +0.200 | 0.500 | 2 / 9 / 0 | no detectable difference |

### Only code files (11)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.909 | 0.815 | 0.636 | 0.780 | 0.759 |
| vector + graph | 0.864 | 0.752 | 0.636 | 0.768 | 0.745 |
| lexical | 0.820 | 0.624 | 0.818 | 0.871 | 0.747 |
| lexical + graph | 0.770 | 0.688 | 0.818 | 0.852 | 0.724 |
| hybrid | 0.873 | 0.752 | 0.727 | 0.864 | 0.778 |
| hybrid + graph | 0.770 | 0.729 | 0.727 | 0.841 | 0.746 |
| most often changed first | 0.547 | 0.212 | 0.000 | 0.190 | 0.269 |
| random order | 0.130 | 0.065 | 0.036 | 0.125 | 0.080 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.103 | −0.242 to +0.018 | 0.250 | 1 / 7 / 3 | no detectable difference |
| vector | −0.045 | −0.136 to 0 | 1.000 | 0 / 10 / 1 | no detectable difference |
| lexical | −0.050 | −0.159 to +0.036 | 0.500 | 1 / 8 / 2 | no detectable difference |

### Where misses come from

Cases with an edited file among the ten files from which the graph walk starts: hybrid 100%, vector 100%, lexical 91%.

If one right file were known, in the 11 cases with more than one:

| Looking at | Leads to this share of the other edited files | Files looked at |
|---|--:|--:|
| files that use it, two steps | 36% | 14 |
| files it uses, two steps | 65% | 17 |
| both | 95% | 26 |
| as many files with the most similar code | 98% | 26 |
| files in the same folder | 17% | 19 |

- 11 cases, tickets: GitHub issues, collected by SWE-bench.
- 231 indexed files on average, 2.7 of them edited.
- The parser could tie 67% of all calls and references to their target.
- Parameters `065b1965c990`, nomic-embed-text `0a109f422b47`, code `1e97780765a1`, measured 25 December 2026.

## Larkspur Ledger, tickets as somebody would report them

This project wrote the code and the tickets itself. This is a regression test and no evidence of quality.

- Following the code graph after the text search moved recall at 10 from 0.667 to 0.614. The 95% interval of the difference, −0.172 to +0.026, contains zero, so these cases do not show that the graph helps, or that it hurts.
- With 20 cases, a difference below about 0.099 would probably go unnoticed.
- An edited file or something defined in one is named in 9 of 20 tickets. For the rest, recall at 10 goes from 0.674 to 0.606 with the graph: no detectable difference.
- In 15 cases more than one file was edited. From the one with the most changes, the graph leads to 48% of the others, among 24 files on average. As many files with the most similar code contain 38% of them.
- This is the first time that these cases have been scored.

### All cases (20)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.412 | 0.287 | 0.300 | 0.448 | 0.336 |
| vector + graph | 0.351 | 0.290 | 0.300 | 0.447 | 0.321 |
| lexical | 0.608 | 0.460 | 0.400 | 0.574 | 0.466 |
| lexical + graph | 0.581 | 0.485 | 0.400 | 0.570 | 0.457 |
| hybrid | 0.667 | 0.367 | 0.400 | 0.542 | 0.453 |
| hybrid + graph | 0.614 | 0.367 | 0.400 | 0.534 | 0.434 |
| most often changed first | 0.185 | 0.165 | 0.150 | 0.271 | 0.166 |
| random order | 0.082 | 0.048 | 0.034 | 0.113 | 0.056 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.054 | −0.172 to +0.026 | 0.438 | 2 / 14 / 4 | no detectable difference |
| vector | −0.062 | −0.205 to +0.054 | 0.422 | 3 / 13 / 4 | no detectable difference |
| lexical | −0.028 | −0.094 to +0.025 | 0.500 | 2 / 16 / 2 | no detectable difference |

### Only tickets that do not name an edited file or a symbol in one (11)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.255 | 0.145 | 0.182 | 0.281 | 0.193 |
| vector + graph | 0.232 | 0.168 | 0.182 | 0.275 | 0.202 |
| lexical | 0.619 | 0.509 | 0.273 | 0.486 | 0.432 |
| lexical + graph | 0.598 | 0.509 | 0.273 | 0.478 | 0.430 |
| hybrid | 0.674 | 0.218 | 0.182 | 0.347 | 0.342 |
| hybrid + graph | 0.606 | 0.255 | 0.182 | 0.332 | 0.325 |
| most often changed first | 0.045 | 0.036 | 0.000 | 0.102 | 0.040 |
| random order | 0.082 | 0.045 | 0.022 | 0.080 | 0.048 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.068 | −0.273 to +0.068 | 1.000 | 1 / 9 / 1 | no detectable difference |
| vector | −0.023 | −0.250 to +0.159 | 1.000 | 2 / 8 / 1 | no detectable difference |
| lexical | −0.020 | −0.126 to +0.056 | 1.000 | 2 / 8 / 1 | no detectable difference |

### Only code files (19)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.554 | 0.359 | 0.316 | 0.520 | 0.429 |
| vector + graph | 0.522 | 0.366 | 0.316 | 0.524 | 0.431 |
| lexical | 0.751 | 0.543 | 0.421 | 0.638 | 0.569 |
| lexical + graph | 0.723 | 0.564 | 0.421 | 0.612 | 0.552 |
| hybrid | 0.804 | 0.527 | 0.421 | 0.620 | 0.570 |
| hybrid + graph | 0.729 | 0.466 | 0.421 | 0.605 | 0.531 |
| most often changed first | 0.276 | 0.151 | 0.263 | 0.337 | 0.219 |
| random order | 0.102 | 0.054 | 0.032 | 0.110 | 0.064 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.075 | −0.209 to +0.039 | 0.375 | 1 / 13 / 5 | no detectable difference |
| vector | −0.032 | −0.168 to +0.073 | 0.734 | 3 / 12 / 4 | no detectable difference |
| lexical | −0.028 | −0.075 to +0.013 | 0.250 | 1 / 15 / 3 | no detectable difference |

### Where misses come from

Cases with an edited file among the ten files from which the graph walk starts: hybrid 95%, vector 70%, lexical 95%.

If one right file were known, in the 15 cases with more than one:

| Looking at | Leads to this share of the other edited files | Files looked at |
|---|--:|--:|
| files that use it, two steps | 13% | 4 |
| files it uses, two steps | 35% | 20 |
| both | 48% | 24 |
| as many files with the most similar code | 38% | 24 |
| files in the same folder | 3% | 10 |

- 20 cases, tickets: written before the change, by this project.
- 122 indexed files on average, 4.2 of them edited.
- The parser could tie 95% of all calls and references to their target.
- Parameters `065b1965c990`, nomic-embed-text `0a109f422b47`, code `1e97780765a1`, measured 25 December 2026.

## Larkspur Ledger, tickets as a developer would write them

This project wrote the code and the tickets itself. This is a regression test and no evidence of quality.

- Following the code graph after the text search moved recall at 10 from 0.809 to 0.752. The 95% interval of the difference, −0.133 to +0.008, contains zero, so these cases do not show that the graph helps, or that it hurts.
- With 20 cases, a difference below about 0.071 would probably go unnoticed.
- An edited file or something defined in one is named in 14 of 20 tickets. For the rest, recall at 10 goes from 0.917 to 0.917 with the graph: no detectable difference.
- In 15 cases more than one file was edited. From the one with the most changes, the graph leads to 48% of the others, among 24 files on average. As many files with the most similar code contain 38% of them.
- This is the first time that these cases have been scored.

### All cases (20)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.660 | 0.555 | 0.650 | 0.776 | 0.596 |
| vector + graph | 0.705 | 0.537 | 0.650 | 0.777 | 0.614 |
| lexical | 0.782 | 0.682 | 0.750 | 0.840 | 0.733 |
| lexical + graph | 0.775 | 0.672 | 0.750 | 0.842 | 0.724 |
| hybrid | 0.809 | 0.688 | 0.600 | 0.779 | 0.696 |
| hybrid + graph | 0.752 | 0.700 | 0.600 | 0.775 | 0.670 |
| most often changed first | 0.185 | 0.165 | 0.150 | 0.271 | 0.166 |
| random order | 0.082 | 0.048 | 0.034 | 0.113 | 0.056 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.057 | −0.133 to +0.008 | 0.188 | 1 / 14 / 5 | no detectable difference |
| vector | +0.045 | −0.108 to +0.196 | 0.609 | 5 / 12 / 3 | no detectable difference |
| lexical | −0.007 | −0.043 to +0.029 | 1.000 | 1 / 17 / 2 | no detectable difference |

### Only tickets that do not name an edited file or a symbol in one (6)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.750 | 0.600 | 0.500 | 0.616 | 0.584 |
| vector + graph | 0.778 | 0.567 | 0.500 | 0.617 | 0.597 |
| lexical | 0.944 | 0.900 | 1.000 | 1.000 | 0.948 |
| lexical + graph | 0.944 | 0.900 | 1.000 | 1.000 | 0.946 |
| hybrid | 0.917 | 0.933 | 0.667 | 0.792 | 0.779 |
| hybrid + graph | 0.917 | 0.933 | 0.667 | 0.792 | 0.784 |
| most often changed first | 0.056 | 0.067 | 0.167 | 0.186 | 0.082 |
| random order | 0.082 | 0.042 | 0.015 | 0.057 | 0.042 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | 0 | 0 to 0 | 1.000 | 0 / 6 / 0 | no detectable difference |
| vector | +0.028 | −0.472 to +0.500 | 1.000 | 2 / 3 / 1 | no detectable difference |
| lexical | 0 | 0 to 0 | 1.000 | 0 / 6 / 0 | no detectable difference |

### Only code files (19)

| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |
|---|--:|--:|--:|--:|--:|
| vector | 0.829 | 0.590 | 0.684 | 0.804 | 0.685 |
| vector + graph | 0.845 | 0.597 | 0.684 | 0.802 | 0.697 |
| lexical | 0.878 | 0.704 | 0.684 | 0.804 | 0.759 |
| lexical + graph | 0.853 | 0.717 | 0.684 | 0.813 | 0.744 |
| hybrid | 0.909 | 0.732 | 0.632 | 0.803 | 0.758 |
| hybrid + graph | 0.864 | 0.739 | 0.632 | 0.794 | 0.738 |
| most often changed first | 0.276 | 0.151 | 0.263 | 0.337 | 0.219 |
| random order | 0.102 | 0.054 | 0.032 | 0.110 | 0.064 |

| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |
|---|--:|--:|--:|--:|---|
| hybrid | −0.045 | −0.105 to 0 | 0.250 | 0 / 16 / 3 | no detectable difference |
| vector | +0.016 | −0.012 to +0.053 | 0.500 | 2 / 16 / 1 | no detectable difference |
| lexical | −0.025 | −0.091 to +0.026 | 0.750 | 1 / 16 / 2 | no detectable difference |

### Where misses come from

Cases with an edited file among the ten files from which the graph walk starts: hybrid 100%, vector 95%, lexical 95%.

If one right file were known, in the 15 cases with more than one:

| Looking at | Leads to this share of the other edited files | Files looked at |
|---|--:|--:|
| files that use it, two steps | 13% | 4 |
| files it uses, two steps | 35% | 20 |
| both | 48% | 24 |
| as many files with the most similar code | 38% | 24 |
| files in the same folder | 3% | 10 |

- 20 cases, tickets: written before the change, by this project.
- 122 indexed files on average, 4.2 of them edited.
- The parser could tie 95% of all calls and references to their target.
- Parameters `065b1965c990`, nomic-embed-text `0a109f422b47`, code `1e97780765a1`, measured 25 December 2026.
