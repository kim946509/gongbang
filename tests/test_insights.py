import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "live"))
import insights


class InsightTests(unittest.TestCase):
    def test_migration_composite_keys_and_jpa_source_merge(self):
        sources = {"001.sql": """
            CREATE TABLE city (id uuid PRIMARY KEY, name varchar(150) NOT NULL);
            CREATE TABLE saved (owner uuid, city_id uuid REFERENCES city(id), PRIMARY KEY(owner, city_id));
            ALTER TABLE city ADD COLUMN coords decimal(7,3);
            SELECT 'create table nope (id uuid);';
        """, "City.java": """
            package app; @Entity @Table(name="city") public class City { @Id private UUID id; }
        """, "Saved.java": """
            package app;
            @Entity @Table(name="saved") public class Saved {
                @ManyToOne(optional=false) @JoinColumn(name="city_id") private City city;
                @Column(name="alias") private String alias;
                @Transient private String ignored;
                public static final int NOPE = 42;
                void method() { String unrelated; }
            }
        """}
        tables, relations = insights.database_graph(sources)
        rows = {t["name"]: t for t in tables}
        self.assertEqual(set(rows), {"city", "saved"})
        columns = {c["name"]: c for c in rows["saved"]["columns"]}
        self.assertEqual(set(columns), {"owner", "city_id", "alias"})
        self.assertTrue(columns["owner"]["primary"])
        self.assertFalse(columns["city_id"]["nullable"])
        self.assertIn("coords", [c["name"] for c in rows["city"]["columns"]])
        self.assertEqual(len(relations), 1)
        self.assertEqual(set(relations[0]["kinds"]), {"FK", "ManyToOne"})
        self.assertEqual(set(relations[0]["paths"]), {"001.sql", "Saved.java"})

    def test_local_imports_only(self):
        files = {"client/main.ts": """import a from './screen'; export {b} from './state/index.js';
                 const c = require('./lazy'); const d = import('./lazy');
                 const noise = 'import "./unrelated"'; // import './unrelated'
                 import ext from 'other';
             """, "client/screen/index.tsx": "", "client/state/index.ts": "", "client/lazy.js": "", "client/unrelated.js": "",
                 "src/app/api.py": "from . import store\nfrom app.util import helper\nimport os",
                 "src/app/store.py": "", "src/app/util.py": "",
                 "A.java": "package a;\nimport b.B;\nimport static b.B.value;",
                 "B.java": "package b; public class B {}"}
        edges = {(e["source"], e["target"]) for e in insights.imports(files, files)}
        self.assertEqual(edges, {("client/main.ts", "client/screen/index.tsx"), ("client/main.ts", "client/lazy.js"),
                                 ("client/main.ts", "client/state/index.ts"), ("src/app/api.py", "src/app/store.py"),
                                 ("src/app/api.py", "src/app/util.py"), ("A.java", "B.java")})

    def test_skips_symlinks_build_trees_and_reports_partial_files(self):
        with tempfile.TemporaryDirectory() as outer:
            root = (Path(outer) / "repo").resolve()
            root.mkdir()
            (root / "db.sql").write_text("create table ok (id int);" + " " * insights.READ_SIZE)
            (root / "build").mkdir()
            (root / "build/bad.sql").write_text("create table bad (id int);")
            (root / "ignored.sql").symlink_to(root / "build/bad.sql")
            data = insights.scan(root)
            self.assertEqual(data["partial"], 1)
            self.assertEqual(data["total"], 1)
            self.assertEqual([t["name"] for t in data["tables"]], ["ok"])
