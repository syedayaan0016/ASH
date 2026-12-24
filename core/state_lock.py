"""Process-wide lock for ASH conversation state files.

``memory/chat.json`` is written by the assistant and mirrored by the
conversation store. Both (and the server around a chat turn) must use this one
re-entrant lock so a slow turn cannot overwrite a conversation switch.
"""
import threading

LOCK = threading.RLock()
