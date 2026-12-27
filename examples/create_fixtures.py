"""Generate two fresh synthetic databases; no user SQL arguments."""
import sqlite3,sys
from pathlib import Path
p=Path(sys.argv[1]);p.mkdir()
for name,ddl in [
 ("baseline.db", """CREATE TABLE item(id INTEGER PRIMARY KEY, sku TEXT, qty INTEGER, legacy TEXT);
 CREATE VIEW item_list AS SELECT id,sku FROM item;"""),
 ("candidate.db", """CREATE TABLE item(id INTEGER PRIMARY KEY, sku TEXT NOT NULL, qty TEXT, region TEXT NOT NULL);
 CREATE UNIQUE INDEX item_sku ON item(sku);
 CREATE VIEW item_list AS SELECT id,sku,region FROM item;""")]:
    with sqlite3.connect(p/name) as cx: cx.executescript(ddl)
