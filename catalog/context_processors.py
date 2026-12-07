def cart_count(request):
    raw_cart = request.session.get("catalog_cart", {})
    if not isinstance(raw_cart, dict):
        return {"cart_count": 0}

    count = 0
    for quantity in raw_cart.values():
        try:
            count += max(0, int(quantity))
        except (TypeError, ValueError):
            continue
    return {"cart_count": count}
