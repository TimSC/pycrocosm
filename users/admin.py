from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from .models import UserData, UserPreference
from .totp_forms import AdminTOTPAuthenticationForm

admin.site.login_form = AdminTOTPAuthenticationForm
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

