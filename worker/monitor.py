import time


WATCHLIST = {}


def set_target(product_id: str, target_price: float) -> None:
    WATCHLIST[product_id] = target_price


def check_prices(catalog: dict[str, float]) -> list[dict]:
    alerts = []
    for product_id, total in catalog.items():
        target = WATCHLIST.get(product_id)
        if target is not None and total <= target:
            alerts.append({
                "product_id": product_id,
                "current_price": total,
                "target_price": target,
                "message": "Target price reached",
            })
    return alerts


if __name__ == "__main__":
    set_target("tv-sam-qn55-1", 550.0)
    while True:
        alerts = check_prices({"tv-sam-qn55-1": 549.99})
        print(alerts)
        time.sleep(60)
