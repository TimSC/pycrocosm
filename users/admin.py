from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.views.decorators.http import require_http_methods
from .models import SecondFactor, UserData, UserPreference
from .password_attempts import limit_password_posts
from .second_factor import remove_factor
from .second_factor_forms import AdminSecondFactorAuthenticationForm

admin.site.login = limit_password_posts(admin.site.login)
admin.site.login_form = AdminSecondFactorAuthenticationForm
admin.site.login_template = "registration/admin_login.html"

# Register your models here.

# Define an inline admin descriptor for UserData model
# which acts a bit like a singleton
class UserDataInline(admin.StackedInline):
    model = UserData
    can_delete = False
    verbose_name_plural = 'User Data'

class UserAdmin(BaseUserAdmin):
    inlines = (UserDataInline,)
    readonly_fields = (*BaseUserAdmin.readonly_fields, 'two_factor')

    def get_fieldsets(self, request, obj=None):
        fieldsets = super().get_fieldsets(request, obj)
        if obj and request.user.is_superuser:
            return (*fieldsets, ('Two-factor authentication', {'fields': ('two_factor',)}))
        return fieldsets

    @admin.display(description='Enrolled authenticator')
    def two_factor(self, user):
        factor = SecondFactor.objects.filter(user=user).first()
        if factor is None:
            return 'Disabled'
        url = reverse('admin:auth_user_disable_two_factor', args=[user.pk], current_app=self.admin_site.name)
        return format_html('{} · <a href="{}">Disable two-factor authentication</a>', factor.get_method_display(), url)

    def get_urls(self):
        return [
            path('<int:object_id>/disable-two-factor/', self.admin_site.admin_view(self.disable_two_factor),
                 name='auth_user_disable_two_factor'),
            *super().get_urls(),
        ]

    @method_decorator(require_http_methods(['GET', 'POST']))
    def disable_two_factor(self, request, object_id):
        if not request.user.is_superuser:
            raise PermissionDenied
        user = get_object_or_404(self.get_queryset(request), pk=object_id)
        factor = SecondFactor.objects.filter(user=user).first()
        change_url = reverse('admin:auth_user_change', args=[user.pk], current_app=self.admin_site.name)

        if factor is None:
            return redirect(change_url)
        if request.method == 'POST' and request.POST.get('factor') == str(factor.pk):
            with transaction.atomic():
                deleted = remove_factor(user, factor)
                if deleted:
                    self.log_change(request, user, 'Disabled two-factor authentication.')
            if deleted:
                self.message_user(request, 'Two-factor authentication was disabled.')
            return redirect(change_url)

        request.current_app = self.admin_site.name
        return TemplateResponse(request, 'admin/users/disable_two_factor.html', {
            **self.admin_site.each_context(request),
            'title': 'Disable two-factor authentication',
            'account': user, 'factor': factor, 'change_url': change_url,
        })


# Re-register UserAdmin
admin.site.unregister(User)
admin.site.register(User, UserAdmin)

admin.site.register(UserPreference)

