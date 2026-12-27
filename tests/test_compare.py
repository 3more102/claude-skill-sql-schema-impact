import hashlib,json,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/".claude/skills/sql-schema-impact/scripts/compare.py"
class TestCLI(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def db(self,name,ddl):
        p=self.root/name
        with sqlite3.connect(p) as cx:cx.executescript(ddl)
        return p
    def runcli(self,a,b,*args):
        return subprocess.run([sys.executable,str(SCRIPT),str(a),str(b),*args],text=True,capture_output=True)
    def report(self,a,b,rc,code=None):
        r=self.runcli(a,b);self.assertEqual(r.returncode,rc,r.stderr)
        if rc==2:self.assertEqual(r.stdout,"");return
        j=json.loads(r.stdout);self.assertFalse(j["migration_safety_proven"]);self.assertEqual(j["data_rows_inspected"],0)
        if code:self.assertIn(code,{f["code"] for f in j["findings"]})
        return j
    def check(self,a,b,rc,code=None):
        return self.report(self.db("a.db",a),self.db("b.db",b),rc,code)
    def test_identical(self):self.check("CREATE TABLE t(x);","CREATE TABLE t(x);",0)
    def test_table_removed(self):self.check("CREATE TABLE t(x);","CREATE TABLE q(x);",1,"table_removed")
    def test_table_added(self):self.check("CREATE TABLE t(x);","CREATE TABLE t(x);CREATE TABLE q(y);",3,"table_added")
    def test_column_removed(self):self.check("CREATE TABLE t(x,y);","CREATE TABLE t(x);",1,"column_removed")
    def test_required_add(self):self.check("CREATE TABLE t(x);","CREATE TABLE t(x,y TEXT NOT NULL);",1,"required_column_added_without_default")
    def test_default_present(self):self.check("CREATE TABLE t(x);","CREATE TABLE t(x,y TEXT NOT NULL DEFAULT 'x');",3,"column_added")
    def test_null_default(self):self.check("CREATE TABLE t(x);","CREATE TABLE t(x,y TEXT NOT NULL DEFAULT NULL);",1,"required_column_added_without_default")
    def test_affinity(self):self.check("CREATE TABLE t(x INT);","CREATE TABLE t(x TEXT);",1,"column_affinity_changed")
    def test_declaration(self):self.check("CREATE TABLE t(x INT);","CREATE TABLE t(x BIGINT);",3,"column_declaration_changed")
    def test_not_null(self):self.check("CREATE TABLE t(x TEXT);","CREATE TABLE t(x TEXT NOT NULL);",1,"column_became_not_null")
    def test_primary_key(self):self.check("CREATE TABLE t(x,y,PRIMARY KEY(x,y));","CREATE TABLE t(x,y,PRIMARY KEY(y,x));",1,"primary_key_changed")
    def test_strict(self):self.check("CREATE TABLE t(x TEXT);","CREATE TABLE t(x TEXT) STRICT;",1,"strict_mode_changed")
    def test_foreign_key(self):self.check("CREATE TABLE t(x);CREATE TABLE p(id PRIMARY KEY);","CREATE TABLE t(x REFERENCES p(id));CREATE TABLE p(id PRIMARY KEY);",1,"foreign_key_added_or_changed")
    def test_unique_index(self):self.check("CREATE TABLE t(x);","CREATE TABLE t(x);CREATE UNIQUE INDEX i ON t(x);",1,"unique_index_added")
    def test_index_changed(self):self.check("CREATE TABLE t(x,y);CREATE INDEX i ON t(x);","CREATE TABLE t(x,y);CREATE INDEX i ON t(y);",3,"index_definition_changed")
    def test_view_change(self):self.check("CREATE TABLE t(x,y);CREATE VIEW v AS SELECT x FROM t;","CREATE TABLE t(x,y);CREATE VIEW v AS SELECT y FROM t;",3,"view_definition_changed")
    def test_trigger_removed(self):self.check("CREATE TABLE t(x);CREATE TRIGGER tr AFTER INSERT ON t BEGIN SELECT 1; END;","CREATE TABLE t(x);",1,"trigger_removed")
    def test_row_content_not_reported(self):
        a=self.db("a.db","CREATE TABLE t(x);INSERT INTO t VALUES ('PRIVATE_ALPHA');");b=self.db("b.db","CREATE TABLE t(x);INSERT INTO t VALUES ('PRIVATE_BETA');")
        h=[hashlib.sha256(x.read_bytes()).hexdigest() for x in (a,b)]
        r=self.runcli(a,b);self.assertEqual(r.returncode,0);self.assertNotIn("PRIVATE",r.stdout)
        self.assertEqual(h,[hashlib.sha256(x.read_bytes()).hexdigest() for x in (a,b)])
        self.assertEqual(r.stdout,self.runcli(a,b).stdout)
    def test_no_overwrite(self):
        a=self.db("a.db","CREATE TABLE t(x);");b=self.db("b.db","CREATE TABLE t(x);");before=a.read_bytes()
        self.assertEqual(self.runcli(a,b,"--output",str(a)).returncode,2);self.assertEqual(before,a.read_bytes())
    def test_output_new(self):
        a=self.db("a.db","CREATE TABLE t(x);");b=self.db("b.db","CREATE TABLE t(x);");p=self.root/"out.json";r=self.runcli(a,b,"--output",str(p));self.assertEqual(r.returncode,0);self.assertFalse(json.loads(p.read_text())["migration_safety_proven"])
    def test_invalid_sql_text(self):
        a=self.root/"script.sql";a.write_text("DROP TABLE t;");b=self.db("b.db","CREATE TABLE t(x);");self.report(a,b,2)
    def test_sidecar(self):
        a=self.db("a.db","CREATE TABLE t(x);");b=self.db("b.db","CREATE TABLE t(x);");Path(str(a)+"-wal").touch();self.report(a,b,2)
    def test_symlink(self):
        a=self.db("a.db","CREATE TABLE t(x);");p=self.root/"link.db";p.symlink_to(a);self.report(p,a,2)
    def test_quoted_identifier(self):
        self.check('CREATE TABLE "odd\'table" ("one\'column" TEXT);','CREATE TABLE "odd\'table" ("one\'column" TEXT NOT NULL);',1,"column_became_not_null")
    def test_no_default_sql_in_report(self):
        a=self.db("a.db","CREATE TABLE t(x DEFAULT 'secret1');");b=self.db("b.db","CREATE TABLE t(x DEFAULT 'secret2');")
        r=self.runcli(a,b);self.assertEqual(r.returncode,3);self.assertNotIn("secret",r.stdout)
    def test_virtual_reject(self):
        a=self.root/"a.db"
        try:
            with sqlite3.connect(a) as cx:cx.execute("CREATE VIRTUAL TABLE v USING fts5(x)")
        except sqlite3.OperationalError:self.skipTest("SQLite build lacks FTS5")
        b=self.db("b.db","CREATE TABLE t(x);");self.report(a,b,2)
    def test_frontmatter(self):
        x=(SCRIPT.parent.parent/"SKILL.md").read_text().split("---",2)[1]
        self.assertIn("name: sql-schema-impact",x);self.assertIn("disable-model-invocation: true",x)
if __name__=="__main__":unittest.main()
