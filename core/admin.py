from django.contrib import admin

from .models import BillingAddress, Category, Coupon, Item, Order, OrderItem, Payment, Refund, Slide


@admin.action(description='Mark selected orders as refund granted')
def make_refund_accepted(modeladmin, request, queryset):
    queryset.update(refund_requested=False, refund_granted=True)


@admin.action(description='Duplicate selected items')
def copy_items(_modeladmin, _request, queryset):
    for obj in queryset:
        obj.pk = None
        obj.save()


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = [
        'user', 'ordered', 'being_delivered', 'received',
        'refund_requested', 'refund_granted',
        'shipping_address', 'billing_address', 'payment', 'coupon',
    ]
    list_display_links = ['user', 'shipping_address', 'billing_address', 'payment', 'coupon']
    list_filter = ['ordered', 'being_delivered', 'received', 'refund_requested', 'refund_granted']
    search_fields = ['user__username', 'ref_code']
    actions = [make_refund_accepted]


@admin.register(BillingAddress)
class AddressAdmin(admin.ModelAdmin):
    list_display = ['user', 'street_address', 'apartment_address', 'country', 'zip', 'address_type', 'default']
    list_filter = ['default', 'address_type', 'country']
    search_fields = ['user__username', 'street_address', 'apartment_address', 'zip']


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ['title', 'category']
    list_filter = ['category']
    search_fields = ['title']
    prepopulated_fields = {'slug': ('title',)}
    actions = [copy_items]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['title', 'is_active']
    list_filter = ['is_active']
    search_fields = ['title']
    prepopulated_fields = {'slug': ('title',)}


admin.site.register(Slide)
admin.site.register(OrderItem)
admin.site.register(Payment)
admin.site.register(Coupon)
admin.site.register(Refund)
