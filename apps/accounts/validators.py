import string

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

PASSPHRASE_LENGTH = 16


class CharacterVarietyValidator:
    """Short passwords need variety; long passphrases are strong enough on length alone."""

    def __init__(self, min_classes=3):
        self.min_classes = min_classes

    def classes(self, password):
        groups = (str.islower, str.isupper, str.isdigit, lambda c: c in string.punctuation or c.isspace())
        return sum(any(test(c) for c in password) for test in groups)

    def validate(self, password, user=None):
        if len(password) < PASSPHRASE_LENGTH and self.classes(password) < self.min_classes:
            raise ValidationError(self.get_error_message(), code="password_too_simple")

    def get_error_message(self):
        return ngettext(
            "Use at least %(n)d kind of character, or a passphrase of %(length)d or more characters.",
            "Mix at least %(n)d of: lowercase, uppercase, digits and symbols. "
            "Or use a passphrase of %(length)d or more characters.",
            self.min_classes,
        ) % {"n": self.min_classes, "length": PASSPHRASE_LENGTH}

    def get_help_text(self):
        return _("Mix lowercase, uppercase, digits and symbols, or use a long passphrase.")
