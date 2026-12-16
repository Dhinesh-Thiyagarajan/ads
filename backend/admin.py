"""Admin tasks.

Create or promote a platform admin and print a one-time link to set their password:
    python -m backend.admin --email you@yourco.com --name "Your Name"

Re-encrypt every stored token with the current TOKEN_ENCRYPTION_KEY, after moving the old key
to TOKEN_ENCRYPTION_OLD_KEYS. Remove the old key once this has run:
    python -m backend.admin --rotate-keys
"""

import argparse

from . import core
from .schemas import Login


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email")
    parser.add_argument("--name")
    parser.add_argument("--rotate-keys", action="store_true")
    args = parser.parse_args()
    core.validate_runtime()
    core.migrate()
    if args.rotate_keys:
        print(f"Re-encrypted {rotate_keys()} stored values with the current key.")
        return
    if not args.email or not args.name:
        parser.error("--email and --name are required")
    email = Login.valid_email(args.email)
    with core.db() as conn:
        user, link = core.invite_user(conn, email, args.name.strip(), None)
        conn.execute("UPDATE users SET is_admin=true WHERE id=%s", (user["id"],))
        if not link:
            link = core.access_link(conn, user["id"], "reset" if user["activated_at"] else "invite")
    print(f"{email} is an admin. Open this link within "
          f"{f'{core.INVITE_DAYS} days' if link['purpose'] == 'invite' else f'{core.RESET_HOURS} hours'} "
          f"to set the password (it works once):\n{link['url']}")


# Every column that holds an encrypted value.
ENCRYPTED = (("accounts", ("token", "refresh_token")), ("ad_accounts", ("token", "refresh_token")),
             ("users", ("totp_secret",)), ("oauth_choices", ("encrypted",)))


def rotate_keys():
    cipher, count = core.cipher(), 0
    with core.db() as conn:
        for table, columns in ENCRYPTED:
            for column in columns:
                rows = conn.execute(f"SELECT id,{column} AS value FROM {table} WHERE {column} IS NOT NULL FOR UPDATE").fetchall()
                for row in rows:
                    conn.execute(f"UPDATE {table} SET {column}=%s WHERE id=%s",
                                 (cipher.rotate(row["value"].encode()).decode(), row["id"]))
                    count += 1
    return count


if __name__ == "__main__":
    main()
