"""Graph algorithms over the service dependency network.

The dependency graph is directed: an edge ``A -> B`` means "A depends on B".
Two traversals matter operationally:

* **Dependencies** (forward edges): if ``A`` is failing, look at what ``A``
  calls downstream. These are root-cause candidates.
* **Dependents / blast radius** (reverse edges): if ``B`` is down, every service
  that reaches ``B`` is affected *upstream*. This drives incident propagation.

All traversals are breadth-first, which yields shortest hop distances:

* BFS: O(V + E) time, O(V) space.
* Cycle detection: O(V + E) (iterative DFS, safe on large graphs).
* Topological order: O(V + E) (Kahn), used to lay out the map left to right.
"""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass, field

NodeId = uuid.UUID


@dataclass(frozen=True)
class Edge:
    upstream: NodeId
    downstream: NodeId
    label: str = ""
    is_critical: bool = True


@dataclass
class TraversalResult:
    """Nodes reachable from a start node, ordered by hop distance."""

    start: NodeId
    nodes: list[NodeId] = field(default_factory=list)
    distances: dict[NodeId, int] = field(default_factory=dict)

    def hops(self, node: NodeId) -> int | None:
        return self.distances.get(node)


class ServiceGraph:
    def __init__(self, edges: list[Edge]) -> None:
        self._forward: dict[NodeId, list[Edge]] = {}
        self._reverse: dict[NodeId, list[Edge]] = {}
        for edge in edges:
            self._forward.setdefault(edge.upstream, []).append(edge)
            self._reverse.setdefault(edge.downstream, []).append(edge)

    # ------------------------------------------------------------------ basics
    def dependencies(self, node: NodeId) -> list[Edge]:
        return list(self._forward.get(node, []))

    def dependents(self, node: NodeId) -> list[Edge]:
        return list(self._reverse.get(node, []))

    def all_nodes(self) -> set[NodeId]:
        nodes: set[NodeId] = set(self._forward) | set(self._reverse)
        for edges in self._forward.values():
            nodes.update(edge.downstream for edge in edges)
        for edges in self._reverse.values():
            nodes.update(edge.upstream for edge in edges)
        return nodes

    # ------------------------------------------------------------- traversals
    def reachable_dependencies(self, start: NodeId) -> TraversalResult:
        """Everything ``start`` depends on, directly or transitively (forward BFS)."""
        return self._bfs(start, adjacency=lambda node: [e.downstream for e in self.dependencies(node)])

    def reachable_dependents(self, start: NodeId) -> TraversalResult:
        """Blast radius: everything that depends on ``start`` (reverse BFS)."""
        return self._bfs(start, adjacency=lambda node: [e.upstream for e in self.dependents(node)])

    def shortest_path(self, start: NodeId, goal: NodeId) -> list[NodeId] | None:
        """Dependency path from ``start`` to ``goal`` (BFS, O(V + E))."""
        if start == goal:
            return [start]
        queue: deque[NodeId] = deque([start])
        parents: dict[NodeId, NodeId] = {}
        seen = {start}
        while queue:
            node = queue.popleft()
            for edge in self.dependencies(node):
                nxt = edge.downstream
                if nxt in seen:
                    continue
                seen.add(nxt)
                parents[nxt] = node
                if nxt == goal:
                    return self._reconstruct(parents, start, goal)
                queue.append(nxt)
        return None

    def detect_cycles(self) -> list[list[NodeId]]:
        """Return one representative node list per cycle (iterative DFS)."""
        visited: set[NodeId] = set()
        on_stack: dict[NodeId, int] = {}
        cycles: list[list[NodeId]] = []

        for origin in self.all_nodes():
            if origin in visited:
                continue
            stack: list[tuple[NodeId, int]] = [(origin, 0)]
            visited.add(origin)
            on_stack[origin] = 0
            path: list[NodeId] = [origin]

            while stack:
                node, index = stack[-1]
                neighbours = [edge.downstream for edge in self.dependencies(node)]
                if index < len(neighbours):
                    stack[-1] = (node, index + 1)
                    nxt = neighbours[index]
                    if nxt in on_stack:
                        cycle_start = on_stack[nxt]
                        cycles.append(path[cycle_start:] + [nxt])
                    elif nxt not in visited:
                        visited.add(nxt)
                        on_stack[nxt] = len(path)
                        path.append(nxt)
                        stack.append((nxt, 0))
                else:
                    stack.pop()
                    on_stack.pop(node, None)
                    path.pop()
        return cycles

    def topological_order(self) -> list[NodeId]:
        """Kahn's algorithm, dependencies first.

        With edges ``A -> B`` meaning "A depends on B", a node is emitted only
        after every service it depends on. Nodes inside a cycle never reach
        indegree zero, so they are appended at the end (deterministic by string
        form) rather than dropped.
        """
        nodes = self.all_nodes()
        # A node's indegree is the number of dependencies it still waits for.
        indegree: dict[NodeId, int] = {node: 0 for node in nodes}
        for edges in self._forward.values():
            for edge in edges:
                if edge.upstream != edge.downstream:
                    indegree[edge.upstream] = indegree.get(edge.upstream, 0) + 1

        queue: deque[NodeId] = deque(sorted((n for n, d in indegree.items() if d == 0), key=str))
        ordered: list[NodeId] = []
        while queue:
            node = queue.popleft()
            ordered.append(node)
            # ``node`` is now satisfied, so each dependent waiting on it advances.
            newly_free: list[NodeId] = []
            for edge in self._reverse.get(node, []):
                indegree[edge.upstream] -= 1
                if indegree[edge.upstream] == 0:
                    newly_free.append(edge.upstream)
            queue.extend(sorted(newly_free, key=str))

        if len(ordered) != len(indegree):
            emitted = set(ordered)
            ordered.extend(sorted((n for n in indegree if n not in emitted), key=str))
        return ordered

    # ---------------------------------------------------------------- private
    @staticmethod
    def _bfs(start: NodeId, adjacency) -> TraversalResult:
        result = TraversalResult(start=start)
        queue: deque[tuple[NodeId, int]] = deque([(start, 0)])
        seen: set[NodeId] = {start}
        while queue:
            node, distance = queue.popleft()
            for neighbour in adjacency(node):
                if neighbour in seen:
                    continue
                seen.add(neighbour)
                result.nodes.append(neighbour)
                result.distances[neighbour] = distance + 1
                queue.append((neighbour, distance + 1))
        return result

    @staticmethod
    def _reconstruct(parents: dict[NodeId, NodeId], start: NodeId, goal: NodeId) -> list[NodeId]:
        path = [goal]
        cursor = goal
        while cursor != start:
            cursor = parents[cursor]
            path.append(cursor)
        return list(reversed(path))
