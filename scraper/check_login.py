"""
Check whether a BDUSS logs in to Tieba.

Usage:
  python -u check_login.py < bduss.txt

Reads the BDUSS from the first line of stdin (never from the command line, where
other processes could see it) and prints one line:

  RESULT {"status": "ok" | "invalid" | "rate_limited" | "network", "user": ..., "detail": ...}

Used by the desktop app to validate a login before saving it.
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from backup_lib import check_bduss


def main():
    bduss = sys.stdin.readline().strip()
    result = asyncio.run(check_bduss(bduss))
    print("RESULT " + json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
