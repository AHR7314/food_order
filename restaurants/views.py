import logging
from urllib.parse import quote, unquote

from django.contrib import messages
from django.shortcuts import render, redirect, get_object_or_404
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts.decorators import role_required
from accounts.models import User
from .forms import RestaurantForm, FoodForm
from .models import Restaurant, Food

logger = logging.getLogger(__name__)

RECENT_SESSION_KEY = 'recent_restaurants'      # در session نگه‌داری می‌شود
RECENT_LIMIT = 5
LAST_SEARCH_COOKIE = 'last_search'             # در cookie نگه‌داری می‌شود
LAST_SEARCH_MAX_AGE = 30 * 24 * 60 * 60        # ۳۰ روز


def _remember_recent(request, restaurant):
    """رستوران را در ابتدای لیست «اخیراً دیده‌شده» session می‌گذارد."""
    recent = [pk for pk in request.session.get(RECENT_SESSION_KEY, []) if pk != restaurant.pk]
    recent.insert(0, restaurant.pk)
    request.session[RECENT_SESSION_KEY] = recent[:RECENT_LIMIT]


# ---------- بخش عمومی (مشتری و مهمان) ----------

def restaurant_list(request):
    q = request.GET.get('q', '').strip()[:100]
    if q:
        logger.debug('Search: q=%r user=%s', q, request.user.username or 'anonymous')
    restaurants = Restaurant.objects.search(q).order_by('name')

    recent_ids = request.session.get(RECENT_SESSION_KEY, [])
    recent_restaurants = Restaurant.objects.from_ids(recent_ids)
    last_search = unquote(request.COOKIES.get(LAST_SEARCH_COOKIE, ''))

    response = render(request, 'restaurants/restaurant_list.html', {
        'restaurants': restaurants, 'q': q,
        'recent_restaurants': recent_restaurants, 'last_search': last_search})
    if q:
        # مقدار با quote کدگذاری می‌شود تا حروف فارسی در کوکی سالم بمانند
        response.set_cookie(LAST_SEARCH_COOKIE, quote(q), max_age=LAST_SEARCH_MAX_AGE,
                            httponly=True, samesite='Lax')
    return response


def restaurant_detail(request, pk):
    restaurant = get_object_or_404(Restaurant, pk=pk)
    _remember_recent(request, restaurant)
    foods = restaurant.foods.all()
    return render(request, 'restaurants/restaurant_detail.html',
                  {'restaurant': restaurant, 'foods': foods})


@require_POST
def clear_history(request):
    """پاک کردن «اخیراً دیده‌شده» (session) و «آخرین جستجو» (cookie)"""
    request.session.pop(RECENT_SESSION_KEY, None)
    logger.debug('History cleared: user=%s', request.user.username or 'anonymous')
    response = redirect('home')
    response.delete_cookie(LAST_SEARCH_COOKIE, samesite='Lax')
    return response


# ---------- بخش صاحب رستوران ----------

@role_required(User.Role.OWNER)
def owner_dashboard(request):
    restaurants = Restaurant.objects.owned_by(request.user).prefetch_related('foods')
    return render(request, 'restaurants/owner_dashboard.html',
                  {'restaurants': restaurants})


@role_required(User.Role.OWNER)
def restaurant_create(request):
    if request.method == 'POST':
        form = RestaurantForm(request.POST)
        if form.is_valid():
            restaurant = form.save(commit=False)
            restaurant.owner = request.user
            restaurant.save()
            logger.info('Restaurant created: id=%s name=%r owner=%s',
                        restaurant.pk, restaurant.name, request.user.username)
            messages.success(request, _('Restaurant created successfully.'))
            return redirect('restaurants:owner_dashboard')
    else:
        form = RestaurantForm()
    return render(request, 'restaurants/form.html',
                  {'form': form, 'title': _('New restaurant')})


@role_required(User.Role.OWNER)
def restaurant_edit(request, pk):
    restaurant = get_object_or_404(Restaurant.objects.owned_by(request.user), pk=pk)
    if request.method == 'POST':
        form = RestaurantForm(request.POST, instance=restaurant)
        if form.is_valid():
            form.save()
            logger.info('Restaurant updated: id=%s by=%s', restaurant.pk, request.user.username)
            messages.success(request, _('Restaurant updated successfully.'))
            return redirect('restaurants:owner_dashboard')
    else:
        form = RestaurantForm(instance=restaurant)
    return render(request, 'restaurants/form.html',
                  {'form': form, 'title': _('Edit restaurant')})


@role_required(User.Role.OWNER)
def food_create(request, restaurant_pk):
    restaurant = get_object_or_404(Restaurant.objects.owned_by(request.user), pk=restaurant_pk)
    if request.method == 'POST':
        form = FoodForm(request.POST, request.FILES)
        if form.is_valid():
            food = form.save(commit=False)
            food.restaurant = restaurant
            food.save()
            logger.info('Food created: id=%s name=%r restaurant=%s by=%s',
                        food.pk, food.name, restaurant.pk, request.user.username)
            messages.success(request, _('Food added successfully.'))
            return redirect('restaurants:owner_dashboard')
    else:
        form = FoodForm()
    return render(request, 'restaurants/form.html',
                  {'form': form, 'title': _('New food')})


@role_required(User.Role.OWNER)
def food_edit(request, pk):
    food = get_object_or_404(Food.objects.owned_by(request.user), pk=pk)
    if request.method == 'POST':
        form = FoodForm(request.POST, request.FILES, instance=food)
        if form.is_valid():
            form.save()
            logger.info('Food updated: id=%s by=%s', food.pk, request.user.username)
            messages.success(request, _('Food updated successfully.'))
            return redirect('restaurants:owner_dashboard')
    else:
        form = FoodForm(instance=food)
    return render(request, 'restaurants/form.html',
                  {'form': form, 'title': _('Edit food')})


@role_required(User.Role.OWNER)
def food_delete(request, pk):
    food = get_object_or_404(Food.objects.owned_by(request.user), pk=pk)
    if request.method == 'POST':
        food_id = food.pk
        food.delete()
        logger.info('Food deleted: id=%s by=%s', food_id, request.user.username)
        messages.success(request, _('Food deleted successfully.'))
        return redirect('restaurants:owner_dashboard')
    return render(request, 'restaurants/food_confirm_delete.html', {'food': food})