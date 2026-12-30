from decimal import Decimal
from typing import Mapping
from functools import lru_cache


class NoRouteError(ValueError):
    """Raised when the directed graph has no complete route."""


def best_route(
    start_id: int,
    visit_ids: list[int],
    costs: Mapping[tuple[int, int], Decimal],
    return_to_start: bool,
) -> tuple[list[int], Decimal]:
    @lru_cache(maxsize=None)
    def search(current: int, remaining: tuple[int, ...]):
        if not remaining:
            if return_to_start:
                return_cost = costs.get((current, start_id))
                if return_cost is None:
                    return None
                return return_cost, ()

            return Decimal("0"), ()

        best = None

        for destination in remaining:
            edge_cost = costs.get((current, destination))
            if edge_cost is None:
                continue

            next_remaining = tuple(
                item for item in remaining if item != destination
            )
            result = search(destination, next_remaining)
            if result is None:
                continue

            remaining_cost, remaining_route = result
            candidate = (
                edge_cost + remaining_cost,
                (destination,) + remaining_route,
            )

            if best is None or candidate < best:
                best = candidate

        return best

    result = search(start_id, tuple(sorted(visit_ids)))

    if result is None:
        raise NoRouteError("No complete route exists.")

    total_cost, destinations = result
    route = [start_id, *destinations]

    if return_to_start:
        route.append(start_id)

    return route, total_cost
