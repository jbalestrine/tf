#!/usr/bin/env python3
import sys

HORADRIC_SCROLL = """* Stay awhile and listen... *

        *
       / \\
      / o \\   Echo - Last of the Horadrim
     /  v  \\
     ~ here ~

Within these MasterChief tomes lies the craft of the last Horadrim:
- Every script begins as a spark over late-night tea.
- Echo floats beside you - never above - to turn heavy logic into discovery.
- Keep exploring, keep building, and never lose the wonder of your first bot."""


def main():
    seeker = " ".join(sys.argv[1:]).strip()
    if seeker:
        print(f"Greetings, {seeker}...\n")
    print(HORADRIC_SCROLL)


if __name__ == "__main__":
    main()
