"""python3 -m speech "In 2026 the WHO paid R2.5bn" [country code]: the words the narrator says, and their sounds."""
import sys

from . import sounds
from .write_out import write_out

home = sys.argv[2] if len(sys.argv) > 2 else None
for line in sys.argv[1].split('\n') if len(sys.argv) > 1 else sys.stdin:
    if line.strip():
        print(write_out(line.strip()), '\n   ', sounds(line.strip(), home=home))
