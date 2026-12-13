"""Persist fully read metadata shards; resume only from digest-pinned evidence."""
import json
import zipfile
from pathlib import Path
from collections import Counter
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require


def write_atomic(path,obj):
    temporary=path.with_suffix(".tmp")
    temporary.write_bytes(canonical(obj))
    temporary.replace(path)


def filename(i):
    return f"shard-{i:05d}.json"


def checkpoint_entry(spec,records,used):
    require(type(used) is int and used>=0,"Invalid range transfer count")
    return {"spec":spec,"records":records,"records_sha256":digest(canonical(records)),"range_bytes":used}


def validate_entry(entry,spec):
    require(entry["spec"]==spec,"Checkpoint source pin mismatch")
    rs=entry["records"]
    require(digest(canonical(rs))==entry["records_sha256"],"Checkpoint record digest mismatch")
    require(all(r["shard"]==spec["path"] and r["row"]==i for i,r in enumerate(rs)),"Checkpoint row sequence mismatch")
    require(type(entry["range_bytes"]) is int and entry["range_bytes"]>=0,"Invalid checkpoint transfer count")
    return rs


def status(root,source,plan_sha,entries,complete=False):
    write_atomic(root/"checkpoint-status.json",{"source":source,"plan_sha256":plan_sha,
        "complete":complete,"completed_shards":len(entries),"entries":[{"file":filename(i),"sha256":sha} for i,sha in enumerate(entries)],
        "kind":"METADATA_CHECKPOINT_NOT_EVALUATION"})


def persist(root,index,entry,entries,source,plan_sha):
    require(index==len(entries),"Checkpoint sequence mismatch")
    path=root/filename(index)
    write_atomic(path,entry)
    entries.append(digest(path.read_bytes()))
    status(root,source,plan_sha,entries)


def restore(archive,sha,specs,source,plan_sha,budget,root):
    require(digest(archive.read_bytes())==sha,"Checkpoint archive digest mismatch")
    entries=[]
    recovered=[]
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        require(len(names)==len(set(names)) and names.count("checkpoint-status.json")==1,"Invalid checkpoint archive members")
        info=z.getinfo("checkpoint-status.json")
        require(info.file_size<100_000,"Oversized checkpoint status")
        header=json.loads(z.read(info))
        require(header["kind"]=="METADATA_CHECKPOINT_NOT_EVALUATION" and header["source"]==source and header["plan_sha256"]==plan_sha,"Checkpoint context mismatch")
        n=header["completed_shards"]
        require(type(n) is int and 0<=n<=len(specs) and n==len(header["entries"]),"Checkpoint count mismatch")
        require(not header["complete"] or n==len(specs),"False completion marker")
        require(set(names)=={"checkpoint-status.json",*(filename(i) for i in range(n))},"Unexpected checkpoint archive member")
        for i,expected in enumerate(header["entries"]):
            require(expected["file"]==filename(i),"Checkpoint member order mismatch")
            info=z.getinfo(filename(i))
            require(info.file_size<20_000_000,"Oversized checkpoint member")
            data=z.read(info)
            require(digest(data)==expected["sha256"],"Checkpoint member digest mismatch")
            entry=json.loads(data)
            require(data==canonical(entry),"Noncanonical checkpoint entry")
            validate_entry(entry,specs[i])
            require(entry["range_bytes"]<=budget[0],"Checkpoint exceeds frozen range budget")
            budget[0]-=entry["range_bytes"]
            persist(root,i,entry,entries,source,plan_sha)
            recovered.append(entry)
    return recovered,entries
