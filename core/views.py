import random
import string

import stripe
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ObjectDoesNotExist
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView, View

from .forms import CheckoutForm, CouponForm, RefundForm
from .models import BillingAddress, Category, Coupon, Item, Order, OrderItem, Payment, Refund

stripe.api_key = settings.STRIPE_SECRET_KEY


def create_ref_code():
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=20))


class HomeView(ListView):
    template_name = "index.html"
    queryset = Item.objects.filter(is_active=True)
    context_object_name = 'items'


class ShopView(ListView):
    model = Item
    paginate_by = 6
    template_name = "shop.html"


class ItemDetailView(DetailView):
    model = Item
    template_name = "product-detail.html"


class CategoryView(View):
    def get(self, *args, **kwargs):
        category = get_object_or_404(Category, slug=self.kwargs['slug'])
        items = Item.objects.filter(category=category, is_active=True)
        context = {
            'object_list': items,
            'category_title': category,
            'category_description': category.description,
            'category_image': category.image,
        }
        return render(self.request, "category.html", context)


class OrderSummaryView(LoginRequiredMixin, View):
    def get(self, *args, **kwargs):
        try:
            order = Order.objects.get(user=self.request.user, ordered=False)
            return render(self.request, 'order_summary.html', {'object': order})
        except ObjectDoesNotExist:
            messages.error(self.request, "You do not have an active order.")
            return redirect("/")


class CheckoutView(View):
    def get(self, *args, **kwargs):
        try:
            order = Order.objects.get(user=self.request.user, ordered=False)
            context = {
                'form': CheckoutForm(),
                'couponform': CouponForm(),
                'order': order,
                'DISPLAY_COUPON_FORM': True,
            }
            return render(self.request, "checkout.html", context)
        except ObjectDoesNotExist:
            messages.info(self.request, "You do not have an active order.")
            return redirect("core:checkout")

    def post(self, *args, **kwargs):
        form = CheckoutForm(self.request.POST or None)
        try:
            order = Order.objects.get(user=self.request.user, ordered=False)
            if form.is_valid():
                billing_address = BillingAddress(
                    user=self.request.user,
                    street_address=form.cleaned_data['street_address'],
                    apartment_address=form.cleaned_data['apartment_address'],
                    country=form.cleaned_data['country'],
                    zip=form.cleaned_data['zip'],
                    address_type='B',
                )
                billing_address.save()
                order.billing_address = billing_address
                order.save()

                payment_option = form.cleaned_data['payment_option']
                if payment_option == 'S':
                    return redirect('core:payment', payment_option='stripe')
                elif payment_option == 'P':
                    return redirect('core:payment', payment_option='paypal')
                else:
                    messages.warning(self.request, "Invalid payment option selected.")
                    return redirect('core:checkout')
        except ObjectDoesNotExist:
            messages.error(self.request, "You do not have an active order.")
            return redirect("core:order-summary")


class PaymentView(View):
    def get(self, *args, **kwargs):
        try:
            order = Order.objects.get(user=self.request.user, ordered=False)
        except ObjectDoesNotExist:
            messages.error(self.request, "You do not have an active order.")
            return redirect("/")

        if not order.billing_address:
            messages.warning(self.request, "You have not added a billing address.")
            return redirect("core:checkout")

        context = {
            'order': order,
            'DISPLAY_COUPON_FORM': False,
            'STRIPE_PUBLIC_KEY': settings.STRIPE_PUBLIC_KEY,
        }
        return render(self.request, "payment.html", context)

    def post(self, *args, **kwargs):
        try:
            order = Order.objects.get(user=self.request.user, ordered=False)
        except ObjectDoesNotExist:
            messages.error(self.request, "You do not have an active order.")
            return redirect("/")

        token = self.request.POST.get('stripeToken')
        amount = int(order.get_total() * 100)

        try:
            charge = stripe.Charge.create(
                amount=amount,
                currency="usd",
                source=token,
            )
            payment = Payment.objects.create(
                stripe_charge_id=charge['id'],
                user=self.request.user,
                amount=order.get_total(),
            )
            order.ordered = True
            order.payment = payment
            order.ref_code = create_ref_code()
            order.save()

            messages.success(self.request, "Your order was successful!")
            return redirect("/")

        except stripe.CardError as e:
            messages.error(self.request, e.user_message)
        except stripe.RateLimitError:
            messages.error(self.request, "Too many requests. Please try again later.")
        except stripe.InvalidRequestError:
            messages.error(self.request, "Invalid payment request.")
        except stripe.AuthenticationError:
            messages.error(self.request, "Payment authentication failed.")
        except stripe.APIConnectionError:
            messages.error(self.request, "Network error. Please try again.")
        except stripe.StripeError:
            messages.error(self.request, "Something went wrong with the payment.")
        except Exception:
            messages.error(self.request, "A serious error occurred. We have been notified.")

        return redirect("/")


