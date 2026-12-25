-- ST-183: the picture shown for a member who has none of their own: a random one that Gravatar draws from a code made
-- of the profile's public id (app/social/gravatar.py), or their first letter. Every profile starts with Gravatar's
-- geometric pattern; the member picks another kind, or the letter, in My Account. Only the choice is kept: no code, no
-- address and no picture of Gravatar's is ever written to the database.
ALTER TABLE social_profiles ADD COLUMN avatar_style TEXT NOT NULL DEFAULT 'identicon'
  CHECK (avatar_style IN ('letter', 'identicon', 'retro', 'monsterid', 'robohash', 'wavatar'));
