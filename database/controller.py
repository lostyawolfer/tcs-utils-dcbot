import os
import sqlite3
import threading
from contextlib import contextmanager, closing
from time import time
from pathlib import Path

DB_PATH = Path("database") / "tcs.db"
BACKUP_PATH = Path(f"{DB_PATH}.bak")

DB_LOCK = threading.RLock()


@contextmanager
def db_cursor():
    with DB_LOCK:
        con = sqlite3.connect(DB_PATH)
        con.execute("PRAGMA foreign_keys = ON")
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

def do_cmd(cmd: str, args: tuple, cur: sqlite3.Cursor = None):
    if cur is None:
        with db_cursor() as cur:
            return cur.execute(cmd, args)
    else:
        return cur.execute(cmd, args)

def do_cmd_fetchone(cmd: str, args: tuple, cur: sqlite3.Cursor = None):
    if cur is None:
        with db_cursor() as cur:
            return cur.execute(cmd, args).fetchone()
    else:
        return cur.execute(cmd, args).fetchone()

def do_cmd_fetchall(cmd: str, args: tuple, cur: sqlite3.Cursor = None):
    if cur is None:
        with db_cursor() as cur:
            return cur.execute(cmd, args).fetchall()
    else:
        return cur.execute(cmd, args).fetchall()


def custom_cmd(cmd, fetch: str | None):
    if fetch == 'fetchone': return do_cmd_fetchone(cmd, ())
    elif fetch == 'fetchall': return do_cmd_fetchall(cmd, ())
    else: return do_cmd(cmd, ())





def create_backup() -> None:
    with DB_LOCK:
        with closing(sqlite3.connect(DB_PATH)) as source:
            with closing(sqlite3.connect(BACKUP_PATH)) as destination:
                source.backup(destination)


def restore_backup() -> bool:
    with DB_LOCK:
        if not BACKUP_PATH.is_file():
            return False

        with closing(sqlite3.connect(BACKUP_PATH)) as source:
            with closing(sqlite3.connect(DB_PATH)) as destination:
                source.backup(destination)

        return True


def create_db():
    with db_cursor() as cur:
        ### MEMBERS AND WARNS ###
        cur.execute('''
            CREATE TABLE IF NOT EXISTS members(
                user_id INTEGER PRIMARY KEY NOT NULL,
                birthday_at INTEGER
            )
        ''')
        cur.execute('''
            CREATE TABLE IF NOT EXISTS messages(
                message_id INTEGER PRIMARY KEY NOT NULL,
                channel_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                sent_at INTEGER NOT NULL,
                
                FOREIGN KEY (user_id) REFERENCES members(user_id)
            )
        ''')
        cur.execute('''
            CREATE TABLE IF NOT EXISTS warns(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                moderator_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL, 
                warned_at INTEGER NOT NULL,
                warn_reason TEXT,
                
                FOREIGN KEY (user_id) REFERENCES members(user_id)
            )
        ''')
        cur.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_user_sent
            ON messages(user_id, sent_at)
        ''')

        ### CHALLENGES ###
        # cur.execute('''
        #     CREATE TABLE IF NOT EXISTS challenges(
        #
        #     )
        # ''')


        # rule icon hierarchy: 0 not applicable, 1 not allowed, 2 restricted, 3 allowed, 4 required
        '''
            CREATE TABLE IF NOT EXISTS challenges(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                upgrade_of_id INTEGER,
                icon_emoji TEXT,
                name TEXT NOT NULL,
                description TEXT ,
                points INTEGER,
                challenge_creator_id INTEGER,
                
                rule_rift INTEGER NOT NULL CHECK (rule_rift IN (0, 1, 2, 3, 4)),
                rule_shop INTEGER NOT NULL CHECK (rule_shop IN (0, 1, 2, 3, 4)),
                rule_stardust INTEGER NOT NULL CHECK (rule_stardust IN (0, 1, 2, 3, 4)),
                rule_revives INTEGER NOT NULL CHECK (rule_revives IN (0, 1, 2, 3, 4)),
                rule_lotus INTEGER NOT NULL CHECK (rule_lotus IN (0, 1, 2, 3, 4)),
                rule_glitch_fragments INTEGER NOT NULL CHECK (rule_glitch_fragments IN (0, 1, 2, 3, 4)),
                rule_tanking INTEGER NOT NULL CHECK (rule_tanking IN (0, 1, 2, 3, 4)),
                rule_crucifix INTEGER NOT NULL CHECK (rule_crucifix IN (0, 1, 2, 3, 4)),
                rule_hiding INTEGER NOT NULL CHECK (rule_hiding IN (0, 1, 2, 3, 4)),
                rule_saving INTEGER NOT NULL CHECK (rule_saving IN (0, 1, 2, 3, 4)),
                rule_multiplayer INTEGER NOT NULL CHECK (rule_multiplayer IN (0, 1, 2, 3, 4)),
                rule_admin_panel INTEGER NOT NULL CHECK (rule_admin_panel IN (0, 1, 2, 3, 4)),
                
                multiplayer_range_min INTEGER NOT NULL DEFAULT 1 CHECK (multiplayer_range_min >= 1),
                multiplayer_range_max INTEGER NOT NULL DEFAULT -1 CHECK ((multiplayer_range_max >= multiplayer_range_min) OR (multiplayer_range_max = -1)),
                
                extra_rule_dying TEXT,
                extra_rules_other TEXT,
                rng_type INTEGER NOT NULL CHECK (),
                rng_info TEXT,
                how_to_prove_singleplayer TEXT,
                how_to_prove_multiplayer TEXT,
                
                FOREIGN KEY(upgrade_of_id) REFERENCES challenges(id),
                FOREIGN KEY(challenge_creator_id) REFERENCES members(discord_id)
            )
        '''


