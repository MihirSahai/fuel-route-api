from django.db import models


class FuelStation(models.Model):
    """One US truck stop with one price and one map position. Built by `load_fuel_stations` (spec 01)."""

    class LocationSource(models.TextChoices):
        CENSUS_PLACE = "census_place", "Centre of the city (US Census place)"
        CENSUS_COUNTY_SUBDIVISION = "census_county_subdivision", "Centre of the town or township (US Census)"
        GEOCODER = "geocoder", "Centre of the city (one-time OpenStreetMap lookup)"

    opis_id = models.PositiveIntegerField(primary_key=True, help_text="OPIS Truckstop ID from the price file")
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=255, help_text="Highway and exit, as given in the price file")
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=2, db_index=True)
    rack_id = models.PositiveIntegerField()
    price_per_gallon = models.DecimalField(
        max_digits=12, decimal_places=8, help_text="Mean of the station's rows in the price file"
    )
    price_rows_merged = models.PositiveSmallIntegerField(default=1)
    lat = models.FloatField()
    lng = models.FloatField()
    location_source = models.CharField(max_length=32, choices=LocationSource.choices)

    class Meta:
        ordering = ["opis_id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(price_per_gallon__gt=0), name="fuel_station_price_positive"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.city}, {self.state}) ${self.price_per_gallon:.3f}"
