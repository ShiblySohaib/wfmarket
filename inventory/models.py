import re

from django.db import models


def make_slug(name):
    """Guess warframe.market's id for a name, e.g. "Calm & Frenzy" -> "calm_and_frenzy"."""
    name = name.lower().replace("&", " and ").replace("-", " ")
    return "_".join(re.sub(r"[^a-z0-9 _]", "", name).replace("_", " ").split())


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Item(TimestampedModel):
    name = models.CharField(max_length=100, unique=True)
    category = models.CharField(max_length=50)
    sources = models.ManyToManyField("sources.SourceBalance", blank=True, related_name="items")
    quantity = models.PositiveIntegerField(default=1)
    price = models.PositiveIntegerField(blank=True, null=True)
    slug = models.SlugField(max_length=150, blank=True, null=True)

    def save(self, *args, **kwargs):
        if not self.slug and self.name:
            self.slug = make_slug(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} (x{self.quantity})"