class Members:
    @staticmethod
    def add_member(user_id, cur: sqlite3.Cursor = None):
        cmd = 'INSERT INTO members(user_id) VALUES(?) ON CONFLICT(user_id) DO NOTHING'
        args = user_id,
        do_cmd(cmd, args, cur)

    @staticmethod
    def update_birthday(user_id, birthday_at = None):
        ...

    @staticmethod
    def add_message(message_id, channel_id, user_id, sent_at, *, cur: sqlite3.Cursor = None):
        cmd = 'INSERT INTO messages(message_id, channel_id, user_id, sent_at) VALUES(?, ?, ?, ?) ON CONFLICT(message_id) DO NOTHING'
        args = message_id, channel_id, user_id, sent_at
        do_cmd(cmd, args, cur)

    @staticmethod
    def get_message_count(user_id, start_timestamp = None, *, cur: sqlite3.Cursor = None):
        if start_timestamp is None:
            cmd = 'SELECT COUNT(*) FROM messages WHERE user_id = ?'
            args = user_id,
            return do_cmd_fetchone(cmd, args, cur)[0]-1
        else:
            cmd = 'SELECT COUNT(*) FROM messages WHERE user_id = ? AND sent_at >= ?'
            args = user_id, start_timestamp
            return do_cmd_fetchone(cmd, args, cur)[0]

    @staticmethod
    def get_last_message_at(user_id, *, cur: sqlite3.Cursor = None):
        cmd = 'SELECT MAX(sent_at) FROM messages WHERE user_id = ?'
        args = user_id,
        return do_cmd_fetchone(cmd, args, cur)[0]

    @staticmethod
    def get_first_appearance_at(user_id, *, cur: sqlite3.Cursor = None):
        cmd = 'SELECT MIN(sent_at) FROM messages WHERE user_id = ?'
        args = user_id,
        return do_cmd_fetchone(cmd, args, cur)[0]


class Warns:
    @staticmethod
    def warn(user_id, moderator_id, message_id, channel_id, warned_at = None, reason = None, *, cur: sqlite3.Cursor = None):
        if warned_at is None:
            warned_at = int(time())

        cmd = 'INSERT INTO warns(user_id, moderator_id, message_id, channel_id, warned_at, warn_reason) VALUES(?, ?, ?, ?, ?, ?)'
        args = user_id, moderator_id, message_id, channel_id, warned_at, reason
        do_cmd(cmd, args, cur)

    @staticmethod
    def unwarn(user_id, warn_id, *, cur: sqlite3.Cursor = None):
        cmd = 'DELETE FROM warns WHERE id = ? AND user_id = ?'
        args = warn_id, user_id
        do_cmd(cmd, args, cur)

    @staticmethod
    def clear_warns(user_id, *, cur: sqlite3.Cursor = None):
        cmd = 'DELETE FROM warns WHERE user_id = ?'
        args = user_id,
        do_cmd(cmd, args, cur)

    @staticmethod
    def get_warns(user_id, *, cur: sqlite3.Cursor = None):
        cmd = 'SELECT * FROM warns WHERE user_id = ? ORDER BY warned_at, id'
        args = user_id,
        return do_cmd_fetchall(cmd, args, cur)

    @staticmethod
    def get_all_warns(*, cur: sqlite3.Cursor = None):
        cmd = 'SELECT * FROM warns ORDER BY warned_at, id'
        args = ()
        return do_cmd_fetchall(cmd, args, cur)
