import logging

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect, get_object_or_404
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from restaurants.models import Food
from .exceptions import OrderError
from .forms import CheckoutForm, DiscountCodeForm
from .models import Cart, CartItem, DiscountCode, Order
from .utils import calculate_prices

logger = logging.getLogger(__name__)


def _forbid(request, what, pk):
    """تلاش برای دسترسی به داده‌ی دیگران: ثبت هشدار و خطای ۴۰۳"""
    logger.warning('Forbidden: user=%s tried to access %s #%s', request.user.username, what, pk)
    raise PermissionDenied


# ====================== سبد خرید (نمودار ۱) ======================

@require_POST
@role_required(User.Role.CUSTOMER)
def add_to_cart(request, food_id):
    food = get_object_or_404(Food.objects.select_related('restaurant'), pk=food_id)

    if not food.is_available:
        logger.info('Add to cart rejected: food=%s unavailable user=%s', food.pk, request.user.username)
        messages.error(request, _('This food is not available.'))
        return redirect('restaurants:detail', pk=food.restaurant_id)

    cart = Cart.objects.for_user(request.user)

    # قانون یک سبد = یک رستوران
    other_restaurant = cart.other_restaurant_of(food)
    if other_restaurant is not None and request.POST.get('confirm_clear') != '1':
        logger.info('Cart conflict: user=%s food=%s current_restaurant=%s',
                    request.user.username, food.pk, other_restaurant.pk)
        return render(request, 'orders/cart_conflict.html',
                      {'food': food, 'current_restaurant': other_restaurant})

    cart.add_food(food, clear_first=other_restaurant is not None)
    messages.success(request, _('Food added to your cart.'))
    return redirect('orders:cart')


def _cart_context(request):
    """اطلاعات صفحه‌ی سبد: آیتم‌ها، رستوران، کد تخفیف معتبر و قیمت‌ها"""
    cart = Cart.objects.for_user(request.user)
    items = cart.get_items()
    restaurant = items[0].food.restaurant if items else None

    discount = None
    code_id = request.session.get('discount_code_id')
    if code_id:
        saved = DiscountCode.objects.filter(pk=code_id).first()
        if saved and restaurant:
            discount, _error = DiscountCode.objects.validate(saved.code, restaurant)
        if not discount:
            request.session.pop('discount_code_id', None)
            if items:
                messages.warning(
                    request, _('Your discount code is no longer valid and was removed.'))

    total, discount_amount, final_price = calculate_prices(items, discount)
    return {'cart': cart, 'items': items, 'restaurant': restaurant,
            'discount': discount, 'total': total,
            'discount_amount': discount_amount, 'final_price': final_price}


@role_required(User.Role.CUSTOMER)
def cart_detail(request):
    ctx = _cart_context(request)
    ctx['form'] = CheckoutForm(initial={'delivery_address': request.user.address})
    return render(request, 'orders/cart.html', ctx)


@require_POST
@role_required(User.Role.CUSTOMER)
def cart_item_update(request, pk):
    item = get_object_or_404(CartItem, pk=pk, cart__user=request.user)
    action = request.POST.get('action')
    logger.debug('Cart item update: user=%s item=%s action=%s', request.user.username, pk, action)
    if action == 'inc':
        item.quantity += 1
        item.save()
    elif action == 'dec':
        if item.quantity > 1:
            item.quantity -= 1
            item.save()
        else:
            item.delete()
    return redirect('orders:cart')


@require_POST
@role_required(User.Role.CUSTOMER)
def cart_item_remove(request, pk):
    item = get_object_or_404(CartItem, pk=pk, cart__user=request.user)
    item.delete()
    logger.debug('Cart item removed: user=%s item=%s', request.user.username, pk)
    return redirect('orders:cart')


# ====================== کد تخفیف: سمت مشتری (نمودار ۲، بخش ب) ======================

@require_POST
@role_required(User.Role.CUSTOMER)
def apply_discount(request):
    cart = Cart.objects.for_user(request.user)
    items = cart.get_items()
    if not items:
        messages.error(request, _('Your cart is empty.'))
        return redirect('orders:cart')

    discount, error = DiscountCode.objects.validate(
        request.POST.get('code'), items[0].food.restaurant)
    if error:
        messages.error(request, error)
    else:
        request.session['discount_code_id'] = discount.pk
        logger.info('Discount applied: code=%s user=%s', discount.code, request.user.username)
        messages.success(request, _('Discount code applied.'))
    return redirect('orders:cart')


@require_POST
@role_required(User.Role.CUSTOMER)
def remove_discount(request):
    request.session.pop('discount_code_id', None)
    logger.debug('Discount removed: user=%s', request.user.username)
    messages.success(request, _('Discount code removed.'))
    return redirect('orders:cart')


# ====================== ثبت سفارش (نمودار ۳) ======================

