"""How the demo runner identifies itself. Kept apart from the web framework, because the runner does not need it."""

HEADER = "x-blast-autopilot"
VARIABLE = "BLAST_AUTOPILOT_TOKEN"
"""Environment variable in which the demo command hands the token to the API it starts."""
