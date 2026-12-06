import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"live"))
import insights
import project_schema


class SchemaSources(unittest.TestCase):
    def test_read_only_metadata_from_registered_container(self):
        calls=[]
        def run(host,args,timeout):
            calls.append((host,args))
            rows=([["public","person","id","integer",False,True],["public","task","owner","integer",True,False]]
                  if args[-1]==project_schema.COLUMNS else [["public","task","owner","public","person","id"]])
            return "\n".join(json.dumps(r) for r in rows)
        spec=dict(mode="import",schemaContainer="selected-db",target="mini")
        data=project_schema.schema(spec,run)
        self.assertEqual([t["name"] for t in data["tables"]],["public.person","public.task"])
        self.assertEqual(data["relations"][0]["target"],"public.person")
        for host,args in calls:
            self.assertEqual(host,"mini")
            self.assertIn("selected-db",args)
            self.assertIn("default_transaction_read_only=on",args[3])
        with self.assertRaises(ValueError):
            project_schema.schema(dict(spec,schemaContainer=""),run)

    def test_static_route_handler_resolution(self):
        sources={"Demo.java":'@RestController @RequestMapping("/api") public class Demo { @GetMapping("/todos") public List<Todo> todos() {return null;} }',
                 "main.py":'@app.route("/items", methods=["PUT"])\ndef save(): pass',
                 "api.ts":'router.post("/login",login);'}
        self.assertEqual({(r["method"],r["path"],r["handler"]) for r in insights.http_routes(sources)},
                         {("GET","/api/todos","Demo.todos"),("PUT","/items","save"),("POST","/login","login")})
