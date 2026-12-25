"""Fixed Assets register (Sidharth, 2026-12-07, preview
mockups/fixed-assets/1-fixed-asset-register-preview; "Basic Fixed Assets
register first").

One record per machine, vehicle or other asset of a company: its number
(FA-00012, one series for the group), name, the Fixed Assets ledger it is
grouped under (its bills post straight to that ledger, also while it is
being installed: no Capital Work-in-Progress, Sidharth 2026-12-07), where it
stands and the day it was put to use. Assets are kept apart from items: a
purchase bill or bill of entry line of kind "Fixed Asset" will name the asset
and post to its ledger, building up its cost (next steps). "Opening Cost" is
for an asset bought before the books in MyERP began. Depreciation,
transfers, sale and scrap with books entries come later; nothing posts from
this register. Never deleted, only
disabled."""

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from core.models import Branch, Company, Ledger

MONEY = {"max_digits": 18, "decimal_places": 2}


class FixedAsset(models.Model):
    BEING_INSTALLED, IN_USE, SOLD, SCRAPPED = "being_installed", "in_use", "sold", "scrapped"
    STATUSES = [
        (BEING_INSTALLED, "Being Installed"),
        (IN_USE, "In Use"),
        (SOLD, "Sold"),
        (SCRAPPED, "Scrapped"),
    ]

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="fixed_assets")
    number = models.CharField(max_length=20)
    name = models.CharField(max_length=120)
    # A ledger under Fixed Assets (or Capital Work-in-Progress, Intangible Assets).
    group = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="+")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="+")
    place = models.CharField(max_length=80, blank=True)
    make_model = models.CharField(max_length=120, blank=True)
    serial_no = models.CharField(max_length=60, blank=True)
    supplier = models.ForeignKey(
        Ledger, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    custodian = models.CharField(max_length=80, blank=True)
    bought_on = models.DateField(null=True, blank=True)
    opening_cost = models.DecimalField(**MONEY, null=True, blank=True)
    put_to_use_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUSES, default=BEING_INSTALLED)
    # GST on buying it cannot be claimed back (blocked credit, CGST 17(5): a
    # motor car, works for a building; Sidharth 2026-12-24): its GST on bills
    # and bills of entry is added to its cost instead of Input GST.
    gst_not_eligible = models.BooleanField("not eligible for GST input", default=False)
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint("number", name="fixed_asset_number_unique"),
            models.UniqueConstraint(
                "company", Lower("name"), name="fixed_asset_name_unique_per_company"
            ),
            models.UniqueConstraint(
                "company",
                Lower("serial_no"),
                condition=~Q(serial_no=""),
                name="fixed_asset_serial_unique_per_company",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.number} {self.name}"
