"""Deterministic synthetic-testable Formula Region metrics; no detector integration."""
from fractions import Fraction
import math

THRESHOLD = Fraction(1, 2)


def box(value):
    if len(value) != 4 or any(isinstance(x, bool) or not isinstance(x, (int, float, Fraction))
                              or (isinstance(x, float) and not math.isfinite(x)) for x in value):
        raise ValueError("Invalid coordinates")
    x0, y0, x1, y1 = map(lambda x: Fraction(str(x)), value)
    if x0 >= x1 or y0 >= y1:
        raise ValueError("Nonpositive rectangle")
    return x0, y0, x1, y1


def area(b):
    return (b[2]-b[0])*(b[3]-b[1])


def intersect(a, b):
    c = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return c if c[0] < c[2] and c[1] < c[3] else None


def iou(a, b):
    c = intersect(a, b)
    n = area(c) if c else Fraction(0)
    return n/(area(a)+area(b)-n)


def union_area(rectangles):
    """Exact sweep across distinct rectangle x boundaries."""
    xs = sorted({x for r in rectangles for x in (r[0], r[2])})
    total = Fraction(0)
    for left, right in zip(xs, xs[1:]):
        intervals = sorted((r[1], r[3]) for r in rectangles if r[0] < right and r[2] > left)
        length = Fraction(0)
        end = None
        for lo, hi in intervals:
            if end is None or lo > end:
                length += hi-lo
                end = hi
            elif hi > end:
                length += hi-end
                end = hi
        total += (right-left)*length
    return total


def matching(weights, n, m):
    """Maximum cardinality, then maximum total exact IoU via min-cost flow.

    Stable input-index edge order breaks otherwise equal-cost path ties.
    """
    source, sink = n+m, n+m+1
    graph = [[] for _ in range(n+m+2)]
    refs = {}
    def edge(u, v, cost):
        f = [v, len(graph[v]), 1, cost]
        rev = [u, len(graph[u]), 0, -cost]
        graph[u].append(f)
        graph[v].append(rev)
        return f
    for i in range(n):
        edge(source, i, Fraction(0))
    for (i, j), w in sorted(weights.items()):
        refs[i,j] = edge(i, n+j, -w)
    for j in range(m):
        edge(n+j, sink, Fraction(0))
    while True:
        dist = [None]*len(graph)
        prev = [None]*len(graph)
        dist[source] = Fraction(0)
        for _ in range(len(graph)-1):
            changed = False
            for u, edges in enumerate(graph):
                if dist[u] is None:
                    continue
                for k, (v, _, cap, cost) in enumerate(edges):
                    if cap and (dist[v] is None or dist[u]+cost < dist[v]):
                        dist[v], prev[v] = dist[u]+cost, (u, k)
                        changed = True
            if not changed:
                break
        if dist[sink] is None:
            break
        v = sink
        while v != source:
            u, k = prev[v]
            e = graph[u][k]
            e[2] -= 1
            graph[v][e[1]][2] += 1
            v = u
    return [(i,j,weights[i,j]) for (i,j), e in sorted(refs.items()) if e[2] == 0]


def ratio(a, b):
    return float(a/b) if b else None


def evaluate(reference, predicted):
    """Both lists use the same page-local xyxy coordinate frame.

    Split/merge diagnostics are positive-area overlap adjacency (not strict
    matches and not logical equation identity); no cross-page comparison.
    """
    refs, preds = list(map(box, reference)), list(map(box, predicted))
    weights, intersections = {}, []
    ref_neighbors = [[] for _ in refs]
    pred_neighbors = [[] for _ in preds]
    for i, a in enumerate(refs):
        for j, b in enumerate(preds):
            c = intersect(a,b)
            if c is None:
                continue
            intersections.append(c)
            ref_neighbors[i].append(j)
            pred_neighbors[j].append(i)
            w = iou(a,b)
            if w >= THRESHOLD:
                weights[i,j] = w
    pairs = matching(weights, len(refs), len(preds))
    tp = len(pairs)
    fp, fn = len(preds)-tp, len(refs)-tp
    shared, ref_area, pred_area = map(union_area, (intersections, refs, preds))
    return {
        "strict": {"iou_threshold": float(THRESHOLD), "tp": tp, "fp": fp, "fn": fn,
                   "precision": ratio(tp, tp+fp), "recall": ratio(tp, tp+fn),
                   "matches": [{"reference_index": i, "prediction_index": j, "iou": float(w)}
                               for i,j,w in pairs]},
        "coverage": {"reference_union_area": float(ref_area), "prediction_union_area": float(pred_area),
                     "intersection_union_area": float(shared),
                     "reference_coverage": ratio(shared, ref_area),
                     "prediction_coverage": ratio(shared, pred_area)},
        "diagnostics": {"criterion": "POSITIVE_AREA_INTERSECTION",
                        "split_reference_indices": [i for i,v in enumerate(ref_neighbors) if len(v)>1],
                        "merge_prediction_indices": [j for j,v in enumerate(pred_neighbors) if len(v)>1]},
        "equation_group_evaluation": "NOT_EVALUATED",
        "expression_evaluation": "NOT_EVALUATED",
    }
