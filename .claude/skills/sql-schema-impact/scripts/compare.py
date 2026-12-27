#!/usr/bin/env python3
"""Conservative metadata-only comparison of stable SQLite database files."""
from __future__ import annotations
import argparse, hashlib, json, sqlite3, stat, sys
from pathlib import Path
MAX_BYTES=64*1024*1024
MAX_OBJECTS=5000
class AuditError(Exception): pass
def require(condition,message):
    if not condition:raise AuditError(message)
def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value is not None else None
def quoted(value):
    require(isinstance(value,str) and "\x00" not in value,"invalid schema identifier")
    return "'" + value.replace("'","''") + "'"
def affinity(declared):
    t=(declared or "").upper()
    if "INT" in t:return "INTEGER"
    if any(x in t for x in ("CHAR","CLOB","TEXT")):return "TEXT"
    if "BLOB" in t or not t:return "BLOB"
    if any(x in t for x in ("REAL","FLOA","DOUB")):return "REAL"
    return "NUMERIC"
def stat_token(path):
    s=path.stat()
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
def preflight(path):
    require(path.is_file() and not path.is_symlink(),"regular nonsymlink SQLite file required")
    require(path.stat().st_size<=MAX_BYTES,"database exceeds 64 MiB limit")
    for suffix in ("-wal","-shm","-journal"):
        side=Path(str(path)+suffix)
        require(not side.exists() and not side.is_symlink(),"database sidecar found; use a stable checkpointed offline copy")
    with path.open("rb") as f:require(f.read(16)==b"SQLite format 3\0","input is not a SQLite database")
def read_schema(path):
    require(sqlite3.sqlite_version_info >= (3,37,0),"SQLite 3.37+ required")
    # immutable disables lock/sidecar writes and must only be used on a stable copy.
    path=path.absolute();preflight(path);before=stat_token(path)
    cx=sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)
    try:
        cx.execute("PRAGMA query_only=ON");cx.execute("PRAGMA trusted_schema=OFF")
        cx.enable_load_extension(False)
        # All remaining queries are internally constructed schema metadata reads.
        # No SELECT from a user table, no supplied DDL execution.
        entries=cx.execute("SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name").fetchall()
        require(len(entries)<=MAX_OBJECTS,"schema object limit exceeded")
        objects={(kind,name):(owner,digest(sql)) for kind,name,owner,sql in entries}
        table_list=cx.execute("PRAGMA main.table_list").fetchall()
        require(not any(t[2] in ("virtual","shadow") for t in table_list),"virtual or shadow tables unsupported")
        result={"tables":{},"views":{},"triggers":{}}
        for schema,table,kind,ncol,without_rowid,strict in sorted(table_list,key=lambda t:t[1]):
            if schema!="main" or kind!="table" or table.startswith("sqlite_"):continue
            columns={}
            for cid,name,decl,notnull,default,pk,hidden in cx.execute("PRAGMA main.table_xinfo("+quoted(table)+")"):
                columns[name]={"position":cid,"declared":decl.upper(),"affinity":affinity(decl),
                    "not_null":bool(notnull),"default_hash":digest(default),
                    "default_present":default is not None and default.strip().upper()!="NULL",
                    "pk_order":pk,"hidden_code":hidden}
            pk=[name for name,c in sorted(columns.items(),key=lambda kv:kv[1]["pk_order"]) if c["pk_order"]]
            indexes={}
            for seq,name,unique,origin,partial in cx.execute("PRAGMA main.index_list("+quoted(table)+")"):
                ixcols=[]
                for seqno,cid,col,desc,coll,key in cx.execute("PRAGMA main.index_xinfo("+quoted(name)+")"):
                    if key:ixcols.append([cid,col,bool(desc),coll])
                indexes[name]={"unique":bool(unique),"origin":origin,"partial":bool(partial),"key_columns":ixcols,"definition_hash":objects.get(("index",name),(None,None))[1]}
            grouped={}
            for fid,seq,target,local,remote,up,delete,match in cx.execute("PRAGMA main.foreign_key_list("+quoted(table)+")"):
                grouped.setdefault(fid,[]).append([seq,target,local,remote,up,delete,match])
            # Foreign-key declaration IDs may reorder. Preserve composite key order,
            # compare multiplicity of actual declarations, not their ephemeral IDs.
            fks=sorted((json.dumps(sorted(rows,key=lambda row:row[0]),ensure_ascii=True,separators=(",",":")) for rows in grouped.values()))
            result["tables"][table]={"columns":columns,"primary_key":pk,"indexes":indexes,
                "foreign_keys":fks,"strict":bool(strict),"without_rowid":bool(without_rowid),
                "definition_hash":objects.get(("table",table),(None,None))[1]}
        for (kind,name),(owner,h) in objects.items():
            if kind in ("view","trigger") and not name.startswith("sqlite_"):
                result[kind+"s"][name]={"owner":owner,"definition_hash":h}
    finally:cx.close()
    preflight(path);require(stat_token(path)==before,"database changed during inspection")
    return result
