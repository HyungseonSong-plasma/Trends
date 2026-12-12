"""Conditional finite search spaces with exact configuration validation."""
from itertools import product
from .search import generate
from .density import generate_density
from .layout_clusters import generate_hierarchy,generate_xy

ENGINES={'label':('graph',generate),'bottom_up':('graph',generate),'hybrid':('graph',generate),'dbscan':('density',generate_density),'hierarchical':('agglomerative',generate_hierarchy),'xy_cut':('recursive_cut',generate_xy)}
def enumerate_configs(plan):
    registry=plan['registry']
    if not registry or not set(registry)<=set(ENGINES):raise ValueError('Unknown registry family')
    rows=[]
    for family,entry in registry.items():
        if entry['engine']!=ENGINES[family][0]:raise ValueError('Engine mismatch')
        params=entry['parameters'];keys=tuple(params)
        if any(not vs or len(set(vs))!=len(vs) for vs in params.values()):raise ValueError('Empty or duplicate parameter')
        for values in product(*(params[k] for k in keys)):
            rows.append({'id':len(rows),'family':family,**dict(zip(keys,values,strict=True))})
    return tuple(rows)

def signature(c):return tuple(sorted((k,v) for k,v in c.items() if k!='id'))
def validate(c,plan):
    family=c.get('family')
    if family not in ENGINES or family not in plan['registry']:raise ValueError('Unknown family')
    params=plan['registry'][family]['parameters']
    if set(c)-{'id','family'}!=set(params):raise ValueError('Inactive or missing parameter')
    if any(c[k] not in vs or isinstance(c[k],bool) for k,vs in params.items()):raise ValueError('Invalid parameter value')
def dispatch(page,c):return ENGINES[c['family']][1](page,c)
