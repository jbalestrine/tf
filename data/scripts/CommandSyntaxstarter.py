#!/usr/bin/env python3
import sys


def main():
    # 1. Grab any words typed after !command (e.g., !greet Traveler -> "Traveler")
    args = sys.argv[1:]
    target = " ".join(args).strip() if args else "Builder"

    # 2. Do your logic (check files, fetch stats, roll dice, etc.)
    message = f"Echo reporting in for {target}!"

    # 3. Print to stdout (this is what Echo posts back into chat)
    print(message)


if __name__ == "__main__":
    main()