@require_POST
@role_required(User.Role.CUSTOMER)
def place_order(request):
    cart = Cart.objects.for_user(request.user)

    if not cart.items.exists():
        messages.error(request, _('Your cart is empty.'))
        return redirect('orders:cart')

    form = CheckoutForm(request.POST)
    if not form.is_valid():
        ctx = _cart_context(request)
        ctx['form'] = form
        return render(request, 'orders/cart.html', ctx)

    discount = None
    code_id = request.session.get('discount_code_id')
    if code_id:
        discount = DiscountCode.objects.filter(pk=code_id).first()

    try:
        order = Order.objects.create_from_cart(
            cart, form.cleaned_data['delivery_address'], discount)
    except OrderError as error:
        # علت دقیق رد شدن در Manager ثبت شده است
        messages.error(request, str(error))
        return redirect('orders:cart')

    request.session.pop('discount_code_id', None)
    messages.success(request, _('Order placed successfully.'))
    return redirect('orders:order_detail', pk=order.pk)


# ====================== سفارش‌ها: سمت مشتری (نمودار ۵) ======================

def _order_totals(order):
    items = list(order.items.all())
    for item in items:
        item.line_total = item.price * item.quantity
    return items, order.total_price - order.final_price


@role_required(User.Role.CUSTOMER)
def order_list(request):
    orders = Order.objects.for_customer(request.user)
    return render(request, 'orders/order_list.html', {'orders': orders})


@role_required(User.Role.CUSTOMER)
def order_detail(request, pk):
    order = get_object_or_404(Order.objects.select_related('restaurant', 'discount_code'), pk=pk)
    if order.user_id != request.user.id:
        _forbid(request, 'order', pk)
    items, discount_amount = _order_totals(order)
    return render(request, 'orders/order_detail.html', {
        'order': order, 'items': items, 'discount_amount': discount_amount,
        'can_cancel': order.status == Order.Status.PREPARING,
    })


@require_POST
@role_required(User.Role.CUSTOMER)
def order_cancel(request, pk):
    order = get_object_or_404(Order, pk=pk)
    if order.user_id != request.user.id:
        _forbid(request, 'order', pk)
    try:
        order.cancel_by_customer(by=request.user)
    except OrderError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _('Order canceled.'))
    return redirect('orders:order_detail', pk=order.pk)


# ====================== سفارش‌ها: سمت صاحب رستوران (نمودار ۴) ======================

@role_required(User.Role.OWNER)
def owner_order_list(request):
    orders = Order.objects.for_owner(request.user)
    status = request.GET.get('status', '')
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    return render(request, 'orders/owner_order_list.html', {
        'orders': orders, 'status': status, 'statuses': Order.Status.choices})


@role_required(User.Role.OWNER)
def owner_order_detail(request, pk):
    order = get_object_or_404(
        Order.objects.select_related('user', 'restaurant', 'discount_code'), pk=pk)
    if order.restaurant.owner_id != request.user.id:
        _forbid(request, 'order', pk)
    items, discount_amount = _order_totals(order)
    next_statuses = [(s, Order.Status(s).label) for s in order.allowed_next_statuses()]
    return render(request, 'orders/owner_order_detail.html', {
        'order': order, 'items': items, 'discount_amount': discount_amount,
        'next_statuses': next_statuses})


@require_POST
@role_required(User.Role.OWNER)
def owner_order_set_status(request, pk):
    order = get_object_or_404(Order.objects.select_related('restaurant'), pk=pk)
    if order.restaurant.owner_id != request.user.id:
        _forbid(request, 'order', pk)
    try:
        order.change_status(request.POST.get('status'), by=request.user)
    except OrderError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, _('Order status updated.'))
    return redirect('orders:owner_order_detail', pk=order.pk)


# ====================== کد تخفیف: سمت صاحب رستوران (نمودار ۲، بخش الف) ======================

@role_required(User.Role.OWNER)
def discount_list(request):
    codes = DiscountCode.objects.owned_by(request.user)
    return render(request, 'orders/discount_list.html', {'codes': codes})


@role_required(User.Role.OWNER)
def discount_create(request):
    form = DiscountCodeForm(request.POST or None, owner=request.user)
    if request.method == 'POST' and form.is_valid():
        code = form.save()
        logger.info('Discount code created: id=%s code=%s restaurant=%s by=%s',
                    code.pk, code.code, code.restaurant_id, request.user.username)
        messages.success(request, _('Discount code created successfully.'))
        return redirect('orders:discount_list')
    return render(request, 'orders/form.html',
                  {'form': form, 'title': _('New discount code')})


@role_required(User.Role.OWNER)
def discount_edit(request, pk):
    code = get_object_or_404(DiscountCode.objects.owned_by(request.user), pk=pk)
    form = DiscountCodeForm(request.POST or None, instance=code, owner=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        logger.info('Discount code updated: id=%s code=%s by=%s',
                    code.pk, code.code, request.user.username)
        messages.success(request, _('Discount code updated successfully.'))
        return redirect('orders:discount_list')
    return render(request, 'orders/form.html',
                  {'form': form, 'title': _('Edit discount code')})