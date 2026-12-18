"""ASH Owner Portal (P0): separate, loopback-only, read-only ledger viewer.

Deliberately NOT part of the user-facing PWA: it runs as its own process on
its own loopback port, authenticates with a server-side owner token, and
opens the payments database read-only. See docs/OWNER_PORTAL.md.
"""
