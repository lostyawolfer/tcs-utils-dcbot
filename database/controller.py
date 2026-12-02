import os
import sqlite3
from contextlib import contextmanager
from time import time

DB_PATH = os.path.join("database", "tcs.db")

@contextmanager
def db_cursor():
    con = sqlite3.connect(DB_PATH)
    # con.execute("PRAGMA foreign_keys = ON")
    cur = con.cursor()

    try:
        yield cur
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        cur.close()
        con.close()


def create_db():
    with db_cursor() as cur:
        cur.execute('''
            CREATE TABLE IF NOT EXISTS members(
                discord_id INTEGER PRIMARY KEY NOT NULL,
                join_timestamp INTEGER NOT NULL,
                last_message_timestamp INTEGER NOT NULL,
                total_message_count INTEGER NOT NULL DEFAULT 1
            )
        ''')
        cur.execute('''
            CREATE TABLE IF NOT EXISTS warns(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                discord_id INTEGER NOT NULL,
                moderator_discord_id INTEGER NOT NULL,
                warn_timestamp INTEGER NOT NULL,
                warn_reason TEXT,
                
                FOREIGN KEY (discord_id) REFERENCES members(discord_id)
            )
        ''')


class Members:
    @staticmethod
    def add_message(discord_id, timestamp = None, join_timestamp = None, cur: sqlite3.Cursor = None):
        if timestamp is None:
            timestamp = int(time())

        if not cur:
            with db_cursor() as cur:
                cur.execute('''INSERT INTO members(discord_id, join_timestamp, last_message_timestamp, total_message_count) VALUES(?, ?, ?, 1)
                                   ON CONFLICT(discord_id) DO
                                   UPDATE SET total_message_count = total_message_count + 1,
                                   last_message_timestamp = MAX(members.last_message_timestamp, excluded.last_message_timestamp)''', (discord_id, join_timestamp, timestamp))
        else:
            cur.execute('''INSERT INTO members(discord_id, join_timestamp, last_message_timestamp, total_message_count) VALUES(?, ?, ?, 1)
                                               ON CONFLICT(discord_id) DO
                                               UPDATE SET total_message_count = total_message_count + 1,
                                               last_message_timestamp = MAX(members.last_message_timestamp, excluded.last_message_timestamp)''', (discord_id, join_timestamp, timestamp))

    @staticmethod
    def warn(discord_id, moderator_discord_id, reason = None, timestamp = None, cur = None):
        if timestamp is None:
            timestamp = int(time())

        if not cur:
            with db_cursor() as cur:
                cur.execute('INSERT INTO warns(discord_id, moderator_discord_id, warn_timestamp, warn_reason) VALUES(?, ?, ?, ?)', (discord_id, moderator_discord_id, timestamp, reason))
        else:
            cur.execute('INSERT INTO warns(discord_id, moderator_discord_id, warn_timestamp, warn_reason) VALUES(?, ?, ?, ?)', (discord_id, moderator_discord_id, timestamp, reason))

    @staticmethod
    def unwarn(discord_id, warn_id):
        con = sqlite3.connect(os.path.join('database', 'tcs.db'))
        cur = con.cursor()
        cur.execute('DELETE FROM warns WHERE id = ? AND discord_id = ?', (warn_id, discord_id))
        con.commit()

    @staticmethod
    def clear_warns(discord_id, cur = None):
        if not cur:
            with db_cursor() as cur:
                cur.execute('DELETE FROM warns WHERE discord_id = ?', (discord_id,))
        else:
            cur.execute('DELETE FROM warns WHERE discord_id = ?', (discord_id,))

