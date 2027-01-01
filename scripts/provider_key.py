"""Install an optional provider key outside the repository."""

import getpass
import os
import re
import sys
from pathlib import Path

if __name__ == "__main__":
    if not sys.stdin.isatty():
        sys.exit("Use an interactive Terminal.")
    secret = getpass.getpass("SerpApi Free key (hidden): ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{24,128}", secret):
        sys.exit("Invalid format. No changes made.")
    root = Path.home() / ".config/merchant-review"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root / "serpapi", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as handle:
        os.fchmod(fd, 0o600)
        handle.write(secret)
    print("Saved. Restart the dashboard or set MERCHANT_SERPAPI_FREE=1 for the CLI.")
