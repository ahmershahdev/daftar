from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from apps.notices.models import Country, Issuer

K = Issuer.Kind
ISSUERS = {
    ("PK", "Pakistan"): [
        ("Cabinet Division", K.CABINET, "https://cabinet.gov.pk"),
        ("Establishment Division", K.CIVIL_SERVICE, "https://establishment.gov.pk"),
        ("Ministry of Interior", K.MINISTRY, "https://interior.gov.pk"),
        ("State Bank of Pakistan", K.CENTRAL_BANK, "https://www.sbp.org.pk"),
        ("Pakistan Stock Exchange", K.EXCHANGE, "https://www.psx.com.pk"),
    ],
    ("AE", "United Arab Emirates"): [
        ("Federal Authority for Government Human Resources", K.CIVIL_SERVICE, "https://www.fahr.gov.ae"),
        ("Ministry of Human Resources and Emiratisation", K.MINISTRY, "https://www.mohre.gov.ae"),
        ("Central Bank of the UAE", K.CENTRAL_BANK, "https://www.centralbank.ae"),
        ("Dubai Financial Market", K.EXCHANGE, "https://www.dfm.ae"),
        ("Abu Dhabi Securities Exchange", K.EXCHANGE, "https://www.adx.ae"),
    ],
    ("SA", "Saudi Arabia"): [
        ("Ministry of Human Resources and Social Development", K.MINISTRY, "https://www.hrsd.gov.sa"),
        ("Saudi Central Bank", K.CENTRAL_BANK, "https://www.sama.gov.sa"),
        ("Saudi Exchange", K.EXCHANGE, "https://www.saudiexchange.sa"),
    ],
    ("QA", "Qatar"): [
        ("Amiri Diwan", K.CABINET, "https://www.diwan.gov.qa"),
        ("Qatar Central Bank", K.CENTRAL_BANK, "https://www.qcb.gov.qa"),
        ("Qatar Stock Exchange", K.EXCHANGE, "https://www.qe.com.qa"),
    ],
    ("KW", "Kuwait"): [
        ("Civil Service Commission", K.CIVIL_SERVICE, "https://www.csc.gov.kw"),
        ("Central Bank of Kuwait", K.CENTRAL_BANK, "https://www.cbk.gov.kw"),
        ("Boursa Kuwait", K.EXCHANGE, "https://www.boursakuwait.com.kw"),
    ],
    ("BH", "Bahrain"): [
        ("Prime Minister's Court", K.CABINET, "https://www.pmo.gov.bh"),
        ("Central Bank of Bahrain", K.CENTRAL_BANK, "https://www.cbb.gov.bh"),
        ("Bahrain Bourse", K.EXCHANGE, "https://www.bahrainbourse.com"),
    ],
    ("OM", "Oman"): [
        ("Ministry of Labour", K.MINISTRY, "https://www.mol.gov.om"),
        ("Central Bank of Oman", K.CENTRAL_BANK, "https://cbo.gov.om"),
        ("Muscat Stock Exchange", K.EXCHANGE, "https://www.msx.om"),
    ],
}


class Command(BaseCommand):
    help = "Create the countries and issuing bodies Daftar tracks. Safe to run repeatedly."

    @transaction.atomic
    def handle(self, *args, **options):
        created = 0
        for (code, name), issuers in ISSUERS.items():
            country, _ = Country.objects.update_or_create(code=code, defaults={"name": name})
            for issuer_name, kind, website in issuers:
                _, made = Issuer.objects.update_or_create(
                    country=country,
                    slug=slugify(issuer_name)[:80],
                    defaults={"name": issuer_name, "kind": kind, "website": website},
                )
                created += made
        self.stdout.write(self.style.SUCCESS(f"Seeded {len(ISSUERS)} countries, {created} new issuers."))