def comparison(old,new):
    findings=[]
    def add(severity,code,table,name=None):
        item={"severity":severity,"code":code,"object":table}
        if name is not None:item["member"]=name
        findings.append(item)
    ot=old["tables"];nt=new["tables"]
    for t in sorted(ot.keys()-nt.keys()):add("high-impact-candidate","table_removed",t)
    for t in sorted(nt.keys()-ot.keys()):add("review","table_added",t)
    for t in sorted(ot.keys()&nt.keys()):
        a,b=ot[t],nt[t];ac=a["columns"];bc=b["columns"]
        for c in sorted(ac.keys()-bc.keys()):add("high-impact-candidate","column_removed",t,c)
        for c in sorted(bc.keys()-ac.keys()):
            v=bc[c]
            high=v["not_null"] and not v["default_present"] and v["hidden_code"]==0 and not v["pk_order"]
            add("high-impact-candidate" if high else "review","required_column_added_without_default" if high else "column_added",t,c)
        for c in sorted(ac.keys()&bc.keys()):
            x,y=ac[c],bc[c]
            if x["affinity"]!=y["affinity"]:add("high-impact-candidate","column_affinity_changed",t,c)
            elif x["declared"]!=y["declared"]:add("review","column_declaration_changed",t,c)
            if not x["not_null"] and y["not_null"]:add("high-impact-candidate","column_became_not_null",t,c)
            elif x["not_null"] and not y["not_null"]:add("review","column_not_null_removed",t,c)
            if x["default_hash"]!=y["default_hash"]:add("review","column_default_changed",t,c)
            if x["hidden_code"]!=y["hidden_code"]:add("review","column_generated_or_hidden_status_changed",t,c)
        if a["primary_key"]!=b["primary_key"]:add("high-impact-candidate","primary_key_changed",t)
        if a["strict"]!=b["strict"]:add("high-impact-candidate" if b["strict"] else "review","strict_mode_changed",t)
        if a["without_rowid"]!=b["without_rowid"]:add("high-impact-candidate","rowid_mode_changed",t)
        if a["foreign_keys"]!=b["foreign_keys"]:
            from collections import Counter
            if Counter(b["foreign_keys"])-Counter(a["foreign_keys"]):add("high-impact-candidate","foreign_key_added_or_changed",t)
            if Counter(a["foreign_keys"])-Counter(b["foreign_keys"]):add("review","foreign_key_removed_or_changed",t)
        ai,bi=a["indexes"],b["indexes"]
        for i in sorted(ai.keys()-bi.keys()):add("review","unique_index_removed" if ai[i]["unique"] else "index_removed",t,i)
        for i in sorted(bi.keys()-ai.keys()):
            add("high-impact-candidate" if bi[i]["unique"] else "review","unique_index_added" if bi[i]["unique"] else "index_added",t,i)
        for i in sorted(ai.keys()&bi.keys()):
            if ai[i]!=bi[i]:add("high-impact-candidate" if bi[i]["unique"] else "review","index_definition_changed",t,i)
        # A definition hash changes for CHECK clauses, collations, generated
        # expressions and formatting too; do not interpret raw DDL or assert equivalence.
        if a["definition_hash"]!=b["definition_hash"]:add("review","table_definition_text_changed",t)
    for kind in ("view","trigger"):
        a=old[kind+"s"];b=new[kind+"s"]
        for n in sorted(a.keys()-b.keys()):add("high-impact-candidate",kind+"_removed",n)
        for n in sorted(b.keys()-a.keys()):add("review",kind+"_added",n)
        for n in sorted(a.keys()&b.keys()):
            if a[n]!=b[n]:add("review",kind+"_definition_changed",n)
    findings.sort(key=lambda i:(i["severity"],i["object"],i.get("member",""),i["code"]))
    high=sum(i["severity"]=="high-impact-candidate" for i in findings)
    return {"scope":"sqlite-schema-metadata-only","migration_safety_proven":False,"data_rows_inspected":0,
      "baseline_table_count":len(ot),"candidate_table_count":len(nt),"high_impact_candidates":high,
      "review_findings":len(findings)-high,"findings":findings}
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("baseline",type=Path);p.add_argument("candidate",type=Path);p.add_argument("--output",type=Path);a=p.parse_args(argv)
    try:
        result=comparison(read_schema(a.baseline),read_schema(a.candidate))
        payload=json.dumps(result,ensure_ascii=True,sort_keys=True,indent=2)+"\n"
        if a.output:
            with a.output.open("x",encoding="utf-8",newline="\n") as f:f.write(payload)
        else:sys.stdout.write(payload)
        return 1 if result["high_impact_candidates"] else 3 if result["review_findings"] else 0
    except AuditError as e:print("Cannot compare: "+str(e),file=sys.stderr)
    except (OSError,sqlite3.Error,ValueError,TypeError,OverflowError,UnicodeError):
        # SQLite errors may include private schema SQL.
        print("Cannot compare: unreadable or unsupported database/output",file=sys.stderr)
    return 2
if __name__=="__main__":sys.exit(main())
