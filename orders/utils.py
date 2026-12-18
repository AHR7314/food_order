def calculate_prices(items, discount=None):
    """خروجی: (جمع کل، مبلغ تخفیف، مبلغ نهایی)"""
    total = sum(item.food.price * item.quantity for item in items)
    discount_amount = 0
    if discount:
        discount_amount = total * discount.percent // 100
    return total, discount_amount, total - discount_amount