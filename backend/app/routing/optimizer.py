"""Ordre de visite : plus proche voisin puis amélioration 2-opt (fonctions pures).

Le point 0 est le départ, toujours en tête. Sans retour, le chemin est ouvert (le coût du retour
n'est pas compté) ; avec retour, le dernier arc revient au départ. La matrice peut être
asymétrique (temps de marche réels) : 2-opt évalue alors le coût complet de chaque candidat.
"""

from collections.abc import Sequence
from dataclasses import dataclass

Matrix = Sequence[Sequence[float]]


@dataclass(frozen=True)
class OrderResult:
    order: list[int]
    nearest_neighbor_cost: float
    cost: float
    two_opt_moves: int


def path_cost(order: Sequence[int], matrix: Matrix, return_to_start: bool) -> float:
    cost = sum(matrix[a][b] for a, b in zip(order, order[1:], strict=False))
    if return_to_start and len(order) > 1:
        cost += matrix[order[-1]][order[0]]
    return cost


def nearest_neighbor(matrix: Matrix) -> list[int]:
    remaining = set(range(1, len(matrix)))
    order = [0]
    while remaining:
        last = order[-1]
        nxt = min(remaining, key=lambda j: (matrix[last][j], j))
        order.append(nxt)
        remaining.remove(nxt)
    return order


def two_opt(order: list[int], matrix: Matrix, return_to_start: bool) -> tuple[list[int], int]:
    """Inverse des segments tant que le coût baisse ; le départ (indice 0) ne bouge pas."""
    best = list(order)
    best_cost = path_cost(best, matrix, return_to_start)
    moves = 0
    improved = True
    while improved:
        improved = False
        for i in range(1, len(best) - 1):
            for k in range(i + 1, len(best)):
                candidate = best[:i] + best[i : k + 1][::-1] + best[k + 1 :]
                cost = path_cost(candidate, matrix, return_to_start)
                if cost < best_cost - 1e-9:
                    best, best_cost, improved = candidate, cost, True
                    moves += 1
    return best, moves


def optimize(matrix: Matrix, return_to_start: bool = False) -> OrderResult:
    if not matrix:
        return OrderResult([], 0.0, 0.0, 0)
    first = nearest_neighbor(matrix)
    first_cost = path_cost(first, matrix, return_to_start)
    order, moves = two_opt(first, matrix, return_to_start)
    return OrderResult(order, first_cost, path_cost(order, matrix, return_to_start), moves)
