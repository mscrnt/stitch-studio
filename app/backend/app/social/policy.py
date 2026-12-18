"""Who may see which post, comment, profile and picture. Every social answer asks here, in the same transaction as what it shows.

The pieces are SQL with two named parameters: :viewer, the id of a full member who asks (NULL for a guest), and :guests,
1 while the administrators let guests browse. A guest answer never names a viewer, and a member's never relies on :guests.

- Somebody is *present* while their account is a full member's (enabled, admitted, no temporary password) and their
  profile is on. Nobody else's posts, comments or likes count, for anybody but themselves.
- A post can be seen by its author, and while the author is present: Public by every member (and guests while allowed),
  for followers by an approved follower, for chosen people by each of them, while they are present, too.
- A comment, where its post can be seen and its author is present, or by its author.
- A profile page by its owner, and while they are present: 'members' by members, 'public' also by guests while allowed.
- Somebody's name and picture where their profile page can be seen, or a post or comment of theirs.
- A block, either way, hides each from the other in all of the above, for signed-in people (sharing.access.unblocked).
  Guests are nobody in particular, so a block does not change what they see.
- What an administrator hid after a report (social_holds) is shown to nobody but its author: a post, a comment, or
  the whole social presence of a person. Their own state and edits do not lift it.
Whatever cannot be seen is answered as if it did not exist.
"""
from app.access import policy as access_policy
from app.core.errors import fail
from app.sharing.access import ACTIVE, unblocked


def present(column: str) -> str:
    return (f"EXISTS (SELECT 1 FROM users u JOIN social_profiles sp_ ON sp_.user_id=u.id "
            f"WHERE u.id={column} AND sp_.state='on' AND {ACTIVE})")


def held(kind: str, column: str) -> str:
    return f"EXISTS (SELECT 1 FROM social_holds h_ WHERE h_.kind='{kind}' AND h_.subject_id={column} AND h_.lifted_at IS NULL)"


def shown_person(column: str) -> str:
    """Present, and their social presence not hidden by an administrator: whose posts, comments and likes others see."""
    return f"({present(column)} AND NOT {held('profile', column)})"


def not_blocked(column: str) -> str:
    """Neither the one who asks nor this person blocked the other. A guest is nobody: nothing to compare."""
    return f"(:viewer IS NULL OR {unblocked(':viewer', column)})"


def post_seen(p: str = "p") -> str:
    return f"""({p}.author_id IS :viewer OR ({p}.state='published' AND {shown_person(f'{p}.author_id')} AND NOT {held('post', f'{p}.id')}
   AND {not_blocked(f'{p}.author_id')} AND (
      ({p}.audience='public' AND (:viewer IS NOT NULL OR :guests=1))
   OR ({p}.audience='followers' AND :viewer IS NOT NULL AND {present(':viewer')} AND EXISTS (SELECT 1 FROM social_follows f_
         WHERE f_.author_id={p}.author_id AND f_.follower_id=:viewer AND f_.state='approved'))
   OR ({p}.audience='selected' AND :viewer IS NOT NULL AND {present(':viewer')} AND EXISTS (SELECT 1 FROM social_post_people pp_
         WHERE pp_.post_id={p}.id AND pp_.user_id=:viewer)))))"""


def comment_seen(c: str = "c") -> str:
    return (f"(EXISTS (SELECT 1 FROM social_posts p2 WHERE p2.id={c}.post_id AND {post_seen('p2')}) "
            f"AND ({c}.author_id IS :viewer OR ({shown_person(f'{c}.author_id')} AND NOT {held('comment', f'{c}.id')} AND {not_blocked(f'{c}.author_id')})))")


def profile_seen(sp: str = "sp") -> str:
    return f"""({sp}.user_id IS :viewer OR ({shown_person(f'{sp}.user_id')} AND {not_blocked(f'{sp}.user_id')} AND (
      ({sp}.visibility='public' AND (:viewer IS NOT NULL OR :guests=1))
   OR ({sp}.visibility='members' AND :viewer IS NOT NULL))))"""


def identity_seen(column: str) -> str:
    """Somebody's chosen name and picture."""
    return f"""(EXISTS (SELECT 1 FROM social_profiles sp3 WHERE sp3.user_id={column} AND {profile_seen('sp3')})
   OR EXISTS (SELECT 1 FROM social_posts p3 WHERE p3.author_id={column} AND {post_seen('p3')})
   OR EXISTS (SELECT 1 FROM social_comments c3 WHERE c3.author_id={column} AND {comment_seen('c3')}))"""


def likes_of(p: str = "p") -> str:
    return f"(SELECT COUNT(*) FROM social_likes l_ WHERE l_.post_id={p}.id AND {shown_person('l_.user_id')} AND {not_blocked('l_.user_id')})"


def comments_of(p: str = "p") -> str:
    return (f"(SELECT COUNT(*) FROM social_comments c_ WHERE c_.post_id={p}.id AND {shown_person('c_.author_id')} "
            f"AND NOT {held('comment', 'c_.id')} AND {not_blocked('c_.author_id')})")


# ── Who asks ─────────────────────────────────────────────────────────────────

def member(conn, user: dict) -> dict:
    """The parameters for a signed-in person, checked in this transaction: a full member, or 403."""
    if not conn.execute(f"SELECT 1 FROM users u WHERE u.id=? AND {ACTIVE}", (user["id"],)).fetchone():
        fail(403, "social_not_member", "Only members can do this")
    return {"viewer": user["id"], "guests": 0}


def guest(conn) -> dict:
    """The parameters for somebody without an account, or 403 before anything is looked up."""
    if not access_policy.read(conn)["allow_guest_browsing"]:
        fail(403, "social_not_public", "Sign in to see posts on this Stitch Studio")
    return {"viewer": None, "guests": 1}


def taking_part(conn, user: dict) -> dict:
    """For everything that others see: liking, commenting, following, posting. One's own profile has to be on."""
    seen = member(conn, user)
    row = conn.execute("SELECT * FROM social_profiles WHERE user_id=? AND state='on'", (user["id"],)).fetchone()
    if not row:
        fail(409, "social_profile_needed", "Turn on your profile first")
    return {**seen, "profile": row}
