"""Unit tests for the service graph algorithms.

These are pure functions, so they are tested without a database or HTTP layer.
"""

from __future__ import annotations

import uuid

from app.algorithms.graph import Edge, ServiceGraph


def _node() -> uuid.UUID:
    return uuid.uuid4()


def test_forward_bfs_returns_shortest_hop_distances():
    gateway, api, cache, database = (_node() for _ in range(4))
    graph = ServiceGraph(
        [
            Edge(gateway, api),
            Edge(api, cache),
            Edge(gateway, cache),  # short-circuit: cache is 1 hop from gateway
            Edge(cache, database),
        ]
    )

    result = graph.reachable_dependencies(gateway)

    assert result.distances[cache] == 1
    assert result.distances[database] == 2
    assert set(result.nodes) == {api, cache, database}
    assert gateway not in result.nodes


def test_reverse_bfs_is_the_blast_radius():
    gateway, api, worker, database = (_node() for _ in range(4))
    graph = ServiceGraph(
        [Edge(gateway, api), Edge(worker, api), Edge(api, database)]
    )

    dependents = graph.reachable_dependents(database)

    assert set(dependents.nodes) == {api, gateway, worker}
    assert dependents.distances[api] == 1
    assert dependents.distances[gateway] == 2


def test_shortest_path_prefers_fewer_hops():
    a, b, c, d = (_node() for _ in range(4))
    graph = ServiceGraph([Edge(a, b), Edge(b, d), Edge(a, c), Edge(c, d)])

    path = graph.shortest_path(a, d)

    assert path is not None
    assert len(path) == 3
    assert path[0] == a and path[-1] == d


def test_shortest_path_returns_none_when_unreachable():
    a, b = _node(), _node()
    graph = ServiceGraph([Edge(a, b)])

    assert graph.shortest_path(b, a) is None


def test_detect_cycles_reports_a_single_loop():
    a, b, c = (_node() for _ in range(3))
    graph = ServiceGraph([Edge(a, b), Edge(b, c), Edge(c, a)])

    cycles = graph.detect_cycles()

    assert len(cycles) == 1
    assert set(cycles[0]) == {a, b, c}


def test_detect_cycles_is_empty_for_a_dag():
    a, b, c = (_node() for _ in range(3))
    graph = ServiceGraph([Edge(a, b), Edge(b, c)])

    assert graph.detect_cycles() == []


def test_topological_order_places_dependencies_first():
    a, b, c = (_node() for _ in range(3))
    graph = ServiceGraph([Edge(a, b), Edge(b, c)])

    order = graph.topological_order()

    assert order.index(c) < order.index(b) < order.index(a)
