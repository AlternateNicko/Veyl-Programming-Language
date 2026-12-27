"""
algokit - many algorithms, one function.

    from algokit import algo

    algo("quick_sort", [3, 1, 2])                     # [1, 2, 3]
    algo("bubble_sort", [3, 2, 1], one_swap=True)     # [2, 3, 1]
    algo("binary_search", [1, 3, 5, 7], 5)            # 2
    algo("dijkstra", {"A": {"B": 4}}, "A", "B")       # (4, ['A', 'B'])

    algo("list")                  # every algorithm, grouped by category
    algo("help", "quick_sort")    # signature and options of one algorithm

Names are forgiving: "Bubble Sort", "bubble-sort" and "bubble_sort" all work.
Inputs are never modified unless you pass in_place=True to a sort.

Graph format:  {"A": {"B": 4, "C": 1}, "B": {}}   (weighted)
          or   {"A": ["B", "C"], "B": []}         (unweighted, weight 1)
Graphs are directed. For undirected graphs list both directions
(kruskal, prim and connected_components treat edges as undirected).

Standard library only. Python 3.8+.
"""

import base64
import bisect
import difflib
import hashlib
import heapq
import hmac
import inspect
import itertools
import math
import random
import zlib
from collections import Counter, deque

__all__ = ["algo"]

_ALGOS = {}    # name -> (category, function)
_ALIASES = {}  # alias -> name


def _normalize(name):
    return name.strip().lower().replace(" ", "_").replace("-", "_").replace("'", "")


def _register(category, name, *aliases):
    def wrap(func):
        _ALGOS[name] = (category, func)
        for alias in aliases:
            _ALIASES[alias] = name
        return func
    return wrap


def _resolve(name):
    key = _normalize(name)
    key = _ALIASES.get(key, key)
    if key in _ALGOS:
        return key
    close = difflib.get_close_matches(key, list(_ALGOS) + list(_ALIASES), n=3)
    hint = f" Did you mean: {', '.join(close)}?" if close else ""
    raise ValueError(f"Unknown algorithm '{name}'.{hint} Use algo('list') to see all.")


def algo(name, /, *args, **kwargs):
    """Run the algorithm called `name` with the given arguments."""
    key = _normalize(name)
    if key == "list":
        wanted = _normalize(args[0]) if args else None
        groups = {}
        for algo_name, (category, _) in _ALGOS.items():
            if wanted in (None, category):
                groups.setdefault(category, []).append(algo_name)
        return groups
    if key == "help":
        if not args:
            return __doc__
        real = _resolve(args[0])
        category, func = _ALGOS[real]
        text = f"{real} [{category}]\nalgo('{real}', ...) takes {inspect.signature(func)}"
        if category == "sorting":
            text = (f"{real} [sorting]\nalgo('{real}', data, reverse=False, key=None, "
                    "one_swap=False, return_swap=False, steps=False, stats=False, in_place=False)")
        if func.__doc__:
            text += "\n" + inspect.cleandoc(func.__doc__)
        return text
    real = _resolve(name)
    func = _ALGOS[real][1]
    try:
        inspect.signature(func).bind(*args, **kwargs)
    except TypeError as error:
        raise TypeError(f"{real}: {error}. See algo('help', '{real}').") from None
    return func(*args, **kwargs)


# =====================================================================
# SORTING
# Swap-based sorts are generators: they compare with gt(i, j) and yield
# each pair of indexes to swap. The caller performs the swap, which is
# what makes one_swap / steps / stats work for all of them.
# =====================================================================

def _bubble(a, gt):
    for end in range(len(a) - 1, 0, -1):
        swapped = False
        for i in range(end):
            if gt(a[i], a[i + 1]):
                swapped = True
                yield i, i + 1
        if not swapped:
            return


def _cocktail(a, gt):
    lo, hi = 0, len(a) - 1
    while lo < hi:
        for i in range(lo, hi):
            if gt(a[i], a[i + 1]):
                yield i, i + 1
        hi -= 1
        for i in range(hi, lo, -1):
            if gt(a[i - 1], a[i]):
                yield i - 1, i
        lo += 1


def _selection(a, gt):
    for i in range(len(a) - 1):
        best = i
        for j in range(i + 1, len(a)):
            if gt(a[best], a[j]):
                best = j
        if best != i:
            yield i, best


def _insertion(a, gt):
    for i in range(1, len(a)):
        j = i
        while j > 0 and gt(a[j - 1], a[j]):
            yield j - 1, j
            j -= 1


def _gnome(a, gt):
    i = 1
    while i < len(a):
        if i > 0 and gt(a[i - 1], a[i]):
            yield i - 1, i
            i -= 1
        else:
            i += 1


def _comb(a, gt):
    gap, swapped = len(a), True
    while gap > 1 or swapped:
        gap = max(1, int(gap / 1.3))
        swapped = False
        for i in range(len(a) - gap):
            if gt(a[i], a[i + gap]):
                swapped = True
                yield i, i + gap


def _shell(a, gt):
    gap = len(a) // 2
    while gap:
        for i in range(gap, len(a)):
            j = i
            while j >= gap and gt(a[j - gap], a[j]):
                yield j - gap, j
                j -= gap
        gap //= 2


def _odd_even(a, gt):
    done = False
    while not done:
        done = True
        for start in (1, 0):
            for i in range(start, len(a) - 1, 2):
                if gt(a[i], a[i + 1]):
                    done = False
                    yield i, i + 1


