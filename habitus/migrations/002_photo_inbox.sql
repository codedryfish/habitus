-- Keep unconfirmed photos out of rotations, reminders and financial totals.
-- Never recycle an ID while a background analysis could still be in flight.
CREATE TABLE photo_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo TEXT UNIQUE NOT NULL,
    filename TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('queued','analysing','ready','manual','failed')),
    suggestions TEXT NOT NULL CHECK(json_valid(suggestions)),
    edits TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(edits)),
    created_at TEXT NOT NULL
);
CREATE INDEX photo_queue ON photo_drafts(status, id);
CREATE INDEX item_photos ON items(photo);
