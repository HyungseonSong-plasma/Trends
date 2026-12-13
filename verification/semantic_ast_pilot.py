"""Synthetic grammar benchmark. Never opens a PDF or emits a real AST."""
import argparse,json
from pathlib import Path
from math_engine.source import canonical,digest,require
from math_engine.semantic_interpreter import interpret,interpret_synthetic,expression_tree
from verification.semantic_ast_fixtures import fixture,positives,negatives

def run():
    rows=[]
    for name,tree,expected,q in positives():
        args=fixture(name,tree,q)
        result=interpret_synthetic(**args)
        require(expression_tree(result)==expected,"Expected tree mismatch: "+name)
        require(canonical(result)==canonical(interpret_synthetic(**args)),"Replay drift")
        rows.append({"fixture":name,"status":"PASS","expected_tree":expected,"actual_tree":expression_tree(result),"source_count":len(args["forest"].universe),"result":result})
    rejects=[]
    for name,tree,message in negatives():
        try:interpret_synthetic(**fixture(name,tree))
        except ValueError as exc:
            require(message in str(exc),"Wrong rejection: "+name)
            rejects.append({"fixture":name,"status":"EXPECTED_REJECTION","reason":str(exc)})
        else:raise ValueError("Unexpected admission: "+name)
    try:interpret()
    except ValueError as exc:production=str(exc)
    else:raise ValueError("Production path enabled")
    return {"revision":"R1D45-SEMANTIC-AST","positive_count":len(rows),"negative_count":len(rejects),"source_elements":sum(r["source_count"] for r in rows),"positive":tuple(rows),"negative":tuple(rejects),"production":production,"real_ast_count":0,"semantic_accuracy":"NOT_EVALUATED","scientific_assessment":"NOT_EVALUATED","independent_review":"NOT_EVALUATED","default_changed":False}
def main():
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    out=run()
    with a.output.open("xb") as f:f.write(canonical(out))
    print(json.dumps({k:v for k,v in out.items() if k not in ("positive","negative")},sort_keys=True))
if __name__=="__main__":main()
