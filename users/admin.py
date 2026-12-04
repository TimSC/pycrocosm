from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from .models import UserData, UserPreference
from .password_attempts import limit_password_posts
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

# Define a new User admin
class UserAdmin(BaseUserAdmin):
    inlines = (UserDataInline, )

# Re-register UserAdmin
admin.site.unregister(User)
admin.site.register(User, UserAdmin)

admin.site.register(UserPreference)

