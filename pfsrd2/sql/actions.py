import json

from pfsrd2.action_pairs import RENAMED_ACTIONS


def create_actions_table(curs):
    sql = """
CREATE TABLE actions (
  action_id INTEGER PRIMARY KEY,
  game_id TEXT NOT NULL UNIQUE,
  aonid INTEGER NOT NULL UNIQUE,
  name TEXT NOT NULL,
  edition TEXT NOT NULL,
  action TEXT NOT NULL)
"""
    curs.execute(sql)


def create_actions_index(curs):
    curs.execute("CREATE INDEX actions_name ON actions (name)")


def truncate_actions(curs):
    curs.execute("DELETE FROM actions")


def insert_action(curs, action):
    sql = """
INSERT INTO actions
 (game_id, aonid, name, edition, action)
 VALUES
 (?, ?, ?, ?, ?)
"""
    values = [
        action["game-id"],
        action["aonid"],
        action["name"].lower(),
        action["edition"],
        json.dumps(action),
    ]
    curs.execute(sql, values)
    return curs.lastrowid


def fetch_action_by_aonid(curs, aonid):
    curs.execute("SELECT * FROM actions WHERE aonid = ?", [aonid])
    return curs.fetchone()


def check_action_pairs(curs):
    """Fail unless each alternate_link names an action of the other edition that links back."""
    curs.execute("SELECT aonid, name, edition, action FROM actions")
    for row in curs.fetchall():
        for aonid in _linked_ids(row):
            other = fetch_action_by_aonid(curs, aonid)
            pair = f"Actions {row['aonid']} and {aonid}"
            assert other, f"{pair}: {aonid} was not loaded"
            assert row["aonid"] in _linked_ids(other), f"{pair}: no link back"
            assert row["edition"] != other["edition"], f"{pair}: both {row['edition']}"
            # the legacy page always has the lower id
            renamed = tuple(sorted((row["aonid"], aonid))) in RENAMED_ACTIONS.items()
            assert renamed or row["name"] == other["name"], f"{pair}: names differ"


def _linked_ids(row):
    links = json.loads(row["action"]).get("alternate_link", [])
    return [link["aonid"] for link in (links if isinstance(links, list) else [links])]
