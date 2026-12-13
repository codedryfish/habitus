CREATE TABLE items (
 id INTEGER PRIMARY KEY,
 slug TEXT NOT NULL UNIQUE,
 category TEXT NOT NULL CHECK(category IN ('suit','shirt','knit','bottom','outerwear','jacket','shoes','accessory')),
 subcategory TEXT, name TEXT NOT NULL, brand TEXT, model TEXT,
 colours TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(colours) AND json_type(colours)='array'),
 fibre TEXT, care_class TEXT CHECK(care_class IN ('wool','cashmere','silk','leather','suede','cotton','synthetic','blend')),
 fit TEXT, size TEXT,
 condition TEXT NOT NULL DEFAULT 'good' CHECK(condition IN ('new','good','worn','repair')),
 location TEXT NOT NULL DEFAULT 'home' CHECK(location IN ('home','offsite','in-transit','storage')),
 state TEXT NOT NULL DEFAULT 'in-wardrobe' CHECK(state IN ('in-wardrobe','worn','in-laundry','off-season','retired')),
 register TEXT NOT NULL, price REAL CHECK(price>=0), currency TEXT NOT NULL, purchased TEXT,
 photo TEXT, notes TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE wear_log (
 id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
 day TEXT NOT NULL, register TEXT NOT NULL, weather TEXT, note TEXT,
 UNIQUE(item_id,day)
);
CREATE INDEX wear_day ON wear_log(day);
CREATE INDEX wear_item ON wear_log(item_id);
CREATE TABLE care_events (
 id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id),
 kind TEXT NOT NULL CHECK(kind IN ('clean','condition','store','air','inspect')),
 due_date TEXT, detail TEXT, done_date TEXT, cancelled_at TEXT, rule_key TEXT UNIQUE
);
CREATE INDEX care_due ON care_events(due_date) WHERE done_date IS NULL AND cancelled_at IS NULL;
CREATE TABLE outfits (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, register TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE outfit_items (
 outfit_id INTEGER NOT NULL REFERENCES outfits(id) ON DELETE CASCADE,
 item_id INTEGER NOT NULL REFERENCES items(id), position INTEGER NOT NULL,
 PRIMARY KEY(outfit_id,item_id)
);
CREATE TABLE shopping (
 id INTEGER PRIMARY KEY, item TEXT NOT NULL, brand TEXT, url TEXT, price REAL CHECK(price>=0),
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','bought','dropped')),
 note TEXT, price_asof TEXT, category TEXT, register TEXT
);
CREATE TABLE gaps (
 register TEXT NOT NULL, category TEXT NOT NULL, detail TEXT NOT NULL,
 PRIMARY KEY(register,category)
);
CREATE TABLE render_jobs (
 outfit_id INTEGER PRIMARY KEY REFERENCES outfits(id), status TEXT NOT NULL
 CHECK(status IN ('queued','rendering','done','failed')), seed INTEGER NOT NULL,
 prompt TEXT NOT NULL, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
