"""Read bounded relation metadata from the registered PostgreSQL container."""
import json
import re

COLUMNS = """
SELECT json_build_array(n.nspname,c.relname,a.attname,format_type(a.atttypid,a.atttypmod),
                        NOT a.attnotnull, EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid=c.oid
                        AND k.contype='p' AND a.attnum=ANY(k.conkey)))
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid
WHERE c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped
AND n.nspname !~ '^pg_' AND n.nspname<>'information_schema' AND has_table_privilege(c.oid,'SELECT')
ORDER BY n.nspname,c.relname,a.attnum LIMIT 2001
"""
FOREIGN_KEYS = """
SELECT json_build_array(n.nspname,c.relname,a.attname,tn.nspname,t.relname,ta.attname)
FROM pg_constraint k JOIN pg_class c ON c.oid=k.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace
JOIN pg_class t ON t.oid=k.confrelid JOIN pg_namespace tn ON tn.oid=t.relnamespace
CROSS JOIN LATERAL generate_subscripts(k.conkey,1) AS i
JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=k.conkey[i]
JOIN pg_attribute ta ON ta.attrelid=t.oid AND ta.attnum=k.confkey[i]
WHERE k.contype='f' AND n.nspname !~ '^pg_' AND n.nspname<>'information_schema'
AND has_table_privilege(c.oid,'SELECT') AND has_table_privilege(t.oid,'SELECT')
ORDER BY n.nspname,c.relname,k.conname,i LIMIT 501
"""


def schema(spec, run):
    if spec["mode"]=="new" and spec["resource"]=="postgres":
        import delivery_host
        container=delivery_host.PG
        account="gb_"+delivery_host.identifier(spec)
        database=account
    elif spec["mode"]=="import" and spec.get("schemaContainer"):
        container=spec["schemaContainer"]
        account=database=""
    else:
        raise ValueError("프로젝트에 조회할 PostgreSQL을 연결하세요.")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}",container):
        raise ValueError("PostgreSQL 컨테이너 이름을 확인하세요.")
    reader='exec psql -X -w -qAt -v ON_ERROR_STOP=1 -U "${1:-${POSTGRES_USER:-postgres}}" -d "${2:-${POSTGRES_DB:-${POSTGRES_USER:-postgres}}}" -c "$3"'
    def query(sql):
        output=run(spec["target"],["docker","exec","-e",
                   "PGOPTIONS=-c default_transaction_read_only=on -c statement_timeout=3000 -c search_path=pg_catalog",
                   container,"sh","-c",reader,"metadata",account,database,sql],timeout=8)
        return [json.loads(line) for line in output.splitlines() if line]
    columns=query(COLUMNS)
    foreign=query(FOREIGN_KEYS)
    tables={}
    for namespace,table,name,kind,nullable,primary in columns[:2000]:
        key=namespace+"."+table
        entry=tables.setdefault(key,dict(name=key,path=key,sources=[dict(kind="PostgreSQL",path=key)],references=[],columns=[]))
        entry["columns"].append(dict(name=name,type=kind,nullable=nullable,primary=primary))
    relations=[]
    for namespace,table,column,to_space,to_table,to_column in foreign[:500]:
        start,end=namespace+"."+table,to_space+"."+to_table
        if start in tables and end in tables:
            relations.append(dict(source=start,target=end,column=column,targetColumn=to_column,kinds=["FK"],paths=[start]))
            if end not in tables[start]["references"]:
                tables[start]["references"].append(end)
    return dict(tables=list(tables.values()),relations=relations,imports=[],scanned=len(tables),total=len(tables),
                truncated=len(columns)>2000 or len(foreign)>500,liveSchema=True)
