import os
import sqlite3
import threading
from contextlib import contextmanager, closing
from collections.abc import Iterable
from time import time
from pathlib import Path

DB_PATH = Path("database") / "tcs.db"
BACKUP_PATH = Path(f"{DB_PATH}.bak")

DB_LOCK = threading.RLock()


@contextmanager
def db_cursor():
    with DB_LOCK:
        con = sqlite3.connect(DB_PATH)
        con.row_factory = sqlite3.Row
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


def custom_cmd(cmd: str, fetch: str | None = None):
    if fetch == "fetchone":
        row = do_cmd_fetchone(cmd, ())
        return dict(row) if row is not None else None

    if fetch == "fetchall":
        rows = do_cmd_fetchall(cmd, ())
        return [dict(row) for row in rows]

    return do_cmd(cmd, ())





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
                birthday_at INTEGER,
                timezone INTEGER CHECK (timezone >= -12 AND timezone <= 12),
                worn_badge_id INTEGER,
                
                FOREIGN KEY (worn_badge_id) REFERENCES challenges(id) ON DELETE SET NULL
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
                
                FOREIGN KEY (user_id) REFERENCES members(user_id),
                FOREIGN KEY (moderator_id) REFERENCES members(user_id)
            )
        ''')
        cur.execute('''
            CREATE INDEX IF NOT EXISTS idx_messages_user_sent
            ON messages(user_id, sent_at)
        ''')

        ### CHALLENGES ###
        # rule icon hierarchy: -1 not set, 0 not applicable, 1 not allowed, 2 restricted, 3 allowed, 4 required
        # challenge types: 0 joke badge, 1 official, 2 custom, 3 giveaway badge, -1 legacy badge, -2 test badge
        cur.execute('''
            CREATE TABLE IF NOT EXISTS challenges(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                upgrade_of_id INTEGER,
                challenge_type INTEGER NOT NULL CHECK (challenge_type IN (-2, -1, 0, 1, 2, 3)),
                
                linked_channel_id INTEGER,
                linked_channel_message_id_1 INTEGER,
                linked_channel_message_id_2 INTEGER,
                linked_channel_message_id_3 INTEGER,
                linked_channel_message_id_4 INTEGER,
                linked_channel_message_id_5 INTEGER,
                linked_channel_message_id_6 INTEGER,

                name TEXT NOT NULL UNIQUE CHECK (length(name) <= 26),
                description TEXT NOT NULL,
                points INTEGER NOT NULL,

                challenge_creator TEXT,

                rule_rift INTEGER NOT NULL DEFAULT -1 CHECK (rule_rift IN (-1, 0, 1, 2, 3, 4)),
                rule_shop INTEGER NOT NULL DEFAULT -1 CHECK (rule_shop IN (-1, 0, 1, 2, 3, 4)),
                rule_stardust INTEGER NOT NULL DEFAULT -1 CHECK (rule_stardust IN (-1, 0, 1, 2, 3, 4)),
                rule_revives INTEGER NOT NULL DEFAULT -1 CHECK (rule_revives IN (-1, 0, 1, 2, 3, 4)),
                rule_lotus INTEGER NOT NULL DEFAULT -1 CHECK (rule_lotus IN (-1, 0, 1, 2, 3, 4)),
                rule_glitch_fragments INTEGER NOT NULL DEFAULT -1 CHECK (rule_glitch_fragments IN (-1, 0, 1, 2, 3, 4)),
                rule_tanking INTEGER NOT NULL DEFAULT -1 CHECK (rule_tanking IN (-1, 0, 1, 2, 3, 4)),
                rule_crucifix INTEGER NOT NULL DEFAULT -1 CHECK (rule_crucifix IN (-1, 0, 1, 2, 3, 4)),
                rule_saving INTEGER NOT NULL DEFAULT -1 CHECK (rule_saving IN (-1, 0, 1, 2, 3, 4)),
                rule_multiplayer INTEGER NOT NULL DEFAULT -1 CHECK (rule_multiplayer IN (-1, 0, 1, 2, 3, 4)),
                rule_admin_panel INTEGER NOT NULL DEFAULT -1 CHECK (rule_admin_panel IN (-1, 0, 1, 2, 3, 4)),

                multiplayer_range_min INTEGER NOT NULL DEFAULT 1 CHECK (multiplayer_range_min >= 1),
                multiplayer_range_max INTEGER NOT NULL DEFAULT -1 CHECK ((multiplayer_range_max >= multiplayer_range_min) OR (multiplayer_range_max = -1)),

                extra_rule_dying TEXT NOT NULL DEFAULT '-# <:plain_multiplayer:1454944625050521610> one person dying invalidates **only their own run**',
                extra_rules_other TEXT,
                rng_type INTEGER NOT NULL DEFAULT -1 CHECK (rng_type IN (-1, 0, 1, 2, 3, 4, 5)),
                rng_info TEXT,

                how_to_prove_singleplayer TEXT NOT NULL DEFAULT 'requires a full recording of the run',
                how_to_prove_multiplayer TEXT NOT NULL DEFAULT 'requires a full recording of the run from **__everyone who wants to get the badge__** *(dead people may not submit their points of view)*',
                
                is_unobtainable INTEGER NOT NULL DEFAULT FALSE,
                special_notice TEXT,

                FOREIGN KEY(upgrade_of_id) REFERENCES challenges(id)
            )
        ''')
        cur.execute('''
            CREATE TABLE IF NOT EXISTS completions_temp(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                challenge_id INTEGER NOT NULL,
                is_first_victory INTEGER DEFAULT FALSE,
                
                FOREIGN KEY(user_id) REFERENCES members(user_id),
                FOREIGN KEY(challenge_id) REFERENCES challenges(id) ON DELETE CASCADE,
                CONSTRAINT uq_completion UNIQUE (user_id, challenge_id)
            )
        ''')
        cur.execute('''
            CREATE TABLE IF NOT EXISTS challenge_relations(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                parent_id INTEGER NOT NULL,
                child_id INTEGER NOT NULL,
                
                FOREIGN KEY(parent_id) REFERENCES challenges(id) ON DELETE CASCADE,
                FOREIGN KEY(child_id) REFERENCES challenges(id) ON DELETE CASCADE,
                CONSTRAINT uq_relation UNIQUE (parent_id, child_id)
            )
        ''')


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
            cmd = 'SELECT COUNT(*) FROM messages WHERE user_id = ? AND channel_id != 0'
            args = user_id,
        else:
            cmd = 'SELECT COUNT(*) FROM messages WHERE user_id = ? AND channel_id != 0 AND sent_at >= ?'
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

##################################################################

from collections.abc import Collection


class Challenges:
    # Every column except id. Used to prevent arbitrary column names from
    # being interpolated into INSERT/UPDATE statements.
    _FIELDS = frozenset(
        {
            "upgrade_of_id",
            "challenge_type",
            "linked_channel_id",
            "linked_channel_message_id_1",
            "linked_channel_message_id_2",
            "linked_channel_message_id_3",
            "linked_channel_message_id_4",
            "linked_channel_message_id_5",
            "linked_channel_message_id_6",
            "name",
            "description",
            "points",
            "challenge_creator",
            "rule_rift",
            "rule_shop",
            "rule_stardust",
            "rule_revives",
            "rule_lotus",
            "rule_glitch_fragments",
            "rule_tanking",
            "rule_crucifix",
            "rule_saving",
            "rule_multiplayer",
            "rule_admin_panel",
            "multiplayer_range_min",
            "multiplayer_range_max",
            "extra_rule_dying",
            "extra_rules_other",
            "rng_type",
            "rng_info",
            "how_to_prove_singleplayer",
            "how_to_prove_multiplayer",
            "is_unobtainable",
            "special_notice"
        }
    )

    @staticmethod
    def _check_fields(fields: dict) -> None:
        unknown = fields.keys() - Challenges._FIELDS
        if unknown:
            names = ", ".join(sorted(unknown))
            raise ValueError(f"Unknown challenge fields: {names}")

    @classmethod
    def create(cls, name: str, description: str, points: int, challenge_type: int, *, cur: sqlite3.Cursor | None = None, **fields) -> int:
        values = {
            "challenge_type": challenge_type,
            "name": name,
            "description": description,
            "points": points,
            **fields,
        }
        cls._check_fields(values)

        def execute(active_cur: sqlite3.Cursor) -> int:
            creator_id = values.get("challenge_creator_id")
            if creator_id is not None:
                # Satisfy the creator foreign key in the same transaction.
                Members.add_member(creator_id, cur=active_cur)

            columns = ", ".join(values)
            placeholders = ", ".join("?" for _ in values)
            cmd = f"INSERT INTO challenges({columns}) VALUES({placeholders})"
            result = do_cmd(cmd, tuple(values.values()), active_cur)
            return int(result.lastrowid)

        if cur is not None:
            return execute(cur)

        with db_cursor() as new_cur:
            return execute(new_cur)

    @classmethod
    def update(cls, challenge_id: int, *, cur: sqlite3.Cursor | None = None, **fields) -> bool:
        """Update supplied fields. Return whether the challenge exists."""
        if not fields:
            return cls.get(challenge_id, cur=cur) is not None

        cls._check_fields(fields)

        assignments = ", ".join(f"{column} = ?" for column in fields)
        args = (*fields.values(), challenge_id)
        cmd = f"UPDATE challenges SET {assignments} WHERE id = ?"

        def execute(active_cur: sqlite3.Cursor) -> bool:
            creator_id = fields.get("challenge_creator_id")
            if creator_id is not None:
                Members.add_member(creator_id, cur=active_cur)

            return do_cmd(cmd, args, active_cur).rowcount > 0

        if cur is not None:
            return execute(cur)

        with db_cursor() as new_cur:
            return execute(new_cur)

    @staticmethod
    def get(challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> dict | None:
        """Return the complete challenge row, or None."""
        row = do_cmd_fetchone("SELECT * FROM challenges WHERE id = ?", (challenge_id,), cur)
        return dict(row) if row is not None else None

    @staticmethod
    def get_by_name(name: str, *, cur: sqlite3.Cursor | None = None) -> dict | None:
        """Case-insensitive lookup, useful when migrating from role names."""
        row = do_cmd_fetchone(
            """
            SELECT *
            FROM challenges
            WHERE name COLLATE NOCASE = ?
            ORDER BY id
            LIMIT 1
            """,
            (name,),
            cur,
        )
        return dict(row) if row is not None else None

    @staticmethod
    def get_all(*, challenge_types: Collection[int] | None = None, include_unobtainable: bool = True, cur: sqlite3.Cursor | None = None) -> list[dict]:
        """Return challenges ordered by category, difficulty, and name."""
        where = []
        args = []

        if not include_unobtainable:
            where.append("is_unobtainable = 0")

        if challenge_types is not None:
            types = tuple(challenge_types)
            if not types:
                return []

            placeholders = ", ".join("?" for _ in types)
            where.append(f"challenge_type IN ({placeholders})")
            args.extend(types)

        cmd = "SELECT * FROM challenges"
        if where:
            cmd += " WHERE " + " AND ".join(where)

        cmd += """
            ORDER BY
                CASE challenge_type
                    WHEN 1 THEN 0
                    WHEN 2 THEN 1
                    WHEN 0 THEN 2
                    ELSE 3
                END,
                points DESC,
                name COLLATE NOCASE,
                id
        """

        rows = do_cmd_fetchall(cmd, tuple(args), cur)
        return [dict(row) for row in rows]

    @staticmethod
    def get_verification_choices(*, cur: sqlite3.Cursor | None = None) -> dict[str, list[dict]]:
        """Return obtainable official, custom, and joke challenges.

        Legacy and test badges are intentionally excluded. Test badges can
        still be retrieved explicitly with get_all(challenge_types=(-2,)).
        """
        choices: dict[str, list[dict]] = {"official": [], "custom": [], "joke": []}
        categories = {1: "official", 2: "custom", 0: "joke"}

        challenges = Challenges.get_all(challenge_types=(0, 1, 2), include_unobtainable=False, cur=cur)
        for challenge in challenges:
            category = categories[challenge["challenge_type"]]
            choices[category].append(challenge)

        return choices

    @staticmethod
    def get_test_challenges(*, cur: sqlite3.Cursor | None = None) -> list[dict]:
        """Return every test challenge, including unobtainable ones."""
        return Challenges.get_all(
            challenge_types=(-2,),
            include_unobtainable=True,
            cur=cur,
        )

    @staticmethod
    def set_unobtainable(challenge_id: int, unobtainable: bool = True, *, cur: sqlite3.Cursor | None = None) -> bool:
        """Soft-disable a challenge without deleting its completion history."""
        return Challenges.update(challenge_id, is_unobtainable=int(unobtainable), cur=cur)

    @staticmethod
    def delete(challenge_id: int, *, cur: sqlite3.Cursor | None = None):
        do_cmd('DELETE FROM challenges WHERE id=?', (challenge_id,), cur)


    @staticmethod
    def get_all_child_ids(parent_id: int, *, cur: sqlite3.Cursor | None = None) -> list[int]:
        """Return every descendant challenge ID, including children of children."""
        rows = do_cmd_fetchall(
            """
            WITH RECURSIVE descendants(id) AS (
                SELECT child_id FROM challenge_relations WHERE parent_id = ?
                UNION
                SELECT relation.child_id FROM challenge_relations AS relation
                JOIN descendants AS descendant ON relation.parent_id = descendant.id
            ) SELECT id FROM descendants ORDER BY id
            """, (parent_id,), cur)
        return [row["id"] for row in rows]


    @staticmethod
    def get_all_implied_ids(challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> list[int]:
        rows = do_cmd_fetchall(
            """
            WITH RECURSIVE implied(id) AS (
                SELECT ?
                UNION
                SELECT relation.child_id FROM challenge_relations AS relation
                JOIN implied ON relation.parent_id = implied.id
                UNION
                SELECT challenge.upgrade_of_id FROM challenges AS challenge
                JOIN implied ON challenge.id = implied.id WHERE challenge.upgrade_of_id IS NOT NULL
            )
            SELECT id FROM implied WHERE id != ? ORDER BY id
            """,
            (challenge_id, challenge_id),
            cur,
        )
        return [row["id"] for row in rows]

    @staticmethod
    def replace_relations(relations: Collection[tuple[int, int]], *, cur: sqlite3.Cursor) -> None:
        do_cmd("DELETE FROM challenge_relations", (), cur)

        if relations:
            cur.executemany("""INSERT INTO challenge_relations(parent_id, child_id) VALUES(?, ?)""", sorted(set(relations)))

    @staticmethod
    def get_direct_parents(challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> list[dict]:
        rows = do_cmd_fetchall(
            """
            SELECT parent.* FROM challenge_relations AS relation
            JOIN challenges AS parent ON parent.id = relation.parent_id
            WHERE relation.child_id = ?
            ORDER BY parent.points DESC, parent.name COLLATE NOCASE, parent.id
            """, (challenge_id,), cur)
        return [dict(row) for row in rows]

    @staticmethod
    def get_direct_children(challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> list[dict]:
        rows = do_cmd_fetchall(
            """
            SELECT child.* FROM challenge_relations AS relation
            JOIN challenges AS child ON child.id = relation.child_id
            WHERE relation.parent_id = ?
            ORDER BY child.points DESC, child.name COLLATE NOCASE, child.id
            """,
            (challenge_id,),
            cur,
        )
        return [dict(row) for row in rows]



class ChallengeCompletionsTemp:
    @staticmethod
    def add(user_id: int, challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> list[int]:
        """Add a completion and its inheritances. Return newly added challenge IDs."""

        def execute(active_cur: sqlite3.Cursor) -> list[int]:
            Members.add_member(user_id, cur=active_cur)
            result = do_cmd(
                "INSERT INTO completions_temp(user_id, challenge_id) VALUES(?, ?) ON CONFLICT(user_id, challenge_id) DO NOTHING",
                (user_id, challenge_id), active_cur)
            added_ids = [challenge_id] if result.rowcount > 0 else []
            implied_ids = Challenges.get_all_implied_ids(challenge_id, cur=active_cur)
            for implied_id in implied_ids:
                result = do_cmd(
                    "INSERT INTO completions_temp(user_id, challenge_id) VALUES(?, ?) ON CONFLICT(user_id, challenge_id) DO NOTHING",
                    (user_id, implied_id), active_cur)
                if result.rowcount > 0:
                    added_ids.append(implied_id)
            return added_ids

        if cur is not None:
            return execute(cur)
        with db_cursor() as new_cur:
            return execute(new_cur)

    @staticmethod
    def remove(user_id: int, challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> bool:
        result = do_cmd("DELETE FROM completions_temp WHERE user_id = ? AND challenge_id = ?", (user_id, challenge_id), cur)
        return result.rowcount > 0

    @staticmethod
    def has(user_id: int, challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> bool:
        row = do_cmd_fetchone(
            """
            SELECT 1
            FROM completions_temp
            WHERE user_id = ? AND challenge_id = ?
            """,
            (user_id, challenge_id),
            cur,
        )
        return row is not None

    @staticmethod
    def ensure_all_implied(*, user_id: int | None = None, cur: sqlite3.Cursor | None = None) -> int:
        user_filter = ""
        parameters: tuple[int, ...] = ()

        if user_id is not None:
            user_filter = "WHERE user_id = ?"
            parameters = (user_id,)

        cmd = f"""
            WITH RECURSIVE implied(user_id, challenge_id) AS (
                SELECT user_id, challenge_id FROM completions_temp {user_filter}
                UNION
                SELECT implied.user_id, relation.child_id FROM implied
                JOIN challenge_relations AS relation ON relation.parent_id = implied.challenge_id
                UNION
                SELECT implied.user_id, challenge.upgrade_of_id FROM implied
                JOIN challenges AS challenge ON challenge.id = implied.challenge_id
                WHERE challenge.upgrade_of_id IS NOT NULL
            )
            INSERT INTO completions_temp(user_id, challenge_id)
            SELECT user_id, challenge_id FROM implied WHERE TRUE
            ON CONFLICT(user_id, challenge_id) DO NOTHING
        """

        result = do_cmd(cmd, parameters, cur)
        return result.rowcount

    @staticmethod
    def get_for_user(user_id: int, *, cur: sqlite3.Cursor | None = None) -> list[dict]:
        """Return full challenge information for a user's completions.

        Each result contains every challenges column, plus completion_id and
        user_id. This is suitable for profiles, points, and badge rendering.
        """
        rows = do_cmd_fetchall(
            """
            SELECT
                completion.id AS completion_id,
                completion.user_id AS user_id,
                challenge.*
            FROM completions_temp AS completion
            JOIN challenges AS challenge
                ON challenge.id = completion.challenge_id
            WHERE completion.user_id = ?
            ORDER BY
                challenge.points DESC,
                challenge.name COLLATE NOCASE,
                challenge.id
            """,
            (user_id,),
            cur,
        )
        return [dict(row) for row in rows]

    @staticmethod
    def get_for_challenge(challenge_id: int, *, cur: sqlite3.Cursor | None = None) -> list[int]:
        """Return IDs of users who have completed the challenge."""
        rows = do_cmd_fetchall(
            """
            SELECT user_id
            FROM completions_temp
            WHERE challenge_id = ?
            ORDER BY user_id
            """,
            (challenge_id,),
            cur,
        )
        return [row["user_id"] for row in rows]

    @staticmethod
    def get_all(*, cur: sqlite3.Cursor | None = None) -> list[dict]:
        """Return all completions with their full challenge information."""
        rows = do_cmd_fetchall(
            """
            SELECT completion.id AS completion_id, completion.user_id AS user_id, challenge.* FROM completions_temp AS completion
            JOIN challenges AS challenge ON challenge.id = completion.challenge_id
            ORDER BY
                challenge.points DESC,
                challenge.name COLLATE NOCASE,
                completion.user_id
            """,
            (), cur)
        return [dict(row) for row in rows]


    @staticmethod
    def get_user_points_bulk(user_ids: Iterable[int] | None = None, *, cur: sqlite3.Cursor | None = None) -> dict[int, int]:
        """Return user_id -> total points for all users or the requested users."""
        query = """SELECT completion.user_id, COALESCE(SUM(challenge.points), 0) FROM completions_temp AS completion
            JOIN challenges AS challenge ON challenge.id = completion.challenge_id"""
        parameters: tuple[int, ...] = ()

        if user_ids is not None:
            parameters = tuple(set(user_ids))
            if not parameters:
                return {}
            query += f" WHERE completion.user_id IN ({', '.join('?' for _ in parameters)})"

        query += " GROUP BY completion.user_id"
        return {row[0]: row[1] for row in do_cmd_fetchall(query, parameters, cur)}


    @staticmethod
    def get_user_points(user: int, *, cur: sqlite3.Cursor | None = None) -> int:
        return ChallengeCompletionsTemp.get_user_points_bulk((user,), cur=cur).get(user, 0)


    @staticmethod
    def get_user_points_with_regression_bulk(user_ids: Iterable[int] | None = None, *, cur: sqlite3.Cursor | None = None) -> dict[int, int]:
        parameters: tuple[int, ...] = ()
        user_filter = ""

        if user_ids is not None:
            parameters = tuple(set(user_ids))
            if not parameters:
                return {}
            user_filter = f" WHERE user_id IN ({', '.join('?' for _ in parameters)})"

        rows = do_cmd_fetchall(f"""
            WITH RECURSIVE completed AS (
                SELECT user_id, challenge_id FROM completions_temp{user_filter}),
            ancestors(user_id, completion_id, ancestor_id) AS (
                SELECT completed.user_id, completed.challenge_id, challenge.upgrade_of_id FROM completed
                JOIN challenges AS challenge ON challenge.id = completed.challenge_id
                WHERE challenge.upgrade_of_id IS NOT NULL
                UNION
                SELECT ancestors.user_id, ancestors.completion_id, challenge.upgrade_of_id FROM ancestors
                JOIN challenges AS challenge ON challenge.id = ancestors.ancestor_id
                WHERE challenge.upgrade_of_id IS NOT NULL)
            SELECT completed.user_id, COALESCE(SUM(challenge.points), 0) FROM completed
            JOIN challenges AS challenge ON challenge.id = completed.challenge_id
            WHERE NOT EXISTS (SELECT 1 FROM ancestors WHERE ancestors.user_id = completed.user_id AND ancestors.ancestor_id = completed.challenge_id)
            GROUP BY completed.user_id
            """, parameters, cur)

        return {row[0]: row[1] for row in rows}


    @staticmethod
    def get_user_points_with_regression(user: int, *, cur: sqlite3.Cursor | None = None) -> int:
        return ChallengeCompletionsTemp.get_user_points_with_regression_bulk((user,), cur=cur).get(user, 0)


    @staticmethod
    def mark_first(user, challenge, *, cur: sqlite3.Cursor | None = None):
        do_cmd('UPDATE completions_temp SET is_first_victory = TRUE WHERE user_id = ? AND challenge_id = ?', (user, challenge), cur)

    @staticmethod
    def get_first_for_challenge(challenge, *, cur: sqlite3.Cursor | None = None):
        return do_cmd_fetchall('SELECT user_id FROM completions_temp WHERE challenge_id = ? AND is_first_victory = TRUE', (challenge,), cur)