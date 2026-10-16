"""Faculty record from ER Figure A1. Yash owns this model; Hadi added it as the
target of accounts.FacultyAccountLink. Extend fields here, not in accounts."""
from django.db import models


class Faculty(models.Model):
    display_name = models.CharField(max_length=200)
    department = models.CharField(max_length=200)
    school = models.CharField(max_length=200, blank=True, null=True)
    rank = models.CharField(max_length=100)
    last_completed_evaluation = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "faculty"
        ordering = ["display_name"]
        verbose_name_plural = "faculty"

    def __str__(self):
        return self.display_name
