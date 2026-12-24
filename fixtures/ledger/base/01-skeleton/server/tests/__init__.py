import sys
from pathlib import Path

# From the repository root neither the package nor helpers would be found.
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
