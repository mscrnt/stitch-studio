"""An account is its person's social identity: every account has a profile, and the preferred name is optional."""


def apply(conn, snapshots):
    count = lambda sql: conn.execute(sql).fetchone()[0]
    return {"accounts": count("SELECT COUNT(*) FROM users"),
            "profiles": count("SELECT COUNT(*) FROM social_profiles"),
            "made_open": count("SELECT COUNT(*) FROM social_profiles WHERE display_name IS NULL AND state='on' AND version=1 AND bio=''"),
            "kept_closed": count("SELECT COUNT(*) FROM social_profiles WHERE display_name IS NULL AND state='off' AND visibility='private' AND version=1")}