def _quick(a, gt):
    stack = [(0, len(a) - 1)]
    while stack:
        lo, hi = stack.pop()
        if lo >= hi:
            continue
        pivot = a[(lo + hi) // 2]
        i, j = lo, hi
        while i <= j:
            while gt(pivot, a[i]):
                i += 1
            while gt(a[j], pivot):
                j -= 1
            if i <= j:
                if gt(a[i], a[j]):
                    yield i, j
                i += 1
                j -= 1
        stack.append((i, hi))
        stack.append((lo, j))


def _heap(a, gt):
    # Skip the tail that is already in its final place, so that repeated
    # one_swap calls keep making progress instead of undoing each other.
    prefix_max = []
    for x in a:
        prefix_max.append(x if not prefix_max or gt(x, prefix_max[-1]) else prefix_max[-1])
    size = len(a)
    while size > 1:
        last = size - 1
        if gt(prefix_max[last - 1], a[last]):
            break
        size -= 1
    if size <= 1:
        return

    def sift(root, n):
        while 2 * root + 1 < n:
            child = 2 * root + 1
            if child + 1 < n and gt(a[child + 1], a[child]):
                child += 1
            if not gt(a[child], a[root]):
                return
            yield root, child
            root = child

    for root in range(size // 2 - 1, -1, -1):
        yield from sift(root, size)
    for end in range(size - 1, 0, -1):
        if gt(a[0], a[end]):
            yield 0, end
        yield from sift(0, end)


def _cycle(a, gt):
    for start in range(len(a) - 1):
        while True:
            item = a[start]
            pos = start + sum(1 for k in range(start + 1, len(a)) if gt(item, a[k]))
            if pos == start:
                break
            while not gt(item, a[pos]) and not gt(a[pos], item):
                pos += 1  # step over duplicates
            yield start, pos


# Sorts that move data without swapping: they return a new list.

def _merge(a, gt):
    if len(a) <= 1:
        return a
    mid = len(a) // 2
    left, right = _merge(a[:mid], gt), _merge(a[mid:], gt)
    out, i, j = [], 0, 0
    while i < len(left) and j < len(right):
        if gt(left[i], right[j]):
            out.append(right[j])
            j += 1
        else:
            out.append(left[i])
            i += 1
    return out + left[i:] + right[j:]


def _tim(a, gt):
    cmp = lambda x, y: 1 if gt(x, y) else -1 if gt(y, x) else 0

    class Wrapped:
        def __init__(self, v):
            self.v = v

        def __lt__(self, other):
            return cmp(self.v, other.v) < 0

    return [w.v for w in sorted(map(Wrapped, a))]


def _require_ints(keys, name):
    if not all(isinstance(k, int) for k in keys):
        raise TypeError(f"{name} needs integers (or a key function returning integers)")


def _counting(items, key):
    keys = [key(x) for x in items]
    _require_ints(keys, "counting_sort")
    if not keys:
        return []
    low = min(keys)
    buckets = [[] for _ in range(max(keys) - low + 1)]
    for k, x in zip(keys, items):
        buckets[k - low].append(x)
    return [x for b in buckets for x in b]


def _radix(items, key):
    keys = [key(x) for x in items]
    _require_ints(keys, "radix_sort")
    if not keys:
        return []
    low = min(keys)
    pairs = [(k - low, x) for k, x in zip(keys, items)]
    shift, top = 0, max(k for k, _ in pairs)
    while top >> shift:
        buckets = [[] for _ in range(256)]
        for pair in pairs:
            buckets[(pair[0] >> shift) & 255].append(pair)
        pairs = [p for b in buckets for p in b]
        shift += 8
    return [x for _, x in pairs]


def _bucket(items, key):
    if not items:
        return []
    keys = [key(x) for x in items]
    low, high, n = min(keys), max(keys), len(items)
    buckets = [[] for _ in range(n)]
    for k, x in zip(keys, items):
        index = 0 if high == low else min(n - 1, int((k - low) / (high - low) * n))
        buckets[index].append(x)
    return [x for b in buckets for x in sorted(b, key=key)]


def _make_sort(name, engine, kind):
    def run(data, *, reverse=False, key=None, one_swap=False, return_swap=False,
            steps=False, stats=False, in_place=False):
        if in_place and not isinstance(data, list):
            raise TypeError("in_place=True needs a list")
        if return_swap and not one_swap:
            raise ValueError("return_swap only works with one_swap=True")
        if one_swap and (steps or stats):
            raise ValueError("one_swap can't be combined with steps or stats")
        if kind != "swap" and (one_swap or steps or stats):
            raise ValueError(f"{name} doesn't work by swapping, so one_swap, steps "
                             "and stats aren't available. Try bubble_sort, quick_sort, etc.")
        a = data if in_place else list(data)
        key_of = key or (lambda x: x)
        counts = {"comparisons": 0, "swaps": 0}

        def gt(x, y):
            counts["comparisons"] += 1
            if reverse:
                x, y = y, x
            return key_of(x) > key_of(y)

        if kind == "swap":
            history = [list(a)] if steps else None
            performed = None
            for i, j in engine(a, gt):
                a[i], a[j] = a[j], a[i]
                counts["swaps"] += 1
                if steps:
                    history.append(list(a))
                if one_swap:
                    performed = (i, j)
                    break
            if return_swap:
                return a, performed
            if steps and stats:
                return a, {**counts, "steps": history}
            if steps:
                return history
            if stats:
                return a, counts
            return a

        if kind == "compare":
            result = engine(list(a), gt)
        else:  # distribution sorts; reversing twice keeps them stable
            source = list(a)[::-1] if reverse else list(a)
            result = engine(source, key_of)
            if reverse:
                result.reverse()
        a[:] = result
        return a

    return run


for _kind, _table in (
    ("swap", {"bubble": _bubble, "cocktail": _cocktail, "selection": _selection,
              "insertion": _insertion, "gnome": _gnome, "comb": _comb, "shell": _shell,
              "odd_even": _odd_even, "quick": _quick, "heap": _heap, "cycle": _cycle}),
    ("compare", {"merge": _merge, "tim": _tim}),
    ("distribution", {"counting": _counting, "radix": _radix, "bucket": _bucket}),
):
    for _short, _engine in _table.items():
        _full = f"{_short}_sort"
        _register("sorting", _full, _short)(_make_sort(_full, _engine, _kind))


# =====================================================================
# SEARCHING AND SELECTION   (return an index, or -1 when not found)
# =====================================================================

@_register("searching", "linear_search", "linear")
def _linear_search(data, target, *, find_all=False):
    hits = (i for i, x in enumerate(data) if x == target)
    return list(hits) if find_all else next(hits, -1)


@_register("searching", "binary_search", "binary")
def _binary_search(data, target, *, mode="first"):
    """data must be sorted ascending. mode: 'first', 'last' or 'insert'."""
    if mode == "insert":
        return bisect.bisect_left(data, target)
    if mode not in ("first", "last"):
        raise ValueError("mode must be 'first', 'last' or 'insert'")
    i = bisect.bisect_left(data, target) if mode == "first" else bisect.bisect_right(data, target) - 1
    return i if 0 <= i < len(data) and data[i] == target else -1


@_register("searching", "jump_search")
def _jump_search(data, target):
    """data must be sorted ascending."""
    n = len(data)
    step = max(1, math.isqrt(n))
    start = 0
    while start < n and data[min(start + step, n) - 1] < target:
        start += step
    for i in range(start, min(start + step, n)):
        if data[i] == target:
            return i
    return -1


@_register("searching", "exponential_search")
def _exponential_search(data, target):
    """data must be sorted ascending."""
    bound = 1
    while bound < len(data) and data[bound] < target:
        bound *= 2
    i = bisect.bisect_left(data, target, bound // 2, min(bound + 1, len(data)))
    return i if i < len(data) and data[i] == target else -1


@_register("searching", "interpolation_search")
def _interpolation_search(data, target):
    """data must be sorted ascending numbers."""
    lo, hi = 0, len(data) - 1
    while lo <= hi and data[lo] <= target <= data[hi]:
        if data[lo] == data[hi]:
            return lo if data[lo] == target else -1
        pos = lo + int((target - data[lo]) * (hi - lo) / (data[hi] - data[lo]))
        pos = max(lo, min(hi, pos))
        if data[pos] == target:
            return pos
        if data[pos] < target:
            lo = pos + 1
        else:
            hi = pos - 1
    return -1


@_register("searching", "ternary_search")
def _ternary_search(func, low, high, *, mode="max", tolerance=1e-9):
    """Find x giving the max (or min) of a function with a single peak (or valley)."""
    if mode not in ("max", "min"):
        raise ValueError("mode must be 'max' or 'min'")
    sign = 1 if mode == "max" else -1
    for _ in range(300):
        if high - low <= tolerance:
            break
        third = (high - low) / 3
        a, b = low + third, high - third
        if sign * func(a) < sign * func(b):
            low = a
        else:
            high = b
    return (low + high) / 2


@_register("searching", "quickselect", "kth_smallest")
def _quickselect(data, k, *, largest=False):
    """The k-th smallest (or largest) value. k starts at 1."""
    items = list(data)
    if not 1 <= k <= len(items):
        raise ValueError("k must be between 1 and len(data)")
    index = len(items) - k if largest else k - 1
    while True:
        pivot = random.choice(items)
        lows = [x for x in items if x < pivot]
        pivots = [x for x in items if x == pivot]
        if index < len(lows):
            items = lows
        elif index < len(lows) + len(pivots):
            return pivot
        else:
            index -= len(lows) + len(pivots)
            items = [x for x in items if x > pivot]


# =====================================================================
# GRAPHS
# =====================================================================

def _graph(graph, undirected=False):
    g = {}
    for node, edges in graph.items():
        g.setdefault(node, {})
        pairs = edges.items() if isinstance(edges, dict) else ((e, 1) for e in edges)
        for other, weight in pairs:
            g.setdefault(other, {})
            g[node][other] = min(weight, g[node].get(other, weight))
            if undirected:
                g[other][node] = min(weight, g[other].get(node, weight))
    return g


def _check_nodes(g, *nodes):
    for node in nodes:
        if node is not None and node not in g:
            raise ValueError(f"Node {node!r} is not in the graph")


def _path(parent, goal):
    path = []
    while goal is not None:
        path.append(goal)
        goal = parent[goal]
    return path[::-1]


@_register("graph", "bfs", "breadth_first_search")
def _bfs(graph, start, goal=None):
    """Visit order, or with goal: the path with the fewest edges (None if unreachable)."""
    g = _graph(graph)
    _check_nodes(g, start, goal)
    parent, queue, order = {start: None}, deque([start]), []
    while queue:
        node = queue.popleft()
        order.append(node)
        if goal is not None and node == goal:
            return _path(parent, goal)
        for nxt in g[node]:
            if nxt not in parent:
                parent[nxt] = node
                queue.append(nxt)
    return order if goal is None else None


@_register("graph", "dfs", "depth_first_search")
def _dfs(graph, start, goal=None):
    """Visit order, or with goal: some path to it (None if unreachable)."""
    g = _graph(graph)
    _check_nodes(g, start, goal)
    parent, order, stack = {}, [], [(start, None)]
    while stack:
        node, came_from = stack.pop()
        if node in parent:
            continue
        parent[node] = came_from
        order.append(node)
        if goal is not None and node == goal:
            return _path(parent, goal)
        stack.extend((nxt, node) for nxt in reversed(list(g[node])) if nxt not in parent)
    return order if goal is None else None


def _best_first(g, start, goal, heuristic):
    if any(w < 0 for edges in g.values() for w in edges.values()):
        raise ValueError("Negative edge weight: use bellman_ford")
    dist, parent = {start: 0}, {start: None}
    tie = itertools.count()
    heap = [(heuristic(start), next(tie), 0, start)]
    while heap:
        _, _, d, node = heapq.heappop(heap)
        if d > dist[node]:
            continue
        if goal is not None and node == goal:
            break
        for nxt, w in g[node].items():
            if d + w < dist.get(nxt, math.inf):
                dist[nxt], parent[nxt] = d + w, node
                heapq.heappush(heap, (d + w + heuristic(nxt), next(tie), d + w, nxt))
    return dist, parent


@_register("graph", "dijkstra")
def _dijkstra(graph, start, goal=None):
    """All distances from start, or with goal: (distance, path)."""
    g = _graph(graph)
    _check_nodes(g, start, goal)
    dist, parent = _best_first(g, start, goal, lambda n: 0)
    if goal is None:
        return dist
    return (dist[goal], _path(parent, goal)) if goal in dist else (math.inf, None)


@_register("graph", "a_star", "astar")
def _a_star(graph, start, goal, heuristic=None):
    """(distance, path). heuristic(node) must never overestimate the remaining cost."""
    g = _graph(graph)
    _check_nodes(g, start, goal)
    dist, parent = _best_first(g, start, goal, heuristic or (lambda n: 0))
    return (dist[goal], _path(parent, goal)) if goal in dist else (math.inf, None)


@_register("graph", "bellman_ford")
def _bellman_ford(graph, start, goal=None):
    """Like dijkstra but allows negative weights. Raises on a reachable negative cycle."""
    g = _graph(graph)
    _check_nodes(g, start, goal)
    dist, parent = {start: 0}, {start: None}
    for _ in range(len(g)):
        changed = False
        for u in list(dist):
            for v, w in g[u].items():
                if dist[u] + w < dist.get(v, math.inf):
                    dist[v], parent[v], changed = dist[u] + w, u, True
        if not changed:
            break
    else:
        raise ValueError("Graph has a negative cycle")
    if goal is None:
        return dist
    return (dist[goal], _path(parent, goal)) if goal in dist else (math.inf, None)


@_register("graph", "floyd_warshall")
def _floyd_warshall(graph):
    """Shortest distance between every pair: result[a][b]."""
    g = _graph(graph)
    d = {u: {v: 0 if u == v else math.inf for v in g} for u in g}
    for u in g:
        for v, w in g[u].items():
            d[u][v] = min(d[u][v], w)
    for k in g:
        for i in g:
            for j in g:
                if d[i][k] + d[k][j] < d[i][j]:
                    d[i][j] = d[i][k] + d[k][j]
    if any(d[n][n] < 0 for n in g):
        raise ValueError("Graph has a negative cycle")
    return d


def _kahn(g):
    indegree = {n: 0 for n in g}
    for u in g:
        for v in g[u]:
            indegree[v] += 1
    queue = deque(n for n in g if indegree[n] == 0)
    order = []
    while queue:
        u = queue.popleft()
        order.append(u)
        for v in g[u]:
            indegree[v] -= 1
            if indegree[v] == 0:
                queue.append(v)
    return order


@_register("graph", "topological_sort", "toposort")
def _topological_sort(graph):
    g = _graph(graph)
    order = _kahn(g)
    if len(order) != len(g):
        raise ValueError("Graph has a cycle, so no topological order exists")
    return order


@_register("graph", "has_cycle")
def _has_cycle(graph):
    """Cycle check for a directed graph."""
    g = _graph(graph)
    return len(_kahn(g)) != len(g)


@_register("graph", "connected_components")
def _connected_components(graph):
    g = _graph(graph, undirected=True)
    seen, groups = set(), []
    for start in g:
        if start not in seen:
            group = _dfs(g, start)
            seen.update(group)
            groups.append(group)
    return groups


@_register("graph", "strongly_connected_components", "scc", "kosaraju")
def _scc(graph):
    g = _graph(graph)
    seen, finished = set(), []
    for root in g:
        if root in seen:
            continue
        seen.add(root)
        stack = [(root, iter(g[root]))]
        while stack:
            node, children = stack[-1]
            for child in children:
                if child not in seen:
                    seen.add(child)
                    stack.append((child, iter(g[child])))
                    break
            else:
                stack.pop()
                finished.append(node)
    reverse = {n: [] for n in g}
    for u in g:
        for v in g[u]:
            reverse[v].append(u)
    seen, groups = set(), []
    for root in reversed(finished):
        if root in seen:
            continue
        seen.add(root)
        group, stack = [], [root]
        while stack:
            node = stack.pop()
            group.append(node)
            for nxt in reverse[node]:
                if nxt not in seen:
                    seen.add(nxt)
                    stack.append(nxt)
        groups.append(group)
    return groups


@_register("graph", "bipartite", "two_coloring")
def _bipartite(graph):
    """A {node: 0 or 1} colouring, or None if the graph isn't bipartite."""
    g = _graph(graph, undirected=True)
    color = {}
    for start in g:
        if start in color:
            continue
        color[start], queue = 0, deque([start])
        while queue:
            u = queue.popleft()
            for v in g[u]:
                if v not in color:
                    color[v] = 1 - color[u]
                    queue.append(v)
                elif color[v] == color[u]:
                    return None
    return color


@_register("graph", "kruskal")
def _kruskal(graph):
    """Minimum spanning tree (or forest): (total_weight, edges)."""
    g = _graph(graph, undirected=True)
    root = {n: n for n in g}

    def find(x):
        while root[x] != x:
            root[x] = root[root[x]]
            x = root[x]
        return x

    edges = sorted(((w, u, v) for u in g for v, w in g[u].items()), key=lambda e: e[0])
    total, chosen = 0, []
    for w, u, v in edges:
        a, b = find(u), find(v)
        if a != b:
            root[a] = b
            total += w
            chosen.append((u, v, w))
    return total, chosen


@_register("graph", "prim")
def _prim(graph, start=None):
    """Minimum spanning tree of the part connected to start: (total_weight, edges)."""
    g = _graph(graph, undirected=True)
    _check_nodes(g, start)
    if not g:
        return 0, []
    start = next(iter(g)) if start is None else start
    seen, total, chosen, tie = {start}, 0, [], itertools.count()
    heap = [(w, next(tie), start, v) for v, w in g[start].items()]
    heapq.heapify(heap)
    while heap:
        w, _, u, v = heapq.heappop(heap)
        if v not in seen:
            seen.add(v)
            total += w
            chosen.append((u, v, w))
            for nxt, weight in g[v].items():
                if nxt not in seen:
                    heapq.heappush(heap, (weight, next(tie), v, nxt))
    return total, chosen


@_register("graph", "max_flow", "edmonds_karp", "ford_fulkerson")
def _max_flow(graph, source, sink):
    """Edge weights are capacities (must be >= 0)."""
    g = _graph(graph)
    _check_nodes(g, source, sink)
    if source == sink:
        raise ValueError("source and sink must differ")
    residual = {u: dict(g[u]) for u in g}
    for u in g:
        for v in g[u]:
            residual[v].setdefault(u, 0)
    flow = 0
    while True:
        parent, queue = {source: None}, deque([source])
        while queue and sink not in parent:
            u = queue.popleft()
            for v, cap in residual[u].items():
                if cap > 0 and v not in parent:
                    parent[v] = u
                    queue.append(v)
        if sink not in parent:
            return flow
        path = _path(parent, sink)
        push = min(residual[u][v] for u, v in zip(path, path[1:]))
        for u, v in zip(path, path[1:]):
            residual[u][v] -= push
            residual[v][u] += push
        flow += push


@_register("graph", "grid_path", "maze_solve")
def _grid_path(grid, start, goal, *, wall=1, diagonal=False):
    """Shortest path (fewest moves) on a 2D grid. Cells are (row, col). None if blocked."""
    start, goal = tuple(start), tuple(goal)

    def open_cell(r, c):
        return 0 <= r < len(grid) and 0 <= c < len(grid[r]) and grid[r][c] != wall

    if not open_cell(*start) or not open_cell(*goal):
        return None
    moves = [(1, 0), (-1, 0), (0, 1), (0, -1)]
    if diagonal:
        moves += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
    parent, queue = {start: None}, deque([start])
    while queue:
        cell = queue.popleft()
        if cell == goal:
            return _path(parent, goal)
        for dr, dc in moves:
            nxt = (cell[0] + dr, cell[1] + dc)
            if nxt not in parent and open_cell(*nxt):
                parent[nxt] = cell
                queue.append(nxt)
    return None


# =====================================================================
# DYNAMIC PROGRAMMING AND GREEDY
# =====================================================================

@_register("dynamic_programming", "fibonacci", "fib")
def _fibonacci(n, *, sequence=False, mod=None):
    """The n-th number (F0=0). sequence=True returns F0..Fn."""
    if n < 0:
        raise ValueError("n must be >= 0")
    a, b, seq = 0, 1, []
    for _ in range(n + 1):
        seq.append(a % mod if mod else a)
        a, b = b, a + b
        if mod:
            a, b = a % mod, b % mod
    return seq if sequence else seq[-1]


@_register("dynamic_programming", "knapsack")
def _knapsack(weights, values, capacity, *, mode="01"):
    """mode '01', 'unbounded' (integer weights) or 'fractional'.
    Returns (best_value, chosen item indexes); fractional gives (index, fraction)."""
    if len(weights) != len(values):
        raise ValueError("weights and values must be the same length")
    if any(w <= 0 for w in weights) or capacity < 0:
        raise ValueError("weights must be positive and capacity >= 0")
    n = len(weights)
    if mode == "fractional":
        total, room, picked = 0, capacity, []
        for i in sorted(range(n), key=lambda i: values[i] / weights[i], reverse=True):
            if room <= 0 or values[i] <= 0:
                break
            part = min(1, room / weights[i])
            total += values[i] * part
            room -= weights[i] * part
            picked.append((i, part))
        return total, picked
    if mode == "01":
        best = [0] * (capacity + 1)
        take = [[False] * (capacity + 1) for _ in range(n)]
        for i in range(n):
            for c in range(capacity, weights[i] - 1, -1):
                candidate = best[c - weights[i]] + values[i]
                if candidate > best[c]:
                    best[c], take[i][c] = candidate, True
        c, picked = capacity, []
        for i in range(n - 1, -1, -1):
            if take[i][c]:
                picked.append(i)
                c -= weights[i]
        return best[capacity], picked[::-1]
    if mode == "unbounded":
        best, choice = [0] * (capacity + 1), [None] * (capacity + 1)
        for c in range(1, capacity + 1):
            best[c] = best[c - 1]
            for i in range(n):
                if weights[i] <= c and best[c - weights[i]] + values[i] > best[c]:
                    best[c], choice[c] = best[c - weights[i]] + values[i], i
        c, picked = capacity, []
        while c > 0:
            if choice[c] is None:
                c -= 1
            else:
                picked.append(choice[c])
                c -= weights[choice[c]]
        return best[capacity], picked
    raise ValueError("mode must be '01', 'unbounded' or 'fractional'")


@_register("dynamic_programming", "coin_change")
def _coin_change(coins, amount, *, mode="min"):
    """mode 'min' returns the fewest coins as a list (None if impossible); 'ways' counts them."""
    if any(c <= 0 for c in coins) or amount < 0:
        raise ValueError("coins must be positive and amount >= 0")
    if mode == "ways":
        ways = [1] + [0] * amount
        for coin in set(coins):
            for a in range(coin, amount + 1):
                ways[a] += ways[a - coin]
        return ways[amount]
    if mode != "min":
        raise ValueError("mode must be 'min' or 'ways'")
    best = [[]] + [None] * amount
    for a in range(1, amount + 1):
        for coin in coins:
            if coin <= a and best[a - coin] is not None:
                if best[a] is None or len(best[a - coin]) + 1 < len(best[a]):
                    best[a] = best[a - coin] + [coin]
    return best[amount]


@_register("dynamic_programming", "lcs", "longest_common_subsequence")
def _lcs(a, b):
    n, m = len(a), len(b)
    t = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            t[i][j] = t[i + 1][j + 1] + 1 if a[i] == b[j] else max(t[i + 1][j], t[i][j + 1])
    i = j = 0
    out = []
    while i < n and j < m:
        if a[i] == b[j]:
            out.append(a[i])
            i, j = i + 1, j + 1
        elif t[i + 1][j] >= t[i][j + 1]:
            i += 1
        else:
            j += 1
    return "".join(out) if isinstance(a, str) and isinstance(b, str) else out


@_register("dynamic_programming", "longest_common_substring")
def _longest_common_substring(a, b):
    best, end, previous = 0, 0, [0] * (len(b) + 1)
    for i, x in enumerate(a, 1):
        row = [0] * (len(b) + 1)
        for j, y in enumerate(b, 1):
            if x == y:
                row[j] = previous[j - 1] + 1
                if row[j] > best:
                    best, end = row[j], i
        previous = row
    return a[end - best:end]


@_register("dynamic_programming", "lis", "longest_increasing_subsequence")
def _lis(data, *, strict=True):
    data = list(data)
    tails, tail_index, parent = [], [], []
    find = bisect.bisect_left if strict else bisect.bisect_right
    for i, x in enumerate(data):
        pos = find(tails, x)
        parent.append(tail_index[pos - 1] if pos else None)
        if pos == len(tails):
            tails.append(x)
            tail_index.append(i)
        else:
            tails[pos], tail_index[pos] = x, i
    out, i = [], tail_index[-1] if tail_index else None
    while i is not None:
        out.append(data[i])
        i = parent[i]
    return out[::-1]


@_register("dynamic_programming", "edit_distance", "levenshtein")
def _edit_distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        diagonal, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            diagonal, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, diagonal + (x != y))
    return row[-1]


@_register("dynamic_programming", "max_subarray", "kadane")
def _max_subarray(data):
    """(best_sum, start, end) with data[start:end] being the subarray."""
    if not data:
        raise ValueError("data must not be empty")
    best, current, start = (data[0], 0, 1), 0, 0
    for i, x in enumerate(data):
        if current <= 0:
            current, start = x, i
        else:
            current += x
        if current > best[0]:
            best = (current, start, i + 1)
    return best


@_register("dynamic_programming", "subset_sum")
def _subset_sum(numbers, target):
    """A list of numbers adding up to target, or None."""
    reach = {0: []}
    for x in numbers:
        for total, picked in list(reach.items()):
            reach.setdefault(total + x, picked + [x])
    return reach.get(target)


@_register("dynamic_programming", "matrix_chain")
def _matrix_chain(dims):
    """dims [10, 20, 30] means a 10x20 and a 20x30 matrix. Returns (cost, bracketing)."""
    n = len(dims) - 1
    if n < 1:
        raise ValueError("need at least two dimensions")
    best = {(i, i): (0, f"M{i + 1}") for i in range(n)}
    for length in range(2, n + 1):
        for i in range(n - length + 1):
            j = i + length - 1
            best[i, j] = min(
                ((best[i, k][0] + best[k + 1, j][0] + dims[i] * dims[k + 1] * dims[j + 1],
                  f"({best[i, k][1]} x {best[k + 1, j][1]})") for k in range(i, j)),
                key=lambda option: option[0])
    return best[0, n - 1]


@_register("greedy", "interval_scheduling", "activity_selection")
def _interval_scheduling(intervals):
    """The largest set of non-overlapping (start, end) intervals."""
    chosen, last_end = [], -math.inf
    for start, end in sorted(intervals, key=lambda i: (i[1], i[0])):
        if start >= last_end:
            chosen.append((start, end))
            last_end = end
    return chosen


@_register("greedy", "merge_intervals")
def _merge_intervals(intervals):
    out = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


@_register("greedy", "min_meeting_rooms")
def _min_meeting_rooms(intervals):
    ends = []
    for start, end in sorted(intervals):
        if ends and ends[0] <= start:
            heapq.heapreplace(ends, end)
        else:
            heapq.heappush(ends, end)
    return len(ends)


# =====================================================================
# STRINGS
# =====================================================================

def _prefix_table(pattern):
    table, k = [0] * len(pattern), 0
    for i in range(1, len(pattern)):
        while k and pattern[i] != pattern[k]:
            k = table[k - 1]
        k += pattern[i] == pattern[k]
        table[i] = k
    return table


def _need_pattern(pattern):
    if not pattern:
        raise ValueError("pattern must not be empty")


@_register("string", "kmp", "knuth_morris_pratt")
def _kmp(text, pattern):
    """All start indexes of pattern in text (overlaps included)."""
    _need_pattern(pattern)
    table, k, hits = _prefix_table(pattern), 0, []
    for i, ch in enumerate(text):
        while k and ch != pattern[k]:
            k = table[k - 1]
        k += ch == pattern[k]
        if k == len(pattern):
            hits.append(i - k + 1)
            k = table[k - 1]
    return hits


@_register("string", "rabin_karp")
def _rabin_karp(text, pattern):
    _need_pattern(pattern)
    n, m = len(text), len(pattern)
    if m > n:
        return []
    base, mod = 257, (1 << 61) - 1
    lead = pow(base, m - 1, mod)
    want = have = 0
    for i in range(m):
        want = (want * base + ord(pattern[i])) % mod
        have = (have * base + ord(text[i])) % mod
    hits = []
    for i in range(n - m + 1):
        if want == have and text[i:i + m] == pattern:
            hits.append(i)
        if i + m < n:
            have = ((have - ord(text[i]) * lead) * base + ord(text[i + m])) % mod
    return hits


@_register("string", "boyer_moore", "horspool")
def _horspool(text, pattern):
    """Boyer-Moore-Horspool variant."""
    _need_pattern(pattern)
    m = len(pattern)
    shift = {ch: m - 1 - i for i, ch in enumerate(pattern[:-1])}
    i, hits = 0, []
    while i <= len(text) - m:
        if text[i:i + m] == pattern:
            hits.append(i)
        i += shift.get(text[i + m - 1], m)
    return hits


@_register("string", "z_function")
def _z_function(s):
    z = [0] * len(s)
    left = right = 0
    for i in range(1, len(s)):
        if i < right:
            z[i] = min(right - i, z[i - left])
        while i + z[i] < len(s) and s[z[i]] == s[i + z[i]]:
            z[i] += 1
        if i + z[i] > right:
            left, right = i, i + z[i]
    if s:
        z[0] = len(s)
    return z


@_register("string", "longest_palindrome", "manacher")
def _manacher(s):
    t = [None]
    for ch in s:
        t += [ch, None]
    radius = [0] * len(t)
    center = right = 0
    for i in range(len(t)):
        if i < right:
            radius[i] = min(right - i, radius[2 * center - i])
        while (i - radius[i] - 1 >= 0 and i + radius[i] + 1 < len(t)
               and t[i - radius[i] - 1] == t[i + radius[i] + 1]):
            radius[i] += 1
        if i + radius[i] > right:
            center, right = i, i + radius[i]
    length, middle = max((r, i) for i, r in enumerate(radius))
    start = (middle - length) // 2
    return s[start:start + length]


@_register("string", "is_palindrome")
def _is_palindrome(s, *, ignore_case=True, only_alnum=True):
    s = str(s)
    if only_alnum:
        s = "".join(c for c in s if c.isalnum())
    if ignore_case:
        s = s.casefold()
    return s == s[::-1]


@_register("string", "anagram_groups")
def _anagram_groups(words):
    groups = {}
    for word in words:
        groups.setdefault("".join(sorted(word.casefold())), []).append(word)
    return list(groups.values())


@_register("string", "autocomplete", "prefix_search")
def _autocomplete(words, prefix, *, limit=None):
    ordered = sorted(set(words))
    out = []
    for word in ordered[bisect.bisect_left(ordered, prefix):]:
        if not word.startswith(prefix) or (limit is not None and len(out) >= limit):
            break
        out.append(word)
    return out


@_register("string", "fuzzy_match")
def _fuzzy_match(word, choices, *, limit=3, cutoff=0.6):
    return difflib.get_close_matches(word, choices, n=limit, cutoff=cutoff)


# =====================================================================
# ENCODING, CIPHERS, COMPRESSION, HASHING
# Ciphers here are for learning. Don't use them to protect real data.
# =====================================================================

def _check_mode(mode):
    if mode not in ("encode", "decode"):
        raise ValueError("mode must be 'encode' or 'decode'")


@_register("encoding", "caesar", "caesar_cipher")
def _caesar(text, shift=3, *, mode="encode"):
    _check_mode(mode)
    if mode == "decode":
        shift = -shift
    out = []
    for ch in text:
        if ch.isascii() and ch.isalpha():
            base = ord("A" if ch.isupper() else "a")
            ch = chr((ord(ch) - base + shift) % 26 + base)
        out.append(ch)
    return "".join(out)


@_register("encoding", "vigenere", "vigenere_cipher")
def _vigenere(text, key, *, mode="encode"):
    _check_mode(mode)
    if not key or not (key.isascii() and key.isalpha()):
        raise ValueError("key must contain only letters A-Z")
    shifts = itertools.cycle(ord(c) - ord("a") for c in key.lower())
    return "".join(
        _caesar(ch, next(shifts), mode=mode) if ch.isascii() and ch.isalpha() else ch
        for ch in text)


@_register("encoding", "base64")
def _base64(data, *, mode="encode"):
    """Text or bytes. Decoding returns text when it is valid UTF-8, else bytes."""
    _check_mode(mode)
    if mode == "encode":
        raw = data.encode() if isinstance(data, str) else data
        return base64.b64encode(raw).decode()
    raw = base64.b64decode(data, validate=True)
    try:
        return raw.decode()
    except UnicodeDecodeError:
        return raw


@_register("encoding", "rle", "run_length_encoding")
def _rle(data, *, mode="encode"):
    """Encodes to a list of (item, count) pairs."""
    _check_mode(mode)
    if mode == "encode":
        return [(item, sum(1 for _ in run)) for item, run in itertools.groupby(data)]
    out = [item for item, count in data for _ in range(count)]
    return "".join(out) if all(isinstance(x, str) for x in out) else out


@_register("encoding", "huffman")
def _huffman(data, codes=None, *, mode="encode"):
    """Encode text to (bits, codes). Decode with algo('huffman', bits, codes, mode='decode')."""
    _check_mode(mode)
    if mode == "decode":
        if codes is None:
            raise ValueError("decoding needs the codes table")
        reverse = {v: k for k, v in codes.items()}
        out, current = [], ""
        for bit in data:
            current += bit
            if current in reverse:
                out.append(reverse[current])
                current = ""
        if current:
            raise ValueError("bit string ends in the middle of a code")
        return "".join(out)
    tie = itertools.count()
    heap = [(n, next(tie), {ch: ""}) for ch, n in Counter(data).items()]
    heapq.heapify(heap)
    if len(heap) == 1:
        codes = {ch: "0" for ch in heap[0][2]}
    else:
        while len(heap) > 1:
            n1, _, left = heapq.heappop(heap)
            n2, _, right = heapq.heappop(heap)
            merged = {c: "0" + b for c, b in left.items()}
            merged.update({c: "1" + b for c, b in right.items()})
            heapq.heappush(heap, (n1 + n2, next(tie), merged))
        codes = heap[0][2] if heap else {}
    return "".join(codes[c] for c in data), codes


@_register("encoding", "compress", "deflate", "zlib")
def _compress(data, *, mode="encode", level=6):
    """Real lossless compression (zlib). Takes bytes or text; decoding returns bytes."""
    _check_mode(mode)
    if mode == "decode":
        return zlib.decompress(data)
    return zlib.compress(data.encode() if isinstance(data, str) else data, level)


@_register("hashing", "hash")
def _hash(data, *, method="sha256"):
    """Any hashlib method (sha256, sha3_256, blake2b, md5...) plus 'crc32' and 'fnv1a'.
    Not for storing passwords: use algo('password_hash', ...)."""
    raw = data.encode() if isinstance(data, str) else bytes(data)
    if method == "crc32":
        return f"{zlib.crc32(raw):08x}"
    if method == "fnv1a":
        value = 0x811C9DC5
        for byte in raw:
            value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
        return f"{value:08x}"
    if method.startswith("shake"):
        raise ValueError("shake methods are not supported")
    return hashlib.new(method, raw).hexdigest()


@_register("hashing", "password_hash")
def _password_hash(password, *, verify=None, iterations=600_000):
    """Salted PBKDF2-SHA256. Pass verify=stored_string to check a password."""
    if verify is not None:
        _, rounds, salt, digest = verify.split("$")
        new = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(new, bytes.fromhex(digest))
    salt = random.SystemRandom().getrandbits(128).to_bytes(16, "big")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


@_register("validation", "luhn")
def _luhn(number):
    """Checksum used by many ID and card formats."""
    text = str(number).replace(" ", "").replace("-", "")
    if not (text.isascii() and text.isdigit()):
        return False
    total = 0
    for i, d in enumerate(map(int, reversed(text))):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


@_register("validation", "balanced_brackets")
def _balanced_brackets(text):
    pairs, stack = {")": "(", "]": "[", "}": "{"}, []
    for ch in text:
        if ch in pairs.values():
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack


# =====================================================================
# MATH AND NUMBER THEORY
# =====================================================================

@_register("math", "gcd")
def _gcd(*numbers):
    result = 0
    for n in numbers:
        result = math.gcd(result, n)
    return result


@_register("math", "lcm")
def _lcm(*numbers):
    result = 1
    for n in numbers:
        result = 0 if n == 0 or result == 0 else abs(result * n) // math.gcd(result, n)
    return result


@_register("math", "extended_gcd")
def _extended_gcd(a, b):
    """(g, x, y) with a*x + b*y == g."""
    x0, x1, y0, y1 = 1, 0, 0, 1
    while b:
        q, a, b = a // b, b, a % b
        x0, x1 = x1, x0 - q * x1
        y0, y1 = y1, y0 - q * y1
    return (a, x0, y0) if a >= 0 else (-a, -x0, -y0)


@_register("math", "mod_pow")
def _mod_pow(base, exponent, modulus):
    return pow(base, exponent, modulus)


@_register("math", "mod_inverse")
def _mod_inverse(a, m):
    if m <= 1:
        raise ValueError("modulus must be > 1")
    g, x, _ = _extended_gcd(a % m, m)
    if g != 1:
        raise ValueError("no inverse exists (numbers are not coprime)")
    return x % m


@_register("math", "sieve", "primes_up_to")
def _sieve(limit):
    if limit < 2:
        return []
    flags = bytearray([1]) * (limit + 1)
    flags[0] = flags[1] = 0
    for i in range(2, math.isqrt(limit) + 1):
        if flags[i]:
            flags[i * i::i] = bytes(len(range(i * i, limit + 1, i)))
    return [i for i, f in enumerate(flags) if f]


@_register("math", "is_prime", "miller_rabin")
def _is_prime(n):
    """Miller-Rabin. Exact below about 3.3e24, probabilistic (very reliable) above."""
    bases = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41]
    if n < 2:
        return False
    for p in bases:
        if n % p == 0:
            return n == p
    if n > 3_317_044_064_679_887_385_961_980:
        bases += [random.randrange(2, n - 1) for _ in range(30)]
    d, r = n - 1, 0
    while d % 2 == 0:
        d, r = d // 2, r + 1
    for a in bases:
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


@_register("math", "prime_factors", "factorize")
def _prime_factors(n):
    """Trial division: fine unless n has two very large prime factors."""
    if n < 1:
        raise ValueError("n must be >= 1")
    factors, d = [], 2
    while d * d <= n:
        while n % d == 0:
            factors.append(d)
            n //= d
        d += 1 if d == 2 else 2
    if n > 1:
        factors.append(n)
    return factors


@_register("math", "factorial")
def _factorial(n):
    return math.factorial(n)


@_register("math", "ncr", "binomial")
def _ncr(n, r):
    return math.comb(n, r)


@_register("math", "npr")
def _npr(n, r):
    if n < 0 or r < 0:
        raise ValueError("n and r must be >= 0")
    return 0 if r > n else math.factorial(n) // math.factorial(n - r)


@_register("math", "base_convert")
def _base_convert(number, to_base, from_base=10):
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    if not 2 <= to_base <= 36:
        raise ValueError("to_base must be 2..36")
    value = int(str(number), from_base)
    n, out = abs(value), ""
    while True:
        n, r = divmod(n, to_base)
        out = digits[r] + out
        if not n:
            return ("-" if value < 0 else "") + out


@_register("math", "newton_sqrt")
def _newton_sqrt(x, *, tolerance=1e-12):
    if x < 0:
        raise ValueError("x must be >= 0")
    if x == 0:
        return 0.0
    guess = max(x, 1.0)
    while True:
        better = (guess + x / guess) / 2
        if abs(guess - better) <= tolerance * better:
            return better
        guess = better


@_register("math", "find_root", "bisection")
def _find_root(func, low, high, *, tolerance=1e-10):
    """x where func(x) == 0, given func(low) and func(high) have opposite signs."""
    f_low, f_high = func(low), func(high)
    if f_low == 0:
        return low
    if f_high == 0:
        return high
    if (f_low > 0) == (f_high > 0):
        raise ValueError("func(low) and func(high) must have opposite signs")
    for _ in range(300):
        mid = (low + high) / 2
        f_mid = func(mid)
        if f_mid == 0 or abs(high - low) <= tolerance:
            return mid
        if (f_mid > 0) == (f_low > 0):
            low, f_low = mid, f_mid
        else:
            high = mid
    return (low + high) / 2


@_register("math", "integrate", "simpson")
def _integrate(func, a, b, *, intervals=1000):
    """Simpson's rule."""
    if intervals < 1:
        raise ValueError("intervals must be >= 1")
    n = intervals + intervals % 2
    h = (b - a) / n
    total = func(a) + func(b)
    total += sum((4 if i % 2 else 2) * func(a + i * h) for i in range(1, n))
    return total * h / 3


@_register("bit", "count_bits", "popcount")
def _count_bits(n):
    if n < 0:
        raise ValueError("n must be >= 0")
    return bin(n).count("1")


@_register("bit", "is_power_of_two")
def _is_power_of_two(n):
    return n > 0 and n & (n - 1) == 0


@_register("bit", "gray_code")
def _gray_code(bits):
    return [format(i ^ (i >> 1), f"0{bits}b") for i in range(1 << bits)] if bits else [""]


@_register("bit", "single_number")
def _single_number(data):
    """The value appearing once when every other value appears exactly twice."""
    result = 0
    for x in data:
        result ^= x
    return result


# =====================================================================
# ARRAYS AND RANDOMNESS
# =====================================================================

@_register("array", "two_sum")
def _two_sum(data, target):
    seen = {}
    for i, x in enumerate(data):
        if target - x in seen:
            return seen[target - x], i
        seen[x] = i
    return None


@_register("array", "sliding_window")
def _sliding_window(data, size, *, mode="max"):
    """mode 'max', 'min', 'sum' or 'average' for every window of the given size."""
    data = list(data)
    if size < 1:
        raise ValueError("size must be >= 1")
    if mode in ("sum", "average"):
        pre = [0] + list(itertools.accumulate(data))
        sums = [pre[i + size] - pre[i] for i in range(len(data) - size + 1)]
        return sums if mode == "sum" else [s / size for s in sums]
    if mode not in ("max", "min"):
        raise ValueError("mode must be 'max', 'min', 'sum' or 'average'")
    window, out = deque(), []
    for i, x in enumerate(data):
        while window and (data[window[-1]] <= x if mode == "max" else data[window[-1]] >= x):
            window.pop()
        window.append(i)
        if window[0] <= i - size:
            window.popleft()
        if i >= size - 1:
            out.append(data[window[0]])
    return out


@_register("array", "prefix_sum")
def _prefix_sum(data):
    return list(itertools.accumulate(data))


@_register("array", "majority_element", "boyer_moore_vote")
def _majority_element(data):
    """The value filling more than half of data, or None."""
    data = list(data)
    candidate, count = None, 0
    for x in data:
        if count == 0:
            candidate = x
        count += 1 if x == candidate else -1
    return candidate if data.count(candidate) > len(data) // 2 else None


@_register("array", "next_greater")
def _next_greater(data):
    data = list(data)
    out, stack = [None] * len(data), []
    for i, x in enumerate(data):
        while stack and data[stack[-1]] < x:
            out[stack.pop()] = x
        stack.append(i)
    return out


@_register("array", "unique", "dedupe")
def _unique(data):
    """Remove duplicates, keeping the first of each in order (items must be hashable)."""
    return list(dict.fromkeys(data))


@_register("array", "flatten")
def _flatten(data, *, depth=None):
    out = []
    stack = [(iter(data), 0)]
    while stack:
        iterator, level = stack[-1]
        for x in iterator:
            if isinstance(x, (list, tuple)) and (depth is None or level < depth):
                stack.append((iter(x), level + 1))
                break
            out.append(x)
        else:
            stack.pop()
    return out


@_register("array", "rotate")
def _rotate(data, k):
    """Rotate right by k (negative k rotates left)."""
    if not data:
        return data[:]
    k %= len(data)
    return data[-k:] + data[:-k] if k else data[:]


@_register("random", "shuffle", "fisher_yates")
def _shuffle(data, *, seed=None, one_swap=False):
    """one_swap=True swaps exactly one random pair of positions."""
    rng, a = random.Random(seed), list(data)
    if one_swap:
        if len(a) > 1:
            i, j = rng.sample(range(len(a)), 2)
            a[i], a[j] = a[j], a[i]
        return a
    for i in range(len(a) - 1, 0, -1):
        j = rng.randint(0, i)
        a[i], a[j] = a[j], a[i]
    return a


@_register("random", "reservoir_sample")
def _reservoir_sample(stream, k, *, seed=None):
    """k random items from a stream of unknown length."""
    rng, sample = random.Random(seed), []
    for i, x in enumerate(stream):
        if i < k:
            sample.append(x)
        else:
            j = rng.randint(0, i)
            if j < k:
                sample[j] = x
    return sample


@_register("random", "weighted_choice")
def _weighted_choice(items, weights, *, k=1, seed=None):
    return random.Random(seed).choices(items, weights=weights, k=k)


# =====================================================================
# BACKTRACKING AND COMBINATORICS
# =====================================================================

@_register("backtracking", "permutations")
def _permutations(data, r=None, *, unique=False):
    result = list(itertools.permutations(data, r))
    return list(dict.fromkeys(result)) if unique else result


@_register("backtracking", "combinations")
def _combinations(data, r, *, repeat=False):
    make = itertools.combinations_with_replacement if repeat else itertools.combinations
    return list(make(data, r))


@_register("backtracking", "subsets", "power_set")
def _subsets(data):
    data = list(data)
    return [list(c) for r in range(len(data) + 1) for c in itertools.combinations(data, r)]


@_register("backtracking", "n_queens")
def _n_queens(n, *, all_solutions=False):
    """Each solution lists the queen's column for every row."""
    solutions, board = [], []

    def place(row, columns, down, up):
        if row == n:
            solutions.append(board[:])
            return not all_solutions
        for c in range(n):
            if c in columns or row - c in down or row + c in up:
                continue
            board.append(c)
            if place(row + 1, columns | {c}, down | {row - c}, up | {row + c}):
                return True
            board.pop()
        return False

    place(0, set(), set(), set())
    if all_solutions:
        return solutions
    return solutions[0] if solutions else None


@_register("backtracking", "sudoku", "solve_sudoku")
def _sudoku(board):
    """9x9 list of lists with 0 for blanks. Returns a solved copy, or None."""
    if len(board) != 9 or any(len(row) != 9 for row in board):
        raise ValueError("board must be 9x9")
    grid = [list(row) for row in board]

    def options(r, c):
        used = set(grid[r]) | {grid[i][c] for i in range(9)}
        used |= {grid[i][j] for i in range(r // 3 * 3, r // 3 * 3 + 3)
                 for j in range(c // 3 * 3, c // 3 * 3 + 3)}
        return [d for d in range(1, 10) if d not in used]

    for r in range(9):
        for c in range(9):
            value = grid[r][c]
            if value:
                grid[r][c] = 0
                if value not in options(r, c):
                    return None
                grid[r][c] = value

    def solve():
        blanks = [(len(o), r, c, o) for r in range(9) for c in range(9)
                  if not grid[r][c] for o in [options(r, c)]]
        if not blanks:
            return True
        _, r, c, choices = min(blanks)
        for d in choices:
            grid[r][c] = d
            if solve():
                return True
        grid[r][c] = 0
        return False

    return grid if solve() else None


@_register("backtracking", "generate_parentheses")
def _generate_parentheses(n):
    out = []

    def build(text, opened, closed):
        if closed == n:
            out.append(text)
            return
        if opened < n:
            build(text + "(", opened + 1, closed)
        if closed < opened:
            build(text + ")", opened, closed + 1)

    build("", 0, 0)
    return out


@_register("backtracking", "hanoi", "tower_of_hanoi")
def _hanoi(disks, source="A", target="C", spare="B"):
    """List of (from, to) moves."""
    if disks <= 0:
        return []
    return (_hanoi(disks - 1, source, spare, target) + [(source, target)]
            + _hanoi(disks - 1, spare, target, source))


# =====================================================================
# MATRIX
# =====================================================================

def _shape(m):
    if not m or not m[0] or any(len(row) != len(m[0]) for row in m):
        raise ValueError("matrix must be non-empty and rectangular")
    return len(m), len(m[0])


@_register("matrix", "matrix_multiply")
def _matrix_multiply(a, b):
    if _shape(a)[1] != _shape(b)[0]:
        raise ValueError("columns of a must equal rows of b")
    return [[sum(x * y for x, y in zip(row, col)) for col in zip(*b)] for row in a]


@_register("matrix", "transpose")
def _transpose(m):
    _shape(m)
    return [list(col) for col in zip(*m)]


@_register("matrix", "rotate_matrix")
def _rotate_matrix(m, *, degrees=90):
    """Clockwise rotation in multiples of 90."""
    _shape(m)
    if degrees % 90:
        raise ValueError("degrees must be a multiple of 90")
    out = [list(row) for row in m]
    for _ in range(degrees // 90 % 4):
        out = [list(row) for row in zip(*out[::-1])]
    return out


def _eliminate(m, columns):
    """Gauss-Jordan with partial pivoting on the first `columns` columns."""
    rows = [[float(x) for x in row] for row in m]
    det = 1.0
    for c in range(columns):
        pivot = max(range(c, len(rows)), key=lambda r: abs(rows[r][c]))
        if abs(rows[pivot][c]) < 1e-12:
            return None, 0.0
        if pivot != c:
            rows[c], rows[pivot] = rows[pivot], rows[c]
            det = -det
        det *= rows[c][c]
        scale = rows[c][c]
        rows[c] = [x / scale for x in rows[c]]
        for r in range(len(rows)):
            if r != c and rows[r][c]:
                factor = rows[r][c]
                rows[r] = [x - factor * y for x, y in zip(rows[r], rows[c])]
    return rows, det


def _need_square(m):
    n, columns = _shape(m)
    if n != columns:
        raise ValueError("matrix must be square")
    return n


@_register("matrix", "determinant")
def _determinant(m):
    return _eliminate(m, _need_square(m))[1]


@_register("matrix", "inverse")
def _inverse(m):
    n = _need_square(m)
    augmented = [list(row) + [int(i == j) for j in range(n)] for i, row in enumerate(m)]
    rows, _ = _eliminate(augmented, n)
    if rows is None:
        raise ValueError("matrix is singular")
    return [row[n:] for row in rows]


@_register("matrix", "solve_linear", "gaussian_elimination")
def _solve_linear(a, b):
    """Solve a @ x = b."""
    n = _need_square(a)
    if len(b) != n:
        raise ValueError("b has the wrong length")
    rows, _ = _eliminate([list(row) + [v] for row, v in zip(a, b)], n)
    if rows is None:
        raise ValueError("no unique solution")
    return [row[n] for row in rows]


# =====================================================================
# GEOMETRY   (2D points are (x, y) tuples)
# =====================================================================

@_register("geometry", "distance")
def _distance(a, b, *, method="euclidean"):
    if len(a) != len(b):
        raise ValueError("points must have the same dimension")
    if method == "euclidean":
        return math.dist(a, b)
    if method == "manhattan":
        return sum(abs(x - y) for x, y in zip(a, b))
    if method == "chebyshev":
        return max(abs(x - y) for x, y in zip(a, b))
    raise ValueError("method must be 'euclidean', 'manhattan' or 'chebyshev'")


@_register("geometry", "convex_hull")
def _convex_hull(points):
    """Counter-clockwise hull (monotone chain)."""
    pts = sorted(set(map(tuple, points)))
    if len(pts) <= 2:
        return pts

    def half(sequence):
        hull = []
        for p in sequence:
            while len(hull) >= 2:
                (ox, oy), (ax, ay) = hull[-2], hull[-1]
                if (ax - ox) * (p[1] - oy) - (ay - oy) * (p[0] - ox) > 0:
                    break
                hull.pop()
            hull.append(p)
        return hull[:-1]

    return half(pts) + half(reversed(pts))


@_register("geometry", "polygon_area", "shoelace")
def _polygon_area(points):
    pairs = zip(points, list(points[1:]) + list(points[:1]))
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in pairs)) / 2


@_register("geometry", "point_in_polygon")
def _point_in_polygon(point, polygon):
    """Ray casting. Points on the edge count as inside."""
    x, y = point
    inside = False
    for (x1, y1), (x2, y2) in zip(polygon, list(polygon[1:]) + list(polygon[:1])):
        cross = (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)
        if abs(cross) < 1e-9 and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
            return True
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside


@_register("geometry", "closest_pair")
def _closest_pair(points):
    """(distance, point_a, point_b), using a sweep line."""
    pts = sorted(map(tuple, points))
    if len(pts) < 2:
        raise ValueError("need at least two points")
    best = (math.dist(pts[0], pts[1]), pts[0], pts[1])
    active, left = [], 0
    for p in pts:
        while left < len(pts) and p[0] - pts[left][0] > best[0]:
            old = (pts[left][1], pts[left][0])
            i = bisect.bisect_left(active, old)
            if i < len(active) and active[i] == old:
                active.pop(i)
            left += 1
        i = bisect.bisect_left(active, (p[1] - best[0], -math.inf))
        while i < len(active) and active[i][0] <= p[1] + best[0]:
            q = (active[i][1], active[i][0])
            d = math.dist(p, q)
            if d < best[0]:
                best = (d, q, p)
            i += 1
        bisect.insort(active, (p[1], p[0]))
    return best


# =====================================================================
# STATISTICS AND MACHINE LEARNING
# =====================================================================

@_register("statistics", "describe", "stats")
def _describe(data, *, sample=False):
    """Summary numbers. sample=True uses the n-1 formula for variance."""
    values = sorted(data)
    n = len(values)
    if n < (2 if sample else 1):
        raise ValueError("not enough data")
    mean = math.fsum(values) / n
    variance = math.fsum((x - mean) ** 2 for x in values) / (n - 1 if sample else n)
    counts = Counter(values)
    top = max(counts.values())
    return {
        "count": n, "min": values[0], "max": values[-1], "sum": math.fsum(values),
        "mean": mean, "median": (values[(n - 1) // 2] + values[n // 2]) / 2,
        "mode": [v for v, c in counts.items() if c == top],
        "variance": variance, "std": math.sqrt(variance),
    }


@_register("statistics", "normalize")
def _normalize_data(data, *, method="minmax"):
    data = list(data)
    if method == "minmax":
        low, high = min(data), max(data)
        return [0.0 if high == low else (x - low) / (high - low) for x in data]
    if method == "zscore":
        info = _describe(data)
        return [0.0 if info["std"] == 0 else (x - info["mean"]) / info["std"] for x in data]
    raise ValueError("method must be 'minmax' or 'zscore'")


@_register("machine_learning", "linear_regression")
def _linear_regression(x, y):
    """Least squares line: {'slope', 'intercept', 'r2'}."""
    if len(x) != len(y) or len(x) < 2:
        raise ValueError("x and y need the same length, at least 2")
    mx, my = sum(x) / len(x), sum(y) / len(y)
    sxx = sum((a - mx) ** 2 for a in x)
    if sxx == 0:
        raise ValueError("all x values are the same")
    slope = sum((a - mx) * (b - my) for a, b in zip(x, y)) / sxx
    intercept = my - slope * mx
    total = sum((b - my) ** 2 for b in y)
    error = sum((b - slope * a - intercept) ** 2 for a, b in zip(x, y))
    return {"slope": slope, "intercept": intercept, "r2": 1 - error / total if total else 1.0}


@_register("machine_learning", "knn", "k_nearest_neighbors")
def _knn(points, labels, query, *, k=3):
    if len(points) != len(labels) or not 1 <= k <= len(points):
        raise ValueError("need one label per point and 1 <= k <= number of points")
    nearest = sorted(zip(points, labels), key=lambda pair: math.dist(pair[0], query))[:k]
    return Counter(label for _, label in nearest).most_common(1)[0][0]


@_register("machine_learning", "kmeans", "k_means")
def _kmeans(points, k, *, iterations=100, seed=None):
    """(centers, label for each point). Uses k-means++ style starting centers."""
    pts = [tuple(p) for p in points]
    if not 1 <= k <= len(pts):
        raise ValueError("k must be between 1 and the number of points")
    rng = random.Random(seed)
    centers = [rng.choice(pts)]
    while len(centers) < k:
        weights = [min(math.dist(p, c) ** 2 for c in centers) for p in pts]
        centers.append(rng.choices(pts, weights)[0] if any(weights) else rng.choice(pts))
    labels = None
    for _ in range(max(1, iterations)):
        new = [min(range(k), key=lambda i: math.dist(p, centers[i])) for p in pts]
        if new == labels:
            break
        labels = new
        for i in range(k):
            members = [p for p, label in zip(pts, labels) if label == i]
            if members:
                centers[i] = tuple(sum(axis) / len(members) for axis in zip(*members))
    return centers, labels


if __name__ == "__main__":
    for category, names in algo("list").items():
        print(f"{category} ({len(names)}): {', '.join(names)}\n")
    print(algo("bubble_sort", [5, 1, 4, 2], one_swap=True, return_swap=True))
