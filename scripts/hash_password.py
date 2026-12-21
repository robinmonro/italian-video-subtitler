"""Print an argon2id hash for APP_PASSWORD_HASH and a fresh SESSION_SECRET suggestion.

Usage: python scripts/hash_password.py   (prompts; the password is never echoed or stored)
"""

from __future__ import annotations

import getpass
import secrets
import sys

from argon2 import PasswordHasher


def main() -> int:
    password = getpass.getpass("Shared password: ")
    if len(password) < 8:
        print("Use at least 8 characters.", file=sys.stderr)
        return 1
    if getpass.getpass("Repeat: ") != password:
        print("Passwords do not match.", file=sys.stderr)
        return 1
    print(f"APP_PASSWORD_HASH={PasswordHasher().hash(password)}")
    print(f"SESSION_SECRET={secrets.token_urlsafe(48)}")
    print("Set both as Railway variables. Changing SESSION_SECRET logs everyone out.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