@login_required
def add_to_cart(request, slug):
    item = get_object_or_404(Item, slug=slug)
    order_item, _ = OrderItem.objects.get_or_create(
        item=item,
        user=request.user,
        ordered=False,
    )
    order_qs = Order.objects.filter(user=request.user, ordered=False)
    if order_qs.exists():
        order = order_qs[0]
        if order.items.filter(item__slug=item.slug).exists():
            order_item.quantity += 1
            order_item.save()
            messages.info(request, "Item quantity updated.")
        else:
            order.items.add(order_item)
            messages.info(request, "Item added to your cart.")
    else:
        order = Order.objects.create(user=request.user, ordered_date=timezone.now())
        order.items.add(order_item)
        messages.info(request, "Item added to your cart.")
    return redirect("core:order-summary")


@login_required
def remove_from_cart(request, slug):
    item = get_object_or_404(Item, slug=slug)
    order_qs = Order.objects.filter(user=request.user, ordered=False)
    if not order_qs.exists():
        messages.info(request, "You don't have an active order.")
        return redirect("core:product", slug=slug)

    order = order_qs[0]
    if order.items.filter(item__slug=item.slug).exists():
        order_item = OrderItem.objects.filter(item=item, user=request.user, ordered=False)[0]
        order.items.remove(order_item)
        messages.info(request, "Item removed from your cart.")
        return redirect("core:order-summary")
    else:
        messages.info(request, "Item was not in your cart.")
        return redirect("core:product", slug=slug)


@login_required
def remove_single_item_from_cart(request, slug):
    item = get_object_or_404(Item, slug=slug)
    order_qs = Order.objects.filter(user=request.user, ordered=False)
    if not order_qs.exists():
        messages.info(request, "You don't have an active order.")
        return redirect("core:product", slug=slug)

    order = order_qs[0]
    if order.items.filter(item__slug=item.slug).exists():
        order_item = OrderItem.objects.filter(item=item, user=request.user, ordered=False)[0]
        if order_item.quantity > 1:
            order_item.quantity -= 1
            order_item.save()
        else:
            order.items.remove(order_item)
        messages.info(request, "Item quantity updated.")
        return redirect("core:order-summary")
    else:
        messages.info(request, "Item was not in your cart.")
        return redirect("core:product", slug=slug)


def get_coupon(request, code):
    try:
        return Coupon.objects.get(code=code)
    except ObjectDoesNotExist:
        messages.info(request, "This coupon does not exist.")
        return None


class AddCouponView(View):
    def post(self, *args, **kwargs):
        form = CouponForm(self.request.POST or None)
        if form.is_valid():
            try:
                code = form.cleaned_data['code']
                order = Order.objects.get(user=self.request.user, ordered=False)
                coupon = get_coupon(self.request, code)
                if coupon:
                    order.coupon = coupon
                    order.save()
                    messages.success(self.request, "Coupon applied successfully.")
            except ObjectDoesNotExist:
                messages.info(self.request, "You do not have an active order.")
        return redirect("core:checkout")


class RequestRefundView(View):
    def get(self, *args, **kwargs):
        return render(self.request, "request_refund.html", {'form': RefundForm()})

    def post(self, *args, **kwargs):
        form = RefundForm(self.request.POST)
        if form.is_valid():
            ref_code = form.cleaned_data['ref_code']
            message = form.cleaned_data['message']
            email = form.cleaned_data['email']
            try:
                order = Order.objects.get(ref_code=ref_code)
                order.refund_requested = True
                order.save()
                Refund.objects.create(order=order, reason=message, email=email)
                messages.info(self.request, "Your refund request was received.")
            except ObjectDoesNotExist:
                messages.info(self.request, "This order does not exist.")
        return redirect("core:request-refund")
