from datetime import date

from django.core.exceptions import ValidationError
from django.test import TestCase

from organization.models import Organization, Brand
from .models import Party, PartyRelationship, ContactPoint, Address


class PartyRelationshipValidationTests(TestCase):
    def setUp(self):
        self.party = Party.objects.create(
            party_type=Party.PartyType.PERSON,
            display_name="شخص آزمایشی",
        )
        self.organization = Organization.objects.create(name="سازمان آزمایشی")
        self.brand = Brand.objects.create(
            organization=self.organization,
            name="برند آزمایشی",
            code="test-brand",
        )

    def test_related_party_cannot_point_to_itself(self):
        relationship = PartyRelationship(
            party=self.party,
            related_party=self.party,
            relationship_type=PartyRelationship.RelationshipType.OTHER,
        )
        with self.assertRaises(ValidationError):
            relationship.full_clean()

    def test_brand_and_its_organization_are_one_target(self):
        relationship = PartyRelationship(
            party=self.party,
            organization=self.organization,
            brand=self.brand,
            relationship_type=PartyRelationship.RelationshipType.OTHER,
        )
        relationship.full_clean()

    def test_end_date_cannot_precede_start_date(self):
        relationship = PartyRelationship(
            party=self.party,
            related_party=Party.objects.create(
                party_type=Party.PartyType.PERSON,
                display_name="شخص دوم",
            ),
            relationship_type=PartyRelationship.RelationshipType.OTHER,
            valid_from=date(2026, 1, 2),
            valid_until=date(2026, 1, 1),
        )
        with self.assertRaises(ValidationError):
            relationship.full_clean()


class PartyChildArchiveFieldsTests(TestCase):
    def setUp(self):
        self.party = Party.objects.create(
            party_type=Party.PartyType.COMPANY,
            display_name="شرکت آزمایشی",
        )

    def test_contact_and_address_are_active_by_default(self):
        contact = ContactPoint.objects.create(
            party=self.party,
            contact_type=ContactPoint.ContactType.MOBILE,
            value="09120000000",
        )
        address = Address.objects.create(
            party=self.party,
            address="نشانی آزمایشی",
        )
        self.assertTrue(contact.is_active)
        self.assertTrue(address.is_active)
