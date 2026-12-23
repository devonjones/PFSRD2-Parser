import json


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


def fetch_action_by_link(curs, aonid, edition):
    """The action a link names, in the given edition when it was printed in both."""
    row = fetch_action_by_aonid(curs, aonid)
    if not row or row["edition"] == edition:
        return row
    twin = json.loads(row["action"]).get("alternate_link")
    if not twin:
        return row
    other = fetch_action_by_aonid(curs, twin["aonid"])
    assert other, f"{row['name']} pairs with action {twin['aonid']}, which is not in the database"
    return other


def fetch_actions_by_name(curs, name, edition):
    """Every action with this name in the edition: books reuse names such as Change Shape."""
    sql = "SELECT * FROM actions WHERE name = ? AND edition = ? ORDER BY aonid"
    curs.execute(sql, [name.lower(), edition])
    return curs.fetchall()


def check_action_pairs(curs):
    """Fail unless each alternate_link names an action of the other edition that links back."""
    curs.execute("SELECT aonid, name, edition, action FROM actions")
    for row in curs.fetchall():
        twin = json.loads(row["action"]).get("alternate_link")
        if not twin:
            continue
        other = fetch_action_by_aonid(curs, twin["aonid"])
        assert other, f"Action {row['aonid']} pairs with {twin['aonid']}, which was not loaded"
        back = json.loads(other["action"]).get("alternate_link", {}).get("aonid")
        assert (other["name"], back) == (row["name"], row["aonid"]) and (
            other["edition"] != row["edition"]
        ), f"Actions {row['aonid']} and {twin['aonid']} are not a legacy and remastered pair"
