"""Create API keys. Only the SHA-256 hash goes into the organizations file; the key itself is
shown once.

    python -m gateway.keys new
"""

import hashlib
import secrets
import sys


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def new_key():
    return "gw_" + secrets.token_urlsafe(32)


if __name__ == "__main__":
    if sys.argv[1:] != ["new"]:
        sys.exit("usage: python -m gateway.keys new")
    k = new_key()
    print(f"key (give to the client, shown once): {k}\nsha256 (put in organizations.json): {hash_key(k)}")
