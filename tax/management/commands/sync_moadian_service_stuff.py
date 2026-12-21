from django.core.management.base import BaseCommand, CommandError
from django.core.exceptions import ValidationError

from tax.models import TaxProfile
from tax.services import sync_tax_service_stuff


class Command(BaseCommand):
    help = "دریافت و همگام‌سازی صفحه‌بندی‌شده شناسه‌های کالا و خدمات از API سامانه مؤدیان"

    def add_arguments(self, parser):
        parser.add_argument("--profile-id", type=int, required=True, help="شناسه پرونده مالیاتی فعال")
        parser.add_argument("--page-size", type=int, default=1000, help="تعداد رکورد در هر صفحه")
        parser.add_argument("--max-pages", type=int, default=5000, help="حداکثر تعداد صفحات برای جلوگیری از اجرای بی‌نهایت")

    def handle(self, *args, **options):
        profile = TaxProfile.objects.filter(pk=options["profile_id"]).first()
        if not profile:
            raise CommandError("پرونده مالیاتی موردنظر پیدا نشد.")
        if not 1 <= options["page_size"] <= 1000:
            raise CommandError("page-size باید بین ۱ تا ۱۰۰۰ باشد.")
        try:
            result = sync_tax_service_stuff(
                profile,
                page_size=options["page_size"],
                max_pages=options["max_pages"],
            )
        except Exception as exc:
            raise CommandError(str(exc))
        self.stdout.write(self.style.SUCCESS(
            "همگام‌سازی انجام شد | صفحات: {pages} | دریافت: {received} | جدید: {created} | به‌روزرسانی: {updated} | نامعتبر: {invalid} | کل اعلامی API: {total}".format(
                pages=result["pages"], received=result["received"], created=result["created"],
                updated=result["updated"], invalid=result["invalid"], total=result["reported_total"]
            )
        ))
        self.stdout.write(result["note"])
