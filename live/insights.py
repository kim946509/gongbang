"""Bounded, read-only source declarations and import graphs; runs on the selected host."""
import ast
from collections import defaultdict
import json
import os
from pathlib import Path
import posixpath
import re
import sys


EXT = (".java", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".py", ".sql")
JS = EXT[1:7]
IGNORED = {"target", "build", "dist", "coverage", "vendor", "node_modules", "__pycache__", "venv"}
IDENT = r'(?:[A-Za-z_][\w$]*|"[^"]+"|`[^`]+`|\[[\w$]+\])'
QUAL = IDENT + r'(?:\s*\.\s*' + IDENT + r')?'
SQL_COMMENTS = re.compile(r"""('(?:''|[^'])*'|"(?:[^"]|"")*")|--[^\n]*|/\*.*?\*/""", re.S)
CODE_COMMENTS = re.compile(r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""", re.S)
JAVA_FIELD = re.compile(r"((?:@[\w.]+(?:\s*\([^;{}]*?\))?\s*)*)(?:(?:private|protected|public)\s+)?"
                        r"([\w.$]+(?:\s*<[^;={}()]+>)?(?:\[\])?)\s+(\w+)\s*(?:=[^;{}()]*)?;", re.S)
LIMIT = 500
READ_SIZE = 160 * 1024


def host_project_root():
    home = Path.home().resolve()
    path = Path(os.environ.get("GONGBANG_PROJECT_ROOT") or home / ".gongbang" / "projects").expanduser()
    if not path.is_absolute() or path.resolve() != path or path in (home, *home.parents):
        raise ValueError("프로젝트 루트의 실제 하위 폴더를 지정하세요.")
    return path


def unquote(name):
    return ".".join(p.strip().strip('"`[]') for p in name.split("."))


def split_sql(definition):
    fields, start, depth, quote = [], 0, 0, ""
    for i, char in enumerate(definition):
        if quote:
            if char == quote:
                quote = ""
        elif char in "'\"`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                fields.append(definition[start:i])
                return fields
            depth -= 1
        elif char == "," and depth == 0:
            fields.append(definition[start:i])
            start = i + 1
    fields.append(definition[start:])
    return fields


def database_graph(sources):
    tables, relations, entities = {}, {}, {}

    def table(name, path, kind):
        result = tables.setdefault(name, {"name": name, "path": path, "columns": {}, "sources": [], "references": []})
        location = {"path": path, "kind": kind}
        if location not in result["sources"]:
            result["sources"].append(location)
        return result

    def relation(name, target, column, kind, path):
        edge = relations.setdefault((name, target, column), {"source": name, "target": target, "column": column,
                                                            "kinds": [], "paths": []})
        if kind not in edge["kinds"]:
            edge["kinds"].append(kind)
        if path not in edge["paths"]:
            edge["paths"].append(path)

    def sql_fields(name, fields, path):
        entry = table(name, path, "SQL")
        pk = set()
        for field in fields:
            field = re.sub(r"^\s*(?:CONSTRAINT\s+" + IDENT + r"\s+)", "", field.strip(), flags=re.I)
            key = re.search(r"\bFOREIGN\s+KEY\s*\(([^)]*)\)", field, re.I)
            primary = re.match(r"PRIMARY\s+KEY\s*\(([^)]*)\)", field, re.I)
            col = re.match(r"(" + IDENT + r")\s+(.+)", field, re.S)
            if primary:
                pk.update(unquote(p) for p in primary[1].split(","))
            ref = re.search(r"\bREFERENCES\s+(" + QUAL + r")", field, re.I)
            constraint = re.match(r"(PRIMARY|UNIQUE|CHECK|FOREIGN|EXCLUDE|KEY|INDEX)\b", field, re.I)
            if ref:
                relation(name, unquote(ref[1]), key[1].strip() if key else unquote(col[1]) if col else "", "FK", path)
            if col and not constraint:
                flags = col[2]
                typ = re.split(r"\s+(?:NOT|NULL|DEFAULT|REFERENCES|PRIMARY|CHECK|UNIQUE|COLLATE|GENERATED|CONSTRAINT)\b", flags, maxsplit=1, flags=re.I)[0]
                primary_col = bool(re.search(r"\bPRIMARY\s+KEY\b", flags, re.I))
                keyname = unquote(col[1])
                entry["columns"][keyname] = {"name": keyname, "type": typ.strip()[:100], "primary": primary_col,
                                             "nullable": not (primary_col or re.search(r"\bNOT\s+NULL\b", flags, re.I))}
        for key in pk.intersection(entry["columns"]):
            entry["columns"][key].update(primary=True, nullable=False)

    for path, raw in sources.items():
        if path.endswith(".sql"):
            text = SQL_COMMENTS.sub(lambda m: m[1] if m[1] and m[1].startswith('"') else " ", raw)
            for m in re.finditer(r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(" + QUAL + r")\s*\(", text, re.I):
                sql_fields(unquote(m[1]), split_sql(text[m.end():]), path)
            for m in re.finditer(r"\bALTER\s+TABLE\s+(?:ONLY\s+)?(" + QUAL + r")\s+([^;]+);", text, re.I):
                additions = []
                for fragment in split_sql(m[2]):
                    add = re.match(r"\s*ADD\s+(?:COLUMN\s+)?(?:IF\s+NOT\s+EXISTS\s+)?(.+)", fragment, re.I | re.S)
                    if add:
                        additions.append(add[1])
                if additions:
                    sql_fields(unquote(m[1]), additions, path)
        elif path.endswith(".java"):
            text = CODE_COMMENTS.sub(lambda m: m[1] or " ", raw)
            decl = re.search(r"@Entity\b(?:(?!\bclass\b).)*?\bclass\s+(\w+)[^{]*\{", text, re.S)
            if not decl:
                continue
            config = re.search(r"@Table\s*\(([^)]*)\)", text[:decl.end()])
            kind = decl[1]
            cfg = config[1] if config else ""
            name = annotation(cfg, "name") or snake(kind)
            schema = annotation(cfg, "schema")
            name = (schema + "." if schema else "") + name
            package = re.search(r"\bpackage\s+([\w.]+)\s*;", text)
            fqcn = (package[1] + "." if package else "") + kind
            entities[fqcn] = (path, text[decl.end():], name, text[:decl.start()])
            table(name, path, "JPA")

    by_short = defaultdict(list)
    for fq, (_, _, name, _) in entities.items():
        by_short[fq.split(".")[-1]].append(name)
    for fq, (path, body, name, header) in entities.items():
        cols = tables[name]["columns"]
        imports = {f.split(".")[-1]: f for f in re.findall(r"\bimport\s+([\w.]+)\s*;", header)}
        # Fields may have package visibility. Discard method and constructor
        # bodies so local variables never become entity columns.
        depth, begin = 0, 0
        members = []
        for token in re.finditer(r'"(?:\\.|[^"\\])*"|\x27(?:\\.|[^\x27\\])*\x27|[{};]', body):
            s = token[0]
            if s == "{":
                depth += 1
            elif s == "}":
                if depth == 0:
                    break
                depth -= 1
                if depth == 0:
                    begin = token.end()
            elif s == ";" and not depth:
                members.append(body[begin:token.end()].strip())
                begin = token.end()
        for member in members:
            field = JAVA_FIELD.fullmatch(member)
            if not field:
                continue
            attrs, typ, prop = field.groups()
            if "@Transient" in attrs:
                continue
            association = re.search(r"@(ManyToOne|OneToOne|OneToMany|ManyToMany)\b", attrs)
            column = re.search(r"@(Column|JoinColumn)\s*\(([^)]*)\)", attrs)
            cfg = column[2] if column else ""
            key = annotation(cfg, "name") or snake(prop)
            if association:
                target_type = re.search(r"<\s*([\w.$]+)", typ)
                java_type = target_type[1] if target_type else typ
                short = java_type.split(".")[-1]
                target_fq = imports.get(short) or (fq.rpartition(".")[0] + "." + short)
                match = entities.get(java_type) or entities.get(target_fq)
                targets = [match[2]] if match else by_short[short]
                if len(targets) == 1:
                    if not column and "mappedBy" not in attrs and association[1] in ("ManyToOne", "OneToOne"):
                        key += "_id"
                    relation(name, targets[0], key, association[1], path)
                if association[1] in ("OneToMany", "ManyToMany") or "mappedBy" in attrs:
                    continue
            primary = bool(re.search(r"@(Id|EmbeddedId)\b", attrs))
            cols.setdefault(key, {"name": key, "type": typ, "primary": primary,
                                  "nullable": not (primary or re.search(r"\b(nullable|optional)\s*=\s*false", attrs))})

    for edge in relations.values():
        refs = tables[edge["source"]]["references"]
        if edge["target"] not in refs:
            refs.append(edge["target"])
    for t in tables.values():
        t["columns"] = list(t["columns"].values())[:120]
    return sorted(tables.values(), key=lambda t: t["name"]), list(relations.values())


def annotation(cfg, attr):
    m = re.search(r'\b' + attr + r'\s*=\s*"([\w.$-]+)"', cfg)
    return m[1] if m else ""


def snake(name):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def imports(sources, all_paths):
    known = set(all_paths)
    edges = set()
    packages = {}
    for path, text in sources.items():
        if path.endswith(".java"):
            pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", text, re.M)
            if pkg:
                packages[pkg[1] + "." + Path(path).stem] = path
    for path, raw in sources.items():
        base = posixpath.dirname(path)
        def add(targets):
            target = next((candidate for candidate in targets if candidate in known), None)
            if target and target != path:
                edges.add((path, target))
        if path.endswith(".java"):
            text = CODE_COMMENTS.sub(lambda m: m[1] or " ", raw)
            for imported in re.findall(r"^\s*import\s+(?:static\s+)?([\w.]+)(?:\.\*)?\s*;", text, re.M):
                for key in (imported, imported.rpartition(".")[0]):
                    if key in packages:
                        add([packages[key]])
                        break
        elif path.endswith(JS):
            text = CODE_COMMENTS.sub(lambda m: m[1] or " ", raw)
            pattern = r'''(?:\bfrom\s+|\bimport\s*(?:\(\s*)?|\brequire\s*\(\s*)["'](\.{1,2}/[^"'?#]+)["']'''
            # Consume standalone literals as tokens to avoid imports mentioned in prose.
            literals = r"""|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"""
            for match in re.finditer(pattern + literals, text):
                module = match[1]
                if not module:
                    continue
                stem = posixpath.normpath(posixpath.join(base, module))
                candidates = [stem, *(stem + ext for ext in JS), *(stem + "/index" + ext for ext in JS)]
                if stem.endswith(".js"):
                    candidates.extend([stem[:-3] + ".ts", stem[:-3] + ".tsx"])
                add(candidates)
        elif path.endswith(".py"):
            try:
                tree = ast.parse(raw)
            except (SyntaxError, ValueError, RecursionError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                roots = ["", "src", base]
                modules = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom):
                    if node.level:
                        roots = [posixpath.normpath(posixpath.join(base, *[".."] * (node.level - 1)))]
                    modules = [(node.module + "." if node.module else "") + mod for mod in modules]
                    if node.module:
                        modules.append(node.module)
                for module in modules:
                    candidates = []
                    for root in roots:
                        stem = posixpath.normpath(posixpath.join(root, module.replace(".", "/")))
                        candidates.extend((stem + ".py", stem + "/__init__.py"))
                    add(candidates)
    return [{"source": source, "target": target} for source, target in sorted(edges)]


def http_routes(sources):
    routes = []
    mapping = re.compile(r'@(Get|Post|Put|Delete|Patch|Request)Mapping\b(?:\s*\(([^)]{0,1600})\))?')
    def add(file, method, url, handler):
        if len(routes)<1000:
            routes.append(dict(method=method, path=url, handler=handler, file=file))
    for file, source in sources.items():
        if file.endswith(".java"):
            source = CODE_COMMENTS.sub(lambda m:m.group(1) or "", source)
            klass = re.search(r'\b(?:class|interface)\s+(\w+)',source)
            if not klass:
                continue
            prefix=""
            for m in mapping.finditer(source):
                args=m[2] or ""
                path=re.search(r'"([^"]*)"',args)
                url=path[1] if path else ""
                if m.start()<klass.start():
                    if m[1]=="Request":
                        prefix=url
                    continue
                tail=source[m.end():m.end()+1800]
                method=re.search(r'\b(?:public|protected|private)\s+(?:[\w.$<>?,\[\]]+\s+)+(\w+)\s*\(',tail)
                if not method or mapping.search(tail[:method.start()]):
                    continue
                verb=m[1].upper()
                if verb=="REQUEST":
                    verbs=re.findall(r'RequestMethod\.(\w+)',args) or ["ANY"]
                else:
                    verbs=[verb]
                for verb in verbs:
                    add(file,verb,("/"+prefix.strip("/")+"/"+url.strip("/")).replace("//","/").rstrip("/") or "/",
                        klass[1]+"."+method[1])
        elif file.endswith(".py"):
            try:
                tree=ast.parse(source)
            except (ValueError,SyntaxError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    continue
                for dec in node.decorator_list:
                    if not isinstance(dec,ast.Call) or not isinstance(dec.func,ast.Attribute) or not dec.args:
                        continue
                    verb=dec.func.attr.upper()
                    if verb not in ("GET","POST","PUT","DELETE","PATCH","ROUTE"):
                        continue
                    first=dec.args[0]
                    if isinstance(first,ast.Constant) and isinstance(first.value,str) and first.value.startswith("/"):
                        verbs=[verb]
                        if verb=="ROUTE":
                            methods=next((kw.value for kw in dec.keywords if kw.arg=="methods"),None)
                            verbs=([v.value.upper() for v in methods.elts if isinstance(v,ast.Constant) and isinstance(v.value,str)]
                                   if isinstance(methods,(ast.List,ast.Tuple)) else ["GET"])
                        for value in verbs:
                            add(file,value,first.value,node.name)
        elif file.endswith(JS):
            code=CODE_COMMENTS.sub(lambda m:m.group(1) or "",source)
            for m in re.finditer(r"""\b(?:app|router|server)\.(get|post|put|delete|patch)\(\s*['"](/[^'"]*)['"]\s*,\s*(\w+)?""",code):
                handler=m[3] if m[3] and m[3] not in ("async","function") else "L"+str(1+code.count("\n",0,m.start()))
                add(file,m[1].upper(),m[2],handler)
    return routes


def frontend_models(sources):
    storage, models, references = [], [], []
    for path, raw in sources.items():
        if not path.endswith(JS):
            continue
        # Replace strings and comments so samples, keys and user data cannot become metadata.
        code = CODE_COMMENTS.sub(' ', raw)
        stores = defaultdict(set)
        for match in re.finditer(r'\b(localStorage|sessionStorage)\s*\.\s*(getItem|setItem|removeItem|clear)\s*\(', code):
            stores[match[1]].add(match[2])
        storage.extend(dict(kind=kind, operations=sorted(ops), path=path) for kind,ops in sorted(stores.items()))
        if not stores or not path.endswith(('.ts','.tsx')):
            continue
        local = {}
        for decl in re.finditer(r'\b(?:type\s+(\w+)\s*=|interface\s+(\w+))\s*\{([^{}]{1,10000})\}',code):
            name = decl[1] or decl[2]
            columns = []
            for field in re.finditer(r'(?:^|[;\n])\s*(?:readonly\s+)?(\w+)(\?)?\s*:\s*([\w$][\w$., <>\[\]|&]*)(?=\s*(?:[;\n]|$))',decl[3]):
                columns.append(dict(name=field[1],type=field[3].strip()[:100],optional=bool(field[2])))
            if columns:
                local[name] = dict(name=name,path=path,columns=columns[:100])
        for model in local.values():
            models.append(model)
            for column in model['columns']:
                targets = set(re.findall(r'\b\w+\b',column['type'])) & local.keys()
                references.extend(dict(source=model['name'],target=t,column=column['name'],path=path)
                                  for t in sorted(targets))
    return storage[:200],models[:200],references[:500]


def next_pages(sources):
    pages=[]
    for file in sources:
        match=re.fullmatch(r'(?:src/)?app/((?:[^/]+/)*)page\.(?:[jt]sx?)',file)
        if not match:
            continue
        segments=match[1].strip('/').split('/') if match[1] else []
        if any(part.startswith(('@','_','(.)','(..)')) for part in segments):
            continue
        parts=[part for part in segments if not (part.startswith('(') and part.endswith(')'))]
        pages.append(dict(path='/'+ '/'.join(parts),file=file))
    paths={row['path'] for row in pages}
    for page in pages:
        code=CODE_COMMENTS.sub(lambda m:m[1] or ' ',sources[page['file']])
        links=re.findall(r'''(?:\bhref\s*=\s*\{?\s*|\brouter\.(?:push|replace)\(\s*)["'](/[^"'?#\s]*)["']''',code)
        page['links']=sorted({url.rstrip('/') or '/' for url in links} & paths)
    return sorted(pages,key=lambda p:p['path'])[:300]


def analyze(sources, paths, *, partial, skipped, truncated, next_app=False):
    tables, relations = database_graph(sources)
    calls = imports(sources, paths)
    storage, models, references = frontend_models(sources)
    return {"tables": tables[:300], "relations": relations[:1500], "imports": calls[:3000], "routes": http_routes(sources),
            "browserStorage":storage,"models":models,"modelRelations":references,"pages":next_pages(sources) if next_app else [],
            "scanned":len(sources),"total":len(paths),"partial":partial,"skipped":skipped,
            "truncated":truncated or len(tables)>300 or len(relations)>1500 or len(calls)>3000}


def scan(root):
    paths, truncated = [], False
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in IGNORED and not (Path(directory) / d).is_symlink())
        for f in sorted(files):
            path = Path(directory) / f
            if not f.startswith(".") and f.endswith(EXT) and not path.is_symlink():
                paths.append(path.relative_to(root).as_posix())
            if len(paths) >= 3500:
                truncated = True
                break
        if truncated:
            break
    def priority(p):
        # Keep migrations and entities ahead of large test trees.
        parts = p.lower().split("/")
        return (0 if p.endswith(".sql") else 1 if "entity" in parts else 3 if "test" in parts else 2,
                [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", p)])
    sources, partial, skipped, size = {}, 0, 0, 0
    for name in sorted(paths, key=priority)[:LIMIT]:
        path = root / name
        try:
            if not path.is_file() or path.resolve() != path:
                skipped += 1
                continue
            with path.open("rb") as f:
                raw = f.read(READ_SIZE + 1)
            if len(raw) > READ_SIZE:
                if not name.endswith(".sql"):
                    skipped += 1
                    continue
                partial += 1
                raw = raw[:READ_SIZE]
            size += len(raw)
            if size > 8 * 1024 * 1024:
                truncated = True
                break
            sources[name] = raw.decode()
        except (OSError, UnicodeError):
            skipped += 1
    return analyze(sources,paths,partial=partial,skipped=skipped,truncated=truncated or len(paths)>LIMIT)


def insights(host, project, run):
    if host not in ("mac", "mini") or not isinstance(project, str) or not re.fullmatch(r"[\w-][\w.-]{0,63}", project):
        raise ValueError("분석할 프로젝트를 확인하세요.")
    args = ["python3", "-I", "-c", Path(__file__).read_text(), project]
    if host == "mac":
        import project_groups
        with project_groups.role_lock(project_groups.key(project), False):
            path = project_groups.member_directory(project)
            if path is not None:
                with project_groups.database() as con:
                    group=project_groups.group(con,project)
                if group and group.get('mode')=='local':
                    from workspace_files import local_insights
                    return local_insights(path,project)
                args.append(str(path))
            return json.loads(run(host, args, timeout=25))
    return json.loads(run(host, args, timeout=25))


if __name__ == "__main__":
    name = sys.argv[1]
    root = Path(sys.argv[2]) if len(sys.argv) == 3 else host_project_root() / name
    if not re.fullmatch(r"[\w-][\w.-]{0,63}", name) or root.resolve() != root or not root.is_dir():
        sys.exit(1)
    print(json.dumps(scan(root), ensure_ascii=False))
