from django.conf import settings

STAFF_PERMISSIONS = ("notices.add_notice", "notices.change_notice", "notices.publish_notice")


def is_staff_member(user):
    return user.is_staff or user.is_superuser or any(user.has_perm(p) for p in STAFF_PERMISSIONS)


def requires_two_factor(user):
    return settings.TWO_FACTOR_REQUIRED_FOR_STAFF and is_staff_member(user)
